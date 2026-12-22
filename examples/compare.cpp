// The generated objects export the same five i32 argument ABI. The first
// index selects an internal function. No arrays or callbacks cross the ABI.
#include <array>
#include <cstdint>
#include <cstdio>
#include "sequence.hpp"

using Word = std::uint32_t;
extern "C" Word original(Word index, Word a, Word b, Word c, Word d);
extern "C" Word experimental(Word index, Word a, Word b, Word c, Word d);

namespace {
[[nodiscard]] bool compare(const Word index, const Word a, const Word b, const Word c, const Word d) {
    const Word expected = original(index, a, b, c, d);
    const Word actual = experimental(index, a, b, c, d);
    if (expected == actual) return true;
    std::fprintf(stderr, "differing case %u at %u %u %u %u\n", static_cast<unsigned>(index),
                 static_cast<unsigned>(a), static_cast<unsigned>(b),
                 static_cast<unsigned>(c), static_cast<unsigned>(d));
    return false;
}
}

int main() {
    constexpr std::array<Word, 6> boundaries{0U, 1U, 2U, 0x7fffffffU, 0x80000000U, 0xffffffffU};
    fixture::Sequence rng(1823);
    unsigned total = 0;
    for (Word index = 0; index < 256U; ++index) {
        for (const Word a : boundaries) {
            for (const Word b : boundaries) {
                for (const Word c : boundaries) {
                    for (const Word d : boundaries) {
                        if (!compare(index, a, b, c, d)) return 1;
                        ++total;
                    }
                }
            }
        }
        for (unsigned j = 0; j < 2048U; ++j) {
            const Word a = static_cast<Word>(rng.next());
            const Word b = static_cast<Word>(rng.next());
            const Word c = static_cast<Word>(rng.next());
            const Word d = static_cast<Word>(rng.next());
            if (!compare(index, a, b, c, d)) return 1;
            ++total;
        }
    }
    std::printf("%u matched\n", total);
    return 0;
}
