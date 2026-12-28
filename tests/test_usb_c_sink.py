"""Offline V3-T T1 tests for usb-c-sink: registry, Starter, netlist rules, layout/routing/silk gates and stale evidence."""
import json, re, sys, tempfile, threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_circuit, judge_usbc, tasks

ET = judge.ET
GROUP_MAX = judge.GROUP_MAX

# 1. Registry: exact params and dedicated judge object.
assert tasks.DEFAULT_TASK_ID == 'led-chaser' and len(tasks.REGISTRY) == 7, len(tasks.REGISTRY)
t = tasks.get_task('usb-c-sink')
assert t is not None, 'usb-c-sink not registered'
assert (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == ('UsbSink', '困难', 'L4', 4500, 11, 9)
assert t['version'] == 1 and t['task_version'] == 1 and t['score_version'] == 1
assert t['judge_key'] == 'usb_c_sink_v1' and 'usb_c_sink_v1' in tasks.JUDGES
usbc = tasks.JUDGES['usb_c_sink_v1']
assert t['judge'] is usbc and usbc is judge_usbc.JUDGE
assert usbc is not judge_circuit.INDICATOR and usbc is not judge_circuit.TIMER
for fn in ('preview', 'netlist', 'audit', 'score'):
    assert callable(getattr(usbc, fn)), fn
assert usbc.spec['project'] == 'UsbSink'
assert t['source']['meta'] == 'usb-c-sink/task.json'
assert t['source']['brief'] == 'usb-c-sink/brief.txt' and t['source']['starter'] == 'usb-c-sink/Starter'
assert arena.lane_judge({'task_id': 'usb-c-sink', 'task_version': 1, 'score_version': 1}) is usbc
assert arena.lane_judge({'task_id': 'usb-c-sink', 'task_version': 1, 'score_version': 2}) is None
assert arena.lane_project({'task_id': 'usb-c-sink'}) == 'UsbSink'

# 2. Starter validity: trio only, blank schematic, fresh UUIDs, pro filename, 55x35 board outline.
st = ROOT/'task'/'usb-c-sink'/'Starter'
assert st.is_dir()
assert sorted(p.name for p in st.iterdir()) == ['UsbSink.kicad_pcb', 'UsbSink.kicad_pro', 'UsbSink.kicad_sch'], [p.name for p in st.iterdir()]
pro = json.loads((st/'UsbSink.kicad_pro').read_text('utf-8'))
assert pro['meta']['filename'] == 'UsbSink.kicad_pro'
sch_txt = (st/'UsbSink.kicad_sch').read_text('utf-8')
sch = judge.sexp(sch_txt)
sinfo = judge._sch_info(sch)
assert sch[0] == 'kicad_sch' and sinfo['syms'] == {} and sinfo['wires'] == 0
pcb_txt = (st/'UsbSink.kicad_pcb').read_text('utf-8')
pcb = judge.sexp(pcb_txt)
pinfo = judge._pcb_info(pcb)
assert pinfo['edge'] == (100.0, 80.0, 155.0, 115.0), pinfo['edge']
assert pinfo['fps'] == {} and pinfo['widths'] == []
uuid_re = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
old_uuids = set()
for starter in [ROOT/'task'/'Starter', ROOT/'task'/'timer-led'/'Starter', ROOT/'task'/'led-indicator'/'Starter']:
    for f in starter.iterdir():
        old_uuids |= set(uuid_re.findall(f.read_text('utf-8')))
new_uuids = set(uuid_re.findall(sch_txt)) | set(uuid_re.findall(pcb_txt))
assert new_uuids and not (old_uuids & new_uuids), sorted(old_uuids & new_uuids)

# 3. Brief covers T1 constraints and score table.
brief = (ROOT/'task'/'usb-c-sink'/'brief.txt').read_text('utf-8')
for token in ('UsbSink', 'usb-c-sink', '困难', 'L4', '75 分钟（4500 秒）', 'USB-C', 'USBLC6-2SC6', 'AMS1117-3.3',
              '5.1k', '500mA', '10u', '22u', '1k', 'GREEN', 'OUT', 'x(J1) < x(U2) < x(U1) < x(J2)',
              'VBUS_RAW', '+5V', '+3V3', 'LED_A', 'passed', 'A8', 'B8', 'no-connect', '0.25 mm', '0.5 mm',
              '18', '12', '14', '100', '5049', '5151', '990', '1010', 'usb_c_sink_v1', '100'):
    assert token in brief, ('brief missing token', token)

# Reference physical netlist (nonpolar pins are deliberately written per pin before swap tests).
NETS = [
    'J1.A4 J1.A9 J1.B4 J1.B9 F1.1 U2.5',
    'J1.A1 J1.A12 J1.B1 J1.B12 J1.SH U2.2 U1.1 R1.2 R2.2 C1.2 C2.2 D1.1 J2.3',
    'J1.A5 R1.1',
    'J1.B5 R2.1',
    'J1.A6 J1.B6 U2.1 U2.6 J2.4',
    'J1.A7 J1.B7 U2.3 U2.4 J2.5',
    'F1.2 U1.3 C1.1 J2.1',
    'U1.2 C2.1 R3.1 J2.2',
    'R3.2 D1.2',
]
NET_NAMES = ['VBUS_RAW', 'GND', 'CC1', 'CC2', 'USB_D+', 'USB_D-', '+5V', '+3V3', 'LED_A']
VALUES = {'J1': 'USB-C', 'R1': '5.1k', 'R2': '5.1k', 'F1': '500mA', 'U2': 'USBLC6-2SC6',
          'U1': 'AMS1117-3.3', 'C1': '10u', 'C2': '22u', 'R3': '1k', 'D1': 'GREEN', 'J2': 'OUT'}
FPS = {'J1': 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12',
       'R1': 'Resistor_SMD:R_0805_2012Metric', 'R2': 'Resistor_SMD:R_0805_2012Metric',
       'F1': 'Fuse:Fuse_1206_3216Metric', 'U2': 'Package_TO_SOT_SMD:SOT-23-6',
       'U1': 'Package_TO_SOT_SMD:SOT-223-3_TabPin2', 'C1': 'Capacitor_SMD:C_0805_2012Metric',
       'C2': 'Capacitor_SMD:C_1206_3216Metric', 'R3': 'Resistor_SMD:R_0805_2012Metric',
       'D1': 'LED_SMD:LED_0805_2012Metric', 'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical'}
NONPOLAR = ('R1', 'R2', 'R3', 'C1', 'C2', 'F1')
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


def esd_swapped(groups):
    m = {'U2.1': 'U2.3', 'U2.6': 'U2.4', 'U2.3': 'U2.1', 'U2.4': 'U2.6'}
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


def shared_cc(groups):
    out = []
    for g in groups:
        if g == ['J1.A5', 'R1.1']:
            out.append(['J1.A5', 'J1.B5', 'R1.1'])
        elif g == ['J1.B5', 'R2.1']:
            out.append(['R2.1'])
        else:
            out.append(list(g))
    return out


def cc_to_vbus(groups):
    out = []
    for g in groups:
        if g == ['J1.A5', 'R1.1']:
            out.append(['J1.A5'])
        elif g == ['J1.A4', 'J1.A9', 'J1.B4', 'J1.B9', 'F1.1', 'U2.5']:
            out.append(g + ['R1.1'])
        else:
            out.append(list(g))
    return out


def short_f1(groups):
    out = []
    for g in groups:
        if g == ['J1.A4', 'J1.A9', 'J1.B4', 'J1.B9', 'F1.1', 'U2.5']:
            out.append(g + ['F1.2', 'U1.3', 'C1.1', 'J2.1'])
        elif g == ['F1.2', 'U1.3', 'C1.1', 'J2.1']:
            continue
        else:
            out.append(list(g))
    return out


def make_root(groups=None, values=None, fps=None, extra=None, omit=None):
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
        ET.SubElement(c, 'footprint').text = FPS['R3']
    nets = ET.SubElement(root, 'nets')
    for g in groups:
        net = ET.SubElement(nets, 'net')
        for key in g:
            r, p = key.split('.')
            ET.SubElement(net, 'node', ref=r, pin=p)
    return root

SCH_POS = {'J1': (40, 60), 'U2': (75, 60), 'U1': (110, 60), 'J2': (145, 60)}
for _i, _ref in enumerate(r for r in REFS if r not in SCH_POS):
    SCH_POS[_ref] = (40 + 28 * _i, 115)

PCB_POS = {'J1': (105.5, 97.5), 'U2': (114.0, 97.5), 'U1': (126.0, 97.5), 'J2': (145.0, 97.5),
           'R1': (105.5, 106.0), 'R2': (112.0, 106.0), 'F1': (118.5, 106.0), 'C1': (125.0, 106.0),
           'C2': (131.5, 106.0), 'R3': (138.0, 106.0), 'D1': (144.5, 106.0)}
PAD_PINS = {'J1': ['A1', 'A12', 'B1', 'B12', 'A4', 'A9', 'B4', 'B9', 'A5', 'B5', 'A6', 'B6', 'A7', 'B7', 'A8', 'B8', 'SH'],
            'U2': ['1', '2', '3', '4', '5', '6'], 'U1': ['1', '2', '3'], 'J2': ['1', '2', '3', '4', '5'],
            'R1': ['1', '2'], 'R2': ['1', '2'], 'F1': ['1', '2'], 'C1': ['1', '2'], 'C2': ['1', '2'],
            'R3': ['1', '2'], 'D1': ['1', '2']}
PIN_NETS = {}
for _net, _group in zip(NET_NAMES, NETS):
    for _key in _group.split():
        PIN_NETS[_key] = _net


def make_sch_text():
    lines = ['(kicad_sch (version 20261130) (paper "A4")']
    for ref in REFS:
        x, y = SCH_POS[ref]
        lines.append(f'(symbol (lib_id "Device:T") (at {x} {y} 0) '
                     f'(property "Reference" "{ref}" (at {x} {y - 2} 0)) '
                     f'(property "Value" "{VALUES[ref]}" (at {x} {y + 2} 0)) '
                     f'(property "Footprint" "{FPS[ref]}" (at {x} {y + 4} 0)))')
    for i in range(16):
        lines.append(f'(wire (pts (xy 20 {15 + i * 3}) (xy 32 {15 + i * 3})))')
    lines.append(')')
    return '\n'.join(lines)


def pad_line(ref, pin, idx, j1_a1_dx):
    if ref == 'J1' and pin == 'A1':
        x, y = j1_a1_dx, -3.0
    elif ref == 'J1':
        x, y = -3.5 + 0.5 * (idx % 7), -2.5 + 0.6 * (idx // 7)
    else:
        x, y = (0.0 if idx == 0 else 1.0), 0.0
    net = PIN_NETS.get(f'{ref}.{pin}', '')
    net_txt = f' (net "{net}")' if net else ''
    return f'(pad "{pin}" smd roundrect (at {x:g} {y:g}) (size 0.8 0.8){net_txt})'


def fp_block(ref, pos, layer, j1_a1_dx):
    fx, fy = pos
    pads = ' '.join(pad_line(ref, pin, i, j1_a1_dx) for i, pin in enumerate(PAD_PINS[ref]))
    return (f'(footprint "lib:{ref}" (layer "{layer}") (at {fx:g} {fy:g} 0) '
            f'(property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS")) '
            f'(property "Value" "{VALUES[ref]}" (at 0 2 0) (layer "F.Fab")) {pads})')


DEFAULT_SEGS = [('GND', 0.6)] * 6 + [('+5V', 0.5)] * 4 + [('VBUS_RAW', 0.5)] * 3 + [('CC1', 0.3)] * 5


def make_pcb_text(pos=None, layers=None, board=None, segs=None, silk='ok', j1_a1_dx=-4.2):
    pos = dict(PCB_POS, **(pos or {}))
    layers = layers or {}
    x0, y0, x1, y1 = board or (100.0, 80.0, 155.0, 115.0)
    lines = ['(kicad_pcb (version 20261217)',
             f'(gr_rect (start {x0:g} {y0:g}) (end {x1:g} {y1:g}) (layer "Edge.Cuts"))']
    if silk == 'ok':
        lines += ['(gr_text "+5V" (at 102 82) (layer "F.SilkS"))',
                  '(gr_text "+3V3" (at 142 82) (layer "F.SilkS"))']
    elif silk == 'no_plus':
        lines += ['(gr_text "5V" (at 102 82) (layer "F.SilkS"))',
                  '(gr_text "3V3" (at 142 82) (layer "F.SilkS"))']
    for ref in REFS:
        lines.append(fp_block(ref, pos[ref], layers.get(ref, 'F.Cu'), j1_a1_dx))
    for i, (net, width) in enumerate(DEFAULT_SEGS if segs is None else segs):
        sx = 101.0 + (i % 9) * 5.0
        sy = 81.0 + (i // 9) * 4.0
        lines.append(f'(segment (start {sx:g} {sy:g}) (end {sx + 2:g} {sy:g}) (width {width:g}) (layer "F.Cu") (net "{net}"))')
    lines.append(')')
    return '\n'.join(lines)


def write_fixture(base, *, netlist_groups=None, netlist_values=None, extra_comp=None, omit_comp=None,
                  pcb_kwargs=None, sch_text=None):
    folder, review = base/'work', base/'review'
    folder.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)
    root = make_root(netlist_groups, netlist_values, extra=extra_comp, omit=omit_comp)
    (review/'netlist.xml').write_bytes(ET.tostring(root, encoding='utf-8'))
    (folder/'UsbSink.kicad_sch').write_text(make_sch_text() if sch_text is None else sch_text, encoding='utf-8')
    (folder/'UsbSink.kicad_pcb').write_text(make_pcb_text(**(pcb_kwargs or {})), encoding='utf-8')
    (review/'erc.json').write_text(json.dumps({'sheets': [{'violations': []}]}), encoding='utf-8')
    (review/'drc.json').write_text(json.dumps({'violations': [], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')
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


# Live render_loop schematic count counts every designator prefix (F/L/Q/K/TP...), not only U/C/J/D/R.
sch_sample = make_sch_text()
assert arena.schematic_part_count(sch_sample) == 11, arena.schematic_part_count(sch_sample)
assert set(arena.SCH_REF_RE.findall(sch_sample)) == set(REFS)
assert [r for r in arena.SCH_REF_RE.findall(sch_sample) if r.startswith('F')] == ['F1']
assert arena.schematic_part_count('(property "Reference" "#PWR0101") (property "Reference" "#FLG01") (property "Reference" "R")') == 0
assert arena.schematic_part_count('(property "Reference" "TP1") (property "Reference" "L2") (property "Reference" "Q3") (property "Reference" "K4") (property "Reference" "SW5")') == 5
with tempfile.TemporaryDirectory() as tmp:
    folder, review = Path(tmp)/'work', Path(tmp)/'review'
    folder.mkdir()
    review.mkdir()
    (folder/'UsbSink.kicad_sch').write_text(sch_sample, encoding='utf-8')
    (folder/'UsbSink.kicad_pcb').write_text('(kicad_pcb)', encoding='utf-8')
    state = {'seconds': 0, 'events': []}
    done = threading.Event()
    done.set()
    class CountJudge:
        def preview(self, cli, folder, review, kind, project=None):
            return False
    with patch.object(arena, 'lane_project', return_value='UsbSink'), \
         patch.object(arena, 'lane_judge', return_value=CountJudge()):
        arena.render_loop(folder, review, state, done)
    assert state['parts'] == 11, state


# 4. Netlist rules: values, footprints, polarity, symmetry, SBU no-connect and negative cases.
r = usbc.check(make_root())
assert r['wiring'] and r['bom'] and r['nets'] == 9 and r['parts'] == 11 and r['values'] == 11, r

for label, groups in [
    ('nonpolar swap', nonpolar_swapped(full_groups())),
    ('symmetric ESD channel', esd_swapped(full_groups())),
    ('nonpolar plus ESD swap', nonpolar_swapped(esd_swapped(full_groups()))),
    ('SBU single-node no-connect nets', full_groups() + [['J1.A8'], ['J1.B8']]),
]:
    rr = usbc.check(make_root(groups=groups))
    assert rr['wiring'] and rr['bom'] and rr['nets'] == 9, (label, rr)

for val in ('5.1k', '5100', '5k1', '5.05k', '5.151k', '5049', '5151', '5100r'):
    for ref in ('R1', 'R2'):
        rr = usbc.check(make_root(values={ref: val}))
        assert rr['wiring'] and rr['values'] == 11 and rr['bom'], ('valid CC value', ref, val, rr)
for val in ('5.0k', '5000', '5048', '5152', '5.2k', '10k', '', 'inf'):
    for ref in ('R1', 'R2'):
        rr = usbc.check(make_root(values={ref: val}))
        assert not rr['bom'] and rr['values'] == 10, ('invalid CC value', ref, val, rr)
for val in ('1k', '1000', '1.0k', '990', '1010', '0.999k', '1.01k', '1k0'):
    rr = usbc.check(make_root(values={'R3': val}))
    assert rr['wiring'] and rr['values'] == 11 and rr['bom'], ('valid R3 value', val, rr)
for val in ('989', '1011', '1.1k', '2.2k', '1k2', '10', ''):
    rr = usbc.check(make_root(values={'R3': val}))
    assert not rr['bom'] and rr['values'] == 10, ('invalid R3 value', val, rr)
for ref, val in [('J1', 'USB_C'), ('F1', '1A'), ('U2', 'USBLC6'), ('U1', 'AMS1117-5.0'),
                 ('C1', '100n'), ('C2', '10u'), ('D1', 'RED'), ('J2', 'OUT5')]:
    rr = usbc.check(make_root(values={ref: val}))
    assert not rr['bom'] and rr['values'] == 10, ('bad value', ref, val, rr)
for ref, fp in [('J1', 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-04'),
                ('R1', 'Resistor_SMD:R_0603_1608Metric'), ('F1', 'Fuse:Fuse_0805_2012Metric'),
                ('U2', 'Package_TO_SOT_SMD:SOT-23-5'), ('U1', 'Package_TO_SOT_SMD:SOT-23-3'),
                ('C1', 'Capacitor_SMD:C_1206_3216Metric'), ('C2', 'Capacitor_SMD:C_0805_2012Metric'),
                ('R3', 'Resistor_SMD:R_1206_3216Metric'), ('D1', 'LED_SMD:LED_0603_1608Metric'),
                ('J2', 'Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Horizontal')]:
    rr = usbc.check(make_root(fps={ref: fp}))
    assert not rr['bom'] and rr['wiring'], ('bad footprint', ref, fp, rr)

esd_same_line = []
for g in full_groups():
    if g == ['J1.A6', 'J1.B6', 'U2.1', 'U2.6', 'J2.4']:
        esd_same_line.append(g + ['U2.3', 'U2.4'])
    elif g == ['J1.A7', 'J1.B7', 'U2.3', 'U2.4', 'J2.5']:
        esd_same_line.append(['J1.A7', 'J1.B7', 'J2.5'])
    else:
        esd_same_line.append(list(g))

neg_groups = [
    ('missing pin', drop_node(full_groups(), 'U2.5')),
    ('missing shield', drop_node(full_groups(), 'J1.SH')),
    ('duplicate pin', add_node(full_groups(), 'J2.3', 'J2.3')),
    ('extra pin connection', add_node(full_groups(), 'J2.1', 'J2.2')),
    ('CC shared resistor', shared_cc(full_groups())),
    ('CC tied to VBUS', cc_to_vbus(full_groups())),
    ('J2 D+/D- swapped', swap_nodes(full_groups(), 'J2.4', 'J2.5')),
    ('D+/D- lines swapped on connector', swap_nodes(swap_nodes(full_groups(), 'J1.A6', 'J1.A7'), 'J1.B6', 'J1.B7')),
    ('ESD channel split', move_node(full_groups(), 'U2.6', 'J2.5')),
    ('ESD both channels same line', esd_same_line),
    ('U2.5 on +5V', move_node(full_groups(), 'U2.5', 'J2.1')),
    ('F1 shorted', short_f1(full_groups())),
    ('U1 reversed', swap_nodes(full_groups(), 'U1.2', 'U1.3')),
    ('LED reversed', swap_nodes(full_groups(), 'D1.1', 'D1.2')),
    ('SBU A8 tied to GND', add_node(full_groups(), 'J1.A8', 'J2.3')),
    ('SBU B8 tied to CC', add_node(full_groups(), 'J1.B8', 'J1.A5')),
    ('SBU tied together', [['J1.A8', 'J1.B8']] + full_groups()),
    ('CC1 and CC2 merged', [['J1.A5', 'J1.B5', 'R1.1', 'R2.1']] + [g for g in full_groups() if g not in (['J1.A5', 'R1.1'], ['J1.B5', 'R2.1'])]),
]
for label, groups in neg_groups:
    rr = usbc.check(make_root(groups=groups))
    assert not rr['wiring'], (label, rr)

assert usbc.check(make_root(extra='C3'))['parts'] == 12 and not usbc.check(make_root(extra='C3'))['bom']
assert usbc.check(make_root(omit='C2'))['parts'] == 10 and not usbc.check(make_root(omit='C2'))['bom']
assert not usbc.check(None)['wiring'] and not usbc.check(None)['bom']

# 5. Full fixture: 100 points, then per-area negative cases and stale-evidence handling.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    folder, review = write_fixture(tmp/'full')
    state = {}
    got = usbc.evaluate(folder, review, state)
    assert got is state and state['passed'] is True and state['wiring'] and state['bom'], state
    assert (state['parts'], state['values'], state['nets'], state['footprints']) == (11, 11, 9, 11), state
    assert all(state[k] == 0 for k in ('erc', 'drc', 'open', 'parity')), state
    sc, det = usbc.score(folder, review, state)
    assert sc == 100 and len(det) == 17, (sc, len(det))
    assert all(i['got'] == i['max'] for i in det), [i for i in det if i['got'] != i['max']]
    assert sum(i['max'] for i in det) == 100
    assert {g: sum(i['max'] for i in det if i['group'] == g) for g in GROUP_MAX} == GROUP_MAX
    assert {i['name'] for i in det if i['group'] == 'PCB'} == {'板框保留', '正面与板内', '布局流向与间距', '走线与线宽', '全部布通', '丝印标识'}
    assert {i['name'] for i in det if i['group'] == '验证'} == {'ERC 无错误', 'DRC 无错误且布通', '图板一致'}

    for label, groups in [('nonpolar', nonpolar_swapped(full_groups())), ('esd', esd_swapped(full_groups())),
                          ('sbu-nc', full_groups() + [['J1.A8'], ['J1.B8']])]:
        f2, r2 = write_fixture(tmp/f'pos-{label}', netlist_groups=groups)
        st2 = {}
        usbc.evaluate(f2, r2, st2)
        assert st2['passed'] is True, (label, st2)
        assert usbc.score(f2, r2, {})[0] == 100, label

    # Netlist/value faults reduce score and always fail the hard gate.
    for label, kw in [
        ('cc-10k', dict(netlist_values={'R1': '10k'})),
        ('r2-10k', dict(netlist_values={'R2': '10k'})),
        ('r3-2.2k', dict(netlist_values={'R3': '2.2k'})),
        ('u1-value', dict(netlist_values={'U1': 'AMS1117-5.0'})),
        ('shared-cc', dict(netlist_groups=shared_cc(full_groups()))),
        ('u2-5-on-5v', dict(netlist_groups=move_node(full_groups(), 'U2.5', 'J2.1'))),
        ('f1-short', dict(netlist_groups=short_f1(full_groups()))),
        ('u1-reversed', dict(netlist_groups=swap_nodes(full_groups(), 'U1.2', 'U1.3'))),
        ('led-reversed', dict(netlist_groups=swap_nodes(full_groups(), 'D1.1', 'D1.2'))),
        ('sbu-connected', dict(netlist_groups=add_node(full_groups(), 'J1.A8', 'J2.3'))),
        ('extra-comp', dict(extra_comp='C3')),
        ('omit-comp', dict(omit_comp='C2')),
    ]:
        f2, r2 = write_fixture(tmp/f'neg-{label}', **kw)
        ev2 = usbc.evaluate(f2, r2, {})
        sc2, det2 = usbc.score(f2, r2, {})
        assert ev2['passed'] is False, (label, ev2)
        assert sc2 < 100 and len(det2) == 17, (label, sc2)

    # Wrong footprint on one ref deducts the Value/footprint item and fails passed.
    f2, r2 = write_fixture(tmp/'bad-fp-u2', netlist_values=None)
    (r2/'netlist.xml').write_bytes(ET.tostring(make_root(fps={'U2': 'Package_TO_SOT_SMD:SOT-23-5'}), encoding='utf-8'))
    assert usbc.evaluate(f2, r2, {})['passed'] is False
    sc2, det2 = usbc.score(f2, r2, {})
    assert sc2 < 100 and item(det2, 'Value 与封装')['got'] < 8, (sc2, item(det2, 'Value 与封装'))

    # PCB layout gates: outline, front/inside, spacing, flow, J1 edge/pads, U2 distance.
    def pcb_case(name, **kw):
        f, rev = write_fixture(tmp/f'pcb-{name}', pcb_kwargs=kw)
        ev = usbc.evaluate(f, rev, {})
        sc_, det_ = usbc.score(f, rev, {})
        return ev, sc_, det_

    ev, sc_, det_ = pcb_case('outline', board=(100, 80, 160, 118))
    assert ev['passed'] is False and item(det_, '板框保留')['got'] == 0 and sc_ == 96, (ev, sc_)
    ev, sc_, det_ = pcb_case('outline-offset', board=(102, 80, 157, 115))
    assert ev['passed'] is False and item(det_, '板框保留')['got'] == 0
    ev, sc_, det_ = pcb_case('offboard', pos={'D1': (90.0, 106.0)})
    assert ev['passed'] is False and item(det_, '正面与板内')['got'] == 0
    ev, sc_, det_ = pcb_case('backside', layers={'U1': 'B.Cu'})
    assert ev['passed'] is False and item(det_, '正面与板内')['got'] == 0
    ev, sc_, det_ = pcb_case('spacing', pos={'D1': (143.0, 99.5)})
    assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0
    ev, sc_, det_ = pcb_case('xflow', pos={'U1': (110.0, 97.5)})
    assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0
    ev, sc_, det_ = pcb_case('j1-origin', pos={'J1': (104.0, 97.5)})
    assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0
    ev, sc_, det_ = pcb_case('j1-pads', j1_a1_dx=-6.0)
    assert ev['passed'] is False and item(det_, '正面与板内')['got'] == 4 and item(det_, '布局流向与间距')['got'] == 0
    ev, sc_, det_ = pcb_case('u2-far', pos={'U2': (122.0, 97.5), 'U1': (129.0, 97.5)})
    assert ev['passed'] is False and item(det_, '布局流向与间距')['got'] == 0

    # Routing thresholds: count, min width, power width, zero tracks.
    ev, sc_, det_ = pcb_case('17-segments', segs=DEFAULT_SEGS[:17])
    assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96, (ev, sc_)
    segs = list(DEFAULT_SEGS); segs[-1] = ('CC1', 0.2)
    ev, sc_, det_ = pcb_case('thin-track', segs=segs)
    assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96, (ev, sc_)
    for pnet in ('VBUS_RAW', '+5V', 'GND'):
        segs = list(DEFAULT_SEGS); segs[-1] = (pnet, 0.4)
        ev, sc_, det_ = pcb_case('power-thin-' + pnet.replace('+', 'p'), segs=segs)
        assert item(det_, '走线与线宽')['got'] == 0 and sc_ == 96, (pnet, ev, sc_)
    ev, sc_, det_ = pcb_case('no-tracks', segs=[])
    assert ev['passed'] is False and item(det_, '走线与线宽')['got'] == 0
    assert item(det_, '全部布通')['got'] == 0 and item(det_, 'DRC 无错误且布通')['got'] == 0
    assert sc_ == 88, sc_

    # Silkscreen thresholds: count and '+' sign.
    for label, silk in [('few-silk', False), ('no-plus', 'no_plus')]:
        ev, sc_, det_ = pcb_case('silk-' + label, silk=silk)
        assert item(det_, '丝印标识')['got'] == 0 and sc_ == 96, (label, ev, sc_)

    # Missing/unparseable/stale artifacts never earn verification or circuit points.
    folder, review = write_fixture(tmp/'stale')
    (folder/'UsbSink.kicad_sch').unlink()
    (folder/'UsbSink.kicad_pcb').write_text(make_pcb_text(segs=[]), encoding='utf-8')
    forged = {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': 9, 'footprints': 11}
    ev = usbc.evaluate(folder, review, dict(forged))
    assert ev['passed'] is False, ev
    sc_, det_ = usbc.score(folder, review, dict(forged))
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0, det_
    assert item(det_, '走线与线宽')['got'] == 0 and item(det_, '全部布通')['got'] == 0

    folder, review = write_fixture(tmp/'no-sch')
    (folder/'UsbSink.kicad_sch').unlink()
    assert usbc.evaluate(folder, review, {})['passed'] is False
    sc_, det_ = usbc.score(folder, review, {})
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0

    folder, review = write_fixture(tmp/'broken-sch')
    (folder/'UsbSink.kicad_sch').write_text('(kicad_sch broken', encoding='utf-8')
    assert usbc.evaluate(folder, review, {})['passed'] is False
    assert group_sum(usbc.score(folder, review, {})[1], '验证') == 0

    folder, review = write_fixture(tmp/'missing-symbol')
    (folder/'UsbSink.kicad_sch').write_text(drop_symbol(make_sch_text(), 'R1'), encoding='utf-8')
    parsed = judge._sch_info(judge.sexp((folder/'UsbSink.kicad_sch').read_text('utf-8')))
    assert 'R1' not in parsed['syms'] and len(parsed['syms']) == 10
    assert usbc.evaluate(folder, review, {})['passed'] is False
    assert group_sum(usbc.score(folder, review, {})[1], '验证') == 0

    folder, review = write_fixture(tmp/'no-netlist')
    (review/'netlist.xml').unlink()
    assert usbc.evaluate(folder, review, {})['passed'] is False
    sc_, det_ = usbc.score(folder, review, {})
    assert group_sum(det_, '电路连接') == 0 and group_sum(det_, '验证') == 0

    for fname, target in [('erc.json', 'ERC 无错误'), ('drc.json', 'DRC 无错误且布通')]:
        folder, review = write_fixture(tmp/('no-' + fname))
        (review/fname).unlink()
        forged = {'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': 9, 'footprints': 11}
        assert usbc.evaluate(folder, review, dict(forged))['passed'] is False
        sc_, det_ = usbc.score(folder, review, dict(forged))
        assert item(det_, target)['got'] == 0 and sc_ < 100, (fname, sc_, item(det_, target))

    folder, review = write_fixture(tmp/'no-pcb')
    (folder/'UsbSink.kicad_pcb').unlink()
    assert usbc.evaluate(folder, review, {})['passed'] is False
    sc_, det_ = usbc.score(folder, review, {})
    assert group_sum(det_, 'PCB') == 0, det_

    # Blank Starter scores zero (17 items) despite forged state.
    sc0, det0 = usbc.score(ROOT/'task'/'usb-c-sink'/'Starter', tmp/'no-such-review',
                           {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0,
                            'nets': 9, 'footprints': 11, 'parts': 11})
    assert sc0 == 0 and len(det0) == 17 and all(i['got'] == 0 for i in det0), (sc0, det0)
    assert usbc.evaluate(ROOT/'task'/'usb-c-sink'/'Starter', tmp/'no-such-review', {})['passed'] is False

# Preview wrapper forwards project='UsbSink' by default.
with patch.object(judge_usbc, '_preview', lambda cli, folder, review, kind, project=None: project):
    assert usbc.preview('cli', 'folder', 'review', 'pcb') == 'UsbSink'
    assert usbc.preview('cli', 'folder', 'review', 'sch', project='Other') == 'Other'

# 6. Real kicad-cli on a temp copy of Starter: netlist/ERC/DRC export and judge must not crash.
if arena.CLI and Path(arena.CLI).is_file():
    import shutil
    with tempfile.TemporaryDirectory() as rtmp:
        rtmp = Path(rtmp)
        folder, review = rtmp/'work', rtmp/'review'
        shutil.copytree(ROOT/'task'/'usb-c-sink'/'Starter', folder)
        review.mkdir()
        nl = usbc.netlist(arena.CLI, folder, review, project='UsbSink')
        assert nl['parts'] == 0 and not nl['wiring'] and not nl['bom'], nl
        assert (review/'netlist.xml').is_file()
        rstate = {}
        usbc.audit(arena.CLI, folder, review, rstate, project='UsbSink')
        assert rstate['parts'] == 0 and rstate['passed'] is False, rstate
        assert all(k in rstate for k in ('erc', 'drc', 'open', 'parity', 'footprints')), rstate
        assert (review/'erc.json').is_file() and (review/'drc.json').is_file()
        sc_real, det_real = usbc.score(folder, review, rstate, project='UsbSink')
        assert sc_real == 0 and len(det_real) == 17 and all(i['got'] == 0 for i in det_real), (sc_real, det_real)
    print('real kicad-cli Starter audit ok')
else:
    print('kicad-cli unavailable; skipped real Starter export')

print('PASS')
