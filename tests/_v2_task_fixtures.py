"""Synthetic, disk-backed golden fixtures for all seven V2 task judges."""
from collections import Counter
import json
from pathlib import Path
import shutil

import judge
import judge_v2
from _v2_fixtures import make_case as make_chaser_case


SCH_POS = {
    'led-indicator': {'J1': (40, 60), 'R1': (85, 60), 'D1': (130, 60)},
    'repair-led': {'J1': (40, 60), 'R1': (85, 60), 'D1': (130, 60)},
    'open-led': {'J1': (40, 60), 'R1': (85, 60), 'D1': (130, 60)},
    'timer-led': {'U1': (85, 60), 'J1': (40, 60), 'D1': (130, 60), 'R1': (40, 115), 'R2': (68, 115),
                  'R3': (96, 115), 'C1': (124, 115), 'C2': (152, 115), 'C3': (180, 115)},
    'usb-c-sink': {'J1': (40, 60), 'U2': (75, 60), 'U1': (110, 60), 'J2': (145, 60), 'R1': (40, 115),
                   'R2': (68, 115), 'F1': (96, 115), 'C1': (124, 115), 'C2': (152, 115),
                   'R3': (180, 115), 'D1': (208, 115)},
    'relay-driver': {'J1': (30, 80), 'J2': (30, 50), 'K1': (105, 65), 'Q1': (65, 65), 'J3': (140, 65),
                     'R1': (30, 110), 'R2': (50, 110), 'R3': (70, 110), 'C1': (90, 110),
                     'D1': (110, 110), 'D2': (130, 110)},
}
PCB_POS = {
    'led-indicator': {'J1': (108, 100), 'R1': (130, 100), 'D1': (152, 100)},
    'repair-led': {'J1': (108, 100), 'R1': (130, 100), 'D1': (152, 100)},
    'open-led': {'J1': (108, 100), 'R1': (130, 100), 'D1': (152, 100)},
    'timer-led': {'U1': (130, 100), 'J1': (108, 100), 'R1': (106, 90), 'R2': (122, 90), 'R3': (138, 90),
                  'C1': (106, 110), 'C2': (122, 110), 'C3': (138, 110), 'D1': (152, 100)},
    'usb-c-sink': {'J1': (105.5, 97.5), 'R1': (105.5, 106.0), 'R2': (112.0, 106.0), 'F1': (118.5, 106.0),
                   'U2': (114.0, 97.5), 'U1': (126.0, 97.5), 'C1': (125.0, 106.0), 'C2': (131.5, 106.0),
                   'R3': (138.0, 106.0), 'D1': (144.5, 106.0), 'J2': (145.0, 97.5)},
    'relay-driver': {'J1': (105.0, 88.0), 'J2': (105.0, 112.0), 'K1': (135.0, 104.0), 'Q1': (119.0, 102.0),
                     'R1': (112.0, 112.0), 'R2': (119.0, 114.0), 'R3': (119.0, 90.0), 'C1': (112.0, 92.0),
                     'D1': (134.0, 86.0), 'D2': (125.0, 88.0), 'J3': (154.0, 104.0)},
}


def sample_value(spec, ref):
    if spec['task_id'] == 'open-led' and ref == 'R1':
        return '1k'
    if spec['task_id'] == 'relay-driver' and ref == 'R1':
        return '1.5k'
    return spec['values'][ref]


def sample_fp(spec, ref):
    exact = spec.get('footprint_rules', {}).get(ref)
    if isinstance(exact, str):
        return exact
    if ref == 'U1':
        return 'Package_DIP:DIP-8_W7.62mm'
    if ref == 'U2':
        return 'Package_DIP:DIP-16_W7.62mm'
    if ref == 'J1':
        return 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical'
    if (ref == 'C1' and spec['task_id'] == 'timer-led') or (ref in ('C1', 'C5') and spec['task_id'] == 'led-chaser'):
        return 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm'
    if ref.startswith('D') and spec['task_id'] != 'usb-c-sink':
        return 'LED_THT:LED_D3.0mm'
    return 'Resistor_SMD:R_0805_2012Metric'


def physical_groups(spec, topo_index=0):
    used = Counter()
    out = []
    for group in spec['topology_groups'][topo_index]:
        pins = []
        for tok in group:
            if '.' in tok:
                pins.append(tok)
            else:
                idx = used[tok]
                used[tok] += 1
                pins.append(f"{tok}.{spec['pins_by_ref'][tok][idx]}")
        out.append(pins)
    return out


def write_task_netlist(review, spec, groups=None, value_overrides=None, fp_overrides=None, omit=None, extra=None,
                       empty=False):
    groups = physical_groups(spec) if groups is None else groups
    root = judge.ET.Element('export')
    comps = judge.ET.SubElement(root, 'components')
    for ref in spec['values']:
        if empty or ref == omit:
            continue
        c = judge.ET.SubElement(comps, 'comp', ref=ref)
        judge.ET.SubElement(c, 'value').text = (value_overrides or {}).get(ref, sample_value(spec, ref))
        judge.ET.SubElement(c, 'footprint').text = (fp_overrides or {}).get(ref, sample_fp(spec, ref))
    if extra:
        c = judge.ET.SubElement(comps, 'comp', ref=extra)
        judge.ET.SubElement(c, 'value').text = '1k'
        judge.ET.SubElement(c, 'footprint').text = sample_fp(spec, ref='R1')
    nets = judge.ET.SubElement(root, 'nets')
    for i, group in enumerate(groups):
        if not group:
            continue
        net = judge.ET.SubElement(nets, 'net', name=f'SYNTH_{i}')
        for pin in group:
            ref, num = pin.split('.', 1)
            judge.ET.SubElement(net, 'node', ref=ref, pin=num)
    (Path(review) / 'netlist.xml').write_bytes(judge.ET.tostring(root, encoding='utf-8'))


