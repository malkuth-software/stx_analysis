"""Use Clang's pass timer on the unchanged bitcode. No scheduler event logging."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import time
from compare import inputs,check
from corpus import cg,digest,env

PASSES={'schedule':'Machine Instruction Scheduler','allocate':'Greedy Register Allocator'}


def counters(stderr):
    lines=stderr.decode().splitlines()
    check(any('---Instr---' in s for s in lines),'need pass instruction counters')
    out={}
    for name,full in PASSES.items():
        target=[s for s in lines if re.search(r'\s+\d+\s+'+full+'$',s)]
        check(len(target)==1,'missing or repeated '+full)
        line=target[0][:-len(full)].strip()
        out[name+'_instructions']=int(line.split()[-1])
        times=re.findall(r'(\d+\.\d+)\s+\(\s*[\d.]+%\)',line)
        check(times,'missing timer')
        out[name+'_us']=round(float(times[-1])*1e6)
    retired,=re.findall(rb'^\s*(\d+)\s+instructions retired$',stderr,re.M)
    out['compiler_instructions']=int(retired)
    return out


def run(a):
    a.out.mkdir(parents=True,exist_ok=False)
    identity=json.loads((a.comparison/'identity.json').read_bytes())
    check(digest(a.stock)==identity['stock'] and digest(a.probe)==identity['probe'],'compiler changed')
    jobs=inputs(a.corpus)
    records=[]
    for repeat in range(2):
        totals={}
        for i,job in enumerate(jobs):
            # Put each target first in one round of each pair.
            modes=('stock','live') if (i+repeat)%2==0 else ('live','stock')
            evidence=json.loads((a.comparison/(job['file'][:-3]+'.json')).read_bytes())
            check(evidence['input']==job,'different source')
            arch=job['arch']
            group=totals.setdefault(arch,{k:Counter() for k in ('stock','live')})
            for mode in modes:
                tool=a.stock if mode=='stock' else a.probe
                dest=a.out/'stage.o'
                cmd=cg(tool,job,a.corpus,dest,verify=False)
                start=time.perf_counter_ns()
                result=subprocess.run(['/usr/bin/time','-lp',*cmd,'-ftime-report'],capture_output=True,
                                      env=env(mode),timeout=600,check=True)
                elapsed=time.perf_counter_ns()-start
                check(digest(dest)==evidence['hashes'][mode],'instrumentation changed the object')
                record=counters(result.stderr)
                record['elapsed_ns']=elapsed
                group[mode].update(record)
        records.append(totals)
        print('round',repeat+1,totals,flush=True)
    (a.out/'passes.json').write_text(json.dumps(records,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('stock','probe','corpus','comparison','out'):
        p.add_argument(arg,type=Path)
    run(p.parse_args())
