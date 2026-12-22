"""One constrained projection of a frozen dependency graph.

The unbounded work analysis is exact for its edge/latency model. The dispatch
below is a proposal only. It must pass validate(), then the relevant backend.
"""
from collections import Counter
from dataclasses import dataclass
import math
from stx.graph import LATENCY


@dataclass(frozen=True)
class Profile:
    width: int = 4
    memory: int = 2
    multiplies: int = 1
    budget: int = 12
    load: int = 8


def unit(kind):
    if kind in ('load','store'):
        return 'memory'
    if kind in ('multiply','divide'):
        return 'multiply'
    return 'other'


def latency(kind, model):
    return max(1, model.load if kind=='load' else LATENCY[kind])


def prepare(nodes, model):
    if not 1<=len(nodes)<=4096 or min(model.width,model.memory,model.multiplies,model.budget,model.load)<1:
        raise ValueError('invalid size or model')
    if max(model.width,model.memory,model.multiplies,model.budget,model.load)>16384:
        raise ValueError('model too large')
    consumers=[[] for _ in nodes]
    users=[[] for _ in nodes]
    deps=[]
    delay=[]
    earliest=[]
    for i,node in enumerate(nodes):
        incoming=set(node['deps'])
        if node.get('guard',-1)>=0:
            incoming.add(node['guard'])
        if not set(node['data'])<=incoming or any(p<0 or p>=i for p in incoming):
            raise ValueError('expected a dependency DAG in topological order')
        row=sorted(incoming)
        for parent in row:
            consumers[parent].append(i)
        for parent in set(node['data']):
            users[parent].append(i)
        deps.append(row)
        delay.append(latency(node['kind'], model))
        earliest.append(max((earliest[j]+delay[j] for j in row),default=0))
    height=[0]*len(nodes)
    for i in reversed(range(len(nodes))):
        height[i]=delay[i]+max((height[j] for j in consumers[i]),default=0)
    return consumers,users,deps,delay,earliest,height


def return_field(users, earliest, height, budget, degree):
    """One incidence-transpose return, without an all-pairs overlap search.

    Freeze the life [birth,last use] of each value on the free schedule.
    Each row observes the separation of two endpoints. D_e=deg(a)+deg(b)
    majorizes J J^T by Cauchy-Schwarz. Apply an endpoint-constrained
    Chebyshev residual in row space, then return through J^T. The result
    only sets priorities. Slot availability enforces discrete feasibility.
    """
    if degree not in (1,2,3,4):
        raise ValueError("degree must be 1..4")
    ends=[]
    mass=[0]*len(users)
    def time_key(i):
        return earliest[i],i
    for a,targets in enumerate(users):
        if targets:
            b=max(targets,key=time_key)
            ends.append((a,b))
            mass[a]+=1
            mass[b]+=1
    # Difference events at actual changes of occupancy, independent of time magnitude.
    times=sorted(set(earliest))
    ranks={t:i for i,t in enumerate(times)}
    delta=[0]*len(times)
    for a,b in ends:
        delta[ranks[earliest[a]]]+=1
        delta[ranks[earliest[b]]]-=1
    live=0
    prefix=[0.0]
    for i in range(len(times)-1):
        live+=delta[i]
        energy=max(0,live-budget)/budget
        prefix.append(prefix[-1]+(times[i+1]-times[i])*energy)
    scale=[1/math.sqrt(mass[a]+mass[b]) for a,b in ends]
    def transpose(values):
        received=[0.0]*len(users)
        for i,(a,b) in enumerate(ends):
            amount=values[i]*scale[i]
            received[a]+=amount
            received[b]-=amount
        return received
    def apply(values):
        z=transpose(values)
        return [scale[i]*(z[a]-z[b]) for i,(a,b) in enumerate(ends)]
    # Unit shortening force plus integrated congestion along the interval.
    f=[scale[i]*(1+(prefix[ranks[earliest[b]]]-prefix[ranks[earliest[a]]])/
                 max(1,earliest[b]-earliest[a])) for i,(a,b) in enumerate(ends)]
    y=polynomial(apply,f,degree)
    return transpose([max(0.,v) for v in y])


