#pragma once
// Operation identities are independent of register assignment. IDs 0..7
// name inputs, 8 is the zero operand and 9 is an unchanged immediate.
#include <stx_analysis/placement.hpp>
#include <algorithm>
#include <array>
#include <cstdint>

namespace stx_leaf {
constexpr unsigned limit = stx_analysis::maximum_rows;
constexpr unsigned zero = 8U;
constexpr unsigned literal = 9U;
constexpr unsigned first = 10U;
constexpr unsigned scratch_begin = 8U;
constexpr unsigned scratch_end = 16U;
constexpr unsigned horizon = 3U * limit + 1U;
using Bits = std::uint32_t;

enum class Architecture { arm64, x86_64 };

struct Row {
    std::array<unsigned, 3> input{};
    unsigned count{};
    unsigned delay{};
    Bits parents{};
    Bits consumers{};
    bool tied_first{};
};

struct Program {
    std::array<Row, limit> rows{};
    unsigned size{};
    unsigned arguments{};
    Architecture architecture{Architecture::arm64};
    // Live registers owned by surrounding code. The current whole-leaf
    // adapter admits no external live ranges and sets this to zero.
    unsigned through{};
    std::array<Bits, 8> argument_reads{};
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
    unsigned peak_scratch{};
    unsigned area{};
};

[[nodiscard]] inline Bits bit(const unsigned index) {
    const Bits flag = Bits{1} << index;
    return flag;
}

[[nodiscard]] inline bool prepare(Program& code) {
    if (code.size < 2U || code.size > limit || code.arguments > 8U || code.through > 8U) return false;
    if (code.architecture == Architecture::x86_64 && code.arguments > 4U) return false;
    code.argument_reads.fill(0U);
    for (unsigned i = 0; i < code.size; ++i) {
        Row& row = code.rows[i];
        row.parents = 0;
        row.consumers = 0;
        if (row.count == 0U || row.count > 3U || (row.delay != 1U && row.delay != 3U)) return false;
        for (unsigned k = 0; k < row.count; ++k) {
            const unsigned id = row.input[k];
            if (id < first) {
                if (id >= code.arguments && id < zero) return false;
                if (id < code.arguments) code.argument_reads[id] |= bit(i);
                continue;
            }
            const unsigned parent = id - first;
            if (parent >= i) return false;
            row.parents |= bit(parent);
            Row& source = code.rows[parent];
            source.consumers |= bit(i);
        }
    }
    for (unsigned n = code.size; n > 0U; --n) {
        Row& row = code.rows[n - 1U];
        if (n != code.size && row.consumers == 0U) return false;
    }
    return true;
}

using Dates = stx_analysis::Placement;

[[nodiscard]] inline bool place(const Program& code, const stx_analysis::Resources& contract, Dates& dates) {
    stx_analysis::Boundary facts{};
    facts.count = code.size;
    for (unsigned i = 0; i < code.size; ++i) {
        const Row& source = code.rows[i];
        stx_analysis::Operation& local = facts.rows[i];
        local.predecessors = source.parents;
        local.duration = source.delay;
        local.service = source.delay == contract.multiply_cost
            ? stx_analysis::Service::heavy : stx_analysis::Service::compute;
    }
    const bool placed = stx_analysis::project(facts, contract, dates);
    return placed;
}

struct Allocation {
    std::array<unsigned, limit> location{};
    Bits occupied{};
    unsigned holding{};
    unsigned arguments{};
    unsigned held{};
    Bits done{};
};

[[nodiscard]] inline bool assign(const Program& code, const stx_analysis::Resources& contract,
                                 const Dates& dates, Plan& plan) {
    const bool x86 = code.architecture == Architecture::x86_64;
    Allocation state{};
    state.arguments = code.arguments;
    state.held = code.through + code.arguments;
    if (state.held > contract.integer_live) return false;
    plan.peak = state.held;
    plan.finish = dates.finish;
    Bits return_path = 0;
    if (x86) {
        // The ABI fixes the return in EAX. Propagate that fact backwards
        // through tied two-address definitions, avoiding a final move.
        unsigned j = code.size - 1U;
        return_path |= bit(j);
        while (code.rows[j].tied_first) {
            const unsigned input = code.rows[j].input[0];
            if (input < first) return false;
            j = input - first;
            return_path |= bit(j);
        }
    }
    // In x86 mode slots 8, 9 and 10 are EAX, R10D and R11D. Slots 11..14
    // alias the argument registers and become free at their final reads.
    if (x86) {
        for (unsigned i = 0; i < code.arguments; ++i) state.occupied |= bit(11U + i);
    }
    unsigned position = 0;
    for (unsigned tick = 0; tick < dates.finish; ++tick) {
        for (unsigned i = 0; i < code.size; ++i) {
            if (dates.issue[i] != tick) continue;
            const Row& row = code.rows[i];
            Step& step = plan.steps[position];
            step.row = i;
            step.issue = tick;
            ++position;
            state.done |= bit(i);
            for (unsigned a = 0; a < row.count; ++a) {
                const unsigned id = row.input[a];
                step.read[a] = id < first ? id : state.location[id - first];
            }
            for (unsigned a = 0; a < code.arguments; ++a) {
                const Bits uses = code.argument_reads[a];
                if ((uses & bit(i)) == 0U || (uses & ~state.done) != 0U) continue;
                --state.arguments;
                if (x86) state.occupied &= ~bit(11U + a);
            }
            for (unsigned j = 0; j < i; ++j) {
                if ((row.parents & bit(j)) == 0U || (code.rows[j].consumers & ~state.done) != 0U) continue;
                state.occupied &= ~bit(state.location[j]);
                --state.holding;
            }
            const unsigned end = x86 ? 11U + code.arguments : scratch_end;
            if (!x86 && position == code.size) {
                step.write = 0U;
            } else {
                unsigned reg = scratch_begin;
                if (row.tied_first) {
                    if (!x86 || row.input[0] < first) return false;
                    reg = step.read[0];
                } else {
                    if (x86 && (return_path & bit(i)) == 0U) ++reg;
                    while (reg < end && (state.occupied & bit(reg)) != 0U) ++reg;
                }
                if (x86 && (return_path & bit(i)) != 0U && reg != scratch_begin) return false;
                if (reg >= end || (state.occupied & bit(reg)) != 0U) return false;
                step.write = reg;
                state.location[i] = reg;
                state.occupied |= bit(reg);
                ++state.holding;
            }
            const unsigned terminal = !x86 && position == code.size ? 1U : 0U;
            state.held = code.through + state.arguments + state.holding + terminal;
            if (state.held > contract.integer_live) return false;
            if (state.held > plan.peak) plan.peak = state.held;
            if (state.holding > plan.peak_scratch) plan.peak_scratch = state.holding;
            plan.area += state.held;
        }
    }
    const bool complete = position == code.size && state.holding == (x86 ? 1U : 0U);
    return complete;
}

// Replay value identities separately from allocation. No instruction may
// overwrite an input until every required read of that identity has happened.
[[nodiscard]] inline bool valid(const Program& code, const Plan& proposal) {
    if (code.size < 2U || code.size > limit || code.arguments > 8U) return false;
    const bool x86 = code.architecture == Architecture::x86_64;
    const stx_analysis::Resources& contract = x86 ? stx_analysis::x86_64 : stx_analysis::arm64;
    if (x86 && code.arguments > 4U) return false;
    if (code.through > contract.integer_live || proposal.peak > contract.integer_live) return false;
    std::array<unsigned, scratch_end> contents{};
    contents.fill(first + limit);
    for (unsigned i = 0; i < code.arguments; ++i) contents[i] = i;
    std::array<unsigned, limit> ready{};
    Bits seen = 0;
    unsigned previous = 0;
    unsigned width = 0;
    unsigned multiplies = 0;
    unsigned finish = 0;
    unsigned peak = code.through + code.arguments;
    unsigned area = 0;
    for (unsigned k = 0; k < code.size; ++k) {
        const Step& step = proposal.steps[k];
        if (step.row >= code.size || (seen & bit(step.row)) != 0U) return false;
        const Row& row = code.rows[step.row];
        if (row.count > 3U || step.issue < previous || step.issue >= horizon) return false;
        if (step.issue > previous) {
            previous = step.issue;
            width = 0;
            multiplies = 0;
        }
        ++width;
        if (row.delay == contract.multiply_cost) ++multiplies;
        if (width > contract.issue || multiplies > contract.heavy) return false;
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
        if (row.tied_first && step.write != step.read[0]) return false;
        if (k + 1U == code.size && step.row + 1U != code.size) return false;
        if (x86 && k + 1U == code.size && step.write != scratch_begin) return false;
        if (!x86 && k + 1U == code.size) {
            if (step.write != 0U) return false;
        } else if (step.write < scratch_begin || step.write >= (x86 ? 11U + code.arguments : scratch_end)) {
            return false;
        }
        if (x86 && step.write >= 11U) contents[step.write - 11U] = first + limit;
        contents[step.write] = first + step.row;
        ready[step.row] = step.issue + row.delay;
        if (ready[step.row] > finish) finish = ready[step.row];
        seen |= bit(step.row);
        unsigned held = code.through;
        for (unsigned j = 0; j < code.arguments; ++j) {
            const Bits uses = code.argument_reads[j];
            if (uses == 0U || (uses & ~seen) != 0U) ++held;
        }
        for (unsigned j = 0; j < code.size; ++j) {
            if ((seen & bit(j)) == 0U) continue;
            if ((code.rows[j].consumers & ~seen) != 0U || j + 1U == code.size) ++held;
        }
        if (held > peak) peak = held;
        area += held;
    }
    const bool complete = finish == proposal.finish && peak == proposal.peak && area == proposal.area;
    return complete;
}

// One forward supply calculation and one backward delivery. A conflict
// keeps the original function. No fallback candidate is tried.
[[nodiscard]] inline bool choose(Program& code, Plan& out) {
    if (!prepare(code)) return false;
    if (code.architecture != Architecture::arm64 && code.architecture != Architecture::x86_64) return false;
    const stx_analysis::Resources& contract = code.architecture == Architecture::arm64
        ? stx_analysis::arm64 : stx_analysis::x86_64;
    Dates dates{};
    if (!place(code,contract,dates)) return false;
    Plan proposal{};
    if (!assign(code,contract,dates,proposal) || !valid(code,proposal)) return false;
    out = proposal;
    return true;
}
}
