#include "LeafPlan.hpp"
#include <array>
#include <cstdint>
#include <cstdio>
#include "../examples/sequence.hpp"

namespace {
using namespace stx_leaf;
using Word = std::uint32_t;
using Tape = std::array<Word, first + limit>;

// Keep arithmetic separate from the symbolic verifier. Words wrap modulo
// 2^32. Each row is born once, including at the maximum admitted width.
[[nodiscard]] Word calculate(const Word left, const Word right, const unsigned delay) {
    const Word sum = left + right;
    const Word product = left * right;
    const Word result = delay == 3U ? product : sum;
    return result;
}

[[nodiscard]] bool compare(const Program& code, const Plan& plan_data, fixture::Sequence& rng) {
    Tape virtuals{};
    Tape physical{};
    for (unsigned i = 0; i < code.arguments; ++i) {
        const Word word = static_cast<Word>(rng.next());
        virtuals[i] = word;
        physical[i] = word;
    }
    for (unsigned i = 0; i < code.size; ++i) {
        const Row& row = code.rows[i];
        virtuals[first + i] = calculate(virtuals[row.input[0]], virtuals[row.input[1]], row.delay);
    }
    for (unsigned i = 0; i < code.size; ++i) {
        const Step& step = plan_data.steps[i];
        const Row& row = code.rows[step.row];
        physical[step.write] = calculate(physical[step.read[0]], physical[step.read[1]], row.delay);
    }
    const bool same = physical[0] == virtuals[first + code.size - 1U];
    return same;
}

void make_graph(Program& code, fixture::Sequence& rng, const unsigned width) {
    code = Program{};
    code.arguments = 4;
    code.size = width * 2U;
    std::array<unsigned, 16> frontier{};
    unsigned n = width;
    for (unsigned i = 0; i < width; ++i) {
        Row& row = code.rows[i];
        row.count = 2;
        row.input[0] = static_cast<unsigned>(rng.next() % code.arguments);
        row.input[1] = static_cast<unsigned>(rng.next() % code.arguments);
        row.delay = (rng.next() & 1U) != 0U ? 3U : 1U;
        frontier[i] = first + i;
    }
    for (unsigned i = width; i + 1U < code.size; ++i) {
        const unsigned a = static_cast<unsigned>(rng.next() % n);
        --n;
        const unsigned left = frontier[a];
        frontier[a] = frontier[n];
        const unsigned b = static_cast<unsigned>(rng.next() % n);
        Row& row = code.rows[i];
        row.count = 2;
        row.input[0] = left;
        row.input[1] = frontier[b];
        row.delay = (rng.next() & 1U) != 0U ? 3U : 1U;
        frontier[b] = first + i;
    }
    Row& last = code.rows[code.size - 1U];
    last.count = 2;
    last.input[0] = frontier[0];
    last.input[1] = frontier[0];
    last.delay = 1U;
}

[[nodiscard]] bool reject_mutations() {
    Program code{};
    Plan output{};
    if (choose(code, output)) return false;
    code.size = limit + 1U;
    if (choose(code, output)) return false;
    fixture::Sequence rng(91);
    make_graph(code, rng, 3U);
    if (!choose(code, output)) return false;
    code.through = 8U;
    if (choose(code, output)) return false;
    code.through = 0U;
    Plan bad = output;
    bad.steps[0].write = 5;
    if (valid(code, bad)) return false;
    bad = output;
    bad.steps[1].row = bad.steps[0].row;
    if (valid(code, bad)) return false;
    bad = output;
    bad.steps[code.size - 1U].issue = 0U;
    if (valid(code, bad)) return false;
    bad = output;
    bad.steps[code.size - 1U].read[0] = 0U;
    if (valid(code, bad)) return false;
    bad = output;
    ++bad.finish;
    if (valid(code, bad)) return false;
    code.rows[0].input[0] = first;
    if (choose(code, output)) return false;
    return true;
}
}

int main() {
    if (!reject_mutations()) return 1;
    fixture::Sequence rng(741753);
    unsigned accepted = 0;
    unsigned declined = 0;
    for (unsigned i = 0; i < 16384U; ++i) {
        Program code{};
        make_graph(code, rng, 1U + i % 16U);
        Plan result{};
        if (!choose(code, result)) {
            ++declined;
            continue;
        }
        if (!valid(code, result) || !compare(code, result, rng)) return 1;
        ++accepted;
    }
    std::printf("%u verified, %u declined\n", accepted, declined);
    if (accepted == 0U || declined == 0U) return 1;
    return 0;
}
