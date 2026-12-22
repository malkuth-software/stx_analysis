#!/usr/bin/env python3
"""Differential replay of frozen optimized bitcode with two llc builds."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

def compile_one(llc,bc,target,flags,diagnostics):
    cmd=[llc,'-O3','-filetype=obj',*flags,bc,'-o',target]
    start=time.monotonic_ns()
    subprocess.run(cmd,stderr=diagnostics,check=True,timeout=600)
    return time.monotonic_ns()-start


def digest(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def instructions(file):
    listing=subprocess.check_output(['llvm-objdump','--no-show-raw-insn','-d',file],text=True)
    return len(re.findall(r'^\s*[0-9a-f]+:\s+[a-zA-Z]',listing,re.M))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("scan",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--a",type=Path,required=True)
    p.add_argument("--b",type=Path,required=True)
    p.add_argument("--pairs",type=int,default=0)
    args=p.parse_args()
    args.out.mkdir(exist_ok=False,parents=True)
    rows=[json.loads(line) for line in (args.scan/'index.ndjson').read_text().splitlines()]
    if not rows or any('error' in row for row in rows):
        p.error("incomplete scan")
    with (args.out/'compare.csv').open('w') as output:
        writer=csv.writer(output)
        writer.writerow(['id','name','pair','mode','ns','instructions','bytes','sha256','regions','ordered','elided_sites'])
        for pair in range(-1,args.pairs):
            for entry in rows:
                bc=(args.scan/entry['facts']).with_suffix('.bc')
                for mode in (['A','B'] if pair%2==0 else ['B','A']):
                    target=args.out/(bc.stem+mode+'.o')
                    flags=['-stx-serial-regions'] if mode=='B' else []
                    measured=None
                    if pair<0:
                        flags.append('-verify-machineinstrs')
                        if mode=='B':
                            flags.append('-stx-count-regions')
                    log=args.out/(bc.stem+mode+'.log')
                    with log.open('w') as f:
                        measured=compile_one(args.a if mode=='A' else args.b,bc,target,flags,f)
                    counts=[int(n)*int(on) for n,on in re.findall(r'^stx-region (\d+) ([01])$',log.read_text(),re.M)]
                    writer.writerow([bc.stem,Path(entry['file']).name,pair,mode,measured,
                                     instructions(target) if pair<0 else '',target.stat().st_size,digest(target),
                                     len(counts),sum(x>0 for x in counts),sum(counts)])
                    output.flush()
        print(len(rows),'units, verified and compared')

if __name__=='__main__':
    main()
