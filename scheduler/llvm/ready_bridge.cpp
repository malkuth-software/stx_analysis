#include "ready_bridge.hpp"
#include <stx_priroda/residency.hpp>
#include <llvm/CodeGen/LiveIntervals.h>
#include <llvm/CodeGen/TargetLowering.h>
#include <llvm/CodeGen/MachineScheduler.h>
#include <llvm/CodeGen/TargetInstrInfo.h>
#include <llvm/CodeGen/TargetRegisterInfo.h>
#include <llvm/Support/ErrorHandling.h>
#include <llvm/Support/raw_ostream.h>
#include <llvm/Target/TargetMachine.h>
#include <algorithm>
#include <cassert>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string_view>
#include <vector>

namespace stx_llvm {
namespace {
using namespace stx_priroda;
using namespace stx_priroda::dispatch;
using llvm::SDep;
using llvm::SUnit;
using llvm::MachineInstr;
using Dag=llvm::ScheduleDAGMILive;

enum class Mode { off, observe, live, audit };
enum class Input { priced, opaque, size, order };
[[nodiscard]] Mode configuration() noexcept {
    const char* raw=std::getenv("STX_READY");
    if (!raw) return Mode::off;
    const std::string_view mode(raw);
    if (mode=="live") return Mode::live;
    if (mode=="audit") return Mode::audit;
    if (mode=="observe") return Mode::observe;
    return Mode::off;
}

struct Totals {
    Count picks{};
    Count choices{};
    Count changed_first{};
    Count ties{};
    Count uncertain_ties{};
    Count pressure_offers{};
    Count release_updates{};
    Count clustered{};
    Count memory{};
    Count alias{};
    Count predicates{};
    Count generic{};
};

// The two permutations live in one reusable array. Only the active
// prefix is read. Give this record a bridge-local type so its storage
// routines cannot be shared with a differently instrumented LLVM vector.
struct Position {
    Count ordinal{};
    Count site{};
};

// The physical value names are LLVM's. Each definition gets its own
// local version. Membership is based on aliasing a representative
// integer or packed class, without a CPU list or opcode table.
struct Local {
    llvm::Register reg{};
    Bank bank{};
    Version value{};
};

struct File {
    const llvm::TargetRegisterClass* integer{};
    const llvm::TargetRegisterClass* vector{};
};

[[nodiscard]] File classes(const Dag& dag) {
    const llvm::TargetLowering& target=*dag.MF.getSubtarget().getTargetLowering();
    File out{};
    if (target.isTypeLegal(llvm::MVT::i64)) out.integer=target.getRegClassFor(llvm::MVT::i64);
    if (target.isTypeLegal(llvm::MVT::v4i32)) out.vector=target.getRegClassFor(llvm::MVT::v4i32);
    return out;
}

[[nodiscard]] Bank identify(const Dag& dag,const File& banks,const llvm::Register reg) {
    const llvm::TargetRegisterClass* rc=dag.MRI.getRegClassOrNull(reg);
    if (!rc || !(*rc).getNumRegs()) return Bank::unknown;
    const llvm::MCRegister first=(*rc).getRegister(0U);
    for (llvm::MCRegAliasIterator alias(first,dag.TRI,true);alias.isValid();++alias) {
        if (banks.integer && (*banks.integer).contains(*alias)) return Bank::integer;
        if (banks.vector && (*banks.vector).contains(*alias)) return Bank::vector;
    }
    return Bank::unknown;
}

struct RegisterStream {
    Residency ledger{};
    std::vector<Local> slots{};
    std::vector<Count> touched{};
    Count versions{};

