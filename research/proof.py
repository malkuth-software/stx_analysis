#!/usr/bin/env python3
"""SMT checks for a particular accepted integer leaf, independent of compiler passes."""
import json
from pathlib import Path
import re
import sys
import z3
from priroda import read_leaf,graph_of,demand
from stx.resources import CONTRACTS


def value(op, operands):
    if op=="MOVi32imm": return z3.BitVecVal(int(operands[0]),32)
    a,b=operands[:2]
    if op=="MADDWrrr": return a*b+operands[2]
    if op=="ADDWrr": return a+b
    if op=="SUBWrr": return a-b
    if op=="EORWrr": return a^b
    if op=="ORRWrr": return a|b
    if op=="ANDWrr": return a&b
    raise ValueError(op)


def symbolic(inputs, rows):
    state=dict(inputs)
    for dest,opcode,operands in rows:
        values=[state[arg] if arg.startswith(('$','%')) else arg for arg in operands]
        state[dest]=value(opcode,values)
    return state['$w0']


def prove(directory):
    mir=(directory/'before.mir').read_text()
    original=read_leaf(mir)[2]
    lines=(directory/'chosen.mir').read_text().split('body:')[1].splitlines()
    emitted=[]
    for line in lines:
        if ' = ' not in line:
            continue
        m=re.fullmatch(r'    (\$w\d+) = (\w+) (.+)',line)
        demand(m,'unknown physical operation')
        emitted.append((m[1],m[2],m[3].split(', ')))
    demand(len(emitted)==len(original),'operation count')
    inputs={f'$w{i}':z3.BitVec(f'in{i}',32) for i in range(8)}
    inputs['$wzr']=z3.BitVecVal(0,32)
    left=symbolic(inputs,((o.result,o.opcode,o.sources) for o in original))
    right=symbolic(inputs,emitted)
    solver=z3.Solver()
    solver.set(timeout=30000)
    solver.add(left!=right)
    equality=solver.check()
    demand(equality==z3.unsat,'equivalence not proved: '+str(equality))
    negative=z3.Solver()
    negative.add(left!=right+1)
    demand(negative.check()==z3.sat,'negative control did not fail')
    nodes=graph_of(original)
    start=[z3.Int('i'+str(i)) for i in range(len(nodes))]
    end=[s+(3 if nodes[i]['kind']=='multiply' else 1) for i,s in enumerate(start)]
    target=json.loads((directory/'plan.json').read_text())['chosen']['finish']
    trial=z3.Solver()
    trial.set(timeout=30000)
    for i,n in enumerate(nodes):
        trial.add(start[i]>=0)
        for j in n['deps']:
            trial.add(start[i]>=end[j])
    for tick in range(target):
        trial.add(z3.Sum([z3.If(s==tick,1,0) for s in start])<=CONTRACTS['arm64'].issue)
        busy=[z3.If(start[i]==tick,1,0) for i,n in enumerate(nodes) if n['kind']=='multiply']
        if busy:
            trial.add(z3.Sum(busy)<=1)
    trial.push()
    trial.add(*(s<target for s in end))
    shorter=trial.check()
    trial.pop()
    plan=json.loads((directory/'plan.json').read_text())['chosen']
    for i,t in enumerate(plan['issue']):
        trial.add(start[i]==t, end[i]<=target)
    demand(trial.check()==z3.sat,'candidate invalid')
    return dict(z3=z3.get_version_string(),different_output=str(equality),changed_output_control="sat",
                candidate_slots=target,shorter_schedule_without_register_bound=str(shorter),
                admitted_ops=len(nodes))


if __name__=='__main__':
    print(json.dumps(prove(Path(sys.argv[1]))))
