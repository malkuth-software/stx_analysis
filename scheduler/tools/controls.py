"""Check a vector loop, the original shuffleboard case and instruction semantics."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
from corpus import digest,env
from compare import check,inspect

ROOT=Path(__file__).resolve().parents[1]
TARGETS={'arm64':['-arch','arm64'],'x86_64':['-arch','x86_64'],
         'linux':['--target=x86_64-unknown-linux-gnu']}


def listing(path):
    text=subprocess.check_output(['llvm-objdump','-d','--no-show-raw-insn',path],text=True)
    return [m[1] for line in text.splitlines() if (m:=re.match(r'^\s*[0-9a-f]+:\s+(.+)$',line))]


def simd(path,arch):
    text=subprocess.check_output(['llvm-objdump','-d','--no-show-raw-insn',path],text=True)
    body=re.split(r'<_?vector_mix>:',text)[-1].split('\n\n')[0]
    check(body!=text,'missing vector function')
    if arch=='arm64':
        ops=re.findall(r'\b(add|eor|shl)(?:\.(?:4s|16b)\s+v\d+|\s+v\d+\.(?:4s|16b))',body)
    else:
        ops=re.findall(r'\b(v?paddd|v?pxor|v?pslld)\b',body)
    check(ops,'no packed operations')
    return dict(Counter(ops))


def compile_objects(args):
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    source=args.core/'paper/artifact'
    report={}
    for arch,flags in TARGETS.items():
        unit={}
        for name,path in [('kernels',ROOT/'tests/kernels.cpp'),('shuffle',source/'kernel.cpp')]:
            logs={}
            hashes={}
            files={}
            for mode in ('stock','observe','audit','live'):
                c=args.build/'bin/clang-23' if mode=='stock' else args.probe
                obj=out/(arch+'-'+name+'-'+mode+'.o')
                cmd=[c,*flags,'-std=c++20','-nostdinc++','-ffreestanding','-O3',
                     '-resource-dir',args.build/'lib/clang/23','-mllvm','-verify-machineinstrs',
                     '-c',path,'-o',obj]
                p=subprocess.run(cmd,env=env(mode),capture_output=True,timeout=120)
                check(p.returncode==0,p.stderr[-900:])
                logs[mode]=p.stderr
                files[mode]=obj
                hashes[mode]=digest(obj)
            check(not logs['stock'] and not logs['live'],'unexpected diagnostic')
            check(hashes['stock']==hashes['observe'] and hashes['live']==hashes['audit'],'logging changed code')
            pair=inspect(logs['observe'],logs['audit'],arch)
            data=dict(counts=pair,changed=hashes['stock']!=hashes['live'])
            if name=='kernels':
                data['simd']={m:simd(files[m],arch) for m in ('stock','live')}
            else:
                data['code']={m:listing(files[m]) for m in ('stock','live')}
            unit[name]=data
        report[arch]=unit
        print(arch,unit['kernels']['simd'],unit['shuffle']['counts'],flush=True)
    (out/'controls.json').write_text(json.dumps(report,indent=2)+'\n')


def execute(args):
    results={}
    for mode in ('stock','live'):
        program=(args.out/(args.arch+'-'+mode)).resolve()
        objects=[args.out/(args.arch+'-'+name+'-'+mode+'.o') for name in ('kernels','shuffle')]
        cmd=['clang++','-std=c++20','-O2','-I',args.core/'paper/artifact',ROOT/'tests/native.cpp',
             *objects,'-o',program]
        subprocess.run(cmd,check=True,timeout=120)
        result=json.loads(subprocess.check_output([program],timeout=120))
        check(result['passed']==result['cases']==1032768,'native result')
        results[mode]=result
    check(results['stock']==results['live'],'native difference')
    data=dict(arch=args.arch,results=results,vector_lengths=258)
    (args.out/('native-'+args.arch+'.json')).write_text(json.dumps(data,indent=2)+'\n')
    print(data)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    actions=p.add_subparsers(required=True)
    build=actions.add_parser('build')
    for name in ('build','probe','core','out'): build.add_argument(name,type=Path)
    build.set_defaults(run=compile_objects)
    native=actions.add_parser('native')
    native.add_argument('arch',choices=('linux','arm64'))
    native.add_argument('core',type=Path)
    native.add_argument('out',type=Path)
    native.set_defaults(run=execute)
    options=p.parse_args()
    options.run(options)
