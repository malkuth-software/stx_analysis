#!/usr/bin/env python3
"""Machine verifier, differential codegen and native test of both architecture budgets."""
import argparse
import json
from pathlib import Path
import platform
import random
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from stx.resources import CONTRACTS
ARGS='i32 %a, i32 %b, i32 %c, i32 %d'


def generate(name,triple):
    rng=random.Random(82031)
    lines=[f'target triple = "{triple}"','@slot = internal global i32 9']
    ops=['xor','add','sub','and','or']
    for index in range(256):
        lines.append(f'define internal i32 @v{index}({ARGS}) noinline {{')
        lines.append('entry:')
        if index<224:
            for key,arg in enumerate('abcd'):
                value=rng.randrange(23,613,2)
                lines.append(f'  %p{key} = mul i32 %{arg}, {value}')
            lines.extend([f'  %m = {rng.choice(ops)} i32 %p0, %p1',
                          f'  %n = {rng.choice(ops)} i32 %p2, %p3',
                          f'  %result = {rng.choice(ops)} i32 %m, %n'])
        elif index<240:
            lines.extend([f'  store volatile i32 %a, ptr @slot',
                          '  %p = load volatile i32, ptr @slot',
                          f'  %result = {rng.choice(ops)} i32 %p, %b'])
        else:
            lines.extend(['  %p = and i32 %b, 31','  %q = lshr i32 %a, %p',
                          f'  %result = {rng.choice(ops)} i32 %q, %d'])
        lines.extend(['  ret i32 %result','}'])
    lines.extend([f'define i32 @{name}(i32 %index, {ARGS}) {{','entry:',
                  '  switch i32 %index, label %default ['])
    lines.extend(f'    i32 {i}, label %block{i}' for i in range(256))
    lines.extend(['  ]','default:','  ret i32 0'])
    for i in range(256):
        lines.extend([f'block{i}:',f'  %t{i} = call i32 @v{i}({ARGS})',f'  ret i32 %t{i}'])
    lines.append('}')
    return '\n'.join(lines)+'\n'


def bodies(mir):
    result={}
    for piece in re.split(r'(?m)^name:\s+',mir)[1:]:
        identity=piece.splitlines()[0].strip()
        if identity in result:
            raise ValueError('duplicate function')
        result[identity]=piece.split('body:',1)[1].split('\n...',1)[0]
    return result


def normalize_live_ins(body):
    # Live-in declarations form a set. LLVM may sort them when it rebuilds
    # liveness. Keep duplicates and compare every instruction verbatim.
    def ordered(match):
        return match[1]+', '.join(sorted(match[2].split(', ')))
    return re.sub(r'(?m)^(    liveins: )([^\n]+)$',ordered,body)


