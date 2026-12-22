from io import StringIO
import json
import random
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
for part in ('tools','research','bench'):
    sys.path.insert(0,str(ROOT/part))
import oracle
import phases
import priroda
import projection
import scan_build
import workflow
from stx.frontier import solve
from stx.scheduler import Profile, polynomial, schedule, validate


class Measurements(unittest.TestCase):
    def test_nested_and_async(self):
        data=dict(traceEvents=[
            dict(ph='X',pid=1,tid=1,ts=0,dur=20,name='ExecuteCompiler'),
            dict(ph='X',pid=1,tid=91,ts=0,dur=20,name='Total ExecuteCompiler'),
            dict(ph='b',pid=1,tid=1,ts=4,name='Source',id=1,args=dict(detail='in.h')),
            dict(ph='e',pid=1,tid=1,ts=8,name='Source',id=1),
            dict(ph='b',pid=1,tid=1,ts=2,name='Source',id=1,args=dict(detail='out.h')),
            dict(ph='e',pid=1,tid=1,ts=14,name='Source',id=1),
            dict(ph='X',pid=1,tid=1,ts=5,dur=2,name='instantiate')])
        totals,headers,exclusive=phases.inspect(data)
        self.assertEqual(totals,{'ExecuteCompiler':20})
        self.assertEqual(headers,{'out.h':12})
        self.assertEqual(exclusive,{'ExecuteCompiler':8,'Source':10,'instantiate':2})
        data['traceEvents'].pop(3)
        with self.assertRaises(ValueError): phases.inspect(data)

    def test_ninja(self):
        dot='''digraph ninja {
"a" [label="a"]
"b" [label="b"]
"c" [label="c"]
"x" [label="link", shape=ellipse]
"f" [label="result"]
"m" [label="map"]
"a" -> "c"
"b" -> "x"
"c" -> "x"
"x" -> "f"
"x" -> "m"
}'''
        log="0\t6\t0\ta\t1\n0\t4\t0\tb\t2\n6\t9\t0\tc\t3\n9\t14\t0\tresult\t4\n9\t14\t0\tmap\t4\n"
        graph=workflow.parse(StringIO(dot),StringIO(log))
        result=workflow.analyze(*graph,2)
        self.assertEqual(result['matched'],4)
        self.assertEqual(result['dependency_ms'],14)
        self.assertEqual(result['work_ms'],18)
        self.assertEqual(result['modeled_critical_first_ms'],14)
        self.assertEqual(workflow.analyze(*graph,1)['modeled_critical_first_ms'],18)
        with self.assertRaises(ValueError):
            workflow.parse(StringIO(dot),StringIO(log+'4\t10\t0\ta\t6\n'))
        with self.assertRaises(ValueError):
            cyclic=workflow.parse(StringIO(dot+'\n"f" -> "a"\n'),StringIO(log))
            workflow.analyze(*cyclic,2)

    def test_replay_arguments(self):
        flags=scan_build.arguments(dict(arguments=['c++','-Iinc','-O3','-c','test.cpp','-o','old.o',
                                                    '-MD','-MF','old.d','-fplugin=old.so']))
        self.assertEqual(flags,['-Iinc','-O3','test.cpp'])
        for value in ('@arguments','-plugin','-load','-add-plugin'):
            with self.assertRaises(ValueError):
                scan_build.arguments(dict(arguments=['cc',value,'test.cpp']))


class Proposals(unittest.TestCase):
    def test_heldout(self):
        for seed in (230,565,1233):
            result=oracle.sample(16,seed)
            self.assertGreater(result['totals']['feasible'],0)

    def test_all_modes_against_oracle(self):
        rng=random.Random(8195)
        for i in range(64):
            nodes=oracle.instance(rng,6)
            model=Profile(width=1+i%4,memory=1+i%2,budget=1+i%4,load=1+i%11)
            best,_,_=oracle.optimum(nodes,model)
            exact=solve(nodes,model)
            self.assertEqual(exact['status'],'optimal' if best else 'infeasible')
            if best:
                plan=exact['plan']
                self.assertEqual((plan['finish'],plan['peak'],plan['live_area']),best[:3])
            for mode in ('source','height','release','cont'):
                plan=schedule(nodes,mode,model)
                result=validate(nodes,model,plan['order'],plan['issue'])
                if result['peak']<=model.budget:
                    self.assertIsNotNone(best)
                    self.assertGreaterEqual(result['finish'],best[0])

    def test_limit_and_negative_controls(self):
        nodes=[dict(kind='multiply',data=[],deps=[]) for _ in range(7)]
        profile=Profile()
        self.assertEqual(solve(nodes,profile,1)['status'],'limit')
        with self.assertRaises(ValueError):
            validate(nodes,profile,list(range(7)),[0]*7)
        with self.assertRaises(ValueError):
            validate(nodes,profile,[0]*7,list(range(7)))
        nodes[1]['deps']=[0]
        with self.assertRaises(ValueError):
            validate(nodes,profile,list(range(7)),list(range(7)))
        nodes[0]['deps']=[1]
        with self.assertRaises(ValueError):
            schedule(nodes)

    def test_filters(self):
        self.assertGreater(projection.witness()['proof_lower_bound'],projection.bound(4))
        self.assertGreater(projection.cubic()['projected_ratio'],projection.bound(3))
        def identity(values):
            return values
        for d in range(1,5):
            for x,y in zip(polynomial(identity,[1.,2.],d),[1.,2.]):
                self.assertAlmostEqual(x,y)

    def test_physical_replay(self):
        ops=[priroda.Op('%0','MOVi32imm',('4',)),
             priroda.Op('%1','ADDWrr',('%0','%0')),
             priroda.Op('$w0','SUBWrr',('%1','%0'))]
        steps,peak=priroda.allocate(ops,[0,1,2])
        self.assertEqual(peak,2)
        priroda.check(ops,[0,1,2],steps)
        steps[1]=priroda.Op('$w8','ADDWrr',('$w8','$w8'))
        with self.assertRaises(ValueError):
            priroda.check(ops,[0,1,2],steps)
        with self.assertRaises(ValueError): priroda.read_leaf('not MIR')
        with self.assertRaises(ValueError):
            many=[priroda.Op(f'%{i}','MOVi32imm',(str(i),)) for i in range(9)]
            priroda.allocate(many,list(range(9)))
