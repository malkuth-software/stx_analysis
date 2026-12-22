# GUI.Forms handoff

These are measurements on [GUI.Forms 37ec230eb](https://github.com/malkuth-software/gui_forms/tree/37ec230eb5938c93496ea21e47b58e42c690e3a0), the public main revision checked for the study. This is provenance, not a dependency pin. Use a fresh worktree and review intervening changes before integrating. Neither the build experiments nor the consumer patch modifies an upstream checkout.

## Two changes to evaluate first

| Change | Measured scope | Observed effect |
|---|---|---|
| One snapshot per inspection | One PropertyList with 16 expanded groups of 16 nested rows | Complete 272-item snapshot from 46.18 ms to 0.279 ms. Independent repeat from 45.47 ms to 0.271 ms |
| Two private build prefixes | Clean Ninja builds through the core, controls and audio archives | 374.77 s to 305.09 s at four workers, 18.59% less time |

The first is program work. The second is compilation work. Neither establishes an application-wide speedup or a faster standalone compiler.

## Where the inspector led

A static address-and-predicate chain in [append_hit_areas](https://github.com/malkuth-software/gui_forms/blob/37ec230eb5938c93496ea21e47b58e42c690e3a0/src/controls/panel/property_list/property_list.cpp#L2265-L2293) led to a more important producer. [realized_items](https://github.com/malkuth-software/gui_forms/blob/37ec230eb5938c93496ea21e47b58e42c690e3a0/src/controls/panel/property_list/property_list.cpp#L2247-L2263) gets the count, then geometry, ID and states per entry. Each route builds the visible entries. N items lead to 1+3N walks, 817 at 272 items. Each walk scans rows once per expanded group. A nested row can also scan the row collection for each ancestor. The paint routine already builds one snapshot.

The [optimized IR witness](../evidence/m4/repeated-consumer.json) contains a direct count route outside the cyclic region and two direct paths back to the same producer inside it. Both trace to the same underlying argument. The third route through virtual geometry publication was established by reading the source. Do not count unresolved virtual dispatch as a proved call. Shared underlying arguments do not establish equal values or cache safety.

### Proposed change for the maintainer

Build the ordered entries once inside a completed inspection. Pass the entry by reference to named ID, states and geometry helpers shared with the indexed APIs. Keep the existing checked single-item access, the ordinary part writer and reader, and the rules for drawn geometry. Use the vector only within the scope of that inspection. Avoid persistent caches and layout or ABI changes.

The important hazard is reentrancy while editors are removed. The live rows can be deliberately empty while authored groups still exist. Do not replace the control's semantics with a direct traversal of the authored groups. The earlier ID-only consumer was a diagnostic. The full-record comparison instead reuses the control's actual item entries. If a later change indexes parents, link only to earlier validated parents in the same group. Do not assume descendants are consecutive.

The full consumer builds the variant in a fresh generated translation unit, links it ahead of the archive and alternates original and snapshot paths. One warm-up precedes twelve timed pairs in 13 configurations. It compares index, ID, all six state fields, nine parts and each part's drawn override and drawn-state override. Public part equality alone omits those last fields. Setup, comparison and destruction are excluded. The [first run](../evidence/m4/items-first.csv) and [repetition](../evidence/m4/items-repeat.csv) include small, flat, nested, invalid, disabled and collapsed cases. They use a synthetic model with a real control. No production call frequency is implied.

An initial mixed instrumentation run reported theme allocations and a container violation. Both the ID consumer and complete snapshot comparison subsequently passed a fresh instrumented GUI.Forms and dependency tree with checked borrows, ASan, LSan and the project's macOS UBSan flags. No first-party suppression was added. The benchmark now requires the sanitized build when `--sanitize` is used. This is coverage of the experiment only. Before product integration run the full GUI.Forms test gate, including empty and scrolled states, custom editors, resets, rejected edits, callback-time disposal, depth eight and out-of-range indices.

```sh
python3 -B bench/properties.py /path/to/mac-release out-items --snapshot
python3 -B bench/properties.py /path/to/mac-sanitized out-items-san --snapshot --sanitize
```

Use trusted Ninja builds containing the form compiler rule and already built libraries. The temporary source splice checks the exact reviewed file. If it changes, review and adapt the experiment. Do not publish the generated source or logs.

## Build workflow

The [complete IR scan](../evidence/m4/gui-model.json) covers 704 files, 61,239 per-unit definitions and 4,445,546 IR sites. Static ranking used blocks of at least eight sites. Counts include repeated template instantiations. An end-anchored final window can overlap its predecessor. The [call study](../evidence/m4/repetitions.json) lists potential repetition, including benign operations. Its one truncated traversal is explicit. Neither count is a defect rate.

The [two-worker build log](../evidence/m4/gf-flow.json) accounted for 1,500,570 worker-ms in 766,724 wall-ms, averaging 1.957 workers occupied. At those fixed durations, the work bound of 750,285 ms leaves about 2.1% for better ordering alone. Time hidden in nested tools, unmatched output names and variable load limits that estimate. This led to a test of eliminating repeated header work. [Clang's PCH description](https://clang.llvm.org/docs/PCHInternals.html) explains what can be stored. A precompiled header must be compatible with the consumer's compiler state.

The original three-worker [controls-only run](../evidence/m4/pch-controls.json) saved 14.67% across two order-balanced pairs, including a fresh prefix each time. A ten-prefix pilot was poor. Three commands failed at a 256-file descriptor limit and prefix creation cost too much. We raised the soft limit in the isolated shell only and reduced the scheme to two prefixes. Even two made a 52-file pilot slower. Retain the no-prefix path for small projects.

The four-worker [complete command replay](../evidence/m4/paired-complete.json) used matching compile environments, 409 core C++ units sharing `gui_forms/types.hpp` and 280 controls units sharing `gui_forms/control/control/control.hpp`. Seven exceptional core units, five exceptional controls units and three audio units kept ordinary commands. Both [prefix creation charges](../evidence/m4/prefix-replay.csv) are in the times. All 704 object digests matched on every run. All compiler diagnostic logs were empty.

| Order | Ordinary | With both prefixes | Wall time saved |
|---|---:|---:|---:|
| A then B | 353.36 s | 274.68 s | 22.27% |
| B then A | 334.92 s | 275.31 s | 17.80% |
| Combined | 688.28 s | 550.00 s | 20.09% |

A separate [fresh Ninja comparison](../evidence/m4/ninja.json) built all three libraries, including their build-time tools, dependency tracking, private prefix creation and archiving. It reused the same prebuilt STX package on both sides. Configuration and the STX package build are excluded. B ran first. The 704 objects were identical. The archives differed in ar member timestamps only. Normalizing just the 12-byte member timestamp fields after the rebuilds left all other bytes, including symbol tables, equal. A single missing PropertyList object took 4.079 s ordinary and 3.628 s prefixed to regenerate and relink. The surface-root band object took 2.549 s and 2.297 s. These two single rebuild observations are smoke checks. All timings are on a shared M4, macOS arm64, release, C++20, SDK 15.4, STX Clang and libc++ 23.1.7.

### Reproduce in fresh worker folders

Use the project's normal CMake configuration and the same approved STX package for two disposable directories. Add the following option only to the second configuration, using the absolute path of this repository.

```sh
-DCMAKE_PROJECT_GUIForms_INCLUDE=/path/to/stx_analysis/bench/gui_prefix.cmake
```

The [external CMake file](../bench/gui_prefix.cmake) uses [private target precompiled headers](https://cmake.org/cmake/help/latest/command/target_precompile_headers.html) and respects per-source options. Run the pair before building either tree.

```sh
python3 -B bench/build_pair.py plain prefixed out-build --jobs 4 --order BA \
  --rebuild property_list.cpp --rebuild surface_root_band.cpp
python3 -B bench/paired.py /path/to/original/compile_commands.json scan out-pairs \
  --prefix gui_forms_core=gui_forms/types.hpp \
  --prefix gui_forms_controls=gui_forms/control/control/control.hpp --jobs 4 --order ABBA
```

Before adopting this upstream, test transitive header invalidation, macro-sensitive sources, the effects and localizable checks including deliberately rejected input, checked borrows, sanitizer builds, other operating systems and memory limits. The original command replay preserves the project's plug-ins. The separate source-built compiler comparison removes those toolchain-specific plug-ins on both sides. None of the compiler research switches is required for the build-prefix gain.

## Other reviews

SurfaceRoot band strips and focus-ring paths have deep operand chains spanning framebuffer and painter work. Confirm invocation frequency and effects before moving anything across begin/end or save/restore. The high temporary count in theme provenance is an IR diagnostic. Inspect actual allocator results before changing the implementation. Grid solver findings include inlined sorting-library work.
