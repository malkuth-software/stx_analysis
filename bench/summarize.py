#!/usr/bin/env python3
"""Summarize timed repeats without including sources, commands, addresses or directory names."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path


def rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def savings(results):
    by_mode=Counter()
    for row in results:
        by_mode[row['mode']]+=row['ns']
    if len(results)%2 or any(r['mode'] not in ('A','B') or r['ns']<=0 for r in results):
        raise ValueError('expected complete positive timing pairs')
    pairs=[]
    for i in range(0,len(results),2):
        pair=results[i:i+2]
        if {r['mode'] for r in pair}!={'A','B'}:
            raise ValueError('not a paired comparison')
        t={r['mode']:r['ns'] for r in pair}
        pairs.append(round(100*(1-t['B']/t['A']),4))
    ratio=round(100*(1-by_mode['B']/by_mode['A']),4)
    return dict(paired_wall_saving_pct=pairs,combined_wall_saving_pct=ratio)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def selfbuild(root):
    results=[]
    for run in rows(root/'runs.csv'):
        folder=root/(run['run']+'-'+run['variant'])
        with (folder/'.ninja_log').open() as f:
            tasks=list(csv.reader(f,delimiter='\t'))[1:]
        objects=[r for r in tasks if r[3].endswith('.o')]
        record=dict(mode=run['variant'],ns=int(run['wall_ns']),jobs=int(run['jobs']),
                    object_count=len(objects),object_work_ms=sum(int(r[1])-int(r[0]) for r in objects),
                    binaries={p:digest(folder/'bin'/p) for p in ('clang-23','llc','lld')})
        results.append(record)
    if len(results)!=4: raise ValueError('incomplete ABBA')
    identical=all(r['binaries']==results[0]['binaries'] for r in results)
    return dict(format='stx.selfbuild.1',results=results,identical_binaries=identical,**savings(results))


def prefix(root):
    records=[]
    for row in rows(root/'runs.csv'):
        records.append(dict(mode=row['variant'],ns=int(row['wall_ns']),jobs=int(row['jobs']),
                            units=int(row['files']),prefix_ns=int(row['pch_ns']),
                            differences=int(row['digest_mismatches']),diagnostics=int(row['nonempty_logs'])))
    if not records or len(rows(root/'units.csv'))!=sum(r['units'] for r in records):
        raise ValueError('incomplete prefix logs')
    return dict(format='stx.prefix.1',results=records,**savings(records))


def population(root):
    raw=rows(root/'runs.csv')
    details=rows(root/'details.csv')
    targets=Counter()
    records=[]
    for run in raw:
        units=[r for r in details if r['run']==run['run']]
        if len(units)!=int(run['units']): raise ValueError('incomplete details')
        if run['run']=='0': targets.update(r['target'] for r in units)
        records.append(dict(mode=run['mode'],ns=int(run['total_ns']),jobs=int(run['workers']),
                            units=len(units),prefix_count=int(run['pch_count']),covered=int(run['covered']),
                            prefix_ns=int(run['pch_ns']),differences=int(run['bad_objects']),
                            failed=int(run['failed']),diagnostics=int(run['diagnostics']),
                            changed_logs=int(run['changed_logs'])))
    return dict(format='stx.population.1',targets=targets,results=records,**savings(records))


def backend(root):
    groups=rows(root/'compare.csv')
    result={}
    checks={}
    for variant in 'AB':
        items=[r for r in groups if r['mode']==variant and int(r['pair'])==-1]
        checks[variant]={i['id']:i['sha256'] for i in items}
        if not items or len(items)!=len(checks[variant]): raise ValueError('incomplete backend check')
        result[variant]={k:sum(int(r[k]) for r in items) for k in
                         ('instructions','bytes','regions','ordered','elided_sites')}
    if set(checks['A'])!=set(checks['B']): raise ValueError('unequal coverage')
    return dict(format='stx.llc.1',inputs=len(checks['A']),variants=result,
                differing_objects=sum(d!=checks['B'][k] for k,d in checks['A'].items()))


def workflow(file):
    data=json.loads(file.read_bytes())
    return {k:v for k,v in data.items() if isinstance(v,(int,float)) or k=='format'}


def corpus(root):
    data=json.loads((root/'summary.json').read_bytes())
    if data['failed']: raise ValueError('failed compiles')
    result={k:data[k] for k in ('counts','kinds','functions_with_metric','minimum','window')}
    result['highlights']={}
    for metric,items in data['top'].items():
        result['highlights'][metric]=[dict(unit=Path(r['unit']).name,site=Path(r['start_location']).name,
             value=r[metric],opaque=r['kinds'].get('barrier',0),span=r['span']) for r in items[:6]]
    return result


if __name__=='__main__':
    handlers=dict(selfbuild=selfbuild,prefix=prefix,population=population,backend=backend,
                  workflow=workflow,corpus=corpus)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('kind',choices=handlers)
    p.add_argument('source',type=Path)
    args=p.parse_args()
    print(json.dumps(handlers[args.kind](args.source),indent=2))
