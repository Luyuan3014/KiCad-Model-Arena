"""Shared offline fixture builders for V2-03 tests (no test execution on import)."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

import judge
import judge_v2

ET = judge.ET

FP_SAMPLE = {
    'U1': 'Package_DIP:DIP-8_W7.62mm',
    'U2': 'Package_DIP:DIP-16_W7.62mm',
    'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'C1': 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm',
    'C5': 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm',
}


def fp_for(ref):
    if ref in FP_SAMPLE:
        return FP_SAMPLE[ref]
    if ref.startswith('D'):
        return 'LED_THT:LED_D3.0mm'
    return 'Resistor_SMD:R_0805_2012Metric'


BASE_GROUPS = [
    'J1.1 U1.4 U1.8 U2.16 R1.1 C3.1 C4.1 C5.1',
    'J1.2 U1.1 U2.8 U2.13 C1.2 C2.1 C3.2 C4.2 C5.2 D1.1 D2.1 D3.1 D4.1 D5.1',
    'R1.2 U1.7 R2.1',
    'R2.2 C1.1 U1.2 U1.6',
    'C2.2 U1.5',
    'U1.3 U2.14',
    'U2.1 U2.15',
    'U2.3 R3.1', 'R3.2 D1.2',
    'U2.2 R4.1', 'R4.2 D2.2',
    'U2.4 R5.1', 'R5.2 D3.2',
    'U2.7 R6.1', 'R6.2 D4.2',
    'U2.10 R7.1', 'R7.2 D5.2',
    'U2.5', 'U2.6', 'U2.9', 'U2.11', 'U2.12',
]

SCH_POS = {
    'U1': (60, 60), 'U2': (120, 60), 'J1': (25, 140), 'R1': (45, 100), 'R2': (45, 120),
    'C1': (35, 60), 'C2': (35, 80), 'C3': (90, 30), 'C4': (135, 30), 'C5': (55, 140),
}
for _i in range(1, 6):
    SCH_POS[f'R{_i + 2}'] = (165, 30 + 15 * _i)
    SCH_POS[f'D{_i}'] = (195, 30 + 15 * _i)


def write_netlist(review, groups=None, override=None):
    groups = list(BASE_GROUPS if groups is None else groups)
    exp = ET.Element('export')
    comps = ET.SubElement(exp, 'components')
    present_refs = {tok.split('.')[0] for group in groups for tok in group.split()}
    for ref, val in judge_v2.CHASER_VALUES.items():
        if ref not in present_refs:
            continue
        fp = override.get(ref, fp_for(ref)) if override else fp_for(ref)
        c = ET.SubElement(comps, 'comp', ref=ref)
        ET.SubElement(c, 'value').text = val
        ET.SubElement(c, 'footprint').text = fp
    nets = ET.SubElement(exp, 'nets')
    for i, group in enumerate(groups):
        net = ET.SubElement(nets, 'net', name=f'SyntheticNet{i}')
        for tok in group.split():
            ref, pin = tok.split('.')
            ET.SubElement(net, 'node', ref=ref, pin=pin)
    (review / 'netlist.xml').write_bytes(ET.tostring(exp, encoding='utf-8'))


def write_sch(folder, fp_override=None):
    sch = ['(kicad_sch (version 20261130) (paper "A4")']
    for ref in judge_v2.REFS20:
        x, y = SCH_POS[ref]
        fp = fp_override.get(ref, fp_for(ref)) if fp_override else fp_for(ref)
        sch.append(f'''(symbol (lib_id "Device:T") (at {x} {y} 0)
 (property "Reference" "{ref}" (at {x} {y - 2} 0))
 (property "Value" "{judge_v2.CHASER_VALUES[ref]}" (at {x} {y + 2} 0))
 (property "Footprint" "{fp}" (at {x} {y + 4} 0)))''')
    for i in range(35):
        sch.append(f'(wire (pts (xy 10 {10 + i}) (xy 30 {10 + i})))')
    for i in range(5):
        sch.append(f'(no_connect (at {210 + i} 150))')
    (folder / 'Chase.kicad_sch').write_text(' '.join(sch) + ')', encoding='utf-8')


def write_pcb(folder, led_shift=0.0, edge_override=None, extra_segments=None):
    x0, y0, x1, y1 = edge_override or (100, 80, 160, 118)
    lines = [
        '(kicad_pcb (version 20261217)',
        f'(gr_rect (start {x0} {y0}) (end {x1} {y1}) (layer "Edge.Cuts"))',
        '(gr_text "+5V" (at 102 87) (layer "F.SilkS"))',
    ]
    pos = {'U1': (110, 100), 'U2': (140, 100), 'J1': (103.5, 90), 'C3': (122, 100), 'C4': (152, 100)}
    for i in range(1, 6):
        pos[f'D{i}'] = (100 + 10 * i - 1.27 + (led_shift if i == 1 else 0), 85)
    others = [r for r in judge_v2.REFS20 if r not in pos]
    for j, ref in enumerate(others):
        pos[ref] = (105 + (j % 6) * 8, 112 + (j // 6) * 4)

    for ref in judge_v2.REFS20:
        fx, fy = pos[ref]
        if ref == 'U1':
            pads = [('8', 7.62, 0, '+5V'), ('1', 0, 0, 'GND'), ('3', 2.0, 0, 'NET_CLK')]
        elif ref == 'U2':
            pads = [('16', 7.62, 0, '+5V'), ('8', 0, 0, 'GND'), ('3', 1.0, 0, 'NET_Q0')]
        elif ref == 'J1':
            pads = [('1', 0, 0, '+5V'), ('2', 2.54, 0, 'GND')]
        elif ref in ('C3', 'C4'):
            pads = [('1', 0, 0, '+5V'), ('2', 1.9, 0, 'GND')]
        elif ref.startswith('D'):
            pads = [('1', 0, 0, 'GND'), ('2', 2.54, 0, f'NET_{ref}_A')]
        else:
            pads = [('1', 0, 0, f'NET_{ref}_1'), ('2', 2.0, 0, f'NET_{ref}_2')]
        pad_xml = []
        for pnum, px, py, net in pads:
            pad_xml.append(
                f'(pad "{pnum}" thru_hole circle (at {px} {py}) (size 1.5 1.5) (net "{net}") '
                f'(uuid "pad-{ref}-{pnum}"))'
            )
        lines.append(
            f'(footprint "lib:{ref}" (layer "F.Cu") (at {fx} {fy} 0) (uuid "fp-{ref}") '
            f'(property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS")) '
            f'(property "Value" "{judge_v2.CHASER_VALUES[ref]}" (at 0 2 0) (layer "F.Fab")) '
            + ' '.join(pad_xml) + ')'
        )
    for i in range(5):
        net = 'GND' if i % 2 else '+5V'
        lines.append(
            f'(segment (start 101 {81 + i * 0.2}) (end 105 {81 + i * 0.2}) (width 0.3) '
            f'(layer "F.Cu") (net "{net}") (uuid "seg-base-{i}"))'
        )
    for seg in (extra_segments or []):
        lines.append(seg)
    lines.append(')')
    (folder / 'Chase.kicad_pcb').write_text('\n'.join(lines), encoding='utf-8')


def write_reports(review, erc_v=None, drc_v=None, open_v=None, parity_v=None, erc_extra=None, drc_extra=None):
    erc = {
        'coordinate_units': 'mm', 'ignored_checks': [], 'included_severities': ['error', 'warning', 'exclusion'],
        'sheets': [{'path': 'Chase.kicad_sch', 'uuid_path': '/', 'violations': list(erc_v or [])}],
    }
    drc = {
        'coordinate_units': 'mm', 'ignored_checks': [], 'included_severities': ['error', 'warning', 'exclusion'],
        'violations': list(drc_v or []), 'unconnected_items': list(open_v or []),
        'schematic_parity': list(parity_v or []),
    }
    if erc_extra:
        erc.update(erc_extra)
    if drc_extra:
        drc.update(drc_extra)
    (review / 'erc.json').write_text(json.dumps(erc), encoding='utf-8')
    (review / 'drc.json').write_text(json.dumps(drc), encoding='utf-8')


def make_case(base, name='case', **pcb_kw):
    case_dir = Path(base) / name
    folder, review = case_dir / 'A', case_dir / 'A-review'
    folder.mkdir(parents=True)
    review.mkdir(parents=True)
    write_sch(folder)
    write_pcb(folder, **pcb_kw)
    shutil.copyfile(ROOT / 'task' / 'Starter' / 'Chase.kicad_pro', folder / 'Chase.kicad_pro')
    write_netlist(review)
    write_reports(review)
    return folder, review


def item_by_name(res, name):
    hits = [it for it in res['score_detail'] if it['name'] == name]
    assert len(hits) == 1, (name, hits)
    return hits[0]


def cap_limits(res):
    return sorted(c['limit'] for c in res['score_caps'])


def group_got(res, group):
    return sum(it['got'] for it in res['score_detail'] if it['group'] == group)


def seg_xml(sid, x1, y1, x2, y2, net, layer='F.Cu', width=0.3):
    return (f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {width}) '
            f'(layer "{layer}") (net "{net}") (uuid "{sid}"))')


def drc_item(kind, pos, items, severity='error', desc='violation'):
    return {
        'type': kind, 'severity': severity, 'description': desc,
        'pos': {'x': pos[0], 'y': pos[1]}, 'layer': 'F.Cu',
        'items': [{'uuid': u, 'description': f'raw-{i}'} for i, u in enumerate(items)],
    }
