#!/bin/sh
# Compile separately so the instrumented IR is exactly the input to llc.
set -eu
root=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
build=${1:?pass the CMake build folder}
out=${2:?pass a new output folder}
mkdir "$out"
cxx=${CXX:-clang++}
"$cxx" -std=c++20 -O3 -gline-tables-only -emit-llvm -c "$root/examples/walk.cpp" -o "$out/walk.bc"
"$cxx" -std=c++20 -O3 -c "$root/examples/demo.cpp" -o "$out/demo.o"
llc -O3 -filetype=obj "$out/walk.bc" -o "$out/walk.o"
"$cxx" "$out/demo.o" "$out/walk.o" -o "$out/walk"
"$build/stx-extract" "$out/walk.bc" > "$out/walk.jsonl"
for symbol in serial quartets striped predicate; do
    name=$(python3 -B -c 'import sys,json; items=[json.loads(s)["function"] for s in open(sys.argv[1]) if sys.argv[2] in json.loads(s)["function"]]; assert len(items)==1; print(items[0])' "$out/walk.jsonl" "$symbol")
    "$build/stx-extract" "$out/walk.bc" "$name" "$out/$symbol.bc" > "$out/$symbol.jsonl"
    llc -O3 -filetype=obj "$out/$symbol.bc" -o "$out/$symbol.o"
    "$cxx" ${STX_LINK_FLAGS:-} "$out/demo.o" "$out/$symbol.o" "$build/libstx-record.a" -o "$out/$symbol"
    "$out/$symbol" 4096 499 1 717 > "$out/$symbol.csv" 2> "$out/$symbol.events"
    python3 -B "$root/tools/analyze.py" "$out/$symbol.jsonl" --trace "$out/$symbol.events" --top 2 --export "$out/$symbol.graph"
done
