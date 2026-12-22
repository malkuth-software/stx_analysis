# Macro evidence and the two carried budgets

The inspector and the LLVM experiment share [one definition](../include/stx_analysis/resources.def). Select the architecture, never a processor name. Costs are coarse relative units. The fixed ceilings are conservative engineering choices for this experiment. An implementation may further restrict a placement when an actual register is occupied or reserved. It may never buy a placement with the extra resources of the measurement host.

| Resource | Arm64 | x86-64 |
|---|---:|---:|
| Live integer and pointer values, including carried inputs | 8 | 6 |
| Live vector and floating values | 8 | 4 |
| Vector width in bits | 128 | 128 |
| Local starts per tick | 2 | 4 |
| Memory starts per tick | 1 | 2 |
| Store starts within that limit | 1 | 1 |
| Multiply or divide starts per tick | 1 | 1 |
| Transform / load / store / multiply / divide | 1 / 8 / 2 / 3 / 12 | 1 / 8 / 2 / 3 / 12 |

A carried value is an input still needed, a result still being held, or a value that must survive the whole region. All three spend the same budget. Read operands before freeing last uses. Count a repeated read once. Do not release a live-out. ABI constraints, fixed operands, aliases, clobbers, stack, reserved registers and caller-saved requirements remain binding even when counts fit. The whole-leaf allocator handles integer code. The larger-region observer classifies integer and vector pressure. The latter does not provide a new vector allocator.

Arm64 here means AArch64, including 64-bit Linux on [Pi 4 and Pi 5](https://www.raspberrypi.com/documentation/computers/sbcs.html) and suitable [Rockchip systems](https://www.rock-chips.com/uploads/pdf/2022.8.26/192/RK3588%20Brief%20Datasheet.pdf), plus Apple silicon. An Arm32 build needs another ABI adapter. The x86-64 policy assumes baseline scalar instructions and no requirement for AVX2 or AVX-512. Windows and System V operand locations differ. The two budgets do not imply that a core must accept a particular simultaneous instruction mix or deliver a result at an exact hardware time. See [AAPCS64](https://github.com/ARM-software/abi-aa/blob/main/aapcs64/aapcs64.rst), [Windows Arm64](https://learn.microsoft.com/en-us/cpp/build/arm64-windows-abi-conventions) and [Windows x64 conventions](https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention).

## What the large window knows

Consider a contiguous local interval inside a topological observation. An incoming dependency can originate hundreds of events before the cut. A result can be needed hundreds of events after it. The handoff contains the following facts.

- The outer observation, local identities, cut location, known and unknown inputs. Static memory ordering and a recorded address history have different authority.
- A readiness time for each local row from earlier external definitions. A witness back to the cause with transform, transport, decision and opaque charges separated.
- The direct local dependencies and the earliest start under unlimited issue. The gap between the enclosing finish and that row's earliest completion plus its remaining chain gives slack under the model.
- The nearest operand path to a later memory address or predicate. Crossing a barrier is different from computing the address. A pointer's underlying object label does not establish alias freedom.
- The cost beyond each local result, stopping at the region boundary to avoid counting local descendants twice. Untouched work contributes its own completion floor.
- The live inputs, values passing through unchanged, last readers and required outputs. An incomplete path, opaque operation or unrepresentable bank prevents a positive admission in the inspector.

For starts sᵢ, latency dᵢ and outgoing delay qᵢ, the projected finish is the maximum of the independent floor and all sᵢ + dᵢ + qᵢ. Arrival bounds and local precedences must also hold. In an acyclic, fixed-latency observation every complete path either misses the cut or leaves it for the last time at a particular local event. This proves the formula for the stated model. Resource contention outside the interval and work beyond the observed window remain unknown. Randomized tests insert delays within the cut and compare against full propagation.

## The local decision

The installed `stx-analysis schedule` passes the compact timing and dependency record to the same [C++ kernel](../include/stx_analysis/placement.hpp) embedded in LLVM. The inspector checks the returned dates and live inventory independently. The LLVM adapter obtains its operands directly from the machine function. It does not import raw trace addresses or identify machine values by matching line numbers. A trace can explain a refactoring without licensing a compiler transformation.

The kernel propagates releases forward and required completion distances backward. If a set of operations all arrive no earlier than r and require at least q further units including themselves, a service able to start c operations per tick needs at least r + q + floor((k−1)/c) units for k such operations. This produces a cheap demand envelope. Reserve memory and heavy starts in order of their obligations, then return the latest usable dates for the remaining transforms. Each occupied date occurs once in a bounded sparse calendar. A conflict is reported directly. There is no refinement, alternative-order contest, pass-specific CPU table, or solver in that path.

This construction can decline a region where a different valid schedule exists. A fitting placement meets the enclosing time bound in this model. No claim is made about globally minimizing spill traffic, lifetime area, real hardware time, or an arbitrary weighted objective. Register pressure is a hard admission condition. The independent exact lab control is optional and never selects a compiler result.

## Reproduction

```sh
python3 -B bench/information.py build out/information
out/bin/stx-analysis context out/information/left_gate-window.json --begin 0 --end 2 > out/left.json
out/bin/stx-analysis schedule out/left.json --arch x86_64
out/bin/stx-analysis schedule out/information/right_gate-context.json --arch arm64
```

The C++ input uses the same two multiplications and a 256-word table. One variant needs the left product to address the table. The other needs the right. The rest of the path includes the load and a branch. Only the dependency outside the local pair changes. The two-operand cut is extracted after stack promotion, before later LLVM transformations can sink one of the products. The trace starts with six live values, including the table and output pointers. Both architectures choose left first for the first case and right first for the second. The enclosing finish is 19 relative units versus 20 with the two starts exchanged. These are [modeled dates](../evidence/m4/transfer.json). The C++ output oracle checks 16,384 calls to each variant. The test does not measure or assert a physical cycle count.

## Evidence and boundaries

In the 257-function arithmetic batch, the three Arm64 targets accepted the same 104 symbols and peaked at six live integer values. The x86-64 targets accepted the same 180 and peaked at four. The [ABI comparison](../evidence/m4/abi-results.json) checks final scalar opcode order, matching admissions within each architecture and zero post-allocation spill slots. It allows the register names dictated by the ABI and normalizes only the order of live-in declarations at the MIR boundary. The M4 ran Arm64 macOS code. The Intel i7-1165G7 ran the Linux x86-64 code, including the cross-produced LLVM 23 object. Windows, non-Apple Arm64, AMD and other CPU models have no native execution result in this study.

A real example of the motivation is the eight-stream workload. The unrestricted source emitted eight spill slots on x86-64 and none on the M4. That workload is an experiment in changing the producer layout. Its winning timing is not permission for the micro planner to spend eight extra registers.
