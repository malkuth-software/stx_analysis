"""Facts that cross a local scheduling cut. No issue order is selected here.

A contiguous cut in a topological observation separates a prefix, a local
region and a suffix. The two passes below preserve operand identity, history
and downstream reason independently of any micro scheduling algorithm.
"""
from collections import Counter
from .graph import LATENCY, location
from .inventory import inventory


def group(kind):
    if kind in ('load','store'): return 'transport'
    if kind in ('predicate','jump','select'): return 'decision'
    if kind=='barrier': return 'opaque'
    return 'transform'


def dependencies(node,guarded):
    edges=sorted(set(node['deps']))
    guard=node.get('guard',-1)
    if guarded and guard>=0 and guard not in edges: edges.append(guard)
    return edges


def inspect_macro(graph,load=8,guarded=True):
    nodes=graph['nodes']
    if not 1<=len(nodes)<=4096 or not 1<=load<=10000:
        raise ValueError('invalid enclosing window or load assumption')
    cost=[]
    deps=[]
    users=[[] for n in nodes]
    readers=[[] for n in nodes]
    next_value=[[] for n in nodes]
    earliest=[]
    finish=[]
    cause=[]
    external=[]
    for i,n in enumerate(nodes):
        parents=dependencies(n,guarded)
        if any(p<0 or p>=i for p in parents) or not set(n['data'])<=set(parents):
            raise ValueError('not a topologically ordered observation')
        deps.append(parents)
        for p in parents: users[p].append(i)
        for p in n['data']:
            readers[p].append(i)
            if p in n.get('address_inputs',n['data'] if n['kind']=='load' else ()):
                next_value[p].append(i)
        length=load if n['kind']=='load' else LATENCY[n['kind']]
        cost.append(length)
        previous=max(parents,key=finish.__getitem__,default=-1)
        cause.append(previous)
        start=finish[previous] if previous>=0 else 0
        earliest.append(start)
        finish.append(start+length)
        external.append(bool(n.get('cut')) or any(external[p] for p in parents))
    # Propagate the downstream facts backwards through the actual use
    # relation. A dependence through an opaque fence is not a data use.
    tail=[0]*len(nodes)
    next_site=[-1]*len(nodes)
    to_address=[None]*len(nodes)
    to_predicate=[None]*len(nodes)
    to_end=[None]*len(nodes)
    for i in reversed(range(len(nodes))):
        for j in users[i]:
            length=cost[j]+tail[j]
            if next_site[i]<0 or length>tail[i]:
                tail[i]=length
                next_site[i]=j
        for j in readers[i]:
            if nodes[j]['kind']=='predicate':
                to_predicate[i]=nearest(to_predicate[i],(cost[j],j))
            if j in next_value[i] and nodes[j]['kind'] in ('load','store'):
                to_address[i]=nearest(to_address[i],(0,j))
            for relation in (to_address,to_predicate):
                if relation[j] is not None:
                    delay,end=relation[j]
                    relation[i]=nearest(relation[i],(cost[j]+delay,end))
        if not readers[i]: to_end[i]=i
        else: to_end[i]=max(readers[i])
    return dict(nodes=nodes,deps=deps,cost=cost,earliest=earliest,finish=finish,cause=cause,users=users,
                readers=readers,external=external,tail=tail,next_site=next_site,last_read=to_end,
                predicate=to_predicate,address=to_address)


def nearest(old,new):
    if old is None or new<old: return new
    return old


def trace(first,step):
    positions=[]
    while first>=0:
        positions.append(first)
        first=step[first]
    return positions


def explain(state,route):
    split=Counter()
    for i in route: split[group(state['nodes'][i]['kind'])]+=state['cost'][i]
    return dict(events=route,units=dict(split),total=sum(split.values()))


def reason(state,item):
    if item is None: return None
    delay,end=item
    n=state['nodes'][end]
    return dict(event=end,site=n['site'],source=location(n),op=n['op'],additional_units=delay,
                object=n.get('object'))


