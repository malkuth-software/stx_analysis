# What the numbers mean

## Three separate observations

1. The optimized LLVM IR identifies producer and consumer sites. Each basic block is a straight-line region. Arguments, constants and facts outside the cut are treated as already available. A use that crosses the cut is tallied when an instruction definition exists. Each function is counted per translation unit, including repeated template definitions.
2. A diagnostic build records the first invocation of one separately compiled single-threaded leaf. The only runtime hooks mark block entries and ordinary load and store addresses. Replay validates entry, successors, return, site sequence, and simultaneous PHI assignment. The executed sites between markers come from the IR. A value belongs to a specific dynamic definition, even in a loop. A malformed, truncated or over-budget trace fails. Supply events and facts from the same build. There is no binary identity in the address stream.
3. Timings come from a separate uninstrumented executable. A traced call changes code generation and overhead. The recorder has a dedicated stderr sink and terminates that isolated process on overflow or an I/O failure. No code or recorder runs inside a production application.

Only the selected returning leaf may be instrumented. Its declarations in the driver must permit side effects. No other calls, unwinding, recursion or concurrent invocations are admitted. LLVM assumptions are left intact. Use the tool on trusted, well-defined programs. The trace follows the committed IR path. It cannot recover wrong-path operations, a branch predictor miss, cache hits or clock cycles. The issue of independent arithmetic while a prior load is outstanding does not by itself imply a branch prediction.

## Dependency edges

The exported nodes are in topological order. `data` contains operand edges, `memory` contains ordering edges, `deps` includes both and opaque barriers. `guard` names the last unresolved path decision within the window, represented by its issuing site. `cut` counts known external operand uses. Addresses in static mode may alias. Observed memory uses half-open byte intervals split at endpoints. A read follows the most recent write of each covered interval. A write follows those writes and all intervening reads. Consecutive reads do not serialize each other. The history clears at opaque barriers which themselves follow all outstanding work. Atomics, volatile accesses, calls, scalable accesses and unsupported address spaces are conservative boundaries. Object labels describe underlying IR bases. A shared label is insufficient to establish aliasing or distinctness.

A window has 1 to 4,096 events. The default is 512. A partial tail after a full window is anchored at the last event and can overlap the previous window. Report distinct sites separately from window memberships. Event input is capped at one million markers and five million expanded operations. Region edges and dynamic interval visits are each capped at 262,144. Raw traces must stay private. An IR input file is capped at 512 MiB, an individual definition at 500,000 sites and four million operands, and a JSONL row at 64 MiB on ingestion. A failure can leave partial scratch output. Discard it before retrying.

## Time and pressure

| Class | Relative cost |
|---|---:|
| PHI, assumption | 0 |
| Address, integer or floating transform, decision, jump | 1 |
| Unknown barrier, bookkeeping charge only | 1 |
| Store | 2 |
| Multiply | 3 |
| Load, default | 8 |
| Divide, remainder | 12 |

Transport counts reads and writes. Transform includes address production. Decisions and opaque boundaries stay separate. Work sums costs. Span is the maximum weighted dependency path, with all live-ins ready at zero and no issue limit. The split on an equal-length critical path is one witness. The guarded version also waits for preceding predicates. Neither span includes a branch penalty. Predicate readiness is the latest completion among branch conditions and selects, with the decision charge included. Operand load depth counts reads connected through SSA use, including value flow. It does not count unrelated memory-order edges as pointer chasing. Peak live values counts local definitions from production through their last local use. It excludes live-ins, live-outs, vector widths and physical allocation. A spill slot in post-allocation MIR is still distinct from a dynamic spill event.

The scheduling probe charges at least one slot per IR node, even for zero-cost bookkeeping. The generic issue budget is four operations per tick including at most two memory and one multiply/divide start. These are broad assumptions. The local result budget is a diagnostic pressure limit. A candidate above it is excluded from the recommendation. The research AArch64 integer leaf has exactly eight permitted scratch registers. The analyzer never interprets an observed memory relation as permission to change the program.

## Exact summaries

For fixed latencies and unlimited issue, each output row stores the longest delay from each input. A constant-zero port handles independent origins. A running finish port keeps internal sinks. Add delays along a connection and take the maximum at a join. Max distributes over addition of a fixed delay. Concatenation by this rule is associative and preserves earliest output times. Names on both sides of a boundary must match exactly. Row count follows the live interface. The algorithm refuses a frontier wider than the configured limit. It never treats a digest match as an equivalence proof.

For constrained issue the exact solver retains more information. An issued-set mask determines which results remain live. The remaining readiness offsets, issue capacities already spent this tick, remaining drain time, and peak so far form the rest of the key. For two identical keys every suffix sees identical resource availability up to time translation. Keep the earlier prefix. When time ties, keep the smaller accumulated live count. Peak stays in the key because a later peak can erase an earlier advantage.

For a fixed order a left shift to the earliest legal tick cannot delay any later operation under the one-tick reservation model. Moving an issuer earlier frees its old slot, preserves order, and can only advance operand availability. The exact search can therefore issue one ready operation at a time at its earliest tick. A branch is pruned only for register excess or an admissible lower bound on the lexicographic objective of finish, peak, then summed live values. The critical path of the remaining operations and the drain time already owed provide the finish bound. Completed prefixes supply lower bounds on peak and area. The procedure remains exponential in the worst case. It stops after the requested transition budget. `limit` carries no optimality claim. A verified incumbent is still useful.

## What an order does not authorize

The inspector does not establish language-level reordering legality, global alias freedom, execution frequency, cross-thread effects, fault equivalence or interchangeable floating-point expressions. Review those separately. The machine leaf removes these questions by restricting the operation set to side-effect-free 32-bit integer instructions, testing the register identity at every read and declining all unrecognized shapes.
