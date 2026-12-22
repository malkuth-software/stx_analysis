"""Static control flow, finite structural examples and layout for the complete graph."""
from collections import deque
import re


def blocks(function):
    if not 1<=len(function['sites'])<=65536: raise ValueError('instruction count exceeds graph budget')
    result=[]
    for i,inst in enumerate(function['sites']):
        b=inst['block']
        if b==len(result):
            result.append(dict(id=b,first=i,count=0,exits=[],labels=[]))
        if b!=len(result)-1: raise ValueError('discontinuous block numbering')
        row=result[b]
        row['count']+=1
        row['end']=inst['op']
        row['exits']=inst.get('exits',[])
        labels=inst.get('choices')
        if not labels and inst['op']=='br' and len(row['exits'])==2:
            labels=['T','F']
        row['labels']=labels or ['']*len(row['exits'])
    if len(result)>2048 or sum(len(b['exits']) for b in result)>8192:
        raise ValueError('control-flow size exceeds graph budget')
    return result


def project(function):
    data=[]
    for row in function['sites']:
        leaf=row.get('file','').replace('\\','/').split('/')[-1]
        # Keep predicates, types, immediate values and LLVM local identifiers.
        # Adjacent compiler metadata is not a separate instruction.
        ir=re.sub(r', ![-.\w]+ !\d+','',row['ir']).strip()
        inline=row.get('inlined_at',{})
        at=[inline['file'].replace('\\','/').split('/')[-1],inline['line']] if inline else []
        data.append(dict(op=row['op'],kind=row['kind'],text=ir,file=leaf,line=row['line'],
                         column=row['column'],block=row['block'],inline=at,uses=row['uses'],
                         args=row.get('arguments',[]),incoming=row.get('incoming',[]),
                         width=row.get('bytes'),address=row.get('address_source')))
    return data


def parents(edges,seeds):
    found={i:None for i in seeds}
    remaining=deque(seeds)
    while remaining:
        block=remaining.popleft()
        for follower in edges[block]:
            if follower in found: continue
            found[follower]=block
            remaining.append(follower)
    return found


def chain(first,tree):
    while first is not None:
        yield first
        first=tree[first]


def scenarios(nodes,supplied):
    """One witness per uncovered edge, without enumerating branch combinations."""
    edges=[node['exits'] if node['end'] in ('br','switch') else [] for node in nodes]
    reverse=[[] for _ in nodes]
    for i,destinations in enumerate(edges):
        for j in destinations: reverse[j].append(i)
    entries=parents(edges,[0])
    returns=parents(reverse,[b['id'] for b in nodes if b['end']=='ret'])
    if 0 not in returns: raise ValueError('no entry-to-return branch or switch path')
    choices=[]
    seen=set()
    count=0
    extent=0
    for text in supplied or [','.join(map(str,chain(0,returns)))]:
        if not re.fullmatch(r'\d+(,\d+)*',text): raise ValueError('expected comma-separated block indices')
        route=list(map(int,text.split(',')))
        if route[0]!=0 or route[-1]>=len(nodes) or nodes[route[-1]]['end']!='ret':
            raise ValueError('explicit path must run from entry to return')
        if any(i>=len(nodes) or j not in edges[i] for i,j in zip(route,route[1:])):
            raise ValueError('explicit path crosses missing or unsupported edge')
        if route in choices: raise ValueError('repeated explicit path')
        count+=sum(nodes[i]['count'] for i in route)
        extent+=len(text)
        if count>18000 or len(choices)>=256 or extent>64000:
            raise ValueError('explicit paths exceed viewer budget')
        choices.append(route)
        seen.update(zip(route,route[1:]))
    # Retain all static edges even when no finite, supported route includes
    # one. A coverage path is a control-flow witness, not an execution claim.
    for a,destinations in enumerate(edges):
        if a not in entries: continue
        for b in destinations:
            if (a,b) in seen or b not in returns: continue
            route=list(reversed(list(chain(a,entries))))+list(chain(b,returns))
            size=sum(nodes[i]['count'] for i in route)
            length=len(','.join(map(str,route)))
            if count+size>18000 or len(choices)>=256 or extent+length>64000: continue
            count+=size
            extent+=length
            choices.append(route)
            seen.update(zip(route,route[1:]))
    return choices


