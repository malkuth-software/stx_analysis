#!/usr/bin/env python3
"""Recompile application objects with two Clangs, check emitted bytes and count static instructions.

Use --verify for a qualification run. Use --timers separately for Darwin
compiler-process statistics. Verification and instrumentation are not timings.
The trusted project's plug-ins are removed equally from both command lines.
"""
import argparse
from collections import Counter
import csv
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
from prefix import shape
from backend import digest,instructions
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import retired


def run(args):
    source=json.loads(args.database.read_bytes())
    selection=[]
    for line in (args.scan/'index.ndjson').read_text().splitlines():
        row=json.loads(line)
        if 'facts' not in row: raise ValueError("failed source scan")
        key=int(Path(row['facts']).stem)
        if not 0<=key<len(source) or row['file']!=source[key]['file']:
            raise ValueError("compile database and scan differ")
        if re.search(args.match,row['file']):
            selection.append(key)
    selection.sort()
    if not selection or len(selection)!=len(set(selection)):
        raise ValueError('empty or repeated selection')
    if args.limit and args.limit<len(selection):
        selection=[selection[i*len(selection)//args.limit] for i in range(args.limit)]
    root=args.out.resolve()
    root.mkdir(exist_ok=False,parents=True)
    for variant in 'AB': (root/variant).mkdir()
    report={v:Counter() for v in 'AB'}
    timers={v:Counter() for v in 'AB'}
    counters=Counter()
    differences=[]
    errors=[]
    diagnostics=[]
    flags=[]
    if args.serial: flags+=['-mllvm','-stx-serial-regions']
    if args.leaves: flags+=['-mllvm','-stx-leaves']
    if args.regions: flags+=['-mllvm','-stx-apply-regions']
    if args.constraints: flags+=['-mllvm','-stx-reuse-constraint-slot']
    if args.coverage:
        if args.serial: flags+=['-mllvm','-stx-count-regions']
        if args.leaves: flags+=['-mllvm','-stx-leaf-report']
        if args.regions: flags+=['-mllvm','-stx-region-facts']
        if args.constraints: flags+=['-mllvm','-stx-count-constraint-slot']
    def one(index):
        i,key=index
        raw=source[key]
        directory,_,*original=shape(raw)
        base=[v for v in original if not v.startswith(('-fplugin=','-fplugin-arg-'))]
        if args.verify: base+=['-mllvm','-verify-machineinstrs']
        if args.timers: base+=['-ftime-report']
        stats={}
        seen=Counter()
        for name in ('BA' if i%2 else 'AB'):
            compiler=args.a if name=='A' else args.b
            output=root/name/f'{key:05d}.o'
            log=output.with_suffix('.log')
            command=[compiler,*base,*(flags if name=='B' else []),'-c',raw['file'],'-o',output]
            with log.open('wb') as errors:
                result=subprocess.run(command,cwd=directory,stderr=errors,stdout=subprocess.DEVNULL,timeout=900)
            if result.returncode: return key,None,seen
            count=instructions(output)
            with log.open(errors='replace') as messages:
                for line in messages:
                    if line.startswith('stx-region '):
                        _,length,accepted=line.split()
                        seen['regions']+=1
                        seen['ordered']+=int(accepted)
                        seen['elided_sites']+=int(accepted)*int(length)
                    elif line.startswith('stx-slot '):
                        _,same,stable=line.split()
                        seen['cache_inserts']+=1
                        seen['same_keys']+=int(same)
                        seen['stable_buckets']+=int(same)*int(stable)
                    elif line.startswith('stx-leaf '):
                        seen['leaves']+=1
                    elif line.startswith('stx-cut '):
                        record=[int(field) for field in line.split()[1:]]
                        if len(record)!=19: raise ValueError('region record changed')
                        seen['cuts']+=1
                        seen['admitted_cuts']+=record[-1]
                    elif not args.timers and line.strip(): seen['unclassified_diagnostics']+=1
            phase={}
            if args.timers:
                with log.open() as f: phase=retired.read(f)[0]
            stats[name]=dict(instructions=count,bytes=output.stat().st_size,digest=digest(output),phase=phase)
        return key,stats,seen
    print(len(selection),'units',flush=True)
    with (root/'comparison.csv').open('w') as f,ThreadPoolExecutor(max_workers=args.jobs) as queue:
        writer=csv.writer(f)
        writer.writerow('index name equal baseline_sites candidate_sites baseline_bytes candidate_bytes A B leaves regions'.split())
        for n,(key,stats,extra) in enumerate(queue.map(one,enumerate(selection)),1):
            if not stats:
                errors.append(key)
                continue
            left,right=stats['A'],stats['B']
            same=left['digest']==right['digest']
            if not same: differences.append(key)
            if extra['unclassified_diagnostics']: diagnostics.append(key)
            counters.update(extra)
            for variant in 'AB':
                for item in ('instructions','bytes'):
                    report[variant][item]+=stats[variant][item]
                timers[variant].update(stats[variant]['phase'])
            writer.writerow([key,Path(source[key]['file']).name,int(same),left['instructions'],right['instructions'],
                             left['bytes'],right['bytes'],left['digest'],right['digest'],extra['leaves'],extra['admitted_cuts']])
            if n%50==0:
                f.flush()
                print(n,'units,',len(errors),'failed,',len(differences),'objects differ',flush=True)
    result=dict(format='stx.codegen.1',inputs=len(selection),successful=len(selection)-len(errors),
                variants=report,flags=flags,verified=args.verify,coverage=counters,compiler_instructions=timers,
                failures=errors,differences=differences,diagnostics=diagnostics)
    (root/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print('differences',len(differences),'errors',len(errors),'diagnostics',len(diagnostics),report,flush=True)
    if errors or differences or diagnostics:
        raise SystemExit('review the outputs before accepting the candidate')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path)
    p.add_argument('scan',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--a',type=Path,required=True)
    p.add_argument('--b',type=Path,required=True)
    p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--match',default='.')
    for flag in ('serial','leaves','regions','constraints','coverage','timers','verify'):
        p.add_argument('--'+flag,action='store_true')
    args=p.parse_args()
    if not 1<=args.jobs<=8 or args.limit<0: p.error('invalid jobs or limit')
    if args.timers and (args.coverage or args.verify): p.error('keep timing and verification separate')
    args.a,args.b=args.a.absolute(),args.b.absolute()
    run(args)
