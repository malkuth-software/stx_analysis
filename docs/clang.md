# Clang as a workload

The observations use optimized Clang 23.1.7 frontend and driver code emitted by the matching compiler on an Apple M4 worker. Names refer to the [LLVM release source](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/clang/lib/Serialization/ASTWriter.cpp). The analysis changed no source in that tree.

## A caller and a reusable child price

`ASTWriter::AddSourceRange` writes the two ends of a range by calling `ASTWriter::AddSourceLocation` twice. The child has 24 basic blocks, 148 IR sites and 35 control-flow edges in this build. A function name alone is insufficient to assign a time.

Take a concrete scenario. Both input encodings are zero. The output vector has room for both writes. The selected block ordinals are 0, 10, 18, 20, 22 and 23. This path contains 34 events, seven loads and two stores. It has no opaque charge. It is an explicit case, with no assertion about its frequency in a real build.

The child costs 69 units. The caller costs 142 units, including the two invocations and the surrounding work. Change the duration of **one** load from 8 to 1. Hold the graph, input path and other services fixed. The [evidence](../evidence/m4/ast-verified.json) records all seven comparisons for both architecture budgets. The two budgets happen to agree here.

| Event | Debug location | Saving in the child | Saving in the caller | New caller finish |
|---:|---|---:|---:|---:|
| 5 | ASTWriter.cpp, line 6841 | 7 | 14 | 128 |
| 7 | Preprocessor.h, line 1264 | 7 | 14 | 128 |
| 10 | SourceManager.h, line 1928 | 7 | 14 | 128 |
| 20 | SmallVector.h, line 83 | 0 | 0 | 142 |
| 22 | SmallVector.h, line 84 | 1 | 2 | 140 |
| 26 | SmallVector.h, line 276 | 7 | 14 | 128 |
| 29 | SmallVector.h, line 83 | 7 | 14 | 128 |

The first two vector loads start at 36 and 37 and finish at 44 and 45. The comparison at 45 needs both. Reducing the first cost leaves it waiting on the second. Reducing the second lets it proceed at 44, when the first becomes the constraint. The later read at site 29 starts at 58 after a store. Reducing its cost advances the rest of the chain. Its debug location is the same as at site 20. A count by source line alone misses the distinction.

Each row was checked three ways. First ask the precomputed index. Then substitute the price of the updated helper. Finally rebuild and price the whole module with that single changed charge. All three agree on the root finish for all 14 cases. This checks the accounting identity. No faster cache, generated program or compiler is claimed. The results of simultaneous changes need a separate calculation.

On a build worker with both tools installed, reproduce the checks on the matching bitcode.

```sh
python3 -B bench/invocation.py /path/to/ASTWriter.bc out/comparison.json
```

The script verifies the expected shape. A different set of build flags, inlining decisions, frontend version or target can change the block numbers. Rediscover the paths before assuming they match. [View all the branches and step through the ticker](explorer.md).

## Two call moves

Two additional observations use isolated blocks in the same translation unit. Each preserves its unknown terms.

- [VisitOMPFromClause](../evidence/m4/writer-20683.json), block 12. Move site 8 to gap 12 across three address calculations. The known part of elapsed cost drops from 51 to 50. Integers live across the call rise from two to four. The known local peak remains eight on an eight-integer budget.
- [WriteControlBlock](../evidence/m4/writer-9636.json), block 202. Move site 2060 to gap 2063. The known elapsed charge stays at 4,958. Integers held across the call rise from three to five. The local peak of ten already exceeds the budget. This is a useful negative result.

An exposed saving is conditional on the same invocation, input state and absence of newly introduced costs. Neither comparison grants permission to move a call.

## Broader context

The [static scan](../evidence/m4/compiler.json) covers 891 C++ translation units, 117,866 per-unit definitions, 11,736,409 IR sites and 1,853,216 blocks. Four units contain no definitions. The inspector ranked 454,127 windows, with a minimum of eight and a maximum of 512 events. Those windows contain 6,534,492 distinct sites. The counts include repeated template instantiations across units. They have no dynamic weighting. The [separate engine study](https://github.com/malkuth-software/stx_priroda/blob/main/docs/clang.md) also encodes the shorter blocks.

For a matching scan configure the complete LLVM project with Clang enabled and the compilation database exported. Generate prerequisite headers first. On an isolated worker with reviewed compile commands, run the following.

```sh
stx-analysis scan build/compile_commands.json scan --match '/clang/(lib|tools/driver)/.*\.cpp$' \
  --compiler "$(command -v clang++)" --extract "$(command -v stx-extract)" --trace --keep --jobs 2
stx-analysis corpus scan corpus --window 512 --minimum 8
stx-analysis phases scan > phases.json
```

The published population is tied to that build configuration. Record the count of matched commands, failed replays and definition-free units separately. Scans remove selected instrumentation and precompiled headers. They stop at IR.

## Separate build measurements

A [15-unit compiler profile](../evidence/m4/clang-timers.json) used serial object compilation with LLVM timers. The counters are for compiler work. A pass and its enclosing phase overlap. Adding them would count some work twice. [The partial Ninja workflow observation](../evidence/m4/llvm-flow.json) matched 3,622 steps and left 555 unmapped. Its dependency and worker bounds apply only to the matched workload. A result in either file is independent of the price of code in the output program.
