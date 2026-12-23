# Clang compiling Clang

**The reshaped compiler took 8.592 seconds longer (+1.53%) than stock in one fresh pair. All 3,563 distinct Ninja outputs matched.** The experiment demonstrates an identical product on this workload. It does not demonstrate a compilation speedup.

Both compilers built Clang 23.1.7, its resource headers, llc and lld from the same unedited LLVM release source tree on one Apple M4. The builds included all dependencies of those targets. Each used four parallel jobs, an empty build directory at the same path, identical release flags, disabled ccache and the same 4,788-entry compilation database. No frontend lookup changes were included. The machine remained warm.

## Primary comparison

The fresh pair ran in the order shown. The numbers identify the role in the bootstrap. Time starts at Ninja launch and stops on successful exit after linking.

| Compiler running the build | Elapsed | Child CPU seconds | Including configuration |
|---|---:|---:|---:|
| 3 · Compiled by the three-level system | 570.946 s | 2,213.104 | 587.178 s |
| 1 · Stock repeat | 562.353 s | 2,208.787 | 576.829 s |
| Change relative to stock | +1.53% | +0.20% | +1.79% |

There was one observation per role, with no reversal of this fresh pair. Process sampling at ten-second intervals saw no outside compiler or build processes in 57 timed samples in round three and 56 in round one. Sampling cannot establish exclusive use. The largest observed sampling gap was 11 seconds. Build order, caching and system activity can still affect elapsed time. The CPU numbers are summed child user and system time across concurrent processes.

[Timing and driver records](results/builds.json) · [Pair order and process counts](results/pair.json) · [Methods](METHOD.md)

## Did it actually change Clang?

Yes. The middle build changed 2,795 of 2,881 object files and produced a different compiler. That compiler was the executable used for the full third build. It retained the original LLVM backend. It did not run Priroda on the code it emitted in the third round.

| Product identity | SHA-256 |
|---|---|
| Stock seed, stock repeat output and third-round output | `ed42a3dd35f4ed332e5645eab2031860dcb39e49fa488e386cce3d22e061655c` |
| Middle-round output and third-round driver | `19d02e1343fca772beb83359f8b62ce8cbae0c149ff19a43ce9e95746c639650` |

The fresh builds completed 3,555 Ninja steps each. The two output manifests agree for all 2,881 objects, 117 static libraries, five precompiled headers and every other distinct Ninja output. Direct byte comparisons and symlink-target comparisons also agree. All 15 entries in the binary directories match, including the Clang, llc and lld executables. The historical stock output also agrees with the fresh stock repeat. This is a reproducibility check on these inputs, with no claim of correctness on every C++ program.

[Full comparison by file type](results/equivalence.json)

## Earlier optimizing round

The owner requested that the completed middle round be preserved. Its feedback was derived from the original stock build. Known concurrent work overlapped **both** historical timings. They must be kept separate from the fresh pair above.

| Historical build | Ninja elapsed | Feedback preparation | Child CPU seconds for Ninja |
|---|---:|---:|---:|
| Original stock | 681.904 s | — | 2,217.529 |
| Three-level compiler driver | 626.610 s | 0.798 s | 2,348.645 |

Including the index, the optimizing round took 627.409 seconds. It used 5.91% more child CPU time for Ninja. The timing conditions do not establish an isolated overhead or saving. An interrupted attempt at round three was excluded. No partial object files were used in either fresh measurement.

The feedback covered all 2,881 objects and resolved 726,888 links across objects. The longest chain in the condensed graph spanned 81 groups. The collector flagged 9,596 nodes with saturated structural work estimates. Cycles, unresolved calls and unknown invocation counts remain explicit limits. Depth denotes graph structure, not executed call-stack depth.

All 2,881 modules reported counters. Across the build, 119,822 operations crossed call boundaries, 1,234,839 stall-scheduling regions changed order and Priroda chose from multiple legal machine instructions 9,454,371 times. In 2,141 modules the counters recorded changes at all three levels. These are activity counts. The product and timing comparisons above are the tests of the outcome.

[Cross-file summaries](results/feedback.json) · [Scheduling activity](results/decisions.json) · [Reproduction instructions](REPLAY.md)

Run `python3 -B tools/verify.py results` to check the recorded relationships and arithmetic without compiling anything.
