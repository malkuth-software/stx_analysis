#!/usr/bin/env python3
"""Read a scan_build directory. Heap-bounded rankings preserve distinct functions."""
import argparse
import heapq
import json
from collections import Counter, defaultdict
from pathlib import Path
from stx.graph import blocks, functions, region, static, windows, describe

METRICS = ('span', 'operand_load_depth', 'predicate_load_depth', 'predicate_ready', 'peak_live_values')


def inspect(file, args):
    work = Counter()
    heaps = defaultdict(list)
    kinds = Counter()
    number = 0
    seen = Counter()
    with file.open('rb') as stream:
        for fn in functions(stream):
            work['functions'] += 1
            work['sites'] += len(fn['sites'])
            kinds.update(row['kind'] for row in fn['sites'])
            leaders = {}
            for local in blocks(fn).values():
                work['blocks'] += 1
                if len(local) < args.minimum:
                    continue
                work['distinct_analyzed_sites'] += len(local)
                for part in windows(static(fn, local), args.window, args.window):
                    graph = region(fn, part)
                    row = describe(graph)
                    work['windows'] += 1
                    work['analyzed_sites'] += len(part)
                    for metric in METRICS:
                        value = row[metric]
                        if not value:
                            continue
                        if metric not in leaders or leaders[metric][0] < value:
                            leaders[metric] = (value, row, graph)
            for metric, (value, row, graph) in leaders.items():
                seen[metric] += 1
                number += 1
                heap = heaps[metric]
                item = (value, -number, row, graph)
                if len(heap) < args.top:
                    heapq.heappush(heap,item)
                elif heap[0][0] < value:
                    heapq.heapreplace(heap,item)
    return work,kinds,seen,heaps


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scan',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--top',type=int,default=12)
    p.add_argument('--minimum',type=int,default=8)
    p.add_argument('--window',type=int,default=512)
    args=p.parse_args()
    if not 1<=args.minimum<=args.window<=4096 or not 1<=args.top<=300:
        p.error('invalid analysis bounds')
    args.output.mkdir(exist_ok=False,parents=True)
    work,kinds,seen=Counter(),Counter(),Counter()
    global_heap=defaultdict(list)
    serial=0
    failed=[]
    with (args.output/'units.jsonl').open('w') as out:
        for line in (args.scan/'index.ndjson').read_text().splitlines():
            entry=json.loads(line)
            if "facts" not in entry:
                failed.append(entry["index"])
                continue
            file=args.scan/entry["facts"]
            stats,counts,observed,heaps=inspect(file,args)
            work.update(stats)
            kinds.update(counts)
            seen.update(observed)
            work["inputs"]+=1
            top={}
            for metric,items in heaps.items():
                heap=global_heap[metric]
                for value,_,row,graph in sorted(items,reverse=True):
                    serial+=1
                    row['unit']=entry["file"]
                    top.setdefault(metric,row)
                    item=(value,-serial,row,graph)
                    if len(heap)<args.top:
                        heapq.heappush(heap,item)
                    elif heap[0][0]<value:
                        heapq.heapreplace(heap,item)
            print(json.dumps(dict(file=entry["file"],facts=file.name,counts=stats,kinds=counts,top=top)),file=out)
            if work['inputs']%50==0:
                print(dict(work),flush=True)
    best={}
    for metric,items in global_heap.items():
        best[metric]=[]
        for i,(_,_,row,graph) in enumerate(sorted(items,reverse=True)):
            best[metric].append(row)
            name=f'{metric}-{i:03d}.json'
            (args.output/name).write_text(json.dumps(graph))
    result=dict(counts=work,kinds=kinds,functions_with_metric=seen,failed=failed,top=best,
                window=args.window,minimum=args.minimum)
    (args.output/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(work, 'failed',failed)


if __name__=='__main__':
    main()
