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
import contacts
import phases
import headers
import retired
import priroda
import projection
import scan_build
import workflow
from controls.frontier import solve
from stx.repetition import components, facts, find
from controls.scheduler import Profile, polynomial, schedule, validate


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
        totals,includes,exclusive=phases.inspect(data)
        self.assertEqual(totals,{'ExecuteCompiler':20})
        self.assertEqual(includes,{'out.h':12})
        self.assertEqual(exclusive,{'ExecuteCompiler':8,'Source':10,'instantiate':2})
        self.assertEqual(headers.inclusive(data),(20,{'out.h':12,'in.h':4}))
        self.assertEqual(headers.union([(3,7),(2,6),(10,12)]),7)
        data['traceEvents'].pop(3)
        with self.assertRaises(ValueError): phases.inspect(data)

    def test_instruction_report(self):
        cells='  0.0010 (  3.3%)'*4
        table=[cells+'  7  Greedy Register Allocator',cells+'  13 Total','Clang time report',
               cells+'  8  Optimizer',cells+'  5  Front end',cells+'  13  Total']
        counts,times=retired.read(table)
        self.assertEqual(counts['Total'],13)
        self.assertEqual(counts['Greedy Register Allocator'],7)
        self.assertEqual(times['Total'],1000)
        with self.assertRaises(ValueError):
            retired.read(table[:2])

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
    def test_repeated_receiver(self):
        def record(name,blocks):
            sites=[]
            for k,(next_blocks,targets) in enumerate(blocks):
                for callee,root in targets:
                    sites.append(dict(block=k,kind='barrier',op='call',callee=callee,line=k+1,column=2,
                                      uses=[],pointer_inputs=[[1,root]],indirect_result=True))
                sites.append(dict(block=k,kind='jump',op='br',uses=[],exits=next_blocks))
            return json.dumps(dict(format=1,function=name,sites=sites))
        producer=record('snapshot',[([],[])])
        a=record('get_id',[([],[('snapshot','argument.1')])])
        b=record('get_state',[([],[('snapshot','argument.1')])])
        caller=record('items',[([1],[('snapshot','argument.0')]),([2],[('get_id','argument.0')]),
                               ([1,3],[('get_state','argument.0')]),([],[])])
        f=facts(StringIO('\n'.join((caller,producer,a,b))))
        rows,n,cut=find(f,minimum=1)
        self.assertEqual((n,cut,len(rows)),(2,0,1))
        self.assertEqual(rows[0]['shared_roots'],['argument.0'])
        self.assertEqual(rows[0]['incoming_sites'],2)
        self.assertTrue(rows[0]['indirect_result'])
        self.assertEqual(find(f,minimum=1,depth=1)[0],[])
        f['get_state']['calls'][0]['origins']=[[1,'site.1']]
        self.assertFalse(find(f,minimum=1)[0][0]['shared_roots'])

    def test_components(self):
        cycles=list(components({0:[1],1:[2,3],2:[1],3:[3,4],4:[]}))
        self.assertEqual(set(cycles),{frozenset((1,2)),frozenset((3,))})
        deep={i:[i+1] for i in range(5000)}
        deep[5000]=[]
        self.assertEqual(list(components(deep)),[])
        with self.assertRaises(ValueError): list(components({0:[1]}))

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

    def test_unilateral_return(self):
        example=contacts.star()
        self.assertGreater(example['filters']['3']['energy_ratio'],1.)
        self.assertLessEqual(example['safe_extra_returns'],example['filters']['2']['energy_ratio'])
        result=contacts.run(25,8)
        for family in result['shapes'].values():
            self.assertEqual(family['reobserve4']['increased'],0)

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
