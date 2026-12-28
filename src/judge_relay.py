"""Dedicated V3-T T2 judge for relay-driver (RelayDriver), sharing judge.py parsers and CircuitJudge base."""
from collections import Counter
import math
import re
from pathlib import Path
from judge import (GROUP_MAX, _kids, _kid, _num, _num_clean, _prop, _xy,
                   preview as _preview, routing_quality, sexp)
from judge_circuit import CircuitJudge, resistance

PROJECT = 'RelayDriver'
VALUES = {
    'J1': 'PWR', 'J2': 'CTRL', 'K1': 'G5LE-1', 'Q1': 'BC547B', 'R1': '820~1780Ω', 'R2': '10k',
    'R3': '2.2k', 'C1': '100n', 'D1': '1N4007', 'D2': 'RED', 'J3': 'LOAD',
}
FOOTPRINTS = {
    'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'K1': 'Relay_THT:Relay_SPDT_Omron-G5LE-1',
    'Q1': 'Package_TO_SOT_THT:TO-92_Inline',
    'R1': 'Resistor_SMD:R_0805_2012Metric',
    'R2': 'Resistor_SMD:R_0805_2012Metric',
    'R3': 'Resistor_SMD:R_0805_2012Metric',
    'C1': 'Capacitor_SMD:C_0805_2012Metric',
    'D1': 'Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal',
    'D2': 'LED_THT:LED_D3.0mm',
    'J3': 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical',
}
NONPOLAR = ('R1', 'R2', 'R3', 'C1')
FLOW = ('J2', 'Q1', 'K1', 'J3')
NET_GROUPS = (
    'J1.1 K1.2 D1.1 R3.1 C1.1',
    'J1.2 J2.2 Q1.3 R2.2 C1.2',
    'J2.1 R1.1',
    'R1.2 R2.1 Q1.2',
    'Q1.1 K1.5 D1.2 D2.1',
    'R3.2 D2.2',
    'K1.1 J3.1',
    'K1.3 J3.2',
    'K1.4 J3.3',
)
PINS_BY_REF = {
    'J1': ('1', '2'), 'J2': ('1', '2'), 'K1': ('1', '2', '3', '4', '5'),
    'Q1': ('1', '2', '3'), 'R1': ('1', '2'), 'R2': ('1', '2'), 'R3': ('1', '2'),
    'C1': ('1', '2'), 'D1': ('1', '2'), 'D2': ('1', '2'), 'J3': ('1', '2', '3'),
}
CONTACT_PADS = frozenset({('K1', '1'), ('K1', '3'), ('K1', '4'), ('J3', '1'), ('J3', '2'), ('J3', '3')})
CONTACT_NET_NAMES = frozenset({'COM', 'NO', 'NC'})
POWER_NET_NAMES = frozenset({'+12V', 'GND', 'COLLECTOR', 'COM', 'NO', 'NC'})
# Fixed pins of the six >=0.5 mm nets (both K1 coil ends included so either symmetric wiring is covered).
POWER_PADS = frozenset({
    ('J1', '1'), ('K1', '2'), ('K1', '5'), ('D1', '1'),
    ('J1', '2'), ('J2', '2'), ('Q1', '3'),
    ('Q1', '1'), ('D1', '2'), ('D2', '1'),
    ('K1', '1'), ('J3', '1'), ('K1', '3'), ('J3', '2'), ('K1', '4'), ('J3', '3'),
})
# Exact unrounded Ib_min (≈1.07282 mA, shown as ≈1.073 mA in spec) so 1.78k passes and 1.8k fails.
IB_MIN_A = 5.0 * ((12.6 - 0.25) / (360.0 * 0.9) + (12.6 - 1.8 - 0.25) / 2200.0) / 200.0


def _token(pin):
    return pin.split('.')[0] if pin.split('.')[0] in NONPOLAR else pin


def _group(text):
    return tuple(sorted(_token(t) for t in text.split()))


def _coil_swapped(group):
    swap = {'K1.2': 'K1.5', 'K1.5': 'K1.2'}
    return tuple(swap.get(t, t) for t in group)


BASE_GROUPS = tuple(_group(text) for text in NET_GROUPS)
EXPECTED = Counter(BASE_GROUPS)
TOPOLOGIES = (EXPECTED, Counter(_coil_swapped(g) for g in BASE_GROUPS))
EXPECTED_PINS = Counter(f'{ref}.{pin}' for ref, pins in PINS_BY_REF.items() for pin in pins)

