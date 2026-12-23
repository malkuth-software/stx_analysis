#pragma once

namespace llvm {
class Module;
class Function;
class MachineBasicBlock;
}
namespace stx_boot {
// The outer code generator owns the scope. There is no instrumentation
// or compiler dependency in the Clang sources being built.
class Scope final {
public:
    Scope();
    ~Scope();
    Scope(const Scope&)=delete;
    Scope& operator=(const Scope&)=delete;
private:
    bool active_{};
};

void reshape(llvm::Module& module);

struct Hints {
    unsigned delay{};
    unsigned output{};
};
[[nodiscard]] Hints machine(const llvm::Function& function,const llvm::MachineBasicBlock* block) noexcept;
void observed(unsigned nodes,unsigned issued,unsigned choices,unsigned departures,
              unsigned signals,bool priced) noexcept;
} // namespace stx_boot
