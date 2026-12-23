"""Optional local audit ledger. Run after the timed builds and products.py.

One row for each distinct build target with start and finish offsets
from each Ninja log and the actual output digests. No command lines.
"""
import argparse
import csv
from pathlib import Path
import json
from rounds import require


def load(root,stage):
    where=root/f'round-{stage}'
    artifacts=json.loads((where/'inventory.json').read_bytes())
    data={}
    for line in (where/'tree/.ninja_log').read_text().splitlines()[1:]:
        start,end,_,name,_=line.split('\t')
        path=Path(name)
        if path.is_absolute(): path=path.relative_to(root/'tree')
        require('..' not in path.parts and not path.is_absolute(),'nonlocal target')
        key=path.as_posix()
        entry=artifacts[key]
        a=int(start)
        b=int(end)
        value=entry.get('sha256',entry['kind'])
        if key in data: require(data[key]==(a,b,b-a,value),'conflicting alias')
        data[key]=(a,b,b-a,value)
    require(set(data)==set(artifacts),'missing timings')
    return data


def main(a):
    records=[load(a.work.resolve(),i) for i in (1,2,3)]
    files=set(records[0])
    require(all(set(record)==files for record in records),'output set differs')
    head=['target']
    for i in range(1,4):
        head.extend([f'round_{i}_{v}' for v in ('start_ms','end_ms','job_ms','sha256_or_kind')])
    with a.out.open('x',newline='') as output:
        writer=csv.writer(output)
        writer.writerow(head)
        for name in sorted(files):
            row=[name]
            for data in records: row.extend(data[name])
            writer.writerow(row)
    print('ledger rows',len(files))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('work',type=Path)
    p.add_argument('out',type=Path)
    main(p.parse_args())
