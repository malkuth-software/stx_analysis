from collections import Counter
from functools import reduce
from io import StringIO
import json
import random
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from stx.graph import describe, functions, path, region, replay, static, windows, Observation
from stx.geometry import Signature, signatures


def site(kind,block=0,uses=(),**fields):
    return dict(kind=kind,op=fields.pop('op',kind),block=block,uses=list(uses),line=7,column=2,**fields)


def module(*rows):
    return dict(format=1,function="f",sites=list(rows))


def blocks_trace():
    # The back edge exchanges two results. Serial PHI evaluation would
    # duplicate one of them. The jump back and the final return both execute.
    return module(site('load',bytes=2),site('load',bytes=2),site('jump',exits=[1]),
                  site('phi',1,incoming=[[0,0],[1,4]]),site('phi',1,incoming=[[0,1],[1,3]]),
                  site('predicate',1,(3,),exits=[1,2]),site('transform',2,(4,),op='ret'))


TRACE='0 0 0\n2 0 20\n2 1 22\n1 1 0\n1 1 0\n1 2 0\n'


def access(items):
    rows=[]
    obs=[]
    for i,(kind,address,width) in enumerate(items):
        rows.append(site(kind,bytes=width))
        obs.append(Observation(i,i,(),address,-1,0))
    return region(module(*rows),obs,True)['nodes']


class ReplayTests(unittest.TestCase):
    def test_dynamic_phis(self):
        fn=blocks_trace()
        transitions=Counter()
        rows=list(replay(fn,StringIO(TRACE),outcomes=transitions))
        self.assertEqual(len(rows),10)
        self.assertEqual([obs.inputs for obs in rows[6:8]],[(4,),(3,)])
        self.assertEqual(transitions,{(5,1):1,(5,2):1})
        graph=region(fn,rows,True)
        self.assertEqual(graph['nodes'][9]['guard'],8)
        self.assertEqual(graph['nodes'][6]['data'],[4])
        sub=region(fn,rows[6:],True)
        self.assertEqual(sub['nodes'][0]['cut'],1)
        self.assertEqual(sub['nodes'][0]['guard'],-1)
        self.assertNotIn('address',json.dumps(graph))
        self.assertGreater(describe(graph)['guarded_span'],describe(graph)['span'])

    def test_reject_bad_trace(self):
        for text in ('',TRACE.rsplit('1 2 0',1)[0], TRACE.replace('2 0 20','2 1 20'),
                     TRACE.replace('1 1 0','1 2 0'), TRACE.replace('0 0 0','0 1 0'),
                     TRACE+'0 0 0\n',TRACE.replace('22','-1'),TRACE.replace('22',str(2**64)),
                     TRACE.replace('22','9'*86),TRACE.replace('1 2 0','3 2 0')):
            with self.subTest(text=text), self.assertRaises(ValueError):
                list(replay(blocks_trace(),StringIO(text)))
        with self.assertRaises(ValueError):
            list(replay(blocks_trace(),StringIO(TRACE),9))

    def test_load_store_byte_overlap(self):
        rows=access([('store',100,8),('load',107,2),('store',108,4),('load',104,8),
                     ('store',103,4),('load',112,12)])
        self.assertEqual([node['memory'] for node in rows],[[],[0],[1],[0,2],[0,3],[]])
        for data in [[('load',2**64-1,2)],[('load',0,5000)],[('load',None,1)]]:
            with self.assertRaises(ValueError): access(data)

    def test_partial_overlap_random_reference(self):
        rng=random.Random(91)
        for _ in range(15):
            uses=[]
            stores={}
            reads={}
            expected=[]
            for i in range(120):
                start=rng.randrange(50)
                n=rng.randrange(1,12)
                k=rng.choice(['load','store'])
                uses.append((k,start,n))
                deps=set()
                for b in range(start,start+n):
                    if b in stores: deps.add(stores[b])
                    if k=='store':
                        deps.update(reads.pop(b,set()))
                        stores[b]=i
                    else:
                        reads.setdefault(b,set()).add(i)
                expected.append(sorted(deps))
            self.assertEqual([s['memory'] for s in access(uses)],expected)

    def test_static_fences(self):
        fn=module(site('load'),site('load'),site('store'),site('barrier'),site('load'))
        graph=region(fn,list(static(fn,range(5))))
        rows=graph['nodes']
        self.assertEqual(rows[2]['memory'],[0,1])
        self.assertEqual(rows[3]['deps'],[2])
        self.assertEqual(rows[4]['deps'],[3])
        self.assertEqual(rows[4]['memory'],[])
        report=describe(graph)
        self.assertEqual(sum(report['critical'].values()),report['span'])
        self.assertEqual(report['operand_load_depth'],1)

    def test_unsupported_records(self):
        for record in [module(),module(site('bad')),module(site('load',uses=[3])),
                       module(site('jump',block=4)),{}]:
            with self.assertRaises(ValueError):
                list(functions(StringIO(json.dumps(record))))

    def test_end_anchored_tail(self):
        self.assertEqual(list(windows(range(9),4,3)),[list(range(i,i+4)) for i in (0,3,5)])
        self.assertEqual(list(windows(range(2),4,3)),[[0,1]])
        self.assertEqual(list(windows([],4,3)),[])
        for count,stride in [(5,0),(5,6),(4097,1)]:
            with self.assertRaises(ValueError):
                list(windows([],count,stride))

    def test_predicate(self):
        fn=module(site('load'),site('load',uses=[0]),site('predicate',uses=[1]),
                  site('transform'))
        d=describe(region(fn,list(static(fn,range(4)))))
        self.assertEqual((d['predicate_load_depth'],d['predicate_ready']),(2,17))
        self.assertEqual(d['work'],dict(transport=16,transform=1,decision=1,opaque=0))
        self.assertEqual(d['peak_live_values'],1)


class GeometryTests(unittest.TestCase):
    def test_random_partition_and_live_out(self):
        rng=random.Random(817)
        for _ in range(60):
            n=rng.randrange(4,46)
            nodes=[]
            for i in range(n):
                parents=rng.sample(range(i),min(rng.randrange(4),i))
                guard=rng.randrange(-1,i)
                nodes.append(dict(deps=parents,guard=guard,kind=rng.choice(['load','multiply','transform','phi'])))
            g=dict(nodes=nodes)
            for guarded in (False,True):
                cuts=list(signatures(g,rng.randrange(1,7),guarded=guarded,live_out=(0,2,n-1)))
                direct=next(signatures(g,n,guarded=guarded,live_out=(0,2,n-1)))
                combined=reduce(Signature.then,cuts)
                self.assertEqual(combined,direct)
                finish,_=path(nodes,8,guarded)
                self.assertEqual(combined.evaluate([0,0]),(0,max(finish),finish[0],finish[2],finish[-1]))
                if len(cuts)>2:
                    self.assertEqual(cuts[0].then(cuts[1]).then(cuts[2]),cuts[0].then(cuts[1].then(cuts[2])))

    def test_width_and_interfaces(self):
        g=dict(nodes=[dict(kind='load',deps=[]),dict(kind='load',deps=[0])])
        with self.assertRaises(ValueError): list(signatures(g,1,max_width=2))
        a,b=signatures(g,1)
        with self.assertRaises(ValueError): a.then(a)
        with self.assertRaises(ValueError): a.evaluate([1,2])
        self.assertEqual(b.evaluate([0,12,9]),(0,17))
        g['nodes'][0]['deps']=[1]
        with self.assertRaises(ValueError): list(signatures(g,2))
