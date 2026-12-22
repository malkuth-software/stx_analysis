from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

TOOLS=Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
import view


class Contents(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
        self.external=[]
        self.payload=[]
        self.in_data=False

    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        self.in_data=values.get('id')=='payload'
        if 'id' in values:
            if values['id'] in self.ids: raise AssertionError('duplicate id')
            self.ids.add(values['id'])
        if 'src' in values or 'href' in values: self.external.append(tag)

    def handle_endtag(self,tag):
        if tag=='script':
            self.in_data=False

    def handle_data(self,data):
        if self.in_data: self.payload.append(data)


def run(*args,ok=True):
    p=subprocess.run([sys.executable,'-B',TOOLS/'stx-analysis',*args],capture_output=True,text=True,timeout=15)
    if ok!=(p.returncode==0):
        raise AssertionError(p.stderr)
    return p.stdout


class Command(unittest.TestCase):
    def test_complete_trace(self):
        def site(op,kind,uses,**others):
            return dict(op=op,kind=kind,uses=uses,line=4,column=2,block=0,**others)
        code=dict(format=1,function='leaf',sites=[site('load','load',[],bytes=8,file='/private/directory/demo.cpp'),
             site('add','transform',[0]),site('ret','transform',[1])])
        with TemporaryDirectory() as folder:
            d=Path(folder)
            source=d/'test.jsonl'
            source.write_text(json.dumps(code)+'\n')
            trace=d/'sample.events'
            trace.write_text('0 0 0\n2 0 4376123987\n')
            export=d/'export'
            summary=json.loads(run('analyze',source,'--trace',trace,'--export',export,'--json'))
            self.assertEqual(summary['counts']['events'],3)
            self.assertEqual(summary['findings'][0]['span'],10)
            graph=export/'region-0001.json'
            shape=json.loads(run('geometry',graph,'--partition','1'))
            self.assertEqual(shape['span'],10)
            facts=json.loads(run('context',graph,'--begin','1','--end','2'))
            self.assertEqual(facts['rows'][0]['ready'],8)
            self.assertFalse(facts['evidence']['permission_to_reorder'])
            target=d/'report.html'
            unusual='</script><img src=x onerror=alert(1)>'
            run('view',graph,'--out',target,'--label',unusual)
            html=target.read_text()
            self.assertNotIn('/private/directory',html)
            self.assertNotIn('4376123987',html)
            self.assertNotIn(unusual,html)
            tree=Contents()
            tree.feed(html)
            self.assertEqual(tree.external,[])
            report=json.loads(''.join(tree.payload))
            self.assertEqual(report['rows'][0]['label'],unusual)
            self.assertEqual(report['rows'][0]['span'],10)
            self.assertIn('chart',tree.ids)
            run('view',graph,'--out',target,ok=False)
            run('analyze',source,'--trace',trace,'--export',export,ok=False)
            run('analyze',source,'--stride','0',ok=False)
            run('analyze',source,'--function','other',ok=False)
            run('analyze',source,'--trace',trace,'--load','0',ok=False)

    def test_view_rejects_invalid_graph(self):
        graph=dict(format='stx.region.1',nodes=[dict(deps=[0],data=[],memory=[],guard=-1)])
        with TemporaryDirectory() as folder:
            source=Path(folder)/'cyclic.json'
            source.write_text(json.dumps(graph))
            with self.assertRaises(ValueError):
                view.create([source],['x'],'bad')
