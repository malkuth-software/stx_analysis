#!/usr/bin/env python3
"""Check the effect of changing only the downstream read of the same two multiplications."""
from collections import Counter
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'research')]
from stx.context import context,evaluate
from stx.graph import functions,region,replay
from stx.placement import place


def measure(folder,build):
    out=folder.resolve()
    out.mkdir(parents=True,exist_ok=False)
    compiler=os.getenv('CXX','clang++')
    export=build.resolve()/'stx-extract'
    def run(*cmd):
        subprocess.run(cmd,cwd=out,check=True,timeout=120)
    # Promote stack locals only. LLVM can already sink the second product
    # at -O3. This isolates what information a local scheduler would lack
    # before other passes have had a chance to make that decision for it.
    run(compiler,'-std=c++20','-O1','-gline-tables-only','-Xclang','-disable-llvm-passes',
        '-emit-llvm','-c',ROOT/'examples/decision.cpp','-o','start.bc')
    run('opt','-passes=mem2reg','start.bc','-o','code.bc')
    run(compiler,'-std=c++20','-O2','-c',ROOT/'examples/decision_check.cpp','-o','check.o')
    summary={}
    shapes=[]
    for name in ('left_gate','right_gate'):
        with (out/(name+'.jsonl')).open('wb') as f:
            subprocess.run([export,'code.bc',name,name+'.bc'],cwd=out,stdout=f,check=True)
        run('llc','-O2','-filetype=obj',name+'.bc','-o',name+'.o')
        run(compiler,'check.o',name+'.o',build.resolve()/'libstx-record.a',
            *os.getenv('STX_LINK_FLAGS','').split(),'-o',name)
        with (out/(name+'.events')).open('wb') as sink:
            result=subprocess.run([out/name],stderr=sink,stdout=subprocess.PIPE,text=True,cwd=out,check=True,timeout=30)
        with (out/(name+'.jsonl')).open('rb') as f: fn,=functions(f)
        with (out/(name+'.events')).open() as f: observations=list(replay(fn,f))
        graph=region(fn,observations,True)
        local=[n['op'] for n in graph['nodes'][:2]]
        if local!=['mul','mul']: raise ValueError("unexpected LLVM pass output")
        facts=context(graph,0,2)
        shape=[(r['op'],r['cost'],r['ready'],r['deps']) for r in facts['rows']]
        shapes.append(shape)
        decisions={arch:place(facts,arch,engine=build.resolve()/'stx-place') for arch in ('arm64','x86_64')}
        for arch,item in decisions.items():
            if item.get('order')!=place(facts,arch).get('order'):
                raise ValueError('bridge differs from the reference')
        decision=decisions['arm64']
        if decision['order']!=decisions['x86_64']['order']:
            raise ValueError('unexpected service discrepancy')
        reversed_starts=decision['local_starts'][::-1]
        alternative=evaluate(facts,reversed_starts)
        if alternative<=decision['finish']: raise ValueError('suffix did not distinguish the assignments')
        for item,payload in [('window',graph),('context',facts),('answer',decision)]:
            (out/(name+'-'+item+'.json')).write_text(json.dumps(payload,indent=2)+'\n')
        summary[name]=dict(local=shape,order=decision['order'],finish=decision['finish'],
                           pressure={arch:item['pressure'] for arch,item in decisions.items()},
                           other_finish=alternative,bound=decision['bound'],test=result.stdout.strip(),
                           consumers=[dict(address=row['next_address'],predicate=row['next_predicate'],
                                           tail=row['tail'],breakdown=row['outgoing']['units']) for row in facts['rows']])
    if shapes[0]!=shapes[1] or summary['left_gate']['order']!=[0,1] or summary['right_gate']['order']!=[1,0]:
        raise ValueError('the local inputs must coincide and the chosen first product must change')
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    for name,value in summary.items():
        print(name,value['order'],value['finish'],value['other_finish'],value['test'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    measure(args.folder,args.build)
