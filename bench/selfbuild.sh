#!/bin/sh
# Compare two stage-one Clangs building identical, unpatched stage-two sources.
# Use only on an isolated build worker. Keep the complete build artifacts.
set -eu
source_tree=${1:?llvm-project source root}
stock=${2:?stock bin directory}
trial=${3:?candidate bin directory}
out=${4:?fresh results directory}
jobs=${5:-4}
case "$jobs" in [1-8]) ;; *) echo "expected 1..8 workers" >&2; exit 1 ;; esac
mkdir "$out"
out=$(cd "$out" && pwd)
source_tree=$(cd "$source_tree" && pwd)
stock=$(cd "$stock" && pwd)
trial=$(cd "$trial" && pwd)
test -x "$stock/clang++"
test -x "$trial/clang++"
test -f "$source_tree/llvm/CMakeLists.txt"
if grep -q stxOrdered "$source_tree/llvm/lib/CodeGen/MachineScheduler.cpp"; then
    echo 'Use unmodified sources as the workload' >&2
    exit 2
fi
"$stock/clang++" --version > "$out/stock-version.txt"
"$trial/clang++" --version > "$out/trial-version.txt"
printf '%s\n' 'int test(int a) { return (a ^ 37) + 1; }' > "$out/test.cpp"
"$trial/clang++" -O3 -mllvm -stx-serial-regions -mllvm -stx-count-regions -c "$out/test.cpp" -o "$out/test.o" 2> "$out/probe.log"
grep -q '^stx-region ' "$out/probe.log"
printf 'run,variant,jobs,wall_ns\n' > "$out/runs.csv"
i=0
for variant in A B B A; do
    i=$((i+1))
    build="$out/build"
    compiler="$stock"
    flags="-O3 -DNDEBUG"
    if test "$variant" = B; then
        compiler="$trial"
        flags="$flags -mllvm -stx-serial-regions"
    fi
    export CC="$compiler/clang" CXX="$compiler/clang++"
    echo "Configuring $i $variant"
    cmake -G Ninja -S "$source_tree/llvm" -B "$build" -DCMAKE_BUILD_TYPE=Release \
      '-DLLVM_ENABLE_PROJECTS=clang;lld' '-DLLVM_TARGETS_TO_BUILD=AArch64;X86' \
      "-DCMAKE_CXX_FLAGS_RELEASE=$flags" "-DCMAKE_C_FLAGS_RELEASE=$flags" \
      -DLLVM_ENABLE_ASSERTIONS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF \
      -DLLVM_ENABLE_LIBXML2=OFF -DLLVM_ENABLE_ZSTD=OFF -DLLVM_ENABLE_ZLIB=OFF \
      -DLLVM_PARALLEL_LINK_JOBS=1 -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
      -DLLVM_ENABLE_WERROR=OFF -DCLANG_ENABLE_STATIC_ANALYZER=ON -DLLVM_ENABLE_BINDINGS=OFF \
      -DLLVM_CCACHE_BUILD=OFF > "$out/$i-config.log" 2>&1
    echo "Building $i $variant"
    python3 -B - "$out" "$i" "$variant" "$jobs" <<'PY'
import os, sys, time, subprocess, csv, pathlib
out, index, mode, jobs = sys.argv[1:]
os.chdir(out)
with open(index+'-build.log','w') as f:
    print('load before',os.getloadavg(),file=f,flush=True)
    start=time.monotonic_ns()
    subprocess.run(['ninja','-C','build','-j',jobs,'clang','lld','llc','clang-resource-headers'],
                   stdout=f,stderr=subprocess.STDOUT,check=True)
    elapsed=time.monotonic_ns()-start
    print('load after',os.getloadavg(),file=f)
with open('runs.csv','a') as f:
    csv.writer(f).writerow([index,mode,jobs,elapsed])
print(index,mode,elapsed/1e9,'s')
PY
    "$build/bin/clang++" -O3 -c "$out/test.cpp" -o "$out/test-$i.o"
    ninja -C "$build" -t graph clang lld llc clang-resource-headers > "$out/$i.dot"
    mv "$build" "$out/$i-$variant"
done
