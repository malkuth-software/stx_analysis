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
    p.add_argument("--leaves",action="store_true")
    p.add_argument("--strip-debug",action="store_true",help="drop debug locations on both sides for the narrow leaf pass")
    args=p.parse_args()
    if not 0<=args.pairs<=50: p.error('pairs outside 0..50')
    args.out.mkdir(exist_ok=False,parents=True)
    rows=[json.loads(line) for line in (args.scan/'index.ndjson').read_text().splitlines()]
    if not rows or any('error' in row for row in rows):
        p.error("incomplete scan")
    different=[]
    counts_total=dict(regions=0,ordered=0,elided_sites=0,leaves=0)
    metrics={m:dict(instructions=0,bytes=0,pairs_ns=[0]*args.pairs) for m in 'AB'}
    with (args.out/'compare.csv').open('w') as output:
        writer=csv.writer(output)
        writer.writerow(['id','name','pair','mode','ns','instructions','bytes','sha256','regions','ordered','elided_sites','leaves'])
        for pair in range(-1,args.pairs):
            for entry in rows:
                bc=(args.scan/entry['facts']).with_suffix('.bc')
                if args.strip_debug:
                    output_bc=args.out/bc.name
                    if pair<0:
                        subprocess.run(['opt','-strip-debug',bc,'-o',output_bc],check=True,timeout=240)
                    bc=output_bc
                digests={}
                for mode in (['A','B'] if pair%2==0 else ['B','A']):
                    target=args.out/(bc.stem+mode+'.o')
                    flags=['-stx-serial-regions'] if mode=='B' else []
                    if mode=='B' and args.leaves: flags.append('-stx-leaves')
                    measured=None
                    if pair<0:
                        flags.append('-verify-machineinstrs')
                        if mode=='B':
                            flags.append('-stx-count-regions')
                            if args.leaves: flags.append('-stx-leaf-report')
                    log=args.out/(bc.stem+mode+str(pair)+'.log')
                    with log.open('w') as f:
                        measured=compile_one(args.a if mode=='A' else args.b,bc,target,flags,f)
                    lines=log.read_text()
                    counts=[int(n)*int(on) for n,on in re.findall(r'^stx-region (\d+) ([01])$',lines,re.M)]
                    leaves=lines.count('stx-leaf ')
                    info=dict(regions=len(counts),ordered=sum(x>0 for x in counts),elided_sites=sum(counts),leaves=leaves)
                    size=target.stat().st_size
                    sites=instructions(target) if pair<0 else 0
                    if pair<0:
                        for k,v in info.items(): counts_total[k]+=v
                        metrics[mode]['instructions']+=sites
                        metrics[mode]['bytes']+=size
                    else:
                        metrics[mode]['pairs_ns'][pair]+=measured
                    digests[mode]=digest(target)
                    writer.writerow([bc.stem,Path(entry['file']).name,pair,mode,measured,
                                     sites if pair<0 else '',size,digests[mode],*info.values()])
                    output.flush()
                if digests['A']!=digests['B']:
                    different.append(dict(id=bc.stem,pair=pair))
    result=dict(format='stx.backend.1',inputs=len(rows),verified=True,counts=counts_total,
                variants=metrics,strip_debug=args.strip_debug,leaf_pass=args.leaves,different=different)
    (args.out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(len(rows),'units, verified and compared,',len(different),'differences',counts_total)
    if different and not args.leaves:
        raise SystemExit('serial rule changed object bytes, inspect the saved outputs')

if __name__=='__main__':
    main()
