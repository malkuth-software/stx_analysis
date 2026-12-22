// Optional GUI.Forms consumer. Measure a complete inspection of the visible
// identities in a stable, fully populated list. No mutation or callback is
// permitted while the caller holds a span of groups. All outputs own text.
#include <gui_forms/controls/property_list.hpp>
#include <array>
#include <charconv>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <memory>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>
#ifdef STX_COMPARE_ITEMS
#include "check_items.hpp"
#endif

namespace {
using namespace gui_forms;
using Ids = std::vector<std::string>;
using Groups = std::vector<PropertyGroupSpec>;
using Clock = std::chrono::steady_clock;

struct Shape {
    unsigned groups{};
    unsigned rows{};
    bool nested{};
};

[[nodiscard]] std::string identity(const char lead, const unsigned index) {
    std::array<char, 16> digits{};
    const std::to_chars_result text = std::to_chars(digits.data(), digits.data() + digits.size(), index);
    if (text.ec != std::errc{}) throw std::logic_error("fixture index");
    std::string result(1, lead);
    result.append(digits.data(), text.ptr);
    return result;
}

// Input sizes are fixed by the driver below. Rebuild parent links in each
// group. A later group or row shares no stable identity with an earlier one.
void populate(const Shape shape, Groups& groups) {
    groups.clear();
    groups.reserve(shape.groups);
    for (unsigned g = 0; g < shape.groups; ++g) {
        PropertyGroupSpec group{};
        group.stable_id = identity('g', g);
        group.title = group.stable_id;
        group.rows.reserve(shape.rows);
        for (unsigned i = 0; i < shape.rows; ++i) {
            PropertyRowSpec row{};
            row.stable_id = identity('r', g * shape.rows + i);
            row.name = row.stable_id;
            row.value = "sample";
            row.enabled = i % 3U != 2U;
            if (i % 5U == 4U) row.validation_message = "invalid";
            if (shape.nested) {
                // A depth-two child and a later sibling both read prior rows.
                const unsigned local = i % 4U;
                row.expandable = local < 2U;
                row.expanded = row.expandable;
                if (local != 0U) {
                    const unsigned root = i - local;
                    const unsigned parent = local == 2U ? root + 1U : root;
                    row.parent_id = group.rows[parent].stable_id;
                    row.depth = local == 2U ? 2U : 1U;
                }
            }
            group.rows.push_back(std::move(row));
        }
        groups.push_back(std::move(group));
    }
}

#ifndef STX_COMPARE_ITEMS
void indexed(const PropertyList& list, Ids& out) {
    out.clear();
    const std::size_t count = list.realized_item_count();
    for (std::size_t i = 0; i < count; ++i) out.push_back(list.realized_item_stable_id(i));
}

void batch(const PropertyList& list, Ids& out) {
    out.clear();
    // Validated property groups guarantee that every parent appears earlier
    // in this group. Never retain an ID view beyond this read. Charge the
    // allocation and construction of the parent table to every invocation.
    const std::span<const PropertyGroupSpec> groups = list.groups();
    std::unordered_map<std::string_view, bool> open{};
    for (const PropertyGroupSpec& group : groups) {
        out.push_back(group.stable_id);
        if (!group.expanded) continue;
        open.clear();
        for (const PropertyRowSpec& row : group.rows) {
            const bool visible = row.parent_id.empty() || open.at(row.parent_id);
            if (row.expandable) open.emplace(row.stable_id, visible && row.expanded);
            if (visible) out.push_back(row.stable_id);
        }
    }
}

using Reader = decltype(&indexed);
[[nodiscard]] std::int64_t measure(const Reader reader, const PropertyList& list, Ids& out) {
    const Clock::time_point start = Clock::now();
    reader(list, out);
    const Clock::time_point finish = Clock::now();
    const std::chrono::nanoseconds elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(finish - start);
    const std::int64_t value = elapsed.count();
    return value;
}

void compare(const PropertyList& list, const Shape shape, const char* state) {
    Ids first{};
    Ids second{};
    const std::size_t bound = shape.groups * (shape.rows + 1U);
    first.reserve(bound);
    second.reserve(bound);
    for (unsigned i = 0; i <= 12U; ++i) {
        std::int64_t direct = 0;
        std::int64_t grouped = 0;
        if (i % 2U == 0U) {
            direct = measure(indexed, list, first);
            grouped = measure(batch, list, second);
        } else {
            grouped = measure(batch, list, second);
            direct = measure(indexed, list, first);
        }
        if (first != second) throw std::logic_error("visible ID order disagrees");
        if (i == 0U) continue;
        std::printf("%u,%u,%d,%s,%u,%zu,%" PRId64 ",%" PRId64 "\n",
                    shape.groups, shape.rows, static_cast<int>(shape.nested), state, i, first.size(), direct, grouped);
    }
}

#else
void compare(const PropertyList& list, const Shape shape, const char* state) {
    timing::check_items(list, shape.groups, shape.rows, shape.nested, state);
}
#endif

void trial(const Shape shape) {
    Groups groups{};
    populate(shape, groups);
    const std::shared_ptr<PropertyList> list = make_control<PropertyList>(StableId("measure"));
    (*list).set_groups(std::move(groups));
    (*list).arrange(Rect{0.0, 0.0, 640.0, 480.0});
    compare(*list, shape, "expanded");
    if (shape.nested) {
        if (!(*list).set_row_expanded("r0", false)) throw std::logic_error("row collapse");
        compare(*list, shape, "row-closed");
        if (!(*list).set_row_expanded("r0", true)) throw std::logic_error("row expand");
    }
    if (!(*list).set_group_expanded("g0", false)) throw std::logic_error("group collapse");
    compare(*list, shape, "group-closed");
    (*list).dispose();
}
}

int main() {
    try {
        std::puts("groups,rows_per_group,nested,state,round,items,indexed_ns,batch_ns");
        constexpr std::array<Shape, 5> cases{{
            {1U, 4U, false}, {4U, 8U, true}, {8U, 16U, false}, {8U, 16U, true}, {16U, 16U, true}
        }};
        for (const Shape shape : cases) trial(shape);
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "%s\n", error.what());
        return 1;
    }
}
