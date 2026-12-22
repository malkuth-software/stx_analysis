#!/usr/bin/env python3
"""Frozen, scalar contacts. Test filtered returns and a fixed-work safe extension.

Each test uses independent equal masses, with a row for every chosen pair.
Edges are oriented by the incident relative velocity. There is no remeshing,
position solve, friction, restitution or iterative contact search.
"""
from collections import defaultdict
import argparse
import json
import math
from pathlib import Path
import random
import statistics
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'research'))
from projection import norm,positive,subtract,polynomial


def generate(rng,n,shape):
    u=[rng.uniform(-1.,1.) for _ in range(n)]
    if shape=='chain':
        links=[(i,i+1) for i in range(n-1)]
    elif shape=='ramp':
        u.sort()
        links=[(i,i+1) for i in range(n-1)]
    elif shape=='hub':
        links=[(0,i) for i in range(1,n)]
    elif shape=='mesh':
        links=[(i,i+1) for i in range(n-1)]
        links.extend((i,i+5) for i in range(n-5))
    else:
        raise ValueError('unknown shape')
    degree=[0]*n
    for a,b in links:
        degree[a]+=1
        degree[b]+=1
    signed=[]
    for a,b in links:
        if u[a]<u[b]: a,b=b,a
        signed.append((a,b,1/math.sqrt(degree[a]+degree[b])))
    mean=statistics.mean(u)
    return [v-mean for v in u],signed


def experiment(u,edges):
    def observe(values):
        return [(values[a]-values[b])*scale for a,b,scale in edges]
    def deliver(y):
        z=[0.]*len(u)
        for (a,b,s),v in zip(edges,y,strict=True):
            z[a]+=s*v
            z[b]-=s*v
        return z
    def op(y):
        return observe(deliver(y))
    def evaluate(y):
        z=subtract(u,deliver(y))
        energy=(norm(z)/norm(u))**2
        rate=norm(positive(observe(z)))/norm(u)
        if abs(sum(z)-sum(u))>1.e-11 or min(y)<0:
            raise ArithmeticError("conservation or unilateral failure")
        return rate,energy
    f=observe(u)
    result={}
    for m in range(1,5):
        raw=polynomial(op,f,m)
        y=positive(raw)
        rate,energy=evaluate(y)
        result['degree'+str(m)]=(rate,energy,min(raw)<0)
    # Re-observe after clipping. With r = max(0,f-Hy), update y <- y+r.
    # The positive remainder cannot increase, and energy falls by at least ||r||^2.
    y=positive(polynomial(op,f,2))
    rate,energy=evaluate(y)
    for m in (3,4):
        delta=positive(subtract(f,op(y)))
        y=[a+b for a,b in zip(y,delta)]
        new_rate,new_energy=evaluate(y)
        if new_rate>rate+1.e-12 or new_energy>energy-(norm(delta)/norm(u))**2+1.e-12:
            raise ArithmeticError('monotonicity lost')
        rate,energy=new_rate,new_energy
        result['reobserve'+str(m)]=(rate,energy,False)
    return result


def star():
    # All 63 edges are closing. The slow leaves still have a strictly
    # positive observation. No choice at a zero crossing is involved.
    n=63
    k=36
    slow=.001
    raw=[0.]+[-1.]*k+[-slow]*(n-k)
    mean=statistics.mean(raw)
    u=[x-mean for x in raw]
    edges=[(0,i,1/math.sqrt(n+1)) for i in range(1,n+1)]
    tests=experiment(u,edges)
    x=1/(n+1)
    def scalar(v):
        return [a*x for a in v]
    values={}
    for m in (2,3,4):
        slope=polynomial(scalar,[1.],m)[0]
        low=slope*slow+(1-slope)*(k+(n-k)*slow)/n
        high=low+slope*(1-slow)
        quotient=high*(k+1)/(n+1)
        actual=tests['degree'+str(m)][1]
        predicted=1+(quotient-2)*high*k*x/(norm(u)**2)
        if not (low<0<high and abs(predicted-actual)<1.e-12 and (actual>1)==(m>2)):
            raise ArithmeticError("star check failed")
        values[str(m)]=dict(response=slope,low=low,high=high,quotient=quotient,energy_ratio=actual)
    return dict(leaves=n,fast=k,slow_approach=slow,filters=values,
                safe_extra_returns=tests['reobserve4'][1])


def run(seed,count):
    rng=random.Random(seed)
    data={}
    for shape in ('chain','ramp','hub','mesh'):
        cases=defaultdict(list)
        for _ in range(count):
            u,edges=generate(rng,rng.randrange(8,65),shape)
            for key,value in experiment(u,edges).items():
                cases[key].append(value)
        data[shape]={}
        for key,values in cases.items():
            residual,energy,clipped=zip(*values)
            data[shape][key]=dict(mean_positive=statistics.mean(residual),max_positive=max(residual),
                                  mean_energy=statistics.mean(energy),max_energy=max(energy),
                                  increased=sum(x>1+1.e-12 for x in energy),
                                  raw_clipped=sum(clipped) if key.startswith('degree') else None)
    return dict(format='stx.contacts.1',seed=seed,per_shape=count,shapes=data,star=star())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seed',type=int,default=35017)
    p.add_argument('--count',type=int,default=512)
    args=p.parse_args()
    if not 1<=args.count<=4096: p.error('invalid count')
    print(json.dumps(run(args.seed,args.count),indent=2))
