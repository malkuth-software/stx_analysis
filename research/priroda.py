#!/usr/bin/env python3
"""Experimental AArch64 pre-RA MIR -> physical MIR. Fail closed on all other shapes.

A narrow language is intentional. This is not a YAML parser. LLVM verifies
the generated file separately. Do not process untrusted MIR with this tool.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from stx.scheduler import Profile, schedule
from stx.frontier import solve

OPS={'MOVi32imm':1,'ADDWrr':2,'SUBWrr':2,'EORWrr':2,'ORRWrr':2,'ANDWrr':2,'MADDWrrr':3}
LIMIT=256
REG=r'(%[0-9]+|\$w[0-7]|\$wzr)'


@dataclass(frozen=True)
class Op:
    result: str
    opcode: str
    sources: tuple


def demand(value, message):
    if not value:
        raise ValueError(message)


def read_leaf(mir):
    demand(len(mir)<=1048576 and 'target triple = "arm64-' in mir or
           len(mir)<=1048576 and 'target triple = "aarch64-' in mir, "requires a small AArch64 module")
    demand(mir.count('body:')==1 and not re.search(r'!dbg|DBG_|frame-setup|frame-destroy',mir), "single non-debug leaf")
    for key,value in [('noVRegs','false'),('tracksRegLiveness','true'),('stackSize','0'),('stack','[]'),
                      ('fixedStack','[]'),('hasCalls','false'),('noPhis','true')]:
        demand(re.search(r'(?m)^ *'+key+r': +'+re.escape(value)+r' *$',mir), key)
    a,b=mir.split('body:')
    match=re.fullmatch(r'( +\|\n  bb\.0(?: \(%ir-block\.\d+\))?:\n    liveins: ([^\n]+)\n)(.*?)\n\.\.\.\s*',b,re.S)
    demand(match,'unsupported basic block or suffix')
    head='body:'+match[1]
    regs=match[2].split(', ')
    demand(len(regs)<=8 and regs==[f'$w{i}' for i in range(len(regs))],"nonstandard arguments")
    lines=[s.strip() for s in match[3].splitlines() if s.strip()]
    demand(1<len(lines)<=LIMIT and lines[-1]=='RET_ReallyLR implicit $w0','return or size')
    aliases={}
    ops=[]
    defined=set()
    for j,s in enumerate(lines[:-1]):
        row=re.fullmatch(r'(%\d+:gpr32|\$w0) = (\w+) (.+)',s)
        demand(row,"unsupported instruction: "+s[:100])
        lhs=row[1].split(':')[0]
        op=row[2]
        args=tuple(row[3].split(', '))
        demand((lhs=='$w0')==(j==len(lines)-2) and lhs not in defined,"result order or redefinition")
        if op=='COPY':
            demand(not ops and len(args)==1 and args[0] in regs and lhs.startswith('%'),"copy outside argument prefix")
            aliases[lhs]=args[0]
        else:
            demand(op in OPS and len(args)==OPS[op],"opcode/arity")
            if op=='MOVi32imm':
                demand(re.fullmatch(r'[0-9]{1,10}',args[0]) and int(args[0])<2**32,"immediate")
            else:
                demand(all(x in defined or x=='$wzr' for x in args),'implicit live-in or use before definition')
            ops.append(Op(lhs,op,tuple(aliases.get(x,x) for x in args)))
        defined.add(lhs)
    demand(ops and ops[-1].result=='$w0' and sorted(aliases.values())==regs,"ABI copies")
    outputs={a for op in ops for a in op.sources}
    demand(all(op.result in outputs for op in ops[:-1]),"dead definitions")
    return a,head,ops


def graph_of(ops):
    where={}
    nodes=[]
    for op in ops:
        data=sorted({where[s] for s in op.sources if s in where})
        parents=list(data)
        if op.result=='$w0':
            # All other results are live on a path to this one.
            demand(len(nodes)>0,'constant return')
        kind='multiply' if op.opcode=='MADDWrrr' else 'transform'
        where[op.result]=len(nodes)
        nodes.append(dict(op=op.opcode,deps=parents,data=data,kind=kind))
    return nodes


def allocate(ops,order):
    # W0–W7 live in. W8–W15 are local caller-clobbered scratch. No memory.
    available=set(range(8,16))
    physical={}
    uses=Counter(arg for op in ops for arg in op.sources if arg.startswith('%'))
    emitted=[]
    peak=0
    for i in order:
        op=ops[i]
        sources=tuple(physical[a] if a.startswith('%') else a for a in op.sources)
        for arg in op.sources:
            if arg.startswith('%'):
                uses[arg]-=1
                if not uses[arg]:
                    available.add(int(physical.pop(arg)[2:]))
        if op.result=='$w0':
            dest='$w0'
        else:
            demand(available,'no spill-free assignment under the scratch contract')
            register=min(available)
            available.remove(register)
            dest=f'$w{register}'
            physical[op.result]=dest
        peak=max(peak,len(physical))
        emitted.append(Op(dest,op.opcode,sources))
    demand(not physical and emitted[-1].result=='$w0','live-out mismatch')
    return emitted,peak


def check(ops,order,emitted):
    # Replay the actual physical value identities. No arithmetic or allocator
    # decisions are shared with allocation. Reject a clobber before any use.
    demand(sorted(order)==list(range(len(ops))) and len(emitted)==len(ops),'permutation')
    state={f'$w{i}':f'$w{i}' for i in range(8)}
    for j,ins in zip(order,emitted):
        original=ops[j]
        demand(ins.opcode==original.opcode and len(ins.sources)==len(original.sources),'changed operation')
        for arg,key in zip(ins.sources,original.sources):
            if arg.startswith('$') and arg!='$wzr':
                demand(state.get(arg)==key,'clobbered source')
            else:
                demand(arg==key,'changed constant')
        demand(ins.result in {f'$w{k}' for k in range(8,16)} or
               ins.result==original.result=='$w0','clobbered ABI register')
        state[ins.result]=original.result
    demand(emitted[-1].result=='$w0' and state['$w0']=='$w0' and order[-1]==len(ops)-1,'missing output')


def rewrite(mir,exact_limit=0):
    header,head,ops=read_leaf(mir)
    nodes=graph_of(ops)
    profile=Profile(budget=8)
    proposals=[]
    pool=[schedule(nodes,mode,profile) for mode in ('source','height','release','cont')]
    frontier=None
    if exact_limit and len(nodes)<=32:
        frontier=solve(nodes,profile,exact_limit)
        if frontier['plan'] is not None and frontier['plan']['mode']=='frontier':
            pool.append(frontier['plan'])
    for plan in pool:
        try:
            emitted,peak=allocate(ops,plan['order'])
        except ValueError:
            continue
        check(ops,plan['order'],emitted)
        metric=(plan['finish'],peak,plan['live_area'])
        proposals.append((metric,plan,emitted))
    demand(proposals,'no legal proposal')
    metric,chosen,emitted=min(proposals,key=by_cost)
    header,n=re.subn(r'(?m)^(noVRegs: +)false$',r'\g<1>true',header)
    demand(n==1,'noVRegs')
    header,n=re.subn(r'(?ms)^registers:.*?^liveins:', 'registers:       []\nliveins:',header)
    demand(n==1,'register list')
    header=re.sub(r"virtual-reg: '%[0-9]+'","virtual-reg: ''",header)
    header=re.sub(r'(?m)^(tracksDebugUserValues: +)false$',r'\g<1>true',header)
    lines=['    '+op.result+' = '+op.opcode+' '+', '.join(op.sources) for op in emitted]
    result=header+head+'\n'+'\n'.join(lines)+'\n    RET_ReallyLR implicit $w0\n...\n'
    return result,dict(format='stx.mir.1', chosen=chosen,frontier=frontier,
        proposals={p['mode']:key for key,p,ins in proposals},peak_scratch=metric[1],spills=0)


def by_cost(candidate):
    return candidate[0]


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--exact',type=int,default=0,help='bounded cut merging for up to 32 nodes')
    args=parser.parse_args()
    try:
        demand(args.input.stat().st_size<=1048576,'MIR over 1 MiB')
        result,record=rewrite(args.input.read_text(),args.exact)
        with args.output.open('x') as file:
            file.write(result)
        print(json.dumps(record))
    except (KeyError,ValueError,OSError) as error:
        parser.error(str(error))
