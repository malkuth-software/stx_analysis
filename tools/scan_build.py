#!/usr/bin/env python3
"""Extract facts from trusted CMake compilation commands in an isolated build.
A compiler is chosen explicitly. Replay only reviewed inputs, never a shell.
"""
from pathlib import Path
import argparse
import concurrent.futures
import json
import os
import re
import shlex
import subprocess
import sys
import time


def arguments(entry):
    raw = entry.get("arguments") or shlex.split(entry["command"])
    flags = []
    i = 1
    while i < len(raw):
        flag = raw[i]
        if flag in ("-o","-MF","-MT","-MQ","-MJ","--serialize-diagnostics"):
            i += 2
            continue
        if flag in ("-c", "-MD", "-MMD", "-MP", "-MG", "-g", "-gsplit-dwarf"):
            i += 1
            continue
        if flag.startswith(("-ftime-trace", "-save-temps", "-gsplit-dwarf", "-fplugin=", "-fplugin-arg-")):
            i += 1
            continue
        if flag.startswith("@") or flag in ("-load", "-plugin", "-add-plugin"):
            raise ValueError("review and expand response files or custom plugins first")
        if flag == '-Xclang' and raw[i+1] in ('-include-pch','-include') and 'cmake_pch' in raw[i+3]:
            i += 4
            continue
        flags.append(flag)
        i += 1
    return flags


def task(work):
    number, entry, args = work
    stem = args.output / f"{number:05d}"
    facts = stem.with_suffix('.jsonl')
    bc = stem.with_suffix('.bc')
    note = stem.with_suffix('.log')
    started = time.monotonic()
    command = [str(args.compiler), *arguments(entry), '-gline-tables-only', '-emit-llvm', '-c', '-o', str(bc)]
    if args.trace:
        command.append('-ftime-trace=' + str(stem.with_suffix('.time.json')))
    with note.open('w') as err:
        subprocess.run(command, cwd=entry['directory'], check=True, stderr=err, timeout=600)
        with facts.open("w") as stream:
            subprocess.run([args.extract, bc], check=True, stdout=stream, stderr=err, timeout=240)
    if not args.keep:
        bc.unlink()
    if not note.stat().st_size:
        note.unlink()
    return dict(file=entry["file"], facts=facts.name, seconds=round(time.monotonic() - started, 4))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("database", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--compiler", type=Path, required=True)
    p.add_argument("--extract", type=Path, required=True)
    p.add_argument("--match", default=".")
    p.add_argument("--target", default=".")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--keep", action="store_true")
    p.add_argument("--trace", action="store_true")
    args = p.parse_args()
    if not 1 <= args.jobs <= 16:
        p.error("jobs outside 1..16")
    args.output = args.output.resolve()
    args.compiler = args.compiler.absolute()
    args.extract = args.extract.absolute()
    args.output.mkdir(exist_ok=False, parents=True)
    selected = []
    for i, entry in enumerate(json.loads(args.database.read_bytes())):
        if (Path(entry['file']).suffix in ('.cc','.cpp','.cxx','.mm')
                and re.search(args.match,entry['file']) and re.search(args.target, entry.get('output', ''))):
            selected.append((i, entry, args))
    if not selected:
        p.error("no matching inputs")
    print(len(selected), "compile commands", flush=True)
    failed = 0
    with (args.output / 'index.ndjson').open('w') as index:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            tasks = {pool.submit(task, w): w[0] for w in selected}
            for i, future in enumerate(concurrent.futures.as_completed(tasks), 1):
                try:
                    row = future.result()
                except (ValueError, OSError, subprocess.SubprocessError) as error:
                    failed += 1
                    row = dict(error=str(error), index=tasks[future])
                print(json.dumps(row), file=index, flush=True)
                if i % 25 == 0 or i == len(selected):
                    print(i, 'done', failed, 'failed', flush=True)
    return int(failed != 0)


if __name__ == "__main__":
    sys.exit(main())
