#pragma once
#include "snapshot.hpp"
#include <gui_forms/controls/property_list.hpp>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <stdexcept>
#include <vector>

namespace timing {
using namespace gui_forms;
using Clock = std::chrono::steady_clock;
using Items = std::vector<PropertyList::Item>;

[[nodiscard]] bool same_geometry(const PartGeometry& a, const PartGeometry& b) {
    // Public equality intentionally omits the class's drawn facts.
    const bool same = a == b && a.drawn == b.drawn && a.drawn_states == b.drawn_states;
    return same;
}

[[nodiscard]] bool same_item(const PropertyList::Item& a, const PropertyList::Item& b) {
    if (a.index != b.index || a.stable_id != b.stable_id) return false;
    const PropertyList::ItemStates& left = a.states;
    const PropertyList::ItemStates& right = b.states;
    if (left.open != right.open || left.closed != right.closed || left.invalid != right.invalid ||
        left.read_only != right.read_only || left.disabled != right.disabled ||
        left.group_header != right.group_header) return false;
    const PropertyList::ItemParts& x = a.parts;
    const PropertyList::ItemParts& y = b.parts;
    const bool same = same_geometry(x.group_header, y.group_header) &&
                      same_geometry(x.group_expander, y.group_expander) &&
                      same_geometry(x.group_title, y.group_title) &&
                      same_geometry(x.property_row, y.property_row) &&
                      same_geometry(x.property_name, y.property_name) &&
                      same_geometry(x.property_value, y.property_value) &&
                      same_geometry(x.row_expander, y.row_expander) &&
                      same_geometry(x.validation, y.validation) &&
                      same_geometry(x.row_divider, y.row_divider);
    return same;
}

[[nodiscard]] std::int64_t capture(const PropertyList& list, const bool batch, Items& out) {
    const Choice select(batch);
    const Clock::time_point start = Clock::now();
    out = list.realized_items();
    const Clock::time_point end = Clock::now();
    const std::chrono::nanoseconds duration = std::chrono::duration_cast<std::chrono::nanoseconds>(end - start);
    const std::int64_t value = duration.count();
    return value;
}

void check_items(const PropertyList& list, const unsigned groups, const unsigned rows, const bool nested,
                 const char* state) {
    for (unsigned i = 0; i <= 12U; ++i) {
        Items baseline{};
        Items candidate{};
        std::int64_t a = 0;
        std::int64_t b = 0;
        if (i % 2U == 0U) {
            a = capture(list, false, baseline);
            b = capture(list, true, candidate);
        } else {
            b = capture(list, true, candidate);
            a = capture(list, false, baseline);
        }
        if (baseline.size() != candidate.size()) throw std::logic_error("snapshot size differs");
        for (std::size_t k = 0; k < baseline.size(); ++k) {
            if (!same_item(baseline[k], candidate[k])) throw std::logic_error("snapshot data differs");
        }
        if (i == 0U) continue;
        std::printf("%u,%u,%d,%s,%u,%zu,%" PRId64 ",%" PRId64 "\n",
                    groups, rows, static_cast<int>(nested), state, i, baseline.size(), a, b);
    }
}
}
