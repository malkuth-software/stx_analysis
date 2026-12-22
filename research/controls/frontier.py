"""Exact bounded scheduling by joining histories with the same remaining work.

For a fixed program order, issue as soon as the dependencies and current
cycle allow. At a cut, the issued set determines which results remain live.
Normalize outstanding latencies to the last issue tick. Two identical cuts
then admit the very same suffixes, shifted by their difference in time.
"""
from .scheduler import Profile,prepare,unit,schedule,validate


def metric(plan):
    return plan['finish'],plan['peak'],plan['live_area']


def lifetime_terms(deps,users):
    """For each result, find what must be issued before its last read."""
    n=len(deps)
    ancestors=[]
    successors=[0]*n
    for i,parents in enumerate(deps):
        mask=1<<i
        for parent in parents:
            mask|=ancestors[parent]
        ancestors.append(mask)
        for j in range(i):
            if mask&(1<<j):
                successors[j]|=1<<i
    ahead=[]
    for consumer_list in users:
        mask=0
        for k in consumer_list:
            mask|=ancestors[k]
        ahead.append(mask)
    # If two independent definitions each precede a use of the other,
    # whichever comes first stays live across the other's definition.
    # Charge that pair exactly once, separately from mandatory descendants.
    pairs=[0]*n
    for i in range(n):
        for j in range(i):
            if not (ancestors[i]&(1<<j)) and ahead[i]&(1<<j) and ahead[j]&(1<<i):
                pairs[i]|=1<<j
    fixed=[(future&before).bit_count() for future,before in zip(successors,ahead)]
    return ahead,pairs,fixed


def residual_area(remaining,terms):
    ahead,pairs,fixed=terms
    value=0
    for i,obligations in enumerate(ahead):
        if remaining&(1<<i):
            value+=fixed[i]+(pairs[i]&remaining).bit_count()
        else:
            # The last read itself releases this register.
            value+=max(0,(obligations&remaining).bit_count()-1)
    return value


def nondominated(layer):
    # A dominated prefix can be replaced before any suffix without changing
    # which producers remain live. Check only a bounded number of witnesses.
    groups={}
    result={}
    for cut,history in layer.items():
        mask,slots,mem,mul,peak,drain,dates=cut
        t,area=history[:2]
        group=groups.setdefault(mask,[])
        dominated=False
        for earlier,prior in group:
            time,effort=prior[:2]
            if time>t or earlier[4]>peak or effort>area or time+earlier[5]>t+drain:
                continue
            if time==t and (earlier[1]>slots or earlier[2]>mem or earlier[3]>mul):
                continue
            if all(time+a<=t+b for a,b in zip(earlier[6],dates)):
                dominated=True
                break
        if not dominated:
            result[cut]=history
            if len(group)<16: group.append((cut,history))
    return result


def solve(nodes,model=Profile(),limit=50000,tight=True):
    n=len(nodes)
    if not 1<=n<=32 or not 1<=limit<=200000:
        raise ValueError('exact scheduling admits 1..32 nodes and 1..200000 transitions')
    succ,users,deps,latency,_,height=prepare(nodes,model)
    mask=(1<<n)-1
    parents=[sum(1<<k for k in d) for d in deps]
    uses=[sum(1<<k for k in u) for u in users]
    ports=[unit(node['kind']) for node in nodes]
    terms=lifetime_terms(deps,users)
    minimum_peak=max(len(set(node['data'])) for node in nodes)
    tails=sorted(range(n),key=height.__getitem__,reverse=True)
    lower=max(max(height),(n+model.width-1)//model.width)
    proposals=[schedule(nodes,m,model) for m in ('source','height','release','cont')]
    feasible=[plan for plan in proposals if plan['peak']<=model.budget]
    best=min(feasible,key=metric,default=None)
    # The cut includes the peak, because a future larger peak can erase
    # a smaller peak's advantage while preserving the difference in area.
    initial=(0,0,0,0,0,0,(0,)*n)
    previous={initial:(0,0,(),())}
    expanded=merged=pruned=dominated=0
    largest=1
    def record(status):
        return dict(status=status,expanded=expanded,merged=merged,pruned=pruned,dominated=dominated,
                    largest_layer=largest,lower_bound=lower,plan=best)
    if tight and minimum_peak>model.budget: return record('infeasible')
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
                peak_bound,area_bound=new_peak,new_area
                if tight and remaining:
                    # Start slots are unit reservations. The k-th ready
                    # operation in a subset cannot start before its k-th
                    # available slot. Sort remaining tails longest first.
                    a,b,c=count+1,memory+load,mults+multiply
                    for k in tails:
                        if not remaining&(1<<k): continue
                        slots=a//model.width
                        a+=1
                        if ports[k]=='memory':
                            slots=max(slots,b//model.memory)
                            b+=1
                        elif ports[k]=='multiply':
                            slots=max(slots,c//model.multiplies)
                            c+=1
                        duration=max(duration,slots+height[k])
                    peak_bound=max(minimum_peak,new_peak)
                    if best and now+duration==best['finish'] and peak_bound==best['peak']:
                        area_bound+=residual_area(remaining,terms)
                if best and (now+duration,peak_bound,area_bound)>=metric(best):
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
                occupied,reads,products=count+1,memory+load,mults+multiply
                clock=now
                if tight:
                    # Store transitive release floors, not obsolete delays
                    # from an earlier operand which can no longer bind.
                    for k in range(n):
                        if not remaining&(1<<k): continue
                        full=(occupied==model.width or (reads==model.memory and ports[k]=='memory') or
                              (products==model.multiplies and ports[k]=='multiply'))
                        if full: future[k]=max(future[k],1)
                        for p in deps[k]:
                            if remaining&(1<<p):
                                future[k]=max(future[k],future[p]+latency[p])
                    pause=min(future[k] for k in range(n) if remaining&(1<<k))
                    if pause:
                        clock+=pause
                        future=[max(0,d-pause) for d in future]
                        finish=max(0,finish-pause)
                        occupied=reads=products=0
                key=(after,occupied,reads,products,new_peak,finish,tuple(future))
                value=(clock,new_area,sequence,ticks)
                if key in layer:
                    merged+=1
                    if layer[key]<=value:
                        continue
                layer[key]=value
        largest=max(largest,len(layer))
        previous=nondominated(layer) if tight else layer
        dominated+=len(layer)-len(previous)
        if not previous:
            break
    return record('optimal' if best else 'infeasible')
