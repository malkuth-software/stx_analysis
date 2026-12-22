"""Keep macro knowledge, architecture ceilings and machine placement separate."""
import random
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from stx.graph import LATENCY
from stx.context import context,evaluate
from stx.placement import place,validate
from stx.resources import CONTRACTS,occupancy
from stx.inventory import cost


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
    def test_decision_changes_without_local_change(self):
        for mode in CONTRACTS:
            for which in [0,1]:
                g=decision(which)
                facts=context(g,0,2)
                plan=place(facts,mode)
                self.assertEqual(plan['order'],[which,1-which])
                self.assertEqual(facts['rows'][which]['next_address']['object'],'table')
                self.assertEqual(facts['rows'][which]['next_predicate']['event'],4)
                self.assertIsNone(facts['rows'][1-which]['next_address'])
                self.assertEqual(evaluate(facts,plan['local_starts'][::-1]),plan['finish']+1)
                self.assertFalse(facts['evidence']['permission_to_reorder'])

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
        self.assertEqual(place(facts,'arm64')['status'],'fits')
        limited=place(facts,'x86_64')
        self.assertEqual(limited['status'],'pressure')
        self.assertEqual(limited['pressure']['peak'],dict(integer=2,vector=5))
        self.assertNotIn('order',limited)
        self.assertEqual(place(facts,'arm64',limits=dict(integer=1))['status'],'pressure')

    def test_unknown_history(self):
        g=decision(0)
        g['closed_call']=False
        self.assertEqual(place(context(g,0,2),'x86_64')['status'],'unknown')
        with self.assertRaises(ValueError):
            place(context(g,0,2,32),'x86_64')
        with self.assertRaises(ValueError):
            place(context(g,0,2),'host')

    def test_service_limits(self):
        rows=[node('load'),node('load'),node('store'),node('store')]
        f=context(graph(rows),0,len(rows))
        for arch in CONTRACTS:
            plan=place(f,arch)
            self.assertEqual(plan['status'],'fits')
            self.assertNotEqual(plan['local_starts'][2],plan['local_starts'][3])
            with self.assertRaises(ValueError): validate(f,arch,[0,1,2,3],[0,0,0,0])
        self.assertNotEqual(place(f,'arm64')['finish'],place(f,'x86_64')['finish'])

    def test_exact_limit_and_one_more(self):
        for arch,contract in CONTRACTS.items():
            for name,cap in [('integer',contract.integer_live),('vector',contract.vector_live)]:
                inputs={str(k):name for k in range(cap)}
                reads=[dict(reads=['0'],result='r',bank=name,exported=True)]
                self.assertTrue(occupancy(arch,reads,[0],inputs)['fits'])
                reads[0]['retain']=['0']
                failure=occupancy(arch,reads,[0],inputs,capacity={name:50})
                self.assertFalse(failure['fits'])
                self.assertEqual(failure['excess'][name],1)
                self.assertEqual(failure['available'][name],cap)

    def test_resources_are_fixed(self):
        self.assertEqual(set(CONTRACTS),{'arm64','x86_64'})
        for mode in CONTRACTS:
            f=context(decision(0),0,2)
            self.assertEqual(place(f,mode),place(f,mode))
            f['inventory']['operations'][0]['bank']['bits']=512
            self.assertFalse(cost(f['inventory'],mode,[0,1])['eligible'])
