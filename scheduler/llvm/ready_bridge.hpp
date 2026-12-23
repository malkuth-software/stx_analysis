#pragma once

namespace llvm {
class ReadyQueue;
class MachineFunction;
class ScheduleDAGMILive;
class SUnit;
}

namespace stx_llvm {
class Region final {
public:
    explicit Region(llvm::ScheduleDAGMILive& dag);
    ~Region();
    Region(const Region&)=delete;
    Region& operator=(const Region&)=delete;
    void finish();
private:
    llvm::ScheduleDAGMILive& owner_;
    bool active_{};
};

[[nodiscard]] bool suppliesPressure(const llvm::MachineFunction& function) noexcept;
[[nodiscard]] bool owns(const llvm::ScheduleDAGMILive& dag) noexcept;
[[nodiscard]] llvm::SUnit* pick(llvm::ScheduleDAGMILive& dag,llvm::ReadyQueue& available);
void generic(const llvm::ScheduleDAGMILive& dag);
} // namespace stx_llvm
