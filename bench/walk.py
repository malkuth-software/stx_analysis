#!/usr/bin/env python3
"""Keep static counts, event counts, dependency estimates and observed times separate."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys

TOOLS=Path(__file__).resolve().parents[1]/'tools'
KERNELS=('serial','quartets','striped')
SEEDS=(717,3721,92821)


def output(args):
    return subprocess.check_output(args, text=True, timeout=300)


def machine(toy):
    text=output(['llc','-O3','-stop-after=virtregrewriter',toy/'walk.bc','-o','-'])
    listing=output(['llvm-objdump','-d','--no-show-raw-insn',toy/'walk.o'])
    symbols=output(['llvm-nm','-n',toy/'walk.o'])
    parts=re.split(r'(?m)^([0-9a-f]+) <[^>]+>:\s*$',listing)
    sections={int(key,16):text for key,text in zip(parts[1::2],parts[2::2])}
    report={}
    for name in KERNELS:
        body,=[s for s in re.split(r'(?m)^name:\s+',text)[1:] if name in s.splitlines()[0]]
        # Mach-O can print a section alias (ltmp0) for the first function.
        # Resolve the symbol address independently before counting its body.
        address,=re.findall(r'(?m)^([0-9a-f]+) [Tt] \S*'+name+r'\S*$',symbols)
        asm=sections[int(address,16)]
        report[name]=dict(post_ra_spill_slots=body.count('type: spill-slot'),
                          static_instructions=len(re.findall(r'(?m)^\s*[0-9a-f]+:\s+[a-zA-Z]',asm)))
        if not report[name]['static_instructions']:
            raise ValueError('unrecognized disassembly')
    return report


def observations(toy):
    results={}
    for name in (*KERNELS,'predicate'):
        by_weight={}
        for weight in (2,8,32,128):
            data=json.loads(output([sys.executable,'-B',TOOLS/'analyze.py',toy/(name+'.jsonl'),
                                    '--trace',toy/(name+'.events'),'--json','--top','1','--load',str(weight)]))
            row,=data['findings']
            by_weight[weight]=dict(median=data['full_window_median_span'],max=row['span'],
                                   guarded=row['guarded_span'],transport=row['critical']['transport'],
                                   transform=row['critical']['transform'],load_depth=row['operand_load_depth'],
                                   peak=row['peak_live_values'],predicate_ready=row['predicate_ready'])
        results[name]=dict(events=data['counts']['events'],executed=data['executed'],
                           static_sites=data['counts']['sites'],windows=data['counts']['windows'],by_weight=by_weight)
    return results


def median(values):
    return int(statistics.median(values))


def measure(toy,out,cells,steps,rounds):
    samples=[]
    for seed in SEEDS:
        text=output([toy/'walk',str(cells),str(steps),str(rounds),str(seed)])
        rows=list(csv.DictReader(io.StringIO(text)))
        if len(rows)!=rounds or len({r['checksum'] for r in rows})!=1:
            raise RuntimeError('incomplete or inconsistent run')
        samples.extend(rows)
    with (out/f'walk-{cells}.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=samples[0].keys())
        writer.writeheader()
        writer.writerows(samples)
    stats={}
    for kernel in KERNELS:
        times=[int(row[kernel+'_ns']) for row in samples]
        if min(times)<=0:
            raise RuntimeError('timer resolution')
        q=statistics.quantiles(times,n=4,method='inclusive')
        ratios=[int(row['serial_ns'])/t for row,t in zip(samples,times)]
        stats[kernel]=dict(median_ns=median(times),q1_ns=int(q[0]),q3_ns=int(q[2]),min_ns=min(times),
                           max_ns=max(times),wins=sum(r>1 for r in ratios),
                           median_paired_speedup=round(statistics.median(ratios),4))
    return dict(cells=cells,steps_per_lane=steps,rounds=len(samples),stats=stats)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('toy',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--rounds',type=int,default=18)
    args=p.parse_args()
    if not 6<=args.rounds<=60 or args.rounds%6:
        p.error("rounds must be a multiple of six from 6 to 60")
    args.out.mkdir(parents=True,exist_ok=False)
    summary=dict(format='stx.walk.1',arch=platform.machine(),os=platform.system(),
                 compiler=output([os.getenv('CXX','clang++'),'--version']).splitlines()[0],
                 llc=output(['llc','--version']).strip().splitlines()[0],
                 seeds=SEEDS,steps_in_trace=499,cells_in_trace=4096,trace_seed=717,
                 machine=machine(args.toy),trace=observations(args.toy),times=[])
    for cells,steps in ((4096,16384),(65536,8192),(1048576,65536),(4194304,131072)):
        sample=measure(args.toy,args.out,cells,steps,args.rounds)
        summary['times'].append(sample)
        print(cells,[(name,record['median_ns'],record['median_paired_speedup'])
                     for name,record in sample['stats'].items()],flush=True)
    (args.out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary['machine'])


if __name__=='__main__':
    main()
