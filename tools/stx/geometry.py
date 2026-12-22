"""Max-plus summaries for fixed precedence and unlimited issue.

A boundary is a tuple of live definition numbers plus ZERO and DONE.
A row maps incoming readiness times to the earliest possible completion of
a named result. None denotes minus infinity. No digest is used for equality.
"""
from dataclasses import dataclass
from .graph import LATENCY

ZERO = -2
DONE = -1


def merge(rows, width):
    result = [None] * width
    for row in rows:
        for i,v in enumerate(row):
            if v is not None and (result[i] is None or v > result[i]):
                result[i] = v
    return tuple(result)


def shift(row, delay):
    return tuple(None if x is None else x + delay for x in row)


@dataclass(frozen=True)
class Signature:
    inputs: tuple
    outputs: tuple
    rows: tuple
    work: int
    joins: int

    def then(self, other):
        if self.outputs != other.inputs:
            raise ValueError('incompatible cut identities')
        width = len(self.inputs)
        rows=[]
        for out in other.rows:
            rows.append(merge((shift(self.rows[i],d) for i,d in enumerate(out) if d is not None), width))
        return Signature(self.inputs, other.outputs, tuple(rows),
                         self.work+other.work, self.joins+other.joins)

    def evaluate(self, arrivals):
        if len(arrivals)!=len(self.inputs) or arrivals[self.inputs.index(ZERO)]!=0:
            raise ValueError("arrival shape or constant")
        return tuple(max(d+arrivals[i] for i,d in enumerate(row) if d is not None) for row in self.rows)


def signatures(graph, partition, load=8, max_width=64, guarded=False, live_out=()):
    nodes=graph['nodes']
    if not 0<len(nodes)<=4096 or not 1<=partition<=4096 or not 2<=max_width<=256:
        raise ValueError("region, cut or frontier outside bounds")
    uses=[]
    last=list(range(len(nodes)))
    for i,row in enumerate(nodes):
        dependencies=set(row['deps'])
        if guarded and row.get('guard',-1)>=0:
            dependencies.add(row['guard'])
        if any(k<0 or k>=i for k in dependencies):
            raise ValueError('not in causal order')
        for parent in dependencies:
            last[parent]=i
        uses.append(sorted(dependencies))
    for index in live_out:
        if not 0<=index<len(last):
            raise ValueError('invalid output')
        last[index]=len(nodes)
    incoming=(ZERO,DONE)
    for left in range(0,len(nodes),partition):
        right=min(left+partition,len(nodes))
        outputs=(ZERO,DONE)+tuple(i for i in range(right) if last[i]>=right)
        if len(outputs)>max_width:
            raise ValueError(f"cut at {right} needs {len(outputs)} boundary ports")
        width=len(incoming)
        ready={k:tuple(0 if i==j else None for i in range(width)) for j,k in enumerate(incoming)}
        work=joins=0
        for i in range(left,right):
            kind=nodes[i]['kind']
            latency=load if kind=='load' else LATENCY[kind]
            work+=latency
            joins+=len(uses[i])>1
            carry=merge((ready[p] for p in uses[i]),width) if uses[i] else ready[ZERO]
            ready[i]=shift(carry,latency)
            ready[DONE]=merge((ready[DONE],ready[i]),width)
        yield Signature(incoming,outputs,tuple(ready[k] for k in outputs),work,joins)
        incoming=outputs
