"""Offline synthetic tests for V2-03 batch 2: V2 six-part score trial, hard gates, evidence and caps."""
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
    for ref, val in judge.VALUES.items():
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
    for ref in judge.REFS20:
        x, y = SCH_POS[ref]
        fp = fp_override.get(ref, fp_for(ref)) if fp_override else fp_for(ref)
        sch.append(f'''(symbol (lib_id "Device:T") (at {x} {y} 0)
 (property "Reference" "{ref}" (at {x} {y - 2} 0))
 (property "Value" "{judge.VALUES[ref]}" (at {x} {y + 2} 0))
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
        '(gr_text "+5V" (at 102 82) (layer "F.SilkS"))',
    ]
    pos = {'U1': (110, 100), 'U2': (140, 100), 'J1': (103.5, 90), 'C3': (122, 100), 'C4': (152, 100)}
    for i in range(1, 6):
        pos[f'D{i}'] = (100 + 10 * i - 1.27 + (led_shift if i == 1 else 0), 85)
    others = [r for r in judge.REFS20 if r not in pos]
    for j, ref in enumerate(others):
        pos[ref] = (105 + (j % 6) * 8, 112 + (j // 6) * 4)

    for ref in judge.REFS20:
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
            f'(property "Value" "{judge.VALUES[ref]}" (at 0 2 0) (layer "F.Fab")) '
            + ' '.join(pad_xml) + ')'
        )
    for i in range(25):
        lines.append(
            f'(segment (start 101 {81 + i * 0.2}) (end 105 {81 + i * 0.2}) (width 0.3) '
            f'(layer "F.Cu") (net "NET_TRK") (uuid "seg-base-{i}"))'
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


with tempfile.TemporaryDirectory() as td:
    # 1. Qualified sample reaches 100 and passes hard gates; caller state self-report never alters it.
    f1, r1 = make_case(td, 'full')
    res1 = judge_v2.score_v2(f1, r1, {})
    assert judge_v2.GROUP_MAX == {
        '电路功能': 30, '元件与封装': 10, '原理图可读性': 15,
        'PCB 布局': 15, 'PCB 布线': 15, '工程验证': 15,
    }, judge_v2.GROUP_MAX
    assert sum(judge_v2.GROUP_MAX.values()) == 100
    assert len({i['name'] for i in res1['score_detail']}) == len(res1['score_detail'])
    assert sum(i['max'] for i in res1['score_detail']) == 100
    assert {i['group'] for i in res1['score_detail']} == set(judge_v2.GROUP_MAX)
    assert res1['score'] == 100 and res1['raw_score'] == 100 and res1['score_caps'] == [], (res1['score'], res1['score_detail'])
    assert res1['passed'] is True and res1['passed_reasons'] == [] and res1['audit_status'] == 'complete'
    assert res1['evidence_complete'] is True and res1['rule_status'] == 'ok'
    assert round(sum(it['got'] for it in res1['score_detail']), 1) == res1['raw_score']
    res1b = judge_v2.score_v2(f1, r1, {'nets': 0, 'erc': 99, 'drc': 99, 'open': 9, 'parity': 9, 'mode': 'standard'})
    assert res1b['score'] == 100 and res1b['passed'] is True and res1b['score_caps'] == []

    # 2. Blank Starter with clean all-zero reports must score 0 (no free points from reports).
    fb_dir = Path(td) / 'blank'
    fb, rb = fb_dir / 'A', fb_dir / 'A-review'
    fb.mkdir(parents=True); rb.mkdir(parents=True)
    for ext in ('sch', 'pcb', 'pro'):
        shutil.copyfile(ROOT / 'task' / 'Starter' / f'Chase.kicad_{ext}', fb / f'Chase.kicad_{ext}')
    write_netlist(rb, [])
    write_reports(rb)
    res_blank = judge_v2.score_v2(fb, rb, {'nets': 17, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0})
    assert res_blank['score'] == 0 and res_blank['raw_score'] == 0, res_blank
    assert all(it['got'] == 0 for it in res_blank['score_detail'])
    assert res_blank['passed'] is False and res_blank['audit_status'] == 'complete'

    # No PCB source with a clean DRC report: no PCB points, incomplete evidence, never passed.
    f_np, r_np = make_case(td, 'no_pcb')
    (f_np / 'Chase.kicad_pcb').unlink()
    res_np = judge_v2.score_v2(f_np, r_np, {'drc': 0, 'open': 0})
    assert group_got(res_np, 'PCB 布局') == 0 and group_got(res_np, 'PCB 布线') == 0
    assert item_by_name(res_np, '丝印与极性')['got'] == 0
    assert item_by_name(res_np, '图板一致')['got'] == 0
    assert res_np['passed'] is False and res_np['audit_status'] == 'failed' and res_np['evidence_complete'] is False

    # 3. Wrong reset (B-style): proven core failure -> cap 59; cap 49 not applied; reason points to U2.1/U2.15.
    fb_res, rb_res = make_case(td, 'bad_reset')
    groups_b = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    groups_b[1] = groups_b[1] + ' U2.15'
    groups_b.append('U2.1')
    write_netlist(rb_res, groups_b)
    res_b = judge_v2.score_v2(fb_res, rb_res, {})
    assert 59 in cap_limits(res_b) and 49 not in cap_limits(res_b), res_b['score_caps']
    assert res_b['applied_cap'] == 59 and res_b['score'] == min(res_b['raw_score'], 59) and res_b['score'] < res_b['raw_score']
    assert res_b['passed'] is False and res_b['audit_status'] == 'complete'
    rf = next(r for r in res_b['functional_checks'] if r['rule'] == 'reset_feedback')
    assert rf['status'] == 'fail' and 'U2.1' in rf['actual'] and 'U2.15' in rf['actual']
    assert any('复位' in s or '核心功能' in s or '连接' in s for s in res_b['passed_reasons'])

    # Multi-cap minimum: wrong reset (59) plus crossing (79) -> applied cap is 59 only, never stacked.
    seg_extra = [
        seg_xml('cr-a', 100, 100, 120, 100, 'NET_A'),
        seg_xml('cr-b', 110, 90, 110, 110, 'NET_B'),
    ]
    fc, rc = make_case(td, 'multi_cap_59_79', extra_segments=seg_extra)
    groups_b2 = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    groups_b2[1] += ' U2.15'; groups_b2.append('U2.1')
    write_netlist(rc, groups_b2)
    write_reports(rc, drc_v=[drc_item('tracks_crossing', (110, 100), ['cr-a', 'cr-b'])])
    res_mc = judge_v2.score_v2(fc, rc, {})
    assert cap_limits(res_mc) == [59, 79], res_mc['score_caps']
    assert res_mc['applied_cap'] == 59 and res_mc['score'] == min(res_mc['raw_score'], 59)

    # 4. Warnings only: no point deduction, no caps, hard gates unchanged.
    fw, rw = make_case(td, 'warn_only')
    write_reports(
        rw,
        erc_v=[{'type': 'single_global_label', 'severity': 'warning', 'description': 'w'}],
        drc_v=[
            drc_item('silk_overlap', (105, 85), ['pad-J1-1'], severity='warning'),
            drc_item('copper_outside_board', (160, 118), ['seg-base-0'], severity='warning'),
            drc_item('track_dangling', (101, 82), ['seg-base-1'], severity='warning'),
        ],
    )
    res_w = judge_v2.score_v2(fw, rw, {'drc': 3})
    assert res_w['score'] == 100 and res_w['score_caps'] == [] and res_w['passed'] is True, res_w

    # 5a. DRC shorting_items resolved via UUID -> PCB nets (+5V pad vs GND pad), descriptions carry no rail names.
    f_ps, r_ps = make_case(td, 'power_short_drc')
    write_reports(r_ps, drc_v=[drc_item('shorting_items', (103.5, 90), ['pad-J1-1', 'pad-J1-2'], desc='itemA vs itemB')])
    res_ps = judge_v2.score_v2(f_ps, r_ps, {})
    assert 49 in cap_limits(res_ps) and res_ps['applied_cap'] == 49 and res_ps['score'] <= 49, res_ps['score_caps']
    assert item_by_name(res_ps, '无异网交叉及短路')['got'] == 0
    assert item_by_name(res_ps, 'DRC 其余检查')['got'] == 4

    # 5b. Same-layer tracks_crossing of +5V and GND segments proven by position -> 49; cross-layer -> not 49.
    f_tc, r_tc = make_case(td, 'power_cross_same_layer', extra_segments=[
        seg_xml('ps-s1', 100, 105, 120, 105, '+5V'),
        seg_xml('ps-s2', 110, 95, 110, 115, 'GND'),
    ])
    write_reports(r_tc, drc_v=[drc_item('tracks_crossing', (110, 105), ['ps-s1', 'ps-s2'])])
    res_tc = judge_v2.score_v2(f_tc, r_tc, {})
    assert 49 in cap_limits(res_tc), res_tc['score_caps']

    f_xl, r_xl = make_case(td, 'power_cross_diff_layer', extra_segments=[
        seg_xml('ps-x1', 100, 105, 120, 105, '+5V', layer='F.Cu'),
        seg_xml('ps-x2', 110, 95, 110, 115, 'GND', layer='B.Cu'),
    ])
    write_reports(r_xl, drc_v=[drc_item('tracks_crossing', (110, 105), ['ps-x1', 'ps-x2'])])
    res_xl = judge_v2.score_v2(f_xl, r_xl, {})
    assert 49 not in cap_limits(res_xl) and 79 in cap_limits(res_xl), res_xl['score_caps']

    # 5c. Non-power short -> 79 (not 49); fake UUIDs with rail names in text -> never 49.
    f_ns, r_ns = make_case(td, 'non_power_short', extra_segments=[
        seg_xml('ns-1', 130, 95, 135, 95, 'SIG_A'),
        seg_xml('ns-2', 132, 93, 132, 97, 'SIG_B'),
    ])
    write_reports(r_ns, drc_v=[drc_item('shorting_items', (132, 95), ['ns-1', 'ns-2'], desc='+5V and GND claimed')])
    res_ns = judge_v2.score_v2(f_ns, r_ns, {})
    assert 49 not in cap_limits(res_ns) and 79 in cap_limits(res_ns), res_ns['score_caps']

    f_fake, r_fake = make_case(td, 'fake_short_uuid')
    write_reports(r_fake, drc_v=[drc_item('shorting_items', (120, 100), ['missing-1', 'missing-2'], desc='+5V GND')])
    res_fake = judge_v2.score_v2(f_fake, r_fake, {})
    assert 49 not in cap_limits(res_fake), res_fake['score_caps']

    # 5d. Netlist-only tie without PCB physical conflict -> cap 59 (core failure) only, never cap 49.
    f_np2, r_np2 = make_case(td, 'netlist_ps_short')
    raw_groups = list(BASE_GROUPS)
    raw_groups[0] = raw_groups[0].replace('J1.1', '').strip()
    raw_groups[1] = raw_groups[1] + ' J1.1'
    write_netlist(r_np2, raw_groups)
    res_np2 = judge_v2.score_v2(f_np2, r_np2, {})
    assert 49 not in cap_limits(res_np2) and 59 in cap_limits(res_np2) and res_np2['applied_cap'] == 59, res_np2['score_caps']
    assert res_np2['score'] == min(res_np2['raw_score'], 59)

    # Reverse missing netlist / pin conflict: PCB DRC power short alone cannot trigger 49 either.
    f_onlypcb, r_onlypcb = make_case(td, 'only_pcb_short_no_net')
    write_reports(r_onlypcb, drc_v=[drc_item('shorting_items', (103.5, 90), ['pad-J1-1', 'pad-J1-2'])])
    (r_onlypcb / 'netlist.xml').unlink()
    res_op = judge_v2.score_v2(f_onlypcb, r_onlypcb, {})
    assert 49 not in cap_limits(res_op) and 79 in cap_limits(res_op) and res_op['passed'] is False, res_op['score_caps']

    f_pinconf, r_pinconf = make_case(td, 'pin_conflict_ps_drc')
    write_reports(r_pinconf, drc_v=[drc_item('shorting_items', (103.5, 90), ['pad-J1-1', 'pad-J1-2'])])
    pc_root = ET.parse(r_pinconf / 'netlist.xml').getroot()
    pc_nets = pc_root.findall('nets/net')
    ET.SubElement(pc_nets[1], 'node', ref='J1', pin='1')  # J1.1 ambiguous between net 0 and GND net 1
    ET.SubElement(pc_nets[1], 'node', ref='U1', pin='8')  # U1.8 also conflicting
    (r_pinconf / 'netlist.xml').write_bytes(ET.tostring(pc_root, encoding='utf-8'))
    res_pc = judge_v2.score_v2(f_pinconf, r_pinconf, {})
    assert 49 not in cap_limits(res_pc), res_pc['score_caps']

    # Same-net resolved objects (both +5V, or both GND) never prove a power-ground short -> no 49.
    f_same, r_same = make_case(td, 'same_net_short')
    write_reports(r_same, drc_v=[drc_item('shorting_items', (113.6, 100), ['pad-J1-1', 'pad-U1-8'])])
    res_same = judge_v2.score_v2(f_same, r_same, {})
    assert 49 not in cap_limits(res_same) and 79 in cap_limits(res_same), res_same['score_caps']

    # Missing UUIDs in DRC items (no associated PCB objects) never prove 49 even with rail descriptions.
    f_nouuid, r_nouuid = make_case(td, 'no_uuid_items')
    no_uuid_v = {
        'type': 'shorting_items', 'severity': 'error', 'description': '+5V short GND',
        'pos': {'x': 103.5, 'y': 90}, 'layer': 'F.Cu',
        'items': [{'description': '+5V pad'}, {'description': 'GND pad'}],
    }
    write_reports(r_nouuid, drc_v=[no_uuid_v])
    res_nu = judge_v2.score_v2(f_nouuid, r_nouuid, {})
    assert 49 not in cap_limits(res_nu), res_nu['score_caps']

    # Two segment objects on different layers reported as shorting_items -> physical contact not proven -> no 49.
    f_sl, r_sl = make_case(td, 'short_diff_layer', extra_segments=[
        seg_xml('sl-a', 100, 105, 120, 105, '+5V', layer='F.Cu'),
        seg_xml('sl-b', 110, 95, 110, 115, 'GND', layer='B.Cu'),
    ])
    write_reports(r_sl, drc_v=[drc_item('shorting_items', (110, 105), ['sl-a', 'sl-b'])])
    res_sl = judge_v2.score_v2(f_sl, r_sl, {})
    assert 49 not in cap_limits(res_sl), res_sl['score_caps']

    # 6. Missing/corrupt evidence keeps verifiable subitems, marks audit incomplete, never caps on unknown.
    f_md, r_md = make_case(td, 'missing_drc')
    (r_md / 'drc.json').unlink()
    res_md = judge_v2.score_v2(f_md, r_md, {'drc': 0, 'open': 0})
    assert res_md['audit_status'] == 'failed' and res_md['evidence_complete'] is False and res_md['passed'] is False
    assert group_got(res_md, '元件与封装') == 10 and group_got(res_md, '原理图可读性') == 15
    assert group_got(res_md, '电路功能') > 0 and group_got(res_md, 'PCB 布局') > 0
    assert 79 not in cap_limits(res_md) and 49 not in cap_limits(res_md)

    f_badnet, r_badnet = make_case(td, 'bad_netlist')
    (r_badnet / 'netlist.xml').write_text('<broken', encoding='utf-8')
    res_bn = judge_v2.score_v2(f_badnet, r_badnet, {'nets': 17, 'wiring': True})
    assert group_got(res_bn, '电路功能') == 0 and res_bn['audit_status'] == 'failed' and res_bn['passed'] is False
    assert 59 not in cap_limits(res_bn) and 49 not in cap_limits(res_bn)

    f_stale, r_stale = make_case(td, 'stale_netlist_no_sch')
    (f_stale / 'Chase.kicad_sch').unlink()
    res_stale = judge_v2.score_v2(f_stale, r_stale, {'nets': 17})
    assert group_got(res_stale, '电路功能') == 0 and res_stale['passed'] is False and res_stale['audit_status'] == 'failed'

    f_berc, r_berc = make_case(td, 'bad_erc')
    (r_berc / 'erc.json').write_text('{not-json', encoding='utf-8')
    res_berc = judge_v2.score_v2(f_berc, r_berc, {'erc': 0})
    assert item_by_name(res_berc, 'ERC')['got'] == 0 and res_berc['audit_status'] == 'failed'

    # 7. Duplicate conflict records never stack point penalties or duplicate cap entries.
    f_dup, r_dup = make_case(td, 'dup_cross', extra_segments=[
        seg_xml('dc-a', 100, 100, 120, 100, 'NET_A'),
        seg_xml('dc-b', 110, 90, 110, 110, 'NET_B'),
    ])
    one_cross = drc_item('tracks_crossing', (110, 100), ['dc-a', 'dc-b'])
    write_reports(r_dup, drc_v=[one_cross for _ in range(5)])
    res_dup = judge_v2.score_v2(f_dup, r_dup, {})
    assert cap_limits(res_dup) == [79] and len(res_dup['score_caps']) == 1
    assert item_by_name(res_dup, '无异网交叉及短路')['got'] == 0
    assert item_by_name(res_dup, 'DRC 其余检查')['got'] == 4
    assert res_dup['score'] == min(res_dup['raw_score'], 79)

    f_dps, r_dps = make_case(td, 'dup_ps')
    one_ps = drc_item('shorting_items', (103.5, 90), ['pad-J1-1', 'pad-J1-2'])
    write_reports(r_dps, drc_v=[one_ps for _ in range(4)])
    res_dps = judge_v2.score_v2(f_dps, r_dps, {})
    assert cap_limits(res_dps)[0] == 49
    c49 = next(c for c in res_dps['score_caps'] if c['limit'] == 49)
    assert len(c49['evidence']) == 1, c49

    # 8. Rule degradation, added exemptions, unconfirmed saved fill-ins, report ignored checks.
    f_rd, r_rd = make_case(td, 'rule_excl')
    pro = json.loads((f_rd / 'Chase.kicad_pro').read_text('utf-8'))
    pro['board']['design_settings']['drc_exclusions'] = ['shorting_items|123|456|u1|u2']
    (f_rd / 'Chase.kicad_pro').write_text(json.dumps(pro), encoding='utf-8')
    res_rd = judge_v2.score_v2(f_rd, r_rd, {})
    assert res_rd['rule_status'] == 'degraded' and res_rd['passed'] is False

    custom_starter = Path(td) / 'custom_starter'
    custom_starter.mkdir()
    (custom_starter / 'Chase.kicad_pro').write_text(json.dumps({
        'board': {'design_settings': {
            'drc_exclusions': [], 'rules': {'min_track_width': 0.25},
            'rule_severities': {'clearance': 'error'},
        }},
    }), encoding='utf-8')
    f_rd2, r_rd2 = make_case(td, 'rule_lowered')
    (f_rd2 / 'Chase.kicad_pro').write_text(json.dumps({
        'board': {'design_settings': {
            'drc_exclusions': [], 'rules': {'min_track_width': 0.1},
            'rule_severities': {'clearance': 'warning'},
        }},
    }), encoding='utf-8')
    res_rd2 = judge_v2.score_v2(f_rd2, r_rd2, {}, starter_dir=custom_starter)
    assert res_rd2['rule_status'] == 'degraded' and res_rd2['passed'] is False
    assert any('min_track_width' in s for s in res_rd2['rule_check']['issues'])
    assert any('clearance' in s for s in res_rd2['rule_check']['issues'])

    # Reference metadata and normal KiCad one-time save expansion -> ok (defaults from KiCad 11.0, not human relaxation).
    ref_doc = judge_v2.load_rule_reference()
    assert ref_doc['kicad_series'] == '11.0' and ref_doc['task_id'] == 'led-chaser'
    assert ref_doc['source'] and len(ref_doc['rules']) == 19 and len(ref_doc['rule_severities']) == 75
    assert ref_doc['rule_severities']['tracks_crossing'] == 'error'

    def write_saved_pro(folder, rules_map=None, sev_map=None, exclusions=None):
        base_pro = json.loads(Path(ROOT / 'task' / 'Starter' / 'Chase.kicad_pro').read_text('utf-8'))
        ds = base_pro['board']['design_settings']
        ds['rules'] = dict(ref_doc['rules'] if rules_map is None else rules_map)
        ds['rule_severities'] = dict(ref_doc['rule_severities'] if sev_map is None else sev_map)
        ds['drc_exclusions'] = list(exclusions or [])
        (folder / 'Chase.kicad_pro').write_text(json.dumps(base_pro), encoding='utf-8')

    f_save, r_save = make_case(td, 'normal_save_ok')
    write_saved_pro(f_save)
    res_save = judge_v2.score_v2(f_save, r_save, {})
    assert res_save['rule_status'] == 'ok' and res_save['score'] == 100 and res_save['passed'] is True, res_save['rule_check']

    # Lowering tracks_crossing from error to warning/ignore is a confirmed downgrade.
    for target_sev in ('warning', 'ignore'):
        sev_bad = dict(ref_doc['rule_severities'], tracks_crossing=target_sev)
        f_tc_down, r_tc_down = make_case(td, f'tc_down_{target_sev}')
        write_saved_pro(f_tc_down, sev_map=sev_bad)
        res_td = judge_v2.score_v2(f_tc_down, r_tc_down, {})
        assert res_td['rule_status'] == 'degraded' and res_td['passed'] is False, res_td['rule_check']
        assert any('tracks_crossing' in s for s in res_td['rule_check']['issues'])

    # Lowering min_track_width below default degrades; raising it is stricter and allowed.
    f_mw_down, r_mw_down = make_case(td, 'mw_down')
    write_saved_pro(f_mw_down, rules_map=dict(ref_doc['rules'], min_track_width=0.1))
    assert judge_v2.score_v2(f_mw_down, r_mw_down, {})['rule_status'] == 'degraded'
    f_mw_up, r_mw_up = make_case(td, 'mw_up')
    write_saved_pro(f_mw_up, rules_map=dict(ref_doc['rules'], min_track_width=0.25))
    res_mw_up = judge_v2.score_v2(f_mw_up, r_mw_up, {})
    assert res_mw_up['rule_status'] == 'ok' and res_mw_up['passed'] is True

    # Normal-save file with added DRC exclusion -> degraded exemption.
    f_excl_s, r_excl_s = make_case(td, 'excl_saved')
    write_saved_pro(f_excl_s, exclusions=['clearance|100|200|u1|u2'])
    res_exs = judge_v2.score_v2(f_excl_s, r_excl_s, {})
    assert res_exs['rule_status'] == 'degraded' and res_exs['passed'] is False

    # Partial settings matching reference defaults stay ok.
    f_part_ok, r_part_ok = make_case(td, 'partial_default_ok')
    (f_part_ok / 'Chase.kicad_pro').write_text(json.dumps({
        'board': {'design_settings': {
            'drc_exclusions': [], 'rules': {'min_track_width': 0.2},
            'rule_severities': {'clearance': 'error'},
        }},
    }), encoding='utf-8')
    assert judge_v2.score_v2(f_part_ok, r_part_ok, {})['rule_status'] == 'ok'

    # Explicit starter settings take priority over reference defaults (both relaxed allowance and stricter floor).
    prio_starter = Path(td) / 'prio_starter'
    prio_starter.mkdir()
    (prio_starter / 'Chase.kicad_pro').write_text(json.dumps({
        'board': {'design_settings': {
            'drc_exclusions': [], 'rules': {'min_track_width': 0.3},
            'rule_severities': {'clearance': 'warning'},
        }},
    }), encoding='utf-8')
    f_pr1, r_pr1 = make_case(td, 'prio_match')
    write_saved_pro(f_pr1, rules_map=dict(ref_doc['rules'], min_track_width=0.3),
                    sev_map=dict(ref_doc['rule_severities'], clearance='warning'))
    assert judge_v2.score_v2(f_pr1, r_pr1, {}, starter_dir=prio_starter)['rule_status'] == 'ok'
    f_pr2, r_pr2 = make_case(td, 'prio_above_ref_below_starter')
    write_saved_pro(f_pr2, rules_map=dict(ref_doc['rules'], min_track_width=0.25))
    res_pr2 = judge_v2.score_v2(f_pr2, r_pr2, {}, starter_dir=prio_starter)
    assert res_pr2['rule_status'] == 'degraded' and any('min_track_width' in s for s in res_pr2['rule_check']['issues'])

    # Unseen settings (not in explicit starter nor reference) stay conservatively unknown, never pass.
    f_unseen, r_unseen = make_case(td, 'unseen_sev')
    write_saved_pro(f_unseen, sev_map=dict(ref_doc['rule_severities'], unseen_future_check_xyz='warning'))
    res_unseen = judge_v2.score_v2(f_unseen, r_unseen, {})
    assert res_unseen['rule_status'] == 'unknown' and res_unseen['rule_check']['issues'] == [], res_unseen['rule_check']
    assert res_unseen['rule_check']['unconfirmed'] and res_unseen['passed'] is False and res_unseen['audit_status'] == 'complete'

    f_unseen2, r_unseen2 = make_case(td, 'unseen_rule')
    write_saved_pro(f_unseen2, rules_map=dict(ref_doc['rules'], unseen_param_xyz=1))
    assert judge_v2.score_v2(f_unseen2, r_unseen2, {})['rule_status'] == 'unknown'

    # Reference is strictly for KiCad 11.0; mismatched series reference is ignored -> unknown conservative.
    ref_v12 = dict(ref_doc, kicad_series='12.0')
    ref_v12_path = Path(td) / 'ref_v12.json'
    ref_v12_path.write_text(json.dumps(ref_v12, ensure_ascii=False), encoding='utf-8')
    f_ver, r_ver = make_case(td, 'version_guard')
    write_saved_pro(f_ver)
    res_ver = judge_v2.score_v2(f_ver, r_ver, {}, reference_path=ref_v12_path)
    assert res_ver['rule_status'] == 'unknown' and res_ver['passed'] is False, res_ver['rule_check']

    starter_rev = Path(td) / 'starter-review'
    starter_rev.mkdir()
    (starter_rev / 'drc.json').write_text(json.dumps({
        'ignored_checks': [{'key': 'missing_courtyard'}],
        'included_severities': ['error', 'warning'],
    }), encoding='utf-8')
    (starter_rev / 'erc.json').write_text(json.dumps({
        'ignored_checks': [], 'included_severities': ['error', 'warning'],
    }), encoding='utf-8')
    f_ig, r_ig = make_case(td, 'extra_ignored')
    drc_doc = json.loads((r_ig / 'drc.json').read_text('utf-8'))
    drc_doc['ignored_checks'] = [{'key': 'missing_courtyard'}, {'key': 'clearance'}]
    (r_ig / 'drc.json').write_text(json.dumps(drc_doc), encoding='utf-8')
    res_ig = judge_v2.score_v2(f_ig, r_ig, {}, starter_review=starter_rev)
    assert res_ig['rule_status'] == 'degraded' and res_ig['passed'] is False, res_ig['rule_check']

    f_inc, r_inc = make_case(td, 'missing_error_sev')
    write_reports(r_inc, drc_extra={'included_severities': ['warning']})
    res_inc = judge_v2.score_v2(f_inc, r_inc, {})
    assert res_inc['rule_status'] == 'degraded' and res_inc['passed'] is False

    # 9. Geometry gate and footprint spec gate cannot be replaced by score.
    f_led, r_led = make_case(td, 'led_moved', led_shift=1.0)
    res_led = judge_v2.score_v2(f_led, r_led, {})
    assert res_led['passed'] is False and item_by_name(res_led, 'LED 位置')['got'] == 0
    assert any('LED' in s for s in res_led['passed_reasons'])

    f_fp, r_fp = make_case(td, 'fp_wrong')
    write_netlist(r_fp, override={'R1': 'Resistor_SMD:R_0603_1608Metric'})
    write_sch(f_fp, fp_override={'R1': 'Resistor_SMD:R_0603_1608Metric'})
    res_fp = judge_v2.score_v2(f_fp, r_fp, {})
    assert group_got(res_fp, '元件与封装') == 9.5 and res_fp['score'] == 99.5
    assert res_fp['passed'] is False and any('封装' in s for s in res_fp['passed_reasons'])

    f_box, r_box = make_case(td, 'box_moved', edge_override=(100, 80, 165, 118))
    res_box = judge_v2.score_v2(f_box, r_box, {})
    assert item_by_name(res_box, '板框与排针')['got'] == 0 and res_box['passed'] is False

    # track_width DRC type belongs to routing width item, never deducted again in DRC remaining checks.
    f_tw, r_tw = make_case(td, 'track_width_owner')
    write_reports(r_tw, drc_v=[drc_item('track_width', (103, 81), ['seg-base-0'])])
    res_tw = judge_v2.score_v2(f_tw, r_tw, {})
    assert item_by_name(res_tw, '线宽')['got'] == 0
    assert item_by_name(res_tw, 'DRC 其余检查')['got'] == 4
    assert item_by_name(res_tw, '无异网交叉及短路')['got'] == 5

    # Net class Default clearance lowered below reference -> degraded; unseen extra net class -> unknown.
    def write_pro_with_netcls(folder, classes, extra_assign=None):
        doc = json.loads(Path(ROOT / 'task' / 'Starter' / 'Chase.kicad_pro').read_text('utf-8'))
        ds = doc['board']['design_settings']
        ds['rules'] = dict(ref_doc['rules'])
        ds['rule_severities'] = dict(ref_doc['rule_severities'])
        doc['net_settings']['classes'] = classes
        if extra_assign is not None:
            doc['net_settings']['netclass_assignments'] = extra_assign
        (folder / 'Chase.kicad_pro').write_text(json.dumps(doc), encoding='utf-8')

    ref_cls = dict(ref_doc['default_net_class'])
    f_nc_ok, r_nc_ok = make_case(td, 'netcls_ok')
    write_pro_with_netcls(f_nc_ok, [dict(ref_cls)])
    assert judge_v2.score_v2(f_nc_ok, r_nc_ok, {})['rule_status'] == 'ok'

    f_nc_low, r_nc_low = make_case(td, 'netcls_low')
    low_cls = dict(ref_cls, clearance=0.05)
    write_pro_with_netcls(f_nc_low, [low_cls])
    res_ncl = judge_v2.score_v2(f_nc_low, r_nc_low, {})
    assert res_ncl['rule_status'] == 'degraded' and res_ncl['passed'] is False

    f_nc_extra, r_nc_extra = make_case(td, 'netcls_extra')
    write_pro_with_netcls(f_nc_extra, [dict(ref_cls), dict(ref_cls, name='Custom', clearance=0.02)])
    res_nce = judge_v2.score_v2(f_nc_extra, r_nc_extra, {})
    assert res_nce['rule_status'] == 'unknown' and res_nce['passed'] is False

    # Contradictory netlist (J1.1 listed in both VCC and GND nets) must never trigger cap 49 or cap 59.
    f_amb, r_amb = make_case(td, 'ambig_j11')
    net_root_doc = ET.parse(r_amb / 'netlist.xml').getroot()
    net_els = net_root_doc.findall('nets/net')
    ET.SubElement(net_els[1], 'node', ref='J1', pin='1')  # J1.1 already in net 0 and now also appended to GND net 1
    (r_amb / 'netlist.xml').write_bytes(ET.tostring(net_root_doc, encoding='utf-8'))
    res_amb = judge_v2.score_v2(f_amb, r_amb, {})
    assert res_amb['core_status'] == 'unknown' and res_amb['cycle']['status'] == 'unknown'
    assert 49 not in cap_limits(res_amb) and 59 not in cap_limits(res_amb), res_amb['score_caps']
    assert res_amb['passed'] is False

    # 10. Reset fault + power-ground crossing -> 49; removing only that crossing evidence -> 59.
    f_rm, r_rm = make_case(td, 'b_plus_power_cross', extra_segments=[
        seg_xml('pc-g', 100, 105, 120, 105, '+5V'),
        seg_xml('pc-h', 110, 95, 110, 115, 'GND'),
    ])
    rm_groups = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    rm_groups[1] += ' U2.15'; rm_groups.append('U2.1')
    write_netlist(r_rm, rm_groups)
    pc_cross_v = drc_item('tracks_crossing', (110, 105), ['pc-g', 'pc-h'])
    write_reports(r_rm, drc_v=[pc_cross_v])
    res_both = judge_v2.score_v2(f_rm, r_rm, {})
    assert 49 in cap_limits(res_both) and 59 in cap_limits(res_both) and res_both['applied_cap'] == 49, res_both['score_caps']
    write_reports(r_rm, drc_v=[])
    res_only59 = judge_v2.score_v2(f_rm, r_rm, {})
    assert 49 not in cap_limits(res_only59) and res_only59['applied_cap'] == 59
    assert res_only59['score'] == min(res_only59['raw_score'], 59)

    # 11. CLI old-score reference uses saved nets/erc/drc/open/parity with mode=legacy, not empty counts.
    import subprocess
    cli_run = Path(td) / 'cli_round'
    for side, drc_n, nets_n in (('A', 3, 17), ('B', 19, 15)):
        shutil.copytree(f1, cli_run / side)
        shutil.copytree(r1, cli_run / f'{side}-review')
    saved_lanes = [
        dict(model='mA', status='已交卷', nets=17, erc=0, drc=3, open=0, parity=0, score=96),
        dict(model='mB', status='已交卷', nets=15, erc=0, drc=19, open=0, parity=0, score=88),
    ]
    (cli_run / 'results.json').write_text(json.dumps(saved_lanes), encoding='utf-8')
    proc = subprocess.run(
        [sys.executable, '-B', str(ROOT / 'src' / 'judge_v2.py'), str(cli_run)],
        cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8', check=True,
    )
    cli_out = json.loads(proc.stdout)
    for i, side in enumerate('AB'):
        exp_v1 = judge.score(cli_run / side, cli_run / f'{side}-review',
                             dict(saved_lanes[i], mode='legacy'))[0]
        empty_v1 = judge.score(cli_run / side, cli_run / f'{side}-review', {'mode': 'legacy'})[0]
        assert exp_v1 != empty_v1
        assert cli_out[i]['v1_legacy_score'] == exp_v1, (side, cli_out[i]['v1_legacy_score'], exp_v1)

print('PASS')
