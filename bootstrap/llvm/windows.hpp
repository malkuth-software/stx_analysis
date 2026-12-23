#pragma once

#include "network.hpp"
#include <stx_priroda/dispatch.hpp>
#include <stx_priroda/residency.hpp>
#include <llvm/ADT/DenseMap.h>
#include <llvm/IR/Instructions.h>
#include <llvm/IR/DataLayout.h>

namespace stx_boot {
using stx_priroda::Site;
using stx_priroda::Bank;
using stx_priroda::dispatch::Lane;
using stx_priroda::dispatch::Service;
using stx_priroda::dispatch::Version;

enum class Kind { fixed, arithmetic, load, store, call };
enum class Phase { anchors, stalls };
struct Op {
    llvm::Instruction* instruction{};
    Kind kind{};
    Service service{};
    Index hint{};
};

struct Metrics {
    Cost regions{};
    Cost sites{};
    Cost groups{};
    Cost changed{};
    Cost displaced{};
    Cost across_calls{};
    Cost moved_calls{};
    Cost choices{};
    Cost fast{};
    Cost padded{};
    Cost constrained{};
    Cost capped{};
};

struct Exposure {
    Cost fast{};
    Cost padded{};
    Index pressure{};
    Index downstream{};
};

[[nodiscard]] Op describe(llvm::Instruction& instruction,const llvm::DataLayout& layout);
[[nodiscard]] bool movable(const llvm::Instruction& instruction);

class Windows final {
public:
    // The list contains one complete block, including its terminator.
    // Each pass repacks only that block, keeping all barriers and SSA.
    [[nodiscard]] Exposure run(std::span<Op> block,Phase phase,Metrics& totals);
private:
    struct Group {
        Index first{};
        Index last{};
        Index dependencies{};
        Index head{absent};
        Index calls{};
    };
    struct Edge {
        Index target{};
        Index next{};
        bool completion{};
    };
    struct Identity {
        Index group{};
        Version value{};
    };
    std::vector<Index> owner_{};
    std::vector<Group> jobs_{};
    std::vector<Edge> edges_{};
    std::vector<stx_priroda::dispatch::ReadyRow> rows_{};
    std::vector<Index> ready_{};
    std::vector<Index> order_{};
    std::vector<Index> loads_{};
    std::vector<Op> sorted_{};
    llvm::DenseMap<const llvm::Value*,Identity> definitions_{};
    stx_priroda::dispatch::Residency ledger_{};

    void partition(std::span<Op> block,Phase phase);
    void edge(Index from,Index to,bool wait);
    void index(std::span<Op> block,Index operands,Phase phase);
    [[nodiscard]] Exposure schedule(Metrics& totals);
    void commit(std::span<Op> block,llvm::Instruction& end,Metrics& totals);
};

struct Sinking {
    Cost branches{};
    Cost delayed{};
    Cost blocks{};
};
void sink(llvm::Function& function,Sinking& totals);
} // namespace stx_boot
