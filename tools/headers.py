#!/usr/bin/env python3
"""Rank repeated parse intervals within exactly matching CMake C++ command shapes."""
from collections import defaultdict,Counter
import argparse
import json
from pathlib import Path
import shlex
import statistics
from phases import complete


def context(entry):
    args=entry.get('arguments') or shlex.split(entry['command'])
    if len(args)<5 or args[-4]!='-o' or args[-2]!='-c' or args[-1]!=entry['file']:
        raise ValueError('expected CMake -o FILE -c SOURCE command')
    return entry['directory'],tuple(args[:-4])


def union(segments):
    merged=0
    high=None
    for a,b in sorted(segments):
        if a>b: raise ValueError('negative time interval')
        if high is None or high<a: high=a
        if b>high:
            merged+=b-high
            high=b
    return merged


def inclusive(data):
    intervals=defaultdict(list)
    total=0
    for event in complete(data):
        if event['name']=='Total ExecuteCompiler':
            total+=event['dur']
        if event['name']!='Source':
            continue
        detail=event.get('args',{}).get('detail')
        if not detail: continue
        key=(detail,event.get('pid'),event.get('tid'))
        intervals[key].append((event['ts'],event['ts']+event['dur']))
    costs=Counter()
    for (header,_,_),spans in intervals.items():
        costs[header]+=union(spans)
    return total,costs


def by_total(row):
    return row['inclusive_us']


def by_units(row):
    return -row['units'],row['first']


def summarize(database,scan,minimum,top):
    groups=defaultdict(list)
    files=json.loads(database.read_bytes())
    with (scan/'index.ndjson').open() as f:
        for line in f:
            row=json.loads(line)
            if 'facts' not in row:
                raise ValueError('incomplete scan')
            i=int(Path(row['facts']).stem)
            if not 0<=i<len(files) or row['file']!=files[i]['file']:
                raise ValueError('database and scan mismatch')
            label=files[i]['output'].split('.dir/')[0].split('/')[-1]
            groups[label,context(files[i])].append(i)
    result=[]
    for (label,_),indices in groups.items():
        if len(indices)<minimum: continue
        observations=defaultdict(list)
        total=0
        for i in sorted(indices):
            file=scan/f'{i:05d}.time.json'
            if file.stat().st_size>256<<20:
                raise ValueError('trace over 256 MiB')
            elapsed,values=inclusive(json.loads(file.read_bytes()))
            total+=elapsed
            for header,t in values.items():
                observations[header].append(t)
        candidates=[]
        for header,costs in observations.items():
            if len(costs)<minimum: continue
            candidates.append(dict(header=header,units=len(costs),inclusive_us=sum(costs),
                                   coverage=round(len(costs)/len(indices),4),
                                   median_us=statistics.median(costs)))
        result.append(dict(target=label,units=len(indices),first=min(indices),compiler_us=total,
                           headers=sorted(candidates,key=by_total,reverse=True)[:top]))
    return dict(format='stx.headers.1',groups=sorted(result,key=by_units),contexts=len(groups))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path)
    p.add_argument('scan',type=Path)
    p.add_argument('--minimum',type=int,default=8)
    p.add_argument('--top',type=int,default=30)
    args=p.parse_args()
    if args.minimum<2 or not 1<=args.top<=500:
        p.error('minimum must be at least 2 and top from 1 to 500')
    print(json.dumps(summarize(args.database,args.scan,args.minimum,args.top),indent=2))
