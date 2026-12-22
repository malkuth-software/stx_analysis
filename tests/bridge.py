#!/usr/bin/env python3
"""Smoke the LLVM boundary alone, or both independent tools together."""
import argparse
import csv
from pathlib import Path
import io
import json
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
IR=ROOT/'tests/flow.ll'


def graph_cases(directory,exporter,engine):
    choices=[(IR,'selection',['--caller','parent','--path','0,2,3'],4,4),
             (IR,'exchange',['--path','0,1,1,2'],3,3),
             (IR.with_name('switch.ll'),'select_key',[],4,3)]
    for module,name,options,n,e in choices:
        output=directory/(name+'.html')
        command=[sys.executable,'-B',ROOT/'tools/stx-analysis','explore',module,name,*options,
                 '--stx-flow',exporter,'--stx-extract',exporter.with_name('stx-extract'),
                 '--stx-priroda',engine,'--out',output,'--title','test </script>']
        counts=json.loads(subprocess.check_output(command,text=True,timeout=90))
        assert counts['blocks']==n and counts['covered']==counts['edges']==e
        html=output.read_text()
        assert 'test </script>' not in html
        data=json.loads(html.split('<script id="data" type="application/json">')[1].split('</script>')[0])
        assert data['title']=='test </script>'
        assert data['architectures']==['arm64','x86_64']
        first=data['scenarios'][0]
        if name=='selection':
            assert first['calls']==[0,1] and first['path']==[0,2,3]
            assert first['parents']['arm64']['summary']['finish']==13
        if name=='exchange':
            assert first['positions'][7]['uses']==[2] and first['positions'][8]['uses']==[1]
        if name=='select_key': assert data['blocks'][0]['labels']==['default','3','9']
        if shutil.which('node'):
            subprocess.run(['node',ROOT/'tests/report.js',output],check=True,timeout=30)


