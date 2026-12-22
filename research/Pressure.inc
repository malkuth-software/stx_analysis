// Count exact liveness on both sides of each local read/write. Assign one
// bit per virtual identity. Refuse ties and redefinitions here. The separate
// x86 leaf allocator understands a small tied-operand language explicitly.
using RegisterSet = std::uint32_t;

struct Uses {
    std::array<RegisterSet, stx_analysis::maximum_rows> reads{};
    std::array<RegisterSet, stx_analysis::maximum_rows> writes{};
    RegisterSet inputs{};
    RegisterSet outputs{};
    RegisterSet integers{};
    RegisterSet vectors{};
};

struct Footprint {
    unsigned integer{};
    unsigned vector{};
    unsigned scalar_area{};
    unsigned vector_area{};
};

[[nodiscard]] bool uses_of(const LiveIntervals& intervals, const TargetRegisterInfo& target,
                           const MachineRegisterInfo& regs, const Observation& facts, Uses& uses) {
    std::array<RegisterSet, max_registers> names{};
    const SlotIndex first = intervals.getInstructionIndex(*facts.code[0]).getBaseIndex();
    const SlotIndex last = intervals.getInstructionIndex(*facts.code[facts.size - 1U]).getDeadSlot();
    unsigned count = 0;
    for (unsigned i = 0; i < regs.getNumVirtRegs(); ++i) {
        const Register reg = Register::index2VirtReg(i);
        if (!intervals.hasInterval(reg)) continue;
        const LiveInterval& span = intervals.getInterval(reg);
        if (!span.overlaps(first,last)) continue;
        if (count >= 32U) return false;
        const RegisterSet flag = RegisterSet{1} << count;
        ++count;
        names[i] = flag;
        if (span.liveAt(first)) uses.inputs |= flag;
        if (span.liveAt(last)) uses.outputs |= flag;
        Observation temporary{};
        if (!bank(target,regs.getRegClassOrNull(reg),temporary)) return false;
        if (temporary.integer != 0U) uses.integers |= flag;
        else uses.vectors |= flag;
    }
    RegisterSet known = uses.inputs;
    for (unsigned i = 0; i < facts.size; ++i) {
        for (const MachineOperand& operand : (*facts.code[i]).operands()) {
            unsigned number = 0;
            if (!virtual_number(operand,number)) continue;
            const RegisterSet flag = names[number];
            if (flag == 0U || operand.isTied()) return false;
            if (operand.isDef()) {
                if ((flag & (known | uses.writes[i])) != 0U || operand.isDead()) return false;
                uses.writes[i] |= flag;
            } else {
                uses.reads[i] |= flag;
            }
        }
        if ((uses.reads[i] & ~known) != 0U) return false;
        known |= uses.writes[i];
    }
    const bool complete = (uses.outputs & ~known) == 0U;
    return complete;
}

[[nodiscard]] bool footprint(const Uses& uses, const Ordering& order, const unsigned size, Footprint& out) {
    RegisterSet live = uses.outputs;
    for (unsigned n = size; n > 0U; --n) {
        const unsigned i = order[n - 1U];
        const unsigned scalars = llvm::popcount(live & uses.integers);
        const unsigned vectors = llvm::popcount(live & uses.vectors);
        out.integer = std::max(out.integer,scalars);
        out.vector = std::max(out.vector,vectors);
        out.scalar_area += scalars;
        out.vector_area += vectors;
        if ((uses.writes[i] & ~live) != 0U) return false;
        live = (live & ~uses.writes[i]) | uses.reads[i];
    }
    const bool matches = live == uses.inputs;
    return matches;
}

[[nodiscard]] bool permitted_change(const stx_analysis::Boundary& local,
                                    const stx_analysis::Resources& model,
                                    const stx_analysis::Placement& dates,
                                    const LiveIntervals& intervals, const TargetRegisterInfo& target,
                                    const MachineRegisterInfo& regs, Observation& facts) {
    using namespace stx_analysis;
    using namespace stx_analysis::delivery;
    if (facts.moved == 0U || facts.ambiguous != 0U) return false;
    Calendar timeline{};
    timeline.capacity = Capacity{model.issue, model.memory, model.stores, model.heavy};
    std::array<unsigned, maximum_rows> end{};
    Ordering original{};
    unsigned time = 0;
    for (unsigned i = 0; i < facts.size; ++i) {
        original[i] = i;
        const Operation& op = local.rows[i];
        time = std::max(time,op.arrival);
        for (unsigned j = 0; j < i; ++j) {
            if ((op.predecessors & (RegisterSet{1} << j)) != 0U) time = std::max(time,end[j]);
        }
        if (!supply(timeline,op.service,time)) return false;
        end[i] = time + op.duration;
        facts.source_finish = std::max(facts.source_finish,end[i] + op.suffix);
    }
    if (facts.source_finish <= facts.projected) return false;
    // Derive a stable topological order and check every ordering edge,
    // including weak edges, before changing any machine instruction.
    for (unsigned i = 0; i < facts.size; ++i) {
        unsigned place = 0;
        for (unsigned j = 0; j < facts.size; ++j) {
            if (dates.issue[j] < dates.issue[i] || (dates.issue[j] == dates.issue[i] && j < i)) ++place;
        }
        facts.sequence[place] = i;
    }
    RegisterSet seen = 0;
    unsigned last_memory = 0;
    for (unsigned j = 0; j < facts.size; ++j) {
        const unsigned i = facts.sequence[j];
        if ((local.rows[i].predecessors & ~seen) != 0U) return false;
        seen |= RegisterSet{1} << i;
        const MachineInstr& inst = *facts.code[i];
        if (inst.isPseudo() || inst.isConvergent() || inst.getDebugLoc() ||
            inst.isPosition() || inst.getPreInstrSymbol() != nullptr || inst.getPostInstrSymbol() != nullptr)
            return false;
        if (inst.mayLoadOrStore()) {
            if (i < last_memory) return false;
            last_memory = i;
        }
    }
    Uses uses{};
    if (!uses_of(intervals,target,regs,facts,uses)) return false;
    Footprint before{};
    Footprint after{};
    if (!footprint(uses,original,facts.size,before) ||
        !footprint(uses,facts.sequence,facts.size,after)) return false;
    facts.source_peak = before.integer + before.vector;
    facts.new_peak = after.integer + after.vector;
    facts.source_area = before.scalar_area + before.vector_area;
    facts.new_area = after.scalar_area + after.vector_area;
    const bool safe = after.integer <= before.integer && after.vector <= before.vector &&
                      after.scalar_area <= before.scalar_area && after.vector_area <= before.vector_area;
    return safe;
}
