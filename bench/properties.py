#!/usr/bin/env python3
"""Build a read-only consumer with the flags of an existing trusted GUI.Forms Ninja build."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shlex
import statistics
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from scan_build import arguments


def stage_snapshot(rows,out):
    # No checkout paths are ever written. Refuse to transplant this
    # experiment across revisions without reviewing the changed methods.
    unit,=[row for row in rows if row['file'].endswith('/panel/property_list/property_list.cpp')
           and 'gui_forms_controls.dir/' in row.get('output','')]
    file=Path(unit['file'])
    data=file.read_bytes()
    if hashlib.sha256(data).hexdigest()!='fd662bfa5f00d0628be4d20f7d7decf18b3570f1df195a677cad3357123dea42':
        raise ValueError('this temporary comparison requires the measured PropertyList source')
    text=data.decode()
    states=text.split('AnatomyStateSet PropertyList::realized_item_anatomy_states(',1)[1]
    unchanged=states[states.index('    if (entry.group)'):states.index('    return states;')]
    insert=(ROOT/'bench/snapshot.inc').read_text().replace('// INSERT_UNCHANGED_STATE_LOGIC',unchanged)
    hook='PropertyList::realized_items() const {'
    if text.count(hook)!=1: raise ValueError('unexpected accessor')
    target=out/'private_property_list.cpp'
    target.write_text('#include "snapshot.hpp"\n'+text.replace(hook,hook+'\n'+insert))
    raw=unit.get('arguments') or shlex.split(unit['command'])
    flags=arguments(unit)
    flags.remove(unit['file'])
    obj=out/'variant.o'
    with (out/'variant.log').open('w') as log:
        subprocess.run([raw[0],*flags,'-iquote',file.parent,'-iquote',ROOT/'bench','-c',target,'-o',obj],
                       cwd=unit['directory'],stderr=log,check=True,timeout=240)
    return obj


def build(directory,out,snapshot,sanitize,driver='properties.cpp',overrides=()):
    rows=json.loads((directory/'compile_commands.json').read_bytes())
    unit,=[row for row in rows if row['file'].endswith('/tools/form_compiler/form_compiler.cpp')
           and 'gui_forms_form_compiler.dir/' in row.get('output','')]
    raw=unit.get('arguments') or shlex.split(unit['command'])
    flags=arguments(unit)
    if sanitize:
        if '-fsanitize=address,undefined' not in flags or '-fno-sanitize=function' not in flags:
            raise ValueError('use the full macOS sanitizer build, never a mixed instrumented/release archive')
    overlay=stage_snapshot(rows,out) if snapshot else None
    flags.remove(unit['file'])
    if snapshot: flags.append('-DSTX_COMPARE_ITEMS=1')
    obj=out/'consumer.o'
    with (out/'compile.log').open('w') as log:
        subprocess.run([raw[0],*flags,'-c',ROOT/'bench'/driver,'-o',obj],
                       cwd=unit['directory'],stderr=log,check=True,timeout=240)
    lines=subprocess.check_output(['ninja','-t','commands','gui_forms_form_compiler'],cwd=directory,text=True)
    args=shlex.split(lines.splitlines()[-1])
    if args[:2]!=[':','&&'] or args[-2:]!=['&&',':'] or args.count('-o')!=1:
        raise ValueError('unsupported Ninja link rule')
    args=args[2:-2]
    if sanitize and '-fsanitize=address,undefined' not in args:
        raise ValueError('missing sanitizer link flags')
    dest=args.index('-o')
    if args[dest+1]!='gui_forms_form_compiler':
        raise ValueError('wrong target')
    args[dest+1]=str(out/'measure')
    replaced=[arg for arg in args if arg.startswith('CMakeFiles/gui_forms_form_compiler.dir/') and arg.endswith('.o')]
    if not replaced:
        raise ValueError('no replaceable inputs')
    args.insert(args.index(replaced[0]),str(obj))
    for path in overrides:
        args.insert(args.index(replaced[0]),str(path))
    if overlay: args.insert(args.index(replaced[0]),str(overlay))
    cmd=[arg for arg in args if arg not in replaced]
    with (out/'link.log').open('w') as log:
        subprocess.run(cmd,cwd=directory,stderr=log,check=True,timeout=240)


def measure(out):
    with (out/'results.csv').open('w') as dest:
        subprocess.run([out/'measure'],stdout=dest,cwd=out,timeout=120,check=True)
    samples={}
    with (out/'results.csv').open() as f:
        for row in csv.DictReader(f):
            key=tuple(row[k] for k in ['groups','rows_per_group','nested','state','items'])
            samples.setdefault(key,[]).append((int(row['indexed_ns']),int(row['batch_ns'])))
    if len(samples)!=13 or any(len(rows)!=12 for rows in samples.values()):
        raise ValueError('unexpected result count')
    summaries=[]
    for meta,rows in samples.items():
        summaries.append(dict(groups=int(meta[0]),rows_per_group=int(meta[1]),nested=bool(int(meta[2])),
                              state=meta[3],items=int(meta[4]),rounds=len(rows),
                              indexed_ns=statistics.median(a for a,b in rows),
                              batch_ns=statistics.median(b for a,b in rows),
                              max_indexed_ns=max(a for a,b in rows)))
    (out/'summary.json').write_text(json.dumps(summaries,indent=2)+'\n')
    for row in summaries:
        if row['state']=='expanded': print(row)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--snapshot',action='store_true')
    p.add_argument('--sanitize',action='store_true',help='require the fully sanitized macOS build')
    args=p.parse_args()
    args.out=args.out.resolve()
    args.out.mkdir(exist_ok=False,parents=True)
    build(args.build.resolve(),args.out,args.snapshot,args.sanitize)
    measure(args.out)
