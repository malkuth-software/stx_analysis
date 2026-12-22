"""Two architecture contracts. ISA, registers, ports and relative costs are distinct."""
from dataclasses import dataclass,asdict
from pathlib import Path
import re


@dataclass(frozen=True)
class Resources:
    integer_live:int
    vector_live:int
    vector_bits:int
    issue:int
    memory:int
    stores:int
    heavy:int
    transform_cost:int
    load_cost:int
    store_cost:int
    multiply_cost:int
    divide_cost:int


def tables():
    path=Path(__file__).resolve().parents[2]/'include/stx_analysis/resources.def'
    result={}
    for line in path.read_text().splitlines():
        if not line or line.startswith('//'): continue
        m=re.fullmatch(r'STX_RESOURCE\((arm64|x86_64), ([0-9 ,]+)\)',line)
        if not m or m[1] in result: raise ValueError('invalid resource contract')
        result[m[1]]=Resources(*map(int,m[2].split(',')))
    if set(result)!={'arm64','x86_64'}: raise ValueError('missing resource contract')
    return result


CONTRACTS=tables()


def occupancy(architecture,rows,order,carried,capacity=None):
    """Count physical-class equivalents at every read/write cut.

    Inputs and outputs may be live beyond this local window. The caller must
    include all such identities. A through value is never freed locally.
    """
    model=CONTRACTS[architecture]
    n=len(rows)
    if sorted(order)!=list(range(n)):
        raise ValueError('invalid order')
    limits={'integer':model.integer_live,'vector':model.vector_live}
    if capacity is not None:
        for name,available in capacity.items():
            if name not in limits or type(available)!=int or available<0:
                raise ValueError('bad legal register count')
            limits[name]=min(limits[name],available)
    live={}
    peak={k:0 for k in limits}
    counts={k:0 for k in limits}
    def add(identity,kind):
        if kind not in limits or identity in live: raise ValueError('unsupported or duplicate identity')
        live[identity]=kind
        counts[kind]+=1
        peak[kind]=max(peak[kind],counts[kind])
    for identity,kind in carried.items():
        add(identity,kind)
    last={}
    for position,i in enumerate(order):
        for identity in rows[i]['reads']: last[identity]=position
    for position,i in enumerate(order):
        row=rows[i]
        for identity in set(row['reads']):
            if identity not in live: raise ValueError('read of absent identity')
            if last[identity]==position and identity not in row.get('retain',()):
                kind=live.pop(identity)
                counts[kind]-=1
        if row.get('result') is not None:
            add(row['result'],row['bank'])
            if row['result'] not in last and not row.get('exported'):
                counts[live.pop(row['result'])]-=1
    excess={k:max(0,peak[k]-limits[k]) for k in limits}
    return dict(architecture=architecture,contract=asdict(model),available=limits,
                peak=peak,excess=excess,fits=not any(excess.values()),live_out=sorted(live))
