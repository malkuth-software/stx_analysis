"""One deterministic calendar constructed from upstream arrivals and downstream obligations.

Only the micro region is placed here. Neither the inspector nor the compiler runs
the historical search, FIR filters or list-order trials. A conflicting calendar
returns a named obstruction instead of emitting a second plan.
"""
from collections import Counter,defaultdict
from dataclasses import asdict
import subprocess
from .resources import CONTRACTS
from .context import evaluate
from .inventory import cost


def classes(row):
    kind=row['kind']
    if kind=='store': return ('issue','memory','stores')
    if kind=='load': return ('issue','memory')
    if kind in ('multiply','divide'): return ('issue','heavy')
    return ('issue',) if row['cost'] else ()


def transport(rows):
    """Propagate exact release and tail planes on the local partial order."""
    n=len(rows)
    if not 1<=n<=128: raise ValueError('local region outside bounds')
    release=[]
    children=[[] for _ in rows]
    for i,row in enumerate(rows):
        if any(type(row[k])!=int or not 0<=row[k]<=2**40 for k in ('cost','ready','tail')):
            raise ValueError('bad time input')
        ready=row['ready']
        for p in row['deps']:
            if not 0<=p<i: raise ValueError('not a topological region')
            children[p].append(i)
            ready=max(ready,release[p]+rows[p]['cost'])
        release.append(ready)
    tail=[0]*n
    for i in reversed(range(n)):
        after=max([rows[i]['tail']]+[tail[c] for c in children[i]])
        tail[i]=after+rows[i]['cost']
    return release,tail,children


def lower_bound(caps,resources,release,tail,floor):
    # If k jobs with at least q work left cannot begin before r, a capacity
    # of c per tick implies finish >= r + q + floor((k-1)/c).
    required=floor
    cause=dict(rule='outside',finish=floor)
    for i in range(len(tail)):
        if release[i]+tail[i]>required:
            required=release[i]+tail[i]
            cause=dict(rule='chain',operation=i,finish=required)
    for name,capacity in caps.items():
        members=[i for i,r in enumerate(resources) if name in r]
        for start in sorted({release[i] for i in members}):
            tails=sorted((tail[i] for i in members if release[i]>=start),reverse=True)
            for k,value in enumerate(tails):
                demand=start+value+k//capacity
                if demand>required:
                    required=demand
                    cause=dict(rule='capacity',resource=name,release=start,tail=value,jobs=k+1,
                               capacity=capacity,finish=required)
    return required,cause


def validate(facts,architecture,order,starts,limits=None):
    rows=facts['rows']
    if sorted(order)!=list(range(len(rows))) or len(starts)!=len(order):
        raise ValueError('invalid order')
    model=CONTRACTS[architecture]
    used=Counter()
    seen=set()
    previous=0
    for i in order:
        if starts[i]<previous or set(rows[i]['deps'])-seen:
            raise ValueError('noncausal order')
        for resource in classes(rows[i]):
            used[resource,starts[i]]+=1
            if used[resource,starts[i]]>getattr(model,resource):
                raise ValueError('capacity exceeded')
        previous=starts[i]
        seen.add(i)
    finish=evaluate(facts,starts)
    pressure=cost(facts['inventory'],architecture,order,limits)
    return finish,pressure


def native_dates(executable,facts,architecture):
    lines=[str(len(facts['rows']))+' '+str(facts['independent_finish'])]
    for row in facts['rows']:
        kind=row['kind']
        service={'load':3,'store':4,'divide':2,'multiply':2}.get(kind,int(row['cost']!=0))
        mask=sum(1<<p for p in set(row['deps']))
        lines.append(' '.join(map(str,(mask,service,row['cost'],row['ready'],row['tail']))))
    result=subprocess.run([executable,architecture],input='\n'.join(lines)+'\n',text=True,
                          capture_output=True,timeout=5,check=True)
    if result.stdout.strip()=='conflict': return None
    finish,*ticks=map(int,result.stdout.split())
    if len(ticks)!=len(facts['rows']): raise ValueError('bad native placement response')
    return finish,ticks


def complete(result,facts,architecture,limits,start,floor):
    def emitted(i): return start[i],i
    order=sorted(range(len(start)),key=emitted)
    finish,pressure=validate(facts,architecture,order,start,limits)
    if finish!=floor: raise ArithmeticError('inconsistent calendar')
    result.update(finish=finish,pressure=pressure)
    if not pressure['eligible']:
        result['status']='pressure' if pressure.get('fits') is False else 'unknown'
        return result
    result.update(status='fits',local_starts=start,order=order)
    return result


def place(facts,architecture,limits=None,engine=None):
    if facts.get('format')!='stx.context.1' or architecture not in CONTRACTS:
        raise ValueError('expected context and a fixed architecture')
    model=CONTRACTS[architecture]
    rows=facts['rows']
    if len(rows)>32: raise ValueError('select at most 32 local events inside the enclosing window')
    if facts.get('load_cost',model.load_cost)!=model.load_cost:
        raise ValueError('use the shared load assumption for placement, sensitivity belongs in analysis')
    release,tail,children=transport(rows)
    caps={k:getattr(model,k) for k in ('issue','memory','stores','heavy')}
    resources=[classes(row) for row in rows]
    floor,cause=lower_bound(caps,resources,release,tail,facts['independent_finish'])
    result=dict(format='stx.placement.1',architecture=architecture,contract=asdict(model),
                function=facts['function'],interval=facts['interval'],enclosing_window=facts['window_size'],
                evidence=facts['evidence'],bound=cause,status='conflict',committable=False,
                engine='native' if engine else 'reference')
    if engine is not None:
        native=native_dates(engine,facts,architecture)
        if native is None:
            result['obstruction']=dict(reason='no direct placement in this resource envelope')
            return result
        if native[0]!=floor: raise ArithmeticError('native calendar bound disagrees')
        return complete(result,facts,architecture,limits,native[1],floor)
    def due(i):
        return -tail[i],release[i],i
    booked=defaultdict(Counter)
    def full(t,i):
        return any(booked[t][k]>=caps[k] for k in resources[i])
    start=[None]*len(rows)
    ready=[0]*len(rows)
    # A predecessor has no shorter a suffix than its consumer. For zero
    # delay ties topological order breaks the tie.
    for i in sorted(range(len(rows)),key=due):
        row=rows[i]
        t=max([release[i]]+[ready[p] for p in row['deps']])
        if len(resources[i])>=2:
            while full(t,i): t+=1
            booked[t].update(resources[i])
            start[i]=t
        ready[i]=t+row['cost']
        if ready[i]+row['tail']>floor:
            result['obstruction']=dict(local=i,reason='arrival after deadline')
            return result
    # Send the consumption dates back. Unreserved work occupies the latest
    # free slot meeting every immediate consumer, with no calendar retries.
    for i in reversed(range(len(rows))):
        row=rows[i]
        end=min([floor-row['tail']]+[start[c] for c in children[i]])
        if start[i] is None:
            t=end-row['cost']
            while t>=release[i] and full(t,i): t-=1
            if t<release[i]:
                result['obstruction']=dict(local=i,reason='no slot before consumer')
                return result
            start[i]=t
            booked[t].update(resources[i])
        elif start[i]+row['cost']>end:
            result['obstruction']=dict(local=i,reason='consumer precedes delivery')
            return result
    return complete(result,facts,architecture,limits,start,floor)
