#!/usr/bin/env python3
"""Rank observed windows or basic blocks. No workload is executed here."""
import argparse
from collections import Counter
import heapq
import json
from pathlib import Path
import re
import statistics
import sys
from stx.graph import blocks, describe, functions, region, replay, static, windows


def inspect(args):
    name = re.compile(args.function)
    if not 1 <= args.top <= 5000 or not 1 <= args.load <= 10000 or not 1 <= args.window <= 4096:
        raise ValueError("invalid top, load weight or window")
    if args.trace and len(args.facts) != 1:
        raise ValueError("a trace requires exactly one single-function facts file")
    best = []
    seen = Counter()
    spans = []
    kinds = Counter()
    stride = args.window if args.stride is None else args.stride
    if not 1 <= stride <= args.window or not 1 <= args.minimum <= args.window:
        raise ValueError("invalid stride or minimum")
    if args.top * args.window > 262144:
        raise ValueError("excessive report size, reduce top or window")
    outcomes = Counter()
    total = 0
    for file in args.facts:
        with file.open("rb") as stream:
            for fn in functions(stream):
                if not name.search(fn["function"]):
                    continue
                seen["functions"] += 1
                seen["sites"] += len(fn['sites'])
                if args.trace:
                    if seen["functions"] != 1:
                        raise ValueError("multiple functions in trace facts")
                    with args.trace.open('r', encoding='ascii') as records:
                        for part in windows(replay(fn, records, outcomes=outcomes), args.window, stride):
                            end = part[-1].index + 1
                            kinds.update(fn['sites'][e.site]['kind'] for e in part if e.index >= total)
                            total = end
                            graph = region(fn, part, True)
                            consider(graph, file, args, best, seen, spans)
                else:
                    for local in blocks(fn).values():
                        if len(local) < args.minimum:
                            continue
                        for part in windows(static(fn, local), args.window, stride):
                            graph = region(fn, part)
                            consider(graph, file, args, best, seen, spans)
    if not seen["functions"]:
        raise ValueError("no matching definitions")
    if args.trace:
        seen['events'] = total
    result = dict(format='stx.inspection.1', counts=dict(seen), load=args.load,
                  mode="observed" if args.trace else "basic-block", window=args.window,
                  stride=stride, executed=dict(kinds), rank=args.rank,
                  transitions=[dict(site=k, successor=b, count=c) for (k,b),c in sorted(outcomes.items())],
                  full_window_median_span=statistics.median(spans) if spans else None, findings=[])
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
    for i, (_, _, summary, graph) in enumerate(sorted(best, reverse=True)):
        if args.export:
            target = args.export / f'region-{i+1:04d}.json'
            target.write_text(json.dumps(graph, separators=(',', ':'))+'\n')
        result['findings'].append(summary)
    return result


def consider(graph, file, args, best, seen, spans):
    seen["windows"] += 1
    summary = describe(graph, args.load)
    summary["input"] = file.name
    if summary["count"] == args.window:
        spans.append(summary["span"])
    metric = (summary[args.rank] or 0, summary['span'], -seen["windows"])
    if len(best) == args.top and best[0][0] >= metric:
        return
    if len(best) == args.top:
        heapq.heappop(best)
    heapq.heappush(best, (metric, seen["windows"], summary, graph if args.export else None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('facts', type=Path, nargs='+')
    parser.add_argument('--trace', type=Path)
    parser.add_argument('--export', type=Path)
    parser.add_argument('--function', default='.')
    parser.add_argument('--window', type=int, default=512)
    parser.add_argument('--stride', type=int)
    parser.add_argument('--minimum', type=int, default=1, help='ignore smaller static blocks')
    parser.add_argument('--load', type=int, default=8)
    parser.add_argument('--top', type=int, default=10)
    parser.add_argument('--rank', choices=['span', 'predicate_ready', 'predicate_load_depth',
                                           'operand_load_depth', 'peak_live_values'], default='span')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        result = inspect(args)
    except (OSError, ValueError, IndexError, KeyError, TypeError, re.error) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(result['mode'], result['counts'], 'median full span', result['full_window_median_span'])
    for row in result['findings']:
        print(f"{row['function']} +{row['start']}  {row['start_location']}  span {row['span']}  "
              f"load depth {row['operand_load_depth']}  predicate {row['predicate_ready']}  "
              f"peak live {row['peak_live_values']}  ideal overlap {row['ideal_overlap']}")
        print('  critical',row['critical'])
        for action in row['actions']:
            print('  ',action)


if __name__ == '__main__':
    main()
