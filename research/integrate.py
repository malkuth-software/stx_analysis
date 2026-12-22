#!/usr/bin/env python3
"""Explicit opt-in modification of a disposable LLVM 23 source copy."""
from pathlib import Path
import argparse
import hashlib

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path,help="root of a disposable llvm-project source copy")
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    base=args.source.resolve()
    target=base/'llvm/lib/CodeGen/MachineScheduler.cpp'
    data=target.read_bytes()
    if hashlib.sha256(data).hexdigest()!='a65c575d7407d904adad283d4189479b277a20c192c709f3227531061dd9b4b3':
        raise SystemExit('expected an unmodified LLVM 23.1.7 machine scheduler')
    original=data.decode()
    if 'stxOrdered' in original:
        raise SystemExit('already applied')
    hook=Path(__file__).with_name('SerialRegions.inc').read_text()
    anchor='using namespace llvm;'
    site='      Scheduler.schedule();'
    if original.count(anchor)!=1 or original.count(site)!=1:
        raise SystemExit("LLVM source shape changed")
    before='''      if (!FixKillFlags && !ScheduleSingleMI && (StxSerialRegions || StxCountRegions)) {
        const Triple& arch = (*TM).getTargetTriple();
        if (arch.isAArch64() || arch.getArch() == Triple::x86_64) {
          const bool ordered = stxOrdered(I, RegionEnd, NumRegionInstrs);
          if (StxCountRegions) {
            errs() << "stx-region " << NumRegionInstrs << " " << static_cast<int>(ordered) << "\\n";
          }
          if (StxSerialRegions && ordered) {
            Scheduler.exitRegion();
            continue;
          }
        }
      }
'''
    revised=original.replace(anchor,anchor+'\n\n'+hook).replace(site,before+site)
    if args.apply:
        if target.is_symlink() or not target.resolve().is_relative_to(base):
            raise SystemExit("refused non-local target")
        staging=target.with_suffix('.cpp.stx-new')
        with staging.open('x') as stream:
            stream.write(revised)
        staging.replace(target)
    print('integrated' if args.apply else 'checked',target)

if __name__=='__main__':
    main()
