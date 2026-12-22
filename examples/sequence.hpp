#pragma once
#include <cstdint>

// Reproducible fixture data only. A xorshift32 sequence with fixed-width
// operations. Zero selects a fixed nonzero initial state.
namespace fixture {
class Sequence {
public:
    explicit Sequence(const std::uint32_t seed) noexcept : state(seed == 0U ? 1U : seed) {}

    [[nodiscard]] std::uint32_t next() noexcept {
        state ^= state << 13U;
        state ^= state >> 17U;
        state ^= state << 5U;
        return state;
    }

private:
    std::uint32_t state{};
};
}
