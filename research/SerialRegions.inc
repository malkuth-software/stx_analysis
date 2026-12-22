// Included once in MachineScheduler.cpp after using namespace llvm.
// Fail closed. Only avoid building a graph if the original region is
// already a single mandatory data chain. No instruction is moved here.
namespace {
cl::opt<bool> StxSerialRegions("stx-serial-regions", cl::Hidden, cl::init(false),
                              cl::desc("Avoid solving already ordered pre-RA chains"));
cl::opt<bool> StxCountRegions("stx-count-regions", cl::Hidden, cl::init(false),
                             cl::desc("Write region decisions to stderr"));

[[nodiscard]] bool stxOrdered(MachineBasicBlock::iterator begin,
                              const MachineBasicBlock::iterator end, unsigned count) {
    if (count < 2U || count > 16U) return false;
    Register preceding{};
    unsigned visited = 0;
    for (MachineBasicBlock::iterator cursor = begin; cursor != end; ++cursor) {
        const MachineInstr& instruction = *cursor;
        if (instruction.isBundled() || instruction.isDebugOrPseudoInstr() ||
            instruction.isCall() || instruction.isTerminator() || instruction.isInlineAsm() ||
            instruction.hasUnmodeledSideEffects() || instruction.getNumOperands() == 0U) return false;
        if (visited != 0U) {
            bool required = false;
            for (const MachineOperand& operand : instruction.operands()) {
                if (!operand.isReg() || !operand.isUse() || operand.isUndef() ||
                    operand.getSubReg() != 0U || operand.isImplicit()) continue;
                if (operand.getReg() == preceding) {
                    required = true;
                    break;
                }
            }
            if (!required) return false;
        }
        ++visited;
        if (visited == count) continue;
        const MachineOperand& result = instruction.getOperand(0);
        if (!result.isReg() || !result.isDef() || result.isImplicit() ||
            result.getSubReg() != 0U || result.isDead() || !result.getReg().isVirtual()) return false;
        preceding = result.getReg();
    }
    const bool complete = visited == count;
    return complete;
}
} // namespace
