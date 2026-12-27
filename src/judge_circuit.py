"""Dedicated V1 circuit judges for LED indicator and 555 single-LED tasks, sharing judge.py parsers."""
from collections import Counter
from pathlib import Path
import json, math, re, subprocess, sys
from judge import ET, GROUP_MAX, run, sexp, _sch_info, _pcb_info, _num_clean, footprint_ok, routing_quality, preview as _preview


def _spec(project, values, nonpolar, net_groups, flow, min_wires, min_wlen, min_tracks, min_silk):
    pins = Counter(f'{ref}.{i}' for ref in values for i in range(1, (8 if ref == 'U1' else 2) + 1))
    groups = [tuple(sorted(g.split())) for g in net_groups]
    expected = Counter(groups)
    assert len(expected) == len(groups), f'{project}: duplicate net group'
    nonpolar = tuple(nonpolar)
    tokens = Counter(t for g in groups for t in g)
    for r in nonpolar:
        assert tokens[r] == 2, f'{project}: nonpolar {r} must bridge exactly two nets'
    fixed_tokens = {t for t in tokens if t not in nonpolar}
    fixed_pins = {p for p in pins if p.split('.')[0] not in nonpolar}
    assert fixed_tokens == fixed_pins and sum(tokens.values()) == len(pins), f'{project}: pin coverage mismatch'
    return dict(project=project, values=dict(values), nonpolar=nonpolar, net_groups=[tuple(g) for g in groups],
                expected=expected, pins=pins, net_count=len(groups), flow=tuple(flow),
                min_wires=min_wires, min_wlen=min_wlen, min_tracks=min_tracks, min_silk=min_silk)


INDICATOR_SPEC = _spec(
    'Indicator',
    {'J1': 'POWER', 'R1': '1k', 'D1': 'RED'},
    ('R1',),
    ['J1.1 R1', 'R1 D1.2', 'D1.1 J1.2'],
    ('J1', 'R1', 'D1'),
    min_wires=3, min_wlen=30, min_tracks=3, min_silk=4,
)

TIMER_SPEC = _spec(
    'Timer',
    {'U1': 'TLC555CP', 'J1': 'POWER', 'R1': '10k', 'R2': '33k', 'R3': '2.2k',
     'C1': '4.7u', 'C2': '10n', 'C3': '100n', 'D1': 'RED'},
    ('R1', 'R2', 'R3', 'C2', 'C3'),
    ['J1.1 U1.4 U1.8 R1 C3', 'J1.2 U1.1 C1.2 C2 C3 D1.1', 'U1.7 R1 R2',
     'U1.2 U1.6 R2 C1.1', 'U1.5 C2', 'U1.3 R3', 'D1.2 R3'],
    ('J1', 'U1', 'D1'),
    min_wires=10, min_wlen=80, min_tracks=12, min_silk=10,
)


def _board_ok(pcb):
    edge = pcb['edge'] if pcb else None
    if not edge:
        return False
    x0, y0, x1, y1 = edge
    return abs((x1 - x0) - 60) <= 1 and abs((y1 - y0) - 38) <= 1 and abs(x0 - 100) <= 1 and abs(y0 - 80) <= 1


