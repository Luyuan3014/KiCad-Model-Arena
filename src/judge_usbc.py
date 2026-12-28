"""Dedicated V3-T T1 judge for usb-c-sink (UsbSink), sharing judge.py parsers and preview helpers."""
from collections import Counter
import math
from pathlib import Path
from judge import (GROUP_MAX, _kids, _kid, _num, _num_clean, preview as _preview,
                   routing_quality, sexp)
from judge_circuit import CircuitJudge, resistance

PROJECT = 'UsbSink'
VALUES = {
    'J1': 'USB-C', 'R1': '5.1k', 'R2': '5.1k', 'F1': '500mA', 'U2': 'USBLC6-2SC6',
    'U1': 'AMS1117-3.3', 'C1': '10u', 'C2': '22u', 'R3': '1k', 'D1': 'GREEN', 'J2': 'OUT',
}
FOOTPRINTS = {
    'J1': 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12',
    'R1': 'Resistor_SMD:R_0805_2012Metric',
    'R2': 'Resistor_SMD:R_0805_2012Metric',
    'F1': 'Fuse:Fuse_1206_3216Metric',
    'U2': 'Package_TO_SOT_SMD:SOT-23-6',
    'U1': 'Package_TO_SOT_SMD:SOT-223-3_TabPin2',
    'C1': 'Capacitor_SMD:C_0805_2012Metric',
    'C2': 'Capacitor_SMD:C_1206_3216Metric',
    'R3': 'Resistor_SMD:R_0805_2012Metric',
    'D1': 'LED_SMD:LED_0805_2012Metric',
    'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical',
}
NONPOLAR = ('F1', 'R1', 'R2', 'R3', 'C1', 'C2')
NC_PINS = frozenset({'J1.A8', 'J1.B8'})
FLOW = ('J1', 'U2', 'U1', 'J2')
NET_GROUPS = (
    'J1.A4 J1.A9 J1.B4 J1.B9 F1.1 U2.5',
    'J1.A1 J1.A12 J1.B1 J1.B12 J1.SH U2.2 U1.1 R1.2 R2.2 C1.2 C2.2 D1.1 J2.3',
    'J1.A5 R1.1',
    'J1.B5 R2.1',
    'J1.A6 J1.B6 U2.1 U2.6 J2.4',
    'J1.A7 J1.B7 U2.3 U2.4 J2.5',
    'F1.2 U1.3 C1.1 J2.1',
    'U1.2 C2.1 R3.1 J2.2',
    'R3.2 D1.2',
)
PINS_BY_REF = {
    'J1': ('A1', 'A12', 'B1', 'B12', 'SH', 'A4', 'A9', 'B4', 'B9', 'A5', 'B5', 'A6', 'B6', 'A7', 'B7'),
    'R1': ('1', '2'), 'R2': ('1', '2'), 'F1': ('1', '2'), 'U2': ('1', '2', '3', '4', '5', '6'),
    'U1': ('1', '2', '3'), 'C1': ('1', '2'), 'C2': ('1', '2'), 'R3': ('1', '2'),
    'D1': ('1', '2'), 'J2': ('1', '2', '3', '4', '5'),
}


def _token(pin):
    return pin.split('.')[0] if pin.split('.')[0] in NONPOLAR else pin


def _group(text):
    return tuple(sorted(_token(t) for t in text.split()))


def _esd_swapped(group):
    swap = {'U2.1': 'U2.3', 'U2.6': 'U2.4', 'U2.3': 'U2.1', 'U2.4': 'U2.6'}
    return tuple(swap.get(t, t) for t in group)


BASE_GROUPS = tuple(_group(text) for text in NET_GROUPS)
EXPECTED = Counter(BASE_GROUPS)
TOPOLOGIES = (EXPECTED, Counter(_esd_swapped(g) for g in BASE_GROUPS))
EXPECTED_PINS = Counter(f'{ref}.{pin}' for ref, pins in PINS_BY_REF.items() for pin in pins)

