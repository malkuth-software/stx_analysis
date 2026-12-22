#!/usr/bin/env python3
"""Translation validation from generated i32 LLVM expressions to emitted AArch64 instructions.

For the admitted functions in bench/machine_cases.py only. LLVM's decoder,
symbol offsets, the solver and the straight-line ABI are trusted here.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import z3
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bench'))
from machine_cases import bodies

OPS={'and':'and','orr':'or','eor':'xor','add':'add','sub':'sub','mul':'mul',
     'madd':'madd','mov':'mov'}


def apply(op,values):
    if op=='mov' and len(values)==1: return values[0]
    if op=='madd' and len(values)==3: return values[0]*values[1]+values[2]
    a,b=values
    if op=='mul': return a*b
    if op=='add': return a+b
    if op=='sub': return a-b
    if op=='and': return a&b
    if op=='or': return a|b
    if op=='xor': return a^b
    raise ValueError("opcode "+op)


def expression(text,inputs):
    values=dict(zip(('%a','%b','%c','%d'),inputs,strict=True))
    output=None
    for raw in text.splitlines():
        line=raw.strip()
        if not line or line=='entry:': continue
        if output is not None: raise ValueError("after return")
        if line=='ret i32 %result':
            output=values['%result']
            continue
        match=re.fullmatch(r'(%[a-z0-9]+) = (mul|add|sub|and|or|xor) i32 (%[a-z0-9]+), (%[a-z0-9]+|[0-9]+)',line)
        if not match or match[1] in values: raise ValueError('unexpected IR '+line)
        right=match[4]
        b=values[right] if right.startswith('%') else z3.BitVecVal(int(right),32)
        values[match[1]]=apply(match[2],[values[match[3]],b])
    if output is None: raise ValueError("missing source return")
    return output


def machine(instructions,inputs):
    state={'w'+str(i):arg for i,arg in enumerate(inputs)}
    state['wzr']=z3.BitVecVal(0,32)
    seen=Counter()
    if instructions[-1]!='ret' or not 2<=len(instructions)<=33:
        raise ValueError('unexpected return or size')
    for index,row in enumerate(instructions[:-1]):
        op,args=row.split(None,1)
        fields=[v.strip() for v in args.split(',')]
        dest=fields[0]
        if index==len(instructions)-2:
            if dest!='w0': raise ValueError('ABI result')
        elif dest not in {f'w{k}' for k in range(8,16)}:
            raise ValueError('clobber '+dest)
        operands=[]
        for arg in fields[1:]:
            if arg.startswith('#'):
                operands.append(z3.BitVecVal(int(arg[1:],0),32))
            else:
                operands.append(state[arg])
        state[dest]=apply(OPS[op],operands)
        seen[op]+=1
    return state['w0'],seen


def code(file):
    nm=subprocess.check_output(['llvm-nm','-n',file],text=True,timeout=30)
    dumped=subprocess.check_output(['llvm-objdump','-d','--no-show-raw-insn',file],text=True,timeout=30)
    entries={k:int(v,16) for v,k in re.findall(r'(?m)^([a-f0-9]+) [tT] _?(v[0-9]+)$',nm)}
    lines={}
    for line in dumped.splitlines():
        ins=re.fullmatch(r'\s*([a-f0-9]+):\s+(.+)',line)
        if not ins: continue
        address=int(ins[1],16)
        if address in lines: raise ValueError("overlapping instruction addresses")
        lines[address]=ins[2].split(';')[0].split('//')[0].strip()
    return entries,lines


def validate(folder):
    expressions=dict(re.findall(r'(?ms)^define internal i32 @(v\d+)\([^\n]+\) noinline \{(.*?)^\}',
                                 (folder/'experimental.ll').read_text()))
    before=bodies((folder/'normalized.mir').read_text())
    after=bodies((folder/'after.mir').read_text())
    chosen=[k for k in before if before[k]!=after[k]]
    expected=json.loads((folder/'summary.json').read_text())['integrated']
    if len(chosen)!=expected or expected<100:
        raise ValueError('coverage mismatch')
    addresses,lines=code(folder/'integrated.o')
    if len(addresses)!=256 or len(expressions)!=256: raise ValueError('missing symbols')
    variables=z3.BitVecs('a b c d',32)
    ops=Counter()
    failures=[]
    controls=0
    for symbol in chosen:
        start=addresses[symbol]
        body=[]
        for index in range(33):
            instruction=lines[start+4*index]
            body.append(instruction)
            if instruction=='ret': break
        result,seen=machine(body,variables)
        target=expression(expressions[symbol],variables)
        ops.update(seen)
        query=z3.SolverFor('QF_BV')
        query.set(timeout=5000)
        query.add(target!=result)
        status=query.check()
        if status!=z3.unsat:
            failures.append([symbol,str(status)])
            continue
        # The exact same proof must reject a damaged return.
        negative=z3.SolverFor('QF_BV')
        negative.set(timeout=5000)
        negative.add(target!=result+1)
        if negative.check()!=z3.sat:
            raise ValueError('negative control failed')
        controls+=1
    return dict(format='stx.object-proof.1',inputs='four i32 bit vectors',z3=z3.get_version_string(),
                checked=len(chosen),unsat=len(chosen)-len(failures),mutation_detected=controls,
                failures=failures,instructions=ops)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    args=p.parse_args()
    result=validate(args.directory)
    print(json.dumps(result,indent=2))
    if result['failures']: raise SystemExit(1)
