# Experiments on an isolated worker

Keep the clock separate from verification. Sanitized and traced runs check behavior. Never compare their execution times to release builds. Use a fresh output path for every experiment. All executable input, LLVM files, Ninja files and compilation databases must be trusted.

## Scheduling

```sh
python3 -B bench/oracle.py --count 1024 --seed 1205509
python3 -B bench/oracle.py --count 4096 --seed 401321
python3 -B research/projection.py
```

The independent enumerator tries every legal order on small generated DAGs with six to eight operations and a two-to-four-value budget. The [first run](../evidence/oracle-first.json) and the [held-out run](../evidence/oracle-heldout.json) include gains and regressions. Of the latter 4,096, 591 have no feasible order under the imposed limit. For all 4,096, cut merging agreed with independent enumeration on feasibility and all three objective terms. The exact planner expanded 187,476 transitions and merged 38,981. The enumerator visited 1,423,950 prefixes. These counters have different definitions. Compare wall time separately.

The baseline list rules use source order, longest remaining path, or path plus a reward for releasing values. The CONT-inspired candidate observes intervals between a definition and its last consumer in the unrestricted schedule. An incidence matrix measures endpoint separation. Its transpose returns a filtered correction to producing and consuming operations. This influences the order of ready operations. No real-valued field can authorize a discrete dependency violation. The second-degree rule improved the lexicographic result against the release rule in 250 feasible cases, lost in 27 and tied in 3,228, including joint failures. The portfolio attained the best finish in 3,234 of 3,505 feasible cases. This distribution is synthetic. A compiler should charge for planning time and retain cheap fallback paths.

### Why a better filter can be a worse correction

Let A have operator norm at most one, H = A Aᵀ and f = A u ≥ 0. Choose p of degree m with p(0) = 1 and p(1) = 0. Set L(x) = (1 − p(x)) / x with the removable singularity filled in. Before projection, the residual after applying L(H) f is p(H) f. The operator norm from u to this residual is bounded by the largest √x |p(x)| for x in [0,1].

Write n = 2m + 1 and a = cos(π / (2n)). The odd Chebyshev polynomial gives

```text
p(x) = (−1)^m T_n(a √x) / (n a √x)
roots[j] = (cos((2j + 1) π / (2n)) / a)^2     0 ≤ j < m
linear bound = 1 / (n a)
```

The derivative at zero of T_n and the first cosine zero enforce both endpoints. The m interior extrema alternate. Any strictly better polynomial would need a difference with at least m−1 intervening roots in addition to the two pinned endpoints, impossible at degree m. The recurrence in `polynomial` applies L to f with m−1 sparse operator evaluations and no root search.

The nonnegative impulse is y = max(0, L(H)f), component by component. Measure the positive remainder ||max(0, f − Hy)|| / ||u||. [Two reproducible counterexamples](../evidence/projection.json) show why the linear bound cannot be transferred wholesale. Degree three gives 0.15533 against a linear limit of 0.14653. Degree four gives 0.19028 against 0.11283. The quartic construction uses A = Q diag(d) with an explicit orthogonal Q and singular values at alternating extrema. The dual vector g is nonnegative, has the norm of u and the unclipped residual equals g times the linear limit. Only coordinate zero clips. Both its unclipped impulse and (Hg)₀ are negative, so the inner product with g increases by their positive product. Cauchy–Schwarz gives a lower bound of 0.15793 even before computing the norm of the projected residual. This is a result for general normalized contractions. A particular physical contact geometry could impose further restrictions.

## Compiler and build timing

```sh
ninja -C build -t graph target > target.dot
python3 -B tools/workflow.py target.dot build/.ninja_log -j 4
python3 -B bench/replay.py /path/compile_commands.json profiles \
  --match 'SemaLookup\.cpp$' --a /path/to/clang++ --pairs 1 --profile
python3 -B tools/phases.py profiles
```

Use one fresh Ninja log for exactly the requested targets, including all outputs. Multiple output names from one rule share its cost. Log entries absent from the DOT graph and inconsistent starts are reported. The work bound divides task elapsed times by worker count. The path bound follows dependency edges. The replay estimates a longest-remaining-path policy at frozen task costs. It omits changes in cache behavior, resource pools, nested parallelism and contention. A long ready delay can simply mean every worker was busy.

Use `bench/prefix.py` with a reviewed target fragment and a header spelling to test one repeated prefix. It groups identical compile contexts, times fresh PCH creation and object compilation, and records digest mismatches and compiler output. Header position, macros, module boundaries, flags, plugin coverage and incremental invalidation still need separate checks.

Run `bench/selfbuild.sh LLVM_SOURCE STOCK_BIN TRIAL_BIN FRESH_OUTPUT 4` with the same SDK, C++ runtime and environment for both compilers. This is a large, explicit worker job. It builds Clang, LLD, llc and resource headers in A B B A order. CMake configuration is separate. The trial activates the serial-region rule only. The moved output directories are evidence, not relocatable build trees.

## Isolated machine-code research

The scripts require an AArch64 worker for native execution. The verifier-only tests can cross-compile on suitable x86-64 workers. Use the matching llc for the bitcode and MIR. Read [LLVM MIR limitations](https://llvm.org/docs/MIRLangRef.html) before attempting other pass boundaries.

```sh
sh research/mir.sh out-mir
python3 -B research/proof.py out-mir
cmake -S . -B build-pass -G Ninja -DCMAKE_CXX_COMPILER=clang++ -DSTX_LEAF_PLUGIN=ON
cmake --build build-pass -j 2
python3 -B bench/machine_cases.py cases --llc "$(command -v llc)" --plugin build-pass/stx-leaf.so
```

For the plug-in use a shared-LLVM llc with the same LLVM ABI. Add `--execute` on a matching native host, and pass `--triple aarch64-linux-gnu` for Linux AArch64. The textual prototype takes one simple pre-allocation leaf and resumes after the virtual-register rewriter. It is a deliberately narrow grammar. Rejection means keep the original. The native pass accepts qualifying functions individually in a mixed module. It leaves every unrecognized function available to the normal pipeline. Neither branch models stack spills or the full ABI. Only the standalone prototype currently uses the exact cut solver.

The optional Z3 check compares 32-bit modular arithmetic on every possible input for a particular accepted leaf. It also asks if the scheduled result can finish sooner in the width and multiply model without a register limit. A satisfiable shorter schedule would be useful contrary evidence. These checks do not prove the compiler, ABI, emitter, speculative behavior or hardware optimality.

For a disposable LLVM 23.1.7 source root, dry-run `research/integrate.py ROOT` for the ordered-region rule and `research/install.py ROOT leaves` for the native leaf pass. Add `--apply` deliberately. Rebuild Clang and llc. The options are off by default. Use `-stx-serial-regions` and `-stx-leaves` with llc, each preceded by `-mllvm` with Clang. Use `-stx-count-regions` and `-stx-leaf-report` only for coverage. The separate `constraints` installation probes a front-end cache insertion opportunity. It requires the append-only cache behavior of the checked source version. Keep all three experiments out of production builds.