assert len(VALUES) == len(FOOTPRINTS) == 11 and len(BASE_GROUPS) == len(EXPECTED) == 9
assert sum(len(g) for g in BASE_GROUPS) == sum(EXPECTED_PINS.values()) == 27


def _net_ids(node):
    net = _kid(node, 'net')
    if not net or len(net) < 2:
        return frozenset()
    ids = {str(net[1])}
    if len(net) > 2:
        ids.add(str(net[2]))
    return frozenset(x for x in ids if x)


def _segments(tree):
    out = []
    for seg in _kids(tree, 'segment'):
        w = _kid(seg, 'width')
        width = _num(w[1]) if w and len(w) > 1 else 0.0
        st, en = _xy(_kid(seg, 'start')), _xy(_kid(seg, 'end'))
        out.append((width, _net_ids(seg), st, en))
    return out


def _pt_seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _seg_dist(a, b, c, d):
    # 2D exact minimum distance between two line segments (0 when intersecting).
    def cross(o, u, v):
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])
    if cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0:
        return 0.0
    return min(_pt_seg_dist(a, c, d), _pt_seg_dist(b, c, d), _pt_seg_dist(c, a, b), _pt_seg_dist(d, a, b))


def _copper_sides(tree):
    pads = []
    contact_nets = set(CONTACT_NET_NAMES)
    power_nets = set(POWER_NET_NAMES)
    for f in _kids(tree, 'footprint'):
        rp = _prop(f, 'Reference')
        ref = rp[2] if rp and len(rp) > 2 else next((t[2] for t in _kids(f, 'fp_text') if len(t) > 2 and t[1] == 'reference'), '')
        tr = _kid(f, 'transform')
        if tr:
            fx, fy = _xy(_kid(tr, 'translate')) or (0.0, 0.0)
            rot = _kid(tr, 'rotate')
            ang = _num(rot[1]) if rot and len(rot) > 1 else 0.0
        else:
            at = _kid(f, 'at')
            fx, fy = _xy(at) or (0.0, 0.0)
            ang = _num(at[3]) if at and len(at) > 3 else 0.0
        rad = math.radians(ang)
        for p in _kids(f, 'pad'):
            pxy = _xy(_kid(p, 'at'))
            if not pxy:
                continue
            sx, sy = _xy(_kid(p, 'size')) or (0.0, 0.0)
            px, py = pxy
            gx = fx + px * math.cos(rad) + py * math.sin(rad)
            gy = fy - px * math.sin(rad) + py * math.cos(rad)
            nets = _net_ids(p)
            pin = str(p[1]) if len(p) > 1 else ''
            pads.append(((ref, pin), gx, gy, math.hypot(sx, sy) / 2.0))
            if (ref, pin) in CONTACT_PADS:
                contact_nets.update(nets)
            if (ref, pin) in POWER_PADS:
                power_nets.update(nets)

    contact, other = [], []
    for (ref, pin), gx, gy, r in pads:
        item = ((gx, gy), (gx, gy), r)
        (contact if (ref, pin) in CONTACT_PADS else other).append(item)

    segs = _segments(tree)
    for w, net_ids, st, en in segs:
        if st and en:
            item = (st, en, max(0.0, w / 2.0))
            (contact if net_ids & contact_nets else other).append(item)
    for via in _kids(tree, 'via'):
        at = _xy(_kid(via, 'at'))
        if at:
            vs = _kid(via, 'size')
            diam = _num(vs[1]) if vs and len(vs) > 1 else 0.0
            item = (at, at, max(0.0, diam / 2.0))
            (contact if _net_ids(via) & contact_nets else other).append(item)

    zones = len(_kids(tree, 'zone'))
    min_gap = None
    if contact and other:
        min_gap = min(_seg_dist(a1, a2, b1, b2) - ra - rb for a1, a2, ra in contact for b1, b2, rb in other)
    power_segs = [(w, net_ids) for w, net_ids, _st, _en in segs]
    return dict(min_gap=min_gap, zones=zones, power_nets=power_nets, segs=power_segs)


