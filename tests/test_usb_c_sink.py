"""Offline V3-T T1 tests for usb-c-sink: registry, Starter, netlist rules, layout/routing/silk gates and stale evidence."""
import json, re, shutil, sys, tempfile, threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_v2, tasks

ET = judge.ET
GROUP_MAX = judge_v2.GROUP_MAX

# 1. Registry: exact params and dedicated V2 judge object.
assert tasks.DEFAULT_TASK_ID == 'led-chaser' and len(tasks.REGISTRY) == 7, len(tasks.REGISTRY)
t = tasks.get_task('usb-c-sink')
assert t is not None
assert (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == ('UsbSink', '困难', 'L4', 4500, 11, 9)
assert t['version'] == 1 and t['task_version'] == 1 and t['score_version'] == 3
assert t['judge_key'] == 'usb_c_sink_v2' and 'usb_c_sink_v1' not in tasks.JUDGES
usbc = tasks.JUDGES['usb_c_sink_v2']
assert t['judge'] is usbc and usbc is judge_v2.JUDGE_USB_C_SINK and usbc.score_version == 3
assert usbc is not judge_v2.JUDGE_TIMER_LED and usbc is not judge_v2.JUDGE_RELAY_DRIVER
for fn in ('preview', 'netlist', 'audit', 'score'):
    assert callable(getattr(usbc, fn)), fn
assert usbc.spec['project'] == 'UsbSink'
assert t['source']['meta'] == 'usb-c-sink/task.json'
assert t['source']['brief'] == 'usb-c-sink/brief.txt' and t['source']['starter'] == 'usb-c-sink/Starter'
assert arena.lane_judge({'task_id': 'usb-c-sink', 'task_version': 1, 'score_version': 3}) is usbc
assert arena.lane_judge({'task_id': 'usb-c-sink', 'task_version': 1, 'score_version': 1}) is None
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
              '走线效率与回流', '12', '100', '5049', '5151', '990', '1010', 'usb_c_sink_v2', 'V3 评分口径', '30'):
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
        lines += ['(gr_text "+5V" (at 104 92) (layer "F.SilkS"))',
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
    shutil.copyfile(ROOT/'task'/'usb-c-sink'/'Starter'/'UsbSink.kicad_pro', folder/'UsbSink.kicad_pro')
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

# 5. Real V2 score path: six groups, equivalence topologies, hard gates, caps and evidence failures.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    folder, review = write_fixture(tmp/'full')
    state = {}
    got = usbc.evaluate(folder, review, state)
    assert got is state and state['passed'] is True and state['wiring'] and state['bom'], state
    sc, det = usbc.score(folder, review, state)
    assert sc == 100 and sum(i['max'] for i in det) == 100, (sc, det)
    assert len({i['name'] for i in det}) == len(det)
    assert {g: round(sum(i['max'] for i in det if i['group'] == g), 4) for g in GROUP_MAX} == GROUP_MAX
    assert state['audit_status'] == 'complete' and state['rule_status'] == 'ok'
    assert not any(r['rule'] == 'five_step_cycle' for r in state['functional_checks'])
    json.dumps(state, allow_nan=False)

    for label, groups in [('nonpolar', nonpolar_swapped(full_groups())),
                          ('esd', esd_swapped(full_groups())),
                          ('both', nonpolar_swapped(esd_swapped(full_groups()))),
                          ('sbu-nc', full_groups() + [['J1.A8'], ['J1.B8']])]:
        f2, r2 = write_fixture(tmp/f'pos-{label}', netlist_groups=groups)
        assert usbc.score(f2, r2, {})[0] == 100, label
        assert usbc.evaluate(f2, r2, {})['passed'] is True, label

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
        sc2, det2 = usbc.score(f2, r2, {})
        assert usbc.evaluate(f2, r2, {})['passed'] is False and sc2 < 100, (label, sc2)

    def add_tracks(f, lines):
        p = f/'UsbSink.kicad_pcb'
        txt = p.read_text(encoding='utf-8').rstrip()
        assert txt.endswith(')')
        p.write_text(txt[:-1] + '\n' + '\n'.join(lines) + '\n)', encoding='utf-8')

    def write_drc(r, *, drc_v=(), open_v=(), parity_v=()):
        (r/'drc.json').write_text(json.dumps({
            'coordinate_units': 'mm', 'included_severities': ['error', 'warning', 'exclusion'],
            'ignored_checks': [], 'violations': list(drc_v), 'unconnected_items': list(open_v),
            'schematic_parity': list(parity_v)}), encoding='utf-8')

    def ditem(kind, x, y, uuids, severity='error'):
        return {'type': kind, 'severity': severity, 'description': kind,
                'pos': {'x': x, 'y': y}, 'layer': 'F.Cu',
                'items': [{'uuid': u, 'description': u} for u in uuids]}

    # 49 requires resolved physical power/ground objects; net names and nonpolar swaps do not spoof it.
    for label, groups in [('base', full_groups()), ('swapped', nonpolar_swapped(full_groups()))]:
        f2, r2 = write_fixture(tmp/f'ps-{label}', netlist_groups=groups)
        add_tracks(f2, ['(segment (start 100 90) (end 120 90) (width 0.3) (layer "F.Cu") (net "VBUS_RAW") (uuid "ps-a"))',
                        '(segment (start 110 80) (end 110 100) (width 0.3) (layer "F.Cu") (net "GND") (uuid "ps-b"))'])
        write_drc(r2, drc_v=[ditem('tracks_crossing', 110, 90, ['ps-a', 'ps-b'])])
        stp = {}
        scp, _ = usbc.score(f2, r2, stp)
        assert stp['applied_cap'] == 49 and scp <= 49 and not stp['passed'], (label, stp['score_caps'])
        write_drc(r2, drc_v=[ditem('shorting_items', 110, 90, ['missing-a', 'missing-b'])])
        stp2 = {}
        usbc.score(f2, r2, stp2)
        assert 49 not in [cap['limit'] for cap in stp2['score_caps']], stp2['score_caps']

    # Other-net crossing caps at 79, never 49.
    f_np, r_np = write_fixture(tmp/'np-cross')
    add_tracks(f_np, ['(segment (start 100 90) (end 120 90) (width 0.3) (layer "F.Cu") (net "CC1") (uuid "np-a"))',
                      '(segment (start 110 80) (end 110 100) (width 0.3) (layer "F.Cu") (net "LED_A") (uuid "np-b"))'])
    write_drc(r_np, drc_v=[ditem('tracks_crossing', 110, 90, ['np-a', 'np-b'])])
    stn = {}
    usbc.score(f_np, r_np, stn)
    assert 79 in [cap['limit'] for cap in stn['score_caps']] and 49 not in [cap['limit'] for cap in stn['score_caps']]

    # Core proven failure -> 59 cap.
    f_c, r_c = write_fixture(tmp/'core59', netlist_groups=add_node(full_groups(), 'J1.A8', 'J2.3'))
    stc = {}
    usbc.score(f_c, r_c, stc)
    assert stc['applied_cap'] == 59 and 49 not in [cap['limit'] for cap in stc['score_caps']], stc['score_caps']

    def pcb_case(name, **kw):
        f, rev = write_fixture(tmp/f'pcb-{name}', pcb_kwargs=kw)
        sc_, det_ = usbc.score(f, rev, {})
        return usbc.evaluate(f, rev, {}), sc_, det_

    for name, kw in [('outline', dict(board=(100, 80, 160, 118))),
                     ('offboard', dict(pos={'D1': (90.0, 106.0)})),
                     ('backside', dict(layers={'U1': 'B.Cu'})),
                     ('spacing', dict(pos={'D1': (143.0, 99.5)})),
                     ('xflow', dict(pos={'U1': (110.0, 97.5)})),
                     ('j1-origin', dict(pos={'J1': (104.0, 97.5)})),
                     ('j1-pads', dict(j1_a1_dx=-6.0)),
                     ('u2-far', dict(pos={'U2': (122.0, 97.5), 'U1': (129.0, 97.5)}))]:
        ev, sc_, det_ = pcb_case(name, **kw)
        assert ev['passed'] is False and group_sum(det_, 'PCB 布局') < 15, (name, sc_)

    assert item(pcb_case('17-segments', segs=DEFAULT_SEGS[:17])[2], '线宽')['got'] == 2
    for name, segs in [('thin-track', DEFAULT_SEGS[:-1] + [('CC1', 0.2)]),
                       ('power-thin-vbus', DEFAULT_SEGS[:-1] + [('VBUS_RAW', 0.4)]),
                       ('power-thin-5v', DEFAULT_SEGS[:-1] + [('+5V', 0.4)]),
                       ('power-thin-gnd', DEFAULT_SEGS[:-1] + [('GND', 0.4)])]:
        ev, sc_, det_ = pcb_case(name, segs=segs)
        assert item(det_, '线宽')['got'] == 0 and sc_ < 100 and ev['passed'] is True, (name, ev, sc_)
    ev, sc_, det_ = pcb_case('no-tracks', segs=[])
    assert not ev['passed'] and item(det_, '布通')['got'] == 0 and item(det_, '线宽')['got'] == 0

    for label, silk in [('few-silk', False), ('no-plus', 'no_plus')]:
        ev, sc_, det_ = pcb_case('silk-' + label, silk=silk)
        assert item(det_, '丝印与极性')['got'] == 0 and sc_ < 100 and ev['passed'] is True

    # Missing/unparseable/stale artifacts never earn circuit/verification credit or pass.
    folder, review = write_fixture(tmp/'no-netlist')
    (review/'netlist.xml').unlink()
    stx = {}
    sc_, det_ = usbc.score(folder, review, stx)
    assert group_sum(det_, '电路功能') == 0 and item(det_, 'ERC')['got'] == 0 and item(det_, '图板一致')['got'] == 0
    assert not stx['passed'] and stx['audit_status'] == 'failed'

    folder, review = write_fixture(tmp/'no-sch')
    (folder/'UsbSink.kicad_sch').unlink()
    stx = {}
    sc_, det_ = usbc.score(folder, review, stx)
    assert group_sum(det_, '电路功能') == 0 and item(det_, 'ERC')['got'] == 0 and stx['audit_status'] == 'failed'

    folder, review = write_fixture(tmp/'stale-sch-value')
    (folder/'UsbSink.kicad_sch').write_text(make_sch_text().replace('"USB-C"', '"OLD-USB-C"'), encoding='utf-8')
    stx = {}
    sc_, det_ = usbc.score(folder, review, stx)
    assert group_sum(det_, '电路功能') == 0 and not stx['passed'] and stx['audit_status'] == 'failed'

    for fname, item_name in [('erc.json', 'ERC'), ('drc.json', '图板一致')]:
        folder, review = write_fixture(tmp/('no-' + fname))
        (review/fname).unlink()
        stx = {}
        sc_, det_ = usbc.score(folder, review, stx)
        assert item(det_, item_name)['got'] == 0 and stx['audit_status'] == 'failed' and not stx['passed']
        assert 79 not in [cap['limit'] for cap in stx['score_caps']] if fname == 'drc.json' else True

    folder, review = write_fixture(tmp/'no-pcb')
    (folder/'UsbSink.kicad_pcb').unlink()
    sc_, det_ = usbc.score(folder, review, {})
    assert group_sum(det_, 'PCB 布局') == 0 and group_sum(det_, 'PCB 布线') == 0

    sc0, det0 = usbc.score(ROOT/'task'/'usb-c-sink'/'Starter', tmp/'no-such-review',
                           {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0})
    assert sc0 == 0 and all(i['got'] == 0 for i in det0), (sc0, det0)

with patch.object(judge, 'preview', return_value='ok') as pv:
    assert usbc.preview('cli', 'folder', 'review', 'pcb') == 'ok'
    assert pv.call_args.kwargs['project'] == 'UsbSink'
try:
    usbc.preview('cli', 'folder', 'review', 'sch', project='Other')
    raise AssertionError('mismatched project accepted')
except ValueError:
    pass

# 6. Real kicad-cli on a temp copy of Starter: netlist/ERC/DRC export and JSON-safe audit.
if arena.CLI and Path(arena.CLI).is_file():
    with tempfile.TemporaryDirectory() as rtmp:
        rtmp = Path(rtmp)
        folder, review = rtmp/'work', rtmp/'review'
        shutil.copytree(ROOT/'task'/'usb-c-sink'/'Starter', folder)
        review.mkdir()
        nl = usbc.netlist(arena.CLI, folder, review, project='UsbSink')
        assert nl['parts'] == 0 and not nl['wiring'] and not nl['bom'], nl
        json.dumps(nl)
        rstate = {}
        usbc.audit(arena.CLI, folder, review, rstate, project='UsbSink')
        json.dumps(rstate, allow_nan=False)
        assert rstate['parts'] == 0 and rstate['passed'] is False and rstate['audit_status'] == 'complete', rstate
        assert all(k in rstate for k in ('erc', 'drc', 'open', 'parity', 'footprints')), rstate
        sc_real, det_real = usbc.score(folder, review, rstate, project='UsbSink')
        assert sc_real == 0 and all(i['got'] == 0 for i in det_real), (sc_real, det_real)
    print('real kicad-cli Starter audit ok')
else:
    print('kicad-cli unavailable; skipped real Starter export')


# 7. Shared-fixture numeric net IDs and USB-C layout/routing/schematic negative cases.
from _v2_task_fixtures import make_task_case, write_task_sch, write_task_pcb

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    spec = judge_v2.USBC_SINK_SPEC

    def pad_net_name(ref, pin):
        f, _ = make_task_case(tmp, 'usb-c-sink', f'lookup-{ref}-{pin}')
        txt = (f/'UsbSink.kicad_pcb').read_text(encoding='utf-8')
        a = txt.index(f'(footprint "lib:{ref}"')
        start = txt.index(f'(pad "{pin}"', a)
        nxt = txt.find('(pad "', start + 5)
        end = nxt if nxt > 0 else len(txt)
        return re.search(r'\(net "([^"]+)"\)', txt[start:end]).group(1)

    for net_name in (pad_net_name('J1', 'A4'), pad_net_name('U1', '3'), pad_net_name('J1', 'A1')):
        f_n, r_n = make_task_case(tmp, 'usb-c-sink', 'power-' + net_name)
        p = f_n/'UsbSink.kicad_pcb'
        raw = p.read_text(encoding='utf-8')
        names = sorted(set(re.findall(r'\(net "([^"]+)"\)', raw)))
        mapping = {nm: str(i + 1) for i, nm in enumerate(names)}
        for nm, num in mapping.items():
            raw = raw.replace(f'(net "{nm}")', f'(net {num} "{nm}")')
        raw = '\n'.join(re.sub(r'\(net (\d+) "[^"]*"\)', r'(net \1)', ln)
                        if ln.startswith('(segment') else ln for ln in raw.splitlines())
        num = mapping[net_name]
        raw = raw.replace('(version 20261217)',
                          f'(version 20261217)\n(segment (start 101 86) (end 105 86) (width 0.49) (layer "F.Cu") (net {num}))', 1)
        p.write_text(raw, encoding='utf-8')
        assert item(usbc.score(f_n, r_n, {})[1], '线宽')['got'] == 0, net_name

    for label, pos in [('spacing', {'R1': (105.5, 106), 'R2': (108, 106)}),
                       ('flow', {'U2': (140, 97.5), 'U1': (114, 97.5)}),
                       ('u2-far', {'U2': (128, 97.5), 'U1': (138, 97.5)})]:
        f, r = make_task_case(tmp, 'usb-c-sink', 'usb-lay-' + label)
        write_task_pcb(f, spec, positions=pos)
        assert usbc.evaluate(f, r, {})['passed'] is False, label
    f_b, r_b = make_task_case(tmp, 'usb-c-sink', 'usb-board')
    p = f_b/'UsbSink.kicad_pcb'
    p.write_text(p.read_text(encoding='utf-8').replace('(start 100 80) (end 155 115)', '(start 100 80) (end 160 115)'), encoding='utf-8')
    assert usbc.evaluate(f_b, r_b, {})['passed'] is False

    f_c, r_c = make_task_case(tmp, 'usb-c-sink', 'usb-few')
    p = f_c/'UsbSink.kicad_pcb'
    lines = p.read_text(encoding='utf-8').splitlines()
    segs = [ln for ln in lines if ln.startswith('(segment')]
    p.write_text('\n'.join(ln for ln in lines if ln not in segs[:4]), encoding='utf-8')
    assert item(usbc.score(f_c, r_c, {})[1], '线宽')['got'] == 0

    f_w, r_w = make_task_case(tmp, 'usb-c-sink', 'usb-thin')
    p = f_w/'UsbSink.kicad_pcb'
    p.write_text(p.read_text(encoding='utf-8').replace('(width 0.5)', '(width 0.24)'), encoding='utf-8')
    assert item(usbc.score(f_w, r_w, {})[1], '线宽')['got'] == 0

    f_s, r_s = make_task_case(tmp, 'usb-c-sink', 'usb-sch-flow')
    write_task_sch(f_s, spec, positions={'U2': (145, 60), 'J2': (75, 60)})
    assert item(usbc.score(f_s, r_s, {})[1], '信号流向')['got'] == 0

    f_h, r_h = make_task_case(tmp, 'usb-c-sink', 'usb-sch-hide')
    sp = f_h/'UsbSink.kicad_sch'
    txt = re.sub(r'(\(property "Value" "[^"]+" \(at [0-9.]+ [0-9.]+ 0)\)\)', r'\1 (hide))',
                 sp.read_text(encoding='utf-8'), count=1)
    sp.write_text(txt, encoding='utf-8')
    assert item(usbc.score(f_h, r_h, {})[1], '标注清晰')['got'] == 0

print('usb restored V2 negatives PASS')
print('PASS')
