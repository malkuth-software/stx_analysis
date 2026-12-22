#!/usr/bin/env python3
"""Build an offline instruction ticker, dependency view and complete static branch graph."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import tempfile
from dna import render,tool
from stx.branches import blocks,layers,occurrences,project,scenarios
from stx.graph import functions


def inspect(args,name,directory,file):
    path=directory/file
    with path.open('wb') as stream:
        subprocess.run([tool('stx-extract',args),args.module,'--inspect',name],
                       stdout=stream,check=True,timeout=180)
    with path.open('rb') as stream:
        fn,=functions(stream)
    if fn['function']!=name: raise ValueError('unmatched symbol')
    cfg=blocks(fn)
    return dict(code=project(fn),blocks=cfg,layout=layers(cfg),name=name)


def export(args,paths,directory):
    flow=directory/'scenarios.flow'
    names=directory/'scenarios.map'
    command=[tool('stx-flow',args),args.module,'--routes',args.function,args.caller or '-']
    command.extend(','.join(map(str,route)) for route in paths)
    with flow.open('wb') as stream,names.open('wb') as messages:
        result=subprocess.run(command,stdout=stream,stderr=messages,timeout=240)
    if result.returncode:
        with names.open('rb') as data:
            data.seek(max(0,names.stat().st_size-512))
            raise ValueError('invalid graph scenario '+data.read().decode(errors='replace'))
    with names.open('rb') as f:
        records=[]
        for line in f:
            row=json.loads(line)
            if row['id']!=len(records): raise ValueError('bad map identity')
            if row['function'] not in (args.function,args.caller):
                row.pop('events',None)
            records.append(row)
    by_id={}
    child=None
    visits={}
    with flow.open() as f:
        body=-1
        for line in f:
            if line.startswith('body '):
                body+=1
                if records[body]['function']==args.function:
                    child=body
                    by_id[tuple(records[body]['path'])]=child
                elif records[body]['function']==args.caller:
                    if child is None or body!=child+1: raise ValueError('unexpected parent')
                    visits[child]=[]
                site=0
            elif body>=0 and not line.startswith('end'):
                fields=line.split()
                if len(fields)>=4 and fields[3]=='@'+str(child) and records[body]['function']==args.caller:
                    visits[child].append(site)
                site+=1
    if len(by_id)!=len(paths): raise ValueError('missing scenario')
    return flow,records,by_id,visits


def encode(engine,flow,arch,directory,targets):
    book=directory/(arch+'.dna')
    subprocess.run([engine,'encode',arch,flow,book],stdout=subprocess.DEVNULL,check=True,timeout=240)
    prices=directory/(arch+'.prices')
    with prices.open('wb') as f:
        subprocess.run([engine,'inspect',book],stdout=f,check=True,timeout=180)
    with prices.open() as f:
        summaries={v['id']:v for v in map(json.loads,f) if v['id'] in targets}
    ticker=directory/(arch+'.csv')
    with ticker.open('wb') as f:
        subprocess.run([engine,'ticker',book,'all'],stdout=f,check=True,timeout=240)
    arrays={body:[] for body in targets}
    with ticker.open() as f:
        data=csv.DictReader(f)
        for v in data:
            body=int(v['body'])
            if body not in targets: continue
            if len(arrays[body])!=int(v['site']): raise ValueError('ticker order')
            record=[]
            for field in FIELDS:
                cell=v[field]
                if field in ('kind','wait_source'): record.append(cell)
                elif not cell: record.append(None)
                elif abs(int(cell))>=2**53: raise ValueError('model cost exceeds exact display range')
                else: record.append(int(cell))
            arrays[body].append(record)
    for body in targets:
        if len(arrays[body])!=summaries[body]['sites']: raise ValueError('missing ticker events')
    return {body:dict(summary=summaries[body],rows=arrays[body]) for body in targets}


FIELDS='kind start finish completion charge wait wait_source balance remaining other_path live_integer live_vector unresolved operand_source hidden_extra recoverable'.split()


def links(view,route,record):
    positions=occurrences(view['blocks'],view['code'],route)
    for node,event in zip(positions,record['events'],strict=True):
        if view['code'][node['static']]['op']!=event[1]: raise ValueError('cross-module opcode mismatch')
    return positions


def collect(args,directory):
    fn=inspect(args,args.function,directory,'child.json')
    caller=inspect(args,args.caller,directory,'parent.json') if args.caller else None
    paths=scenarios(fn['blocks'],args.path)
    if caller and len(caller['blocks'])!=1: raise ValueError('parent must be straight-line')
    flow,records,by_id,visits=export(args,paths,directory)
    targets=set(by_id.values())
    if caller:
        for body in by_id.values():
            if not visits.get(body): raise ValueError('parent has no bound direct call')
            targets.add(body+1)
        caller['positions']=links(caller,[0],records[by_id[tuple(paths[0])]+1])
        caller['title']=args.caller_name or args.caller
    engine=tool('stx-priroda',args)
    architectures=['arm64','x86_64'] if args.arch=='both' else [args.arch]
    models={arch:encode(engine,flow,arch,directory,targets) for arch in architectures}
    cases=[]
    covered=set()
    for index,route in enumerate(paths):
        body=by_id[tuple(route)]
        row=dict(path=route,explicit=index<len(args.path),positions=links(fn,route,records[body]),
                 models={arch:result[body] for arch,result in models.items()})
        if caller:
            row.update(calls=visits[body],parents={arch:result[body+1] for arch,result in models.items()})
        cases.append(row)
        for step in zip(route,route[1:]): covered.add(step)
    if not 0<=args.site<len(cases[0]['positions']): raise ValueError('bad initial site')
    fn.update(title=args.title or args.function,caller=caller,scenarios=cases,fields=FIELDS,
              initial=args.site,architectures=architectures,assumption=args.assumption,format='stx.explorer.1')
    for edge in fn['layout']['edges']:
        edge['covered']=(edge['a'],edge['b']) in covered
    return fn


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('module',type=Path)
    p.add_argument('function',help='exact LLVM symbol')
    p.add_argument('--caller',help='optional enclosing straight-line symbol')
    p.add_argument('--path',action='append',default=[],help='explicit block ordinals, e.g. 0,1,1,2')
    p.add_argument('--arch',choices=('both','arm64','x86_64'),default='both')
    p.add_argument('--title')
    p.add_argument('--caller-name')
    p.add_argument('--assumption',default='',help='scope of the initial scenario')
    p.add_argument('--site',type=int,default=0)
    p.add_argument('--out',type=Path,required=True)
    for binary in ('stx-flow','stx-extract','stx-priroda'): p.add_argument('--'+binary,type=Path)
    args=p.parse_args()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            data=collect(args,Path(tmp))
            render('explorer',data,args.out)
    except (ValueError,IndexError,KeyError,OSError,subprocess.SubprocessError) as error:
        p.error(str(error))
    edges=data['layout']['edges']
    print(json.dumps(dict(written=str(args.out),blocks=len(data['blocks']),instructions=len(data['code']),
                          edges=len(edges),covered=sum(e['covered'] for e in edges),
                          scenarios=len(data['scenarios']),architectures=data['architectures'])))


if __name__=='__main__':
    main()
