#include "walk.hpp"

namespace walk {
namespace {
inline void advance(const Cell* cells, Lane& lane) noexcept {
    const Cell current = cells[lane.cursor];
    lane.cursor = current.next;
    lane.sum += current.payload;
}
}

void serial(const Cell* cells, const std::size_t steps, Batch& batch) noexcept {
    for (Lane& lane : batch) {
        Lane work = lane;
        for (std::size_t i = 0; i < steps; ++i) {
            advance(cells, work);
        }
        lane = work;
    }
}

void striped(const Cell* cells, const std::size_t steps, Batch& batch) noexcept {
    Batch work = batch;
    for (std::size_t i = 0; i < steps; ++i) {
        for (Lane& lane : work) {
            advance(cells, lane);
        }
    }
    batch = work;
}

// Keep two groups of four separate to shorten the intervals between
// producing and consuming the cursor and sum of each active walk.
void quartets(const Cell* cells, const std::size_t steps, Batch& batch) noexcept {
    using Group = std::array<Lane, 4>;
    Group group{};
    static_assert(std::tuple_size_v<Batch> == 2U * std::tuple_size_v<Group>);
    for (std::size_t first = 0; first < batch.size(); first += group.size()) {
        for (std::size_t j = 0; j < group.size(); ++j) group[j] = batch[first + j];
        for (std::size_t i = 0; i < steps; ++i) {
            for (Lane& lane : group) advance(cells, lane);
        }
        for (std::size_t j = 0; j < group.size(); ++j) batch[first + j] = group[j];
    }
}

bool predicate(const Cell* cells, Index cursor, const Index mask, Index& observation) noexcept {
    cursor = cells[cursor].next;
    cursor = cells[cursor].next;
    cursor = cells[cursor].next;
    const Index selected = cells[cursor].payload & mask;
    const bool answer = selected != 0;
    if (answer) observation = cursor;
    return answer;
}
}
