#pragma once
// Only the standalone host of the comparison selects this branch. Neither
// the control nor its header, layout, or stored state gains a cache.
namespace timing {
inline thread_local bool use_batch = false;

class Choice final {
public:
    explicit Choice(const bool batch) noexcept : old(use_batch) {
        use_batch = batch;
    }
    Choice(const Choice&) = delete;
    Choice& operator=(const Choice&) = delete;
    ~Choice() {
        use_batch = old;
    }
private:
    bool old{};
};
}
