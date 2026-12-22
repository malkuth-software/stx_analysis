#!/usr/bin/env python3
"""Replay a restricted set of upstream diagnostic checks with the stock and candidate front ends.

Only a direct clang -cc1 invocation is constructed. No shell or upstream test
commands are run. Unsupported RUN recipes are counted and left to llvm-lit.
"""
from collections import Counter
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

OPTION=re.compile(r'-(std=(gnu|c)\+\+[0-9a-z]+|verify(=[A-Za-z0-9_,-]+)?|fsyntax-only|'
                  r'W[0-9a-zA-Z_+=-]+|pedantic(-errors)?|D[0-9a-zA-Z_=]+|'
                  r'f(no-)?(exceptions|cxx-exceptions|delayed-template-parsing)|'
                  r'ferror-limit=[0-9]+|fcxx-exceptions)$')
SLOT=re.compile(r'stx-slot ([01]) ([01])$')


def match(line):
    m=re.fullmatch(r'\s*//\s*RUN:\s*(.+)',line)
    if not m: return None
    try: tokens=shlex.split(m[1])
    except ValueError: return False
    if not tokens or tokens[0]!='%clang_cc1' or tokens.count('%s')!=1:
        return False
    flags=tokens[1:]
    if not any(f=='-verify' or f.startswith('-verify=') for f in flags): return False
    clean=[]
    commands=iter(flags)
    for flag in commands:
        if flag=='-x':
            if next(commands,None)!='c++': return False
            clean.extend(['-x','c++'])
        elif flag=='%s' or OPTION.fullmatch(flag):
            clean.append(flag)
        else:
            return False
    return clean


def corpus(suite):
    candidates=set()
    for pattern in ('CXX/temp/temp.constr/**/*.cpp','CXX/expr/expr.prim/expr.prim.req/**/*.cpp',
                    'SemaTemplate/*concept*.cpp','SemaTemplate/*constraint*.cpp','SemaCXX/*concept*.cpp',
                    'SemaCXX/*constraint*.cpp','CXX/temp/temp.param/*.cpp'):
        candidates.update(suite.glob(pattern))
    return sorted(candidates)


def harness(suite,a,b,out,lit):
    inputs=corpus(suite)
    if not inputs: raise ValueError('no tests')
    env=os.environ.copy()
    env['CLANG_LIT_SKIP_CLANG_REPL_CHECKS']='1'
    out.mkdir(exist_ok=False,parents=True)
    report={}
    for name,compiler in [('stock',a),('trial',b)]:
        script=out/('cc1-'+name)
        calls=out/('calls-'+name)
        calls.write_text('')
        driver=shlex.quote(str(compiler))
        options='-mllvm -stx-reuse-constraint-slot ' if name=='trial' else ''
        script.write_text('#!/bin/sh\nif test "$1" = "-cc1"; then\n shift\n echo used >>'+
                          shlex.quote(str(calls))+'\n exec '+driver+' -cc1 '+options+
                          '"$@"\nfi\nexec '+driver+' "$@"\n')
        script.chmod(0o700)
        env['CLANG']=str(script)
        dest=out/(name+'.json')
        with (out/(name+'.log')).open('w') as log:
            subprocess.run(['python3','-B',lit,'-j1','--no-progress-bar','-o',dest,*inputs],
                           stdout=log,stderr=subprocess.STDOUT,timeout=600,env=env,check=True)
        cases=json.loads(dest.read_bytes())['tests']
        report[name]=dict(outcomes=Counter(c['code'] for c in cases),
                          invocations=len(calls.read_text().splitlines()))
        if len(inputs)!=report[name]['outcomes']['PASS'] or not report[name]['invocations']:
            raise ValueError('lit did not exercise all selected cases')
    (out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)


def verify(suite,a,b,out):
    candidates=corpus(suite)
    errors=[]
    stats=Counter()
    out.mkdir(exist_ok=False,parents=True)
    for file in sorted(candidates):
        if file.is_symlink() or not file.resolve().is_relative_to(suite):
            raise ValueError('test outside suite')
        stats['files_scanned']+=1
        for i,line in enumerate(file.read_text(errors='replace').splitlines(),1):
            flags=match(line)
            if flags is None: continue
            if not flags:
                stats['skipped_recipes']+=1
                continue
            stats['checked']+=1
            cmd=[str(file) if c=='%s' else c for c in flags]
            outcomes=[]
            for mode,driver in [('stock',a),('trial',b)]:
                extra=['-mllvm','-stx-reuse-constraint-slot','-mllvm','-stx-count-constraint-slot'] if mode=='trial' else []
                result=subprocess.run([driver,'-cc1',*extra,*cmd],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                      cwd=out,timeout=60,text=True,errors='replace')
                lines=[]
                for item in result.stdout.splitlines():
                    found=SLOT.fullmatch(item)
                    if found and mode=='trial':
                        same,stable=map(int,found.groups())
                        stats['observations']+=1
                        stats['same_key']+=same
                        stats['no_intervening_inserts']+=same*stable
                        stats['refreshed_lookup']+=same*(1-stable)
                    else: lines.append(item)
                outcomes.append((result.returncode,lines))
                if result.returncode==0: stats[mode+'_passed']+=1
            if outcomes[0]!=outcomes[1] or outcomes[0][0]:
                key=str(stats['checked'])
                errors.append(dict(file=str(file.relative_to(suite)),line=i,log=key,
                                   statuses=[x[0] for x in outcomes],same=outcomes[0]==outcomes[1]))
                (out/(key+'.log')).write_text(json.dumps(outcomes,indent=2))
            if outcomes[0]!=outcomes[1]: stats['differences']+=1
    result=dict(format='stx.concepts.1',counts=stats,failures=errors)
    (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(dict(stats))
    if not stats['checked'] or not stats['observations'] or errors:
        raise SystemExit('missing coverage or failed upstream checks')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('suite',type=Path)
    p.add_argument('a',type=Path)
    p.add_argument('b',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--lit',type=Path,help='run all recipes through a trusted LLVM test harness')
    args=p.parse_args()
    inputs=(args.suite.resolve(),args.a.absolute(),args.b.absolute(),args.out.resolve())
    if args.lit: harness(*inputs,args.lit.absolute())
    else: verify(*inputs)
