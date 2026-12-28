"""Offline V2 tests for shared KiCad helpers and the five-light V2 judge."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import judge
import judge_v2
from _v2_fixtures import (BASE_GROUPS, drc_item, item_by_name, make_case, seg_xml, write_netlist,
                          write_pcb, write_reports, write_sch)


def make_root(groups):
    root = judge.ET.Element('export')
    comps = judge.ET.SubElement(root, 'components')
    for ref, value in judge_v2.CHASER_VALUES.items():
        c = judge.ET.SubElement(comps, 'comp', ref=ref)
        judge.ET.SubElement(c, 'value').text = value
        judge.ET.SubElement(c, 'footprint').text = (
            'Package_DIP:DIP-8_W7.62mm' if ref == 'U1' else
            'Package_DIP:DIP-16_W7.62mm' if ref == 'U2' else
            'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm' if ref in ('C1', 'C5') else
            'LED_THT:LED_D3.0mm' if ref.startswith('D') else
            'Resistor_SMD:R_0805_2012Metric' if ref.startswith('R') or ref in ('C2', 'C3', 'C4') else
            'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical')
    nets = judge.ET.SubElement(root, 'nets')
    for group in groups:
        net = judge.ET.SubElement(nets, 'net')
        for tok in group.split():
            ref, pin = tok.split('.')
            judge.ET.SubElement(net, 'node', ref=ref, pin=pin)
    return root


empty = make_root([])
assert not judge_v2.JUDGE_CHASER.check(empty)['wiring']
root = make_root(BASE_GROUPS)
nc = judge_v2.JUDGE_CHASER.check(root)
assert nc['wiring'] and nc['bom'] and nc['nets'] == 17

# Nonpolar R/C2/C3/C4 pin swaps pass; polarized C1/D1/J1 swaps fail.
import xml.etree.ElementTree as ET
for ref, allowed in (('C3', True), ('R4', True), ('C2', True), ('D2', False), ('C1', False), ('J1', False)):
    dup = ET.fromstring(ET.tostring(root))
    for node in dup.findall(f".//node[@ref='{ref}']"):
        node.set('pin', str(3 - int(node.get('pin'))))
    assert judge_v2.JUDGE_CHASER.check(dup)['wiring'] is allowed, ref

# Shared parser/report helpers remain available and strict.
parsed = judge.parse_drc_report({'coordinate_units': 'mm', 'violations': [], 'unconnected_items': [], 'schematic_parity': []})
assert parsed['zero_issues'] and parsed['counts']['total'] == 0
try:
    judge.parse_drc_report({'violations': []})
    raise AssertionError('malformed DRC accepted')
except ValueError:
    pass
assert judge.sexp('(kicad_sch (version 20261130))')[0] == 'kicad_sch'
vp = judge.preview_view('pcb', type('R', (), {'x0': 0, 'y0': 0, 'x1': 100, 'y1': 80})(), 5.0, 0, 0, 800, 640,
                        edge=(100, 80, 160, 118))
assert vp['board'] == [100.0, 80.0, 160.0, 118.0] and vp['focus'][2] > 0

with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    f1, r1 = make_case(base, 'golden')
    st = {'task_id': 'led-chaser', 'task_version': 1, 'score_version': 3, 'mode': 'standard'}
    res = judge_v2.score_v2(f1, r1, st)
    assert res['score'] == 100 and res['raw_score'] == 100 and res['passed'] is True
    assert res['audit_status'] == 'complete' and set(res['groups']) == set(judge_v2.GROUP_MAX)
    assert len(res['functional_checks']) == 11 and res['cycle']['status'] == 'pass'

    # Real netlist/audit exports report target matched nets (not NC-inclusive total), wiring/bom and stay JSON-safe.
    net_bytes = (r1 / 'netlist.xml').read_bytes()

    def fake_run(cli, folder, out, *args):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        if 'netlist' in args:
            Path(out).write_bytes(net_bytes)
        elif 'erc' in args:
            Path(out).write_text(json.dumps({'sheets': [{'violations': []}]}), encoding='utf-8')
        elif 'drc' in args:
            Path(out).write_text(json.dumps({'violations': [], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')
        return None

    state = {}
    with patch.object(judge, 'run', side_effect=fake_run):
        nret = judge.netlist('cli', f1, r1)
        assert nret['nets'] == 17 and nret['wiring'] and nret['bom'], nret
        judge.audit('cli', f1, r1, state)
    assert state['nets'] == 17 and state['wiring'] and state['bom'] and state['parts'] == 20
    json.dumps(state)

    # Crossing reduces routing points and triggers 79 cap; warnings do not.
    fc, rc = make_case(base, 'cross', extra_segments=[
        seg_xml('x1', 100, 100, 120, 100, 'A'), seg_xml('x2', 110, 90, 110, 110, 'B')])
    write_reports(rc, drc_v=[drc_item('tracks_crossing', (110, 100), ['x1', 'x2'])])
    rc_res = judge_v2.score_v2(fc, rc, {})
    assert item_by_name(rc_res, '无异网交叉及短路')['got'] == 0
    assert 79 in [c['limit'] for c in rc_res['score_caps']] and rc_res['passed'] is False
    write_reports(rc, drc_v=[drc_item('tracks_crossing', (110, 100), ['x1', 'x2'], severity='warning')])
    assert judge_v2.score_v2(fc, rc, {})['passed'] is True

    for name, kwargs, item in (('width', dict(), '线宽'), ('led_shift', {'led_shift': 1.0}, 'LED 位置')):
        f, r = make_case(base, name, **kwargs)
        if name == 'width':
            txt = (f / 'Chase.kicad_pcb').read_text('utf-8').replace('(width 0.3)', '(width 0.2)')
            (f / 'Chase.kicad_pcb').write_text(txt, encoding='utf-8')
        rr = judge_v2.score_v2(f, r, {})
        assert item_by_name(rr, item)['got'] == 0 and rr['passed'] is False

    # Missing DRC keeps verifiable schematic/component points but fails audit and PCB routing credit.
    f_np, r_np = make_case(base, 'missing_drc')
    (r_np / 'drc.json').unlink()
    rr_np = judge_v2.score_v2(f_np, r_np, {'drc': 0, 'open': 0})
    assert rr_np['audit_status'] == 'failed' and not rr_np['passed'] and not rr_np['evidence_complete']
    assert sum(i['got'] for i in rr_np['score_detail'] if i['group'] == 'PCB 布线') < 15
    assert sum(i['got'] for i in rr_np['score_detail'] if i['group'] == '元件与封装') == 10

    # Blank Starter with consistent empty netlist and clean reports is complete, 0 and failed hard gate.
    blank = base / 'blank'
    fb, rb = blank / 'A', blank / 'A-review'
    fb.mkdir(parents=True)
    rb.mkdir()
    for ext in ('pro', 'sch', 'pcb'):
        shutil.copyfile(ROOT / 'task' / 'Starter' / f'Chase.kicad_{ext}', fb / f'Chase.kicad_{ext}')
    write_netlist(rb, [])
    write_reports(rb)
    rb_res = judge_v2.score_v2(fb, rb, {})
    assert rb_res['score'] == 0 and not rb_res['passed'] and rb_res['audit_status'] == 'complete', rb_res['passed_reasons']
    assert all(i['got'] == 0 for i in rb_res['score_detail'])

print('PASS')
