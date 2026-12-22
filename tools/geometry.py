#!/usr/bin/env python3
import argparse
from functools import reduce
import json
from pathlib import Path
from stx.geometry import signatures,Signature
from stx.graph import path

p=argparse.ArgumentParser(description="Measure exact cut summaries on an exported STX region.")
p.add_argument("region",type=Path)
p.add_argument("--partition",type=int,default=32)
p.add_argument("--max-width",type=int,default=64)
p.add_argument("--load",type=int,default=8)
p.add_argument("--guarded",action="store_true")
args=p.parse_args()
if args.region.stat().st_size>64<<20 or not 1<=args.load<=10000:
    p.error("input or load weight too large")
graph=json.loads(args.region.read_bytes())
try:
    parts=list(signatures(graph,args.partition,args.load,args.max_width,args.guarded))
except ValueError as e:
    p.error(str(e))
joined=reduce(Signature.then,parts)
direct=max(path(graph['nodes'],args.load,args.guarded)[0])
if direct!=joined.evaluate([0,0])[1]:
    raise RuntimeError("composition and direct walk disagree")
print(json.dumps(dict(span=direct,work=joined.work,joins=joined.joins,parts=len(parts),
                      max_boundary=max(len(s.outputs) for s in parts),
                      cells=sum(len(s.inputs)*len(s.outputs) for s in parts),
                      transfer=joined.rows)))
