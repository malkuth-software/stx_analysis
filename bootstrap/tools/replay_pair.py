"""Restart an interrupted third round, then repeat only the stock build."""
from datetime import datetime
import argparse
import json
from pathlib import Path
import os
import subprocess
from rounds import digest,require

def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def sample(owner):
    ps=subprocess.check_output(['/bin/ps','-A','-c','-o','pid=,ppid=,state=,pcpu=,comm='],text=True)
    rows={}
    for line in ps.splitlines():
        fields=line.split(None,4)
        if len(fields)==5: rows[int(fields[0])]=fields[1:]
    own=external=0
    for pid,(parent,state,usage,command) in rows.items():
        if command.strip('()') not in ('ninja','clang','clang++','clang-23','ld','ld64','lld','ld.lld','ld64.lld','cc1','cc1plus','gcc','g++','swift-frontend','swiftc'): continue
        if state.startswith(('T','Z')):continue
        seen=set()
        while pid in rows and pid!=owner and pid not in seen:
            seen.add(pid)
            pid=int(rows[pid][0])
        if owner and pid==owner: own+=1
        else: external+=1
    return dict(local=stamp(),our_processes=own,other_processes=external,load=os.getloadavg()[0])

def run(a,stage):
    root=a.work
    history=root/'previous-pair'
    before=sample(None)
    print('preflight',stage,before,flush=True)
    require(not before['other_processes'],'competing compiler, linker or Ninja present before launch')
    if stage==3:
        stop=json.loads((root/'round-3/stop.json').read_bytes())
        require(stop['status']!=0 and not (root/'round-3/run.json').exists(),'third round already completed')
        require((root/'tree/.ninja_log').exists(),'interrupted tree missing')
        history.mkdir()
        interrupted=history/'interrupted-third'
        interrupted.mkdir()
        for name in ('round-3','tree','run3.log'):
            (root/name).rename(interrupted/name)
    else:
        require((root/'round-3/run.json').is_file() and not (root/'tree').exists(),'finish third round first')
        require(not (history/'round-1').exists(),'old baseline already archived')
        for name in ('round-1','run1.log','driver'):
            (root/name).rename(history/name)
    cmd=['nice','-n','5','python3','-B','tools/rounds.py',str(stage),a.source,a.seed,root]
    with (root/f'run{stage}.log').open('x') as out,(root/f'watch{stage}.jsonl').open('x') as log:
        p=subprocess.Popen(cmd,stdout=out,stderr=subprocess.STDOUT)
        while True:
            try:
                p.wait(timeout=10)
                break
            except subprocess.TimeoutExpired:
                try: entry=sample(p.pid)
                except Exception as error: entry=dict(local=stamp(),unavailable=type(error).__name__)
                print(json.dumps(entry),file=log,flush=True)
        require(p.returncode==0,'failed round '+str(stage))
    rec=json.loads((root/f'round-{stage}/run.json').read_bytes())
    print(stamp(),'round',stage,'finished',rec['ninja_ns']/1e9,rec['products']['clang-23'],flush=True)
    if stage==1:
        base=json.loads((history/'round-1/run.json').read_bytes())
        require(base['commands_sha256']==rec['commands_sha256'],'repeat compilation database changed')
        require(base['driver_sha256']==rec['driver_sha256'],'repeat compiler changed')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','seed','work'): parser.add_argument(name,type=Path)
    parser.add_argument('--stock-only',action='store_true')
    args=parser.parse_args()
    if not args.stock_only: run(args,3)
    run(args,1)
