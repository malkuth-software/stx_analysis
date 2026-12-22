"""Bounded repeated-call witnesses on optimized control flow.

Only statically named callees in the same translation unit are expanded.
Unresolved calls and calls removed by optimization stay unknown. An SCC
means possible repetition, never a trip count or a cache-safe result.
"""
from collections import defaultdict
from .graph import functions,location


def components(edges):
    """Iterative two-pass SCCs. Return cyclic components only."""
    backward={key:[] for key in edges}
    for block,successors in edges.items():
        for next_block in successors:
            if next_block not in edges:
                raise ValueError('unknown block')
            backward[next_block].append(block)
    visited=set()
    order=[]
    for block in edges:
        if block in visited: continue
        visited.add(block)
        stack=[(block,iter(edges[block]))]
        while stack:
            key,children=stack[-1]
            child=next(children,None)
            if child is None:
                order.append(key)
                stack.pop()
            elif child not in visited:
                visited.add(child)
                stack.append((child,iter(edges[child])))
    assigned=set()
    for root in reversed(order):
        if root in assigned: continue
        group={root}
        pending=[root]
        assigned.add(root)
        while pending:
            node=pending.pop()
            for prior in backward[node]:
                if prior not in assigned:
                    assigned.add(prior)
                    group.add(prior)
                    pending.append(prior)
        if len(group)>1 or root in edges[root]:
            yield frozenset(group)


def facts(stream):
    records={}
    count=0
    for fn in functions(stream):
        edges={}
        calls=[]
        unknown=0
        indirect_blocks=set()
        for key,node in enumerate(fn['sites']):
            edges[node['block']]=node.get('exits',())
            if node['op'] not in ('call','invoke','callbr'):
                continue
            target=node.get('callee')
            if not target:
                unknown+=1
                indirect_blocks.add(node['block'])
            elif not target.startswith(('llvm.','__cxa_','_Zdl','_Znwm','_Unwind_')):
                count+=1
                if count>1000000: raise ValueError('call summary budget exceeded')
                calls.append(dict(target=target,site=key,block=node['block'],at=location(node),
                                  result=node.get('indirect_result'),origins=node.get('pointer_inputs')))
        name=fn['function']
        if name in records: raise ValueError('duplicate definition in unit')
        records[name]=dict(calls=calls,blocks=len(edges),cycles=tuple(components(edges)) if calls else (),
                           unknown=unknown,indirect_blocks=indirect_blocks)
    return records


def reachable(site,records,depth,max_visits):
    queue=[(site,)]
    visited=set()
    seen=0
    for route in queue:
        target=route[-1]['target']
        if target in visited: continue
        visited.add(target)
        yield target,route
        if len(route)>=depth or target not in records:
            continue
        for edge in records[target]['calls']:
            seen+=1
            if seen>max_visits:
                raise OverflowError('call expansion truncated')
            queue.append(route+(edge,))


def ordering(row):
    return (not row['shared_roots'],not row['indirect_result'],not row['producer_cyclic'],
            -row['outside_sites'],-row['incoming_sites'],-row['producer_blocks'],row['caller'],row['producer'])


def root_inputs(path):
    # Walk actual pointer arguments back to the common caller. Matching
    # underlying objects need not name the same byte range or stable value.
    roots={name for _,name in path[-1]['origins'] or ()}
    for hop in reversed(path[:-1]):
        actual=dict(hop['origins'] or ())
        mapped=set()
        for name in roots:
            if name.startswith('argument.'):
                mapped.add(actual.get(int(name[9:]),'unknown'))
            elif name.startswith('global.'):
                mapped.add(name)
        roots=mapped
    return roots-{'unknown','global.'}


def find(records,depth=2,budget=512,minimum=4):
    if not 1<=depth<=4 or not 1<=budget<=4096 or minimum<1:
        raise ValueError('invalid repetition limits')
    truncated=0
    reports=[]
    roots=0
    for caller,fn in records.items():
        if not fn['cycles']: continue
        direct=defaultdict(list)
        membership={}
        for number,cycle in enumerate(fn['cycles']):
            for block in cycle: membership[block]=number
        repeated=defaultdict(dict)
        for site in fn['calls']:
            direct[site['target']].append(site)
            if site['block'] not in membership: continue
            roots+=1
            group=membership[site['block']]
            try:
                for target,route in reachable(site,records,depth,budget):
                    if target==caller or target not in records or records[target]['blocks']<minimum:
                        continue
                    repeated[(group,target)][site['site']]=route
            except OverflowError:
                truncated+=1
        for (group,target),routes in repeated.items():
            cycle=fn['cycles'][group]
            outside=[s for s in direct[target] if s['block'] not in cycle]
            if len(routes)<2 and not outside: continue
            if len(reports)>=20000: raise ValueError('too many candidates in translation unit')
            starts=[root_inputs(route) for route in routes.values()]
            if outside:
                starts.append(set.union(*(root_inputs((s,)) for s in outside)))
            same_root=sorted(set.intersection(*starts))
            result_slot=all(route[-1]['result'] is True for route in routes.values())
            reports.append(dict(caller=caller,producer=target,producer_blocks=records[target]['blocks'],
                                shared_roots=same_root,indirect_result=result_slot,
                                producer_cyclic=bool(records[target]['cycles']),cycle_first=min(cycle),
                                cycle_blocks=len(cycle),incoming_sites=len(routes),outside_sites=len(outside),
                                unknown_calls=fn['unknown'],indirect_in_cycle=bool(fn['indirect_blocks'] & cycle),
                                outside=outside[:3],paths=list(routes.values())[:6]))
    return sorted(reports,key=ordering),roots,truncated
