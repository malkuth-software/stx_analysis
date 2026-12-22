# What belongs in stx_priroda

This is an experiment inside LLVM 23.1.7, with an independent offline inspector in the same repository. No target-specific patch is applied to a shared installation. The existing frontend, instruction selection, encoder, relocation handling, object writer, linker and C++ runtime remain in use. None of the trial switches is on by default.

## The two decisions must meet

On the reference leaf, four products feed two XORs and an addition. Under the [Arm64 budget](budgets.md) the [one-pass placement](../evidence/m4/mir-plan.json) completes at nine relative units, peaks at five live integer values including arguments, uses four scratch registers and spills none. The [optional solver check](../evidence/m4/mir-proof.json) rules out a shorter finish under the same issue assumptions even without a register limit. Both stock and trial have 12 static instructions including return. This particular source is already small.

The exact solver is a reference for small regions. In a [scaling sweep](../evidence/scaling.json) with a limit of 10,000 transitions, all five eight-node and all five twelve-node graphs completed. One of five sixteen-node and four of five twenty-node graphs hit the cap. All five at 24 and 32 hit it. No runtime claim is implied by that small distribution. The native pass projects the resource calendar once, then assigns registers by last use and checks the result. It does not run a ready-list contest, invoke a solver or run Python inside Clang.

## A native admission rule

The integrated prototype takes a single ordinary C-convention Arm64 or x86-64 integer leaf after coalescing. It requires one block, 32-bit integer inputs and output, no stack, no calls, no debug locations, supported register classes, a complete argument-copy prefix, a single result and a known return. The instruction grammar is deliberately small. Immediate moves, AND, OR, XOR, addition, subtraction and multiply-add are admitted with specific operand forms. Each accepted temporary has an unambiguous producer. At most 32 arithmetic rows are planned. Arm uses W0–W7 for inputs and W8–W15 for scratch. No more than eight combined values may be held. The x86-64 path recognizes integer multiplies, logical operations, addition and subtraction over GR32 with dead flags. Each two-address definition creates a new version of its tied input. Propagate EAX back along the final tied chain. Only released argument registers, EAX, R10D and R11D are available, subject to the six-value limit. Reserved scratch, unknown operations, unrecognized ties, subregisters, unmodeled side effects, unsupported physical operands or excessive pressure cause refusal. There is no spill insertion. These parameters are shared across accepted CPUs.

For the constructed order the independent replay checks permutation, predecessor readiness, aggregate width, multiply starts, source identities, scratch writes and final ABI result. It examines all sources before accepting an overwrite. A virtual value is released on its last read, including repeated reads in the same instruction. The original instructions, immediates and opcodes are retained. No mutation occurs during planning. The installer preserves the validated symbols in their original order of use and deletes redundant argument copies.

The invariant is by induction over the checked prefix. At entry each argument register denotes the matching input. Assume the register map denotes the values actually available after k instructions. Each read must name the corresponding original producer, the original argument, a fixed zero or an unchanged literal. Deterministic modular arithmetic therefore defines the required result of instruction k+1. No other register changes. Replacing the one destination in the map restores the invariant. The last instruction must define W0 or EAX with the original result. This argument needs the side-effect exclusions and legality of the ABI and register description. It does not prove the C++ implementation, compiler or hardware infallible.

## Why the insertion point changed

