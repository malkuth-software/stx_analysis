"""Exact bounded scheduling by joining histories with the same remaining work.

For a fixed program order, issue as soon as the dependencies and current
cycle allow. At a cut, the issued set determines which results remain live.
Normalize outstanding latencies to the last issue tick. Two identical cuts
then admit the very same suffixes, shifted by their difference in time.
"""
from .scheduler import Profile,prepare,unit,schedule,validate


def metric(plan):
    return plan['finish'],plan['peak'],plan['live_area']


def solve(nodes,model=Profile(),limit=50000):
    n=len(nodes)
    if not 1<=n<=32 or not 1<=limit<=200000:
        raise ValueError('exact scheduling admits 1..32 nodes and 1..200000 transitions')
    succ,users,deps,latency,_,height=prepare(nodes,model)
    mask=(1<<n)-1
    parents=[sum(1<<k for k in d) for d in deps]
    uses=[sum(1<<k for k in u) for u in users]
    ports=[unit(node['kind']) for node in nodes]
    lower=max(max(height),(n+model.width-1)//model.width)
    proposals=[schedule(nodes,m,model) for m in ('source','height','release','cont')]
    feasible=[plan for plan in proposals if plan['peak']<=model.budget]
    best=min(feasible,key=metric,default=None)
    # The cut includes the peak, because a future larger peak can erase
    # a smaller peak's advantage while preserving the difference in area.
    initial=(0,0,0,0,0,0,(0,)*n)
    previous={initial:(0,0,(),())}
    expanded=merged=pruned=0
    largest=1
    def record(status):
        return dict(status=status,expanded=expanded,merged=merged,pruned=pruned,
                    largest_layer=largest,lower_bound=lower,plan=best)
    for depth in range(n):
        layer={}
        for cut,history in previous.items():
            done,issued,mem,mul,peak,drain,offset=cut
            t,area,order,stamps=history
            for j in range(n):
                if done&(1<<j) or parents[j]&~done:
                    continue
                if expanded>=limit:
                    return record('limit')
                expanded+=1
                after=done|(1<<j)
                live=sum(bool(after&(1<<k) and uses[k]&~after) for k in range(n))
                if live>model.budget:
                    pruned+=1
                    continue
                new_peak=max(peak,live)
                new_area=area+live
                load=int(ports[j]=='memory')
                multiply=int(ports[j]=='multiply')
                full=(issued==model.width or mem+load>model.memory or mul+multiply>model.multiplies)
                delta=max(offset[j],int(full))
                now=t+delta
                count,memory,mults=(0,0,0) if delta else (issued,mem,mul)
                finish=max(drain-delta,latency[j])
                future=[max(0,s-delta) for s in offset]
                future[j]=0
                for child in succ[j]:
                    future[child]=max(future[child],latency[j])
                remaining=mask^after
                duration=max([finish]+[future[k]+height[k] for k in range(n) if remaining&(1<<k)])
                if best and (now+duration,new_peak,new_area)>=metric(best):
                    pruned+=1
                    continue
                sequence=order+(j,)
                ticks=stamps+(now,)
                if after==mask:
                    issue=[0]*n
                    for key,tick in zip(sequence,ticks):
                        issue[key]=tick
                    checked=validate(nodes,model,sequence,issue)
                    candidate=dict(mode='frontier',degree=None,order=list(sequence),issue=issue,**checked)
                    if metric(candidate)!=(now+finish,new_peak,new_area):
                        raise ArithmeticError('frontier and validator disagree')
                    best=candidate
                    continue
                key=(after,count+1,memory+load,mults+multiply,new_peak,finish,tuple(future))
                value=(now,new_area,sequence,ticks)
                if key in layer:
                    merged+=1
                    if layer[key]<=value:
                        continue
                layer[key]=value
        largest=max(largest,len(layer))
        previous=layer
        if not previous:
            break
    return record('optimal' if best else 'infeasible')