class RelayJudge(CircuitJudge):
    def value_ok(self, ref, value):
        text = (value or '').strip()
        if ref == 'R1':
            ohms = resistance(text)
            return bool(ohms is not None and 820 - 1e-6 <= ohms <= 1780 + 1e-6
                        and (2.97 - 0.9) / ohms - 0.9 / 10000 >= IB_MIN_A - 1e-12)
        if ref == 'R2':
            ohms = resistance(text)
            return ohms is not None and 9900 - 1e-6 <= ohms <= 10100 + 1e-6
        if ref == 'R3':
            ohms = resistance(text)
            return ohms is not None and 2178 - 1e-6 <= ohms <= 2222 + 1e-6
        return text == self.spec['values'][ref]

    def component_ok(self, ref, value, fp):
        return self.value_ok(ref, value) and (fp or '').strip() == self.spec['footprints'][ref]

    def preview(self, cli, folder, review, kind, project=None):
        return _preview(cli, folder, review, kind, project=project or self.spec['project'])

    @staticmethod
    def _board_ok(pcb):
        edge = pcb['edge'] if pcb else None
        if not edge:
            return False
        x0, y0, x1, y1 = edge
        return (abs((x1 - x0) - 60) <= 1 + 1e-6 and abs((y1 - y0) - 40) <= 1 + 1e-6
                and abs(x0 - 100) <= 1 + 1e-6 and abs(y0 - 80) <= 1 + 1e-6)

    def _front_inside(self, fps, edge):
        refs = list(self.spec['values'])
        return len(fps) == len(refs) and all(
            r in fps and fps[r]['layer'] == 'F.Cu' and self._inside(fps[r]['pos'], edge) for r in refs)

    @staticmethod
    def _inside(point, edge):
        x0, y0, x1, y1 = edge
        return x0 - 1e-9 <= point[0] <= x1 + 1e-9 and y0 - 1e-9 <= point[1] <= y1 + 1e-9

    def _placement_ok(self, fps):
        refs = list(self.spec['values'])
        if len(fps) != len(refs) or any(r not in fps for r in refs):
            return False
        pos = {r: fps[r]['pos'] for r in refs}
        flow_ok = (pos['J1'][0] < pos['Q1'][0] < pos['K1'][0] < pos['J3'][0]
                   and pos['J2'][0] < pos['Q1'][0])
        return flow_ok and self._min_dist_ok(pos.values(), 5)

    def _layout_gate(self, pcb):
        if not pcb or not self._board_ok(pcb):
            return False
        fps, edge = pcb['fps'], pcb['edge']
        return self._front_inside(fps, edge) and self._placement_ok(fps)

    @staticmethod
    def _load_pcb(folder, project):
        try:
            raw = (Path(folder) / f'{project}.kicad_pcb').read_text('utf-8')
        except OSError:
            return None, None, 0
        fp_cnt = len(re.findall(r'(?m)^\s*\(footprint\s+"', raw))
        try:
            tree = sexp(raw)
        except Exception:
            tree = None
        return raw, tree, fp_cnt

    def evaluate(self, folder, review, state=None, project=None):
        project = project or self.spec['project']
        n = len(self.spec['values'])
        sch, pcb, net_root = self._parse_sources(folder, review, project)
        r = self.check(net_root)
        rep = self._reports(review)
        _raw, tree, fp_cnt = self._load_pcb(folder, project)
        copper = _copper_sides(tree) if tree is not None else dict(min_gap=None, zones=0, segs=[], power_nets=set())
        fps_exact = bool(pcb and len(pcb['fps']) == n and set(pcb['fps']) == set(self.spec['values']))
        checks_zero = all(rep[k] is not None and rep[k] == 0 for k in ('erc', 'drc', 'open', 'parity'))
        sch_ok, tracks_ok = self._design_prereq(sch, pcb)
        iso_ok = tree is not None and fps_exact and copper['zones'] == 0 and copper['min_gap'] is not None and copper['min_gap'] >= 2.0 - 1e-6
        passed = bool(sch_ok and tracks_ok and r['bom'] and r['wiring'] and fp_cnt == n and fps_exact and checks_zero
                      and self._layout_gate(pcb) and iso_ok)
        out = dict(r, **rep, footprints=fp_cnt, passed=passed)
        if isinstance(state, dict):
            state.update(out)
            return state
        return out

    def score(self, folder, review, state, project=None):
        spec = self.spec
        values = spec['values']
        n = len(values)
        refs = list(values)
        project = project or spec['project']
        sch, pcb, net_root = self._parse_sources(folder, review, project)
        r = self.check(net_root)
        rep = self._reports(review)
        _raw, tree, fp_cnt = self._load_pcb(folder, project)
        copper = _copper_sides(tree) if tree is not None else dict(min_gap=None, zones=0, segs=[], power_nets=set())
        sch_ok, tracks_ok = self._design_prereq(sch, pcb)
        items = []

        def add(group, name, got, limit, note):
            got = _num_clean(max(0, min(limit, got)))
            items.append(dict(group=group, name=name, got=got, max=limit, ok=got >= limit, note=note))

        # 电路连接 /34
        net_ok = net_root is not None and sch_ok
        matched = r['nets'] if net_ok else 0
        add('电路连接', '功能网络', 26 * matched / spec['net_count'], 26, f'匹配 {matched}/{spec["net_count"]} 个标准网络')
        add('电路连接', '完整引脚与极性', 8 if (net_ok and r['wiring']) else 0, 8,
            '全部引脚连接且极性正确（无极性两脚件与 K1 线圈 2/5 允许按规则对调）' if (net_ok and r['wiring'])
            else '存在缺引脚、错网、极性接反、K1 触点/线圈混接、多引脚或原理图不完整')

        # 元件与封装 /10
        bom_refs = {c.get('ref') for c in net_root.findall('components/comp')} if net_root is not None else set()
        cnt_ok = net_ok and r['parts'] == n and bom_refs == set(values)
        add('元件与封装', '位号与数量', 2 if cnt_ok else 0, 2,
            f'网表器件 {r["parts"] if net_root is not None else 0}/{n}，位号集合 {"一致" if cnt_ok else "不一致"}')
        net_bom = {}
        if net_ok:
            for c in net_root.findall('components/comp'):
                net_bom[c.get('ref')] = (c.findtext('value') or '', (c.findtext('footprint') or '').strip())
        syms = sch['syms'] if sch else {}
        ok_cnt = 0
        for ref in values:
            v, fp = net_bom.get(ref, (syms.get(ref, {}).get('value', ''), syms.get(ref, {}).get('fp', '')))
            if fp and self.component_ok(ref, v, fp):
                ok_cnt += 1
        add('元件与封装', 'Value 与封装', 8 * ok_cnt / n, 8, f'Value 与封装同时正确 {ok_cnt}/{n} 件')

        # 原理图可读性 /20 (4 x 5)
        flow_sch = all(rf in syms and syms[rf]['pos'] for rf in spec['flow']) and \
            self._x_flow_ok({rf: syms[rf]['pos'] for rf in spec['flow']})
        add('原理图可读性', '信号流向', 5 if flow_sch else 0, 5,
            ('位置达标，' if flow_sch else '位置不符，') + 'x(J2) < x(Q1) < x(K1) < x(J3)')
        sch_pos = [syms[rf]['pos'] for rf in refs if rf in syms and syms[rf]['pos']]
        sch_sp = len(sch_pos) == n and self._min_dist_ok(sch_pos, 8)
        add('原理图可读性', '间距与分区', 5 if sch_sp else 0, 5,
            f'全部 {n} 件在位且原点两两间距 ≥8 mm' if sch_sp else '器件缺失或原理图间距不足 8 mm')
        w_ok = bool(sch) and sch['wires'] >= spec['min_wires'] and sch['wlen'] >= spec['min_wlen']
        add('原理图可读性', '导线与连接', 5 if w_ok else 0, 5,
            (f"导线 {sch['wires']} 段、总长 {sch['wlen']:.0f} mm" if sch else '原理图缺失') +
            f'（需 ≥{spec["min_wires"]} 段、≥{spec["min_wlen"]} mm）')
        vis_ok = len(sch_pos) == n and all(syms[rf]['ref_vis'] and syms[rf]['val_vis'] for rf in refs) and bool(sch) and sch['overlaps'] == 0
        add('原理图可读性', '标注清晰', 5 if vis_ok else 0, 5,
            f"可见位号与值完整、文字重叠 {sch['overlaps'] if sch else '—'} 处（需 0）")

        # PCB /24 (6 x 4)
        fps = pcb['fps'] if pcb else {}
        fp_pos = {rf: fps[rf]['pos'] for rf in refs if rf in fps}
        add('PCB', '板框保留', 4 if (self._board_ok(pcb) and len(fp_pos) == n) else 0, 4,
            '板框 60×40 mm @ (100,80)（容差 1 mm）')
        front_in = bool(pcb and pcb['edge'] and self._front_inside(fps, pcb['edge']))
        add('PCB', '正面与板内', 4 if front_in else 0, 4,
            f'封装正面且原点位于板框内 {sum(1 for rf in refs if rf in fps and fps[rf]["layer"] == "F.Cu")}/{n}')
        placement = bool(pcb and self._placement_ok(fps))
        add('PCB', '布局流向与间距', 4 if placement else 0, 4,
            'x(J1)<x(Q1)<x(K1)<x(J3) 且 x(J2)<x(Q1)、5 mm 间距' + ('达标' if placement else '不达标'))
        seg_pairs = copper['segs']
        widths = [w for w, _ in seg_pairs]
        min_w = min(widths) if widths else 0.0
        power_ok = all(w >= 0.5 - 1e-6 for w, net_ids in seg_pairs if net_ids & copper['power_nets'])
        trk_ok = tree is not None and len(seg_pairs) >= spec['min_tracks'] and min_w >= 0.25 - 1e-6 and power_ok and copper['zones'] == 0
        add('PCB', '走线与线宽', 4 if trk_ok else 0, 4,
            f'走线 {len(seg_pairs)} 段（需 ≥{spec["min_tracks"]}），最小线宽 {min_w:.2f} mm（需 ≥0.25），'
            f'六个功率网 ≥0.5 mm {"达标" if power_ok else "不达标"}，zone {copper["zones"]} 个（需 0）')
        iso_ok = tree is not None and len(fp_pos) == n and copper['zones'] == 0 and copper['min_gap'] is not None and copper['min_gap'] >= 2.0 - 1e-6
        add('PCB', '隔离间距', 4 if iso_ok else 0, 4,
            f"触点侧与其余侧铜边缘最小间距 {copper['min_gap']:.2f} mm（需 ≥2.0），zone {copper['zones']} 个"
            if copper['min_gap'] is not None else f'焊盘/铜几何不足，zone {copper["zones"]} 个（需 ≥2.0 mm 且 zone=0）')
        silk_txt = pcb['silk_texts'] if pcb else []
        silk_n = pcb['silk_items'] if pcb else 0
        silk_ok = len(fp_pos) == n and silk_n >= spec['min_silk'] and any('+' in t for t in silk_txt)
        add('PCB', '丝印标识', 4 if silk_ok else 0, 4,
            f'正面丝印 {silk_n} 个（需 ≥{spec["min_silk"]}），电源/极性“+”标识 {"有" if any("+" in t for t in silk_txt) else "无"}')

        # 验证 /12 (3 x 4)
        net_parts = r['parts'] if net_ok else 0
        open_n = rep['open']
        fp_n = len(fps) if pcb else 0
        erc_n, drc_n, par_n = rep['erc'], rep['drc'], rep['parity']
        add('验证', 'ERC 无错误', 4 if (erc_n is not None and erc_n == 0 and net_parts == n and sch_ok) else 0, 4,
            f'ERC 错误 {erc_n if erc_n is not None else "—"}（需 0），网表器件 {net_parts}/{n}')
        add('验证', 'DRC 无错误且布通',
            4 if (drc_n is not None and drc_n == 0 and open_n == 0 and fp_n == n and fp_cnt == n and r['wiring'] and sch_ok and tracks_ok) else 0, 4,
            f'DRC 错误 {drc_n if drc_n is not None else "—"}，未连接 {open_n if open_n is not None else "—"}，封装 {fp_n}/{n}，网表正确 {r["wiring"]}')
        add('验证', '图板一致',
            4 if (par_n is not None and par_n == 0 and net_parts == n and fp_n == n and fp_cnt == n and len(fp_pos) == n and sch_ok) else 0, 4,
            f'图板差异 {par_n if par_n is not None else "—"}（需 0），网表/PCB 数量 {net_parts}/{fp_n}')

        routing_quality(items, review, state or {})
        assert {g: sum(i['max'] for i in items if i['group'] == g) for g in GROUP_MAX} == GROUP_MAX
        return _num_clean(sum(i['got'] for i in items)), items


RELAY_SPEC = dict(project=PROJECT, values=VALUES, footprints=FOOTPRINTS, nonpolar=NONPOLAR,
                  net_groups=BASE_GROUPS, expected=EXPECTED, topologies=TOPOLOGIES,
                  pins=EXPECTED_PINS, net_count=9, flow=FLOW,
                  min_wires=14, min_wlen=90, min_tracks=20, min_silk=14)
JUDGE = RelayJudge(RELAY_SPEC)