def context(graph,left,right,load=8,guarded=True):
    if graph.get('format')!='stx.region.1' or not 0<=left<right<=len(graph['nodes']) or right-left>128:
        raise ValueError('a contiguous local cut of 1..128 events is required')
    s=inspect_macro(graph,load,guarded)
    nodes=s['nodes']
    span=max(s['finish'])
    # Eliminate the suffix. Keep independent sinks and the transfer from
    # each exiting definition. Never double-charge a local descendant.
    alone=s['finish'][:left]+[None]*(len(nodes)-left)
    for j in range(right,len(nodes)):
        arrivals=[alone[p] for p in s['deps'][j] if alone[p] is not None]
        if arrivals or not s['deps'][j]:
            alone[j]=max(arrivals,default=0)+s['cost'][j]
    invariant=max((v for v in alone if v is not None),default=0)
    rows=[]
    for i in range(left,right):
        n=nodes[i]
        prefix=[p for p in s['deps'][i] if p<left]
        inside=[p-left for p in s['deps'][i] if p>=left]
        exit_users=[p for p in s['users'][i] if p>=right]
        critical=max(prefix,key=s['finish'].__getitem__,default=-1)
        entry_path=trace(critical,s['cause'])[::-1]
        def future(child): return s['cost'][child]+s['tail'][child]
        terminal=max(exit_users,key=future,default=-1)
        exit_path=trace(terminal,s['next_site'])
        value_exit=[j for j in s['readers'][i] if j>=right]
        rows.append(dict(local=i-left,event=i,site=n['site'],op=n['op'],kind=n['kind'],source=location(n),
                         deps=inside,data=[p-left for p in n['data'] if p>=left],
                         cost=s['cost'][i],incoming=prefix,ready=s['finish'][critical] if critical>=0 else 0,
                         entry=explain(s,entry_path),outside_order_uses=exit_users,
                         outside_value_uses=value_exit,last_value_use=s['last_read'][i],
                         outgoing=explain(s,exit_path),tail=future(terminal) if terminal>=0 else 0,
                         next_predicate=reason(s,s['predicate'][i]),next_address=reason(s,s['address'][i]),
                         earliest=s['earliest'][i],slack=span-s['finish'][i]-s['tail'][i],
                         cut_dependency=s['external'][i],object=n.get('object'),
                         cross_memory=[p for p in n.get('memory',()) if p<left],
                         cross_guard=n.get('guard',-1) if guarded and 0<=n.get('guard',-1)<left else None))
    # A live-in that is used after the cut remains live throughout the piece.
    through=[i for i in range(left) if s['last_read'][i]>=right]
    live_in=sorted({p for i in range(left,right) for p in nodes[i]['data'] if p<left})
    extent=graph['mode']
    proof=dict(dependence='observed path' if extent=='observed' else 'static block',
               memory='observed addresses' if extent=='observed' else 'conservative ordering',
               timing='assumed relative units',control='wait for control' if guarded else 'path known',
               beyond_window='unknown',permission_to_reorder=False)
    result=dict(format='stx.context.1',function=graph['function'],window_start=graph['start'],
                window_size=len(nodes),interval=[left,right],load_cost=load,guarded=guarded,
                evidence=proof,macro_span=span,independent_finish=invariant,
                live_through=through,live_in=live_in,rows=rows,inventory=inventory(graph,left,right))
    if evaluate(result,[row['earliest'] for row in rows])!=span:
        raise ArithmeticError('boundary transfer lost an obligation')
    return result


def evaluate(facts,starts):
    rows=facts['rows']
    if len(starts)!=len(rows): raise ValueError('missing start')
    completion=facts['independent_finish']
    end=[]
    for row,t in zip(rows,starts,strict=True):
        if type(t)!=int or t<row['ready'] or any(t<end[p] for p in row['deps']):
            raise ValueError('start violates dependency')
        end.append(t+row['cost'])
        completion=max(completion,end[-1]+row['tail'])
    return completion
