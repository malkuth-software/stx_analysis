#include <cstdint>

using Word = std::uint32_t;

// Deliberately separated from the driver so no inlining can erase the call.
// All operations are defined modulo 2^32.
extern "C" Word fold(const Word a, const Word b, const Word c, const Word d) noexcept {
    const Word first = a * 37U;
    const Word second = b * 43U;
    const Word left = first ^ second;
    const Word third = c * 53U;
    const Word fourth = d * 59U;
    const Word right = third ^ fourth;
    const Word sum = left + right;
    return sum;
}