assert len(VALUES) == len(FOOTPRINTS) == 11 and len(BASE_GROUPS) == len(EXPECTED) == 9
assert sum(len(g) for g in BASE_GROUPS) == sum(EXPECTED_PINS.values()) == 43
assert sum(1 for token in (t for g in BASE_GROUPS for t in g) if token in NONPOLAR) == 2 * len(NONPOLAR)
assert not (NC_PINS & set(EXPECTED_PINS))


def _segments(pcb):
    out = []
    for seg in _kids(pcb, 'segment'):
        w, nt = _kid(seg, 'width'), _kid(seg, 'net')
        width = _num(w[1]) if w and len(w) > 1 else 0.0
        net = ''
        if nt:
            net = str(nt[1]) if len(nt) == 2 else (str(nt[2]) if len(nt) > 2 else '')
        out.append((width, net))
    return out


_POWER_PINS = (('J1', 'A4'), ('U2', '5'), ('U1', '3'), ('J2', '1'), ('U1', '1'), ('J1', 'A1'), ('J2', '3'), ('D1', '1'))


def _power_nets(fps):
    # Check literal power net names plus names resolved from physical pad membership (renamed nets cannot hide thin power tracks).
    names = {'VBUS_RAW', '+5V', 'GND'}
    for ref, pin in _POWER_PINS:
        for pad in (fps.get(ref) or {}).get('pads', []):
            if pad[0] == pin and pad[3]:
                names.add(pad[3])
    return names


