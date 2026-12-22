#!/usr/bin/env python3
"""Emit a local cut with its enclosing dependency, transport and decision evidence."""
import argparse
import json
from pathlib import Path
from stx.context import context


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window',type=Path)
    parser.add_argument('--begin',type=int,required=True,help='first operation, zero based')
    parser.add_argument('--end',type=int,required=True,help='one past the last operation')
    parser.add_argument('--load',type=int,default=8)
    parser.add_argument('--path-known',action='store_true')
    args=parser.parse_args()
    if args.window.stat().st_size>64<<20: parser.error('oversized window')
    try:
        graph=json.loads(args.window.read_bytes())
        result=context(graph,args.begin,args.end,args.load,not args.path_known)
    except (ValueError,KeyError,OSError,TypeError,IndexError) as error:
        parser.error(str(error))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
