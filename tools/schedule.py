#!/usr/bin/env python3
"""Compare precedence-respecting issue orders on one STX export. No source mutation."""
import argparse
import json
from pathlib import Path
from stx.scheduler import Profile,schedule,validate
from stx.frontier import solve


def compare(graph,profile,degree=2):
    if graph['format']!='stx.region.1':
        raise ValueError('unknown region')
    nodes=graph['nodes']
    plans=[]
    for mode in ('source','height','release','cont'):
        plan=schedule(nodes,mode,profile,degree)
        checked=validate(nodes,profile,plan['order'],plan['issue'])
        if any(checked[k]!=plan[k] for k in checked):
            raise ArithmeticError('validation failed')
        plan['within_budget']=plan['peak']<=profile.budget
        plans.append(plan)
    eligible=[p for p in plans if p['within_budget']]
    best=min(eligible,key=priority) if eligible else None
    return dict(format='stx.order.1',function=graph['function'],origin=graph['mode'],
                budget=profile.budget,proposal=best['mode'] if best else None,
                candidates=plans,semantics='diagnostic only, no alias or speculation permission')


def priority(plan):
    return plan['finish'],plan['peak'],plan['live_area']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('region',type=Path)
    p.add_argument('--budget',type=int,default=12,help='local result lifetimes, excluding live-ins')
    p.add_argument('--degree',type=int,default=2,choices=[1,2,3,4])
    p.add_argument('--exact',type=int,metavar='TRANSITIONS',help='try exact cut merging on up to 32 nodes')
    args=p.parse_args()
    if args.region.stat().st_size>64<<20 or not 1<=args.budget<=512:
        p.error('region or budget outside limits')
    try:
        graph=json.loads(args.region.read_bytes())
        profile=Profile(budget=args.budget)
        result=compare(graph,profile,args.degree)
        if args.exact is not None:
            result['frontier']=solve(graph['nodes'],profile,args.exact)
    except (TypeError,ValueError,IndexError,KeyError) as error:
        p.error(str(error))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
