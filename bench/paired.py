#!/usr/bin/env python3
"""Compare complete trusted CMake object populations with fixed workers and verified output.

Every selected command runs once per variant. A prefix is chosen only inside
one original command context. Set an explicit target prefix, or suggest
headers from previous time traces. Every prefix is rebuilt inside each run.
"""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from headers import inclusive
from prefix import shape


def checksum(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


@dataclass
class Unit:
    key:int
    file:str
    context:tuple
    target:str
    header:str=''
    group:int=-1


def command_of(unit,alternate,args):
    directory,driver,*command=unit.context
    if args.a:
        driver=str(args.b if alternate else args.a)
        command=[flag for flag in command if not flag.startswith(('-fplugin=','-fplugin-arg-'))]
    flags=args.candidate if alternate else []
    return [driver,*command,*flags],directory


def select(args):
    commands=json.loads(args.database.read_bytes())
    selected=[]
    visited=set()
    contexts=defaultdict(Counter)
    definitions=dict(pair.split('=',1) for pair in args.prefix)
    for line in (args.scan/'index.ndjson').read_text().splitlines():
        entry=json.loads(line)
        if 'facts' not in entry: raise ValueError('scan incomplete')
        i=int(Path(entry['facts']).stem)
        if i in visited or not 0<=i<len(commands) or commands[i]['file']!=entry['file']:
            raise ValueError('database and scan do not correspond')
        visited.add(i)
        ctx=shape(commands[i])
        target=commands[i]['output'].split('.dir/')[0].split('/')[-1]
        unit=Unit(i,entry['file'],ctx,target)
        selected.append(unit)
        if target in definitions and unit.file.endswith('.cpp'):
            unit.header=definitions[target]
            contexts[ctx][unit.header]+=1
            continue
        if not args.header or not unit.file.endswith('.cpp'): continue
        _,times=inclusive(json.loads((args.scan/f'{i:05d}.time.json').read_bytes()))
        scores={header:max((v for name,v in times.items() if name.endswith('/'+header)),default=0)
                for header in args.header}
        best=max(scores,key=scores.get)
        if scores[best]>=args.threshold:
            unit.header=best
            contexts[ctx][best]+=1
    selected.sort(key=ordinal)
    if not selected: raise ValueError("no inputs")
    bundles={}
    for unit in selected:
        if unit.header and contexts[unit.context][unit.header]>=args.minimum:
            key=unit.context,unit.header
            unit.group=bundles.setdefault(key,len(bundles))
        else: unit.header=''
    if args.limit:
        selected=[selected[i*len(selected)//args.limit] for i in range(args.limit)] if args.limit<len(selected) else selected
    return selected


def ordinal(item):
    return item.key


def execute(command,directory,log):
    with log.open('wb') as f:
        start=time.monotonic_ns()
        p=subprocess.run(command,cwd=directory,stdout=f,stderr=subprocess.STDOUT,timeout=600)
        elapsed=time.monotonic_ns()-start
    return elapsed,p.returncode


def run(args,units):
    root=args.out.resolve()
    root.mkdir(exist_ok=False,parents=True)
    packs={}
    summary=defaultdict(Counter)
    for item in units:
        if item.group>=0: packs[item.group]=item
        summary[item.target][item.header or 'no prefix']+=1
    for index,item in packs.items():
        (root/f'prefix-{index}.hpp').write_text('#include <'+item.header+'>\n')
    (root/'population.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(len(units),'units',len(packs),'prefixes',dict(summary),flush=True)
    expected={}
    failures=0
    with (root/'runs.csv').open('w') as runs,(root/'details.csv').open('w') as details:
        totals=csv.writer(runs)
        rows=csv.writer(details)
        totals.writerow('run mode units workers pch_count covered pch_ns total_ns bad_objects diagnostics changed_logs failed'.split())
        rows.writerow('run mode index target file header ns returncode digest log_digest'.split())
        for index,mode in enumerate(args.order):
            alt=mode=='B'
            prefix_ns=0
            failed_packs=set()
            start=time.monotonic_ns()
            if alt:
                for number,item in packs.items():
                    cmd,cwd=command_of(item,True,args)
                    pre=root/f'prefix-{number}.hpp'
                    pch=root/f'{index}-{number}.pch'
                    elapsed,code=execute([*cmd,'-x','c++-header',str(pre),'-o',str(pch)],cwd,
                                         root/f'{index}-{number}-pch.log')
                    prefix_ns+=elapsed
                    if code: failed_packs.add(number)
            def compile_unit(item):
                dest=root/f'{item.key:05d}.o'
                log=root/f'{index}-{item.key:05d}.log'
                cmd,cwd=command_of(item,alt,args)
                if alt and item.group>=0:
                    if item.group in failed_packs:
                        log.write_text('failed prefix\n')
                        return item,0,-1,dest,log
                    cmd.extend(['-include-pch',str(root/f'{index}-{item.group}.pch')])
                elapsed,code=execute([*cmd,'-o',str(dest),'-c',item.file],cwd,log)
                return item,elapsed,code,dest,log
            with ThreadPoolExecutor(max_workers=args.jobs) as executor:
                outputs=list(executor.map(compile_unit,units))
            wall=time.monotonic_ns()-start
            different=errors=changed_logs=diagnostics=0
            for item,elapsed,code,dest,log in outputs:
                digest=checksum(dest) if not code else ''
                messages=checksum(log)
                diagnostics+=int(log.stat().st_size!=0)
                baseline=expected.setdefault(item.key,(digest,messages))
                different+=int(not code and digest!=baseline[0])
                changed_logs+=int(messages!=baseline[1])
                errors+=int(code!=0)
                rows.writerow([index,mode,item.key,item.target,Path(item.file).name,item.header if alt else '',
                               elapsed,code,digest,messages])
            coverage=sum(int(item.group>=0) for item in units) if alt else 0
            result=[index,mode,len(units),args.jobs,len(packs) if alt else 0,coverage,prefix_ns,wall,
                    different,diagnostics,changed_logs,errors]
            totals.writerow(result)
            runs.flush()
            details.flush()
            print(result,flush=True)
            failures+=different+errors+changed_logs
            if errors or (different and not args.compare_codegen): break
    if failures:
        raise SystemExit('Differences or failures detected. Review details before interpreting any times.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path)
    p.add_argument('scan',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--jobs',type=int,default=3)
    p.add_argument('--order',default='ABBA')
    p.add_argument('--header',action='append',default=[])
    p.add_argument('--prefix',action='append',default=[],metavar='TARGET=HEADER',
                   help='force a reviewed prefix for matching C++ groups, overriding suggestions')
    p.add_argument('--threshold',type=int,default=80000,help='minimum observed inclusive source microseconds')
    p.add_argument('--minimum',type=int,default=24,help='minimum users of one prefix')
    p.add_argument('--limit',type=int,default=0,help='uniform pilot population, 0 selects all')
    p.add_argument('--a',type=Path,help='replace the toolchain, dropping its plugins on both sides')
    p.add_argument('--b',type=Path)
    p.add_argument('--candidate',action='append',default=[])
    p.add_argument('--compare-codegen',action='store_true',help='finish the comparison even if bytes differ')
    args=p.parse_args()
    if not re.fullmatch('A[AB]{1,15}',args.order) or 'B' not in args.order:
        p.error('order starts with A and must include B')
    if not 1<=args.jobs<=12 or args.limit<0 or args.minimum<2 or args.threshold<1:
        p.error('invalid bounds')
    if bool(args.a)!=bool(args.b): p.error('specify both compiler paths together')
    if args.a: args.a,args.b=args.a.absolute(),args.b.absolute()
    if any(key.count('=')!=1 for key in args.prefix):
        p.error('expected TARGET=HEADER')
    spellings=[h.split('=')[1] for h in args.prefix]+args.header
    if any(not re.fullmatch(r'[A-Za-z0-9_+./-]+',h) or '..' in h or h.startswith('/') for h in spellings):
        p.error('use relative header spellings')
    run(args,select(args))
