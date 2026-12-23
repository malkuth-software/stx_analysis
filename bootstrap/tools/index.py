"""Map direct calls from the immediately preceding clean, native build."""
from pathlib import Path
import argparse
import json
import subprocess
import time
from rounds import write,require,digest,stamp


def collect(a):
    folder=a.work.resolve()
    prior=folder/'round-1'
    source=prior/'tree'
    result=folder/'feedback'
    result.mkdir(exist_ok=False)
    started=stamp()
    begin=time.monotonic_ns()
    rows=(source/'.ninja_log').read_text().splitlines()[1:]
    names=sorted(set(row.split('\t')[3] for row in rows if row.split('\t')[3].endswith('.o')))
    baseline=json.loads((prior/'run.json').read_text())
    require(len(names)==baseline['object_count'],'wrong object inventory')
    paths=[]
    for name in names:
        target=(source/name).resolve(strict=True)
        require(target.is_relative_to(source) and '\n' not in str(target),'bad object path')
        paths.append(str(target))
    data=result/'index.bin'
    with (result/'objects.txt').open('w') as listing:
        for target in paths: print(target,file=listing)
    with (result/'objects.txt').open('rb') as log:
        p=subprocess.run([a.collector,data],stdin=log,capture_output=True,timeout=1200)
    if p.returncode:raise RuntimeError(p.stderr.decode(errors='replace')[-1200:])
    summary=json.loads(p.stdout)
    require(summary['objects']==len(paths) and summary['cross_object']>0 and summary['depth']>1,
            'unconnected project')
    summary.update(elapsed_ns=time.monotonic_ns()-begin,start=started,end=stamp(),
                   index_bytes=data.stat().st_size,index_sha256=digest(data))
    write(result/'summary.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('collector',type=Path)
    p.add_argument('work',type=Path)
    collect(p.parse_args())
