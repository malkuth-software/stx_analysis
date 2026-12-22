#!/usr/bin/env python3
"""Inspect a local placement under one of the two fixed architecture contracts."""
import argparse
import json
from pathlib import Path
import subprocess
from stx.context import context
from stx.placement import place
from stx.resources import CONTRACTS


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('region',type=Path)
    p.add_argument('--arch',choices=tuple(CONTRACTS),required=True)
    p.add_argument('--begin',type=int,default=0)
    p.add_argument('--end',type=int)
    args=p.parse_args()
    if args.region.stat().st_size>64<<20: p.error('oversized window')
    try:
        data=json.loads(args.region.read_bytes())
        if data['format']=='stx.context.1':
            if args.begin or args.end is not None: p.error("a context already specifies a cut")
            facts=data
        else:
            end=len(data['nodes']) if args.end is None else args.end
            facts=context(data,args.begin,end)
        root=Path(__file__).resolve().parent
        engine=root.parents[2]/'libexec/stx_analysis/stx-place'
        installed=root.parent.name=='stx_analysis' and root.parent.parent.name=='share'
        result=place(facts,args.arch,engine=engine if installed else None)
    except (TypeError,ValueError,IndexError,KeyError,subprocess.SubprocessError,OSError) as error:
        p.error(str(error))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
