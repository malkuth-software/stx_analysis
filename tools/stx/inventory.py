"""Recover local live inputs, through values and outputs from a wider observation."""
from .resources import CONTRACTS,occupancy


def inventory(graph,left,right):
    nodes=graph['nodes']
    if not 0<=left<right<=len(nodes): raise ValueError('invalid cut')
    missing=[]
    args=graph.get('arguments',())
    carriers={}
    descriptors={}
    last={}
    reads=[]
    if not graph.get('closed_call'): missing.append('incomplete history or unobserved suffix')
    for i,bank in enumerate(args): descriptors['arg.'+str(i)]=bank
    for j,node in enumerate(nodes):
        identity='v.'+str(j)
        if 'result' in node: descriptors[identity]=node['result']
        inputs=['arg.'+str(i) for i in node.get('arguments',())]+['v.'+str(i) for i in node['data']]
        for key in inputs: last[key]=j
        reads.append(inputs)
    for key,end in last.items():
        if end>=left and (key.startswith('arg.') or int(key[2:])<left):
            carriers[key]=descriptors.get(key,{})
    operations=[]
    for j in range(left,right):
        name='v.'+str(j)
        made=name in descriptors
        if not made and name in last: missing.append('unknown producer class '+name)
        if nodes[j]['kind']=='barrier': missing.append('opaque call or boundary at '+str(j))
        operations.append(dict(reads=reads[j],retain=[key for key in reads[j] if last[key]>=right],
                               result=name if made else None,bank=descriptors.get(name),
                               exported=last.get(name,-1)>=right))
    return dict(live_in=carriers,operations=operations,unresolved=missing)


def cost(account,arch,order,capacity=None):
    if arch not in CONTRACTS: raise ValueError('unsupported architecture')
    contract=CONTRACTS[arch]
    problems=list(account['unresolved'])
    def classify(value,key):
        kind=value.get('bank','unknown')
        bits=value.get('bits',0)
        limit=contract.vector_bits if kind=='vector' else 64
        if kind not in ('integer','vector') or not 0<bits<=limit:
            problems.append('unsupported value type '+key)
            return None
        return kind
    held={k:classify(v,k) for k,v in account['live_in'].items()}
    rows=[]
    for item in account['operations']:
        row=dict(item)
        if row['result']:
            row['bank']=classify(row['bank'],row['result'])
        rows.append(row)
    if None in held.values() or any(r['result'] and not r['bank'] for r in rows) or any(
            s.startswith('unknown producer') for s in problems):
        return dict(architecture=arch,eligible=False,unresolved=problems)
    measured=occupancy(arch,rows,order,held,capacity)
    measured.update(eligible=measured['fits'] and not problems,unresolved=problems)
    return measured
