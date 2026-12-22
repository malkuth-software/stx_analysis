// Included inside LeafPass.cpp. The same scheduler handles x86-64.
// Restrict this lowering to scalar GR32, dead flags and ordinary integer
// calling conventions. The address modes of LEA and subregisters stay with
// LLVM. Tied operands remain tied after physical allocation.
struct IntelLeaf {
    Leaf data{};
    MCRegister flags{};
    MachineInstr* return_copy{};
};

[[nodiscard]] bool x86_registers(const MachineFunction& function, const TargetRegisterInfo& target,
                                 IntelLeaf& machine) {
    Leaf& data = machine.data;
    const bool windows = function.getTarget().getTargetTriple().isOSWindows();
    constexpr std::array<const char*, 4> unix_args{"EDI", "ESI", "EDX", "ECX"};
    constexpr std::array<const char*, 4> windows_args{"ECX", "EDX", "R8D", "R9D"};
    const std::array<const char*, 4>& names = windows ? windows_args : unix_args;
    if (function.getFunction().arg_size() > names.size()) return false;
    data.code.architecture = leaf::Architecture::x86_64;
    data.code.arguments = static_cast<unsigned>(function.getFunction().arg_size());
    for (unsigned i = 1; i < target.getNumRegs(); ++i) {
        const MCRegister id(i);
        const StringRef name = target.getName(id);
        if (name == "EFLAGS") machine.flags = id;
        if (name == "EAX") data.hardware[8] = id;
        if (name == "R10D") data.hardware[9] = id;
        if (name == "R11D") data.hardware[10] = id;
        for (unsigned j = 0; j < data.code.arguments; ++j) {
            if (name == names[j]) {
                data.hardware[j] = id;
                data.hardware[11U + j] = id;
            }
        }
    }
    const BitVector reserved = target.getReservedRegs(function);
    for (unsigned i = 8; i < 11U + data.code.arguments; ++i) {
        const MCRegister id = data.hardware[i];
        if (!id.isValid() || reserved.test(id.id())) return false;
    }
    const bool valid_flags = machine.flags.isValid();
    return valid_flags;
}

[[nodiscard]] bool x86_register(const MachineOperand& operand, const MachineRegisterInfo& regs,
                                const TargetRegisterInfo& target, const bool definition) {
    if (!operand.isReg() || !operand.getReg().isVirtual() || operand.isImplicit() ||
        operand.isDef() != definition || operand.isInternalRead() || operand.isUndef() ||
        operand.getSubReg() != 0U) return false;
    if (definition && (operand.isDead() || operand.isEarlyClobber())) return false;
    const TargetRegisterClass* cls = regs.getRegClassOrNull(operand.getReg());
    const bool admitted = cls != nullptr && StringRef(target.getRegClassName(cls)) == "GR32";
    return admitted;
}

[[nodiscard]] bool x86_lookup(const Leaf& data, const Register reg, unsigned& identity) {
    // Two-address instructions redefine their first input. Read the version
    // in force immediately before the instruction.
    for (unsigned n = data.count; n > 0U; --n) {
        if (data.names[n - 1U].virtual_id == reg) {
            identity = data.names[n - 1U].symbol;
            return true;
        }
    }
    return false;
}

[[nodiscard]] bool x86_copy(MachineInstr& inst, IntelLeaf& machine, const MachineRegisterInfo& regs,
                            const TargetRegisterInfo& target, const bool final) {
    if (inst.getNumOperands() != 2U) return false;
    Leaf& data = machine.data;
    const MachineOperand& dest = inst.getOperand(0);
    const MachineOperand& source = inst.getOperand(1);
    if (final) {
        if (data.code.size == 0U || !ordinary(dest) || !dest.isDef() || dest.isDead() ||
            dest.getReg().id() != data.hardware[8].id() || !x86_register(source, regs, target, false)) return false;
        unsigned id = 0U;
        if (!x86_lookup(data, source.getReg(), id) || id != leaf::first + data.code.size - 1U) return false;
        machine.return_copy = &inst;
        return true;
    }
    if (data.code.size != 0U || !x86_register(dest, regs, target, true) || !ordinary(source) ||
        !source.isUse() || data.count >= data.code.arguments) return false;
    unsigned prior = 0U;
    if (x86_lookup(data, dest.getReg(), prior)) return false;
    for (unsigned j = 0; j < data.code.arguments; ++j) {
        if (source.getReg().id() != data.hardware[j].id()) continue;
        if (data.copies[j] != nullptr) return false;
        data.names[data.count] = Binding{dest.getReg(), j};
        ++data.count;
        data.copies[j] = &inst;
        ++data.copied;
        return true;
    }
    return false;
}

