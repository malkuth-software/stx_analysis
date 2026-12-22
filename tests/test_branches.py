"""Preserve every static branch, even when a complete price is unavailable."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from stx.branches import blocks,layers,occurrences,scenarios


def function(outcomes):
    sites=[]
    for i,exits in enumerate(outcomes):
        sites.append(dict(block=i,op='br' if exits else 'ret',exits=exits))
    return blocks(dict(sites=sites))


class Branches(unittest.TestCase):
    def test_loop_and_join(self):
        graph=function([[1,2],[3],[3],[4,3],[]])
        rows=scenarios(graph,['0,1,3,4'])
        self.assertEqual(rows[0],[0,1,3,4])
        self.assertTrue(any(p.count(3)==2 for p in rows))
        covered={pair for row in rows for pair in zip(row,row[1:])}
        layout=layers(graph)
        self.assertEqual(covered,{(e['a'],e['b']) for e in layout['edges']})
        self.assertEqual(layout['ranks'],[[0],[1,2],[3],[4]])
        self.assertEqual([e['a'] for e in layout['edges'] if e['back']],[3])
        self.assertEqual(graph[0]['labels'],['T','F'])

    def test_unreturning_and_unreachable_remain_visible(self):
        graph=function([[1,2],[1],[],[4],[3]])
        self.assertEqual(scenarios(graph,[]),[[0,2]])
        result=layers(graph)
        self.assertEqual(len(result['edges']),5)
        self.assertEqual(sum(map(len,result['ranks'])),5)
        self.assertEqual(sum(e['back'] for e in result['edges']),2)

    def test_loop_phis(self):
        nodes=[dict(first=0,count=2),dict(first=2,count=3),dict(first=5,count=1)]
        code=[dict(op='add',uses=[],address=None) for _ in range(6)]
        code[2].update(op='phi',incoming=[[0,0],[1,3]])
        code[3].update(op='phi',incoming=[[0,1],[1,2]])
        code[4]['uses']=[2,3]
        code[5]['uses']=[3]
        rows=occurrences(nodes,code,[0,1,1,2])
        self.assertEqual([r['uses'] for r in rows],[[],[],[0],[1],[2,3],[3],[2],[5,6],[6]])

    def test_budget_and_bad_edges(self):
        graph=function([[1],[2],[]])
        for wrong in ['0,2','1,2','0,1','0,99,2','-1,2','',',','0,1,2,']:
            with self.assertRaises(ValueError): scenarios(graph,[wrong])
        with self.assertRaises(ValueError): scenarios(function([[0]]),[])
        with self.assertRaises(ValueError): scenarios(graph,['0,1,2','0,1,2'])
        chain=function([[i+1] for i in range(1500)]+[[]])
        self.assertEqual(len(layers(chain)['ranks']),1501)
        self.assertEqual(len(scenarios(chain,[])[0]),1501)


if __name__=='__main__':
    unittest.main()
