#!/usr/bin/env python3
"""Inspect one code stream per ISA and ABI. No per-CPU scheduling or simulation."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import re
import subprocess
from machine_cases import bodies

SCALAR={'arm64':{'mov','mul','madd','and','orr','eor','add','sub','ret'},
        'x86_64':{'movl','imull','xorl','andl','orl','addl','subl','retq','ret'}}


def output(tool,*args):
    return subprocess.check_output([tool,*args],text=True,timeout=45)


def inspect(directory):
    result=json.loads((directory/'summary.json').read_bytes())
    arch=result['arch']
    before=bodies((directory/'normalized.mir').read_text())
    after=bodies((directory/'after.mir').read_text())
    accepted={name for name in before if before[name]!=after[name]}
    if len(accepted)!=result['accepted'] or result['accepted_spill_slots']!=0:
        raise ValueError('missing admission or stack record')
    executable=directory/'integrated.o'
    symbols=output('llvm-nm','-n',executable)
    addresses={int(offset,16):name for offset,name in re.findall(r'(?m)^([0-9a-f]+) [tT] _?(v[0-9]+)$',symbols)}
    if len(addresses)!=256: raise ValueError('incomplete symbols')
    disassembly=output('llvm-objdump','-d','--no-show-raw-insn',executable)
    found={}
    aggregate=Counter()
    inside=None
    for line in disassembly.splitlines():
        entry=re.fullmatch(r'\s*([0-9a-f]+):\s+(\S+)(.*)',line)
        if not entry: continue
        address=int(entry[1],16)
        if address in addresses:
            if inside: raise ValueError('missing return')
            name=addresses[address]
            if name in accepted:
                inside=name
                found[name]=[]
        if not inside: continue
        opcode,args=entry[2],entry[3].split(';')[0].split('//')[0].strip()
        if opcode not in SCALAR[arch] or '[' in args or '(' in args or '%rsp' in args or '%rbp' in args:
            raise ValueError('unexpected instruction '+line)
        found[inside].append(opcode)
        aggregate[opcode]+=1
        if opcode in ('ret','retq'): inside=None
    if inside or set(found)!=accepted: raise ValueError('incomplete code coverage')
    result.update(scalar_opcodes=dict(aggregate),checked_bodies=len(found))
    return result,found


def compare(paths):
    by_isa={}
    outcomes=[]
    for directory in paths:
        result,body=inspect(directory)
        other=by_isa.setdefault(result['arch'],body)
        if other!=body:
            raise ValueError('different accepted set or opcode stream on '+result['triple'])
        outcomes.append(result)
    return dict(format='stx.abis.1',results=outcomes,
                comparison='matching accepted symbols and opcode order within each architecture',
                scope='synthetic integer functions. No hardware throughput claim.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cases',type=Path,nargs='+')
    args=p.parse_args()
    print(json.dumps(compare(args.cases),indent=2))
