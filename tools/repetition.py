#!/usr/bin/env python3
"""List same-unit producers reachable repeatedly inside a cyclic control-flow region."""
import argparse
import json
from pathlib import Path
import re
from stx.repetition import facts,find,ordering


def examine(args):
    selection=re.compile(args.match)
    inputs=[]
    for path in args.input:
        if path.is_dir():
            with (path/'index.ndjson').open() as f:
                for line in f:
                    unit=json.loads(line)
                    if 'facts' not in unit or not re.fullmatch(r'[0-9]+\.jsonl',unit['facts']):
                        raise ValueError('incomplete or malformed scan')
                    inputs.append((path/unit['facts'],Path(unit['file']).name))
        else: inputs.append((path,path.name))
    if not inputs: raise ValueError('no inputs')
    pool=[]
    roots=truncated=all_reports=matched=0
    for path,source in inputs:
        with path.open('rb') as f:
            report,n,cut=find(facts(f),args.depth,args.budget,args.minimum)
        roots+=n
        truncated+=cut
        all_reports+=len(report)
        for row in report:
            if selection.search(row['caller']) or selection.search(row['producer']):
                row['unit']=source
                row['facts']=path.name
                pool.append(row)
                matched+=1
        pool=sorted(pool,key=ordering)[:args.top]
    return dict(format='stx.repeated.1',inputs=len(inputs),depth=args.depth,roots=roots,
                truncated=truncated,candidates=all_reports,matched=matched,findings=pool)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path,nargs='+')
    p.add_argument('--depth',type=int,default=2)
    p.add_argument('--budget',type=int,default=512)
    p.add_argument('--minimum',type=int,default=4,help='minimum producer blocks')
    p.add_argument('--top',type=int,default=20)
    p.add_argument('--match',default='.')
    args=p.parse_args()
    if not 1<=args.top<=2000:
        p.error('invalid result limit')
    try: print(json.dumps(examine(args),indent=2))
    except (OSError,KeyError,TypeError,ValueError,re.error) as e: p.error(str(e))