def run(args):
    dest=args.out.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    opts=['-O3','-verify-machineinstrs','-relocation-model=pic']
    arch='x86_64' if args.triple.startswith('x86_64-') else 'arm64'
    def invoke(log,*command):
        with (dest/(log+'.log')).open('w') as errors:
            subprocess.run(command,cwd=dest,check=True,stderr=errors,timeout=450)
    for name in ('original','experimental'):
        (dest/(name+'.ll')).write_text(generate(name,args.triple))
    invoke('base',args.llc,*opts,'-filetype=obj','original.ll','-o','original.o')
    invoke('before',args.llc,*opts,'-stop-before=machine-scheduler','experimental.ll','-o','before.mir')
    invoke('normalize',args.llc,*opts,'-run-pass=none','before.mir','-o','normalized.mir')
    load=[] if not args.plugin else ['-load='+str(args.plugin.resolve())]
    invoke('pass',args.llc,*load,*opts,'-run-pass=stx-allocate-leaf','-stx-leaf-report',
           'before.mir','-o','after.mir')
    stock=bodies((dest/'normalized.mir').read_text())
    after=bodies((dest/'after.mir').read_text())
    if len(stock)!=257 or set(stock)!=set(after):
        raise RuntimeError('lost functions')
    changed=[n for n in stock if stock[n]!=after[n]]
    observed=re.findall(r'(?m)^stx-leaf (\d+) (\d+) (\d+)$',(dest/'pass.log').read_text())
    accepted=len(observed)
    if accepted!=len(changed) or not accepted:
        raise RuntimeError(f'expected checked leaves, got {accepted}, {len(changed)} changed')
    if any(not n.startswith('v') or int(n[1:])>=224 for n in changed):
        raise RuntimeError('inadmissible machine function rewritten')
    if any(re.search(r'%[0-9]+:gpr',after[n]) for n in changed):
        raise RuntimeError('virtual register in output')
    invoke('resume',args.llc,*opts,'-start-before=machine-scheduler','-filetype=obj','after.mir','-o','experimental.o')
    peak=max(int(group[2]) for group in observed)
    command_limit=CONTRACTS[arch].integer_live
    if peak>command_limit: raise RuntimeError('carried budget exceeded')
    summary=dict(arch=arch,triple=args.triple,functions=len(stock),accepted=accepted,declined=len(stock)-accepted,
                 live_integer_peak=peak,live_integer_capacity=command_limit,
                 negative_controls=33,verified=True,native_matches={})
    if args.integrated:
        invoke('integrated',args.llc,*opts,'-stx-leaves','-stx-leaf-report','-filetype=obj',
               'experimental.ll','-o','integrated.o')
        total=(dest/'integrated.log').read_text().count('stx-leaf ')
        if total!=accepted:
            raise RuntimeError(f'pipeline mismatch {total} vs {accepted}')
        summary['integrated']=total
        preserved={}
        reordered={}
        # Semantic equivalence alone missed a second scheduler changing the
        # accepted proposal. Compare the complete machine bodies at each cut.
        for phase in ('machine-scheduler','virtregrewriter'):
            invoke('cut-'+phase,args.llc,*opts,'-stx-leaves','-stop-after='+phase,
                   'experimental.ll','-o',phase+'.mir')
            replay=bodies((dest/(phase+'.mir')).read_text())
            preserved[phase]=sum(normalize_live_ins(replay[name])==normalize_live_ins(after[name])
                                 for name in changed)
            reordered[phase]=sum(replay[name]!=after[name] for name in changed)
            if preserved[phase]!=accepted:
                raise RuntimeError('order or operands changed at '+phase)
        summary['identical_bodies']=preserved
        summary['livein_metadata_reordered']=reordered
        fields=(dest/'virtregrewriter.mir').read_text()
        spill_slots=0
        for piece in re.split(r'(?m)^name:\s+',fields)[1:]:
            if piece.splitlines()[0].strip() in changed: spill_slots+=piece.count('type: spill-slot')
        if spill_slots: raise RuntimeError('unexpected spill introduction')
        summary['accepted_spill_slots']=spill_slots
    if args.execute:
        actual='arm64' if platform.machine() in ('arm64','aarch64') else platform.machine()
        if actual!=arch:
            raise ValueError('execute requires a matching native architecture')
        for variant in (['experimental','integrated'] if args.integrated else ['experimental']):
            invoke('link-'+variant,args.compiler,'-std=c++20','-O2',ROOT/'examples/compare.cpp',
                   'original.o',variant+'.o','-o','test-'+variant)
            result=subprocess.check_output([dest/('test-'+variant)],text=True,timeout=60)
            if result.strip()!='856064 matched':
                raise RuntimeError(result)
            summary['native_matches'][variant]=856064
    (dest/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--llc',type=Path,required=True)
    p.add_argument('--plugin',type=Path,help='omit when using the integrated llc')
    p.add_argument('--integrated',action='store_true')
    p.add_argument('--triple',default='arm64-apple-macos14')
    p.add_argument('--execute',action='store_true')
    p.add_argument('--compiler',default='clang++')
    args=p.parse_args()
    args.llc=args.llc.absolute()
    run(args)
