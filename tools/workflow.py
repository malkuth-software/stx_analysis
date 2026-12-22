#!/usr/bin/env python3
"""Trace a single fresh Ninja invocation. Input: .ninja_log and ninja -t graph for identical targets."""
import argparse
from collections import defaultdict, deque
import heapq
import json
from pathlib import Path
import re

LABEL = re.compile(r'^"([^"]+)" \[label="((?:[^"\\]|\\.)*)"(.*)\]$')
EDGE = re.compile(r'^"([^"]+)" -> "([^"]+)"')


def parse(dot, log):
    labels={}
    edges=[]
    rules=set()
    for line in dot:
        m=LABEL.match(line.strip())
        if m:
            labels[m[1]]=m[2]
            if 'shape=ellipse' in m[3]:
                rules.add(m[1])
            continue
        m=EDGE.match(line.strip())
        if m:
            edges.append(m.groups())
        elif line.strip().startswith('"'):
            raise ValueError("unsupported DOT syntax: "+line[:90])
    # A rule with several outputs consumes elapsed time once.
    producer={b:a for a,b in edges if a in rules}
    tasks={k:set() for k in labels if k not in producer}
    for a,b in edges:
        a=producer.get(a,a)
        b=producer.get(b,b)
        if a!=b:
            tasks[b].add(a)
    names={v:producer.get(k,k) for k,v in labels.items() if k not in rules}
    times={}
    unmapped=[]
    paths={}
    duplicated=set()
    for line in log:
        if line.startswith('#') or not line.strip():
            continue
        start,end,_,file,command=line.rstrip().split('\t')[:5]
        start,end=int(start),int(end)
        if start<0 or end<start:
            raise ValueError("bad task time")
        if file not in names:
            unmapped.append(file)
            continue
        k=names[file]
        entry=(start,end,command)
        if k in times and times[k]!=entry:
            duplicated.add(file)
        times[k]=entry
        paths.setdefault(k,file)
    if duplicated:
        raise ValueError("Use one fresh build log. Repeated commands for "+str(len(duplicated))+" outputs")
    if not times:
        raise ValueError('no matching tasks')
    return tasks,times,paths,unmapped


def issue(tasks,children,cost,priority,jobs):
    # Event queue, no per-millisecond ticking.
    counts={v:len(parents) for v,parents in tasks.items()}
    waiting=[]
    serial=0
    for v,d in counts.items():
        if d==0:
            heapq.heappush(waiting,(priority[v],serial,v))
            serial+=1
    active=[]
    now=0
    completed=0
    while active or waiting:
        while waiting and len(active)<jobs:
            _,seq,v=heapq.heappop(waiting)
            heapq.heappush(active,(now+cost[v],seq,v))
        now=active[0][0]
        while active and active[0][0]==now:
            _,seq,v=heapq.heappop(active)
            completed+=1
            for w in children[v]:
                counts[w]-=1
                if not counts[w]:
                    heapq.heappush(waiting,(priority[w],serial,w))
                    serial+=1
    if completed!=len(tasks):
        raise ValueError('cyclic manifest')
    return now


def analyze(tasks,times,paths,unmapped,jobs):
    if not 1<=jobs<=1024:
        raise ValueError('invalid worker count')
    children=defaultdict(list)
    degree={}
    for v,parents in tasks.items():
        degree[v]=len(parents)
        for parent in parents:
            children[parent].append(v)
    queue=deque(v for v,d in degree.items() if not d)
    cost={v:(times[v][1]-times[v][0] if v in times else 0) for v in tasks}
    finish={}
    previous={}
    observed={}
    slack=[]
    overlaps=0
    while queue:
        v=queue.popleft()
        last=max(tasks[v],key=finish.__getitem__,default=None)
        previous[v]=last
        finish[v]=cost[v]+finish.get(last,0)
        ready=max((observed[i] for i in tasks[v]),default=0)
        observed[v]=times[v][1] if v in times else ready
        if v in times:
            wait=times[v][0]-ready
            overlaps+=wait < -1
            slack.append((wait,paths[v]))
        for w in children[v]:
            degree[w]-=1
            if not degree[w]: queue.append(w)
    if len(finish)!=len(tasks):
        raise ValueError('cyclic manifest')
    depth={}
    for v in reversed(finish):
        depth[v]=cost[v]+max((depth[w] for w in children[v]),default=0)
    critical=max(finish,key=finish.__getitem__)
    path=[]
    v=critical
    while v is not None:
        if v in paths:
            path.append(dict(file=paths[v],ms=cost[v]))
        v=previous[v]
    work=sum(cost.values())
    observed_ms=max(item[1] for item in times.values())
    lower=max(finish[critical],(work+jobs-1)//jobs)
    return dict(format='stx.workflow.1',workers=jobs,matched=len(times),unmapped=unmapped[:20],
                unmapped_count=len(unmapped),inconsistent_starts=overlaps,
                measured_end_ms=observed_ms,work_ms=work,dependency_ms=finish[critical],
                average_busy=round(work/max(1,observed_ms),3),lower_bound_ms=lower,
                modeled_critical_first_ms=issue(tasks,children,cost,{v:-depth[v] for v in tasks},jobs),
                critical_path=path[::-1],largest_ready_delays_ms=sorted(slack,reverse=True)[:10])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("dot",type=Path)
    p.add_argument("log",type=Path)
    p.add_argument("-j","--jobs",required=True,type=int)
    args=p.parse_args()
    if max(args.dot.stat().st_size,args.log.stat().st_size)>128<<20:
        p.error('file over 128 MiB')
    with args.dot.open() as dot,args.log.open() as log:
        print(json.dumps(analyze(*parse(dot,log),args.jobs),indent=2))


if __name__=='__main__':
    main()