1. A standalone `-run-pass=stx-allocate-leaf` plug-in rewrites selected functions in MIR. The separate text prototype is narrower. Consult [MIR serialization limits](https://llvm.org/docs/MIRLangRef.html) before using a different boundary.
2. A first pass inserted before the machine scheduler preserved the answer but LLVM reordered the proposal. A temporary per-function marker prevented that second scheduling.
3. The marker still left four of four real application object files different even though no leaf in those files had passed admission. A controlled ablation implicated inserting the additional machine pass. Activation changes which cached analyses the legacy pass manager retains. The result alone does not tell us which invalidation accounted for each differing register decision.
4. The retained integration calls the checked proposal from the existing legacy pre-allocation scheduler. Refusal falls through in the same pass. A successful rewrite recomputes slot indexes and live intervals, the mutable analyses that scheduler promises to preserve. The rest of the pipeline remains active. This removed all four unwanted differences. The explicit marker and the additional compilation pass were removed. The standalone test plug-in remains independently invocable.

A separate shortcut for regions of two through sixteen instructions checks whether every adjacent instruction must read the previous non-dead full virtual definition. A complete chain fixes the order by transitivity. The opt-in shortcut bypasses building an unnecessary scheduling DAG there. The proof establishes the required relative order. Other scheduler side effects and cost are empirical questions. In a [31-unit frozen-bitcode check](../evidence/m4/check-codegen.json), 47,682 of 239,328 regions qualified. Each of the 31 pairs was byte-identical, totaling 1,402,212 disassembled instruction lines per side.

## Translation validation

`bench/machine_cases.py` generates a mixed batch of 257 functions. On Arm64 both the MIR test and the integrated pass select 104 and decline 153 including 33 negative controls. The x86-64 paths select 180. [All six target combinations](../evidence/m4/abi-results.json) use the two common budgets. Compare arithmetic and memory/shift fallbacks across 856,064 concrete inputs per path. Compare **complete accepted bodies** at scheduler and virtual-register-rewriter output. The [native results](../evidence/m4/arm-integration.json) include those counts.

`research/object_proof.py` resolves each accepted symbol through llvm-nm and reads the final instructions through llvm-objdump. It independently constructs expressions from the input LLVM IR and from the decoded register program. Four unconstrained 32-bit bit vectors stand for the arguments. For all 104 accepted functions a different return was unsatisfiable. Each return-plus-one negative control was satisfiable. [Solver results](../evidence/m4/arm-object-proof.json) include opcode counts. Trust in the object decoder, symbol boundaries, straight-line ABI, solver and validator remains. No memory behavior, exceptions, floating-point state, vector code, speculative observations or general optimizer equivalence is certified by this check.

## Looking inside a larger function

The whole-leaf allocator found **no eligible whole function** in the real 704-file run. The [control build](../evidence/m4/gui-compiler-control.json) verified every object against stock and returned exactly 4,686,072 disassembled instruction lines on each side. Its 131,108 forced chains came from 722,242 scheduling regions. It recorded 1,368,220 stable cache positions in 1,737,787 eligible insertions.

The opt-in machine-region inspector runs after LLVM builds the local dependency DAG. It looks up to 1,024 machine instructions in the enclosing block. It follows reaching virtual definitions to determine arrivals and suffix requirements, identifies uses feeding a load or conditional branch, and accounts for live-through registers. It uses a conservative union of overlapping register intervals and declines unresolved fixed-register constraints. A call leaves uncertainty about effects. The analysis reports a possible local calendar separately from permission to move instructions.

For a separate trial, preserve every DAG edge including weak edges. Preserve memory order. Decline calls, debug sites, unmodeled side effects, unresolved physical operands and ambiguous surrounding work. Compare liveness before and after, refusing an increase in peak registers or area for either bank. Require a shorter modeled completion than source order. LLVM handles movement and live-interval maintenance, followed by its ordinary allocator. This mode is exploratory. A local pressure check does not guarantee that a later allocator makes identical spill choices.

In the [machine-window run](../evidence/m4/regions.json) 133,896 regions projected successfully and 121,350 of those carried a live-through value. Only 17 regions containing 63 instructions passed the additional movement gates. Across the [12 affected translation units](../evidence/m4/admitted.json) static instruction count stayed at 396,213 and post-allocation spill slots at 678, with no increases or decreases by function. The sum of modeled completion charges over the 17 admitted regions went from 186 to 162. That comparison uses source order, not actual cycles or a measurement against LLVM's final scheduler. The replay stripped debug information from both sides and ran the machine verifier.

## Where the build time went

The [15 translation-unit profile](../evidence/m4/clang-timers.json) covers Clang sources including lexer, parser, semantic analysis, AST and code emission. This was a serial object replay with timing enabled. The Darwin implementation of [LLVM timers](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/lib/Support/Timer.cpp) samples process instructions. Do not add a pass timer to the phase containing it. Different time-tracing instruments have different outer boundaries.

| Top-level timer | Instructions, billions |
|---|---:|
| Front end | 276.50 |
| LLVM IR generation | 34.66 |
| Optimizer | 370.77 |
| Machine code generation | 154.74 |
| Total | 836.67 |

The inliner and instruction combiner account for 61.02 and 51.55 billion. AArch64 selection accounts for 52.59 billion. The machine scheduler and greedy allocator together account for 13.77 billion, about 1.65% of the total. This motivates cuts in repeated front-end and optimizer work alongside backend experiments. These counts describe executing the compiler. A static count in the object it emitted answers another question.

The [clean self-build comparison](../evidence/m4/stage2.json) used unmodified Clang, LLD and llc sources on macOS arm64, Release, two targets AArch64 and X86, four workers, 2,881 object commands per build and the same SDK and libc++ environment. Only the serial-region experiment was active in the candidate. The A B B A Ninja times were 615.12, 611.18, 595.04 and 580.19 seconds. The candidate took 0.91% longer overall. The opposite signs within pairs and concurrent worker load preclude a small speed claim. The resulting Clang, LLD and llc binary digests each match across all four builds. Leave this option disabled by default.

## A separate front-end opportunity

A constraint satisfaction cache miss can require recursive semantic work. That work can insert into the same cache before control returns. On the reviewed 23.1.7 implementation the cache only grows during this operation. The experiment verifies the final structural key against the original and compares entry counts. When the key matches and the count stayed unchanged, the prior insertion position is reusable. Intervening insertions require a fresh lookup and handling of recursive recovery. A changed key follows the original path. A cache that evicts entries, mutates buckets independently, or allows concurrent mutation would invalidate the argument. Reread the source before porting this change.

The restricted direct runner checked 68 upstream diagnostic invocations. Of 676 observed successful evaluations, 604 retained their insertion position and 72 needed a fresh lookup. The full llvm-lit run covered the ten omitted invocations too. All 63 selected upstream files passed with both drivers. Correct diagnostics on the selection are an admission check. The presence of a redundant lookup does not establish a material speedup.

## Distinguish local savings from total cost

A [paired 16-file compiler replay](../evidence/m4/clang-comparison.json) with counters reports 842.31 billion versus 841.48 billion compiler instructions. The machine scheduler count fell by 4.90% but the total fell by only 0.10%. A [separate 60-unit GUI.Forms replay](../evidence/m4/gui-timers.json) showed 1.82% fewer machine scheduler instructions and 0.034% more total instructions. These are instrumented samples with substantial other work included, not a repeatable change to elapsed time. Neither result establishes a 10% faster compiler. The [GUI.Forms workflow experiment](gui_forms.md) eliminated repeated input processing independently.

## Remaining gates

Keep the compiler experiments opt-in. Expand the instruction grammar only with a separate semantic rule and oracle. Verify rejected inputs as rigorously as accepted inputs. Measure optimizer time, instruction selection, allocation, code size, spills and compiler throughput separately. Compare each new pass against the same toolchain including its runtime and linker. A broad replacement would also need other ABIs, targets, debug and exception semantics, unwind tables, relocation tests, large-function storage bounds, register classes, spill and rematerialization, plus regression qualification across a much larger corpus.
