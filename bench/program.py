#!/usr/bin/env python3
"""Link public GUI.Forms consumers with both versions of changed objects."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
from properties import build


def compare(directory,inputs,out):
    with (inputs/'comparison.csv').open() as f:
        changed=[int(r['index']) for r in csv.DictReader(f) if r['equal']=='0']
    if not changed: raise ValueError("no changed objects")
    checks={}
    for driver in ('exercise.cpp','properties.cpp'):
        results={}
        for variant in ('A','B'):
            where=out/(variant+'-'+driver)
            where.mkdir(parents=True,exist_ok=False)
            overrides=[inputs/variant/f'{key:05d}.o' for key in changed]
            build(directory,where,False,False,driver,overrides)
            result=subprocess.run([where/'measure'],cwd=where,capture_output=True,text=True,timeout=180)
            (where/'stdout').write_text(result.stdout)
            (where/'stderr').write_text(result.stderr)
            result.check_returncode()
            if driver=='properties.cpp':
                entries=list(csv.DictReader(result.stdout.splitlines()))
                if len(entries)!=156: raise ValueError('property exercise incomplete')
                observed=[(r['items'],r['state'],r['round']) for r in entries]
            else: observed=result.stdout.splitlines()
            results[variant]=observed
        if not results['A'] or results['A']!=results['B']: raise ValueError('different public behavior')
        checks[driver]=len(results['A'])
    summary=dict(relinked_objects=len(changed),matching_records=checks)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=Path)
    p.add_argument('results',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    compare(args.build.resolve(),args.results.resolve(),args.output.resolve())
