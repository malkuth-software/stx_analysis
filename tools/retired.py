#!/usr/bin/env python3
"""Read Clang -ftime-report row timers with a Darwin instruction column.
Rows from distinct tables can overlap. The last clang time report is the
phase denominator. Never sum all tables or add the Total row to a phase.
"""
import argparse
from collections import Counter,defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re

PART=r'\s*([0-9]+\.[0-9]+)\s*\(\s*[0-9.]+%\)'
ROW=re.compile(r'^'+PART*4+r'\s+([0-9]+)\s+(.+?)\s*$')
NAME=re.compile(r'^[0-9]+-([A-Z])-([0-9]+)\.log$')
PHASES=('Front end','LLVM IR generation','Optimizer','Machine code generation')
PASSES=('Machine Instruction Scheduler','PostRA Machine Instruction Scheduler',
        'InlinerPass','InstCombinePass','EarlyCSEPass','SROAPass','GVNPass',
        'SimplifyCFGPass','DSEPass','JumpThreadingPass','PostOrderFunctionAttrsPass',
        'Greedy Register Allocator','AArch64 Instruction Selection',
        'X86 DAG->DAG Instruction Selection','Virtual Register Rewriter',
        'Register Coalescer','STX checked integer leaves')


def read(lines):
    outer=False
    totals=Counter()
    duration=Counter()
    for line in lines:
        if line.strip()=='Clang time report':
            if outer: raise ValueError('expected a single top-level Clang report')
            outer=True
            continue
        row=ROW.match(line)
        if not row: continue
        title=row[6]
        if outer and (title=='Total' or title in PHASES):
            if title in totals: raise ValueError('duplicate top-level timer')
        elif outer or title not in PASSES:
            continue
        totals[title]+=int(row[5])
        duration[title]+=int(Decimal(row[4])*1000000)
    if not totals.get('Total'):
        raise ValueError('expected a Darwin Clang timer report with an instruction column')
    if sum(totals[x] for x in PHASES)>totals['Total']:
        raise ValueError('phase count exceeds denominator')
    return totals,duration


def aggregate(directory):
    groups=defaultdict(list)
    for path in sorted(directory.glob('*.log')):
        m=NAME.match(path.name)
        if not m: continue
        with path.open() as f: groups[(m[1],int(m[2]))].append(read(f))
    if not groups: raise ValueError('no matching log files')
    rows=[]
    for (variant,pair),values in sorted(groups.items()):
        counts=Counter()
        times=Counter()
        for instructions,duration in values:
            counts.update(instructions)
            times.update(duration)
        rows.append(dict(variant=variant,pair=pair,units=len(values),instructions=dict(counts),wall_us=dict(times)))
    return dict(format='stx.clang-timers.1',groups=rows)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    args=p.parse_args()
    print(json.dumps(aggregate(args.directory),indent=2))
