"""Shared physical checks. No task IDs, fixed reference designators or absolute board coordinates."""
from collections import Counter, defaultdict
import math
import re

import judge


def anchor_net(fps, anchor):
    ref, pin = anchor.split('.')
    return next((n for p, x, y, n in fps.get(ref, {}).get('pads', ()) if p == pin), '')


def connector_conflicts(tree, fps, edge):
    """Only infer side entry on rectangular boards with a recessed contact row and two rows of shell tabs."""
    outlines = [s for s in tree if isinstance(s, list) and judge._kid(s, 'layer') == ['layer', 'Edge.Cuts']]
    if not edge:
        return []
    if len(outlines) != 1 or outlines[0][0] != 'gr_rect':
        x0, y0, x1, y1 = edge
        corners = [(x0,y0), (x1,y0), (x1,y1), (x0,y1)]
        sides = {frozenset((a,b)) for a,b in zip(corners, corners[1:]+corners[:1])}
        if len(outlines) != 4 or any(s[0] != 'gr_line' for s in outlines) or sides != {
                frozenset(judge._xy(judge._kid(s, k)) for k in ('start','end')) for s in outlines}:
            return []
    issues = []
    for f in judge._kids(tree, 'footprint'):
        rp = judge._prop(f, 'Reference')
        if not rp or len(rp) < 3 or rp[2] not in fps:
            continue
        ref = rp[2]
        fp = fps[ref]
        name = fp['library'].lower()
        if 'receptacle' not in name or 'vertical' in name or fp['layer'] != 'F.Cu':
            continue
        pads = [p for p in judge._kids(f, 'pad') if judge._xy(judge._kid(p, 'at'))]
        row = [p[1:3] for p, raw in zip(fp['pads'], pads) if raw[2:3] == ['smd']]
        tabs = [p[1:3] for p, raw in zip(fp['pads'], pads) if raw[2:4] == ['thru_hole', 'oval']]
        if len(row) < 4 or len(tabs) < 4:
            continue
        for axis in (0, 1):
            depths = [p[axis] for p in row]
            tab_depths = [p[axis] for p in tabs]
            center = fp['pos'][axis]
            if max(depths)-min(depths) > 0.01 or not min(tab_depths) < center < max(tab_depths):
                continue
            if len({round(d, 3) for d in tab_depths}) != 2 or len({round(p[1-axis], 3) for p in row}) < 4:
                continue
            if min(tab_depths) <= depths[0] <= max(tab_depths):
                continue
            side = axis + (2 if depths[0] < center else 0)
            gap = abs(edge[side] - center)
            nearest = min(abs(v-fp['pos'][i % 2]) for i, v in enumerate(edge))
            reach = abs(depths[0]-center) + 3
            if nearest <= reach and gap > max(nearest + 2, reach):
                issues.append(f'{ref} 接点排与固定脚推断开口朝{"左上右下"[side]}，中心距该边 {gap:.1f} mm，最近板边 {nearest:.1f} mm')
    return issues


def power_distances(fps, root, ground):
    """Measure the nearest capacitor pad on each IC supply actually bypassed to ground."""
    if root is None or not ground:
        return []
    caps = defaultdict(list)
    for ref, fp in fps.items():
        if re.fullmatch(r'C\d+', ref) and any(n == ground for _, _, _, n in fp['pads']):
            for _, x, y, net in fp['pads']:
                if net and net != ground:
                    caps[net].append((x, y))
    dist = {}
    for node in root.findall('./nets/net/node'):
        ref, pin = node.get('ref', ''), node.get('pin')
        if not re.fullmatch(r'U\d+', ref) or node.get('pintype') not in ('power_in', 'power_out'):
            continue
        for p, x, y, net in fps.get(ref, {}).get('pads', ()):
            if p == pin and net in caps:
                key = f'{ref}.{pin}'
                dist[key] = min(dist.get(key, math.inf), min(math.dist((x,y), c) for c in caps[net]))
    return sorted(dist.items())


def silk(pcb, power):
    if not pcb or not pcb['edge']:
        return 0, '没有可核对的板框和丝印'
    x0, y0, x1, y1 = pcb['edge']
    marks = [(t.strip().upper(), pt) for t, pt in pcb['marks'] if x0 <= pt[0] <= x1 and y0 <= pt[1] <= y1]
    pads = [p for fp in pcb['fps'].values() for p in fp['pads'] if p[3] and p[3] == power]
    plus = any(t.startswith('+') and math.dist(pt, p[1:3]) <= 5 for t, pt in marks for p in pads)
    labels = []
    for fp in pcb['fps'].values():
        if not re.search('PinHeader|PinSocket|TerminalBlock', fp['library'], re.I) or len(fp['pads']) < 3:
            continue
        for pin, x, y, net in fp['pads']:
            if not net or net.startswith('unconnected-'):
                continue
            name = net.rsplit('/', 1)[-1].upper().lstrip('+')
            aliases = {name, name.split('_')[-1]}
            labels.append(any(t.lstrip('+') in aliases and math.dist(pt, (x,y)) <= 4 and
                              all(math.dist(pt, (x,y)) < math.dist(pt, p[1:3]) for p in fp['pads'] if p[0] != pin)
                              for t, pt in marks))
    note = f'正电源焊盘 5 mm 内正面 + 标识{"有" if plus else "无"}'
    if labels:
        return int(plus) + 2*sum(labels)/len(labels), note + f'，多针接口就近网名 {sum(labels)}/{len(labels)}'
    return 3*int(plus), note


