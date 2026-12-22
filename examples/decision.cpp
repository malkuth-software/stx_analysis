#include <cstdint>

using Word = std::uint32_t;

// The current invocation owns the result slot. The input contains 256
// immutable words, disjoint from that slot. Both products are required.
// Only the identity used by the indirect load differs between functions.
extern "C" Word left_gate(const Word a, const Word b, const Word c, const Word d,
                          const Word* table, Word& result) noexcept {
    const Word left = a * b;
    const Word right = c * d;
    const Word gate = table[left & 255U];
    if ((gate & 1U) != 0U) result = left;
    const Word combined = left ^ right;
    return combined;
}

extern "C" Word right_gate(const Word a, const Word b, const Word c, const Word d,
                           const Word* table, Word& result) noexcept {
    const Word left = a * b;
    const Word right = c * d;
    const Word gate = table[right & 255U];
    if ((gate & 1U) != 0U) result = right;
    const Word combined = left ^ right;
    return combined;
}
