#!/usr/bin/env python3
"""Install opt-in experiments into a disposable LLVM 23.1.7 checkout.

Run integrate.py separately for the serial chain experiment. Neither command
builds LLVM or touches a toolchain installation. Apply the leaf patch to a fresh
disposable tree after integrating the chain experiment.
"""
import argparse
import hashlib
from pathlib import Path

HERE=Path(__file__).resolve().parent
TARGETS={
    'leaves':('llvm/lib/CodeGen/MachineScheduler.cpp','2d33f6c0a8a58594a4e8ed0fd7a0fe9938b547619634417e7eacd48d7e12c3b2'),
    'constraints':('clang/lib/Sema/SemaConcept.cpp','bd9be9e1dfe6f1fc70a7b4c0f984618ef33e89bb9bc968c46c6fe9549e0bf01f')
}


def insert_once(text,match,new):
    if text.count(match)!=1:
        raise ValueError('source layout changed')
    return text.replace(match,new)


def leaves(text):
    anchor='using namespace llvm;'
    hook='bool MachineSchedulerLegacy::runOnMachineFunction(MachineFunction &MF) {'
    plan=(HERE/'LeafPlan.hpp').read_text().replace('#pragma once','',1)
    folder=HERE.parent/'include/stx_analysis'
    resources=(folder/'resources.hpp').read_text().replace('#pragma once','',1)
    resources=insert_once(resources,'#include "resources.def"',(folder/'resources.def').read_text())
    placement=(folder/'placement.hpp').read_text().replace('#pragma once','',1)
    placement=insert_once(placement,'#include "resources.hpp"',resources)
    plan=insert_once(plan,'#include <stx_analysis/placement.hpp>',placement)
    body=insert_once((HERE/'LeafPass.cpp').read_text(),'#include "LeafPlan.hpp"',plan)
    body=insert_once(body,'#include "X86Leaf.inc"',(HERE/'X86Leaf.inc').read_text())
    option='''
static cl::opt<bool> StxLeaves("stx-leaves", cl::Hidden, cl::init(false),
                               cl::desc("Check and lower eligible Arm64 or x86-64 integer leaves"));
'''
    recorder=(HERE/'RegionFacts.inc').read_text()
    recorder=insert_once(recorder,'#include "Pressure.inc"',(HERE/'Pressure.inc').read_text())
    text=insert_once(text,anchor,anchor+'\n'+body+option+recorder+'\n')
    entry='void ScheduleDAGMILive::schedule() {'
    point=text.index('  postProcessDAG();',text.index(entry))+len('  postProcessDAG();')
    text=text[:point]+'''
  if (stx_region::report || stx_region::apply_regions) {
    stx_region::Observation Facts{};
    if (stx_region::observe(MF, *BB, LIS, SUnits, RegionBegin, RegionEnd, Facts)) {
      MachineBasicBlock::iterator Next = RegionBegin;
      for (unsigned i = 0; i < Facts.size; ++i) {
        MachineInstr *Chosen = Facts.code[Facts.sequence[i]];
        if (&*Next == Chosen)
          ++Next;
        else
          moveInstruction(Chosen, Next);
      }
      return;
    }
  }

'''+text[point:]
    start=text.index(hook)
    pos=text.index('  LLVM_DEBUG(',start)
    return text[:pos]+'''
  if (StxLeaves && stxLowerLeaf(MF)) {
    SlotIndexes &Positions = getAnalysis<SlotIndexesWrapperPass>().getSI();
    LiveIntervals &Intervals = getAnalysis<LiveIntervalsWrapperPass>().getLIS();
    Positions.reanalyze(MF);
    Intervals.reanalyze(MF);
    return true;
  }

'''+text[pos:]


def constraints(text):
    anchor='using namespace clang;'
    option='''
#include <llvm/Support/CommandLine.h>
static llvm::cl::opt<bool> StxReuseSlot("stx-reuse-constraint-slot", llvm::cl::Hidden,
                                        llvm::cl::init(false));
static llvm::cl::opt<bool> StxCountSlot("stx-count-constraint-slot", llvm::cl::Hidden,
                                        llvm::cl::init(false));
'''
    text=insert_once(text,anchor,option+anchor)
    lookup='SatisfactionCache.FindNodeOrInsertPos(ID, InsertPos)'
    first=text.index(lookup)
    second=text.index(lookup,first+len(lookup))
    pos=text.rindex('\n',0,second)+1
    # No previously returned position is used across an intervening insertion.
    # Recheck the full structural identity and preserve the recovery path.
    early='''
  if (StxReuseSlot || StxCountSlot) {
    llvm::FoldingSetNodeID FinalID;
    (*Satisfaction).Profile(FinalID, Context);
    const bool SameID = FinalID == ID;
    const bool Unchanged = StxPreviousCount == SatisfactionCache.size();
    if (StxCountSlot) {
      llvm::errs() << "stx-slot " << static_cast<int>(SameID) << " "
                   << static_cast<int>(Unchanged) << "\\n";
    }
    if (SameID && StxReuseSlot) {
      if (!Unchanged) {
        const ConstraintSatisfaction *Existing =
            SatisfactionCache.FindNodeOrInsertPos(FinalID, InsertPos);
        if (Existing != nullptr) {
          OutSatisfaction = *Existing;
          return false;
        }
      }
      OutSatisfaction = *Satisfaction;
      SatisfactionCache.InsertNode(Satisfaction.release(), InsertPos);
      return false;
    }
  }
'''
    text=text[:pos]+early+text[pos:]
    before=text.rindex('\n',0,first)+1
    return text[:before]+'  const unsigned StxPreviousCount = SatisfactionCache.size();\n'+text[before:]




def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('tree',type=Path)
    p.add_argument('experiment',choices=TARGETS)
    p.add_argument('--apply',action='store_true')
    args=p.parse_args()
    name,expected=TARGETS[args.experiment]
    root=args.tree.resolve()
    file=root/name
    if file.is_symlink() or not file.resolve().is_relative_to(root):
        p.error('refusing non-local source')
    data=file.read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected:
        p.error('expected an unmodified LLVM 23.1.7 source file')
    replacement=leaves if args.experiment=='leaves' else constraints
    changed=replacement(data.decode())
    changes=[(file,changed)]
    for path,_ in changes:
        if path.is_symlink() or not path.resolve().is_relative_to(root) or path.with_suffix('.stx-new').exists():
            p.error('non-local source or existing scratch file')
    if args.apply:
        for path,text in changes:
            with path.with_suffix('.stx-new').open('x') as stream:
                stream.write(text)
        for path,_ in changes:
            path.with_suffix('.stx-new').replace(path)
    print('applied' if args.apply else 'checked',name)


if __name__=='__main__':
    main()
