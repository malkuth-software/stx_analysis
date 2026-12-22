"""Check the data, pressure and downstream context of a local cut."""
import random
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from stx.graph import LATENCY
from stx.context import context,evaluate


def node(k,parents=(),**extra):
    return dict(site=0,kind=k,op=k,line=1,column=2,guard=-1,cut=0,deps=list(parents),data=list(parents),
                result=dict(bank='integer',bits=32),**extra)


def graph(nodes):
    return dict(format='stx.region.1',function='test',start=0,nodes=nodes,mode='observed',
                closed_call=True,arguments=[])


def decision(which):
    return graph([node('multiply'),node('multiply'),node('address',[which]),
                  node('load',[2],object='table',address_inputs=[2]),node('predicate',[3]),
                  node('transform',[0,1])])


class BoundaryTests(unittest.TestCase):
    def test_exact_external_transfer(self):
        rng=random.Random(1023)
        for _ in range(300):
            rows=[]
            for i in range(29):
                sources=rng.sample(range(i),rng.randrange(min(4,i+1)))
                entry=node(rng.choice(list(LATENCY)),sources)
                if i and rng.randrange(8)==0: entry['guard']=rng.randrange(i)
                rows.append(entry)
            left=rng.randrange(15)
            right=rng.randrange(left+1,29)
            facts=context(graph(rows),left,right)
            # Insert real delays into the cut and propagate them independently
            # in the full graph. Context cannot assume zero local delay.
            starts=[]
            finishes=[]
            for i,n in enumerate(rows):
                previous=max([0]+[finishes[k] for k in [*n['deps'],n['guard']] if k>=0])
                if left<=i<right:
                    previous+=rng.randrange(9)
                    starts.append(previous)
                finishes.append(previous+LATENCY[n['kind']])
            self.assertEqual(evaluate(facts,starts),max(finishes))

    def test_mixed_external_occupancy(self):
        data=graph([node('transform'),node('multiply',[0]),node('transform',[0,1])])
        data['arguments']=[dict(bank='vector',bits=128) for _ in range(5)]
        data['nodes'][2]['arguments']=list(range(5))
        facts=context(data,1,2)
        self.assertEqual(facts['live_through'],[0])
        self.assertEqual(len(facts['inventory']['live_in']),6)
        self.assertEqual(facts['rows'][0]['entry']['total'],1)

    def test_evidence_for_equivalent_pairs(self):
        for first in [0,1]:
            facts=context(decision(first),0,2)
            self.assertTrue(facts['rows'][first]['next_address'])
            self.assertTrue(facts['rows'][first]['next_predicate'])
            self.assertIsNone(facts['rows'][1-first]['next_address'])
            self.assertFalse(facts['evidence']['permission_to_reorder'])