def polynomial(apply,f,degree):
    """Return q(H)f, q(x)=(1-product(1-x/root_j))/x. One zero of the residual at 1."""
    if degree not in (1,2,3,4):
        raise ValueError("degree must be 1..4")
    theta=math.pi/(4*degree+2)
    roots=[(math.cos((2*j+1)*theta)/math.cos(theta))**2 for j in range(degree)]
    y=[v/roots[-1] for v in f]
    for root in reversed(roots[:-1]):
        shared=apply(y)
        y=[v+(want-now)/root for v,want,now in zip(y,f,shared)]
    return y


def schedule(nodes, mode='cont', model=Profile(), degree=2):
    if mode not in ('source','height','release','cont'):
        raise ValueError('unknown order')
    successors,users,deps,delay,early,height=prepare(nodes,model)
    force=return_field(users,early,height,model.budget,degree) if mode=='cont' else [0.]*len(nodes)
    available={i for i,d in enumerate(deps) if not d}
    remaining=list(map(len,deps))
    uses=list(map(len,users))
    ready=[0]*len(nodes)
    assigned=[-1]*len(nodes)
    ports=list(unit(row['kind']) for row in nodes)
    limits={'memory':model.memory,'multiply':model.multiplies,'other':model.width}
    order=[]
    live=0
    t=0
    while len(order)<len(nodes):
        if not available:
            raise ValueError("cycle")
        if mode=='source':
            t=max(t,ready[len(order)])
        else:
            t=max(t,min(ready[j] for j in available))
        capacity=limits.copy()
        for slot in range(model.width):
            def eligible(j):
                return ready[j]<=t and capacity[ports[j]]>0
            def score(j):
                if mode=='height':
                    return height[j],-j
                dead=sum(uses[p]==1 for p in nodes[j]['data'])
                delta=dead-int(bool(uses[j]))
                pressure=max(0, live+2-model.budget)
                bonus=(2+4*pressure)*delta
                return height[j]+bonus-force[j]*2, -j
            if mode=='source':
                i=len(order)
                if i>=len(nodes) or i not in available or not eligible(i):
                    break
            else:
                i=max(filter(eligible,available),key=score,default=None)
                if i is None:
                    break
            available.remove(i)
            capacity[ports[i]]-=1
            assigned[i]=t
            order.append(i)
            for p in set(nodes[i]['data']):
                uses[p]-=1
                live-=uses[p]==0
            live+=bool(uses[i])
            for j in successors[i]:
                remaining[j]-=1
                ready[j]=max(ready[j],t+delay[i])
                if remaining[j]==0:
                    available.add(j)
        t+=1
    result=validate(nodes,model,order,assigned)
    return dict(mode=mode,degree=degree if mode=='cont' else None,order=order,issue=assigned,**result)


def validate(nodes,model,order,times):
    n=len(nodes)
    if sorted(order)!=list(range(n)) or len(times)!=n:
        raise ValueError('not a permutation')
    width=Counter()
    ports=Counter()
    last=[-1]*n
    finish=0
    prev=-1
    for k,i in enumerate(order):
        start=times[i]
        if type(start) is not int or start<max(prev,0):
            raise ValueError("invalid issue time")
        prev=start
        node=nodes[i]
        resource=unit(node['kind'])
        ports[start,resource]+=1
        width[start]+=1
        if width[start]>model.width or ports[start,'memory']>model.memory or ports[start,'multiply']>model.multiplies:
            raise ValueError('overbooked issue')
        parents=set(node['deps'])|set(node['data'])
        if node.get('guard',-1)>=0:
            parents.add(node['guard'])
        for p in parents:
            if not 0<=p<n or times[p]+latency(nodes[p]['kind'],model)>start:
                raise ValueError('causal violation')
        for p in node['data']:
            last[p]=k
        finish=max(finish,start+latency(node['kind'],model))
    live=set()
    area=excess=peak=0
    for k,i in enumerate(order):
        for p in set(nodes[i]['data']):
            if k==last[p]:
                live.remove(p)
        if last[i]>k:
            live.add(i)
        peak=max(peak,len(live))
        area+=len(live)
        excess+=max(0,len(live)-model.budget)
    return dict(finish=finish,peak=peak,live_area=area,over_budget_area=excess)
