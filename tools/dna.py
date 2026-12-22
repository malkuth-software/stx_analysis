#!/usr/bin/env python3
"""Price existing LLVM work with the separately installed Priroda encoder."""
import argparse
import csv
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys


def tool(name,args):
    path=getattr(args,name.replace('-','_'),None)
    if path:
        return str(path.resolve())
    here=Path(__file__).resolve().parent
    if here.parent.name=='stx_analysis' and here.parent.parent.name=='share':
        installed=here.parents[2]/'bin'/name
        if installed.is_file():
            return str(installed)
    executable=shutil.which(name)
    if not executable:
        raise ValueError('missing '+name+' on PATH')
    return executable


def records(root):
    with (root/'locations.jsonl').open() as data:
        for line in data:
            yield json.loads(line)


def index_names(root,expected):
    if not 0<=expected<=262144: raise ValueError('inconsistent map extent')
    with (root/'locations.jsonl').open('rb') as names,(root/'offsets.bin').open('xb') as index:
        for number in range(expected):
            offset=names.tell()
            line=names.readline((64<<20)+1)
            if not line or len(line)>64<<20 or json.loads(line)['id']!=number:
                raise ValueError('invalid source map')
            index.write(struct.pack('<Q',offset))
        if names.read(1): raise ValueError('unexpected source map records')


def source(root,index):
    offsets=root/'offsets.bin'
    if offsets.exists():
        if not 0<=index<262144: raise ValueError('invalid body')
        with offsets.open('rb') as ids:
            ids.seek(index*8)
            data=ids.read(8)
        if len(data)!=8: raise ValueError('body missing from map')
        offset,=struct.unpack('<Q',data)
        with (root/'locations.jsonl').open('rb') as stream:
            if offset>=(root/'locations.jsonl').stat().st_size: raise ValueError('invalid map offset')
            stream.seek(offset)
            line=stream.readline((64<<20)+1)
        if len(line)>64<<20: raise ValueError('oversized map record')
        row=json.loads(line)
        if row['id']!=index: raise ValueError('stale map offset')
        return row
    for row in records(root):
        if row['id']==index: return row
    raise ValueError('body not in source map')


def assumptions(root):
    return json.loads((root/'manifest.json').read_text()).get('paths',[])