class UsbSinkJudge(CircuitJudge):
    def value_ok(self, ref, value):
        text = (value or '').strip()
        if ref in ('R1', 'R2'):
            ohms = resistance(text)
            return ohms is not None and 5049 - 1e-6 <= ohms <= 5151 + 1e-6
        if ref == 'R3':
            ohms = resistance(text)
            return ohms is not None and 990 - 1e-6 <= ohms <= 1010 + 1e-6
        return text == self.spec['values'][ref]

    def component_ok(self, ref, value, fp):
        return self.value_ok(ref, value) and (fp or '').strip() == self.spec['footprints'][ref]

    def check(self, root):
        spec = self.spec
        values = spec['values']
        if root is None:
            return dict(parts=0, values=0, nets=0, wiring=False, bom=False, missing=[' '.join(g) for g in spec['net_groups']])
        parts = root.findall('components/comp')
        bom, fps = {}, {}
        for c in parts:
            ref = c.get('ref') or ''
            bom[ref] = c.findtext('value') or ''
            fps[ref] = (c.findtext('footprint') or '').strip()
        values_ok = sum(self.value_ok(r, bom.get(r, '')) for r in values)
        groups, pins = Counter(), Counter()
        sbu_used = False
        for net in root.findall('nets/net'):
            nodes = []
            for node in net.findall('node'):
                ref = node.get('ref') or ''
                pin = node.get('pin') or ''
                if not ref or ref.startswith('#'):
                    continue
                nodes.append(f'{ref}.{pin}')
            nc = [p for p in nodes if p in spec['nc']]
            if nc:
                if len(nodes) == 1 and len(nc) == 1:
                    continue
                sbu_used = True
            for pin in nodes:
                pins[pin] += 1
            group = [_token(p) for p in nodes if p not in spec['nc']]
            if group:
                groups[tuple(sorted(group))] += 1
        expected = max(spec['topologies'], key=lambda e: (e & groups).total())
        wiring = pins == spec['pins'] and groups == expected and not sbu_used
        bom_ok = (len(parts) == len(values) and set(bom) == set(values)
                  and all(fps.get(r) and self.component_ok(r, bom[r], fps[r]) for r in values))
        missing = [' '.join(g) for g in (expected - groups).elements()]
        return dict(parts=len(parts), values=values_ok, nets=(expected & groups).total(),
                    wiring=wiring, bom=bom_ok, missing=missing)

    def preview(self, cli, folder, review, kind, project=None):
        return _preview(cli, folder, review, kind, project=project or self.spec['project'])

    @staticmethod
    def _inside(point, edge):
        x0, y0, x1, y1 = edge
        return x0 - 1e-9 <= point[0] <= x1 + 1e-9 and y0 - 1e-9 <= point[1] <= y1 + 1e-9

    @staticmethod
    def _board_ok(pcb):
        edge = pcb['edge'] if pcb else None
        if not edge:
            return False
        x0, y0, x1, y1 = edge
        return (abs((x1 - x0) - 55) <= 1 + 1e-6 and abs((y1 - y0) - 35) <= 1 + 1e-6
                and abs(x0 - 100) <= 1 + 1e-6 and abs(y0 - 80) <= 1 + 1e-6)

    def _front_inside(self, fps, edge):
        refs = list(self.spec['values'])
        return len(fps) == len(refs) and all(
            r in fps and fps[r]['layer'] == 'F.Cu' and self._inside(fps[r]['pos'], edge) for r in refs)

    def _placement_ok(self, fps, edge):
        refs = list(self.spec['values'])
        if any(r not in fps for r in refs) or len(fps) != len(refs):
            return False
        pos = {r: fps[r]['pos'] for r in refs}
        if not self._x_flow_ok(pos) or not self._min_dist_ok(pos.values(), 5):
            return False
        jx, jy = pos['J1']
        ux, uy = pos['U2']
        if abs(jx - 105.5) > 1 + 1e-6 or abs(jy - 97.5) > 2 + 1e-6:
            return False
        if math.hypot(jx - ux, jy - uy) > 12 + 1e-6:
            return False
        pads = fps['J1'].get('pads') or []
        return bool(pads) and all(self._inside((p[1], p[2]), edge) for p in pads)

    def _layout_gate(self, pcb):
        if not pcb or not self._board_ok(pcb):
            return False
        edge, fps = pcb['edge'], pcb['fps']
        return self._front_inside(fps, edge) and self._placement_ok(fps, edge)

    def score(self, folder, review, state, project=None):
        spec = self.spec
        values = spec['values']
        n = len(values)
        refs = list(values)
        sch, pcb, net_root = self._parse_sources(folder, review, project or spec['project'])
        r = self.check(net_root)
        rep = self._reports(review)
        sch_ok, tracks_ok = self._design_prereq(sch, pcb)
        items = []

        def add(group, name, got, limit, note):
            got = _num_clean(max(0, min(limit, got)))
            items.append(dict(group=group, name=name, got=got, max=limit, ok=got >= limit, note=note))

        # 电路连接 /34
        net_ok = net_root is not None and sch_ok
        matched = r['nets'] if net_ok else 0
        add('电路连接', '功能网络', 26 * matched / spec['net_count'], 26,
            f'匹配 {matched}/{spec["net_count"]} 个标准网络')
        add('电路连接', '完整引脚与极性', 8 if (net_ok and r['wiring']) else 0, 8,
            '全部引脚连接、极性正确、SBU 未接且 ESD 通道整组（无极性两脚件允许互换）' if (net_ok and r['wiring'])
            else '存在缺引脚、错网、极性接反、SBU 接入、ESD 通道拆分、多引脚或原理图不完整')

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
            ('位置达标，' if flow_sch else '位置不符，') + ' → '.join(spec['flow']))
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
        edge = pcb['edge'] if pcb else None
        board_ok = bool(pcb and self._board_ok(pcb) and len(fp_pos) == n)
        add('PCB', '板框保留', 4 if board_ok else 0, 4, '板框 55×35 mm @ (100,80)（容差 1 mm）')
        front_in = bool(pcb and edge and self._front_inside(fps, edge))
        add('PCB', '正面与板内', 4 if front_in else 0, 4,
            f'封装正面且原点位于板框内 {sum(1 for rf in refs if rf in fps and fps[rf]["layer"] == "F.Cu")}/{n}')
        placement = bool(pcb and edge and self._placement_ok(fps, edge))
        jnote = ''
        if 'J1' in fps and 'U2' in fps:
            d = math.hypot(fps['J1']['pos'][0] - fps['U2']['pos'][0], fps['J1']['pos'][1] - fps['U2']['pos'][1])
            jnote = f'，J1 ({fps["J1"]["pos"][0]:.1f},{fps["J1"]["pos"][1]:.1f})，dist(J1,U2)={d:.1f} mm（需 ≤12）'
        add('PCB', '布局流向与间距', 4 if placement else 0, 4,
            ('x 流向、5 mm 间距、J1 贴边与焊盘在板内、U2 近 J1 均达标' if placement
             else '流向/间距/J1 贴边或 U2 近 J1 不达标') + jnote)
        segs = []
        if pcb:
            try:
                raw_pcb = (Path(folder) / f'{project or spec["project"]}.kicad_pcb').read_text('utf-8')
                segs = _segments(sexp(raw_pcb))
            except (OSError, ValueError):
                segs = []
        widths = [w for w, _ in segs]
        power = _power_nets(fps) if pcb else set()
        power_ok = all(w >= 0.5 - 1e-6 for w, net in segs if net in power)
        min_w = min(widths) if widths else 0.0
        trk_ok = len(segs) >= spec['min_tracks'] and bool(segs) and min_w >= 0.25 - 1e-6 and power_ok
        add('PCB', '走线与线宽', 4 if trk_ok else 0, 4,
            f'走线 {len(segs)} 段（需 ≥{spec["min_tracks"]}），最小线宽 {min_w:.2f} mm（需 ≥0.25），'
            f'电源网 {"/".join(sorted(power))} 线宽 ≥0.5 mm：{"达标" if power_ok else "不达标"}')
        open_n = rep['open']
        fp_n = len(fps) if pcb else 0
        route_ok = sch_ok and open_n is not None and open_n == 0 and fp_n == n and len(fp_pos) == n and tracks_ok
        add('PCB', '全部布通', 4 if route_ok else 0, 4,
            f"DRC 未连接 {open_n if open_n is not None else '—'}（需 0），封装 {fp_n}/{n} 且有实有走线")
        silk_txt = pcb['silk_texts'] if pcb else []
        silk_n = pcb['silk_items'] if pcb else 0
        silk_ok = len(fp_pos) == n and silk_n >= spec['min_silk'] and any('+' in t for t in silk_txt)
        add('PCB', '丝印标识', 4 if silk_ok else 0, 4,
            f"正面丝印 {silk_n} 个（需 ≥{spec['min_silk']}），电源/极性“+”标识 {'有' if any('+' in t for t in silk_txt) else '无'}")

        # 验证 /12 (3 x 4) — real files plus current schematic/track prerequisites; stale reports never score alone.
        net_parts = r['parts'] if net_ok else 0
        erc_n, drc_n, par_n = rep['erc'], rep['drc'], rep['parity']
        add('验证', 'ERC 无错误', 4 if (erc_n is not None and erc_n == 0 and net_parts == n and sch_ok) else 0, 4,
            f"ERC 错误 {erc_n if erc_n is not None else '—'}（需 0），网表器件 {net_parts}/{n}")
        add('验证', 'DRC 无错误且布通', 4 if (drc_n is not None and drc_n == 0 and open_n == 0 and fp_n == n and r['wiring'] and sch_ok and tracks_ok) else 0, 4,
            f"DRC 错误 {drc_n if drc_n is not None else '—'}，未连接 {open_n if open_n is not None else '—'}，网表正确 {r['wiring']}")
        add('验证', '图板一致', 4 if (par_n is not None and par_n == 0 and net_parts == n and fp_n == n and len(fp_pos) == n and sch_ok) else 0, 4,
            f"图板差异 {par_n if par_n is not None else '—'}（需 0），网表/PCB 数量 {net_parts}/{fp_n}")

        routing_quality(items, review, state)
        assert {g: sum(i['max'] for i in items if i['group'] == g) for g in GROUP_MAX} == GROUP_MAX
        return _num_clean(sum(i['got'] for i in items)), items


USBC_SPEC = dict(project=PROJECT, values=VALUES, footprints=FOOTPRINTS, nonpolar=NONPOLAR,
                 net_groups=BASE_GROUPS, expected=EXPECTED, topologies=TOPOLOGIES,
                 pins=EXPECTED_PINS, nc=NC_PINS, net_count=9, flow=FLOW,
                 min_wires=14, min_wlen=100, min_tracks=18, min_silk=12)
JUDGE = UsbSinkJudge(USBC_SPEC)
