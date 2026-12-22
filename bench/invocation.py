#!/usr/bin/env python3
"""Use a specific Clang source path, then independently rebuild each charge change."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


CHILD='_ZN5clang9ASTWriter17AddSourceLocationENS_14SourceLocationERN4llvm15SmallVectorImplIyEE'
PARENT='_ZN5clang9ASTWriter14AddSourceRangeENS_11SourceRangeERN4llvm15SmallVectorImplIyEE'
ROUTE='0,10,18,20,22,23'
INSPECT=[sys.executable,'-B',Path(__file__).resolve().parents[1]/'tools/stx-analysis','dna']


def command(*args):
    response=subprocess.check_output(args,text=True,timeout=240)
    return json.loads(response)


def lookup(folder,symbol):
    rows=command(*INSPECT,'find',folder,symbol)
    row,=[r for r in rows if r['function']==symbol]
    if not row['closed']: raise ValueError('missing complete path')
    return row['id']


def check(module,arch,temporary):
    folder=temporary/arch
    command(*INSPECT,'encode',module,folder,'--arch',arch,'--path',CHILD,ROUTE,'--contract',CHILD,'805')
    child=lookup(folder,CHILD)
    root=lookup(folder,PARENT)
    prices=command(*INSPECT,'sensitivity',folder,str(child),'--root',str(root))
    if len(prices['independent_changes'])!=7 or prices['unknown_calls']:
        raise ValueError('this case requires the described seven-load path with known callees')
    # Only this cold reference rebuild replays the whole translation unit.
    # Record the actual child site, and never sum independent changes.
    source=(folder/'module.flow').read_bytes()
    chunks=source.split(b'\nbody ')
    lines=chunks[child+1].splitlines(keepends=True)
    for proposal in prices['independent_changes']:
        site=proposal['site']
        fields=lines[site+1].split()
        if fields[0]!=b'load' or int(fields[2])!=proposal['old']:
            raise ValueError('wrong site or charge')
        fields[2]=str(proposal['new']).encode()
        updated=lines.copy()
        updated[site+1]=b' '.join(fields)+b'\n'
        chunks[child+1]=b''.join(updated)
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            base=Path(scratch)
            revision=base/'new.flow'
            book=base/'new.dna'
            revision.write_bytes(b'\nbody '.join(chunks))
            command('stx-priroda','encode',arch,revision,book)
            comparison=command('stx-priroda','query',book,str(root),'summary',str(root))
            isolated=command('stx-priroda','revise',folder/'module.dna',str(root),str(child),book,str(child))
            if comparison['finish']!=proposal['root_after'] or isolated.get('after')!=comparison['finish']:
                raise ValueError('full replay or direct body substitution disagreed')
            if proposal['visits']!=2 or isolated['visits']!=2:
                raise ValueError('unexpected parent multiplicity')
            proposal['rebuilt']=comparison['finish']
            proposal['substitution']=isolated['after']
    return prices


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('module',type=Path,help='Clang 23.1.7 ASTWriter.cpp bitcode with the documented shape')
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if not all(shutil.which(tool) for tool in ('stx-flow','stx-priroda')):
        parser.error('put both executables on PATH')
    with tempfile.TemporaryDirectory() as tmp:
        results=[check(args.module,arch,Path(tmp)) for arch in ('arm64','x86_64')]
    with args.output.open('x') as output:
        json.dump(dict(input='Clang 23.1.7 ASTWriter.cpp',caller=PARENT,contracts=results),output,indent=2)
        output.write('\n')
    for row in results:
        print(row['architecture'],row['root_before'],[p['root_after'] for p in row['independent_changes']])


if __name__=='__main__':
    main()
