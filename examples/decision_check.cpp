#include "sequence.hpp"
#include <array>
#include <cstdint>
#include <cstdio>

using Word = std::uint32_t;
extern "C" Word left_gate(Word, Word, Word, Word, const Word*, Word&) noexcept;
extern "C" Word right_gate(Word, Word, Word, Word, const Word*, Word&) noexcept;

int main() {
    std::array<Word, 256> table{};
    fixture::Sequence sequence(71U);
    for (Word& entry : table) entry = sequence.next();
    unsigned left_taken = 0;
    unsigned right_taken = 0;
    for (unsigned k = 0; k < 16384U; ++k) {
        const Word a = sequence.next();
        const Word b = sequence.next();
        const Word c = sequence.next();
        const Word d = sequence.next();
        const Word x = a * b;
        const Word y = c * d;
        const bool choose_x = (table[x % table.size()] & 1U) != 0U;
        const bool choose_y = (table[y % table.size()] & 1U) != 0U;
        const Word expected = x ^ y;
        constexpr Word before = 431U;
        Word left = before;
        Word right = before;
        const Word p = left_gate(a, b, c, d, table.data(), left);
        const Word q = right_gate(a, b, c, d, table.data(), right);
        if (p != expected || q != expected || left != (choose_x ? x : before) ||
            right != (choose_y ? y : before)) return 1;
        left_taken += static_cast<unsigned>(choose_x);
        right_taken += static_cast<unsigned>(choose_y);
    }
    if (left_taken == 0U || right_taken == 0U || left_taken == 16384U || right_taken == 16384U) return 1;
    std::printf("16384 calls each, writes %u %u\n",left_taken,right_taken);
    return 0;
}
