"""Check the recorded claims without a compiler or access to private sources."""
import argparse
import csv
import json
from pathlib import Path
from collections import Counter


def require(value,reason):
    if not value: raise ValueError(reason)


def verify(folder,ledger):
    builds=json.loads((folder/'builds.json').read_bytes())
    equality=json.loads((folder/'equivalence.json').read_bytes())
    graph=json.loads((folder/'feedback.json').read_bytes())
    decisions=json.loads((folder/'decisions.json').read_bytes())
    s=decisions['counts']
    coverage=decisions['coverage']
    rows=builds['rounds']
    a,b,c=rows
    require([r['stage'] for r in rows]==[1,2,3],'round order')
    for k in ('version','commands','commands_sha256','jobs','targets','options','source_date_epoch','object_count'):
        require(a[k]==b[k]==c[k],'different '+k)
    require(all(v['status']==0 and v['ninja_ns']>0 for v in rows),'failed build')
    require(c['driver_sha256']==b['products']['clang-23'],'wrong last driver')
    require(a['driver_sha256']!=b['driver_sha256'],'missing middle driver')
    require(graph['objects']==coverage['records']==a['object_count'],'incomplete module records')
    require(graph['dag_edges']+graph['cyclic_edges']==graph['bound_edges'],'bad graph partition')
    require(graph['bound_edges']+graph['unresolved_direct']==graph['direct_sites'],'unaccounted calls')
    require(s['issued']==s['machine_nodes'] and s['decisions']<=s['issued'],'machine picks')
    require(s['shaped_children']<=s['nested_calls'] and s['shaped_children']>0,'nested cost')
    require(s['macro']['across_calls'] and s['stall']['displaced'] and s['guided_decisions'],'inactive phase')
    require(coverage['with_all_levels']<=coverage['records'],'coverage')
    t=builds['change']
    elapsed=[r['ninja_ns'] for r in rows]
    extra=graph['elapsed_ns']
    require(t['last_minus_first_ns']==elapsed[2]-elapsed[0],'primary delta')
    require(t['optimizing_with_feedback_ns']==elapsed[1]+extra,'feedback charge')
    reference=elapsed[0]
    if (folder/'pair.json').exists():
        pair=json.loads((folder/'pair.json').read_bytes())
        original=pair['original_stock']
        require(pair['order']==[3,1] and c['end']<=a['start'],'repetition order')
        require(original['driver_sha256']==a['driver_sha256'],'new seed')
        require(original['commands_sha256']==a['commands_sha256'],'new flags')
        reference=original['ninja_ns']
        require(t['optimizing_reference_ninja_ns']==reference,'wrong middle baseline')
        for stage in pair['monitoring']:
            require(stage['external_seen']==sum(s.get('other_processes',0)>0 for s in stage['samples']),
                    'load sample mismatch')
    for name,actual,base in [('last_time_pct',elapsed[2],elapsed[0]),
                              ('optimizing_ninja_pct',elapsed[1],reference),
                              ('optimizing_with_feedback_pct',elapsed[1]+extra,reference)]:
        require(abs(t[name]-100*(actual-base)/base)<0.000001,name)
    for name,other in [('first_to_last',c),('first_to_middle',b)]:
        group=equality[name]
        require(group['total']==group['identical']+group['different'],'counts')
        for k in ('clang-23','llc','lld'):
            require(group['principal'][k]==(a['products'][k]==other['products'][k]),'product '+k)
        if not group['different']:
            require(a['inventory']['sha256']==other['inventory']['sha256'],'aggregate digest')
    last=equality['first_to_last']
    require(Counter(last['direct_identical_by_type'])==Counter(last['identical_by_type']),
            'byte and hash comparisons disagree')
    if ledger:
        work=[0,0,0]
        objects=0
        matched=Counter()
        names=set()
        with ledger.open(newline='') as f:
            for item in csv.DictReader(f):
                p=item['target']
                require(p not in names,'duplicate product')
                names.add(p)
                if p.endswith('.o'): objects+=1
                for i in range(3):
                    prefix=f'round_{i+1}_'
                    span=int(item[prefix+'end_ms'])-int(item[prefix+'start_ms'])
                    require(span==int(item[prefix+'job_ms']) and span>=0,'duration')
                    if p.endswith('.o'): work[i]+=span
                    if p in ('bin/clang-23','bin/llc','bin/lld'):
                        require(item[prefix+'sha256_or_kind']==rows[i]['products'][p[4:]],p)
                if p.endswith(('.o','.a')):
                    for n in (2,3):
                        if item['round_1_sha256_or_kind']==item[f'round_{n}_sha256_or_kind']:
                            matched[n,p[-1]]+=1
        require(len(names)==equality['first_to_last']['total'],'ledger size')
        require(objects==a['object_count'] and work==[r['object_work_ms'] for r in rows],'object work')
        for n,k in [(2,'first_to_middle'),(3,'first_to_last')]:
            for ext,kind in [('o','object'),('a','library')]:
                require(matched[n,ext]==equality[k]['identical_by_type'].get(kind,0),kind)
    print('Round identities, parentage, graph counts, activity, equivalence and timing checked.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('results',type=Path)
    p.add_argument('--ledger',type=Path)
    args=p.parse_args()
    verify(args.results,args.ledger)
