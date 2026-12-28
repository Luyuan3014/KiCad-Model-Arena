"""Offline V3-T T2 tests for relay-driver: registry, Starter, netlist/param rules, layout/routing, isolation, silk and stale evidence."""
import json, math, re, shutil, sys, tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_v2, tasks

ET = judge.ET
GROUP_MAX = judge_v2.GROUP_MAX

# 1. Registry: exact params and dedicated V2 judge object.
assert tasks.DEFAULT_TASK_ID == 'led-chaser' and len(tasks.REGISTRY) == 7
t = tasks.get_task('relay-driver')
assert t is not None
assert (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == ('RelayDriver', '困难', 'L4', 4500, 11, 9)
assert t['version'] == 1 and t['task_version'] == 1 and t['score_version'] == 2
assert t['judge_key'] == 'relay_driver_v2' and 'relay_driver_v1' not in tasks.JUDGES
relay = tasks.JUDGES['relay_driver_v2']
assert t['judge'] is relay and relay is judge_v2.JUDGE_RELAY_DRIVER and relay.score_version == 2
assert relay is not judge_v2.JUDGE_TIMER_LED and relay is not judge_v2.JUDGE_USB_C_SINK
for fn in ('preview', 'netlist', 'audit', 'score'):
    assert callable(getattr(relay, fn)), fn
assert relay.spec['project'] == 'RelayDriver'
assert t['source']['meta'] == 'relay-driver/task.json'
assert t['source']['brief'] == 'relay-driver/brief.txt' and t['source']['starter'] == 'relay-driver/Starter'
assert arena.lane_judge({'task_id': 'relay-driver', 'task_version': 1, 'score_version': 2}) is relay
assert arena.lane_judge({'task_id': 'relay-driver', 'task_version': 1, 'score_version': 1}) is None
assert arena.lane_project({'task_id': 'relay-driver'}) == 'RelayDriver'
assert tasks.JUDGES['usb_c_sink_v2'] is judge_v2.JUDGE_USB_C_SINK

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
              '2.0 mm', '0.25 mm', '0.5 mm', 'zone', '外接圆', '过孔', '隔离间距', 'passed', 'relay_driver_v2',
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
    shutil.copyfile(ROOT/'task'/'relay-driver'/'Starter'/'RelayDriver.kicad_pro', folder/'RelayDriver.kicad_pro')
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
# 5. Real V2 score path: six groups, symmetry, R1 windows, layout, isolation, power width and caps.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    folder, review = write_fixture(tmp/'full')
    state = {}
    relay.evaluate(folder, review, state)
    sc, det = relay.score(folder, review, state)
    assert sc == 100 and sum(i['max'] for i in det) == 100, (sc, [i for i in det if i['got'] != i['max']])
    assert all(i['got'] == i['max'] for i in det)
    assert {g: round(sum(i['max'] for i in det if i['group'] == g), 4) for g in GROUP_MAX} == GROUP_MAX
    assert item(det, '隔离间距')['max'] == 4
    assert state['passed'] and state['audit_status'] == 'complete' and state['rule_status'] == 'ok'
    assert not any(r['rule'] == 'five_step_cycle' for r in state['functional_checks'])
    json.dumps(state, allow_nan=False)

    for label, groups in [('nonpolar', nonpolar_swapped(full_groups())),
                          ('coil', coil_swapped(full_groups())),
                          ('both', nonpolar_swapped(coil_swapped(full_groups())))]:
        f2, r2 = write_fixture(tmp/f'pos-{label}', netlist_groups=groups)
        assert relay.score(f2, r2, {})[0] == 100, label
        assert relay.evaluate(f2, r2, {})['passed'] is True, label

    def pcb_case(name, **kw):
        f, rev = write_fixture(tmp/f'pcb-{name}', pcb_kwargs=kw)
        sc_, det_ = relay.score(f, rev, {})
        return relay.evaluate(f, rev, {}), sc_, det_

    # R1 / R2 / R3 parameter windows through full V2 score and passed.
    import re as _re
    for label, ref, val, ok in [('r1-820', 'R1', '820', True), ('r1-1.78k', 'R1', '1.78k', True),
                                ('r1-low', 'R1', '810', False), ('r1-high', 'R1', '1.8k', False),
                                ('r2-bad', 'R2', '9.8k', False), ('r3-bad', 'R3', '2.0k', False)]:
        s0 = make_sch_text()
        pos = s0.index(f'(property "Reference" "{ref}"')
        vp = s0.index('(property "Value" "', pos)
        v_end = s0.index('"', vp + len('(property "Value" "')) + 1
        stxt = s0[:vp] + f'(property "Value" "{val}"' + s0[v_end:]
        # Write fixture with matching value, then fix symbol value property cleanly from generated text.
        f2, r2 = write_fixture(tmp/f'{label}-fixture', netlist_values={ref: val})
        base_sch = (f2/'RelayDriver.kicad_sch').read_text(encoding='utf-8')
        p0 = base_sch.index(f'(property "Reference" "{ref}"')
        vp0 = base_sch.index('(property "Value" "', p0)
        vend0 = base_sch.index('"', vp0 + len('(property "Value" "')) + 1
        # Find closing quote of Value string: vp0 starts property, locate quote after opening quote.
        q1 = vp0 + len('(property "Value" "')
        q2 = base_sch.index('"', q1)
        fixed_sch = base_sch[:q1] + val + base_sch[q2:]
        (f2/'RelayDriver.kicad_sch').write_text(fixed_sch, encoding='utf-8')
        sc_v, _ = relay.score(f2, r2, {})
        ev_v = relay.evaluate(f2, r2, {})
        assert (sc_v == 100 and ev_v['passed'] is True) if ok else (sc_v < 100 and ev_v['passed'] is False), (label, sc_v, ev_v['passed'])

    # Isolation boundary and topology cases.
    ev, sc_, det_ = pcb_case('iso-ok', segs=DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'COM')])
    assert item(det_, '隔离间距')['got'] == 4 and ev['passed'] and sc_ == 100
    for label, y, ok in [('gap1.9', 97.4, False), ('gap2.0', 97.5, True), ('gap2.1', 97.6, True)]:
        segs = DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'COM'), (145, y, 153, y, 0.5, 'GND')]
        ev, sc_, det_ = pcb_case('iso-' + label, segs=segs)
        assert (item(det_, '隔离间距')['got'] == 4) is ok
        assert ev['passed'] is ok and (sc_ <= 79) is (not ok), (label, sc_, ev['score_caps'] if 'score_caps' in ev else '')
    r_pad = 1.7 * math.sqrt(2) / 2
    for label, gap, ok in [('pad-gap1.95', 1.95, False), ('pad-gap2.0', 2.0, True)]:
        cx = 154.0 - (r_pad + 0.2 + gap)
        segs = [(cx, 98.0, cx, 104.0, 0.4, 'CTRL')] + [s for s in DEFAULT_SEGS if not (s[5] in ('COM', 'NO', 'NC') and s[2] >= 150)]
        ev, sc_, det_ = pcb_case('iso-' + label, segs=segs)
        assert (item(det_, '隔离间距')['got'] == 4) is ok and ev['passed'] is ok
    contact_close = DEFAULT_SEGS + [(150, 95, 155, 95, 0.5, 'COM'), (150, 95.4, 155, 95.4, 0.5, 'NO')]
    ev, sc_, det_ = pcb_case('contact-to-contact-ok', segs=contact_close)
    assert item(det_, '隔离间距')['got'] == 4 and ev['passed'] is True and sc_ == 100

    rename_map = {'COM': 'RN_C', 'NO': 'RN_NO', 'NC': 'RN_NC', '+12V': 'RN_12', 'GND': 'RN_G', 'COLLECTOR': 'RN_COL'}
    ev, sc_, det_ = pcb_case('renamed-nets-ok', net_map=rename_map)
    assert item(det_, '隔离间距')['got'] == 4 and item(det_, '线宽')['got'] == 2 and sc_ == 100
    segs = DEFAULT_SEGS + [(145, 95, 153, 95, 0.5, 'RN_C'), (145, 97.4, 153, 97.4, 0.5, 'RN_G')]
    ev, sc_, det_ = pcb_case('renamed-nets-bad-gap', segs=segs, net_map=rename_map)
    assert item(det_, '隔离间距')['got'] == 0 and ev['passed'] is False and sc_ <= 79
    ev, sc_, det_ = pcb_case('renamed-power-thin', segs=list(DEFAULT_SEGS) + [(101, 84, 105, 84, 0.4, '+12V')], net_map={'+12V': 'RN_12'})
    assert item(det_, '线宽')['got'] == 0 and sc_ < 100 and ev['passed'] is True

    # Numeric net syntax still resolves contact and power nets.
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
    assert relay.score(f_n, r_n, {})[0] == 100 and relay.evaluate(f_n, r_n, {})['passed'] is True
    ev, sc_, det_ = pcb_case('has-zone', zones=('GND',))
    assert item(det_, '隔离间距')['got'] == 0 and item(det_, '线宽')['got'] == 0 and not ev['passed']

    for s in ('few', 'no_plus', 'bside'):
        ev, sc_, det_ = pcb_case('silk-' + s, silk=s)
        assert item(det_, '丝印与极性')['got'] == 0 and sc_ < 100 and ev['passed'] is True

    # 49 power-ground cap uses real physical rail pins and survives nonpolar/coil pin swaps.
    def add_seg_uuids(f, lines):
        p = f/'RelayDriver.kicad_pcb'
        txt = p.read_text(encoding='utf-8').rstrip()[:-1] + '\n' + '\n'.join(lines) + '\n)\n'
        p.write_text(txt, encoding='utf-8')

    def drc_cross(uuids, a, b):
        return {'coordinate_units': 'mm', 'included_severities': ['error', 'warning'], 'ignored_checks': [],
                'violations': [{'type': 'tracks_crossing', 'severity': 'error', 'description': a + '-' + b,
                                'pos': {'x': 110, 'y': 95}, 'layer': 'F.Cu',
                                'items': [{'uuid': uuids[0]}, {'uuid': uuids[1]}]}],
                'unconnected_items': [], 'schematic_parity': []}

    for label, groups in [('relay-base', full_groups()), ('relay-swapped', nonpolar_swapped(coil_swapped(full_groups())))]:
        f2, r2 = write_fixture(tmp/label, netlist_groups=groups)
        add_seg_uuids(f2, ['(segment (start 100 95) (end 120 95) (width 0.4) (layer "F.Cu") (net "+12V") (uuid "rps-a"))',
                           '(segment (start 110 85) (end 110 105) (width 0.4) (layer "F.Cu") (net "GND") (uuid "rps-b"))'])
        (r2/'drc.json').write_text(json.dumps(drc_cross(('rps-a', 'rps-b'), '+12V', 'GND')), encoding='utf-8')
        stp = {}
        scp, _ = relay.score(f2, r2, stp)
        assert stp['applied_cap'] == 49 and scp <= 49 and not stp['passed'], (label, stp['score_caps'])

    # Stale / missing artifacts and forged state.
    forged = {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': 9}
    for name, mutate in [('no-sch', lambda f, r: (f/'RelayDriver.kicad_sch').unlink()),
                         ('no-netlist', lambda f, r: (r/'netlist.xml').unlink())]:
        f, r = write_fixture(tmp/name)
        mutate(f, r)
        stx = {}
        sc_, det_ = relay.score(f, r, stx)
        assert group_sum(det_, '电路功能') == 0 and item(det_, 'ERC')['got'] == 0 and stx['audit_status'] == 'failed' and not stx['passed']

    f_b, r_b = write_fixture(tmp/'stale-value')
    s0 = make_sch_text().replace('"G5LE-1"', '"WRONG-RELAY"')
    (f_b/'RelayDriver.kicad_sch').write_text(s0, encoding='utf-8')
    stx = {}
    relay.score(f_b, r_b, stx)
    assert stx['passed'] is False and stx['audit_status'] == 'failed'

    bad_drc = {'violations': [{'severity': 'error', 'type': 'clearance'}], 'unconnected_items': [], 'schematic_parity': []}
    f_d, r_d = write_fixture(tmp/'drc-err', drc=bad_drc)
    sc_, det_ = relay.score(f_d, r_d, forged)
    assert item(det_, 'DRC 其余检查')['got'] == 0 and relay.evaluate(f_d, r_d, {})['passed'] is False

# arena.ensure_score integration for relay-driver V2 lanes and .kicad_dru cache signature.
with tempfile.TemporaryDirectory() as tmp2:
    run_dir = Path(tmp2)
    fdir, rdir = write_fixture(run_dir/'src')
    fdir.rename(run_dir/'A')
    rdir.rename(run_dir/'A-review')
    arena.score_cache.clear()
    lane_s = {'task_id': 'relay-driver', 'task_version': 1, 'score_version': 2, 'score': None, 'status': '已交卷'}
    sc_e, det_e = arena.ensure_score(run_dir, 'A', lane_s)
    assert sc_e == 100 and sum(i['max'] for i in det_e) == 100
    assert arena.ensure_score(run_dir, 'A', dict(lane_s, score_version=1)) == (None, [])
    calls = []
    orig_score = relay.score
    with patch.object(relay, 'score', wraps=orig_score, side_effect=lambda *a, **kw: (calls.append(1), orig_score(*a, **kw))[1]):
        arena.score_cache.clear()
        s1 = dict(lane_s, score=None, score_detail=[])
        arena.ensure_score(run_dir, 'A', s1)
        s2 = dict(lane_s, score=None, score_detail=[])
        arena.ensure_score(run_dir, 'A', s2)
        assert len(calls) == 1
        dru = run_dir/'A'/'custom.kicad_dru'
        dru.write_text('(rule "test" (constraint clearance (min 0.2mm)))', encoding='utf-8')
        s3 = dict(lane_s, score=None, score_detail=[])
        arena.ensure_score(run_dir, 'A', s3)
        assert len(calls) == 2 and s3['passed'] is False
        dru.write_text('(rule "test" (constraint clearance (min 0.3mm)))', encoding='utf-8')
        s4 = dict(lane_s, score=None, score_detail=[])
        arena.ensure_score(run_dir, 'A', s4)
        assert len(calls) == 3
    arena.score_cache.clear()

with patch.object(judge, 'preview', return_value='ok') as pv:
    assert relay.preview('cli', 'folder', 'review', 'pcb') == 'ok'
    assert pv.call_args.kwargs['project'] == 'RelayDriver'

# 6. Real kicad-cli on a temp copy of Starter: netlist/ERC/DRC export and JSON-safe audit.
if arena.CLI and Path(arena.CLI).is_file():
    with tempfile.TemporaryDirectory() as rtmp:
        rtmp = Path(rtmp)
        folder, review = rtmp/'work', rtmp/'review'
        shutil.copytree(ROOT/'task'/'relay-driver'/'Starter', folder)
        review.mkdir()
        nl = relay.netlist(arena.CLI, folder, review, project='RelayDriver')
        assert nl['parts'] == 0 and not nl['wiring'] and not nl['bom']
        json.dumps(nl)
        rstate = {}
        relay.audit(arena.CLI, folder, review, rstate, project='RelayDriver')
        json.dumps(rstate, allow_nan=False)
        assert rstate['parts'] == 0 and rstate['passed'] is False and rstate['audit_status'] == 'complete'
        sc_real, det_real = relay.score(folder, review, rstate, project='RelayDriver')
        assert sc_real == 0 and all(i['got'] == 0 for i in det_real)
    print('real kicad-cli Starter audit ok')

# 7. Shared-fixture numeric net IDs and restored layout/routing/schematic negative cases.
from _v2_task_fixtures import make_task_case, write_task_sch, write_task_pcb


def _pad_chunk(text, ref, pin):
    a = text.index(f'(footprint "lib:{ref}"')
    start = text.index(f'(pad "{pin}"', a)
    nxt = text.find('(pad "', start + 5)
    fp_end = text.index('(footprint', a + 10) if '(footprint' in text[a + 10:] else len(text)
    end = nxt if nxt > 0 and nxt < fp_end else fp_end
    return text[start:end]


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    spec = judge_v2.RELAY_DRIVER_SPEC

    def numeric_relay(name):
        f, r = make_task_case(tmp, 'relay-driver', name)
        pf = f/'RelayDriver.kicad_pcb'
        raw = pf.read_text(encoding='utf-8')
        names = sorted(set(re.findall(r'\(net "([^"]+)"\)', raw)))
        mapping = {nm: str(i + 1) for i, nm in enumerate(names)}
        for nm, num in mapping.items():
            raw = raw.replace(f'(net "{nm}")', f'(net {num} "{nm}")')
        raw = '\n'.join(re.sub(r'\(net (\d+) "[^"]*"\)', r'(net \1)', ln)
                        if ln.startswith('(segment') else ln for ln in raw.splitlines())
        pf.write_text(raw, encoding='utf-8')
        return f, r

    f_g, r_g = numeric_relay('num-good')
    assert relay.score(f_g, r_g, {})[0] == 100 and relay.evaluate(f_g, r_g, {})['passed'] is True
    raw0 = (f_g/'RelayDriver.kicad_pcb').read_text(encoding='utf-8')

    def pnum(ref, pin):
        return re.search(r'\(net (\d+)(?=\s|\))', _pad_chunk(raw0, ref, pin)).group(1)

    j3_1, j1_2, j1_1, k1_5 = pnum('J3', '1'), pnum('J1', '2'), pnum('J1', '1'), pnum('K1', '5')
    extra_pairs = [
        ('num-close', f'(segment (start 101 88) (end 108 88) (width 0.5) (layer "F.Cu") (net {j3_1}))\n'
                      f'(segment (start 101 88.4) (end 108 88.4) (width 0.5) (layer "F.Cu") (net {j1_2}))'),
        ('num-thin', f'(segment (start 101 86) (end 105 86) (width 0.4) (layer "F.Cu") (net {j1_1}))'),
    ]
    for name, extra in extra_pairs:
        f, r = numeric_relay(name)
        pf = f/'RelayDriver.kicad_pcb'
        pf.write_text(pf.read_text(encoding='utf-8').replace('(version 20261217)', '(version 20261217)\n' + extra, 1),
                      encoding='utf-8')
        sc_n, det_n = relay.score(f, r, {})
        if name == 'num-close':
            assert item(det_n, '隔离间距')['got'] == 0 and not relay.evaluate(f, r, {})['passed']
        else:
            assert item(det_n, '线宽')['got'] == 0

    j3_2, j3_3 = pnum('J3', '2'), pnum('J3', '3')
    for label, pnum_val in [('+12V', j1_1), ('GND', j1_2), ('COLLECTOR', k1_5),
                            ('COM', j3_1), ('NO', j3_2), ('NC', j3_3)]:
        f_n, r_n = numeric_relay('pwr-' + label)
        pf = f_n/'RelayDriver.kicad_pcb'
        pf.write_text(pf.read_text(encoding='utf-8').replace(
            '(version 20261217)',
            f'(version 20261217)\n(segment (start 101 86) (end 105 86) (width 0.49) (layer "F.Cu") (net {pnum_val}))', 1),
            encoding='utf-8')
        assert item(relay.score(f_n, r_n, {})[1], '线宽')['got'] == 0, label

    for label, pos, mutate in [
        ('outline', None, lambda txt: txt.replace('(start 100 80) (end 160 120)', '(start 100 80) (end 165 120)')),
        ('backside', None, None),
        ('spacing', {'R2': (112, 112), 'R3': (114, 112)}, None),
        ('flow', {'Q1': (145, 102), 'K1': (125, 104)}, None),
    ]:
        f, r = make_task_case(tmp, 'relay-driver', 'lay-' + label)
        if pos is not None:
            write_task_pcb(f, spec, positions=pos)
        elif label == 'backside':
            p = f/'RelayDriver.kicad_pcb'
            txt = p.read_text(encoding='utf-8')
            a = txt.index('(footprint "lib:D2"'); b = txt.index('(footprint', a + 10)
            p.write_text(txt[:a] + txt[a:b].replace('(layer "F.Cu")', '(layer "B.Cu")') + txt[b:], encoding='utf-8')
        else:
            p = f/'RelayDriver.kicad_pcb'
            p.write_text(mutate(p.read_text(encoding='utf-8')), encoding='utf-8')
        assert relay.evaluate(f, r, {})['passed'] is False, label

    f_f, r_f = make_task_case(tmp, 'relay-driver', 'few-seg')
    p = f_f/'RelayDriver.kicad_pcb'
    lines = p.read_text(encoding='utf-8').splitlines()
    seg_lines = [ln for ln in lines if ln.startswith('(segment')]
    p.write_text('\n'.join(ln for ln in lines if ln not in seg_lines[:3]), encoding='utf-8')
    assert item(relay.score(f_f, r_f, {})[1], '线宽')['got'] == 0

    f_w, r_w = make_task_case(tmp, 'relay-driver', 'thin-all')
    p = f_w/'RelayDriver.kicad_pcb'
    p.write_text(p.read_text(encoding='utf-8').replace('(width 0.3)', '(width 0.24)'), encoding='utf-8')
    assert item(relay.score(f_w, r_w, {})[1], '线宽')['got'] == 0

    f_s, r_s = make_task_case(tmp, 'relay-driver', 'sch-flow')
    write_task_sch(f_s, spec, positions={'J2': (150, 50), 'J3': (20, 65)})
    assert item(relay.score(f_s, r_s, {})[1], '信号流向')['got'] == 0

    f_sp, r_sp = make_task_case(tmp, 'relay-driver', 'sch-spacing')
    write_task_sch(f_sp, spec, positions={'R2': (50, 110), 'R3': (52, 110)})
    assert item(relay.score(f_sp, r_sp, {})[1], '间距与分区')['got'] == 0

    f_w2, r_w2 = make_task_case(tmp, 'relay-driver', 'sch-wires')
    sp = f_w2/'RelayDriver.kicad_sch'
    sp.write_text(re.sub(r'\(wire \(pts \(xy [0-9.]+ [0-9.]+\) \(xy [0-9.]+ [0-9.]+\)\)\)', '', sp.read_text(encoding='utf-8')),
                  encoding='utf-8')
    assert item(relay.score(f_w2, r_w2, {})[1], '导线与连接')['got'] == 0

    f_h, r_h = make_task_case(tmp, 'relay-driver', 'sch-hide')
    sp = f_h/'RelayDriver.kicad_sch'
    txt = sp.read_text(encoding='utf-8')
    txt = re.sub(r'(\(property "Value" "[^"]+" \(at [0-9.]+ [0-9.]+ 0)\)\)', r'\1 (hide))', txt, count=1)
    sp.write_text(txt, encoding='utf-8')
    assert item(relay.score(f_h, r_h, {})[1], '标注清晰')['got'] == 0

print('relay restored V2 negatives PASS')
print('PASS')
