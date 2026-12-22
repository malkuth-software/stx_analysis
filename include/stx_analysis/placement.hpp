#pragma once
#include "resources.hpp"
#include <algorithm>
#include <array>
#include <cstdint>

namespace stx_analysis {
constexpr unsigned maximum_rows = 32U;
constexpr unsigned maximum_date = 1000000000U;
enum class Service { none, compute, heavy, read, write };

// Times refer to the enclosing observation. The suffix starts after this
// row finishes. A bit in predecessors refers only to an earlier local row.
struct Operation {
    std::uint32_t predecessors{};
    Service service{Service::none};
    unsigned duration{};
    unsigned arrival{};
    unsigned suffix{};
};

struct Boundary {
    unsigned count{};
    unsigned independent_finish{};
    std::array<Operation, maximum_rows> rows{};
};

struct Placement {
    std::array<unsigned, maximum_rows> issue{};
    unsigned finish{};
};

namespace delivery {
constexpr unsigned resources = 4U;
using Capacity = std::array<unsigned, resources>;
constexpr std::array<Capacity, 5> demand{{
    {0U,0U,0U,0U}, {1U,0U,0U,0U}, {1U,0U,0U,1U},
    {1U,1U,0U,0U}, {1U,1U,1U,0U}
}};

struct Required {
    unsigned id{};
    unsigned ready{};
    unsigned tail{};
};

struct Calendar {
    // Only occupied dates need storage. A gap of a million units occupies
    // exactly as much space as a gap of one.
    std::array<unsigned, maximum_rows> date{};
    std::array<Capacity, maximum_rows> use{};
    unsigned length{};
    Capacity capacity{};
};

[[nodiscard]] inline bool before(const Required& a, const Required& b) {
    if (a.tail != b.tail) {
        const bool longer = a.tail > b.tail;
        return longer;
    }
    if (a.ready != b.ready) {
        const bool sooner = a.ready < b.ready;
        return sooner;
    }
    const bool first_row = a.id < b.id;
    return first_row;
}

[[nodiscard]] inline bool reserve(Calendar& table, const Service service, const unsigned time) {
    const Capacity& units = demand[static_cast<unsigned>(service)];
    unsigned entry = 0;
    while (entry < table.length && table.date[entry] != time) ++entry;
    if (entry >= maximum_rows) return false;
    for (unsigned i = 0; i < resources; ++i) {
        if (table.use[entry][i] + units[i] > table.capacity[i]) return false;
    }
    if (entry == table.length) {
        table.date[entry] = time;
        ++table.length;
    }
    for (unsigned i = 0; i < resources; ++i) table.use[entry][i] += units[i];
    return true;
}

// A rejected date was already occupied. Each step crosses one occupied
// date, so even a very large horizon requires at most count+1 probes.
[[nodiscard]] inline bool supply(Calendar& table, const Service service, unsigned& time) {
    for (unsigned n = 0; n <= table.length; ++n) {
        if (reserve(table, service, time)) return true;
        ++time;
    }
    return false;
}

[[nodiscard]] inline bool deliver(Calendar& table, const Service service, const unsigned earliest, unsigned& time) {
    for (unsigned n = 0; n <= table.length; ++n) {
        if (time < earliest) return false;
        if (reserve(table, service, time)) return true;
        if (time == 0U) return false;
        --time;
    }
    return false;
}
} // namespace delivery

// No candidate loop. Propagate the incoming and outgoing constraints once.
// The containing function must still check register legality and pressure.
// Refusal publishes no partial dates. Neither argument owns dynamic memory.
[[nodiscard]] inline bool project(const Boundary& region, const Resources& model, Placement& out) {
    using namespace delivery;
    const unsigned n = region.count;
    if (n == 0U || n > maximum_rows || region.independent_finish > maximum_date ||
        model.issue == 0U || model.heavy == 0U || model.memory == 0U || model.stores == 0U) return false;
    Calendar table{};
    table.capacity = Capacity{model.issue, model.memory, model.stores, model.heavy};
    std::array<Required, maximum_rows> by_id{};
    for (unsigned i = 0; i < n; ++i) {
        const Operation& row = region.rows[i];
        if (row.duration > 65535U || row.arrival > maximum_date || row.suffix > maximum_date ||
            static_cast<unsigned>(row.service) >= demand.size() || (row.predecessors >> i) != 0U) return false;
        unsigned ready = row.arrival;
        for (unsigned p = 0; p < i; ++p) {
            if ((row.predecessors & (std::uint32_t{1} << p)) != 0U) {
                ready = std::max(ready, by_id[p].ready + region.rows[p].duration);
            }
        }
        by_id[i] = Required{i, ready, row.suffix + row.duration};
    }
    for (unsigned j = n; j > 0U; --j) {
        const unsigned i = j - 1U;
        for (unsigned p = 0; p < i; ++p) {
            if ((region.rows[i].predecessors & (std::uint32_t{1} << p)) != 0U) {
                by_id[p].tail = std::max(by_id[p].tail, by_id[i].tail + region.rows[p].duration);
            }
        }
    }
    std::array<Required, maximum_rows> sequence = by_id;
    std::sort(sequence.begin(), sequence.begin() + n, before);
    Placement answer{};
    answer.finish = region.independent_finish;
    for (unsigned i = 0; i < n; ++i) {
        const unsigned release = by_id[i].ready;
        answer.finish = std::max(answer.finish, release + by_id[i].tail);
        Capacity used{};
        for (unsigned j = 0; j < n; ++j) {
            const Required& next = sequence[j];
            if (next.ready < release) continue;
            const Capacity& units = demand[static_cast<unsigned>(region.rows[next.id].service)];
            for (unsigned k = 0; k < resources; ++k) {
                if (units[k] == 0U) continue;
                const unsigned distance = used[k] / table.capacity[k];
                answer.finish = std::max(answer.finish, release + distance + next.tail);
                ++used[k];
            }
        }
    }
    std::array<unsigned,maximum_rows> end{};
    for (unsigned rank = 0; rank < n; ++rank) {
        const unsigned i = sequence[rank].id;
        const Operation& op = region.rows[i];
        unsigned time = by_id[i].ready;
        for (unsigned p = 0; p < i; ++p) {
            if ((op.predecessors & (std::uint32_t{1} << p)) != 0U) time = std::max(time, end[p]);
        }
        if (op.service != Service::none && op.service != Service::compute) {
            if (!supply(table, op.service, time)) return false;
            answer.issue[i] = time;
        }
        end[i] = time + op.duration;
        if (end[i] + op.suffix > answer.finish) return false;
    }
    for (unsigned k = n; k > 0U; --k) {
        const unsigned i = k - 1U;
        const Operation& op = region.rows[i];
        unsigned due = answer.finish - op.suffix;
        for (unsigned j = k; j < n; ++j) {
            if ((region.rows[j].predecessors & (std::uint32_t{1} << i)) != 0U) {
                due = std::min(due, answer.issue[j]);
            }
        }
        if (op.service != Service::none && op.service != Service::compute) {
            if (end[i] > due) return false;
        } else {
            if (op.duration > due) return false;
            unsigned time = due - op.duration;
            if (!deliver(table, op.service, by_id[i].ready, time)) return false;
            answer.issue[i] = time;
        }
    }
    out = answer;
    return true;
}
}
