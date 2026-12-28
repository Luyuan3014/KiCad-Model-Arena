"""Offline V3-T T2 tests for relay-driver: registry, Starter, netlist/param rules, layout/routing, isolation, silk and stale evidence."""
import json, math, re, sys, tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_circuit, judge_relay, judge_usbc, tasks

ET = judge.ET
GROUP_MAX = judge.GROUP_MAX

# 1. Registry: exact params and dedicated judge object.
assert tasks.DEFAULT_TASK_ID == 'led-chaser' and len(tasks.REGISTRY) == 7, len(tasks.REGISTRY)
t = tasks.get_task('relay-driver')
assert t is not None, 'relay-driver not registered'
assert (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == ('RelayDriver', '困难', 'L4', 4500, 11, 9)
assert t['version'] == 1 and t['task_version'] == 1 and t['score_version'] == 1
assert t['judge_key'] == 'relay_driver_v1' and 'relay_driver_v1' in tasks.JUDGES
relay = tasks.JUDGES['relay_driver_v1']
assert t['judge'] is relay and relay is judge_relay.JUDGE
assert relay is not judge_circuit.INDICATOR and relay is not judge_circuit.TIMER and relay is not judge_usbc.JUDGE
for fn in ('preview', 'netlist', 'audit', 'score'):
    assert callable(getattr(relay, fn)), fn
assert relay.spec['project'] == 'RelayDriver'
assert t['source']['meta'] == 'relay-driver/task.json'
assert t['source']['brief'] == 'relay-driver/brief.txt' and t['source']['starter'] == 'relay-driver/Starter'
assert arena.lane_judge({'task_id': 'relay-driver', 'task_version': 1, 'score_version': 1}) is relay
assert arena.lane_judge({'task_id': 'relay-driver', 'task_version': 1, 'score_version': 2}) is None
assert arena.lane_project({'task_id': 'relay-driver'}) == 'RelayDriver'
assert tasks.JUDGES['usb_c_sink_v1'] is judge_usbc.JUDGE

# 2. Starter validity: trio only, blank schematic, fresh UUIDs, pro filename, 60x40 board outline.
st = ROOT/'task'/'relay-driver'/'Starter'
assert st.is_dir()
assert sorted(p.name for p in st.iterdir()) == ['RelayDriver.kicad_pcb', 'RelayDriver.kicad_pro', 'RelayDriver.kicad_sch']
pro = json.loads((st/'RelayDriver.kicad_pro').read_text('utf-8'))
assert pro['meta']['filename'] == 'RelayDriver.kicad_pro'
sch_txt = (st/'RelayDriver.kicad_sch').read_text('utf-8')
sch = judge.sexp(sch_txt)
sinfo = judge._sch_info(sch)
assert sch[0] == 'kicad_sch' and sinfo['syms'] == {} and sinfo['wires'] == 0
pcb_txt = (st/'RelayDriver.kicad_pcb').read_text('utf-8')
pcb = judge.sexp(pcb_txt)
pinfo = judge._pcb_info(pcb)
assert pinfo['edge'] == (100.0, 80.0, 160.0, 120.0), pinfo['edge']
assert pinfo['fps'] == {} and pinfo['widths'] == []
uuid_re = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
old_uuids = set()
for starter in [ROOT/'task'/'Starter', ROOT/'task'/'timer-led'/'Starter', ROOT/'task'/'led-indicator'/'Starter', ROOT/'task'/'usb-c-sink'/'Starter']:
    for f in starter.iterdir():
        old_uuids |= set(uuid_re.findall(f.read_text('utf-8')))
new_uuids = set(uuid_re.findall(sch_txt)) | set(uuid_re.findall(pcb_txt))
assert new_uuids and not (old_uuids & new_uuids), sorted(old_uuids & new_uuids)

# 3. Brief covers T2 constraints and score table.
brief = (ROOT/'task'/'relay-driver'/'brief.txt').read_text('utf-8')
for token in ('RelayDriver', 'relay-driver', '困难', 'L4', '75 分钟（4500 秒）', 'G5LE-1', 'BC547B', '1N4007',
              'PWR', 'CTRL', '10k', '2.2k', '100n', 'RED', 'LOAD', '820', '1780', '1.78k', '1.8k', '1.073',
              '9900', '10100', '2178', '2222', '0805', 'x(J1) < x(Q1) < x(K1) < x(J3)', 'x(J2) < x(Q1)',
              'x(J2) < x(Q1) < x(K1) < x(J3)', '+12V', 'COLLECTOR', 'LED_A', 'COM', 'NO', 'NC',
              '2.0 mm', '0.25 mm', '0.5 mm', 'zone', '外接圆', '过孔', '隔离间距', 'passed', 'relay_driver_v1',
              '20', '14', '90', '100'):
    assert token in brief, ('brief missing token', token)

NETS = [
    'J1.1 K1.2 D1.1 R3.1 C1.1',
    'J1.2 J2.2 Q1.3 R2.2 C1.2',
    'J2.1 R1.1',
    'R1.2 R2.1 Q1.2',
    'Q1.1 K1.5 D1.2 D2.1',
    'R3.2 D2.2',
    'K1.1 J3.1',
    'K1.3 J3.2',
    'K1.4 J3.3',
]
NET_NAMES = ['+12V', 'GND', 'CTRL', 'BASE', 'COLLECTOR', 'LED_A', 'COM', 'NO', 'NC']
VALUES = {'J1': 'PWR', 'J2': 'CTRL', 'K1': 'G5LE-1', 'Q1': 'BC547B', 'R1': '1.5k', 'R2': '10k',
          'R3': '2.2k', 'C1': '100n', 'D1': '1N4007', 'D2': 'RED', 'J3': 'LOAD'}
FPS = {'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
       'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
       'K1': 'Relay_THT:Relay_SPDT_Omron-G5LE-1',
       'Q1': 'Package_TO_SOT_THT:TO-92_Inline',
       'R1': 'Resistor_SMD:R_0805_2012Metric', 'R2': 'Resistor_SMD:R_0805_2012Metric',
       'R3': 'Resistor_SMD:R_0805_2012Metric', 'C1': 'Capacitor_SMD:C_0805_2012Metric',
       'D1': 'Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal', 'D2': 'LED_THT:LED_D3.0mm',
       'J3': 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical'}
NONPOLAR = ('R1', 'R2', 'R3', 'C1')
REFS = list(VALUES)


def full_groups():
    return [net.split() for net in NETS]


def swap_pin(key, ref):
    r, p = key.split('.')
    if r == ref and p in ('1', '2'):
        p = '2' if p == '1' else '1'
    return f'{r}.{p}'


def nonpolar_swapped(groups):
    out = []
    for g in groups:
        g2 = list(g)
        for nr in NONPOLAR:
            g2 = [swap_pin(k, nr) for k in g2]
        out.append(list(reversed(g2)))
    return out


def coil_swapped(groups):
    m = {'K1.2': 'K1.5', 'K1.5': 'K1.2'}
    return [[m.get(k, k) for k in g] for g in groups]


def drop_node(groups, key):
    out = [list(g) for g in groups]
    for g in out:
        if key in g:
            g.remove(key)
            return out
    raise AssertionError(key)


def add_node(groups, key, target_key):
    out = [list(g) for g in groups]
    for g in out:
        if target_key in g:
            g.append(key)
            return out
    raise AssertionError(target_key)


def move_node(groups, key, target_key):
    return add_node(drop_node(groups, key), key, target_key)


def swap_nodes(groups, a, b):
    return [[b if k == a else a if k == b else k for k in g] for g in groups]


def merge_groups(groups, i, j):
    out = [list(g) for k, g in enumerate(groups) if k != j]
    out[i if i < j else i - 1] += groups[j]
    return out


def make_root(groups=None, values=None, fps=None, extra=None, omit=None, net_names=None):
    groups = full_groups() if groups is None else groups
    root = ET.Element('export')
    comps = ET.SubElement(root, 'components')
    for ref, val in VALUES.items():
        if ref == omit:
            continue
        c = ET.SubElement(comps, 'comp', ref=ref)
        ET.SubElement(c, 'value').text = (values or {}).get(ref, val)
        ET.SubElement(c, 'footprint').text = (fps or {}).get(ref, FPS[ref])
    if extra:
        c = ET.SubElement(comps, 'comp', ref=extra)
        ET.SubElement(c, 'value').text = '1k'
        ET.SubElement(c, 'footprint').text = FPS['R1']
    nets = ET.SubElement(root, 'nets')
    for idx, g in enumerate(groups):
        name = (net_names or {}).get(idx, NET_NAMES[idx] if idx < len(NET_NAMES) else f'N{idx}')
        net = ET.SubElement(nets, 'net', name=name)
        for key in g:
            r, p = key.split('.')
            ET.SubElement(net, 'node', ref=r, pin=p)
    return root
SCH_POS = {'J2': (30, 50), 'J1': (30, 80), 'Q1': (65, 65), 'K1': (105, 65), 'J3': (140, 65),
           'R1': (30, 110), 'R2': (50, 110), 'R3': (70, 110), 'C1': (90, 110), 'D1': (110, 110), 'D2': (130, 110)}
assert set(SCH_POS) == set(REFS)

PCB_POS = {'J1': (105.0, 88.0), 'J2': (105.0, 112.0), 'C1': (112.0, 92.0), 'R1': (112.0, 112.0),
           'Q1': (119.0, 102.0), 'R3': (119.0, 90.0), 'R2': (119.0, 114.0), 'D2': (125.0, 88.0),
           'D1': (134.0, 86.0), 'K1': (135.0, 104.0), 'J3': (154.0, 104.0)}

PAD_GEOM = {
    'J1': {'1': (0.0, 0.0, 1.7, 1.7), '2': (0.0, 2.54, 1.7, 1.7)},
    'J2': {'1': (0.0, 0.0, 1.7, 1.7), '2': (0.0, 2.54, 1.7, 1.7)},
    'K1': {'1': (0.0, 0.0, 2.5, 2.5), '2': (-6.0, 2.0, 2.5, 2.5), '3': (-6.0, 14.2, 2.5, 2.5),
           '4': (6.0, 14.2, 2.5, 2.5), '5': (6.0, 2.0, 2.5, 2.5)},
    'Q1': {'1': (0.0, 0.0, 1.2, 1.2), '2': (-2.54, 2.54, 1.2, 1.2), '3': (2.54, 2.54, 1.2, 1.2)},
    'C1': {'1': (0.0, 0.0, 1.2, 1.2), '2': (2.0, 0.0, 1.2, 1.2)},
    'R1': {'1': (0.0, 0.0, 1.2, 1.2), '2': (2.0, 0.0, 1.2, 1.2)},
    'R2': {'1': (0.0, 0.0, 1.2, 1.2), '2': (2.0, 0.0, 1.2, 1.2)},
    'R3': {'1': (0.0, 0.0, 1.2, 1.2), '2': (2.0, 0.0, 1.2, 1.2)},
    'D1': {'1': (0.0, 0.0, 2.2, 2.2), '2': (10.16, 0.0, 2.2, 2.2)},
    'D2': {'1': (0.0, 0.0, 1.8, 1.8), '2': (2.54, 0.0, 1.8, 1.8)},
    'J3': {'1': (0.0, 0.0, 1.7, 1.7), '2': (0.0, 2.54, 1.7, 1.7), '3': (0.0, 5.08, 1.7, 1.7)},
}
PIN_NETS = {}
for _net, _group in zip(NET_NAMES, NETS):
    for _key in _group.split():
        PIN_NETS[_key] = _net

DEFAULT_SEGS = [
    (101, 82, 108, 82, 0.6, '+12V'),
    (108, 82, 108, 86, 0.6, '+12V'),
    (112, 88, 116, 88, 0.6, '+12V'),
    (116, 88, 116, 90, 0.6, '+12V'),
    (101, 116, 109, 116, 0.6, 'GND'),
    (109, 116, 109, 119, 0.6, 'GND'),
    (117, 118, 123, 118, 0.6, 'GND'),
    (123, 118, 123, 119, 0.6, 'GND'),
    (122, 96, 128, 96, 0.6, 'COLLECTOR'),
    (128, 96, 131, 96, 0.6, 'COLLECTOR'),
    (131, 96, 133, 96, 0.6, 'COLLECTOR'),
    (113, 106, 116, 106, 0.3, 'BASE'),
    (116, 106, 116, 109, 0.3, 'BASE'),
    (106, 110, 110, 110, 0.3, 'CTRL'),
    (110, 110, 110, 108, 0.3, 'CTRL'),
    (121, 91, 124, 91, 0.3, 'LED_A'),
    (124, 91, 124, 89, 0.3, 'LED_A'),
    (146, 104, 151, 104, 0.5, 'COM'),
    (151, 104, 153, 104, 0.5, 'COM'),
    (144, 111, 151, 111, 0.5, 'NO'),
    (151, 111, 152, 111, 0.5, 'NO'),
    (144, 118, 151, 118, 0.5, 'NC'),
    (151, 118, 152, 118, 0.5, 'NC'),
    (144, 119, 151, 119, 0.5, 'NC'),
]


def make_sch_text(pos=None, hide=None, wires=None, overlap=False):
    pos = dict(SCH_POS, **(pos or {}))
    lines = ['(kicad_sch (version 20261130) (paper "A4")']
    for ref in REFS:
        x, y = pos[ref]
        rhide = ' (hide)' if hide == ref else ''
        vat = f'(at {pos['J3'][0]} {pos['J3'][1] - 4} 0)' if overlap else f'(at {x} {y + 4} 0)'
        lines.append(f'(symbol (lib_id "Device:T") (at {x} {y} 0) '
                     f'(property "Reference" "{ref}" (at {x} {y - 4} 0){rhide}) '
                     f'(property "Value" "{VALUES[ref]}" {vat}) '
                     f'(property "Footprint" "{FPS[ref]}" (at {x} {y + 8} 0)))')
    if wires is None:
        for i in range(15):
            lines.append(f'(wire (pts (xy 10 {15 + i * 2}) (xy 18 {15 + i * 2})))')
    else:
        for (x1, y1, x2, y2) in wires:
            lines.append(f'(wire (pts (xy {x1:g} {y1:g}) (xy {x2:g} {y2:g})))')
    lines.append(')')
    return '\n'.join(lines)


def pad_line(ref, pin):
    dx, dy, sx, sy = PAD_GEOM[ref][pin]
    net = PIN_NETS.get(f'{ref}.{pin}', '')
    net_txt = f' (net "{net}")' if net else ''
    return f'(pad "{pin}" thru_hole circle (at {dx:g} {dy:g}) (size {sx:g} {sy:g}){net_txt})'


def fp_block(ref, pos, layer):
    fx, fy = pos
    pads = ' '.join(pad_line(ref, pin) for pin in PAD_GEOM[ref])
    return (f'(footprint "lib:{ref}" (layer "{layer}") (at {fx:g} {fy:g} 0) '
            f'(property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS")) '
            f'(property "Value" "{VALUES[ref]}" (at 0 2 0) (layer "F.Fab")) {pads})')


def make_pcb_text(pos=None, layers=None, board=None, segs=None, silk='ok', zones=(), extra_items=None, net_map=None):
    pos = dict(PCB_POS, **(pos or {}))
    layers = layers or {}
    net_map = net_map or {}
    x0, y0, x1, y1 = board or (100.0, 80.0, 160.0, 120.0)
    lines = ['(kicad_pcb (version 20261217)',
             f'(gr_rect (start {x0:g} {y0:g}) (end {x1:g} {y1:g}) (layer "Edge.Cuts"))']
    if silk == 'ok':
        lines += ['(gr_text "+12V" (at 102 82) (layer "F.SilkS"))',
                  '(gr_text "PWR" (at 102 86) (layer "F.SilkS"))',
                  '(gr_text "LOAD" (at 150 82) (layer "F.SilkS"))']
    elif silk == 'no_plus':
        lines += ['(gr_text "12V" (at 102 82) (layer "F.SilkS"))',
                  '(gr_text "PWR" (at 102 86) (layer "F.SilkS"))',
                  '(gr_text "LOAD" (at 150 82) (layer "F.SilkS"))']
    elif silk == 'few':
        lines += ['(gr_text "+12V" (at 102 82) (layer "F.SilkS"))']
    elif silk == 'bside':
        lines += ['(gr_text "+12V" (at 102 82) (layer "B.SilkS"))',
                  '(gr_text "LOAD" (at 150 82) (layer "B.SilkS"))']
    for ref in REFS:
        lines.append(fp_block(ref, pos[ref], layers.get(ref, 'F.Cu')))
    for (sx, sy, ex, ey, width, net) in (DEFAULT_SEGS if segs is None else segs):
        lines.append(f'(segment (start {sx:.6f} {sy:.6f}) (end {ex:.6f} {ey:.6f}) (width {width:.6f}) (layer "F.Cu") (net "{net}"))')
    for znet in zones:
        lines.append(f'(zone (net "{znet}") (layers "F.Cu"))')
    for item in (extra_items or []):
        lines.append(item)
    lines.append(')')
    text = '\n'.join(lines)
    for old, new in net_map.items():
        text = text.replace(f'(net "{old}")', f'(net "{new}")')
    return text


def write_fixture(base, *, netlist_groups=None, netlist_values=None, netlist_fps=None,
                  extra_comp=None, omit_comp=None, net_names=None, pcb_kwargs=None, sch_text=None,
                  erc=None, drc=None):
    folder, review = base/'work', base/'review'
    folder.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)
    root = make_root(netlist_groups, netlist_values, fps=netlist_fps, extra=extra_comp, omit=omit_comp, net_names=net_names)
    (review/'netlist.xml').write_bytes(ET.tostring(root, encoding='utf-8'))
    (folder/'RelayDriver.kicad_sch').write_text(make_sch_text() if sch_text is None else sch_text, encoding='utf-8')
    (folder/'RelayDriver.kicad_pcb').write_text(make_pcb_text(**(pcb_kwargs or {})), encoding='utf-8')
    (review/'erc.json').write_text(json.dumps(erc or {'sheets': [{'violations': []}]}), encoding='utf-8')
    (review/'drc.json').write_text(json.dumps(drc or {'violations': [], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')
    return folder, review


def drop_symbol(text, ref):
    pos = text.index(f'"{ref}"')
    start = text.rindex('(symbol', 0, pos)
    depth = 0
    for k in range(start, len(text)):
        if text[k] == '(':
            depth += 1
        elif text[k] == ')':
            depth -= 1
            if depth == 0:
                return text[:start] + text[k + 1:]
    raise AssertionError('unbalanced symbol block')


def item(det, name):
    return next(i for i in det if i['name'] == name)


def group_sum(det, group):
    return sum(i['got'] for i in det if i['group'] == group)


# 4. Netlist topology, R1/R2/R3 parameters, polarity, symmetry and negative cases.
r = relay.check(make_root())
assert r['wiring'] and r['bom'] and r['nets'] == 9 and r['parts'] == 11 and r['values'] == 11, r

for label, groups in [
    ('nonpolar swap', nonpolar_swapped(full_groups())),
    ('K1 coil 2/5 swap', coil_swapped(full_groups())),
    ('nonpolar plus coil swap', nonpolar_swapped(coil_swapped(full_groups()))),
]:
    rr = relay.check(make_root(groups=groups))
    assert rr['wiring'] and rr['bom'] and rr['nets'] == 9, (label, rr)

assert relay.check(make_root(net_names={i: f'RENAMED_NET_{i}' for i in range(9)}))['wiring']

for val in ('820', '820r', '1780', '1.78k', '1k78', '1.5k', '1k5', '1k', '1k0', '1000', '910', '1.1k', '1.6k'):
    rr = relay.check(make_root(values={'R1': val}))
    assert rr['wiring'] and rr['values'] == 11 and rr['bom'], ('valid R1 value', val, rr)
for val in ('810', '819', '800', '1781', '1.781k', '1.8k', '1800', '2.2k', '2200', '470', '0.47k', '', 'abc', 'inf'):
    rr = relay.check(make_root(values={'R1': val}))
    assert not rr['bom'] and rr['values'] == 10, ('invalid R1 value', val, rr)

for val in ('10k', '10000', '9900', '10100', '9.9k', '10.1k', '10k0'):
    assert relay.check(make_root(values={'R2': val}))['bom'], ('valid R2', val)
for val in ('9899', '10101', '9.8k', '10.5k', '1k', '2.2k', ''):
    assert not relay.check(make_root(values={'R2': val}))['bom'], ('invalid R2', val)

for val in ('2.2k', '2200', '2178', '2222', '2k178'):
    assert relay.check(make_root(values={'R3': val}))['bom'], ('valid R3', val)
for val in ('2177', '2223', '2k', '2000', '1k', '10k', ''):
    assert not relay.check(make_root(values={'R3': val}))['bom'], ('invalid R3', val)

for ref, val in [('J1', 'POWER'), ('J2', 'IN'), ('K1', 'G5LE-1-DC12'), ('Q1', 'BC547C'), ('C1', '10u'),
                 ('D1', '1N4001'), ('D2', 'GREEN'), ('J3', 'COM')]:
    rr = relay.check(make_root(values={ref: val}))
    assert not rr['bom'] and rr['values'] == 10 and rr['wiring'], ('bad value', ref, val, rr)

for ref in REFS:
    rr = relay.check(make_root(fps={ref: 'Package_TO_SOT_SMD:SOT-23-5'}))
    assert not rr['bom'] and rr['wiring'], ('bad footprint', ref, rr)

neg_groups = [
    ('missing pin', drop_node(full_groups(), 'Q1.2')),
    ('missing J3.3', drop_node(full_groups(), 'J3.3')),
    ('missing K1.2', drop_node(full_groups(), 'K1.2')),
    ('duplicate pin', add_node(full_groups(), 'J3.3', 'J3.3')),
    ('extra pin connection', add_node(full_groups(), 'J3.1', 'J1.1')),
    ('K1 coil partial swap', move_node(full_groups(), 'K1.2', 'K1.5')),
    ('K1 contact 1 swapped with coil 2', swap_nodes(full_groups(), 'K1.1', 'K1.2')),
    ('K1 contact 3 swapped with coil 5', swap_nodes(full_groups(), 'K1.3', 'K1.5')),
    ('K1 NO/NC swapped', swap_nodes(full_groups(), 'K1.3', 'K1.4')),
    ('D1 reversed', swap_nodes(full_groups(), 'D1.1', 'D1.2')),
    ('D2 reversed', swap_nodes(full_groups(), 'D2.1', 'D2.2')),
    ('Q1 C/E reversed', swap_nodes(full_groups(), 'Q1.1', 'Q1.3')),
    ('Q1 B swapped with C', swap_nodes(full_groups(), 'Q1.1', 'Q1.2')),
    ('J1 pin swap', swap_nodes(full_groups(), 'J1.1', 'J1.2')),
    ('J2 pin swap', swap_nodes(full_groups(), 'J2.1', 'J2.2')),
    ('J3 NO/NC swapped on header', swap_nodes(full_groups(), 'J3.2', 'J3.3')),
    ('CTRL shorted to GND', merge_groups(full_groups(), 1, 2)),
    ('+12V shorted to GND', merge_groups(full_groups(), 0, 1)),
    ('COM shorted to COLLECTOR', merge_groups(full_groups(), 4, 6)),
    ('GND split', [['J1.2', 'C1.2'], ['J2.2', 'Q1.3', 'R2.2']] + [list(g) for g in full_groups()[2:]]),
]
for label, groups in neg_groups:
    rr = relay.check(make_root(groups=groups))
    assert not rr['wiring'], (label, rr)

assert relay.check(make_root(extra='R4'))['parts'] == 12 and not relay.check(make_root(extra='R4'))['bom']
assert relay.check(make_root(omit='C1'))['parts'] == 10 and not relay.check(make_root(omit='C1'))['bom']
assert not relay.check(None)['wiring'] and not relay.check(None)['bom']
# 5. Full fixture: 100 points, positive variants, then per-area negatives.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    folder, review = write_fixture(tmp/'full')
    state = {}
    got = relay.evaluate(folder, review, state)
    assert got is state and state['passed'] is True and state['wiring'] and state['bom'], state
    assert (state['parts'], state['values'], state['nets'], state['footprints']) == (11, 11, 9, 11), state
    assert all(state[k] == 0 for k in ('erc', 'drc', 'open', 'parity')), state
    sc, det = relay.score(folder, review, state)
    assert sc == 100 and len(det) == 17, (sc, len(det), [i for i in det if i['got'] != i['max']])
    assert all(i['got'] == i['max'] for i in det), [i for i in det if i['got'] != i['max']]
    assert sum(i['max'] for i in det) == 100
    assert {g: sum(i['max'] for i in det if i['group'] == g) for g in GROUP_MAX} == GROUP_MAX
    assert {i['name'] for i in det if i['group'] == 'PCB'} == {'板框保留', '正面与板内', '布局流向与间距', '走线与线宽', '隔离间距', '丝印标识'}

    for label, groups in [('nonpolar', nonpolar_swapped(full_groups())),
                          ('coil', coil_swapped(full_groups())),
                          ('both', nonpolar_swapped(coil_swapped(full_groups())))]:
        f2, r2 = write_fixture(tmp/f'pos-{label}', netlist_groups=groups)
        st2 = {}
        relay.evaluate(f2, r2, st2)
        assert st2['passed'] is True, (label, st2)
        assert relay.score(f2, r2, {})[0] == 100, label

    for val, ok in [('820', True), ('1.78k', True), ('1k5', True), ('810', False), ('1.8k', False), ('470', False)]:
        f2, r2 = write_fixture(tmp/f'r1-{val}', netlist_values={'R1': val})
        ev2 = relay.evaluate(f2, r2, {})
        sc2, det2 = relay.score(f2, r2, {})
        assert ev2['passed'] is ok, ('R1 full', val, ev2)
        assert (sc2 == 100) is ok, ('R1 score', val, sc2)
        if not ok:
            assert item(det2, 'Value 与封装')['got'] < 8

    for label, kw in [
        ('r2-10.5k', dict(netlist_values={'R2': '10.5k'})),
        ('r3-2k', dict(netlist_values={'R3': '2k'})),
        ('r1-0603-fp', dict(netlist_fps={'R1': 'Resistor_SMD:R_0603_1608Metric'})),
        ('k1-value', dict(netlist_values={'K1': 'G5LE-2'})),
        ('d1-rev', dict(netlist_groups=swap_nodes(full_groups(), 'D1.1', 'D1.2'))),
        ('d2-rev', dict(netlist_groups=swap_nodes(full_groups(), 'D2.1', 'D2.2'))),
        ('q1-ce-rev', dict(netlist_groups=swap_nodes(full_groups(), 'Q1.1', 'Q1.3'))),
        ('k1-contact-coil', dict(netlist_groups=swap_nodes(full_groups(), 'K1.1', 'K1.2'))),
        ('extra-comp', dict(extra_comp='C2')),
        ('omit-comp', dict(omit_comp='D2')),
    ]:
        f2, r2 = write_fixture(tmp/f'neg-{label}', **kw)
        ev2 = relay.evaluate(f2, r2, {})
        sc2, det2 = relay.score(f2, r2, {})
        assert ev2['passed'] is False, (label, ev2)
        assert sc2 < 100 and len(det2) == 17, (label, sc2)

    def pcb_case(name, **kw):
        f, rev = write_fixture(tmp/f'pcb-{name}', pcb_kwargs=kw)
        ev = relay.evaluate(f, rev, {})
        sc_, det_ = relay.score(f, rev, {})
        return ev, sc_, det_

    for label, board in [('w58', (100, 80, 158, 120)), ('h38', (100, 80, 160, 118)), ('offset', (102, 80, 162, 120))]:
        ev, sc_, det_ = pcb_case('board-' + label, board=board)
        assert ev['passed'] is False and item(det_, '板框保留')['got'] == 0 and sc_ == 96, (label, ev, sc_)

    ev, sc_, det_ = pcb_case('offboard', pos={'D2': (165.0, 88.0)})
    assert ev['passed'] is False and item(det_, '正面与板内')['got'] == 0
    ev, sc_, det_ = pcb_case('backside', layers={'K1': 'B.Cu'})
    assert ev['passed'] is False and item(det_, '正面与板内')['got'] == 0

    ev, sc_, det_ = pcb_case('spacing', pos={'C1': (115.5, 90.0)})
    assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0 and sc_ == 96

    for label, pos in [
        ('j1-after-q1', {'J1': (121.0, 84.0)}),
        ('j2-after-q1', {'J2': (124.0, 104.0)}),
        ('q1-at-k1-x', {'Q1': (135.0, 94.0)}),
        ('k1-after-j3', {'K1': (156.0, 92.0)}),
    ]:
        ev, sc_, det_ = pcb_case('flow-' + label, pos=pos)
        assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0 and sc_ == 96, (label, ev, sc_, item(det_, '隔离间距'))

    for label, sch_kw, iname in [
        ('flow', dict(pos={'J2': (72.0, 50.0)}), '信号流向'),
        ('k1-after-j3', dict(pos={'K1': (150.0, 65.0)}), '信号流向'),
        ('spacing8', dict(pos={'R2': (37.0, 110.0)}), '间距与分区'),
        ('13wires', dict(wires=[(10, 15 + i * 2, 18, 15 + i * 2) for i in range(13)]), '导线与连接'),
        ('wlen86', dict(wires=[(10, 15 + i * 2, 20, 15 + i * 2) for i in range(8)] + [(10, 40 + i, 10, 41 + i) for i in range(6)]), '导线与连接'),
        ('hide', dict(hide='R1'), '标注清晰'),
        ('overlap', dict(overlap=True), '标注清晰'),
    ]:
        f2, r2 = write_fixture(tmp/f'sch-{label}', sch_text=make_sch_text(**sch_kw))
        sc2, det2 = relay.score(f2, r2, {})
        assert item(det2, iname)['got'] == 0 and sc2 == 95, (label, sc2, item(det2, iname))

    ev, sc_, det_ = pcb_case('19-segments', segs=DEFAULT_SEGS[:19])
    assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96 and ev['passed'] is True, (ev, sc_)
    b20 = [(s[0], s[1], s[2], s[3], (0.5 if s[5] in ('+12V', 'GND', 'COLLECTOR', 'COM', 'NO', 'NC') else 0.25), s[5])
           for s in DEFAULT_SEGS[:20]]
    ev, sc_, det_ = pcb_case('20-segments-minwidth', segs=b20)
    assert item(det_, '走线与线宽')['got'] == 4 and sc_ == 100 and ev['passed'] is True, (sc_, item(det_, '走线与线宽'))

    segs = list(DEFAULT_SEGS); segs[13] = (106, 110, 110, 110, 0.24, 'CTRL')
    ev, sc_, det_ = pcb_case('thin-signal', segs=segs)
    assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96

    for pnet in ('+12V', 'GND', 'COLLECTOR', 'COM', 'NO', 'NC'):
        segs = [s for s in DEFAULT_SEGS if s[5] != pnet]
        ref_seg = next(s for s in DEFAULT_SEGS if s[5] == pnet)
        segs.append((ref_seg[0], ref_seg[1], ref_seg[2], ref_seg[3], 0.4, pnet))
        ev, sc_, det_ = pcb_case('power-thin-' + pnet.replace('+', 'p'), segs=segs)
        assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96, (pnet, sc_)

    ev, sc_, det_ = pcb_case('no-tracks', segs=[])
    assert ev['passed'] is False and item(det_, '走线与线宽')['got'] == 0
    assert item(det_, 'DRC 无错误且布通')['got'] == 0 and sc_ < 100

    # Isolation negatives.
    ev, sc_, det_ = pcb_case('ctrl-track-near-contact-pad', segs=DEFAULT_SEGS + [(132.0, 101.0, 132.0, 107.0, 0.5, 'GND')])
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96, (ev, sc_, item(det_, '隔离间距'))

    ev, sc_, det_ = pcb_case('ctrl-track-near-j3', segs=DEFAULT_SEGS + [(152.2, 100.0, 152.2, 103.0, 0.3, 'CTRL')])
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96

    ev, sc_, det_ = pcb_case('contact-track-near-coil-pad', segs=DEFAULT_SEGS + [(143.0, 108.0, 148.0, 108.0, 0.5, 'COM')])
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96

    trk_pair_bad = DEFAULT_SEGS + [
        (150.0, 113.0, 155.0, 113.0, 0.3, 'CTRL'),
        (150.0, 114.5, 155.0, 114.5, 0.5, 'COM'),
    ]
    ev, sc_, det_ = pcb_case('track-to-track-bad', segs=trk_pair_bad)
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96

    ev, sc_, det_ = pcb_case('via-near-track', extra_items=[
        '(via (at 149 97.5) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net "GND"))'],
        segs=DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'COM')])
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96, (sc_, item(det_, '隔离间距'))

    ev, sc_, det_ = pcb_case('via-boundary-2.0', extra_items=[
        '(via (at 149 97.65) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net "GND"))'],
        segs=DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'COM')])
    assert item(det_, '隔离间距')['got'] == 4 and ev['passed'] is True and sc_ == 100, (sc_, item(det_, '隔离间距'))

    for label, y, ok in [('gap1.9', 97.4, False), ('gap2.0', 97.5, True), ('gap2.1', 97.6, True)]:
        segs = DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'COM'), (145, y, 153, y, 0.5, 'GND')]
        ev, sc_, det_ = pcb_case('iso-' + label, segs=segs)
        assert (item(det_, '隔离间距')['got'] == 4) is ok, (label, item(det_, '隔离间距'), sc_)
        assert ev['passed'] is ok and sc_ == (100 if ok else 96), (label, ev['passed'], sc_)

    r_pad = 1.7 * math.sqrt(2) / 2
    for label, gap, ok in [('pad-gap1.95', 1.95, False), ('pad-gap2.0', 2.0, True)]:
        cx = 154.0 - (r_pad + 0.2 + gap)
        segs = [(cx, 98.0, cx, 104.0, 0.4, 'CTRL')] + [s for s in DEFAULT_SEGS if not (s[5] in ('COM', 'NO', 'NC') and s[2] >= 150)]
        ev, sc_, det_ = pcb_case('iso-' + label, segs=segs)
        assert (item(det_, '隔离间距')['got'] == 4) is ok, (label, item(det_, '隔离间距'), sc_)
        assert ev['passed'] is ok

    contact_close = DEFAULT_SEGS + [(150, 95, 155, 95, 0.5, 'COM'), (150, 95.4, 155, 95.4, 0.5, 'NO')]
    ev, sc_, det_ = pcb_case('contact-to-contact-ok', segs=contact_close)
    assert item(det_, '隔离间距')['got'] == 4 and ev['passed'] is True and sc_ == 100, (sc_, item(det_, '隔离间距'))

    # Net rename on BOTH pads and tracks: physical pad membership still drives isolation and power width.
    rename_map = {'COM': 'RN_C', 'NO': 'RN_NO', 'NC': 'RN_NC', '+12V': 'RN_12', 'GND': 'RN_G', 'COLLECTOR': 'RN_COL'}
    ev, sc_, det_ = pcb_case('renamed-nets-ok', net_map=rename_map)
    assert item(det_, '隔离间距')['got'] == 4 and ev['passed'] is True and sc_ == 100, (sc_, item(det_, '走线与线宽'), item(det_, '隔离间距'))
    segs = DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'RN_C'), (145, 97.4, 153, 97.4, 0.5, 'RN_G')]
    ev, sc_, det_ = pcb_case('renamed-nets-bad-gap', segs=segs, net_map=rename_map)
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ == 96, (sc_, item(det_, '隔离间距'))
    ev, sc_, det_ = pcb_case('renamed-power-thin', segs=list(DEFAULT_SEGS) + [(101, 84, 105, 84, 0.4, '+12V')], net_map={'+12V': 'RN_12'})
    assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96

    # Numeric net syntax: pads (net N "NAME") with segments (net N) still resolve contact and power nets.
    num_map = {'+12V': '1', 'GND': '2', 'CTRL': '3', 'BASE': '4', 'COLLECTOR': '5', 'LED_A': '6', 'COM': '7', 'NO': '8', 'NC': '9'}
    def num_pcb(name, kw=None):
        f_n, r_n = write_fixture(tmp/f'netnum-{name}', pcb_kwargs=kw or {})
        pf = f_n/'RelayDriver.kicad_pcb'
        raw = pf.read_text('utf-8')
        for nm, num in num_map.items():
            raw = raw.replace(f'(net "{nm}")', f'(net {num} "{nm}")')
        lines_out = []
        for ln in raw.splitlines():
            if ln.startswith('(segment') or ln.startswith('(via '):
                ln = re.sub(r'\(net (\d+) "[^"]*"\)', r'(net \1)', ln)
            lines_out.append(ln)
        pf.write_text('\n'.join(lines_out) + '\n', encoding='utf-8')
        return f_n, r_n

    f_n, r_n = num_pcb('ok')
    assert relay.evaluate(f_n, r_n, {})['passed'] is True and relay.score(f_n, r_n, {})[0] == 100

    f_n, r_n = num_pcb('close')
    raw = (f_n/'RelayDriver.kicad_pcb').read_text('utf-8')
    raw = raw.replace('(version 20261217)', '(version 20261217)\n(segment (start 145 95) (end 153 95) (width 0.5) (layer "F.Cu") (net 7))\n(segment (start 145 97.4) (end 153 97.4) (width 0.5) (layer "F.Cu") (net 2))')
    (f_n/'RelayDriver.kicad_pcb').write_text(raw, encoding='utf-8')
    assert item(relay.score(f_n, r_n, {})[1], '隔离间距')['got'] == 0 and relay.evaluate(f_n, r_n, {})['passed'] is False

    f_n, r_n = num_pcb('thin')
    raw = (f_n/'RelayDriver.kicad_pcb').read_text('utf-8')
    raw = raw.replace('(version 20261217)', '(version 20261217)\n(segment (start 101 84) (end 105 84) (width 0.4) (layer "F.Cu") (net 1))')
    (f_n/'RelayDriver.kicad_pcb').write_text(raw, encoding='utf-8')
    assert item(relay.score(f_n, r_n, {})[1], '走线与线宽')['got'] == 0

    ev, sc_, det_ = pcb_case('has-zone', zones=('GND',))
    assert item(det_, '隔离间距')['got'] == 0 and item(det_, '走线与线宽')['got'] == 0
    assert ev['passed'] is False and sc_ == 92, (sc_, ev)

    for s in ('few', 'no_plus', 'bside'):
        ev, sc_, det_ = pcb_case('silk-' + s, silk=s)
        assert item(det_, '丝印标识')['got'] == 0 and sc_ == 96, (s, sc_, item(det_, '丝印标识'))

    # Stale / missing artifacts and forged state.
    forged = {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': 9, 'footprints': 11, 'parts': 11}
    folder, review = write_fixture(tmp/'stale', pcb_kwargs={'segs': []})
    (folder/'RelayDriver.kicad_sch').unlink()
    ev = relay.evaluate(folder, review, dict(forged))
    assert ev['passed'] is False
    sc_, det_ = relay.score(folder, review, dict(forged))
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0
    assert item(det_, '走线与线宽')['got'] == 0

    folder, review = write_fixture(tmp/'no-sch')
    (folder/'RelayDriver.kicad_sch').unlink()
    assert relay.evaluate(folder, review, dict(forged))['passed'] is False
    sc_, det_ = relay.score(folder, review, dict(forged))
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0 and group_sum(det_, '元件与封装') == 0

    folder, review = write_fixture(tmp/'broken-sch')
    (folder/'RelayDriver.kicad_sch').write_text('(kicad_sch broken', encoding='utf-8')
    assert relay.evaluate(folder, review, {})['passed'] is False
    assert group_sum(relay.score(folder, review, {})[1], '验证') == 0

    folder, review = write_fixture(tmp/'missing-symbol')
    (folder/'RelayDriver.kicad_sch').write_text(drop_symbol(make_sch_text(), 'R1'), encoding='utf-8')
    assert relay.evaluate(folder, review, {})['passed'] is False
    assert group_sum(relay.score(folder, review, {})[1], '电路连接') == 0
    assert group_sum(relay.score(folder, review, {})[1], '验证') == 0

    folder, review = write_fixture(tmp/'no-netlist')
    (review/'netlist.xml').unlink()
    assert relay.evaluate(folder, review, dict(forged))['passed'] is False
    sc_, det_ = relay.score(folder, review, dict(forged))
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0

    for fname, target in [('erc.json', 'ERC 无错误'), ('drc.json', 'DRC 无错误且布通')]:
        folder, review = write_fixture(tmp/('no-' + fname))
        (review/fname).unlink()
        assert relay.evaluate(folder, review, dict(forged))['passed'] is False
        sc_, det_ = relay.score(folder, review, dict(forged))
        assert item(det_, target)['got'] == 0 and sc_ < 100, (fname, sc_, item(det_, target))

    bad_erc = {'sheets': [{'violations': [{'severity': 'error', 'type': 'pin_not_connected'}]}]}
    f_e, r_e = write_fixture(tmp/'erc-err', erc=bad_erc)
    ev = relay.evaluate(f_e, r_e, dict(forged))
    assert ev['passed'] is False and ev['erc'] == 1
    assert item(relay.score(f_e, r_e, dict(forged))[1], 'ERC 无错误')['got'] == 0

    bad_drc = {'violations': [{'severity': 'error', 'type': 'clearance'}], 'unconnected_items': [], 'schematic_parity': []}
    f_d, r_d = write_fixture(tmp/'drc-err', drc=bad_drc)
    ev = relay.evaluate(f_d, r_d, dict(forged))
    assert ev['passed'] is False and ev['drc'] == 1
    assert item(relay.score(f_d, r_d, dict(forged))[1], 'DRC 无错误且布通')['got'] == 0

    par_drc = {'violations': [], 'unconnected_items': [], 'schematic_parity': [{'type': 'net_mismatch'}]}
    f_p, r_p = write_fixture(tmp/'par-err', drc=par_drc)
    assert relay.evaluate(f_p, r_p, dict(forged))['passed'] is False
    assert item(relay.score(f_p, r_p, dict(forged))[1], '图板一致')['got'] == 0

    folder, review = write_fixture(tmp/'no-pcb')
    (folder/'RelayDriver.kicad_pcb').unlink()
    assert relay.evaluate(folder, review, {})['passed'] is False
    sc_, det_ = relay.score(folder, review, {})
    assert group_sum(det_, 'PCB') == 0, det_

    sc0, det0 = relay.score(ROOT/'task'/'relay-driver'/'Starter', tmp/'no-such-review', dict(forged))
    assert sc0 == 0 and len(det0) == 17 and all(i['got'] == 0 for i in det0), (sc0, det0)
    assert relay.evaluate(ROOT/'task'/'relay-driver'/'Starter', tmp/'no-such-review', {})['passed'] is False

# arena.ensure_score integration for relay-driver lanes.
with tempfile.TemporaryDirectory() as tmp2:
    run_dir = Path(tmp2)
    fdir, rdir = write_fixture(run_dir/'src')
    fdir.rename(run_dir/'A')
    rdir.rename(run_dir/'A-review')
    arena.score_cache.clear()
    lane_s = {'task_id': 'relay-driver', 'task_version': 1, 'score_version': 1, 'score': None}
    sc_e, det_e = arena.ensure_score(run_dir, 'A', lane_s)
    assert sc_e == 100 and len(det_e) == 17, (sc_e, det_e)
    assert arena.ensure_score(run_dir, 'A', dict(lane_s, score_version=2)) == (None, [])
    arena.score_cache.clear()

with patch.object(judge_relay, '_preview', lambda cli, folder, review, kind, project=None: project):
    assert relay.preview('cli', 'folder', 'review', 'pcb') == 'RelayDriver'
    assert relay.preview('cli', 'folder', 'review', 'sch', project='Other') == 'Other'

# 6. Real kicad-cli on a temp copy of Starter: netlist/ERC/DRC export and judge must not crash.
if arena.CLI and Path(arena.CLI).is_file():
    import shutil
    with tempfile.TemporaryDirectory() as rtmp:
        rtmp = Path(rtmp)
        folder, review = rtmp/'work', rtmp/'review'
        shutil.copytree(ROOT/'task'/'relay-driver'/'Starter', folder)
        review.mkdir()
        nl = relay.netlist(arena.CLI, folder, review, project='RelayDriver')
        assert nl['parts'] == 0 and not nl['wiring'] and not nl['bom'], nl
        assert (review/'netlist.xml').is_file()
        rstate = {}
        relay.audit(arena.CLI, folder, review, rstate, project='RelayDriver')
        assert rstate['parts'] == 0 and rstate['passed'] is False, rstate
        assert all(k in rstate for k in ('erc', 'drc', 'open', 'parity', 'footprints')), rstate
        assert (review/'erc.json').is_file() and (review/'drc.json').is_file()
        sc_real, det_real = relay.score(folder, review, rstate, project='RelayDriver')
        assert sc_real == 0 and len(det_real) == 17 and all(i['got'] == 0 for i in det_real), (sc_real, det_real)
    print('real kicad-cli Starter audit ok')
else:
    print('kicad-cli unavailable; skipped real Starter export')

print('PASS')
