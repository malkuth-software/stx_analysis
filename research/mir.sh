#!/bin/sh
# AArch64 host with LLVM 23.1.7. Use a fresh directory.
set -eu
root=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
out=${1:?new output directory}
mkdir "$out"
cd "$out"
clang++ -std=c++20 -O2 -S -emit-llvm "$root/examples/fold.cpp" -o fold.ll
llc -O2 -verify-machineinstrs -stop-before=machine-scheduler fold.ll -o before.mir
llc -O2 -verify-machineinstrs -filetype=obj fold.ll -o stock.o
python3 -B "$root/research/priroda.py" before.mir chosen.mir --exact 50000 >plan.json
llc -O2 -verify-machineinstrs -start-after=virtregrewriter -filetype=obj chosen.mir -o proposed.o
clang++ -std=c++20 -O2 -c "$root/examples/check_fold.cpp" -o check.o
for variant in stock proposed; do
    clang++ check.o "$variant.o" -o "$variant"
    "./$variant"
    llvm-objdump -d "$variant.o" >"$variant.s"
done
cat plan.json
cat stock.s proposed.s