def back_edges(nodes):
    color=[0]*len(nodes)
    backs=set()
    for start in range(len(nodes)):
        if color[start]: continue
        color[start]=1
        work=[(start,iter(nodes[start]['exits']))]
        while work:
            i,edges=work[-1]
            j=next(edges,None)
            if j is None:
                color[i]=2
                work.pop()
            elif color[j]==1:
                backs.add((i,j))
            elif color[j]==0:
                color[j]=1
                work.append((j,iter(nodes[j]['exits'])))
    return backs


def layers(nodes):
    """Vertical ranks preserve forward control. Long jumps reserve narrow lanes."""
    backs=back_edges(nodes)
    incoming=[0]*len(nodes)
    edges=[]
    for node in nodes:
        start=node['id']
        for j,end in enumerate(node['exits']):
            back=(start,end) in backs
            edges.append(dict(a=start,b=end,key=node['labels'][j],back=back))
            if not back: incoming[end]+=1
    depth=[0]*len(nodes)
    ready=deque(i for i,n in enumerate(incoming) if not n)
    visited=0
    while ready:
        i=ready.popleft()
        visited+=1
        for target in nodes[i]['exits']:
            if (i,target) in backs: continue
            depth[target]=max(depth[target],depth[i]+1)
            incoming[target]-=1
            if not incoming[target]: ready.append(target)
    if visited!=len(nodes): raise ValueError('invalid control flow')
    ranks=[[] for _ in range(max(depth)+1)]
    for i,r in enumerate(depth):
        nodes[i]['rank']=r
        ranks[r].append(i)
    jumps=[]
    # Track crossings only between ranks that actually need a bypass.
    for k,e in enumerate(edges):
        start=depth[e['a']]
        end=depth[e['b']]
        if e['back'] or end>start+1:
            jumps.append((abs(end-start),k))
    lanes=[[],[]]
    for length,k in sorted(jumps):
        e=edges[k]
        low,high=sorted([depth[e['a']],depth[e['b']]])
        side=1 if e['back'] or e['key']=='F' else 0
        # Intervals touching a rank have separate turns near its node.
        chosen=len(lanes[side])
        for index,busy in enumerate(lanes[side]):
            if all(hi<low or lo>high for lo,hi in busy):
                chosen=index
                break
        if chosen==len(lanes[side]): lanes[side].append([])
        lanes[side][chosen].append((low,high))
        e.update(side=side,lane=chosen)
    return dict(ranks=ranks,lanes=list(map(len,lanes)),edges=edges)


def occurrences(nodes,code,path):
    """Remap static SSA definitions to their producing visit, including loop PHIs."""
    latest={}
    output=[]
    previous=None
    for occurrence,number in enumerate(path):
        b=nodes[number]
        first=b['first']
        refs={}
        extent=range(first,first+b['count'])
        for i in extent:
            item=code[i]
            if item['op']!='phi': break
            selected=[v for p,v in item['incoming'] if p==previous]
            if not selected or len(set(selected))!=1: raise ValueError('unclear PHI input')
            src=selected[0]
            refs[i]=[] if src<0 else [latest[src]]
        for i in extent:
            item=code[i]
            if i in refs: used=refs[i]
            else: used=list(dict.fromkeys(latest[v] for v in item['uses']))
            address=item['address']
            output.append(dict(static=i,visit=occurrence,uses=used,
                               address=latest.get(address) if address is not None else None))
            latest[i]=len(output)-1
        previous=number
    return output
