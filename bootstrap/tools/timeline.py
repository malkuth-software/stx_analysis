"""Pack the checked local ledger as a standalone offline report."""
import argparse
import csv
import json
from pathlib import Path
from verify import verify


def pack(folder,source,path):
    verify(folder,source)
    report=json.loads((folder/'builds.json').read_bytes())
    equality=json.loads((folder/'equivalence.json').read_bytes())
    graph=json.loads((folder/'feedback.json').read_bytes())
    names=[]
    with source.open(newline='') as file:
        for r in csv.DictReader(file):
            name=r['target']
            times=[]
            hashes=[]
            for i in (1,2,3):
                key=f'round_{i}_'
                times.extend([int(r[key+'start_ms']),int(r[key+'end_ms'])])
                hashes.append(r[key+'sha256_or_kind'])
            # Equality uses full hashes. Omit the repeated text of a matching hash.
            if hashes[2]==hashes[0]: hashes[2]=None
            if hashes[1]==hashes[0]: hashes[1]=None
            names.append([name,*times,*hashes])
    payload=dict(tasks=names,repeated=(folder/'pair.json').exists(),wall=[v['ninja_ns']/1e6 for v in report['rounds']],
                 index=graph['elapsed_ns']/1e6,firstLast=equality['first_to_last'])
    data=json.dumps(payload,separators=(',',':')).replace('<',r'\u003c')
    template=Path(__file__).with_name('timeline.html').read_text()
    if template.count('@@BUILD_DATA@@')!=1: raise ValueError('template')
    path.write_text(template.replace('@@BUILD_DATA@@',data))
    print('Packed',len(names),'products into',path.name)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('results',type=Path)
    p.add_argument('ledger',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    pack(a.results,a.ledger,a.out)
