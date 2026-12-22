#!/usr/bin/env python3
"""Inspect macro evidence at actual scheduling cuts, then optionally compare separately compiled objects."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import re
import subprocess
from backend import instructions,digest

REASONS=['projected','architecture','size','context_limit','boundary','operands','edge',
         'unresolved_registers','above_budget','history_limit','calendar_conflict']


def read(log):
    summary=Counter()
    with log.open() as lines:
        for line in lines:
            if not line.startswith('stx-cut '):
                if line.strip(): summary['other_output']+=1
                continue
            fields=list(map(int,line.split()[1:]))
            if len(fields)!=19: raise ValueError('region record mismatch')
            (reason,size,general,vector,through,arrival,tail,load,branch,work,span,inversion,opaque,
             source,peak,new_peak,area,new_area,ready)=fields
            summary['regions']+=1
            summary[REASONS[reason]]+=1
            if reason: continue
            summary['observed_sites']+=size
            summary['with_live_through']+=through!=0
            summary['upstream']+=arrival!=0
            summary['downstream']+=tail!=0
            summary['feeds_load']+=load!=0
            summary['feeds_branch']+=branch!=0
            summary['moved']+=inversion!=0
            summary['opaque_surroundings']+=opaque!=0
            summary['checked_source']+=source!=0
            summary['checked_liveness']+=peak!=0 or new_peak!=0
            if ready:
                if not (span<source and new_area<=area and new_peak<=peak and not opaque):
                    raise ValueError('invalid admission')
                summary['admitted']+=1
                summary['admitted_sites']+=size
                summary['source_span']+=source
                summary['assigned_span']+=span
    return summary


def slots(path):
    counts=Counter()
    with path.open() as lines:
        function=None
        for line in lines:
            if line.startswith('name:'): function=line[5:].strip()
            if 'type: spill-slot' in line: counts[function]+=1
    return counts


def run(args):
    inputs=[json.loads(line) for line in (args.scan/'index.ndjson').read_text().splitlines()]
    if not inputs or any('facts' not in e for e in inputs): raise ValueError('incomplete scan')
    inputs.sort(key=key)
    if args.limit:
        inputs=[inputs[i*len(inputs)//args.limit] for i in range(args.limit)] if args.limit<len(inputs) else inputs
    root=args.out.resolve()
    root.mkdir(exist_ok=False,parents=True)
    def examine(entry):
        base=Path(entry['facts']).stem
        bc=(args.scan/(base+'.bc')).resolve()
        if bc.parent!=args.scan.resolve() or not base.isdecimal(): raise ValueError('path')
        clean=root/(base+'.bc')
        subprocess.run([args.opt,'-strip-debug',bc,'-o',clean],check=True,timeout=240)
        def emit(kind,apply,output):
            flags=['-stx-apply-regions'] if apply else []
            extra=['-filetype=obj','-stx-region-facts'] if kind=='o' else ['-stop-after=virtregrewriter']
            with output.with_suffix('.'+kind+'.log').open('w') as log:
                subprocess.run([args.llc,'-O3','-verify-machineinstrs',*flags,*extra,clean,'-o',output],
                               stdout=log,stderr=subprocess.STDOUT,check=True,timeout=480)
        stock=root/(base+'-A.o')
        trial=root/(base+'-B.o')
        emit('o',False,stock)
        c=read(stock.with_suffix('.o.log'))
        if args.trial and c['admitted']:
            emit('o',True,trial)
            alternative=read(trial.with_suffix('.o.log'))
            c['trial_admissions']=alternative['admitted']
            c['tested']=1
            c['changed']=int(digest(stock)!=digest(trial))
            c['original_sites']=instructions(stock)
            c['trial_sites']=instructions(trial)
            if c['changed']:
                old=stock.with_suffix('.mir')
                new=trial.with_suffix('.mir')
                emit('mir',False,old)
                emit('mir',True,new)
                a,b=slots(old),slots(new)
                c['original_slots']=sum(a.values())
                c['trial_slots']=sum(b.values())
                c['additional_slots']=sum((b-a).values())
                c['removed_slots']=sum((a-b).values())
                old.unlink()
                new.unlink()
        if not args.keep: clean.unlink()
        return dict(id=base,unit=Path(entry['file']).name,counts=c)
    totals=Counter()
    with (root/'units.jsonl').open('w') as results,ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for i,record in enumerate(pool.map(examine,inputs),1):
            totals.update(record['counts'])
            print(json.dumps(record),file=results,flush=True)
            if i%50==0: print(i,totals['admitted'],totals['changed'],totals['additional_slots'],flush=True)
    report=dict(format='stx.regions.1',units=len(inputs),counts=totals,trial=args.trial)
    (root/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)
    if totals['additional_slots'] or totals['other_output']:
        raise SystemExit('review unexpected register growth or diagnostics')


def key(item):
    return item['facts']


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scan',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--llc',type=Path,required=True)
    p.add_argument('--opt',type=Path,required=True)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--jobs',type=int,default=3)
    p.add_argument('--trial',action='store_true',help='compare separate candidate objects for admitted units')
    p.add_argument('--keep',action='store_true')
    args=p.parse_args()
    if not 1<=args.jobs<=8 or args.limit<0: p.error('invalid work limits')
    run(args)