class CircuitJudge:
    """Four-method judge object (preview/netlist/audit/score) bound to an immutable spec."""

    def __init__(self, spec):
        self.spec = spec

    def component_ok(self, ref, value, fp):
        return self.value_ok(ref, value) and footprint_ok(ref, fp)

    def value_ok(self, ref, value):
        return value == self.spec['values'][ref]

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
        for net in root.findall('nets/net'):
            g = []
            for node in net.findall('node'):
                ref = node.get('ref') or ''
                pin = node.get('pin') or ''
                if not ref or ref.startswith('#'):
                    continue
                pins[f'{ref}.{pin}'] += 1
                g.append(ref if ref in spec['nonpolar'] else f'{ref}.{pin}')
            if g:
                groups[tuple(sorted(g))] += 1
        expected = max(spec.get('topologies', [spec['expected']]), key=lambda e: (e & groups).total())
        wiring = pins == spec['pins'] and groups == expected
        bom_ok = (len(parts) == len(values) and set(bom) == set(values)
                  and all(fps.get(r) and self.component_ok(r, bom[r], fps[r]) for r in values))
        missing = [' '.join(g) for g in (expected - groups).elements()]
        return dict(parts=len(parts), values=values_ok, nets=(expected & groups).total(),
                    wiring=wiring, bom=bom_ok, missing=missing)

    def preview(self, cli, folder, review, kind, project=None):
        return _preview(cli, folder, review, kind, project=project or self.spec['project'])

    def netlist(self, cli, folder, review, project=None):
        project = project or self.spec['project']
        xml = Path(review) / 'netlist.xml'
        run(cli, folder, xml, 'sch', 'export', 'netlist', '--format', 'kicadxml', f'{project}.kicad_sch')
        return self.check(ET.parse(xml).getroot())

    @staticmethod
    def _reports(review):
        review = Path(review)
        try:
            ed = json.loads((review / 'erc.json').read_bytes())
            ev = [v for s in ed['sheets'] for v in s['violations']]
            erc, ew = sum(v.get('severity') != 'warning' for v in ev), sum(v.get('severity') == 'warning' for v in ev)
        except (OSError, ValueError, KeyError, TypeError):
            erc = ew = None
        try:
            d = json.loads((review / 'drc.json').read_bytes())
            dv = d['violations']
            drc, dw = sum(v.get('severity') != 'warning' for v in dv), sum(v.get('severity') == 'warning' for v in dv)
            open_n, par_n = len(d['unconnected_items']), len(d['schematic_parity'])
        except (OSError, ValueError, KeyError, TypeError):
            drc = dw = open_n = par_n = None
        warns = (ew + dw) if ew is not None and dw is not None else None
        return dict(erc=erc, drc=drc, open=open_n, parity=par_n, warns=warns)

    @staticmethod
    def _parse_sources(folder, review, project):
        folder, review = Path(folder), Path(review)
        sch = pcb = net_root = None
        try:
            sch = _sch_info(sexp((folder / f'{project}.kicad_sch').read_text('utf-8')))
        except Exception:
            pass
        try:
            pcb = _pcb_info(sexp((folder / f'{project}.kicad_pcb').read_text('utf-8')))
        except Exception:
            pass
        try:
            net_root = ET.parse(review / 'netlist.xml').getroot()
        except Exception:
            pass
        return sch, pcb, net_root

    def _x_flow_ok(self, pos_of):
        flow = self.spec['flow']
        return all(pos_of[flow[i]][0] < pos_of[flow[i + 1]][0] for i in range(len(flow) - 1))

    @staticmethod
    def _min_dist_ok(pos_list, limit):
        pts = list(pos_list)
        return all(math.hypot(a[0] - b[0], a[1] - b[1]) >= limit - 1e-6 for i, a in enumerate(pts) for b in pts[i + 1:])

    def _layout_gate(self, pcb):
        spec = self.spec
        refs = list(spec['values'])
        if not pcb or not _board_ok(pcb):
            return False
        fps, (x0, y0, x1, y1) = pcb['fps'], pcb['edge']
        if any(r not in fps for r in refs) or len(fps) != len(refs):
            return False
        for r in refs:
            f = fps[r]
            fx, fy = f['pos']
            if f['layer'] != 'F.Cu' or not (x0 <= fx <= x1 and y0 <= fy <= y1):
                return False
        return self._x_flow_ok({r: fps[r]['pos'] for r in refs}) and self._min_dist_ok((fps[r]['pos'] for r in refs), 5)

    def _design_prereq(self, sch, pcb):
        targets = set(self.spec['values'])
        sch_ok = bool(sch and targets <= set(sch['syms']))
        tracks_ok = bool(pcb and len(pcb['widths']) > 0)
        return sch_ok, tracks_ok

    def evaluate(self, folder, review, state=None, project=None):
        """Read artifacts from disk (no CLI calls) and compute counts, flags and the passed hard gate."""
        project = project or self.spec['project']
        n = len(self.spec['values'])
        sch, pcb, net_root = self._parse_sources(folder, review, project)
        r = self.check(net_root)
        rep = self._reports(review)
        try:
            raw_pcb = (Path(folder) / f'{project}.kicad_pcb').read_text('utf-8')
            fp_cnt = len(re.findall(r'(?m)^\s*\(footprint\s+"', raw_pcb))
        except OSError:
            fp_cnt = 0
        fps_exact = bool(pcb and len(pcb['fps']) == n and set(pcb['fps']) == set(self.spec['values']))
        checks_zero = all(rep[k] is not None and rep[k] == 0 for k in ('erc', 'drc', 'open', 'parity'))
        sch_ok, tracks_ok = self._design_prereq(sch, pcb)
        passed = bool(sch_ok and tracks_ok and r['bom'] and r['wiring'] and fp_cnt == n and fps_exact and checks_zero and self._layout_gate(pcb))
        out = dict(r, **rep, footprints=fp_cnt, passed=passed)
        if isinstance(state, dict):
            state.update(out)
            return state
        return out

    def audit(self, cli, folder, review, state, project=None):
        project = project or self.spec['project']
        self.netlist(cli, folder, review, project=project)
        erc, drc = Path(review) / 'erc.json', Path(review) / 'drc.json'
        run(cli, folder, erc, 'sch', 'erc', '--severity-all', '--format', 'json', f'{project}.kicad_sch')
        run(cli, folder, drc, 'pcb', 'drc', '--refill-zones', '--schematic-parity', '--severity-all', '--format', 'json', f'{project}.kicad_pcb')
        self.evaluate(folder, review, state, project=project)

    def score(self, folder, review, state, project=None):
        spec = self.spec
        values = spec['values']
        n = len(values)
        refs = list(values)
        sch, pcb, net_root = self._parse_sources(folder, review, project or spec['project'])
        r = self.check(net_root)
        rep = self._reports(review)  # Only real report files on disk count; caller state is never trusted for credit.
        sch_ok, tracks_ok = self._design_prereq(sch, pcb)
        items = []

        def add(group, name, got, limit, note):
            got = _num_clean(max(0, min(limit, got)))
            items.append(dict(group=group, name=name, got=got, max=limit, ok=got >= limit, note=note))

        # 电路连接 /34
        net_ok = net_root is not None and sch_ok  # Stale netlist cannot substitute for missing/incomplete schematic.
        matched = r['nets'] if net_ok else 0
        add('电路连接', '功能网络', 26 * matched / spec['net_count'], 26, f'匹配 {matched}/{spec["net_count"]} 个标准网络')
        add('电路连接', '完整引脚与极性', 8 if (net_ok and r['wiring']) else 0, 8,
            '全部引脚连接且极性正确（无极性两脚件允许互换）' if (net_ok and r['wiring']) else '存在缺引脚、错网、极性接反、多引脚或原理图不完整')

        # 元件与封装 /10
        bom_refs = {c.get('ref') for c in net_root.findall('components/comp')} if net_root is not None else set()
        cnt_ok = net_ok and r['parts'] == n and bom_refs == set(values)
        add('元件与封装', '位号与数量', 2 if cnt_ok else 0, 2, f'网表器件 {r["parts"] if net_root is not None else 0}/{n}，位号集合 {"一致" if cnt_ok else "不一致"}')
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
        add('元件与封装', '型号与封装', 8 * ok_cnt / n, 8, f'Value 与封装同时正确 {ok_cnt}/{n} 件' + r.get('operating_note', '') + state.get('spice_note', ''))

        # 原理图可读性 /20 (4 × 5)
        flow_sch = all(rf in syms and syms[rf]['pos'] for rf in spec['flow']) and self._x_flow_ok({rf: syms[rf]['pos'] for rf in spec['flow']})
        order = spec.get('layout_note') or ' → '.join(spec['flow'])
        add('原理图可读性', '信号流向', 5 if flow_sch else 0, 5, ('位置达标，' if flow_sch else '位置不符，') + order)
        sch_pos = [syms[rf]['pos'] for rf in refs if rf in syms and syms[rf]['pos']]
        sch_sp = len(sch_pos) == n and self._min_dist_ok(sch_pos, 8)
        add('原理图可读性', '间距与分区', 5 if sch_sp else 0, 5, f'全部 {n} 件在位且原点两两间距 ≥8 mm' if sch_sp else '器件缺失或原理图间距不足 8 mm')
        w_ok = bool(sch) and sch['wires'] >= spec['min_wires'] and sch['wlen'] >= spec['min_wlen']
        add('原理图可读性', '导线与连接', 5 if w_ok else 0, 5,
            (f"导线 {sch['wires']} 段、总长 {sch['wlen']:.0f} mm" if sch else '原理图缺失') + f'（需 ≥{spec["min_wires"]} 段、≥{spec["min_wlen"]} mm）')
        vis_ok = len(sch_pos) == n and all(syms[rf]['ref_vis'] and syms[rf]['val_vis'] for rf in refs) and bool(sch) and sch['overlaps'] == 0
        add('原理图可读性', '标注清晰', 5 if vis_ok else 0, 5, f"可见位号与值完整、文字重叠 {sch['overlaps'] if sch else '—'} 处（需 0）")

        # PCB /24 (6 × 4)
        fps = pcb['fps'] if pcb else {}
        fp_pos = {rf: fps[rf]['pos'] for rf in refs if rf in fps}
        add('PCB', '板框保留', 4 if (_board_ok(pcb) and len(fp_pos) == n) else 0, 4, '板框 60×38 mm @ (100,80)（容差 1 mm）')
        x0, y0, x1, y1 = pcb['edge'] if pcb and pcb['edge'] else (0, 0, -1, -1)
        front_in = len(fp_pos) == n and all(fps[rf]['layer'] == 'F.Cu' and x0 <= fp_pos[rf][0] <= x1 and y0 <= fp_pos[rf][1] <= y1 for rf in refs)
        add('PCB', '正面与板内', 4 if front_in else 0, 4, f'封装正面且原点位于板框内 {sum(1 for rf in refs if rf in fps and fps[rf]["layer"] == "F.Cu")}/{n}')
        flow_pcb = len(fp_pos) == n and self._x_flow_ok(fp_pos) and self._min_dist_ok(fp_pos.values(), 5)
        add('PCB', '流向与间距', 4 if flow_pcb else 0, 4, f'布局顺序与两两原点间距 ≥5 mm（{"达标" if flow_pcb else "不达标"}）')
        widths = pcb['widths'] if pcb else []
        trk_ok = len(widths) >= spec['min_tracks'] and bool(widths) and min(widths) >= 0.25 - 1e-6
        add('PCB', '走线与线宽', 4 if trk_ok else 0, 4, f'走线 {len(widths)} 段（需 ≥{spec["min_tracks"]}），最小线宽 {min(widths) if widths else 0:.2f} mm（需 ≥0.25）')
        open_n = rep['open']
        fp_n = len(fps) if pcb else 0
        route_ok = sch_ok and open_n is not None and open_n == 0 and fp_n == n and len(fp_pos) == n and tracks_ok
        add('PCB', '全部布通', 4 if route_ok else 0, 4, f"DRC 未连接 {open_n if open_n is not None else '—'}（需 0），封装 {fp_n}/{n} 且有走线")
        silk_txt = pcb['silk_texts'] if pcb else []
        silk_n = pcb['silk_items'] if pcb else 0
        silk_ok = len(fp_pos) == n and silk_n >= spec['min_silk'] and any('+' in t for t in silk_txt)
        add('PCB', '丝印标识', 4 if silk_ok else 0, 4, f"正面丝印 {silk_n} 个（需 ≥{spec['min_silk']}），电源/极性“+”标识 {'有' if any('+' in t for t in silk_txt) else '无'}")

        # 验证 /12 (3 × 4) — real files plus current schematic/track prerequisites; stale reports never score alone.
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