def write_task_sch(folder, spec, positions=None, value_overrides=None):
    pos_map = dict(SCH_POS[spec['task_id']])
    pos_map.update(positions or {})
    lines = ['(kicad_sch (version 20261130) (paper "A4")']
    for ref in spec['values']:
        x, y = pos_map[ref]
        lines.append(
            f'(symbol (lib_id "Device:T") (at {x} {y} 0) '
            f'(property "Reference" "{ref}" (at {x} {y - 2} 0)) '
            f'(property "Value" "{(value_overrides or {}).get(ref, sample_value(spec, ref))}" (at {x} {y + 2} 0)) '
            f'(property "Footprint" "{sample_fp(spec, ref)}" (at {x} {y + 4} 0)))')
    n = max(spec['min_wires'] + 1, 5)
    length = max(20, int(spec['min_wlen'] / n) + 5)
    for i in range(n):
        y = 145 + i * 2
        lines.append(f'(wire (pts (xy 5 {y}) (xy {5 + length} {y})))')
    lines.append(')')
    (Path(folder) / f"{spec['project']}.kicad_sch").write_text(' '.join(lines), encoding='utf-8')


def write_task_pcb(folder, spec, positions=None, widths=None, extra_lines=None):
    pos_map = dict(PCB_POS[spec['task_id']])
    pos_map.update(positions or {})
    bx, by, bw, bh, _tol = spec['board']
    lines = ['(kicad_pcb (version 20261217)',
             f'(gr_rect (start {bx} {by}) (end {bx + bw} {by + bh}) (layer "Edge.Cuts"))',
             '(gr_text "+5V" (at 101 81) (layer "F.SilkS"))']
    for i in range(max(0, spec['min_silk'] - 2)):
        lines.append(f'(gr_text "S{i}" (at {bx + 2 + i} {by + 2}) (layer "F.SilkS"))')
    groups = physical_groups(spec)
    pin_net = {}
    for gi, group in enumerate(groups):
        for pin in group:
            pin_net[pin] = f'NET{gi}'
    for ref in spec['values']:
        fx, fy = pos_map[ref]
        pads = []
        for pi, pin in enumerate(spec['pins_by_ref'][ref]):
            if spec['task_id'] == 'relay-driver' and ref == 'K1':
                dx, dy = {'1': (-8.0, 0.0), '3': (-8.0, -4.0), '4': (-8.0, 4.0),
                          '2': (6.0, -4.0), '5': (6.0, 4.0)}[pin]
            else:
                dx = -2.0 + (pi % 5) * 0.8
                dy = -1.5 + (pi // 5) * 0.8
            net = pin_net.get(f'{ref}.{pin}', '')
            pads.append(f'(pad "{pin}" thru_hole circle (at {dx:.3f} {dy:.3f}) (size 0.8 0.8) (net "{net}") (uuid "pad-{ref}-{pin}"))')
        lines.append(
            f'(footprint "lib:{ref}" (layer "F.Cu") (at {fx} {fy} 0) (uuid "fp-{ref}") '
            f'(property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS")) '
            f'(property "Value" "{sample_value(spec, ref)}" (at 0 3 0) (layer "F.Fab")) ' + ' '.join(pads) + ')')
    n = max(spec['min_tracks'] + 2, 4)
    # Place non-contact routing in a safe band away from relay contact copper.
    seg_net = 'NET2'
    for i in range(n):
        w = (widths[i] if isinstance(widths, (list, tuple)) and i < len(widths) else widths) if widths is not None else 0.3
        y = 83.0 + i * 0.35 if spec['task_id'] == 'relay-driver' else 83.0 + (i % 8) * 0.4
        x = 102.0 + (i // 8) * 0.6
        lines.append(f'(segment (start {x:.3f} {y:.3f}) (end {x + 1.5:.3f} {y:.3f}) (width {w}) (layer "F.Cu") (net "{seg_net}") (uuid "seg-{i}"))')
    for extra in (extra_lines or []):
        lines.append(extra)
    lines.append(')')
    (Path(folder) / f"{spec['project']}.kicad_pcb").write_text('\n'.join(lines), encoding='utf-8')


def write_task_reports(review, erc_v=(), drc_v=(), open_v=(), parity_v=()):
    common = dict(coordinate_units='mm', ignored_checks=[],
                  included_severities=['error', 'warning', 'exclusion'])
    erc = dict(common, sheets=[{'path': 'test.kicad_sch', 'violations': list(erc_v)}])
    drc = dict(common, violations=list(drc_v), unconnected_items=list(open_v), schematic_parity=list(parity_v))
    (Path(review) / 'erc.json').write_text(json.dumps(erc), encoding='utf-8')
    (Path(review) / 'drc.json').write_text(json.dumps(drc), encoding='utf-8')


def make_task_case(base, task_id, name=None):
    if task_id == 'led-chaser':
        return make_chaser_case(base, name or 'case')
    spec = judge_v2.TASK_SPECS[task_id]
    root = Path(base) / (name or task_id)
    folder, review = root / 'A', root / 'A-review'
    folder.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(spec['starter_dir'] / f"{spec['project']}.kicad_pro",
                    folder / f"{spec['project']}.kicad_pro")
    write_task_sch(folder, spec)
    write_task_pcb(folder, spec)
    write_task_netlist(review, spec)
    write_task_reports(review)
    return folder, review
