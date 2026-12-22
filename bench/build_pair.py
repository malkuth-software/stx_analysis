#!/usr/bin/env python3
"""Compare fresh Ninja target builds and selected one-object rebuilds.

Both build directories must be disposable and already configured. Nothing in
the source directory changes. Rebuilt objects are first retained in the output
folder. Do not use a build tree with shared output paths.
"""
from collections import Counter
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

TARGETS=('gui_forms_core','gui_forms_controls','gui_forms_audio')


def objects(folder):
    items={}
    for line in json.loads((folder/'compile_commands.json').read_bytes()):
        file=line['output']
        if not line['file'].endswith('.cpp') or not any(t+'.dir/' in file for t in TARGETS): continue
        path=(folder/file).resolve()
        if not path.is_relative_to(folder) or path.suffix!='.o':
            raise ValueError('unsafe output path')
        key=str(path.relative_to(folder))
        if key in items: raise ValueError('duplicate object name')
        items[key]=dict(prefix='-include-pch' in line['command'],path=path)
    return items


def hash_of(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def archive(path):
    # Unix ar member headers are 60 bytes. Only the 12-byte mtime field at
    # offset 16 is normalized. Keep names, symbol tables, modes and payloads.
    shape=hashlib.sha256()
    members=0
    with path.open('rb') as f:
        if f.read(8)!=b'!<arch>\n': raise ValueError('expected Unix ar')
        while header:=f.read(60):
            if len(header)!=60 or header[-2:]!=b'`\n':
                raise ValueError('invalid archive member')
            size=int(header[48:58])
            if size<0 or not header[16:28].strip().isdigit():
                raise ValueError('invalid size or member time')
            shape.update(header[:16]+b'0           '+header[28:])
            pending=size+(size%2)
            while pending:
                block=f.read(min(1<<20,pending))
                if not block: raise ValueError('truncated archive')
                shape.update(block)
                pending-=len(block)
            members+=1
    if not members: raise ValueError('empty archive')
    return dict(digest=shape.hexdigest(),members=members)


def build(directory,log,jobs):
    with log.open('w') as stream:
        start=time.monotonic_ns()
        subprocess.run(['ninja','-C',directory,'-j',str(jobs),*TARGETS],
                       stdout=stream,stderr=subprocess.STDOUT,check=True,timeout=7200)
        ns=time.monotonic_ns()-start
    return ns


def run(folders,out,jobs,order,repeats):
    inputs={v:objects(folder) for v,folder in folders.items()}
    if inputs['A'].keys()!=inputs['B'].keys() or not inputs['A']:
        raise ValueError('mismatched source populations')
    if any(r['prefix'] for r in inputs['A'].values()) or not any(r['prefix'] for r in inputs['B'].values()):
        raise ValueError('expected a non-PCH baseline and a PCH trial')
    if any(obj['path'].exists() for items in inputs.values() for obj in items.values()):
        raise ValueError('use two fresh build trees')
    if any((folder/'.ninja_log').exists() for folder in folders.values()):
        raise ValueError('use a fresh Ninja log for each side')
    out.mkdir(exist_ok=False,parents=True)
    rows={}
    snapshots={}
    for v in order:
        folder=folders[v]
        load=list(os.getloadavg())
        elapsed=build(folder,out/(v+'.log'),jobs)
        rows[v]=dict(ns=elapsed,workers=jobs,load_before=load,load_after=list(os.getloadavg()),
                     units=len(inputs[v]),prefix_units=sum(o['prefix'] for o in inputs[v].values()))
        shutil.copyfile(folder/'.ninja_log',out/(v+'.ninja_log'))
        with (out/(v+'.dot')).open('wb') as graph:
            subprocess.run(['ninja','-C',folder,'-t','graph',*TARGETS],stdout=graph,check=True)
        snapshots[v]={k:hash_of(item['path']) for k,item in inputs[v].items()}
        for name in TARGETS:
            archive='lib'+name+'.a'
            snapshots[v][archive]=hash_of(folder/archive)
        print(v,rows[v],flush=True)
    different=[k for k,digest in snapshots['A'].items() if digest!=snapshots['B'][k]]
    timestamps=[]
    for key in list(different):
        if key.endswith('.a') and archive(folders['A']/key)==archive(folders['B']/key):
            timestamps.append(key)
            different.remove(key)
    results=dict(format='stx.ninja-pair.1',order=order,targets=TARGETS,variants=rows,
                 saving_pct=round((1-rows['B']['ns']/rows['A']['ns'])*100,4),
                 differences=different,member_timestamp_only=timestamps,rebuilds=[])
    target=out/'summary.json'
    target.write_text(json.dumps(results,indent=2)+'\n')
    (out/'digests.json').write_text(json.dumps(snapshots,indent=2)+'\n')
    # Only exercise one-object rebuilds on identities established above.
    for key in repeats:
        matches=[k for k in inputs['B'] if k.endswith('/'+key+'.o')]
        if len(matches)!=1: raise ValueError('ambiguous or missing object '+key)
        item=matches[0]
        values={}
        for v in order:
            file=inputs[v][item]['path']
            saved=out/(v+'-'+key+'.o')
            if saved.exists(): raise ValueError('repeated output')
            file.rename(saved)
            elapsed=build(folders[v],out/(v+'-'+key+'.log'),jobs)
            if hash_of(file)!=snapshots[v][item]: raise ValueError('rebuild changed object')
            values[v]=elapsed
        results['rebuilds'].append(dict(unit=key,times_ns=values))
        target.write_text(json.dumps(results,indent=2)+'\n')
    print('differences',len(different),'wall saving',results['saving_pct'],flush=True)
    if different: raise SystemExit('inspect the different objects or archives')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('trial',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--order',choices=('AB','BA'),default='BA')
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--rebuild',action='append',default=[])
    args=p.parse_args()
    if not 1<=args.jobs<=12 or any('/' in key or '\\' in key for key in args.rebuild):
        p.error('invalid worker count or rebuild name')
    run(dict(A=args.base.resolve(),B=args.trial.resolve()),args.out.resolve(),args.jobs,args.order,args.rebuild)
