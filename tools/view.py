#!/usr/bin/env python3
"""Create a local, network-free comparison from stx.region.1 exports."""
import argparse
import json
from pathlib import Path
from stx.graph import LATENCY,describe


def project(path,label):
    if path.stat().st_size>16<<20:
        raise ValueError('graph over 16 MiB')
    raw=json.loads(path.read_bytes())
    if raw.get('format')!='stx.region.1' or not 1<=len(raw['nodes'])<=4096:
        raise ValueError('unsupported region')
    nodes=[]
    for i,n in enumerate(raw['nodes']):
        refs=set(n['deps'])
        if not (set(n['data'])|set(n['memory']))<=refs:
            raise ValueError('missing precedence edge')
        if any(type(k)!=int or k<0 or k>=i for k in refs) or not -1<=n['guard']<i:
            raise ValueError('noncausal region')
        file=n.get('file','?').replace('\\','/').split('/')[-1]
        source=f"{file}:{n['line']}:{n['column']}"
        nodes.append([n['op'],n['kind'],n['deps'],n['data'],n['memory'],n['guard'],
                      n['cut'],source,n.get('object',''),n.get('bytes'),n['site']])
    summary=describe(raw)
    return dict(label=label or raw['function'],mode=raw['mode'],start=raw['start'],nodes=nodes,
                peak=summary['peak_live_values'],depth=summary['operand_load_depth'],
                span=summary['span'],guarded=summary.get('guarded_span',summary['span']))


def create(paths,labels,title,timing=None):
    if not 1<=len(paths)<=12 or (labels and len(paths)!=len(labels)):
        raise ValueError('pass one to twelve graphs and one label for each, or none')
    if sum(p.stat().st_size for p in paths)>32<<20:
        raise ValueError('graph input over 32 MiB')
    rows=[project(p,labels[i] if labels else '') for i,p in enumerate(paths)]
    if timing:
        if timing.stat().st_size>1048576:
            raise ValueError('timing summary too large')
        experiment=json.loads(timing.read_bytes())
        if experiment['format']!='stx.walk.1' or labels[:3]!=['serial','quartets','striped']:
            raise ValueError('use matching walk labels serial, quartets, striped in that order')
        times=dict(arch=experiment['arch'],os=experiment['os'],times=experiment['times'])
    else:
        times=None
    content=json.dumps(dict(title=title,rows=rows,weights=LATENCY,timing=times),
                       separators=(',',':'),allow_nan=False)
    # Never interpolate user-controlled strings into markup or script source.
    payload=content.replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    template=Path(__file__).with_name('viewer.html').read_text()
    if template.count('STX_GRAPH_PAYLOAD')!=1:
        raise ValueError('bad viewer template')
    return template.replace('STX_GRAPH_PAYLOAD',payload)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('regions',nargs='+',type=Path)
    p.add_argument('--label',action='append',default=[])
    p.add_argument('--title',default='Dependency windows')
    p.add_argument('--walk-summary',type=Path)
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    try:
        html=create(args.regions,args.label,args.title,args.walk_summary)
        with args.out.open('x',encoding='utf8') as output:
            output.write(html)
    except (ValueError,TypeError,KeyError,IndexError,OSError) as error:
        p.error(str(error))
    print('Wrote',args.out)


if __name__=='__main__':
    main()