[[nodiscard]] bool x86_arithmetic(MachineInstr& inst, const StringRef opcode, IntelLeaf& machine,
                                  const MachineRegisterInfo& regs, const TargetRegisterInfo& target) {
    Leaf& data = machine.data;
    if (inst.getNumOperands() != 4U || data.copied != data.code.arguments ||
        data.code.size >= leaf::limit || data.count >= data.names.size()) return false;
    const MachineOperand& dest = inst.getOperand(0);
    const MachineOperand& left = inst.getOperand(1);
    const MachineOperand& right = inst.getOperand(2);
    const MachineOperand& flags = inst.getOperand(3);
    if (!flags.isReg() || !flags.isDef() || !flags.isImplicit() || !flags.isDead() ||
        flags.getReg().id() != machine.flags.id()) return false;
    if (!x86_register(dest, regs, target, true) || !x86_register(left, regs, target, false)) return false;
    leaf::Row& row = data.code.rows[data.code.size];
    row.count = 2U;
    if (!x86_lookup(data, left.getReg(), row.input[0])) return false;
    if (opcode == "IMUL32rri" || opcode == "IMUL32rri8") {
        if (dest.isTied() || left.isTied() || !right.isImm()) return false;
        row.input[1] = leaf::literal;
        row.delay = 3U;
    } else if (opcode == "AND32rr" || opcode == "OR32rr" || opcode == "XOR32rr" ||
               opcode == "ADD32rr" || opcode == "SUB32rr" || opcode == "IMUL32rr") {
        if (!dest.isTied() || !left.isTied() || dest.getReg() != left.getReg() ||
            !x86_register(right, regs, target, false) || right.isTied()) return false;
        row.tied_first = true;
        if (!x86_lookup(data, right.getReg(), row.input[1])) return false;
        row.delay = opcode == "IMUL32rr" ? 3U : 1U;
    } else {
        return false;
    }
    data.names[data.count] = Binding{dest.getReg(), leaf::first + data.code.size};
    ++data.count;
    data.instructions[data.code.size] = &inst;
    ++data.code.size;
    return true;
}

[[nodiscard]] bool x86_inspect(MachineFunction& function, IntelLeaf& machine) {
    MachineBasicBlock& block = function.front();
    const TargetRegisterInfo& target = *function.getSubtarget().getRegisterInfo();
    const TargetInstrInfo& info = *function.getSubtarget().getInstrInfo();
    const MachineRegisterInfo& regs = function.getRegInfo();
    const MachineInstr& exit = block.back();
    if (info.getName(exit.getOpcode()) != "RET" || exit.isBundled() || exit.getDebugLoc() ||
        exit.getNumOperands() != 2U || !exit.getOperand(0).isImm() || exit.getOperand(0).getImm() != 0)
        return false;
    if (!x86_registers(function, target, machine)) return false;
    const MachineOperand& result = exit.getOperand(1);
    if (!result.isReg() || !result.isUse() || result.isUndef() ||
        result.getReg().id() != machine.data.hardware[8].id()) return false;
    MachineBasicBlock::iterator cursor = block.begin();
    while (&*cursor != &exit) {
        MachineInstr& inst = *cursor;
        ++cursor;
        if (inst.isBundled() || inst.getDebugLoc() || inst.isDebugInstr() || inst.isTerminator() ||
            inst.mayLoadOrStore() || inst.hasUnmodeledSideEffects()) return false;
        if (inst.isCopy()) {
            if (!x86_copy(inst, machine, regs, target, &*cursor == &exit)) return false;
        } else if (!x86_arithmetic(inst, info.getName(inst.getOpcode()), machine, regs, target)) {
            return false;
        }
    }
    const bool returned = machine.return_copy != nullptr;
    return returned;
}
