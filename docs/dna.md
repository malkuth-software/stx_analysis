# Asking what a refactor would cost

The inspector reads optimized LLVM bitcode or textual IR and emits `stx.flow.1`. The separately installed [Priroda encoder](https://github.com/malkuth-software/stx_priroda) returns a reusable image. Use matching LLVM headers, library and input format. The commands below assume both projects have been installed and their bin directories are on PATH.

## Start with a closed function

Run these in the source tree. Use a new directory for each encoding. A failed command can leave partial output. Never combine an image and a source map from different runs.

```sh
stx-analysis dna encode tests/flow.ll out/base --arch arm64
stx-analysis dna find out/base caller
body=$(stx-analysis dna find out/base caller | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
stx-analysis dna quote out/base "$body" --move 1 0
stx-analysis dna quote out/base "$body" --move 1 5
stx-analysis dna ticker out/base "$body"
stx-analysis dna report out/base "$body" 1 --gap 0 --out out/move.html
stx-analysis dna sensitivity out/base "$body" --kind load --ticks 1
```

Site and gap indices are zero-based. Gap G is immediately before event G. The first move crosses an independent load. The second passes a consumer and is refused. The ticker keeps the recorded order. The interactive report shows separate prices for the allowed alternatives. A known peak within budget refers to the modeled local values. More registers may be reserved by the ABI or be live elsewhere.

The encoding folder holds `module.flow`, `module.dna`, `locations.jsonl`, `offsets.bin` and `manifest.json`. The offset file locates a mapped body without reading earlier source records. The map keeps a basename, line and column when debug information is available. Inlined operations can refer to a header or repeat a line. A live-out marker can follow the last mapped event. The other architecture choice is `--arch x86_64`. An architecture choice changes the budget applied to this IR. To study changes in lowering, obtain bitcode for the intended target.

## Branches and loops

By default a multi-block definition contributes **separate** block observations. A simple return with one non-variadic block supplies a whole invocation. Explicitly select a path to study a multi-block version. The following route selects the multiplication arm and visits the loop body twice in the other function.

```sh
stx-analysis dna encode tests/flow.ll out/paths --arch arm64 \
  --path selection 0,2,3 --path exchange 0,1,1,2
stx-analysis dna find out/paths selection
stx-analysis dna find out/paths parent
```

Use the exact LLVM symbol and block ordinals in definition order. The route starts at zero, follows branch or switch successors, and ends at a return. Truncated routes, bad edges and unsupported transfers fail. Each dynamic occurrence gets fresh result IDs. At a loop header all incoming PHIs bind simultaneously. The original CFG and an expansion together are limited to four million sites and sixteen million operand occurrences. The exported module is limited to 262,144 records. Individual source map lines are limited to 64 MiB.

A selected route is an **assumption for every linked invocation of that symbol in this image**. Verify input feasibility and trip counts separately. Its assumptions are recorded in the manifest and returned with the price. Use distinct invocation records in a [flow file](https://github.com/malkuth-software/stx_priroda/blob/main/docs/format.md) for different paths at different sites. Binding requires a direct compatible call, an exact definition, an available complete body and no unresolved back edge at the time it is issued. The exporter leaves unsupported sites opaque. It does not select paths by frequency or likelihood.

## Reprice a body and observe its caller

```sh
child=$(stx-analysis dna find out/paths selection | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
root=$(stx-analysis dna find out/paths parent | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
stx-analysis dna quote out/paths "$child" --root "$root" --retime 1 1
stx-analysis dna sensitivity out/paths "$child" --root "$root" --kind mul --ticks 1 --out out/cost.html
```

The parent in this fixture invokes the selected path twice. A two-unit improvement therefore saves four modeled units. For single-site questions, `--retime I D` replaces a duration and `--edge I J X` adds a precedence requirement. The latter requires J to start at least X units after I finishes. A cross-boundary lag can be refused if the relevant cost is unknown.

`sensitivity` prices one change at a time. For each occurrence it reports what the root sees and what is absorbed. The optional offline view uses the exact positive-duration response derived from the tape. The JSON version accepts up to 100,000 events. The interactive report accepts up to 512 services and displays durations from 1 through 128. The anchor report accepts blocks up to 8,192 events. The reports are limited to 12 MiB of encoded data and never send a request.

For many queries load the image once. This avoids command startup, map lookup and a new root selection for each question.

```sh
printf 'summary %s\nretime %s 1 1\nretime %s 1 10\n' "$root" "$child" "$child" | \
  stx-priroda query out/paths/module.dna "$root"
```

## Replace a helper with a revised implementation

Encode the original with `--contract EXACT_FUNCTION ID`, where ID is a positive integer below 2⁶³. Encode the replacement in a separate image with the same ID only after verifying that the path, argument semantics, calling convention, effects and result are interchangeable. The ID is your assertion. The tool checks shape, banks, architecture and the declared contract. Compiler-assigned module-local IDs never authorize a cross-image replacement. A body with unknown nested terms cannot substitute.

```sh
stx-analysis dna revise original BODY revised NEW_BODY --root ROOT
```

The command asks for the difference in the root using the previous invocation count. The root's caller graph stays intact. Re-encode the affected caller if the edit changes the call sites, paths, or anything in the surrounding contract. Reused machine geometry never establishes semantic equality.