def encode(args):
    out=args.folder
    out.mkdir(parents=True,exist_ok=False)
    flow=out/'module.flow'
    command=[tool('stx-flow',args),args.bitcode,'--map']
    for symbol,route in args.path:
        command.extend(['--path',symbol,route])
    with flow.open('wb') as code,(out/'locations.jsonl').open('wb') as names:
        result=subprocess.run(command,stdout=code,stderr=names,timeout=240)
    if result.returncode:
        with (out/'locations.jsonl').open('rb') as messages:
            message=messages.read(2048).decode('utf8',errors='replace')
        raise ValueError('stx-flow failed, partial output in '+str(out)+'\n'+message)
    if args.contract:
        # A contract is an explicit user assertion about two function versions.
        # Never grant interchangeability on the basis of matching text alone.
        key,number=args.contract
        identity=int(number)
        if not 0<identity<2**63:
            raise ValueError("contract needs a positive, low-half identity")
        match=[v['id'] for v in records(out) if v['function']==key and v['closed']]
        if len(match)!=1: raise ValueError("expected one complete function or selected path")
        temporary=out/'explicit.flow'
        ordinal=-1
        with temporary.open('x') as dst,flow.open() as data:
            for line in data:
                if line.startswith('body '):
                    ordinal+=1
                    if ordinal==match[0]:
                        tokens=line.split()
                        tokens[2]=str(identity)
                        line=' '.join(tokens)+'\n'
                dst.write(line)
        temporary.replace(flow)
    response=subprocess.check_output([tool('stx-priroda',args),'encode',args.arch,flow,out/'module.dna'],
                                     text=True,timeout=240)
    result=json.loads(response)
    index_names(out,result['bodies'])
    result.update(arch=args.arch,contract=args.contract,paths=args.path)
    (out/'manifest.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def prices(args,root,requests):
    command=[tool('stx-priroda',args),'query',args.folder/'module.dna',str(root)]
    result=subprocess.run(command,text=True,input='\n'.join(requests)+'\n',capture_output=True,check=True,timeout=60)
    rows=[json.loads(line) for line in result.stdout.splitlines()]
    if len(requests)!=len(rows): raise ValueError('incomplete response')
    return rows


def evaluate(args):
    row=source(args.folder,args.body)
    root=args.root if args.root is not None else args.body
    report={k:v for k,v in row.items() if k!='events'}
    report['scope']='selected function path' if 'path' in row else (
                    'straight-line function' if row['closed'] else 'isolated basic block')
    report['paths']=assumptions(args.folder)
    report['root']=root
    report['semantic_permission']=False
    requests=['summary '+str(args.body)]
    if args.move:
        site,gap=args.move
        if not 0<=site<len(row['events']): raise ValueError('site outside source map')
        requests.extend([f'limits {args.body} {site}',f'move {args.body} {site} {gap}'])
        report['anchor']=row['events'][site]
        report['destination_gap']=gap
    elif args.retime:
        site,cost=args.retime
        if not 0<=site<len(row['events']): raise ValueError('site outside source map')
        requests.append(f'retime {args.body} {site} {cost}')
        report['changed']=row['events'][site]
    elif args.edge:
        a,b,lag=args.edge
        requests.append(f'edge {args.body} {a} {b} {lag}')
    values=prices(args,root,requests)
    report['current']=values[0]
    if args.move: report['limits']=values[1]
    if len(values)>1: report['price']=values[-1]
    return report


def trace_rows(args):
    row=source(args.folder,args.body)
    command=[tool('stx-priroda',args),'ticker',args.folder/'module.dna',str(args.body)]
    raw=subprocess.check_output(command,text=True,timeout=60)
    data=csv.DictReader(io.StringIO(raw))
    block=row['block']
    occurrence=0
    for item in data:
        site=int(item['site'])
        if 'path' in row:
            if occurrence+1<len(row['offsets']) and site==row['offsets'][occurrence+1]: occurrence+=1
            block=row['path'][occurrence]
        item.update(block=block,occurrence=occurrence)
        if site<len(row['events']):
            key,op,line,column,*extra=row['events'][site]
            if key!=site: raise ValueError('wrong event')
            item.update(opcode=op,line=line,column=column,target=extra[0] if extra else '',
                        file=extra[1] if len(extra)>=2 else '')
        else:
            item.update(opcode='live-out',line=0,column=0,target='',file='')
        yield item


def ticker(args):
    rows=iter(trace_rows(args))
    first=next(rows,None)
    if not first: return
    writer=csv.DictWriter(sys.stdout,fieldnames=list(first.keys()))
    writer.writeheader()
    writer.writerow(first)
    writer.writerows(rows)


def sensitivity(args):
    """Price each service change against the same root and unchanged graph."""
    if not 1<=args.ticks<=10**12: raise ValueError('invalid duration')
    description=source(args.folder,args.body)
    if description['sites']>100000: raise ValueError('select a path up to 100000 sites')
    root=args.root if args.root is not None else args.body
    targets=[row for row in trace_rows(args) if row['kind']==args.kind]
    requests=[f'summary {root}',f'summary {args.body}']
    for row in targets:
        requests.append('retime %d %s %d'%(args.body,row['site'],args.ticks))
    result=prices(args,root,requests)
    changes=[]
    for row,price in zip(targets,result[2:],strict=True):
        if price.get('status')!='priced':
            raise ValueError('body not reachable under this root or charge refused')
        count=price['visits']
        old=int(row['charge'])
        hidden=int(row['hidden_extra'])
        available=int(row['recoverable'])
        expected=count*max(-available,args.ticks-old-hidden)
        if expected!=price['delta']: raise ValueError('response and query disagree')
        changes.append(dict(site=int(row['site']),block=row['block'],occurrence=row['occurrence'],
                            opcode=row['opcode'],file=row['file'],line=row['line'],column=row['column'],
                            hidden_extra=hidden,recoverable=available,
                            old=old,new=args.ticks,visits=count,local_delta=price['delta']//count,
                            root_delta=price['delta'],root_after=price['after'],
                            absorbed=abs(args.ticks-old)*count-abs(price['delta'])))
    output=dict(root=root,body=args.body,symbol=description['function'],paths=assumptions(args.folder),
                parent=source(args.folder,root)['function'],closed=description['closed'],
                architecture=result[0]['architecture'],kind=args.kind,semantic_permission=False,
                unknown_calls=result[0]['unknown_calls'],root_before=result[0]['finish'],
                local_before=result[1]['finish'],independent_changes=changes)
    if args.out:
        if not 1<=len(changes)<=512 or args.ticks>128:
            raise ValueError('interactive report needs 1 to 512 services and a duration of 1 to 128')
        if output['root_before']+128*max(row['visits'] for row in changes)>=2**53:
            raise ValueError('use JSON for a large integer budget')
        output['title']=args.title or description['function']
        render('sensitivity',output,args.out)
        return dict(written=str(args.out),body=args.body,root=root,changes=len(changes))
    return output


def render(template_name,payload,path):
    encoded=json.dumps(payload,separators=(',',':'),allow_nan=False)
    if len(encoded)>12<<20: raise ValueError('report exceeds 12 MiB')
    safe=encoded.replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    template=Path(__file__).with_name(template_name+'.html').read_text()
    if template.count('ANCHOR_DATA')!=1: raise ValueError('invalid report template')
    with path.open('x',encoding='utf8') as f:
        f.write(template.replace('ANCHOR_DATA',safe))


def revise(args):
    before=source(args.folder,args.body)
    after=source(args.revised,args.candidate)
    command=[tool('stx-priroda',args),'revise',args.folder/'module.dna',str(args.root),
             str(args.body),args.revised/'module.dna',str(args.candidate)]
    result=json.loads(subprocess.check_output(command,text=True,timeout=60))
    return dict(root=args.root,body=args.body,original=before['function'],candidate=after['function'],
                paths=assumptions(args.folder),new_paths=assumptions(args.revised),
                semantic_permission=False,price=result)


def report(args):
    body=args.body
    description=source(args.folder,body)
    if not 0<=args.site<description['sites'] or description['sites']>8192:
        raise ValueError('choose a mapped site in a block up to 8192 operations')
    summary,bounds=prices(args,body,[f'summary {body}',f'limits {body} {args.site}'])
    if 'first_gap' not in bounds: raise ValueError(bounds.get('reason','fixed site'))
    low,high=bounds['first_gap'],bounds['last_gap']
    if not low<=args.site<high<=summary['sites']: raise ValueError('invalid gap interval')
    gap=args.site if args.gap is None else args.gap
    if not low<=gap<=high: raise ValueError('gap outside the permitted interval')
    events=list(trace_rows(args))
    quotes=prices(args,body,[f'move {body} {args.site} {g}' for g in range(low,high+1)])
    if len(events)!=summary['sites'] or any(x.get('status')!='priced' for x in quotes):
        raise ValueError('incomplete evidence for the report')
    name=description['function']
    call=events[args.site].get('target','')
    payload=dict(symbol=name,title=args.title or name,call=call,alias=args.call_name or call or 'Call',
                 block=description['block'],closed=description['closed'],site=args.site,
                 first=low,last=high,gap=gap,rows=events,prices=quotes,current=summary,
                 path=description.get('path'),paths=assumptions(args.folder))
    render('anchor',payload,args.out)
    return dict(written=str(args.out),body=body,anchor=args.site,quotes=len(quotes))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest='action',required=True)
    build=commands.add_parser('encode')
    build.add_argument('bitcode',type=Path)
    build.add_argument('folder',type=Path)
    build.add_argument('--arch',choices=('arm64','x86_64'),required=True)
    build.add_argument('--contract',nargs=2,metavar=('EXACT_FUNCTION','ID'))
    build.add_argument('--path',nargs=2,action='append',default=[],metavar=('EXACT_FUNCTION','BLOCKS'),
                       help='assume this entry-to-return path on every bound invocation, e.g. 0,1,1,2')
    build.add_argument('--stx-flow',type=Path)
    build.add_argument('--stx-priroda',type=Path)
    locate=commands.add_parser('find')
    locate.add_argument('folder',type=Path)
    locate.add_argument('name',help='literal substring of the LLVM symbol')
    locate.add_argument('--top',type=int,default=30)
    for name in ('quote','ticker','report','sensitivity','revise'):
        c=commands.add_parser(name)
        c.add_argument('folder',type=Path)
        c.add_argument('body',type=int)
        c.add_argument('--stx-priroda',type=Path)
        if name=='sensitivity':
            c.add_argument('--out',type=Path)
            c.add_argument('--title')
            c.add_argument('--root',type=int)
            c.add_argument('--kind',choices=('compute','mul','div','load','store','select','branch'),default='load')
            c.add_argument('--ticks',type=int,default=1)
        if name=='revise':
            c.add_argument('revised',type=Path)
            c.add_argument('candidate',type=int)
            c.add_argument('--root',type=int,required=True)
        if name=='report':
            c.add_argument('site',type=int)
            c.add_argument('--gap',type=int)
            c.add_argument('--title')
            c.add_argument('--call-name')
            c.add_argument('--out',required=True,type=Path)
        if name=='quote':
            c.add_argument('--root',type=int)
            q=c.add_mutually_exclusive_group()
            q.add_argument('--move',nargs=2,type=int,metavar=('SITE','GAP'))
            q.add_argument('--retime',nargs=2,type=int,metavar=('SITE','TICKS'))
            q.add_argument('--edge',nargs=3,type=int,metavar=('FROM','TO','EXTRA'))
    args=p.parse_args()
    try:
        if args.action=='encode': result=encode(args)
        elif args.action=='find':
            if not 1<=args.top<=2000: p.error('invalid top count')
            result=[]
            for row in records(args.folder):
                if args.name not in row['function']: continue
                result.append({k:v for k,v in row.items() if k!='events'})
                if len(result)==args.top: break
        elif args.action=='ticker':
            ticker(args)
            return
        elif args.action=='report': result=report(args)
        elif args.action=='sensitivity': result=sensitivity(args)
        elif args.action=='revise': result=revise(args)
        else: result=evaluate(args)
    except (ValueError,KeyError,IndexError,OSError,subprocess.SubprocessError) as error:
        p.error(str(error))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
