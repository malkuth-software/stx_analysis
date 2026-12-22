#!/usr/bin/env python3
"""Controlled experiment on a trusted CMake C++ compilation database.

Replays the largest identical compile environment in a target. Each pair includes
a fresh PCH charge and full object digests. This is an experiment, not a cache.
"""
from collections import Counter, defaultdict
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
import concurrent.futures


def shape(entry):
    args = entry.get('arguments') or shlex.split(entry['command'])
    if args[-4]!='-o' or args[-2]!='-c' or args[-1]!=entry['file']:
        raise ValueError('expected CMake -o FILE -c SOURCE tail')
    if any(a.startswith(('@','-save-temps','-ftime-trace','-include-pch','-fprofile','-MJ','-MF')) or
           a in ('-Xclang','-MD','-MMD','-include') for a in args):
        raise ValueError("requires original uninstrumented commands with no other PCH")
    return (entry['directory'], *args[:-4])


def execute(command, cwd, log):
    with log.open('wb') as f:
        start=time.monotonic_ns()
        subprocess.run(command, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=900)
        return time.monotonic_ns()-start


def size(rows):
    return len(rows[1])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('target')
    p.add_argument('header',nargs='+')
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--pairs',type=int,default=2)
    p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--rotation',type=int,default=0)
    args=p.parse_args()
    if not 1<=args.pairs<=30 or not 1<=args.jobs<=12 or args.limit<0:
        p.error("bad bounds")
    where=args.output.resolve()
    where.mkdir(parents=True,exist_ok=False)
    groups=defaultdict(list)
    for entry in json.loads(args.database.read_bytes()):
        if args.target in entry['output'] and entry['file'].endswith('.cpp'):
            groups[shape(entry)].append(entry['file'])
    if not groups:
        p.error("empty selection")
    (directory,*command),files=max(groups.items(),key=size)
    total=len(files)
    if args.limit and args.limit<len(files):
        files=[files[(i*total//args.limit+args.rotation)%total] for i in range(args.limit)]
    prefix=where/'prefix.hpp'
    for header in args.header:
        if not all(c.isalnum() or c in './_+-' for c in header):
            p.error("unsupported include spelling")
    prefix.write_text(''.join('#include <'+h+'>\n' for h in args.header))
    pch=where/'prefix.pch'
    def render(item):
        i, source=item
        obj=where/(str(i)+'.o')
        log=where/(str(i)+variant+'.log')
        dt=execute([*command,*flags,'-o',str(obj),'-c',source],directory,log)
        return [i,Path(source).name,dt,obj,log]
    with (where/'runs.csv').open('w') as out,(where/'units.csv').open('w') as units:
        writer=csv.writer(out)
        details=csv.writer(units)
        writer.writerow(['pair','variant','files','jobs','pch_ns','wall_ns','digest_mismatches','nonempty_logs'])
        details.writerow(['pair','variant','index','name','wall_ns','bytes','sha256','log_bytes'])
        expected={}
        for pair in range(args.pairs):
            for variant in (['A','B'] if pair%2==0 else ['B','A']):
                pch_ns=0
                flags=[]
                start=time.monotonic_ns()
                if variant=='B':
                    pch_ns=execute([*command,'-x','c++-header',str(prefix),'-o',str(pch)],directory,where/'prefix.log')
                    flags=['-include-pch',str(pch)]
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as workers:
                    records=list(workers.map(render,enumerate(files)))
                elapsed=time.monotonic_ns()-start
                mismatch=diagnostics=0
                for i,name,dt,obj,log in records:
                    with obj.open('rb') as f:
                        digest=hashlib.file_digest(f,'sha256').hexdigest()
                    diagnostics+=log.stat().st_size!=0
                    details.writerow([pair,variant,i,name,dt,obj.stat().st_size,digest,log.stat().st_size])
                    mismatch+=digest!=expected.setdefault(i,digest)
                result=[pair,variant,len(files),args.jobs,pch_ns,elapsed,mismatch,diagnostics]
                writer.writerow(result)
                out.flush()
                units.flush()
                print(result,flush=True)
    if any(row['digest_mismatches']!='0' for row in csv.DictReader((where/'runs.csv').open())):
        raise SystemExit('Non-identical objects. Inspect before using this prefix.')


if __name__ == '__main__':
    main()
