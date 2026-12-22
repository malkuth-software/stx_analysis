#!/usr/bin/env python3
"""Install opt-in experiments into a disposable LLVM 23.1.7 checkout.

Run integrate.py separately for the serial chain experiment. Neither command
builds LLVM or touches a toolchain installation. One source file per command.
"""
import argparse
import hashlib
from pathlib import Path

HERE=Path(__file__).resolve().parent
TARGETS={
    'leaves':('llvm/lib/CodeGen/TargetPassConfig.cpp','dadbe27744a88c0ab0ea66d55b9d0f09e4feb1c9d78700e757c9a34def3eb01b'),
    'constraints':('clang/lib/Sema/SemaConcept.cpp','bd9be9e1dfe6f1fc70a7b4c0f984618ef33e89bb9bc968c46c6fe9549e0bf01f')
}


def insert_once(text,match,new):
    if text.count(match)!=1:
        raise ValueError('source layout changed')
    return text.replace(match,new)


def leaves(text):
    anchor='using namespace llvm;'
    hook='  addPass(&MachineSchedulerID);'
    plan=(HERE/'LeafPlan.hpp').read_text().replace('#pragma once','',1)
    body=insert_once((HERE/'LeafPass.cpp').read_text(),'#include "LeafPlan.hpp"',plan)
    option='''
static cl::opt<bool> StxLeaves("stx-leaves", cl::Hidden, cl::init(false),
                               cl::desc("Check and lower eligible AArch64 integer leaves"));
'''
    text=insert_once(text,anchor,anchor+'\n'+body+option)
    return insert_once(text,hook,'  if (StxLeaves) addPass(new StxLeafPass());\n'+hook)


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
    if args.apply:
        temp=file.with_suffix('.stx-new')
        with temp.open('x') as stream:
            stream.write(changed)
        temp.replace(file)
    print('applied' if args.apply else 'checked',name)


if __name__=='__main__':
    main()
