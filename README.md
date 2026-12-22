# stx_analysis

Find where work waits. Inspect optimized C++ data flow, record one actual execution, compare bounded issue orders and check the source change against the original. Run it on demand in a disposable build tree.

[Research plan](DESIGN.md) · [Model and limits](docs/model.md) · [Experiments](docs/experiments.md) · [Contributor rules](AGENTS.md)

## Run the experiment

Use a designated build worker with CMake 3.20+, Ninja, Python 3.11+, and matching Clang, LLVM development headers, shared LLVM library, llvm-config, llc and llvm-objdump on PATH. Linux x86-64 and macOS arm64 are the two study platforms. Build the pure C++ workload alone with `-DSTX_LLVM=OFF`. The LLVM frontend reads IR produced by a compatible toolchain. A recent clang++ alone does not supply the LLVM development library.

```sh
cmake -S . -B build -G Ninja -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_BUILD_TYPE=Release
cmake --build build -j 2
ctest --test-dir build --output-on-failure
sh tools/toy.sh build demo
python3 -B bench/walk.py demo walk-results
```

Eight cursors follow one immutable permutation. Each lane accumulates 32-bit payloads modulo 2³². Compare one stream at a time, two groups of four and all eight together. The oracle walks the permutation that generated the cells and checks every cursor and sum. Each timed round excludes setup, checking, tracing and reporting. The order cycles through all six permutations after warm-up. Use fresh output directories.

The x86-64 run on an i7-1165G7 with LLVM 21.1.8 found the following [measurements](evidence/walk-x86/summary.json). Each row contains 54 rounds across three seeds. The ratio is the median of the paired ratios.

| Cells | Steps per lane | Serial median | Four at once | Eight at once | Serial / eight |
|---:|---:|---:|---:|---:|---:|
| 4,096 | 16,384 | 169 µs | 46 µs | 41 µs | 4.13× |
| 65,536 | 8,192 | 566 µs | 156 µs | 101 µs | 5.62× |
| 1,048,576 | 65,536 | 7.64 ms | 2.10 ms | 1.24 ms | 6.19× |
| 4,194,304 | 131,072 | 59.8 ms | 18.1 ms | 11.0 ms | 5.39× |

At 512 observed IR events per window, median span fell from 682 to 172 to 82 model units. The register allocator created zero, two and eight spill slots respectively. A shorter chain and a larger live set can both be real. The measured result decides which matters on a particular workload. This experiment is intentionally rich in independent work. It does not predict a compiler or application speedup.

## Inspect the evidence

```sh
python3 -B tools/analyze.py demo/serial.jsonl --trace demo/serial.events --window 512 --stride 128 --top 3 --json
python3 -B tools/analyze.py demo/walk.jsonl --rank predicate_load_depth --top 5
python3 -B tools/geometry.py demo/striped.graph/region-0001.json --partition 32
python3 -B tools/schedule.py demo/predicate.graph/region-0001.json --exact 50000
```

Use `--load 2`, `8`, `32` and `128` to see whether a finding survives a change in the assumed transport cost. `--export DIR` writes graphs with data, memory, cut and guard information. Dynamic addresses stay in the private event file. Keep all input sources, absolute paths, bitcode, events and time traces local.

## Use a real project

Start with a **trusted** CMake compilation database in an isolated, fully configured build. Check its generated headers and compiler flags first. The replay executes compiler commands and can load code. This is not a sandbox. Try a small selection before a full scan.

```sh
python3 -B tools/scan_build.py /path/to/compile_commands.json scan \
  --compiler "$(command -v clang++)" --extract build/stx-extract \
  --match 'component/.*\.cpp$' --jobs 2 --trace --keep
python3 -B tools/corpus.py scan corpus
python3 -B tools/phases.py scan > out-phases.json
```

`corpus/summary.json` ranks distinct per-unit functions by dependence span, serial loads, predicate depth, predicate readiness and result lifetimes. `units.jsonl` links each translation unit to its facts. Re-run `tools/analyze.py` on an individual facts file with `--function REGEX` to investigate a region. Static ranking has no execution frequency. Check the path with representative inputs before editing it.

The scan adds line information, emits LLVM bitcode and strips selected instrumentation and CMake PCH arguments. Capture the original build separately. The scan omits final machine code generation, assembly and linking. The [experiment guide](docs/experiments.md) covers full compiler measurements, Ninja dependency timing, the exact small-instance oracle and the isolated stx_priroda research.

## Where to change things

- `src/` owns IR extraction and the one-call diagnostic recorder.
- `tools/stx/` reconstructs time-ordered events, composes boundary summaries and checks issue proposals. The Python tools use only the standard library.
- `examples/` contains C++ workloads, independent output checks and fixed input generation.
- `research/` contains an optional LLVM pass, an independent textual MIR prototype and a solver check. Only the solver check needs the Python Z3 bindings.
- `bench/` contains worker-only experiments. `tests/` covers false positives, limits, allocation, mixed scheduling and differential oracles.

The inspector never edits application code or modifies a production compiler. Source integration scripts require a separate explicit invocation against a disposable LLVM source copy.
