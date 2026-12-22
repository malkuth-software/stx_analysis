#!/usr/bin/env python3
"""Measure completion versus a fixed transition cap on successively wider random problems."""
import json
import random
import time
from oracle import instance
from controls.frontier import solve
from controls.scheduler import Profile


def sweep():
    rng=random.Random(731)
    rows=[]
    for n in (8,10,12,16,20,24,32):
        times=[]
        sizes=[]
        limited=0
        for _ in range(5):
            inputs=instance(rng,n)
            start=time.perf_counter()
            result=solve(inputs,Profile(budget=6),10000)
            times.append(round((time.perf_counter()-start)*1000,3))
            sizes.append(result['expanded'])
            limited+=result['status']=='limit'
        rows.append(dict(size=n,reached_limit=limited,ms=times,expansions=sizes))
    return rows


if __name__=='__main__':
    print(json.dumps(sweep(),indent=2))
