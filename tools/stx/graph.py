"""Ordered IR observations. Only the current window ever becomes a DAG."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
import json

# Coarse relative work units, not properties of a CPU.
LATENCY = dict(phi=0, assume=0, load=8, store=2, multiply=3, divide=12,
               address=1, jump=1, predicate=1, select=1, barrier=1, transform=1)
MAX_ROW = 64 << 20


def functions(stream):
    while True:
        line = stream.readline(MAX_ROW + 1)
        if not line:
            break
        if len(line) > MAX_ROW:
            raise ValueError("function record exceeds 64 MiB")
        fn = json.loads(line)
        if not isinstance(fn,dict) or fn.get('format') != 1 or not 0 < len(fn['sites']) <= 500000:
            raise ValueError("unsupported or empty function record")
        if not isinstance(fn.get("function"),str):
            raise ValueError("function identity missing")
        total = 0
        for site in fn['sites']:
            if site['kind'] not in LATENCY:
                raise ValueError("unknown cost class")
            total += len(site['uses']) + len(site.get('incoming', ())) + len(site.get('exits', ()))
            if total > 8000000 or not 0 <= site['block'] < len(fn['sites']):
                raise ValueError("invalid block or excessive operand count")
            if any(type(k) is not int or not 0 <= k < len(fn['sites']) for k in site['uses']):
                raise ValueError("invalid site reference")
        yield fn


def blocks(fn):
    groups = defaultdict(list)
    for number, site in enumerate(fn["sites"]):
        groups[site["block"]].append(number)
    return groups


def events(stream):
    for n in range(1000001):
        line = stream.readline(81)
        if not line:
            return
        if n >= 1000000 or len(line) > 80:
            raise ValueError("event budget exceeded")
        tag, key, address = map(int, line.split())
        if tag not in (0, 1, 2) or key < 0 or not 0 <= address < 2**64:
            raise ValueError("bad event")
        yield tag, key, address


@dataclass(slots=True)
class Observation:
    index: int
    site: int
    inputs: tuple
    address: int | None
    guard: int
    missing: int
    arguments: tuple = ()


def replay(fn, stream, limit=5000000, outcomes=None):
    """Check the CFG and memory-site sequence. Resolve all PHIs in parallel."""
    trace = iter(events(stream))
    sites = fn["sites"]
    groups = blocks(fn)
    prior = None
    definitions = {}
    guard = -1
    index = 0
    successor = ()
    for tag, block, mark in trace:
        if mark or tag != int(prior is not None) or block not in groups:
            raise ValueError("unmatched block marker")
        if (prior is None and block != 0) or (prior is not None and block not in successor):
            raise ValueError("impossible control transfer")
        if outcomes is not None and prior is not None and len(successor) > 1:
            outcomes[(groups[prior][-1], block)] += 1
        local = groups[block]
        if index + len(local) > limit:
            raise ValueError("expanded event budget exceeded")
        phis = {}
        selected_args = {}
        for key in local:
            if sites[key]['kind'] != 'phi':
                break
            options = {b: source for b, source in sites[key]['incoming']}
            source = options[prior]
            phis[key] = (definitions[source],) if source >= 0 else ()
            if source<=-2: selected_args[key]=(-2-source,)
        for key in local:
            site = sites[key]
            parents = phis[key] if key in phis else tuple(definitions[k] for k in site["uses"])
            address = None
            if site["kind"] in ("load", "store"):
                event = next(trace, None)
                if not event or event[:2] != (2, key):
                    raise ValueError("missing memory event")
                address = event[2]
            arguments=selected_args.get(key,tuple(site.get('arguments',())))
            yield Observation(index, key, parents, address, guard, 0, arguments)
            definitions[key] = index
            if site['kind'] == 'predicate':
                guard = index
            index += 1
        successor = sites[local[-1]].get("exits", ())
        prior = block
    if prior is None or successor or sites[groups[prior][-1]]['op'] != 'ret':
        raise ValueError("empty or truncated call")


def static(fn, local):
    known = set(local)
    for k in local:
        site = fn["sites"][k]
        inputs = tuple(p for p in site["uses"] if p in known)
        missing = len(site["uses"]) - len(inputs) + bool(site.get("incoming"))
        yield Observation(k, k, inputs, None, -1, missing, tuple(site.get('arguments',())))


def windows(source, size, stride):
    if not 1 <= stride <= size <= 4096:
        raise ValueError("require 1 <= stride <= size <= 4096")
    pending = deque(maxlen=size)
    new = 0
    emitted = False
    for item in source:
        pending.append(item)
        new += 1
        if len(pending) == size and (not emitted or new == stride):
            yield list(pending)
            emitted = True
            new = 0
    if new:
        yield list(pending)


def region(fn, items, dynamic=False):
    """RAW/WAR/WAW by observed overlapping byte ranges, or conservative static memory.
    Edge kinds are retained even if two kinds constrain the same pair.
    """
    if not 1 <= len(items) <= 4096:
        raise ValueError('invalid graph length')
    start = items[0].index
    # Split at observed endpoints. A 4096-byte load now consumes one history
    # entry if nothing overlaps it. Reject adversarial interval explosions.
    endpoints = set()
    if dynamic:
        for obs in items:
            if obs.address is None:
                continue
            width = fn['sites'][obs.site].get('bytes')
            if type(width) is not int or not 0 <= width <= 4096 or not 0 <= obs.address <= 2**64 - width:
                raise ValueError("unsupported memory extent")
            endpoints.update((obs.address, obs.address + width))
    coordinate = {address: k for k, address in enumerate(sorted(endpoints))}
    intervals = 0
    edges = 0
    nodes = []
    last_store = {}
    loads = defaultdict(set)
    fence = -1
    outstanding = set()
    for i, item in enumerate(items):
        if item.index != start + i or item.guard >= item.index:
            raise ValueError("discontinuous or non-causal event stream")
        site = fn["sites"][item.site]
        kind = site["kind"]
        data = sorted(set(parent - start for parent in item.inputs if parent >= start))
        if data and data[-1] >= i:
            raise ValueError("non-causal input")
        deps = set(data)
        if fence >= 0:
            deps.add(fence)
        memory = set()
        if kind in ("load", "store"):
            if dynamic:
                if item.address is None:
                    raise ValueError("missing address")
                keys = range(coordinate[item.address], coordinate[item.address + site['bytes']])
                intervals += len(keys)
                if intervals > 262144:
                    raise ValueError("memory overlap budget exceeded, reduce window size")
            else:
                keys = (0,)
            for byte in keys:
                if byte in last_store:
                    memory.add(last_store[byte])
                if kind == "store":
                    memory.update(loads.pop(byte, ()))
                    last_store[byte] = i
                else:
                    loads[byte].add(i)
            deps.update(memory)
        if kind == "barrier":
            deps.update(outstanding)
            last_store.clear()
            loads.clear()
            outstanding.clear()
            fence = i
        outstanding.difference_update(deps)
        outstanding.add(i)
        edges += len(deps)
        if edges > 262144:
            raise ValueError("edge budget exceeded, reduce window size")
        cut = item.missing + sum(parent < start for parent in item.inputs)
        node = dict(site=item.site, kind=kind, op=site["op"], deps=sorted(deps), data=data,
                    memory=sorted(memory), guard=max(-1, item.guard - start), cut=cut,
                    line=site['line'], column=site['column'])
        if 'address_source' in site:
            pointer=site['address_source']
            if dynamic:
                pointer=item.inputs[site['uses'].index(pointer)]
            node['address_inputs']=[pointer-start] if pointer-start in data else []
        if item.arguments: node['arguments']=list(item.arguments)
        for field in ("file", "object", "bytes", "callee", "inlined_at","result"):
            if field in site:
                node[field] = site[field]
        nodes.append(node)
    result=dict(format="stx.region.1", function=fn['function'], start=start, nodes=nodes,
                mode="observed" if dynamic else "basic-block")
    if 'arguments' in fn:
        result['arguments']=fn['arguments']
        result['closed_call']=start==0 and nodes[-1]['op']=='ret' and not any(n['cut'] for n in nodes)
    return result


def location(node):
    return f"{node.get('file', '?')}:{node['line']}:{node['column']}"


def path(nodes, load, guarded):
    finish = []
    previous = []
    for node in nodes:
        parent = max(node['deps'], key=finish.__getitem__, default=-1)
        guard = node['guard']
        if guarded and guard >= 0 and (parent < 0 or finish[guard] > finish[parent]):
            parent = guard
        latency = load if node['kind'] == 'load' else LATENCY[node['kind']]
        finish.append(latency + (finish[parent] if parent >= 0 else 0))
        previous.append(parent)
    end = max(range(len(nodes)), key=finish.__getitem__)
    chain = []
    index = end
    while index >= 0:
        chain.append(index)
        index = previous[index]
    chain.reverse()
    return finish, chain


def describe(graph, load=8):
    nodes = graph['nodes']
    finish, chain = path(nodes, load, False)
    kinds = Counter(node['kind'] for node in nodes)
    route = Counter(nodes[i]['kind'] for i in chain)
    span = finish[chain[-1]]
    def cost(kind):
        return load if kind == 'load' else LATENCY[kind]
    def split(counts):
        transport = load * counts['load'] + LATENCY['store'] * counts['store']
        decision = counts['predicate'] + counts['select'] + counts['jump']
        barriers = counts['barrier']
        work = sum(n * cost(k) for k, n in counts.items())
        return dict(transport=transport, transform=work-transport-decision-barriers,
                    decision=decision, opaque=barriers)
    critical = split(route)
    work = split(kinds)
    resolving = [i for i, row in enumerate(nodes) if row['kind'] in ('predicate', 'select')]
    slow = max(resolving, key=finish.__getitem__, default=None)
    # Count load layers through operand edges only. An ordering barrier is not a pointer.
    layers = []
    last = [0] * len(nodes)
    for i, row in enumerate(nodes):
        layers.append(int(row['kind'] == 'load') + max((layers[j] for j in row['data']), default=0))
        for j in row['data']:
            last[j] = i
    delta = [0] * (len(nodes) + 1)
    for i, end in enumerate(last):
        if end > i:
            delta[i] += 1
            delta[end] -= 1
    peak = live = 0
    for change in delta:
        live += change
        peak = max(peak, live)
    tip = max(range(len(layers)), key=layers.__getitem__)
    depth = max((layers[i] for i in resolving), default=0)
    actions = []
    if depth >= 2:
        actions.append("late predicate: keep outcome metadata near the source or partition work")
    if layers[tip] >= 3:
        actions.append("dependent loads: inspect address origins and interleave independent requests")
    if critical["transform"] >= max(12, span * .65):
        actions.append("serial transforms: test independent accumulators or a proven reformulation")
    if kinds["barrier"]:
        actions.append("opaque boundaries: inspect callee effects before moving work")
    if peak >= 16:
        actions.append("live overlap: measure actual spill traffic before hoisting more work")
    result = {k: v for k, v in graph.items() if k != 'nodes'}
    result.update(count=len(nodes), kinds=dict(kinds), work=work, span=span, critical=critical,
                  operand_load_depth=layers[tip], predicate_load_depth=depth, peak_live_values=peak,
                  predicate_ready=finish[slow] if slow is not None else None, load_cost=load,
                  predicate_location=location(nodes[slow]) if slow is not None else None,
                  predicate_kind=nodes[slow]['kind'] if slow is not None else None,
                  live_in_uses=sum(node["cut"] for node in nodes),
                  ideal_overlap=round(sum(work.values()) / max(1, span), 3), actions=actions,
                  start_location=location(nodes[0]), chain=chain,
                  landmarks=[dict(index=i, op=nodes[i]["op"], location=location(nodes[i])) for i in chain[:5]+chain[max(5,len(chain)-3):]])
    if graph['mode'] == 'observed':
        result["guarded_span"] = max(path(nodes, load, True)[0])
    return result
