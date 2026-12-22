# STX rescheduler research plan

The analyzer is an offline refactoring instrument. It is never a compulsory build pass. A separate experiment named stx_priroda tests whether a bounded part of LLVM machine code generation can use the same information. The benchmark is a 10% wall-time reduction at equal output requirements. A faster kernel or a smaller function does not establish that result for a compiler.

## Seven steps

1. Define dependencies and observables. Read Clang IR, machine IR and build traces. Inventory where the existing compiler already removed work. Separate data readiness from branch prediction.
2. Build a pure C++ reference and an intentionally serial workload. Test a bounded window, a composable summary and the CONT idea against independently checked schedules. Investigate whether FIR-style polynomial filtering helps with relaxation.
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

## CONT and ordering

Use an observation of contention, then return a correction to the operations which contributed. Retain identity. Completion constraints, pressure and transport give different observations. Any relaxed field is advisory. Only ready operations can issue. An independent checker must enforce all modeled precedences, capacity limits, register lifetimes and terminal values. Evaluate against the unchanged order, a ready-list strategy and exact bounded cases. Measure the cost of deciding as well as the cost of the proposed order.

## Operating policy

Existing LLVM release sources suffice. Use no full-history checkout. Architecture profiles are shared across CPUs. Inspect both small and large assumed memory costs. A rank that flips with the assumption carries that caveat. Training and held-out measurements must be distinguishable. Retain correctness checks for empty and awkward boundary sizes.
