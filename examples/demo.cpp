#include "walk.hpp"
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <numeric>
#include "sequence.hpp"
#include <string_view>
#include <vector>

namespace {
using namespace walk;
using Clock = std::chrono::steady_clock;
using Kernel = decltype(&serial);
using TrialOrder = std::array<std::size_t, 3>;
constexpr std::array<Kernel, 3> kernels{serial, quartets, striped};
constexpr std::array<TrialOrder, 6> sequence{{
    {0, 1, 2}, {2, 1, 0}, {1, 2, 0}, {0, 2, 1}, {2, 0, 1}, {1, 0, 2}
}};

[[nodiscard]] bool number(const std::string_view text, std::size_t& output) {
    const char* const end = text.data() + text.size();
    const std::from_chars_result read = std::from_chars(text.data(), end, output);
    const bool ok = read.ec == std::errc{} && read.ptr == end;
    return ok;
}

[[nodiscard]] double measure(const Kernel kernel, const Cell* cells, const std::size_t count, Batch& batch) {
    const Clock::time_point start = Clock::now();
    kernel(cells, count, batch);
    const Clock::time_point end = Clock::now();
    const std::chrono::duration<double, std::nano> duration = end - start;
    const double elapsed = duration.count();
    return elapsed;
}

[[nodiscard]] int run(const std::size_t count, const std::size_t steps, const std::size_t rounds, const Index seed) {
    std::vector<Cell> cells(count);
    std::vector<Index> order(count);
    std::iota(order.begin(), order.end(), Index{0});
    fixture::Sequence engine(seed);
    // Identical data on both standard libraries. Multiply a 32-bit draw
    // by a range of at most 2^24 in a 64-bit product.
    for (std::size_t i = count; i > 1; --i) {
        const std::uint64_t product = static_cast<std::uint64_t>(engine.next()) * i;
        const std::size_t chosen = static_cast<std::size_t>(product >> 32U);
        std::swap(order[i - 1], order[chosen]);
    }
    for (std::size_t i = 1; i < count; ++i) {
        cells[order[i - 1]].next = order[i];
    }
    cells[order.back()].next = order.front();
    for (Cell& cell : cells) {
        cell.payload = static_cast<Index>(engine.next());
    }
    Batch initial{};
    for (std::size_t i = 0; i < initial.size(); ++i) {
        initial[i].cursor = order[i * count / initial.size()];
    }
    // Independent oracle. Walk the generating permutation itself, without
    // following a single successor pointer in the tested data structure.
    Batch reference{};
    for (std::size_t lane = 0; lane < reference.size(); ++lane) {
        const std::size_t offset = lane * count / reference.size();
        reference[lane].cursor = order[(offset + steps) % count];
        for (std::size_t i = 0; i < steps; ++i) {
            const Index key = order[(offset + i) % count];
            reference[lane].sum += cells[key].payload;
        }
    }
    Index observation = 0xffffffffU;
    const bool decision = predicate(cells.data(), initial.front().cursor, 1U, observation);
    const Index target = order[3U % count];
    const bool expected_decision = (cells[target].payload & 1U) != 0U;
    const Index expected_observation = expected_decision ? target : 0xffffffffU;
    if (decision != expected_decision || observation != expected_observation) {
        std::fputs("predicate differs\n", stderr);
        return 1;
    }
    std::printf("cells,steps,seed,round,serial_ns,quartets_ns,striped_ns,checksum,predicate\n");
    for (std::size_t trial = 0; trial <= rounds; ++trial) {
        std::array<Batch, 3> results{initial, initial, initial};
        std::array<double, 3> times{};
        const TrialOrder& permutation = sequence[trial % sequence.size()];
        for (const std::size_t key : permutation) {
            times[key] = measure(kernels[key], cells.data(), steps, results[key]);
        }
        std::uint64_t checksum = 0;
        for (std::size_t j = 0; j < reference.size(); ++j) {
            const Lane expected = reference[j];
            for (const Batch& result : results) {
                if (result[j].cursor != expected.cursor || result[j].sum != expected.sum) {
                    std::fputs("different results\n", stderr);
                    return 1;
                }
            }
            checksum += expected.sum;
        }
        if (trial == 0) continue;
        std::printf("%zu,%zu,%u,%zu,%.0f,%.0f,%.0f,%" PRIu64 ",%d\n", count, steps, static_cast<unsigned>(seed),
                    trial, times[0], times[1], times[2],
                    checksum, static_cast<int>(decision));
    }
    return 0;
}
}

int main(const int argc, char** argv) {
    std::size_t cells = 262144;
    std::size_t steps = 32768;
    std::size_t rounds = 12;
    std::size_t seed = 717;
    if (argc > 5 || (argc > 1 && !number(argv[1], cells)) || (argc > 2 && !number(argv[2], steps)) ||
        (argc > 3 && !number(argv[3], rounds)) || (argc > 4 && !number(argv[4], seed)) ||
        cells == 0 || cells > 16777216 || steps > 16777216 || rounds == 0 || rounds > 1000 || seed > 0xffffffffU) {
        std::fputs("usage: walk [cells 1..2^24] [steps 0..2^24] [rounds 1..1000] [seed uint32]\n", stderr);
        return 2;
    }
    try {
        const int result = run(cells, steps, rounds, static_cast<walk::Index>(seed));
        return result;
    } catch (const std::bad_alloc&) {
        std::fputs("allocation failed\n", stderr);
        return 2;
    }
}