    // One pass over actual machine operands, after instruction selection.
    // Slot capacity is reused across regions. Reset only the touched names.
    void prepare(const Dag& dag,const Architecture arch,const Count operands) {
        const Count names=dag.MRI.getNumVirtRegs();
        if (names>slots.size()) slots.resize(names);
        touched.reserve(operands);
        touched.clear();
        versions=0U;
        const Count n=static_cast<Count>(dag.SUnits.size());
        ledger.reset(arch,n,operands);
        const File banks=classes(dag);
        for (const SUnit& unit : dag.SUnits) {
            const Site site{unit.NodeNum};
            const MachineInstr& mi=*unit.getInstr();
            // The incoming name on a read-modify-write is still the
            // previous version. Collect all reads before definitions.
            for (const llvm::MachineOperand& op : mi.operands()) {
                if (!op.isReg() || !op.readsReg() || !op.getReg().isVirtual()) continue;
                const llvm::Register reg=op.getReg();
                const Count id=reg.virtRegIndex();
                Local& slot=slots[id];
                if (!slot.reg) {
                    slot.reg=reg;
                    slot.bank=identify(dag,banks,reg);
                    slot.value=ledger.incoming(slot.bank);
                    touched.push_back(id);
                    ++versions;
                }
                ledger.read(site,slot.value);
            }
            for (const llvm::MachineOperand& op : mi.operands()) {
                if (!op.isReg() || !op.isDef() || !op.getReg().isVirtual()) continue;
                const llvm::Register reg=op.getReg();
                const Count id=reg.virtRegIndex();
                Local& slot=slots[id];
                if (!slot.reg) {
                    slot.reg=reg;
                    slot.bank=identify(dag,banks,reg);
                    touched.push_back(id);
                }
                slot.value=ledger.define(site,slot.bank);
                ++versions;
            }
        }
        // A value live at the outgoing cut remains charged even when
        // we issue its last local read. Never request a new interval.
        const llvm::LiveIntervals* intervals=dag.getLIS();
        const MachineInstr& last=*dag.SUnits.back().getInstr();
        llvm::SlotIndex exit{};
        if (intervals) exit=(*intervals).getInstructionIndex(last).getDeadSlot();
        for (const Count id : touched) {
            Local& slot=slots[id];
            if (!intervals || !(*intervals).hasInterval(slot.reg) ||
                (*intervals).getInterval(slot.reg).liveAt(exit)) ledger.retain(slot.value);
            slot=Local{};
        }
        ledger.start();
    }
};

struct State {
    const Mode mode{configuration()};
    const bool log{mode==Mode::observe || mode==Mode::audit};
    const bool guide{mode==Mode::live || mode==Mode::audit};
    Dag* owner{};
    std::vector<ReadyRow> rows{};
    std::vector<Position> positions{};
    RegisterStream registers{};
    std::optional<Ready> cursor{};
    Input input{Input::opaque};
    Totals count{};
    Count previous{};
};

thread_local State state{};

[[nodiscard]] bool member(const Dag& dag,const SUnit* su) noexcept {
    const bool found=su && (*su).NodeNum<dag.SUnits.size() && &dag.SUnits[(*su).NodeNum]==su;
    return found;
}

[[nodiscard]] bool carries_time(const SDep& edge) noexcept {
    const bool data=edge.getKind()==SDep::Data || edge.isNormalMemory();
    return data;
}

// Use one common 64-byte accounting unit. No attempt to identify the
// cache state. A known read gets one extra tick per unit in the second
// clock. Unknown, ordered and mixed accesses have no numerical price.
[[nodiscard]] Input service(const Dag& dag,const MachineInstr& mi,Service& out) {
    // LLVM has already constrained implicit effects and traps. A known
    // transform keeps its price even if its operands are implicit.
    if (mi.isBundled() || mi.isCall() || mi.isTerminator() || mi.isInlineAsm())
        return Input::opaque;
    if (mi.mayLoadOrStore()) {
        if (mi.memoperands().size()!=1U) return Input::size;
        const llvm::MachineMemOperand& m=**mi.memoperands_begin();
        if (mi.hasOrderedMemoryRef() || m.isAtomic() || m.isVolatile() ||
            (mi.mayLoad() && mi.mayStore())) return Input::opaque;
        const llvm::LocationSize width=m.getSize();
        if (!width.hasValue() || !width.isPrecise() || width.isScalable()) return Input::size;
        const Tick bytes=width.getValue().getFixedValue();
        if (!bytes || bytes>Tick{std::numeric_limits<Count>::max()/4U}*64U) return Input::size;
        const Count lines=static_cast<Count>(1U+(bytes-1U)/64U);
        out=mi.mayLoad()?Service{Lane::memory,4U*lines,lines,0U}:Service{Lane::memory,lines,0U,0U};
        return Input::priced;
    }
    const llvm::StringRef op=(*dag.TII).getName(mi.getOpcode());
    if (op.starts_with("MUL") || op.starts_with("IMUL") || op.starts_with("MADD") ||
        op.starts_with("MSUB") || op.starts_with("SMUL") || op.starts_with("UMUL"))
        out=Service{Lane::product,3,0,0};
    else if (op.starts_with("SDIV") || op.starts_with("UDIV") || op.starts_with("IDIV") ||
             op.starts_with("DIV")) out=Service{Lane::product,12,0,0};
    else out=Service{};
    return Input::priced;
}

// Exit predecessors include ordinary live-outs. Only a producer of
// an actual branch input gets a small additional downstream demand.
void describe_exit(const Dag& dag) {
    const MachineInstr* end=dag.ExitSU.getInstr();
    if (!end || !(*end).isConditionalBranch()) return;
    for (const llvm::MachineOperand& operand : (*end).operands()) {
        if (!operand.isReg() || !operand.readsReg() || !operand.getReg()) continue;
        for (const SDep& e : dag.ExitSU.Preds) {
            if (!e.isAssignedRegDep() || !member(dag,e.getSUnit())) continue;
            if (!(*dag.TRI).regsOverlap(operand.getReg(),e.getReg())) continue;
            const Count index=(*e.getSUnit()).NodeNum;
            state.rows[index].service.demand=1U;
            ++state.count.predicates;
        }
    }
}

[[nodiscard]] Input describe(const Dag& dag,const Architecture arch) {
    const Count n=static_cast<Count>(dag.SUnits.size());
    if (dag.MRI.getNumVirtRegs()>maximum_sites) return Input::size;
    Tick operands=0U;
    for (const SUnit& su : dag.SUnits) {
        if (!member(dag,&su) || !su.getInstr()) return Input::order;
        operands+=(*su.getInstr()).getNumOperands();
        if (operands>maximum_operands/2U) return Input::size;
        Service& cost=state.rows[su.NodeNum].service;
        const Input status=service(dag,*su.getInstr(),cost);
        if (status!=Input::priced) return status;
        state.count.memory+=static_cast<Count>(cost.lane==Lane::memory);
        for (const SDep& e : su.Succs) {
            if (e.isNormalMemory() && !e.isMustAlias()) {
                // Keep the alias edge intact. An exposed write gets the
                // same one-tick hint as an uncertain single-line read.
                cost.padding=std::max(cost.padding,1U);
                ++state.count.alias;
            }
        }
    }
    describe_exit(dag);
    state.cursor.emplace(arch,state.rows);
    for (Count k=n;k!=0U;--k) {
        const SUnit& su=dag.SUnits[k-1U];
        for (const SDep& e : su.Succs) {
            if (!carries_time(e) || e.getSUnit()==&dag.ExitSU) continue;
            const SUnit* dest=e.getSUnit();
            if (!member(dag,dest) || (*dest).NodeNum<=su.NodeNum) {
                state.cursor.reset();
                return Input::order;
            }
            (*state.cursor).follow(Site{su.NodeNum},Site{(*dest).NodeNum});
        }
    }
    state.registers.prepare(dag,arch,static_cast<Count>(2U*operands));
    return Input::priced;
}

[[nodiscard]] bool adjacent(const SUnit& su,const Count previous) {
    if (!su.isClustered()) return false;
    const bool same=previous==su.ParentClusterIdx;
    return same;
}

[[nodiscard]] Priority offer(const SUnit& su) {
    const Site site{su.NodeNum};
    const bool group=adjacent(su,state.previous);
    const bool extra=state.registers.ledger.opens_excess(site);
    const Candidate choice{site,extra,group};
    return (*state.cursor).price(choice);
}

[[nodiscard]] SUnit* select(llvm::ReadyQueue& candidates) {
    // Opaque regions have no invented finite price. Take the first
    // original site among LLVM's legal choices, independent of queue order.
    SUnit* best=*candidates.begin();
    if (candidates.size()==1U) return best;
    ++state.count.choices;
    if (!state.cursor) {
        for (SUnit* su : candidates) {
            if ((*su).NodeNum<(*best).NodeNum) best=su;
        }
        return best;
    }
    Priority current=offer(*best);
    Count first=(*best).NodeNum;
    for (SUnit* su : candidates.elements().drop_front()) {
        const Priority attempt=offer(*su);
        first=std::min(first,(*su).NodeNum);
        if (state.log && current.launch==attempt.launch && current.remaining==attempt.remaining &&
            current.protected_launch==attempt.protected_launch &&
            current.continues_group==attempt.continues_group) {
            ++state.count.ties;
            const bool a=state.rows[current.site.index].service.padding!=0U;
            const bool b=state.rows[attempt.site.index].service.padding!=0U;
            state.count.uncertain_ties+=static_cast<Count>(a && b);
        }
        if (attempt.before(current)) {
            best=su;
            current=attempt;
        }
    }
    if (state.log) {
        state.count.pressure_offers+=candidates.size();
        state.count.changed_first+=static_cast<Count>(first!=current.site.index);
        state.count.clustered+=static_cast<Count>(current.continues_group);
    }
    return best;
}
} // namespace

Region::Region(Dag& dag) : owner_(dag) {
    if (state.mode==Mode::off || state.owner || dag.SUnits.empty()) return;
    if (dag.SUnits.size()>maximum_sites) return;
    const llvm::Triple& target=dag.MF.getTarget().getTargetTriple();
    if (!target.isAArch64() && target.getArch()!=llvm::Triple::x86_64) return;
    const Architecture arch=target.isAArch64()?Architecture::arm64:Architecture::x86_64;
    state.count=Totals{};
    state.previous=std::numeric_limits<Count>::max();
    const std::size_t n=dag.SUnits.size();
    try {
        state.rows.resize(n);
        if (state.log && state.positions.size()<n) state.positions.resize(n);
        state.input=describe(dag,arch);
    } catch (const std::bad_alloc&) {
        state.cursor.reset();
        return;
    }
    state.owner=&owner_;
    active_=true;
}

Region::~Region() {
    if (!active_) return;
    state.cursor.reset();
    state.owner=nullptr;
}

bool suppliesPressure(const llvm::MachineFunction& function) noexcept {
    const llvm::Triple& target=function.getTarget().getTargetTriple();
    const bool supported=target.isAArch64() || target.getArch()==llvm::Triple::x86_64;
    return state.guide && supported;
}

bool owns(const Dag& dag) noexcept {
    const bool enabled=state.guide && state.owner==&dag;
    return enabled;
}

void generic(const Dag& dag) {
    if (state.owner!=&dag) return;
    if (state.guide) llvm::report_fatal_error("LLVM candidate ranking entered a Priroda region");
    ++state.count.generic;
}

SUnit* pick(Dag& dag,llvm::ReadyQueue& available) {
    if (available.empty()) llvm::report_fatal_error("empty LLVM ready queue");
    SUnit* selected=select(available);
    if (state.log && (!member(dag,selected) || !available.isInQueue(selected) ||
                      !(*selected).isTopReady() || (*selected).isScheduled))
        llvm::report_fatal_error("unavailable instruction");
    state.previous=(*selected).ParentClusterIdx;
    ++state.count.picks;
    if (!state.cursor) return selected;
    const Site site{(*selected).NodeNum};
    const Dates completion=(*state.cursor).issue(site);
    state.registers.ledger.issue(site,(*state.cursor).launched());
    if (state.log) ++state.count.release_updates;
    for (const SDep& edge : (*selected).Succs) {
        if (!carries_time(edge) || edge.getSUnit()==&dag.ExitSU) continue;
        const Count index=(*edge.getSUnit()).NodeNum;
        (*state.cursor).release(Site{index},completion);
    }
    return selected;
}

void Region::finish() {
    if (!active_ || !state.log) return;
    // The physical-copy fixup may move an instruction after selection.
    // Inspect the resulting preallocation listing, including those moves.
    const Count n=static_cast<Count>(owner_.SUnits.size());
    const std::span<Position> table=std::span<Position>(state.positions).first(n);
    std::fill(table.begin(),table.end(),Position{n,0U});
    Count k=0U;
    for (llvm::MachineBasicBlock::iterator it=owner_.begin();it!=owner_.end();++it) {
        SUnit* su=owner_.getSUnit(&*it);
        if (!su) continue;
        if (!member(owner_,su) || k>=n || table[(*su).NodeNum].ordinal!=n)
            llvm::report_fatal_error("unexpected preallocation instruction");
        table[k].site=(*su).NodeNum;
        table[(*su).NodeNum].ordinal=k;
        ++k;
    }
    if (k!=n || (state.guide && n!=state.count.picks))
        llvm::report_fatal_error("incomplete preallocation order");
    Count hard=0U;
    for (const SUnit& su : owner_.SUnits) {
        for (const SDep& e : su.Preds) {
            if (e.isWeak() || e.getSUnit()==&owner_.EntrySU) continue;
            const SUnit* src=e.getSUnit();
            if (!member(owner_,src) || table[(*src).NodeNum].ordinal>=table[su.NodeNum].ordinal)
                llvm::report_fatal_error("preallocation dependency lost");
            ++hard;
        }
    }
    const Totals& c=state.count;
    llvm::SmallString<512> storage{};
    llvm::raw_svector_ostream line(storage);
    line<<"READY "<<n<<' '<<static_cast<unsigned>(state.input)<<' '<<c.picks<<' '<<c.choices
        <<' '<<c.changed_first<<' '<<c.ties<<' '<<c.uncertain_ties<<' '<<c.generic
        <<' '<<hard<<' '<<c.predicates<<' '<<c.memory<<' '<<c.alias<<' '<<c.clustered
        <<' '<<c.pressure_offers<<' '<<c.release_updates;
    const bool priced=state.cursor.has_value();
    const Holding cost=priced?state.registers.ledger.cost():Holding{};
    const Pressure peak=priced?state.registers.ledger.peak():Pressure{};
    line<<' '<<(priced?state.registers.versions:0U)<<' '<<peak.integer<<' '<<peak.vector
        <<' '<<peak.unresolved<<' '<<cost.integer.minimum<<' '<<cost.integer.padded
        <<' '<<cost.vector.minimum<<' '<<cost.vector.padded;
    for (const Position& pos : table) line<<' '<<pos.site;
    line<<'\n';
    llvm::errs()<<storage;
}
} // namespace stx_llvm