def _span(points):
    # Prim's Euclidean minimum spanning tree is independent of track segmentation.
    rest = sorted(set(points))
    if not rest:
        return 0
    start = rest.pop()
    costs = {p: math.dist(start, p) for p in rest}
    total = 0
    while costs:
        p = min(costs, key=costs.get)
        total += costs.pop(p)
        for q in costs:
            costs[q] = min(costs[q], math.dist(p, q))
    return total


def _pairs(spans, fps, root):
    groups = defaultdict(dict)
    def add(ref, label, net):
        match = re.fullmatch(r'(.+?)([+-]|_P|_N)', label)
        if match and net in spans:
            groups[ref, match[1]][match[2] in ('+', '_P')] = net

    for n in sorted(spans):
        add('', n, n)
    if root is not None:
        for node in root.findall('./nets/net/node'):
            ref, pin = node.get('ref', ''), node.get('pin', '')
            label = node.get('pinfunction', '').removesuffix('_' + pin)
            if ref and pin and label:
                add(ref, label, anchor_net(fps, f'{ref}.{pin}'))
    return sorted({(g[True],g[False]) for g in groups.values() if len(g) == 2 and g[True] != g[False]})


def routing(tree, fps, ground, net_name, root=None):
    aliases = {n[1]: n[2] for n in judge._kids(tree, 'net') if len(n) > 2 and n[2]}
    for f in judge._kids(tree, 'footprint'):
        for p in judge._kids(f, 'pad'):
            net = judge._kid(p, 'net')
            if net and len(net) > 2 and net[2]:
                aliases[net[1]] = net[2]
    points = defaultdict(set)
    for fp in fps.values():
        for _, x, y, n in fp['pads']:
            if n:
                points[aliases.get(n, n)].add((x,y))
    ground = aliases.get(ground, ground)
    length, vias = Counter(), Counter()
    for kind in ('segment', 'arc', 'via'):
        for obj in judge._kids(tree, kind):
            net = net_name(obj)
            net = aliases.get(net, net)
            if kind == 'via':
                vias[net] += 1
                continue
            pts = [judge._xy(judge._kid(obj, k)) for k in (('start','mid','end') if kind == 'arc' else ('start','end'))]
            if not all(pts):
                return 0, '走线坐标缺失'
            length[net] += sum(math.dist(a,b) for a,b in zip(pts, pts[1:]))
    spans = {n: _span(ps) for n, ps in points.items() if len(ps) > 1}
    base = sum(s for n,s in spans.items() if n != ground)
    if not base or not any(length[n] > 0 for n in spans if n != ground):
        return 0, '缺少可量测的多焊盘网络或走线'
    ratio = sum(v for n,v in length.items() if n != ground) / base
    count = sum(v for n,v in vias.items() if n != ground)
    links = sum(len(points[n])-1 for n in spans if n != ground)
    def grade(value, good, bad):
        return max(0, min(1, (bad-value)/(bad-good)))
    grades = [grade(ratio, 1.45, 2.25), grade(count/links, 0.25, 1)]
    notes = [f'非地线长/焊盘最小生成树 {ratio:.2f}', f'非地过孔 {count}/{links} 条基准连接']
    if ground in spans:
        g = length[ground]/spans[ground]
        filled = any(aliases.get(net_name(z), net_name(z)) == ground and judge._kid(z, 'filled_polygon')
                     for z in judge._kids(tree, 'zone'))
        grades.append(grade(g, 1.3, 2) if g or filled else 0)
        notes.append(f'地线长/基准 {g:.2f}，{"有" if filled else "无"}已填充地铜')
    for n, other in _pairs(spans, fps, root):
        a, b = length[n], length[other]
        if not a and not b:
            continue
        skew = abs(a-b)/max(a,b)
        grades.append(min(grade(skew, .03, .15), grade(max(vias[n], vias[other]), 1, 4)))
        notes.append(f'{n} 与 {other} 整网线长差 {skew:.1%}，过孔 {vias[n]}/{vias[other]}')
    return round(5*sum(grades)/len(grades), 1), '；'.join(notes)