def check(exporter,engine):
    result=subprocess.run([exporter,IR,'--map'],capture_output=True,check=True,text=True)
    names=[json.loads(row) for row in result.stderr.splitlines()]
    assert len(names)==12
    assert [r['id'] for r in names]==list(range(len(names)))
    assert all(not r['closed'] for r in names if r['function']=='selection')
    assert result.stdout.count('marker - 0')>=2
    assert result.stdout.count('call i 1 @')==1
    assert result.stdout.count('external i')==3
    assert result.stdout.count('opaque i')==1
    cases=['--path','selection','0,2,3','--path','exchange','0,1,1,2']
    path_run=subprocess.run([exporter,IR,'--map',*cases],capture_output=True,check=True,text=True)
    selected={item['function']:item for item in map(json.loads,path_run.stderr.splitlines())}
    loop=selected['exchange']
    assert loop['offsets']==[0,1,7,13] and loop['path']==[0,1,1,2]
    assert 'marker i 0 5\nmarker i 0 4\nmarker i 0 7\n' in path_run.stdout
    assert path_run.stdout.count('ordered i 1 @')==2
    for bad in ('','0','1,3','0,3','0,2,3,1','0,1,3,','0,1,99','0,-1,3','0,,2,3'):
        wrong=subprocess.run([exporter,IR,'--path','selection',bad],capture_output=True)
        assert wrong.returncode!=0 and not wrong.stdout
    repeated=subprocess.run([exporter,IR,*cases,*cases],capture_output=True)
    assert repeated.returncode!=0 and not repeated.stdout
    if engine is None: return
    caller,=[r['id'] for r in names if r['function']=='caller']
    outside,=[r['id'] for r in names if r['function']=='external_path']
    helper,=[r['id'] for r in names if r['function']=='bounded']
    with tempfile.TemporaryDirectory() as cwd:
        folder=Path(cwd)/'fresh'
        cli=[sys.executable,'-B',ROOT/'tools/stx-analysis','dna']
        flags=['--stx-priroda',engine]
        enc=subprocess.check_output([*cli,'encode',IR,folder,'--stx-flow',exporter,*flags,
                                     '--arch','arm64','--contract','bounded','157'],text=True)
        assert json.loads(enc)['bodies']==len(names)
        found=json.loads(subprocess.check_output([*cli,'find',folder,'caller'],text=True))
        assert found[0]['id']==caller
        q=json.loads(subprocess.check_output([*cli,'quote',folder,str(caller),'--move','1','0',*flags],text=True))
        assert q['price']['status']=='priced' and q['price']['delta']<0 and not q['semantic_permission']
        assert q['current']['invocations']==2
        e=json.loads(subprocess.check_output([*cli,'quote',folder,str(helper),'--root',str(caller),
                                              '--retime','0','1',*flags],text=True))
        assert e['price']['delta']==-2
        n=json.loads(subprocess.check_output([*cli,'quote',folder,str(outside),'--move','0','3',*flags],text=True))
        assert n['price']['status']=='refused'
        data=subprocess.check_output([*cli,'ticker',folder,str(caller),*flags],text=True)
        rows=list(csv.DictReader(io.StringIO(data)))
        assert rows[1]['target']=='bounded' and int(rows[1]['charge'])==5
        html=Path(cwd)/'editor.html'
        tag='caller </script> & <test>'
        subprocess.run([*cli,'report',folder,str(caller),'1','--gap','0','--out',html,
                        '--title',tag,*flags],check=True,capture_output=True)
        page=html.read_text()
        assert tag not in page and 'ANCHOR_DATA' not in page
        start='<script id="data" type="application/json">'
        data=json.loads(page.split(start,1)[1].split('</script>',1)[0])
        assert data['title']==tag and data['call']=='bounded'
        assert data['prices'][0]==q['price'] and len(data['rows'])==len(rows)
        assert len(data['prices'])==data['last']-data['first']+1
        original=data['prices'][data['site']-data['first']]
        assert original['delta']==0 and data['gap']==0
        assert '<script src=' not in page and 'fetch(' not in page
        paths=Path(cwd)/'paths'
        subprocess.run([*cli,'encode',IR,paths,'--stx-flow',exporter,*flags,
                        '--arch','arm64',*cases],check=True,capture_output=True)
        assert (paths/'offsets.bin').stat().st_size==8*len(selected)
        child=str(selected['selection']['id'])
        parent=str(selected['parent']['id'])
        price=json.loads(subprocess.check_output([*cli,'quote',paths,child,'--root',parent,
                                                 '--retime','1','1',*flags],text=True))
        assert price['path']==[0,2,3] and price['price']['visits']==2
        assert price['price']['delta']==-4 and price['price']['unknown_calls']==0
        report=json.loads(subprocess.check_output([*cli,'sensitivity',paths,child,'--root',parent,
                                                    '--kind','mul','--ticks','1',*flags],text=True))
        change,=report['independent_changes']
        assert change['local_delta']==-2 and change['root_delta']==-4 and change['absorbed']==0
        assert change['hidden_extra']==0 and change['recoverable']==2
        values=Path(cwd)/'values.html'
        subprocess.run([*cli,'sensitivity',paths,child,'--root',parent,'--kind','mul',
                        '--ticks','1','--title',tag,'--out',values,*flags],check=True,capture_output=True)
        content=values.read_text()
        assert tag not in content
        payload=json.loads(content.split(start,1)[1].split('</script>',1)[0])
        assert payload['title']==tag and payload['independent_changes']==[change]
        helper_revision=Path(cwd)/'revised'
        edited=Path(cwd)/'revised.ll'
        edited.write_text(IR.read_text().replace('mul i32 %v, 2','add i32 %v, %v'))
        subprocess.run([*cli,'encode',edited,helper_revision,'--stx-flow',exporter,*flags,'--arch','arm64',
                        '--contract','bounded','157'],check=True,capture_output=True)
        revision=json.loads(subprocess.check_output([*cli,'revise',folder,str(helper),
                           helper_revision,str(helper),'--root',str(caller),*flags],text=True))
        assert revision['price']['delta']==-2 and not revision['semantic_permission']
        events=subprocess.check_output([*cli,'ticker',paths,str(loop['id']),*flags],text=True)
        trace=list(csv.DictReader(io.StringIO(events)))
        assert trace[7]['occurrence']=='2' and trace[7]['block']=='1'
        (paths/'offsets.bin').write_bytes(b'broken')
        broken=subprocess.run([*cli,'quote',paths,parent,*flags],capture_output=True)
        assert broken.returncode!=0 and not broken.stdout
        graph_cases(Path(cwd),exporter,engine)
        print("bound child, cross-body price, ticker, report and refused effect crossing verified")


if __name__=='__main__':
    if not __debug__: raise RuntimeError("test assertions disabled")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('exporter',type=Path)
    p.add_argument('engine',type=Path,nargs='?')
    args=p.parse_args()
    check(args.exporter.resolve(),args.engine.resolve() if args.engine else None)
