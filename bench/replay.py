#!/usr/bin/env python3
"""Replay trusted CMake C++ entries as actual object compilations, alternating compilers."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from scan_build import arguments


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--match",required=True)
    p.add_argument("--a",type=Path,required=True)
    p.add_argument("--b",type=Path)
    p.add_argument("--common",action="append",default=[])
    p.add_argument("--candidate",action="append",default=[])
    p.add_argument("--pairs",type=int,default=3)
    p.add_argument("--profile",action="store_true")
    args=p.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    commands=json.loads(args.database.read_bytes())
    inputs=[(i,x) for i,x in enumerate(commands) if re.search(args.match, x['file'])]
    if not inputs or args.pairs<1:
        p.error('empty corpus or invalid pair count')
    print(len(inputs),"units",flush=True)
    with (root/'times.csv').open('w') as result:
        writer=csv.writer(result)
        writer.writerow('index name pair compiler wall_ns bytes sha256'.split())
        for pair in range(args.pairs):
            for i,entry in inputs:
                binary=root/f'{i:05d}.o'
                for variant in (['A','B'][::(-1 if pair%2 else 1)] if args.b else ['A']):
                    compiler=args.a if variant=='A' else args.b
                    flags=[*arguments(entry),*args.common]
                    if variant=='B':
                        flags.extend(args.candidate)
                    tag=f'{i:05d}-{variant}-{pair}'
                    if args.profile:
                        flags.extend(('-ftime-report', '-ftime-trace='+str(root/(tag+'.time.json'))))
                    cmd=[str(compiler.absolute()), *flags, '-c','-o',str(binary)]
                    with (root/(tag+'.log')).open('w') as log:
                        start=time.monotonic_ns()
                        subprocess.run(cmd,cwd=entry['directory'],check=True,stderr=log,timeout=900)
                        elapsed=time.monotonic_ns()-start
                    writer.writerow([i, Path(entry['file']).name,pair,variant,elapsed,binary.stat().st_size,checksum(binary)])
                    result.flush()
                    if pair==0:
                        binary.replace(root/(tag+'.o'))
                    else:
                        binary.unlink()
                print(pair,entry['file'].split('/')[-1],flush=True)


if __name__=='__main__':
    main()
