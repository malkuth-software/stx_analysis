#!/usr/bin/env python3
"""Exact tiny instance oracle and fixed held-out distribution for the issue model."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'research'))
from controls.scheduler import Profile, schedule, validate
from stx.graph import LATENCY
from controls.frontier import solve


def optimum(nodes, model):
    # Enumerate every topological permutation. With a fixed order and unit
    # issue-slot reservation, delaying any prefix cannot help its suffix.
    # Allocate a register at issue and release after the last user's read.
    n=len(nodes)
    if not 1<=n<=9:
        raise ValueError('use only on 1..9 nodes')
    parents=[]
    uses=[0]*n
    cost=[]
    port=[]
    for i,row in enumerate(nodes):
        dep=set(row['deps'])
        if row.get('guard',-1)>=0: dep.add(row['guard'])
        if not set(row['data'])<=dep or any(k>=i or k<0 for k in dep):
            raise ValueError("not topological")
        parents.append(sum(1<<k for k in dep))
        for k in row['data']:
            uses[k]|=1<<i
        kind=row['kind']
        port.append(1 if kind in ('load','store') else 2 if kind in ('multiply','divide') else 0)
        cost.append(max(1,model.load if kind=='load' else LATENCY[kind]))
    capacity=(model.width,model.memory,model.multiplies)
    best=None
    count=0
    explored=0
    # A stack entry stores a prefix, not a copy of a scheduled graph.
    stack=[(0,0,(0,0,0),(0,)*n,0,0,())]
    while stack:
        done,t,used,ends,peak,area,order=stack.pop()
        explored+=1
        if len(order)==n:
            item=(max(ends),peak,area,order)
            count+=1
            if best is None or item<best:
                best=item
            continue
        for j in range(n):
            bit=1<<j
            if done&bit or parents[j]&~done:
                continue
            next_mask=done|bit
            live=sum(bool(next_mask&(1<<s) and uses[s]&~next_mask) for s in range(n))
            if live>model.budget:
                continue
            start=t
            for k in range(n):
                if parents[j]&(1<<k):
                    start=max(start,ends[k])
            resource=port[j]
            if start==t and (sum(used)==model.width or used[resource]==capacity[resource]):
                start+=1
            lanes=list(used) if start==t else [0,0,0]
            lanes[resource]+=1
            values=list(ends)
            values[j]=start+cost[j]
            stack.append((next_mask,start,tuple(lanes),tuple(values),max(peak,live),area+live,order+(j,)))
    return best,count,explored


def instance(rng,n):
    nodes=[]
    for i in range(n):
        parents=sorted(rng.sample(range(i),k=min(rng.choice((0,1,1,2,2,3)),i)))
        kind=rng.choice(('transform','transform','multiply','load','load','store'))
        data=[j for j in parents if nodes[j]['kind']!='store']
        nodes.append(dict(kind=kind,data=data,deps=parents))
    return nodes


def sample(count,seed):
    rng=random.Random(seed)
    modes=[('source',2),('height',2),('release',2)]+[('cont',i) for i in (1,2,3,4)]
    counters={m+str(d) if m=='cont' else m:Counter() for m,d in modes}
    comparisons=Counter()
    strict={}
    for n in range(count):
        nodes=instance(rng,rng.randrange(6,9))
        model=Profile(budget=rng.randrange(2,5))
        best,permutations,states=optimum(nodes,model)
        comparisons['prefixes']+=states
        comparisons['legal_orders']+=permutations
        solution=solve(nodes,model,200000)
        comparisons['frontier_expanded']+=solution['expanded']
        comparisons['frontier_merged']+=solution['merged']
        comparisons['frontier_pruned']+=solution['pruned']
        expected='optimal' if best else 'infeasible'
        if solution['status']!=expected:
            raise ArithmeticError('frontier feasibility disagrees with enumeration')
        if best and tuple(solution['plan'][k] for k in ('finish','peak','live_area'))!=best[:3]:
            raise ArithmeticError('frontier objective disagrees with enumeration')
        if best is None:
            comparisons['no_spill_free_order']+=1
            continue
        comparisons['feasible']+=1
        trial={}
        for m,d in modes:
            key=m+str(d) if m=='cont' else m
            counter=counters[key]
            start=time.perf_counter_ns()
            plan=schedule(nodes,m,model,d)
            counter['total_planning_ns']+=time.perf_counter_ns()-start
            checked=validate(nodes,model,plan['order'],plan['issue'])
            if checked['peak']>model.budget:
                counter['over_budget']+=1
                continue
            objective=tuple(checked[p] for p in ('finish','peak','live_area'))
            if objective<best[:3]:
                raise ArithmeticError('oracle contradicted by checked legal solution')
            trial[key]=objective
            counter['feasible']+=1
            counter['best_finish']+=objective[0]==best[0]
            counter['best_lexicographic']+=objective==best[:3]
            counter['excess_finish']+=objective[0]-best[0]
        ref=trial.get('release',(9999,))
        cont=trial.get('cont2',(9999,))
        if not trial:
            comparisons['every_proposal_over_budget']+=1
        else:
            comparisons['portfolio_best_finish']+=min(trial.values())[0]==best[0]
            comparisons['portfolio_best_lexicographic']+=min(trial.values())==best[:3]
        tag='better' if cont<ref else 'worse' if cont>ref else 'tie'
        comparisons['cont2_vs_release_'+tag]+=1
        if tag!='tie' and tag not in strict:
            strict[tag]=dict(nodes=nodes,budget=model.budget,exact=best,release=ref,cont=cont)
    return dict(format='stx.oracle.1',count=count,seed=seed,totals=comparisons,
                strategies=counters,examples=strict)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seed',type=int,default=1205509)
    p.add_argument('--count',type=int,default=512)
    args=p.parse_args()
    if not 1<=args.count<=10000:
        p.error('count outside 1..10000')
    print(json.dumps(sample(args.count,args.seed),indent=2))
