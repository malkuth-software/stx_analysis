#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace walk {
using Index = std::uint32_t;
struct Cell {
    Index next{};
    Index payload{};
};
struct Lane {
    Index cursor{};
    Index sum{};
};
using Batch = std::array<Lane, 8>;

// The caller supplies a disjoint batch and a closed successor permutation.
// For every reachable cursor i, cells[i].next is a valid cursor.
// No other thread writes cells. The sum is modulo 2^32 in each lane.
void serial(const Cell* cells, std::size_t steps, Batch& batch) noexcept;
void quartets(const Cell* cells, std::size_t steps, Batch& batch) noexcept;
void striped(const Cell* cells, std::size_t steps, Batch& batch) noexcept;
// The output is disjoint from the cells and is written only on a match.
bool predicate(const Cell* cells, Index cursor, Index mask, Index& observation) noexcept;
}
