#pragma once
// Fixed-width integer leaves. Values 0..7 are W0..W7, 8 means WZR and
// 9 means an unchanged immediate. Every later identity is a row result.
// No memory, flags, aliases, live-outs other than W0, or stack locations.
#include <array>
#include <cstdint>

namespace stx_leaf {
constexpr unsigned limit = 32U;
constexpr unsigned zero = 8U;
constexpr unsigned literal = 9U;
constexpr unsigned first = 10U;
constexpr unsigned scratch_begin = 8U;
constexpr unsigned scratch_end = 16U;

using Bits = std::uint32_t;

struct Row {
    std::array<unsigned, 3> input{};
    unsigned count{};
    unsigned delay{};
    Bits parents{};
    Bits consumers{};
    unsigned height{};
};

struct Program {
    std::array<Row, limit> rows{};
    unsigned size{};
    unsigned arguments{};
};

struct Step {
    unsigned row{};
    unsigned issue{};
    std::array<unsigned, 3> read{};
    unsigned write{};
};

struct Plan {
    std::array<Step, limit> steps{};
    unsigned finish{};
    unsigned peak{};
    unsigned area{};
};

[[nodiscard]] inline Bits bit(const unsigned index) {
    const Bits flag = Bits{1} << index;
    return flag;
}

// Derive the incidence and the distance to exit once. No output escapes on
// rejection. Input identities must be defined before use. Reject dead code.
[[nodiscard]] inline bool prepare(Program& code) {
    if (code.size < 2U || code.size > limit || code.arguments > 8U) return false;
    for (unsigned i = 0; i < code.size; ++i) {
        Row& row = code.rows[i];
        row.parents = 0;
        row.consumers = 0;
        row.height = 0;
        if (row.count == 0U || row.count > 3U || (row.delay != 1U && row.delay != 3U)) return false;
        for (unsigned k = 0; k < row.count; ++k) {
            const unsigned id = row.input[k];
            if (id < first) {
                if (id >= code.arguments && id < zero) return false;
                continue;
            }
            const unsigned parent = id - first;
            if (parent >= i) return false;
            row.parents |= bit(parent);
            code.rows[parent].consumers |= bit(i);
        }
    }
    for (unsigned n = code.size; n > 0U; --n) {
        Row& row = code.rows[n - 1U];
        if (n != code.size && row.consumers == 0U) return false;
        unsigned longest = 0;
        for (unsigned j = n; j < code.size; ++j) {
            if ((row.consumers & bit(j)) != 0U && code.rows[j].height > longest) {
                longest = code.rows[j].height;
            }
        }
        row.height = row.delay + longest;
    }
    return true;
}

enum class Order { source, height, retire };

struct State {
    Bits done{};
    std::array<unsigned, limit> available{};
    std::array<unsigned, limit> location{};
    Bits occupied{};
    unsigned holding{};
    unsigned now{};
    unsigned slots{};
    unsigned multiply{};
};

[[nodiscard]] inline unsigned released(const Program& code, const unsigned row, const Bits done) {
    const Bits inputs = code.rows[row].parents;
    unsigned count = 0;
    for (unsigned j = 0; j < row; ++j) {
        if ((inputs & bit(j)) != 0U && (code.rows[j].consumers & ~done) == bit(row)) ++count;
    }
    return count;
}

[[nodiscard]] inline unsigned ready_at(const Row& row, const State& state, const unsigned current) {
    unsigned earliest = state.now;
    const bool full = state.slots == 4U || (row.delay == 3U && state.multiply != 0U);
    if (full) ++earliest;
    for (unsigned p = 0; p < current; ++p) {
        if ((row.parents & bit(p)) != 0U && state.available[p] > earliest) earliest = state.available[p];
    }
    return earliest;
}

// A bounded proposal. The complete root depends on every admitted row.
// Select among the earliest feasible operations, breaking ties deterministically.
[[nodiscard]] inline bool plan(const Program& code, const Order mode, Plan& out) {
    State state{};
    Plan proposal{};
    for (unsigned k = 0; k < code.size; ++k) {
        unsigned chosen = limit;
        unsigned earliest = 4U * limit;
        unsigned best = 0;
        for (unsigned j = 0; j < code.size; ++j) {
            const Row& row = code.rows[j];
            if ((state.done & bit(j)) != 0U || (row.parents & ~state.done) != 0U) continue;
            const unsigned time = ready_at(row, state, j);
            unsigned priority = row.height;
            switch (mode) {
            case Order::source:
            case Order::height:
                break;
            case Order::retire:
                priority += 2U * released(code, j, state.done);
                break;
            default:
                return false;
            }
            if (time < earliest || (time == earliest && priority > best)) {
                chosen = j;
                earliest = time;
                best = priority;
            }
            if (mode == Order::source) break;
        }
        if (chosen == limit) return false;
        if (state.now != earliest) {
            state.now = earliest;
            state.slots = 0;
            state.multiply = 0;
        }
        const Row& row = code.rows[chosen];
        Step& step = proposal.steps[k];
        step.row = chosen;
        step.issue = earliest;
        state.done |= bit(chosen);
        ++state.slots;
        if (row.delay == 3U) ++state.multiply;
        state.available[chosen] = earliest + row.delay;
        if (state.available[chosen] > proposal.finish) proposal.finish = state.available[chosen];
        for (unsigned j = 0; j < row.count; ++j) {
            const unsigned id = row.input[j];
            step.read[j] = id < first ? id : state.location[id - first];
        }
        // Read all inputs before allowing an in-place last-use overwrite.
        // The mask also collapses a repeated input such as x + x.
        for (unsigned j = 0; j < chosen; ++j) {
            if ((row.parents & bit(j)) == 0U || (code.rows[j].consumers & ~state.done) != 0U) continue;
            state.occupied &= ~bit(state.location[j]);
            --state.holding;
        }
        if (k + 1U == code.size) {
            step.write = 0U;
        } else {
            unsigned reg = scratch_begin;
            while (reg < scratch_end && (state.occupied & bit(reg)) != 0U) ++reg;
            if (reg == scratch_end) return false;
            step.write = reg;
            state.location[chosen] = reg;
            state.occupied |= bit(reg);
            ++state.holding;
        }
        if (state.holding > proposal.peak) proposal.peak = state.holding;
        proposal.area += state.holding;
    }
    if (state.holding != 0U) return false;
    out = proposal;
    return true;
}

// Independent symbolic replay of the physical instructions. Exact value
// identities suffice because this pass never changes opcodes or literals.
[[nodiscard]] inline bool valid(const Program& code, const Plan& proposal) {
    if (code.size < 2U || code.size > limit || code.arguments > 8U) return false;
    std::array<unsigned, scratch_end> contents{};
    contents.fill(first + limit);
    for (unsigned i = 0; i < code.arguments; ++i) contents[i] = i;
    std::array<unsigned, limit> ready{};
    Bits seen = 0;
    unsigned previous = 0;
    unsigned width = 0;
    unsigned multiplies = 0;
    unsigned finish = 0;
    for (unsigned k = 0; k < code.size; ++k) {
        const Step& step = proposal.steps[k];
        if (step.row >= code.size || (seen & bit(step.row)) != 0U) return false;
        const Row& row = code.rows[step.row];
        if (row.count > 3U || step.issue < previous || step.issue > limit * 4U) return false;
        if (step.issue > previous) {
            previous = step.issue;
            width = 0;
            multiplies = 0;
        }
        ++width;
        if (row.delay == 3U) ++multiplies;
        if (width > 4U || multiplies > 1U) return false;
        for (unsigned j = 0; j < row.count; ++j) {
            const unsigned expected = row.input[j];
            const unsigned source = step.read[j];
            if (expected == zero || expected == literal) {
                if (source != expected) return false;
                continue;
            }
            if (source >= scratch_end || contents[source] != expected) return false;
            if (expected >= first) {
                const unsigned parent = expected - first;
                if (parent >= code.size || (seen & bit(parent)) == 0U || ready[parent] > step.issue) return false;
            }
        }
        if (k + 1U == code.size) {
            if (step.row + 1U != code.size || step.write != 0U) return false;
        } else if (step.write < scratch_begin || step.write >= scratch_end) {
            return false;
        }
        contents[step.write] = first + step.row;
        ready[step.row] = step.issue + row.delay;
        if (ready[step.row] > finish) finish = ready[step.row];
        seen |= bit(step.row);
    }
    const bool complete = finish == proposal.finish && contents[0] == first + code.size - 1U;
    return complete;
}

[[nodiscard]] inline bool better(const Plan& left, const Plan& right) {
    if (left.finish != right.finish) {
        const bool sooner = left.finish < right.finish;
        return sooner;
    }
    if (left.peak != right.peak) {
        const bool smaller = left.peak < right.peak;
        return smaller;
    }
    const bool shorter = left.area < right.area;
    return shorter;
}

[[nodiscard]] inline bool choose(Program& code, Plan& out) {
    if (!prepare(code)) return false;
    constexpr std::array<Order, 3> modes{Order::source, Order::height, Order::retire};
    Plan winner{};
    bool found = false;
    for (const Order mode : modes) {
        Plan trial{};
        if (!plan(code, mode, trial)) continue;
        if (!valid(code, trial)) return false;
        if (!found || better(trial, winner)) {
            winner = trial;
            found = true;
        }
    }
    if (found) out = winner;
    return found;
}
}