INDICATOR = CircuitJudge(INDICATOR_SPEC)
TIMER = CircuitJudge(TIMER_SPEC)


def resistance(value):
    text = value.strip().lower().removesuffix('ω')
    m = re.fullmatch(r'(\d+(?:\.\d+)?)([rk]?)', text)
    if m:
        ohms = float(m[1]) * (1000 if m[2] == 'k' else 1)
    elif m := re.fullmatch(r'(\d+)k(\d+)', text):
        ohms = float(m[1] + '.' + m[2]) * 1000
    else:
        return None
    return ohms if 1 <= ohms <= 1e6 else None


def led_current_range(value):
    """Worst-case mA for a series LED with a 1% resistor, fixed Vf at each corner."""
    ohms = resistance(value)
    if ohms is None:
        return None
    return (4.75 - 2.2) * 1000 / (ohms * 1.01), (5.25 - 1.8) * 1000 / (ohms * .99)


class OpenLedJudge(CircuitJudge):
    def audit(self, cli, folder, review, state, project=None):
        super().audit(cli, folder, review, state, project)
        if not state['wiring']:
            return
        value = ET.parse(Path(review)/'netlist.xml').findtext("components/comp[@ref='R1']/value") or ''
        limits = led_current_range(value)
        if not limits:
            return
        dll = Path(cli).with_name('ngspice.dll')
        state['spice_note'] = '，仅公式验算（ngspice 不可用）'
        if not dll.is_file():
            return
        try:
            cmd = [sys.executable, '-I', Path(__file__).with_name('led_spice.py'), dll, str(resistance(value))]
            data = subprocess.run(cmd, check=True, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            currents = json.loads(data.stdout)
            agree = len(currents) == 2 and all(math.isclose(a,b,rel_tol=1e-5) for a,b in zip(currents, limits))
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            state['spice_note'] = '，仅公式验算（ngspice 运行失败）'
            return
        state['spice_mA'] = currents
        if not agree:
            state['passed'] = False
            raise RuntimeError('ngspice and calculated current disagree')
        state['spice_note'] = '，ngspice 固定压降模型双工况复核一致'

    def value_ok(self, ref, value):
        if ref != 'R1':
            return super().value_ok(ref, value)
        limits = led_current_range(value)
        return bool(limits and limits[0] >= 2 and limits[1] <= 4)

    def component_ok(self, ref, value, fp):
        patterns = {'J1': r'Connector_PinHeader_2\.54mm:PinHeader_1x02_P2\.54mm_Vertical',
                    'R1': r'Resistor_SMD:R_(?:0603_1608|0805_2012|1206_3216)Metric',
                    'D1': r'LED_THT:LED_D[35]\.0mm'}
        return self.value_ok(ref, value) and bool(re.fullmatch(patterns[ref], fp))

    def _x_flow_ok(self, pos_of):
        x1, x2 = sorted([pos_of['R1'][0], pos_of['D1'][0]])
        return pos_of['J1'][0] < x1 < x2

    def check(self, root):
        result = super().check(root)
        if root is None:
            return result
        limits = led_current_range(root.findtext("components/comp[@ref='R1']/value") or '')
        if limits and result['wiring']:
            result['operating_note'] = f'，最坏工况 {limits[0]:.3f}～{limits[1]:.3f} mA（要求 2～4 mA）'
        else:
            result['operating_note'] = '，回路或阻值无效，无法验证电流'
        return result


OPEN_LED = OpenLedJudge(dict(INDICATOR_SPEC, layout_note='J1 最左，R1 和 D1 横坐标互异', topologies=[
    INDICATOR_SPEC['expected'], Counter([('D1.2', 'J1.1'), ('D1.1', 'R1'), ('J1.2', 'R1')])
]))
