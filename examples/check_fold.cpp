#include <array>
#include <cstdint>
#include <cstdio>
#include "sequence.hpp"

using Word = std::uint32_t;
extern "C" Word fold(Word a, Word b, Word c, Word d) noexcept;

namespace {
[[nodiscard]] bool check(const Word a, const Word b, const Word c, const Word d) {
    const Word expected = (a * 37U ^ b * 43U) + (c * 53U ^ d * 59U);
    const Word observed = fold(a, b, c, d);
    const bool equal = expected == observed;
    return equal;
}
}

int main() {
    const std::array<Word, 6> terms{0U, 1U, 2U, 0x7fffffffU, 0x80000000U, 0xffffffffU};
    for (const Word a : terms) {
        for (const Word b : terms) {
            for (const Word c : terms) {
                for (const Word d : terms) {
                    if (!check(a,b,c,d)) return 1;
                }
            }
        }
    }
    fixture::Sequence engine(931);
    for (int i = 0; i < 100000; ++i) {
        const Word a = static_cast<Word>(engine.next());
        const Word b = static_cast<Word>(engine.next());
        const Word c = static_cast<Word>(engine.next());
        const Word d = static_cast<Word>(engine.next());
        if (!check(a,b,c,d)) return 1;
    }
    std::puts("101296 matched");
    return 0;
}
