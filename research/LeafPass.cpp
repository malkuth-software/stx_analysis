// LLVM legacy MachineFunction pass. Compile as a test plug-in or include
// once through the explicit scheduler installation in install.py.
// The pass owns no LLVM storage. Borrowed instructions survive only until
// the final commit of a fully checked, stack-free plan.
#include "LeafPlan.hpp"
#include <llvm/ADT/StringRef.h>
#include <llvm/CodeGen/MachineBasicBlock.h>
#include <llvm/CodeGen/MachineFrameInfo.h>
#include <llvm/CodeGen/MachineFunction.h>
#include <llvm/CodeGen/MachineFunctionPass.h>
#include <llvm/CodeGen/MachineInstr.h>
#include <llvm/CodeGen/MachineRegisterInfo.h>
#include <llvm/CodeGen/TargetInstrInfo.h>
#include <llvm/CodeGen/TargetRegisterInfo.h>
#include <llvm/IR/Function.h>
#include <llvm/Pass.h>
#include <llvm/Support/CommandLine.h>
#include <llvm/Support/raw_ostream.h>
#include <llvm/Target/TargetMachine.h>

namespace {
using namespace llvm;
namespace leaf = stx_leaf;

cl::opt<bool> StxLeafReport("stx-leaf-report", cl::Hidden, cl::init(false),
                           cl::desc("Report checked, committed STX machine leaves"));

struct Binding {
    Register virtual_id{};
    unsigned symbol{};
};

struct Leaf {
    leaf::Program code{};
    std::array<MachineInstr*, leaf::limit> instructions{};
    std::array<MachineInstr*, 8> copies{};
    std::array<MCRegister, leaf::scratch_end> hardware{};
    std::array<Binding, leaf::limit + 8U> names{};
    unsigned count{};
    unsigned copied{};
    MCRegister zero_reg{};
};

[[nodiscard]] bool permitted(const MachineFunction& function) {
    const Triple& triple = function.getTarget().getTargetTriple();
    const bool arm = triple.getArch() == Triple::aarch64;
    const bool x86 = triple.getArch() == Triple::x86_64;
    if ((!arm && !x86) || !(triple.isOSDarwin() || triple.isOSLinux() || triple.isOSWindows())) return false;
    const Function& source = function.getFunction();
    if (source.getCallingConv() != CallingConv::C || source.isVarArg() ||
        source.hasFnAttribute(Attribute::Naked) || source.arg_size() > 8U ||
        !(*source.getReturnType()).isIntegerTy(32)) return false;
    for (const Argument& input : source.args()) {
        if (!(*input.getType()).isIntegerTy(32)) return false;
    }
    if (function.empty() || &function.front() != &function.back() || function.getFrameInfo().hasCalls() ||
        function.getFrameInfo().getNumObjects() != 0U || function.getRegInfo().isSSA()) return false;
    const MachineBasicBlock& block = function.front();
    if (block.empty() || !block.succ_empty() || block.isEHPad() || block.hasAddressTaken()) return false;
    const MachineInstr& last = block.back();
    if (!last.isReturn() || last.getNumOperands() != (x86 ? 2U : 1U)) return false;
    return true;
}

[[nodiscard]] bool registers(const MachineFunction& function, const TargetRegisterInfo& target,
                             Leaf& leaf_data) {
    for (unsigned i = 1; i < target.getNumRegs(); ++i) {
        const MCRegister reg(i);
        StringRef name = target.getName(reg);
        if (name == "WZR") {
            leaf_data.zero_reg = reg;
            continue;
        }
        unsigned number = 0;
        if (name.consume_front("W") && !name.getAsInteger(10, number) && number < leaf::scratch_end) {
            leaf_data.hardware[number] = reg;
        }
    }
    const BitVector reserved = target.getReservedRegs(function);
    for (unsigned i = 0; i < leaf_data.hardware.size(); ++i) {
        const MCRegister id = leaf_data.hardware[i];
        if (!id.isValid() || reserved.test(id.id())) return false;
    }
    leaf_data.code.arguments = static_cast<unsigned>(function.getFunction().arg_size());
    if (!leaf_data.zero_reg.isValid()) return false;
    return true;
}

[[nodiscard]] bool ordinary(const MachineOperand& operand) {
    const bool result = operand.isReg() && !operand.isImplicit() && !operand.isUndef() &&
                        !operand.isInternalRead() && !operand.isTied() && operand.getSubReg() == 0U;
    return result;
}

[[nodiscard]] bool bind_result(const MachineOperand& result, const unsigned symbol,
                               const MachineRegisterInfo& regs, const TargetRegisterInfo& target, Leaf& data) {
    if (!ordinary(result) || !result.isDef() || result.isDead() || result.isEarlyClobber()) return false;
    const Register reg = result.getReg();
    if (!reg.isVirtual() || data.count == data.names.size()) return false;
    const TargetRegisterClass* cls = regs.getRegClassOrNull(reg);
    if (cls == nullptr || StringRef(target.getRegClassName(cls)) != "GPR32") return false;
    for (unsigned i = 0; i < data.count; ++i) {
        if (data.names[i].virtual_id == reg) return false;
    }
    data.names[data.count] = Binding{reg, symbol};
    ++data.count;
    return true;
}

[[nodiscard]] bool original_source(const Leaf& data, const MachineOperand& input, unsigned& symbol) {
    if (!ordinary(input) || !input.isUse()) return false;
    const Register reg = input.getReg();
    if (reg.id() == data.zero_reg.id()) {
        symbol = leaf::zero;
        return true;
    }
    for (unsigned i = 0; i < data.count; ++i) {
        if (reg == data.names[i].virtual_id) {
            symbol = data.names[i].symbol;
            return true;
        }
    }
    return false;
}

[[nodiscard]] bool copy_argument(MachineInstr& inst, const MachineRegisterInfo& regs,
                                 const TargetRegisterInfo& target, Leaf& data) {
    if (data.code.size != 0U || inst.getNumOperands() != 2U) return false;
    const MachineOperand& input = inst.getOperand(1);
    if (!ordinary(input) || !input.isUse()) return false;
    for (unsigned i = 0; i < data.code.arguments; ++i) {
        if (input.getReg().id() != data.hardware[i].id()) continue;
        if (data.copies[i] != nullptr || !bind_result(inst.getOperand(0), i, regs, target, data)) return false;
        data.copies[i] = &inst;
        ++data.copied;
        return true;
    }
    return false;
}

[[nodiscard]] bool integer_operation(MachineInstr& inst, const StringRef opcode, Leaf& data,
                                    const MachineRegisterInfo& regs, const TargetRegisterInfo& target,
                                    const bool terminal) {
    const unsigned index = data.code.size;
    if (index == leaf::limit || data.copied != data.code.arguments) return false;
    leaf::Row& row = data.code.rows[index];
    row.delay = 1U;
    if (opcode == "MOVi32imm") {
        if (inst.getNumOperands() != 2U || !inst.getOperand(1).isImm()) return false;
        const std::int64_t value = inst.getOperand(1).getImm();
        if (value < 0 || value > 65535) return false;
        row.count = 1U;
        row.input[0] = leaf::literal;
    } else {
        if (opcode == "MADDWrrr") {
            row.delay = 3U;
            row.count = 3U;
        } else if (opcode == "ADDWrr" || opcode == "SUBWrr" || opcode == "EORWrr" ||
                   opcode == "ANDWrr" || opcode == "ORRWrr") {
            row.count = 2U;
        } else {
            return false;
        }
        if (inst.getNumOperands() != row.count + 1U) return false;
        for (unsigned i = 0; i < row.count; ++i) {
            if (!original_source(data, inst.getOperand(i + 1U), row.input[i])) return false;
        }
    }
    const MachineOperand& result = inst.getOperand(0);
    if (terminal) {
        if (!ordinary(result) || !result.isDef() || result.isDead() || result.isEarlyClobber() ||
            result.getReg().id() != data.hardware[0].id()) return false;
    } else if (!bind_result(result, leaf::first + index, regs, target, data)) {
        return false;
    }
    data.instructions[index] = &inst;
    ++data.code.size;
    return true;
}

[[nodiscard]] bool inspect_leaf(MachineFunction& function, Leaf& data) {
    MachineBasicBlock& block = function.front();
    const TargetRegisterInfo& target = *function.getSubtarget().getRegisterInfo();
    const TargetInstrInfo& info = *function.getSubtarget().getInstrInfo();
    const MachineRegisterInfo& regs = function.getRegInfo();
    const MachineInstr& exit = block.back();
    if (info.getName(exit.getOpcode()) != "RET_ReallyLR" || exit.isBundled() || exit.getDebugLoc()) return false;
    if (!registers(function, target, data)) return false;
    const MachineOperand& result = exit.getOperand(0);
    if (!result.isReg() || !result.isUse() || !result.isImplicit() || result.isUndef() ||
        result.getSubReg() != 0U || result.getReg().id() != data.hardware[0].id()) return false;
    MachineBasicBlock::iterator cursor = block.begin();
    while (&*cursor != &exit) {
        MachineInstr& inst = *cursor;
        ++cursor;
        if (inst.isBundled() || inst.getDebugLoc() || inst.isDebugInstr() || inst.isTerminator() ||
            inst.mayLoadOrStore() || inst.hasUnmodeledSideEffects() || inst.getNumOperands() == 0U) return false;
        if (inst.isCopy()) {
            if (!copy_argument(inst, regs, target, data)) return false;
        } else {
            const StringRef opcode = info.getName(inst.getOpcode());
            if (!integer_operation(inst, opcode, data, regs, target, &*cursor == &exit)) return false;
        }
    }
    return true;
}

// Reuse the original instructions and operands. The validator ran before
// any mutation. Only register numbers, kill annotations and order change.
void install_leaf(MachineFunction& function, const Leaf& data, const leaf::Plan& plan) {
    MachineBasicBlock& block = function.front();
    MachineBasicBlock::iterator exit = block.back().getIterator();
    for (unsigned i = 0; i < data.code.size; ++i) {
        const leaf::Step& step = plan.steps[i];
        const leaf::Row& row = data.code.rows[step.row];
        MachineInstr& inst = *data.instructions[step.row];
        for (unsigned j = 0; j < row.count; ++j) {
            if (row.input[j] == leaf::literal) continue;
            MachineOperand& input = inst.getOperand(j + 1U);
            input.setIsKill(false);
            if (row.input[j] != leaf::zero) input.setReg(data.hardware[step.read[j]]);
        }
        inst.getOperand(0).setReg(data.hardware[step.write]);
        block.splice(exit, &block, inst.getIterator());
    }
    for (unsigned i = 0; i < data.copied; ++i) {
        (*data.copies[i]).eraseFromParent();
    }
    function.getRegInfo().clearVirtRegs();
    function.getProperties().set(MachineFunctionProperties::Property::NoVRegs);
}

#include "X86Leaf.inc"

// No analysis or IR changes on refusal. The standalone pass invalidates
// analyses normally. The in-pipeline caller refreshes the two mutable
// analyses it promises to preserve, only after a successful commit.
[[nodiscard]] bool stxLowerLeaf(MachineFunction& function) {
    if (!permitted(function)) return false;
    IntelLeaf machine{};
    Leaf& data = machine.data;
    leaf::Plan plan{};
    const bool x86 = function.getTarget().getTargetTriple().getArch() == Triple::x86_64;
    const bool admitted = x86 ? x86_inspect(function, machine) : inspect_leaf(function, data);
    if (!admitted || !leaf::choose(data.code, plan)) return false;
    if (x86) (*machine.return_copy).eraseFromParent();
    install_leaf(function, data, plan);
    if (StxLeafReport) {
        errs() << "stx-leaf " << data.code.size << " " << plan.finish << " " << plan.peak << "\n";
    }
    return true;
}

class StxLeafPass final : public MachineFunctionPass {
public:
    static char ID;
    StxLeafPass() : MachineFunctionPass(ID) {}

    bool runOnMachineFunction(MachineFunction& function) override {
        const bool changed = stxLowerLeaf(function);
        return changed;
    }
};

char StxLeafPass::ID = 0;
RegisterPass<StxLeafPass> StxRegister("stx-allocate-leaf", "STX checked integer leaves", false, false);
} // namespace
