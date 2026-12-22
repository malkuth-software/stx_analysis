// Observation and opt-in dispatch at the pre-allocation scheduling cut.
// Diagnostic mode alone never changes LLVM's DAG or instruction order.
#include <llvm/CodeGen/LivePhysRegs.h>
#include <llvm/CodeGen/LiveIntervals.h>
#include <llvm/CodeGen/ScheduleDAG.h>
#include <llvm/CodeGen/MachineRegisterInfo.h>
#include <llvm/CodeGen/TargetInstrInfo.h>
#include <llvm/CodeGen/TargetRegisterInfo.h>
#include <llvm/Target/TargetMachine.h>

namespace {
using namespace llvm;
namespace stx_region {
cl::opt<bool> report("stx-region-facts", cl::Hidden, cl::init(false),
                     cl::desc("Inspect macro obligations at machine scheduling cuts"));
cl::opt<bool> apply_regions("stx-apply-regions", cl::Hidden, cl::init(false),
                            cl::desc("Use a budgeted placement for eligible small machine regions"));
constexpr unsigned max_registers = 512U;
constexpr unsigned max_history = 1024U;
using Instructions = std::array<MachineInstr*, stx_analysis::maximum_rows>;
using Ordering = std::array<unsigned, stx_analysis::maximum_rows>;

struct Future {
    unsigned length{};
    bool predicate{};
    bool load{};
};

struct Observation {
    unsigned size{};
    unsigned integer{};
    unsigned vector{};
    unsigned through{};
    unsigned before{};
    unsigned after{};
    unsigned loads{};
    unsigned predicates{};
    unsigned cost{};
    unsigned projected{};
    unsigned moved{};
    unsigned ambiguous{};
    unsigned reason{};
    unsigned source_finish{};
    unsigned source_peak{};
    unsigned new_peak{};
    unsigned source_area{};
    unsigned new_area{};
    bool fits{};
    Instructions code{};
    Ordering sequence{};
};

[[nodiscard]] bool bank(const TargetRegisterInfo& target, const TargetRegisterClass* cls,
                        Observation& facts) {
    if (cls == nullptr) return false;
    const TypeSize size = target.getRegSizeInBits(*cls);
    if (size.isScalable()) return false;
    const StringRef name = target.getRegClassName(cls);
    if ((name.starts_with("GPR") || name.starts_with("GR")) && size.getFixedValue() <= 64U) {
        ++facts.integer;
    } else if ((name.starts_with("FPR") || name.starts_with("FR") || name.starts_with("VR")) &&
               size.getFixedValue() <= 128U) {
        ++facts.vector;
    } else {
        return false;
    }
    return true;
}

[[nodiscard]] bool inventory(const MachineBasicBlock& block, const LiveIntervals& intervals,
                             const TargetRegisterInfo& target, const MachineRegisterInfo& regs,
                             const Instructions& code, Observation& facts) {
    const SlotIndex first = intervals.getInstructionIndex(*code[0]).getBaseIndex();
    const SlotIndex last = intervals.getInstructionIndex(*code[facts.size - 1U]).getDeadSlot();
    // Count the union of all intervals crossing the region. This can
    // overestimate simultaneous pressure but cannot free a live-through.
    for (unsigned i = 0; i < regs.getNumVirtRegs(); ++i) {
        const Register reg = Register::index2VirtReg(i);
        if (!intervals.hasInterval(reg)) continue;
        const LiveInterval& span = intervals.getInterval(reg);
        if (!span.overlaps(first,last)) continue;
        if (span.liveAt(first) && span.liveAt(last)) ++facts.through;
        if (!bank(target,regs.getRegClassOrNull(reg),facts)) return false;
    }
    // In a pre-RA region any occupied, non-constant physical register
    // blocks admission. Refuse unresolved alias and fixed-register demands.
    if (!regs.reservedRegsFrozen()) return false;
    LivePhysRegs active(target);
    active.addLiveOutsNoPristines(block);
    unsigned steps = 0;
    for (MachineBasicBlock::const_reverse_iterator it = block.rbegin(); it != block.rend(); ++it) {
        if (++steps > max_history) return false;
        active.stepBackward(*it);
        if (&*it == code[0]) break;
    }
    for (const MCPhysReg raw : active) {
        const MCRegister reg(raw);
        if (!regs.isReserved(reg) && !regs.isConstantPhysReg(reg)) return false;
    }
    return true;
}

[[nodiscard]] stx_analysis::Service service(const MachineInstr& inst, const TargetInstrInfo& target,
                                           const stx_analysis::Resources& model, unsigned& delay) {
    using stx_analysis::Service;
    if (inst.mayStore()) {
        delay = model.store_cost;
        return Service::write;
    }
    if (inst.mayLoad()) {
        delay = model.load_cost;
        return Service::read;
    }
    const StringRef name = target.getName(inst.getOpcode());
    if (name.contains("MUL") || name.contains("MADD") || name.contains("MSUB")) {
        delay = model.multiply_cost;
        return Service::heavy;
    }
    if (name.contains("DIV")) {
        delay = model.divide_cost;
        return Service::heavy;
    }
    delay = model.transform_cost;
    return Service::compute;
}

[[nodiscard]] bool virtual_number(const MachineOperand& operand, unsigned& number) {
    if (!operand.isReg() || !operand.getReg().isVirtual()) return false;
    number = operand.getReg().virtRegIndex();
    const bool inside = number < max_registers;
    return inside;
}

// Summarize the surrounding block on both sides of the cut. Calls delimit
// knowledge of hidden effects. The incoming value of an unchanged virtual
// register can survive a call, but the call itself has unknown duration.
[[nodiscard]] bool surroundings(const MachineBasicBlock& block, const TargetInstrInfo& target,
                                const stx_analysis::Resources& model, const Instructions& code,
                                stx_analysis::Boundary& local, Observation& facts) {
    std::array<unsigned,max_registers> available{};
    std::array<Future,max_registers> needed{};
    unsigned scanned = 0;
    unsigned inside = 0;
    for (const MachineInstr& inst : block) {
        if (++scanned > max_history) return false;
        if (inst.isDebugInstr()) continue;
        if (inst.isCall() || inst.isInlineAsm()) {
            for (const MachineOperand& op : inst.operands()) {
                unsigned reg = 0;
                if (virtual_number(op,reg) && op.isDef()) available[reg] = 0U;
            }
            ++facts.ambiguous;
            continue;
        }
        unsigned start = 0;
        for (const MachineOperand& op : inst.operands()) {
            unsigned reg = 0;
            if (virtual_number(op,reg) && op.readsReg()) start = std::max(start,available[reg]);
        }
        const bool in = &inst == code[inside];
        unsigned duration = 0;
        const stx_analysis::Service type = service(inst,target,model,duration);
        if (in) {
            local.rows[inside].arrival = start;
            local.rows[inside].service = type;
            local.rows[inside].duration = duration;
            if (start > 0U) ++facts.before;
        }
        for (const MachineOperand& op : inst.operands()) {
            unsigned reg = 0;
            if (!virtual_number(op,reg) || !op.isDef()) continue;
            if (op.getSubReg() != 0U || op.isInternalRead()) {
                available[reg] = 0U;
                ++facts.ambiguous;
            } else {
                available[reg] = in ? 0U : start + duration;
            }
        }
        if (in && ++inside == local.count) break;
    }
    if (inside != local.count) return false;
    scanned = 0;
    for (MachineBasicBlock::const_reverse_iterator it = block.rbegin(); it != block.rend(); ++it) {
        if (++scanned > max_history) return false;
        const MachineInstr& inst = *it;
        if (inst.isDebugInstr()) continue;
        if (inst.isCall() || inst.isInlineAsm()) {
            for (const MachineOperand& op : inst.operands()) {
                unsigned reg = 0;
                if (virtual_number(op,reg) && op.isDef()) needed[reg] = Future{};
            }
            ++facts.ambiguous;
            continue;
        }
        const bool in = &inst == code[inside - 1U];
        Future transfer{};
        transfer.predicate = inst.isConditionalBranch();
        transfer.load = inst.mayLoad();
        for (const MachineOperand& op : inst.operands()) {
            unsigned reg = 0;
            if (!virtual_number(op,reg) || !op.isDef()) continue;
            if (op.getSubReg() == 0U && !op.isInternalRead()) {
                transfer.length = std::max(transfer.length,needed[reg].length);
                transfer.predicate |= needed[reg].predicate;
                transfer.load |= needed[reg].load;
            } else {
                ++facts.ambiguous;
            }
            needed[reg] = Future{};
        }
        unsigned duration = 0;
        const stx_analysis::Service type = service(inst,target,model,duration);
        if (in) {
            local.rows[inside - 1U].suffix = transfer.length;
            if (transfer.length != 0U) ++facts.after;
            if (transfer.predicate) ++facts.predicates;
            if (transfer.load && type != stx_analysis::Service::read) ++facts.loads;
        }
        for (const MachineOperand& op : inst.operands()) {
            unsigned reg = 0;
            if (!virtual_number(op,reg) || !op.readsReg()) continue;
            if (!in) needed[reg].length = std::max(needed[reg].length,transfer.length + duration);
            needed[reg].load |= transfer.load;
            needed[reg].predicate |= transfer.predicate;
        }
        if (in && --inside == 0U) break;
    }
    const bool complete = inside == 0U;
    return complete;
}

#include "Pressure.inc"

[[nodiscard]] unsigned inspect(const MachineFunction& function, const MachineBasicBlock& block,
                               const LiveIntervals* intervals, const std::vector<SUnit>& units,
                               MachineBasicBlock::iterator begin, const MachineBasicBlock::iterator end,
                               Observation& facts) {
    using namespace stx_analysis;
    const Triple& triple = function.getTarget().getTargetTriple();
    if (triple.getArch() != Triple::aarch64 && triple.getArch() != Triple::x86_64) return 1U;
    if (units.size() < 2U || units.size() > maximum_rows) return 2U;
    const MachineRegisterInfo& regs = function.getRegInfo();
    if (intervals == nullptr || regs.getNumVirtRegs() > max_registers) return 3U;
    const Resources& model = triple.getArch() == Triple::aarch64 ? arm64 : x86_64;
    const TargetRegisterInfo& target = *function.getSubtarget().getRegisterInfo();
    const TargetInstrInfo& info = *function.getSubtarget().getInstrInfo();
    Instructions& code = facts.code;
    std::array<unsigned,maximum_rows> order{};
    Boundary local{};
    facts.size = static_cast<unsigned>(units.size());
    local.count = facts.size;
    unsigned n = 0;
    for (MachineBasicBlock::iterator pos = begin; pos != end; ++pos) {
        MachineInstr& inst = *pos;
        if (n >= local.count || inst.isBundled() || inst.isDebugInstr() || inst.isCall() ||
            inst.isInlineAsm() || inst.isTerminator() || inst.hasUnmodeledSideEffects() ||
            inst.mayRaiseFPException() || (inst.mayLoad() && inst.mayStore()) ||
            (inst.mayLoadOrStore() && inst.hasOrderedMemoryRef())) return 4U;
        for (const MachineOperand& op : inst.operands()) {
            if (op.isRegMask()) return 4U;
            if (!op.isReg() || !op.getReg()) continue;
            if (op.getSubReg() || op.isUndef() || (op.isDef() && op.isEarlyClobber()) || op.isInternalRead())
                return 5U;
            if (op.getReg().isPhysical() && !regs.isConstantPhysReg(op.getReg().asMCReg())) return 5U;
        }
        unsigned id = 0;
        while (id < local.count && units[id].getInstr() != &inst) ++id;
        if (id == local.count) return 6U;
        order[id] = n;
        code[n] = &inst;
        ++n;
    }
    if (n != local.count) return 6U;
    if (!inventory(block,*intervals,target,regs,code,facts)) return 7U;
    if (facts.integer > model.integer_live || facts.vector > model.vector_live) return 8U;
    for (unsigned id = 0; id < local.count; ++id) {
        const unsigned index = order[id];
        for (const SDep& dependency : units[id].Preds) {
            const SUnit& parent = *dependency.getSUnit();
            if (parent.isBoundaryNode()) continue;
            if (parent.NodeNum >= local.count || order[parent.NodeNum] >= index) return 6U;
            local.rows[index].predecessors |= std::uint32_t{1} << order[parent.NodeNum];
        }
    }
    if (!surroundings(block,info,model,code,local,facts)) return 9U;
    Placement dates{};
    if (!project(local,model,dates)) return 10U;
    facts.projected = dates.finish;
    unsigned last = 0;
    for (unsigned i = 0; i < local.count; ++i) {
        facts.cost += local.rows[i].duration;
        if (dates.issue[i] < last) ++facts.moved;
        last = dates.issue[i];
    }
    facts.fits = permitted_change(local,model,dates,*intervals,target,regs,facts);
    return 0U;
}

[[nodiscard]] bool observe(const MachineFunction& function, const MachineBasicBlock& block,
             const LiveIntervals* intervals, const std::vector<SUnit>& units,
             MachineBasicBlock::iterator begin, MachineBasicBlock::iterator end,
             Observation& result) {
    result.reason = inspect(function,block,intervals,units,begin,end,result);
    if (report) errs() << "stx-cut " << result.reason << " " << units.size() << " " << result.integer << " "
           << result.vector << " " << result.through << " " << result.before << " " << result.after
           << " " << result.loads << " " << result.predicates << " " << result.cost << " "
           << result.projected << " " << result.moved << " " << result.ambiguous << " "
           << result.source_finish << " " << result.source_peak << " " << result.new_peak << " "
           << result.source_area << " " << result.new_area << " " << static_cast<unsigned>(result.fits) << "\n";
    const bool approved = apply_regions && result.fits && result.reason == 0U;
    return approved;
}
} // namespace stx_region
} // namespace
