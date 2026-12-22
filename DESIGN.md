# STX rescheduler research plan

The analyzer is an offline refactoring instrument. It is never a compulsory build pass. A separate experiment named stx_priroda tests whether a bounded part of LLVM machine code generation can use the same information. The benchmark is a 10% wall-time reduction at equal output requirements. A faster kernel or a smaller function does not establish that result for a compiler.

## Standing architecture requirements

The two outcomes are independent. Record how long the toolchain takes to produce the program, and record the behavior and cost of the emitted program. A shorter build demonstrates a workflow improvement only. A better hot loop demonstrates a program improvement only.

The macro method supplies information that is invisible inside a tiny machine region. It carries evidence about incoming delays, surrounding value lifetimes, downstream loads and predicates, joins, uncertainty, barriers and the work that can proceed during a wait. It also identifies changes to the structure of the computation for a human to make. It does not choose a whole-program instruction order.

The micro method receives those facts and places only the small current region. It must fit the commonly available carried resources of its architecture, including values already occupying registers. Use the same Arm64 contract on small Linux boards and Apple silicon. Use the same x86-64 contract for Intel and AMD. No per-processor selector. Feasibility and avoiding spill regressions matter more than an expensive optimality search. A width or a clock weight is a model assumption. It cannot require a physical core to issue on a particular cycle.

CONT is a possible micro-level technique. The question for it is how to return a shared constraint to the operations responsible for it without trying candidate orders. FIR was raised only as a way to improve CONT itself. It is not a component of the macro analysis, the installed placement engine or the LLVM integration. The prior ready-list comparisons and exhaustive tiny-instance oracle are isolated historical controls.

## Seven steps

1. Define dependencies and observables. Read Clang IR, machine IR and build traces. Inventory where the existing compiler already removed work. Separate data readiness from branch prediction.
2. Build a pure C++ reference and an intentionally serial workload. Test a bounded window, a composable summary and the information transfer to micro placement. Independently study CONT, including whether FIR ideas improve its own response.
3. Release stx_analysis with portable transform, transport, decision and barrier evidence, deployment notes and retained tests. No processor model selection by marketing name.
4. Act on the diagnosis. Preserve the reference, inputs, per-output checks and failures. Compare identical work, alternating order, optimized builds, distributions and static versus executed counts.
5. Apply it to a current clean GUI.Forms revision. Hand the maintainer specific sites, proposed structural changes, hazards, oracle and measurements. Avoid a dependency on a moving worktree.
6. Independently export the facts for stx_priroda. Start at pre-allocation MIR and keep LLVM's verifier, encoding and object writer. Test scheduling and physical allocation separately and jointly. Measure the compiler compiling Clang, then the binaries it emits.
7. Qualify an opt-in compiler integration against the existing toolchain, including the linker and C++ runtime, before expanding it. Prove the admitted rules within a declared model, verify every proposed output, fall back outside that domain, stress correctness and repeat the GUI.Forms comparison. No blanket claim of infallibility.

## The questions

- Predicate resolution. What chain makes a particular condition available? What independent work could run before it? A late predicate need not be unpredictable. A predictable branch can still guard scarce work.
- Transport. Which addresses depend on earlier reads? Which live values, queues and producer layouts make unrelated work wait? Compare early issue with the lifetime it creates.
- Depth. Which edges are inherent, which are conservative, and which can only disappear by changing representation? Moving an instruction cannot shorten a true dependency path.
- Build flow. Which pieces of repeated front-end or backend work can disappear, which measurements are inclusive and which are serial bottlenecks? Investigate sharing only with complete semantic inputs and an invalidation rule.

## Bounded composition

For a fixed boundary of named inputs and outputs, maximum arrival times in an acyclic graph of fixed latencies are max-plus linear. A row records the longest path from each input to one output. Include a zero-time input for constants and a running finish output for internal sinks. Composition takes a maximum over intermediate ports of the sum of two path lengths. It is associative. Costs grow with boundary size, independent of the number of hidden operations. A dependency witness can be kept separately.

This is an exact summary of that observable. A digest of those rows is only an index. Equal rows cannot identify all internal work, pressure or legal schedules. Two independent unit operations and one unit operation can have the same last completion under unbounded issue, yet differ on a single occupied lane. Carrying identities across a cut, tracking memory, and modeling finite resources are additional obligations. If a boundary is too wide, split it or report it. Never infer independence from a collision.

## Scope of the separate CONT study

Observe shared load and return a correction to the operations that contributed. Retain identity. Completion constraints, pressure and transport give different observations. A continuous field by itself does not establish discrete legality. A safe one-sided mechanical return cannot by itself decide which instruction should issue. Measure the cost of the decision as well as the proposed order. Keep filter and physical-contact results in their own study.

## Operating policy

Existing LLVM release sources suffice. Use no full-history checkout. Architecture profiles are shared across CPUs. Inspect both small and large assumed memory costs. A rank that flips with the assumption carries that caveat. Training and held-out measurements must be distinguishable. Retain correctness checks for empty and awkward boundary sizes.
