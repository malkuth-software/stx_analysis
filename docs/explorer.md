# Inspect a whole function

A single offline report links the full vertical control-flow graph to the instruction ticker, operand relationships, source locations and a time chart. Use a build worker and put the installed `stx-extract`, `stx-flow` and [`stx-priroda`](https://github.com/malkuth-software/stx_priroda) executables on PATH. A browser opening the resulting report never needs the compiler or the input module.

## Build the report

```sh
stx-analysis explore tests/flow.ll selection --caller parent --path 0,2,3 --out selection.html
stx-analysis explore tests/flow.ll exchange --path 0,1,1,2 --out loop.html
```

For the [Clang case](clang.md) use the matching optimized `ASTWriter.cpp` bitcode with line tables. The two long arguments are the LLVM function names. The display labels are optional.

```sh
stx-analysis explore ASTWriter.bc \
  _ZN5clang9ASTWriter17AddSourceLocationENS_14SourceLocationERN4llvm15SmallVectorImplIyEE \
  --caller _ZN5clang9ASTWriter14AddSourceRangeENS_11SourceRangeERN4llvm15SmallVectorImplIyEE \
  --title 'ASTWriter::AddSourceLocation' --caller-name 'ASTWriter::AddSourceRange' \
  --site 20 --path 0,10,18,20,22,23 \
  --path 0,1,9,10,11,15,17,18,20,22,23 \
  --path 0,1,9,10,11,12,13,14,15,17,18,20,22,23 \
  --path 0,1,9,10,11,12,13,13,14,16,17,19,20,22,23 \
  --path 0,1,2,3,5,6,7,7,8,9,10,18,20,22,23 \
  --assumption 'Both source locations have raw value zero. The vector has room for both entries.' \
  --out clang-flow.html
```

This produced 24 blocks, 148 static instructions, 35 control edges, two loop returns and eight illustrative paths on our input. The first path has 34 dynamic occurrences. The assumptions belong only to that first path. Other paths demonstrate control flow, with no evidence about their feasibility, execution frequency or hardware timing. The inspector reads both architecture budgets by default. Pass `--arch arm64` or `--arch x86_64` to limit it to one.

## Read the result

- **Branches** shows every block, junction and successor in the selected function, including both alternatives at a conditional. T and F mark true and false. Switch edges use their values or default. Selecting an edge opens a path containing it when available. A dashed return to an earlier block represents a loop. Repeated visits have their own event IDs.
- **Green numbers prefixed with +** show the increase in running completion across all occurrences of that block. They add up to the known finish. Grey numbers are static instruction counts. **IR** expands each block into instructions. Select an event for the full printed instruction with incidental metadata omitted.
- **Dependencies** switches to the currently priced path. Input values and addresses appear on the left. The right side shows memory order and control boundaries. Selecting a site highlights its direct relationships. The diagram omits implicit issue-slot reservations. The ticker still accounts for their costs.
- **Play** advances the selection. Scrub the line, use the arrow keys outside a control, or select an individual instruction. The underlying strip marks the cost of each service. The ledger shows its position on the elapsed clock and its launch wait.
- **Balance** gives one unit to each issued ordinary operation and gives drains their fixed charge, then subtracts running completion. An upward step means work fit into time already occupied. The other modes show launch wait, charge and live values after the event. **Save** is the recoverable local cost for a one-unit service.
- **Service** changes one local charge against the recorded baseline. The resulting price includes the number of bound invocations from the caller. The plotted trace stays at the baseline. The caller link exposes its actual instructions. Select a bound call to return to the callee.
- **Save SVG** freezes the current graph and ticker plus the entire selected path up to 1,024 events. The complete view can be larger than a browser window.

## Coverage and limits

The exporter numbers blocks in LLVM definition order. It preserves call boundaries and emits a single batch of path records. A breadth-first traversal in each direction gives an entry prefix and return suffix for uncovered edges. An additional path is included only if it covers an edge still missing. This builds a small set of structural examples without enumerating all combinations. An exit may not return and a valid control sequence can still contradict the values in the program. Structural coverage never means execution coverage.

The viewer handles ordinary branches, switches and returning paths. Explicit routes must match their edges. A parent must be a separate, directly bound single-block function. The repeated child path is held fixed in all selected parent calls. Unresolved service terms remain marked. A function without a supported returning route cannot receive a path price.

The standalone report accepts up to 2,048 blocks, 65,536 static instructions, 8,192 edges, 256 scenarios and 18,000 child occurrences across scenarios. Explicit path arguments have a combined length limit of 64,000 characters. The embedded data limit is 12 MiB. Oversized inputs are refused. The report includes code, symbols, debug basenames and model observations. Keep it private unless the material is approved for sharing.

Tests can use a current Node.js interpreter for lightweight checks on generated controls and the exported sheet. The installed inspector and report reader have no Node.js dependency.
