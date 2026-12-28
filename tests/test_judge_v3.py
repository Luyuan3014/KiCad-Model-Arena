"""Offline unified V3 tests across all seven registered tasks."""
import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import arena
import engineering
import judge
import judge_v2
import tasks
from _v2_task_fixtures import (make_task_case, physical_groups, write_task_netlist, write_task_reports)
from _v2_fixtures import write_netlist, write_reports


expected = {
    'led-chaser': ('Chase', '中等', 'L3', 2700, 20, 17, 'led_chaser_v2'),
    'led-indicator': ('Indicator', '入门', 'L1', 900, 3, 3, 'led_indicator_v2'),
    'timer-led': ('Timer', '简单', 'L2', 1500, 9, 7, 'timer_led_v2'),
    'repair-led': ('Indicator', '简单', 'L2', 900, 3, 3, 'repair_led_v2'),
    'open-led': ('Indicator', '简单', 'L2', 1200, 3, 3, 'open_led_v2'),
    'usb-c-sink': ('UsbSink', '困难', 'L4', 4500, 11, 9, 'usb_c_sink_v2'),
    'relay-driver': ('RelayDriver', '困难', 'L4', 4500, 11, 9, 'relay_driver_v2'),
}
assert set(tasks.REGISTRY) == set(expected)
assert set(tasks.JUDGES) == {v[6] for v in expected.values()} and not hasattr(arena, 'JUDGE_IMPL')
assert all('_v1' not in k for k in tasks.JUDGES)
for tid, (proj, diff, lv, lim, parts, nets, jkey) in expected.items():
    t = tasks.get_task(tid)
    assert t and (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == (proj, diff, lv, lim, parts, nets)
    assert t['version'] == 1 and t['task_version'] == 1 and t['score_version'] == 3 and t['judge_key'] == jkey
    j = t['judge']
    assert j is tasks.JUDGES[jkey] and j.score_version == 3 and j.task_id == tid and j.task_version == 1
    for bad_sv in (1, 0, 2, True, False, None, '2', [2]):
        assert arena.lane_judge({'task_id': tid, 'task_version': 1, 'score_version': bad_sv}) is None, (tid, bad_sv)
    for bad_tv in (0, 2, 999, True, '1'):
        assert arena.lane_judge({'task_id': tid, 'task_version': bad_tv, 'score_version': 3}) is None
    assert arena.lane_judge({'task_id': tid, 'task_version': 1, 'score_version': 3}) is j

    brief = tasks.read_brief(t).decode('utf-8')
    for bad in ('五大项', '电路连接 34', 'PCB 24', '验证 12', '_v1', 'judge_circuit', 'judge_usbc', 'judge_relay'):
        assert bad not in brief, (tid, bad)
    for token in ('passed', 'score_version=3', '30', '10', '15', '49', '59', '79'):
        assert token in brief, (tid, token)


def swap_tokens(groups, a, b):
    out = [list(g) for g in groups]
    found = [False, False]
    for g in out:
        for i, tok in enumerate(g):
            if tok == a:
                g[i], found[0] = b, True
            elif tok == b:
                g[i], found[1] = a, True
    assert found == [True, True], (a, b, found)
    return out


def nonpolar_flip(groups, nonpolar):
    out = []
    for g in groups:
        ng = []
        for tok in g:
            ref, pin = tok.split('.')
            if ref in nonpolar and pin in ('1', '2'):
                tok = f'{ref}.{3 - int(pin)}'
            ng.append(tok)
        out.append(ng)
    return out


with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    for tid, t in tasks.REGISTRY.items():
        spec = t['judge'].spec
        j = t['judge']
        f, r = make_task_case(base, tid, tid + '-golden')
        s = {'task_id': tid, 'task_version': 1, 'score_version': 3, 'mode': 'standard'}
        sc, det = j.score(f, r, s)
        assert sc == 100 and s['passed'] is True and s['audit_status'] == 'complete' and s['rule_status'] == 'ok', (tid, sc, s.get('passed_reasons'))
        assert round(sum(i['max'] for i in det), 6) == 100 and set(s['functional_checks'][0]) >= {
            'rule', 'name', 'expected', 'actual', 'status', 'ok', 'impact', 'core', 'bucket'}
        assert all(x['status'] in ('pass', 'fail', 'unknown') and x['ok'] == (x['status'] == 'pass') for x in s['functional_checks'])
        assert list(arena.groups_of(det)) == list(judge_v2.GROUP_MAX)
        assert {g: round(sum(i['max'] for i in det if i['group'] == g), 6)
                for g in judge_v2.GROUP_MAX} == judge_v2.GROUP_MAX
        assert {i['name']: i['max'] for i in det if i['name'] in (
            '装配定位与电源电容', '走线效率与回流', '丝印与极性', '导线与连接')} == {
            '装配定位与电源电容': 4, '走线效率与回流': 5, '丝印与极性': 3, '导线与连接': 3}
        if tid == 'led-chaser':
            assert len(s['functional_checks']) == 11 and s['cycle']['status'] == 'pass'
        else:
            assert not any(x['rule'] == 'five_step_cycle' for x in s['functional_checks'])
        json.dumps(s, allow_nan=False)

        for ti in range(len(spec['topology_groups'])):
            groups = physical_groups(spec, ti)
            write_task_netlist(r, spec, groups)
            assert j.score(f, r, {})[0] == 100 and j.evaluate(f, r, {})['passed'] is True, (tid, ti)
        flipped = nonpolar_flip(physical_groups(spec), spec['nonpolar'])
        write_task_netlist(r, spec, flipped)
        assert j.check(judge.ET.parse(r / 'netlist.xml').getroot())['wiring']
        assert j.score(f, r, {})[0] == 100 and j.evaluate(f, r, {})['passed'] is True, (tid, 'nonpolar')

        write_task_netlist(r, spec, physical_groups(spec))
        tree = judge.ET.parse(r / 'netlist.xml')
        comps = tree.find('components')
        comps.append(copy.deepcopy(comps[0]))
        tree.write(r / 'netlist.xml')
        s_dup = {}
        sc_dup, _ = j.score(f, r, s_dup)
        assert sc_dup < 100 and not s_dup['passed'] and s_dup['audit_status'] == 'failed', (tid, 'duplicate')
        write_task_netlist(r, spec, physical_groups(spec))
        sch_path = f / f"{spec['project']}.kicad_sch"
        original_sch = sch_path.read_text('utf-8')
        sch_path.write_text(original_sch.replace('(property "Value" "', '(property "Value" "STALE-', 1), encoding='utf-8')
        s_st = {}
        sc_st, det_st = j.score(f, r, s_st)
        assert sc_st < 100 and not s_st['passed'] and s_st['audit_status'] == 'failed', (tid, 'stale')
        assert sum(i['got'] for i in det_st if i['group'] == '电路功能') == 0
        sch_path.write_text(original_sch, encoding='utf-8')
        write_task_netlist(r, spec, physical_groups(spec))

        net_bytes = (r / 'netlist.xml').read_bytes()

        def fake_run(cli, folder, out, *args):
            if 'netlist' in args:
                Path(out).write_bytes(net_bytes)
            elif 'erc' in args:
                Path(out).write_text(json.dumps({'sheets': [{'violations': []}]}), encoding='utf-8')
            elif 'drc' in args:
                Path(out).write_text(json.dumps({'violations': [], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')

        st_audit = {'task_id': tid, 'task_version': 1, 'score_version': 3, 'status': '已交卷'}
        with patch.object(judge, 'run', side_effect=fake_run):
            j.audit('cli-no-dll', f, r, st_audit, project=spec['project'])
        json.dumps(st_audit, allow_nan=False)
        assert st_audit['nets'] == t['nets'] and st_audit['wiring'] and st_audit['bom'] and st_audit['passed'] is True, (tid, st_audit.get('nets'))
        assert st_audit['audit_status'] == 'complete' and 'topology' not in st_audit

    for tid in ('led-chaser', 'led-indicator', 'timer-led', 'usb-c-sink', 'relay-driver'):
        t = tasks.get_task(tid)
        spec = t['judge'].spec
        root = base / ('blank-' + tid)
        folder, review = root / 'A', root / 'A-review'
        folder.mkdir(parents=True)
        review.mkdir()
        for ext in ('pro', 'sch', 'pcb'):
            shutil.copyfile(spec['starter_dir'] / f"{spec['project']}.kicad_{ext}", folder / f"{spec['project']}.kicad_{ext}")
        if tid == 'led-chaser':
            write_netlist(review, [])
            write_reports(review)
            res = judge_v2.score_v2(folder, review, {})
        else:
            write_task_netlist(review, spec, [], empty=True)
            write_task_reports(review)
            res = t['judge']._score(folder, review, {}, project=spec['project'])
        assert res['score'] == 0 and res['passed'] is False and res['audit_status'] == 'complete', (tid, res['score'], res['passed_reasons'])

    polarity_faults = {
        'led-indicator': ('D1.1', 'D1.2'),
        'repair-led': ('D1.1', 'D1.2'),
        'timer-led': ('C1.1', 'C1.2'),
        'open-led': ('D1.1', 'D1.2'),
        'usb-c-sink': ('U1.2', 'U1.3'),
        'relay-driver': ('D1.1', 'D1.2'),
    }
    for tid, (pa, pb) in polarity_faults.items():
        t = tasks.get_task(tid)
        spec = t['judge'].spec
        f, r = make_task_case(base, tid, tid + '-pol-fail')
        groups = swap_tokens(physical_groups(spec), pa, pb)
        write_task_netlist(r, spec, groups)
        st = {}
        sc, _ = t['judge'].score(f, r, st)
        assert sc <= 59 and st['applied_cap'] == 59 and 49 not in [c['limit'] for c in st['score_caps']], (tid, sc, st['score_caps'])
        assert not st['passed'] and st['audit_status'] == 'complete'

# No task or reference names in the physical checks. Rotating the same footprint changes the verdict.
def receptacle(angle, name='Side_Receptacle'):
    pads = [f'(pad "{i}" smd rect (at {i} -4))' for i in (-2,-1,1,2)]
    pads += [f'(pad "S" thru_hole oval (at {x} {y}))' for x in (-4,4) for y in (-3,1)]
    return (f'(footprint "Connector:{name}" (layer "F.Cu") (transform (translate 5 15) (rotate {angle})) '
            f'(property "Reference" "X7") {" ".join(pads)})')


for angle, name, bad in [(0, 'Side_Receptacle', True), (-90, 'Side_Receptacle', False),
                         (90, 'Side_Receptacle', True), (0, 'Receptacle_Vertical', False)]:
    tree = judge.sexp('(kicad_pcb (gr_rect (start 0 0) (end 45 30) (layer "Edge.Cuts")) '
                      + receptacle(angle, name) + ')')
    pcb = judge._pcb_info(tree)
    assert bool(engineering.connector_conflicts(tree, pcb['fps'], pcb['edge'])) == bad

with tempfile.TemporaryDirectory() as td:
    for tid in ('led-indicator', 'timer-led'):
        j = tasks.get_task(tid)['judge']
        f, r = make_task_case(td, tid)
        p = f / (j.spec['project'] + '.kicad_pcb')
        raw = p.read_text(encoding='utf-8')
        # Keep the scored circuit and board size fixed while changing only the connector geometry.
        start = raw.index('(footprint "lib:J1"')
        end = raw.index('\n', start)
        for angle, ok in [(0, False), (-90, True)]:
            part = receptacle(angle).replace('X7', 'J1').replace('5 15', '105 100')
            p.write_text(raw[:start] + part + raw[end:], encoding='utf-8')
            result = j._score(f, r)
            assert result['passed'] is ok, result['passed_reasons']
            assert result['applied_cap'] == (None if ok else 79)
            assert any('侧插接口朝向' in msg for msg in result['passed_reasons']) != ok

fps = {'X7': dict(library='Connector:PinHeader', pads=[
    ('1', 3, 1, 'VIN'), ('2', 3, 4, 'REF'), ('3', 3, 7, 'CLK')])}
board = dict(fps=fps, edge=(0,0,20,20), marks=[('+VIN',(1,1)), ('REF',(1,4)), ('CLK',(1,7))])
assert engineering.silk(board, 'VIN')[0] == 3
board['marks'] = [('+VIN',(17,17))]*30
assert engineering.silk(board, 'VIN')[0] == 0
fps.update(U7=dict(pads=[('9',0,1,'VIN')]), C8=dict(pads=[('1',4,1,'VIN'),('2',4,2,'REF')]))
root = judge.ET.fromstring('<export><nets><net><node ref="U7" pin="9" pintype="power_in"/></net></nets></export>')
assert engineering.power_distances(fps, root, 'REF') == [('U7.9', 4)]
assert not engineering.power_distances(fps, root, 'OTHER')
root = judge.ET.fromstring('<export><nets><net><node ref="X7" pin="1" pinfunction="TX+_1"/>'
                           '<node ref="X7" pin="2" pinfunction="TX-_2"/></net></nets></export>')
assert engineering._pairs({'VIN','REF'}, fps, root) == [('VIN','REF')]


def quality(extra='', split=False):
    nets = ['CLK_P','CLK_N','REF']
    endpoints = {str(x): dict(pads=[(str(y),x,y,n) for y,n in enumerate(nets)]) for x in (0,10)}
    pieces = [(0,4), (4,10)] if split else [(0,10)]
    traces = ''.join(f'(segment (net "{n}") (start {a} {y}) (end {b} {y}))'
                     for y,n in enumerate(nets) for a,b in pieces)
    return engineering.routing(judge.sexp(f'(kicad_pcb {traces} {extra})'), endpoints, 'REF', judge_v2._node_net_name)[0]


assert quality() == quality(split=True) == 5
assert quality('(segment (net "REF") (start 0 2) (end 30 2))') < 5
assert quality('(segment (net "CLK_P") (start 0 0) (end 2 0))') < 5
assert quality('(via (net "CLK_N") (at 2 1))'*3) < 5
assert quality('(via (net "REF") (at 2 2))'*5) == 5
assert judge_v2._wire_quality(judge._sch_info(judge.sexp('(kicad_sch (wire (pts (xy 0 0) (xy 2 2))))')))[0] == 0
print('PASS')
