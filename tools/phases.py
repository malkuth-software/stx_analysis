#!/usr/bin/env python3
"""Account for trace intervals. Exclusive self time and header outer intervals, never sums of nested totals."""
from collections import Counter
import argparse
import heapq
import json
from pathlib import Path


def complete(data):
    async_open = {}
    for e in data["traceEvents"]:
        # LLVM 23 writes some nested sources as adjacent b/e pairs with
        # recycled ids. Pair in stream order before sorting by start time.
        if e.get('ph') in ('b','e'):
            key=(e['pid'],e['tid'],e.get('cat'),e.get('id'),e['name'])
            if e['ph']=='b':
                async_open.setdefault(key,[]).append(e)
                continue
            if not async_open.get(key):
                raise ValueError('unmatched async end')
            first=async_open[key].pop()
            e=dict(first,dur=e['ts']-first['ts'],ph='X')
        if e.get("ph") != "X" or "dur" not in e:
            continue
        yield e
    if any(async_open.values()):
        raise ValueError("unmatched async start")


def inspect(data):
    totals = Counter()
    headers = Counter()
    events=[]
    for e in complete(data):
        if e['name'].startswith("Total "):
            totals[e["name"][6:]] += e["dur"]
        else:
            events.append((e['ts'], -e['dur'], len(events), e))
    # Split at each endpoint. Last-starting interval owns the segment
    # (earliest end breaks ties). Inclusive summaries stay separate.
    lanes = {}
    for start,neg,i,e in events:
        if neg > 0:
            raise ValueError("negative trace duration")
        if neg == 0:
            continue
        lane=(e.get("pid"),e.get("tid"))
        changes=lanes.setdefault(lane, [])
        changes.append((start,i,e))
        changes.append((start-neg,i,None))
    own=Counter()
    for changes in lanes.values():
        active=set()
        stack=[]
        sources=[]
        prior=0
        for at,i,e in sorted(changes):
            while stack and stack[0][2] not in active:
                heapq.heappop(stack)
            while sources and sources[0][2] not in active:
                heapq.heappop(sources)
            if stack:
                own[stack[0][3]]+=at-prior
            if sources:
                headers[sources[0][3]]+=at-prior
            prior=at
            if e is None:
                active.remove(i)
            else:
                active.add(i)
                heapq.heappush(stack,(-at,e['dur'],i,e['name']))
                if e["name"]=="Source":
                    heapq.heappush(sources,(at,-e["dur"],i,e.get("args",{}).get("detail","?")))
    return totals, headers, own


def aggregate(paths):
    headers = Counter()
    visits = Counter()
    phases = Counter()
    self_time = Counter()
    items = []
    for file in paths:
        totals, costs, exclusive = inspect(json.loads(file.read_bytes()))
        phases.update(totals)
        headers.update(costs)
        visits.update(costs.keys())
        self_time.update(exclusive)
        items.append(dict(file=file.name, us=totals['ExecuteCompiler'], totals=totals))
    if not items:
        raise ValueError("no time traces")
    total=phases['ExecuteCompiler']
    if total<=0:
        raise ValueError('no ExecuteCompiler total')
    rows=[]
    for name,cost in headers.most_common(40):
        rows.append(dict(path=name,visits=visits[name],us=cost,share=round(cost/total,5)))
    return dict(inputs=len(items), compiler_us=total, inclusive_us=dict(phases.most_common()),
                exclusive_us=dict(self_time.most_common()), outer_includes=rows,
                files=sorted(items,key=duration,reverse=True))


def duration(item):
    return item["us"]


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory",type=Path)
    p.add_argument("--pattern",default="*.time.json")
    args=p.parse_args()
    print(json.dumps(aggregate(sorted(args.directory.glob(args.pattern))),indent=2))
