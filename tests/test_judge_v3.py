"""Offline V3-01C tests for led-indicator and timer-led netlists, scores, hard gates and stale evidence."""
import json, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import judge, judge_circuit, tasks
import arena

ET = judge.ET
GROUP_MAX = judge.GROUP_MAX
JUDGES = [('led-indicator', 'Indicator', judge_circuit.INDICATOR), ('timer-led', 'Timer', judge_circuit.TIMER)]

# 1. Registry: exact params, single judge registry.
assert tasks.DEFAULT_TASK_ID == 'led-chaser' and len(tasks.REGISTRY) == 7
expect_meta = {
    'led-chaser': ('Chase', '中等', 'L3', 2700, 20, 17, 'led_chaser_v2', 2),
    'led-indicator': ('Indicator', '入门', 'L1', 900, 3, 3, 'led_indicator_v1', 1),
    'timer-led': ('Timer', '简单', 'L2', 1500, 9, 7, 'timer_led_v1', 1),
    'repair-led': ('Indicator', '简单', 'L2', 900, 3, 3, 'led_indicator_v1', 1),
    'open-led': ('Indicator', '简单', 'L2', 1200, 3, 3, 'open_led_v1', 1),
    'usb-c-sink': ('UsbSink', '困难', 'L4', 4500, 11, 9, 'usb_c_sink_v1', 1),
    'relay-driver': ('RelayDriver', '困难', 'L4', 4500, 11, 9, 'relay_driver_v1', 1),
}
for tid, (proj, diff, lv, lim, parts, nets, jkey, sv) in expect_meta.items():
    t = tasks.get_task(tid)
    assert t and (t['project'], t['difficulty'], t['level'], t['limit'], t['parts'], t['nets']) == (proj, diff, lv, lim, parts, nets)
    assert t['version'] == 1 and t['score_version'] == sv and t['judge_key'] == jkey and t['judge_key'] in tasks.JUDGES
assert tasks.get_task('led-indicator')['judge'] is judge_circuit.INDICATOR
assert tasks.get_task('timer-led')['judge'] is judge_circuit.TIMER
assert tasks.JUDGES['led_chaser_v1'] is judge and tasks.get_task('led-chaser')['judge'] is tasks.JUDGES['led_chaser_v2']
assert arena.lane_judge({'task_id': 'led-chaser'}) is judge and arena.lane_judge({'task_id': 'led-chaser', 'score_version': 1}) is judge
assert not hasattr(tasks, 'JUDGE_IMPL')
assert not hasattr(arena, 'JUDGE_IMPL')
assert arena.lane_judge({'task_id': 'led-indicator', 'task_version': 1, 'score_version': 1}) is judge_circuit.INDICATOR

old_sch_uuid = '3b326b08-9ac1-4d6e-af76-bd1307e3e6ad'
for tid, (folder, project) in [('led-indicator', ('led-indicator', 'Indicator')), ('timer-led', ('timer-led', 'Timer'))]:
    st = ROOT/'task'/folder/'Starter'
    assert sorted(p.name for p in st.iterdir()) == sorted([f'{project}.kicad_pro', f'{project}.kicad_sch', f'{project}.kicad_pcb'])
    pro = json.loads((st/f'{project}.kicad_pro').read_text('utf-8'))
    assert pro['meta']['filename'] == f'{project}.kicad_pro'
    sch_txt = (st/f'{project}.kicad_sch').read_text('utf-8')
    sch = judge.sexp(sch_txt)
    pcb = judge.sexp((st/f'{project}.kicad_pcb').read_text('utf-8'))
    assert sch[0] == 'kicad_sch' and old_sch_uuid not in sch_txt
    assert judge._pcb_info(pcb)['edge'] == (100.0, 80.0, 160.0, 118.0)
    brief = (ROOT/'task'/folder/'brief.txt').read_text('utf-8')
    for token in (project, 'segment', '无极性', 'passed', '目标位号', '实有走线'):
        assert token in brief, (tid, token)
    assert ('15 分钟（900 秒）' if tid == 'led-indicator' else '25 分钟（1500 秒）') in brief


def fp_for(ref):
    special = {
        'U1': 'Package_DIP:DIP-8_W7.62mm',
        'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
        'C1': 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm',
    }
    if ref in special:
        return special[ref]
    if ref.startswith('D'):
        return 'LED_THT:LED_D3.0mm'
    if ref.startswith('R'):
        return 'Resistor_SMD:R_0805_2012Metric'
    return 'Capacitor_SMD:C_0805_2012Metric'


def physical_groups(j):
    # Keep reference pins independent of the judge so a change to its wiring can fail this test.
    groups = {
        judge_circuit.INDICATOR: ['J1.1 R1.1', 'R1.2 D1.2', 'D1.1 J1.2'],
        judge_circuit.TIMER: [
            'U1.4 U1.8 J1.1 R1.1 C3.1', 'D1.1 U1.1 J1.2 C1.2 C2.1 C3.2',
            'R1.2 R2.1 U1.7', 'R2.2 C1.1 U1.2 U1.6', 'C2.2 U1.5',
            'U1.3 R3.1', 'R3.2 D1.2',
        ],
    }
    return [net.split() for net in groups[j]]


def swap_pins(keys, ref):
    out = []
    for k in keys:
        r, p = k.split('.')
        if r == ref and p in ('1', '2'):
            p = '2' if p == '1' else '1'
        out.append(f'{r}.{p}')
    return out


def make_netlist_root(j, groups=None, value_override=None, fp_override=None, extra_comp=None, omit_comp=None):
    spec = j.spec
    groups = groups if groups is not None else physical_groups(j)
    root = ET.Element('export')
    comps = ET.SubElement(root, 'components')
    for ref, val in spec['values'].items():
        if ref == omit_comp:
            continue
        c = ET.SubElement(comps, 'comp', ref=ref)
        ET.SubElement(c, 'value').text = (value_override or {}).get(ref, val)
        ET.SubElement(c, 'footprint').text = (fp_override or {}).get(ref, fp_for(ref))
    if extra_comp:
        c = ET.SubElement(comps, 'comp', ref=extra_comp)
        ET.SubElement(c, 'value').text = '100n'
        ET.SubElement(c, 'footprint').text = fp_for('C3')
    nets = ET.SubElement(root, 'nets')
    for g in groups:
        net = ET.SubElement(nets, 'net')
        for key in g:
            r, p = key.split('.')
            ET.SubElement(net, 'node', ref=r, pin=p)
    return root


def write_fixture(j, base):
    spec = j.spec
    folder, review = base/'work', base/'review'
    folder.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)
    (review/'netlist.xml').write_bytes(ET.tostring(make_netlist_root(j), encoding='utf-8'))

    refs = list(spec['values'])
    flow = spec['flow']
    sch_pos = {flow[0]: (40, 60), flow[1]: (85, 60), flow[2]: (130, 60)}
    rest = [r for r in refs if r not in sch_pos]
    for i, r in enumerate(rest):
        sch_pos[r] = (40 + 28*i, 115)
    sch = ['(kicad_sch (version 20261130) (paper "A4")']
    for r in refs:
        x, y = sch_pos[r]
        sch.append(f'(symbol (lib_id "Device:T") (at {x} {y} 0) '
                   f'(property "Reference" "{r}" (at {x} {y-2} 0)) '
                   f'(property "Value" "{spec["values"][r]}" (at {x} {y+2} 0)) '
                   f'(property "Footprint" "{fp_for(r)}" (at {x} {y+4} 0)))')
    for i in range(spec['min_wires'] + 2):
        sch.append(f'(wire (pts (xy 20 {15+i*3}) (xy 34 {15+i*3})))')
    (folder/f"{spec['project']}.kicad_sch").write_text(' '.join(sch) + ')', encoding='utf-8')

    ppos = {flow[0]: (108, 100), flow[1]: (130, 100), flow[2]: (152, 100)}
    rest_pcb = [r for r in refs if r not in ppos]
    cand = [(106, 90), (122, 90), (138, 90), (106, 110), (122, 110), (138, 110)]
    for r, xy in zip(rest_pcb, cand):
        ppos[r] = xy
    pcb = ['(kicad_pcb (version 20261217)',
           '(gr_rect (start 100 80) (end 160 118) (layer "Edge.Cuts"))',
           '(gr_text "+5V" (at 102 82) (layer "F.SilkS"))',
           '(gr_text "GND" (at 156 115) (layer "F.SilkS"))']
    for r in refs:
        fx, fy = ppos[r]
        pcb.append(f'(footprint "lib:{r}" (layer "F.Cu") (at {fx} {fy} 0) '
                   f'(property "Reference" "{r}" (at 0 -2 0) (layer "F.SilkS")) '
                   f'(property "Value" "{spec["values"][r]}" (at 0 2 0) (layer "F.Fab")) '
                   '(pad "1" thru_hole circle (at 0 0) (size 1.5 1.5) (net "n1")) '
                   '(pad "2" thru_hole circle (at 1.27 0) (size 1.5 1.5) (net "n2")))')
    for i in range(spec['min_tracks']):
        pcb.append(f'(segment (start 102 {82+i*0.5}) (end 106 {82+i*0.5}) (width 0.3) (layer "F.Cu"))')
    (folder/f"{spec['project']}.kicad_pcb").write_text('\n'.join(pcb) + '\n)', encoding='utf-8')

    (review/'erc.json').write_text(json.dumps({'sheets': [{'violations': []}]}), encoding='utf-8')
    (review/'drc.json').write_text(json.dumps({'violations': [], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')
    return folder, review


def strip_pcb_segments(pcb_path):
    lines = [ln for ln in pcb_path.read_text('utf-8').splitlines() if not ln.strip().startswith('(segment ')]
    pcb_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


with tempfile.TemporaryDirectory() as tmp:
    base, review = write_fixture(judge_circuit.INDICATOR, Path(tmp))
    open_led = judge_circuit.OPEN_LED
    assert open_led.evaluate(base, review)['passed']
    low_side = [['D1.2','J1.1'], ['D1.1','R1.2'], ['R1.1','J1.2']]
    for val, ok in [('910', True), ('1k2', True), ('1.2K', True), ('1k', True), ('820', False),
                    ('1k3', False), ('1e3', False), ('inf', False), ('', False), ('0', False), ('10k', False)]:
        root = make_netlist_root(judge_circuit.INDICATOR, low_side, {'R1':val},
                                 {'R1':'Resistor_SMD:R_0603_1608Metric','D1':'LED_THT:LED_D5.0mm'})
        result = open_led.check(root)
        assert result['wiring'] and result['bom'] is ok, (val, result)
    assert not open_led.check(make_netlist_root(judge_circuit.INDICATOR, [swap_pins(g,'D1') for g in low_side]))['wiring']
    assert not open_led.check(make_netlist_root(judge_circuit.INDICATOR, low_side, fp_override={'D1':'LED_THT:LED_D9.0mm'}))['bom']
    assert '2.525～3.485' in open_led.evaluate(base, review)['operating_note']
    for kind, count, expected in [('tracks_crossing',1,88),('shorting_items',1,88),('clearance',1,91),('clearance',3,89)]:
        drc = dict(violations=[dict(type=kind,severity='error')]*count, unconnected_items=[], schematic_parity=[])
        (review/'drc.json').write_text(json.dumps(drc), encoding='utf-8')
        assert not open_led.evaluate(base, review)['passed']
        assert open_led.score(base, review, {'mode':'engineer'})[0] == expected
        assert judge_circuit.INDICATOR.score(base, review, {'mode':'legacy'})[0] == 96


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


for tid, proj, j in JUDGES:
    spec = j.spec
    n = len(spec['values'])
    base_groups = physical_groups(j)
    r = j.check(make_netlist_root(j))
    assert r['wiring'] and r['bom'] and r['nets'] == spec['net_count'] and r['parts'] == n and r['values'] == n, (tid, r)
    assert sum(spec['pins'].values()) == len(spec['pins']) and len(spec['pins']) == sum(len(g) for g in spec['net_groups'])

    swapped_all = []
    for g in base_groups:
        g2 = list(g)
        for nr in spec['nonpolar']:
            g2 = swap_pins(g2, nr)
        swapped_all.append(list(reversed(g2)))
    r_sw = j.check(make_netlist_root(j, groups=swapped_all))
    assert r_sw['wiring'] and r_sw['nets'] == spec['net_count'], (tid, 'nonpolar swap should pass', r_sw)

    for pr in ['D1', 'J1'] + (['C1'] if tid == 'timer-led' else []):
        g2 = [swap_pins(g, pr) for g in base_groups]
        assert not j.check(make_netlist_root(j, groups=g2))['wiring'], (tid, pr, 'polarity reversal must fail')

    g_drop = [g[:-1] if i == 0 else list(g) for i, g in enumerate(base_groups)]
    assert not j.check(make_netlist_root(j, groups=g_drop))['wiring']
    g_dup = [list(g) + [g[-1]] if i == 0 else list(g) for i, g in enumerate(base_groups)]
    assert not j.check(make_netlist_root(j, groups=g_dup))['wiring']
    g_merge = [base_groups[0] + base_groups[1]] + [list(g) for g in base_groups[2:]]
    rm = j.check(make_netlist_root(j, groups=g_merge))
    assert not rm['wiring'] and rm['nets'] < spec['net_count']
    first_ref = next(iter(spec['values']))
    assert not j.check(make_netlist_root(j, value_override={first_ref: 'WRONG'}))['bom']
    assert not j.check(make_netlist_root(j, fp_override={'R1': 'Resistor_SMD:R_0603_1608Metric'}))['bom']
    assert not j.check(make_netlist_root(j, extra_comp='C4'))['bom']
    assert not j.check(make_netlist_root(j, omit_comp='D1'))['bom']
    assert not j.check(None)['wiring']

assert not judge_circuit.TIMER.check(make_netlist_root(judge_circuit.INDICATOR))['wiring']
assert not judge_circuit.INDICATOR.check(make_netlist_root(judge_circuit.TIMER))['wiring']

chaser_root = ET.Element('export')
cc = ET.SubElement(chaser_root, 'components')
for ref, val in judge.VALUES.items():
    c = ET.SubElement(cc, 'comp', ref=ref)
    ET.SubElement(c, 'value').text = val
    ET.SubElement(c, 'footprint').text = fp_for(ref)
cn = ET.SubElement(chaser_root, 'nets')
for gs in judge.NETS:
    net = ET.SubElement(cn, 'net')
    for item in gs.split():
        parts = item.split('.')
        ET.SubElement(net, 'node', ref=parts[0], pin=parts[1] if len(parts) > 1 else '1')
assert not judge_circuit.TIMER.check(chaser_root)['wiring'] and not judge_circuit.TIMER.check(chaser_root)['bom']

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    for idx, (tid, proj, j) in enumerate(JUDGES):
        spec = j.spec
        n = len(spec['values'])
        folder, review = write_fixture(j, tmp/f'full-{idx}')
        st = {}
        j.evaluate(folder, review, st)
        assert st['passed'] is True and st['wiring'] and st['bom'], (tid, st)
        sc, det = j.score(folder, review, st)
        assert sc == 100 and all(i['got'] == i['max'] for i in det), (tid, sc, [i for i in det if i['got'] != i['max']])
        assert sum(i['max'] for i in det) == 100 and {g: sum(i['got'] for i in det if i['group'] == g) for g in GROUP_MAX} == GROUP_MAX

        sw_groups = []
        for g in physical_groups(j):
            for nr in spec['nonpolar']:
                g = swap_pins(g, nr)
            sw_groups.append(g)
        (review/'netlist.xml').write_bytes(ET.tostring(make_netlist_root(j, groups=sw_groups), encoding='utf-8'))
        assert j.score(folder, review, {})[0] == 100 and j.evaluate(folder, review, {})['passed'] is True

        pol_groups = [swap_pins(g, 'D1') for g in physical_groups(j)]
        (review/'netlist.xml').write_bytes(ET.tostring(make_netlist_root(j, groups=pol_groups), encoding='utf-8'))
        assert j.score(folder, review, {})[0] < 100 and j.evaluate(folder, review, {})['passed'] is False

        folder, review = write_fixture(j, tmp/f'restore-{idx}')
        assert j.score(folder, review, {})[0] == 100

        for fname in ('erc.json', 'drc.json'):
            saved_bytes = (review/fname).read_bytes()
            (review/fname).unlink()
            _, det = j.score(folder, review, {'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': spec['net_count']})
            v_items = [i for i in det if i['group'] == '验证']
            target_name = 'ERC 无错误' if fname == 'erc.json' else 'DRC 无错误且布通'
            assert next(i for i in v_items if i['name'] == target_name)['got'] == 0
            assert j.evaluate(folder, review, {})['passed'] is False
            (review/fname).write_bytes(saved_bytes)

        # Supervisor repro: no schematic, no tracks, stale clean netlist/reports + footprint PCB frame.
        folder, review = write_fixture(j, tmp/f'stale-{idx}')
        assert j.evaluate(folder, review, {})['passed'] is True
        sch_path = folder/f'{proj}.kicad_sch'
        pcb_path = folder/f'{proj}.kicad_pcb'
        good_sch, good_pcb = sch_path.read_bytes(), pcb_path.read_bytes()
        sch_path.unlink()
        strip_pcb_segments(pcb_path)
        ev = j.evaluate(folder, review, {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0})
        assert ev['passed'] is False
        sc, det = j.score(folder, review, {'passed': True, 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'nets': spec['net_count']})
        assert all(i['got'] == 0 for i in det if i['group'] == '验证'), (tid, 'stale verification gifted points')
        assert all(i['got'] == 0 for i in det if i['group'] == '电路连接'), (tid, 'stale netlist gifted circuit points')

        # Missing schematic alone (tracks present) and unparseable schematic: no pass, no 验证 score.
        pcb_path.write_bytes(good_pcb)
        assert j.evaluate(folder, review, {})['passed'] is False
        assert all(i['got'] == 0 for i in j.score(folder, review, {})[1] if i['group'] == '验证')
        sch_path.write_text('(kicad_sch broken', encoding='utf-8')
        assert j.evaluate(folder, review, {})['passed'] is False
        assert all(i['got'] == 0 for i in j.score(folder, review, {})[1] if i['group'] == '验证')

        # Schematic parseable but missing D1 target designator: fails sch prerequisite.
        sch_path.write_text(drop_symbol(good_sch.decode('utf-8'), 'D1'), encoding='utf-8')
        parsed_sch = judge._sch_info(judge.sexp(sch_path.read_text('utf-8')))
        assert 'D1' not in parsed_sch['syms'] and len(parsed_sch['syms']) == n - 1
        assert j.evaluate(folder, review, {})['passed'] is False
        assert all(i['got'] == 0 for i in j.score(folder, review, {})[1] if i['group'] == '验证')

        # Zero tracks on PCB with valid schematic: hard gate False and DRC/布通 items 0.
        sch_path.write_bytes(good_sch)
        strip_pcb_segments(pcb_path)
        assert j.evaluate(folder, review, {})['passed'] is False
        det0 = j.score(folder, review, {})[1]
        assert next(i for i in det0 if i['name'] == '全部布通')['got'] == 0
        assert next(i for i in det0 if i['name'] == 'DRC 无错误且布通')['got'] == 0

        # Layout hard gate fault: D1 moved outside board and left of J1 -> passed False with clean netlist/reports.
        folder, review = write_fixture(j, tmp/f'layout-{idx}')
        ptxt = (folder/f'{proj}.kicad_pcb')
        ptxt.write_text(ptxt.read_text('utf-8').replace('(at 152 100 0)', '(at 90 100 0)'), encoding='utf-8')
        assert j.evaluate(folder, review, {})['passed'] is False
        assert next(i for i in j.score(folder, review, {})[1] if i['name'] == '正面与板内')['got'] == 0

        # Track width fault deducts score.
        folder, review = write_fixture(j, tmp/f'width-{idx}')
        p2 = folder/f'{proj}.kicad_pcb'
        p2.write_text(p2.read_text('utf-8').replace('(width 0.3)', '(width 0.2)'), encoding='utf-8')
        assert j.score(folder, review, {})[0] == 96

        # Empty Starter blank board scores exact 0 despite forged state.
        starter_dir = ROOT/'task'/tid/'Starter'
        sc_blank, det_blank = j.score(starter_dir, Path(tmp/'no-such-review'),
                                      {'nets': spec['net_count'], 'erc': 0, 'drc': 0, 'open': 0, 'parity': 0, 'footprints': n})
        assert sc_blank == 0 and all(i['got'] == 0 for i in det_blank) and len(det_blank) == 17

# Read-only V1 score check on local reference round when available: stays 96/88.
ref_run = ROOT/'Runs'/'20261225-042358-381034'
if (ref_run/'results.json').is_file():
    saved = json.loads((ref_run/'results.json').read_text('utf-8'))
    scores = [judge.score(ref_run/side, ref_run/f'{side}-review', dict(st))[0] for side, st in zip('AB', saved)]
    assert scores == [96, 88], scores

# 4. Score-cache signature includes erc.json/drc.json mtimes (uses existing write_fixture).
import threading
from http.client import HTTPConnection
from unittest.mock import patch

with tempfile.TemporaryDirectory() as tmp_cache:
    tmp_cache = Path(tmp_cache)
    for tid, proj, j in JUDGES:
        fdir, rdir = write_fixture(j, tmp_cache/f'cache-src-{tid}')
        run_dir = tmp_cache/f'cache-run-{tid}'
        run_dir.mkdir()
        fdir.rename(run_dir/'A')
        rdir.rename(run_dir/'A-review')
        rev = run_dir/'A-review'
        s_missing = dict(task_id=tid, task_version=1, score_version=1, project=proj, score=None,
                         score_detail=[], nets=j.spec['net_count'], erc=0, drc=0, open=0, parity=0)
        orig_score = j.score
        arena.score_cache.clear()
        with patch.object(j, 'score', wraps=orig_score) as wrap:
            sc1, _ = arena.ensure_score(run_dir, 'A', s_missing)
            assert sc1 == 100 and wrap.call_count == 1, (tid, sc1, wrap.call_count)
            assert arena.ensure_score(run_dir, 'A', s_missing)[0] == 100 and wrap.call_count == 1  # cache hit
            (rev/'erc.json').unlink()
            sc2, _ = arena.ensure_score(run_dir, 'A', s_missing)
            assert sc2 == 96 and sc2 == orig_score(run_dir/'A', rev, s_missing)[0], (tid, sc2)
            assert wrap.call_count == 2, (tid, 'erc.json deletion did not invalidate cache', wrap.call_count)
            assert arena.ensure_score(run_dir, 'A', s_missing)[0] == 96 and wrap.call_count == 2
            (rev/'drc.json').unlink()
            sc3, _ = arena.ensure_score(run_dir, 'A', s_missing)
            assert sc3 < 96 and sc3 == orig_score(run_dir/'A', rev, s_missing)[0]
            assert wrap.call_count == 3, (tid, 'drc.json deletion did not invalidate cache', wrap.call_count)
        arena.score_cache.clear()

    # 5. Invalid task_version/score_version (list/dict/bool) never crash /history or impersonate v1.
    mA, mB = 'mVerA', 'mVerB'
    def v_lane(model, tv, sv, score=80, passed=True):
        return dict(model=model, effort='high', status='已交卷', score=score, passed=passed, calls=1, events=[],
                    seconds=60, sch=1, pcb=1, usage={}, audit_status='complete',
                    erc=0, drc=0 if passed else 1, open=0, parity=0, score_detail=[],
                    task_id='led-chaser', task_version=tv, score_version=sv, limit=2700)
    round_specs = [
        ('20261210-000000-000001', [v_lane(mA, 1, 1, 90, True), v_lane(mB, 1, 1, 70, False)]),   # legit v1 A #1
        ('20261210-000000-000002', [v_lane(mA, 1, 1, 88, True), v_lane(mB, 1, 1, 80, False)]),   # legit v1 A #2
        ('20261210-000000-000003', [v_lane(mA, [1], 1, 95, True), v_lane(mB, 1, 1, 70, False)]), # list version
        ('20261210-000000-000004', [v_lane(mA, {'v': 1}, {'s': 1}, 95, True), v_lane(mB, 1, 1, 70, False)]),  # dict versions
        ('20261210-000000-000005', [v_lane(mA, True, True, 95, True), v_lane(mB, 1, 1, 70, False)]),  # bool True != v1
    ]
    hist_root = tmp_cache/'runs-ver'
    raw_files = {}
    for rid, ls in round_specs:
        d = hist_root/rid
        d.mkdir(parents=True)
        (d/'results.json').write_text(json.dumps(ls), encoding='utf-8')
        (d/'自动评审.md').write_text('旧报告不动', encoding='utf-8')
        raw_files[rid] = ((d/'results.json').read_bytes(), (d/'自动评审.md').read_bytes())

    with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as hs, \
         patch.multiple(arena, RUNS=hist_root, PRICING_FILE=tmp_cache/'no-pricing.json', busy=False, run_dir=None, lanes=[]):
        hs.address = '127.0.0.1:' + str(hs.server_port)
        threading.Thread(target=hs.serve_forever, daemon=True).start()
        try:
            conn = HTTPConnection(hs.address, timeout=5)
            conn.request('GET', '/history', headers={'Host': hs.address})
            resp = conn.getresponse()
            payload = resp.read()
            code = resp.status
            conn.close()
        finally:
            hs.shutdown()
    assert code == 200, (code, payload[:200])
    h = json.loads(payload)
    assert len(h['rounds']) == 5, len(h['rounds'])
    by_run = {r['run']: r for r in h['rounds']}
    assert by_run['20261210-000000-000001']['reason'] == 'only_pass' and by_run['20261210-000000-000001']['counted'] is True
    for rid in ('20261210-000000-000003', '20261210-000000-000004', '20261210-000000-000005'):
        r = by_run[rid]
        assert (r['reason'], r['winner'], r['counted']) == ('unverified', None, False), (rid, r['reason'])
        assert r['lanes'][0]['score'] == 95  # explicit historical score kept, never recomputed to 99

    ma_stats = [s for s in h['stats'] if s['task_id'] == 'led-chaser' and s['model'] == mA and s['effort'] == 'high']
    v1_stats = [s for s in ma_stats if type(s['task_version']) is int and s['task_version'] == 1]
    assert len(v1_stats) == 1 and v1_stats[0]['rounds'] == 2, [(s['task_version'], s['rounds']) for s in ma_stats]
    assert sum(s['rounds'] for s in ma_stats) == 5  # every A lane counted once across hash buckets
    assert all(s['task_version'] is None or type(s['task_version']) is int for s in h['stats'])
    assert all(s['score_version'] is None or type(s['score_version']) is int for s in h['stats'])

    # results.json and existing reports never rewritten.
    for rid, (b_res, b_rep) in raw_files.items():
        assert (hist_root/rid/'results.json').read_bytes() == b_res
        assert (hist_root/rid/'自动评审.md').read_bytes() == b_rep

    # ensure_score must not borrow V1 judge for bool/list/dict version spoofing on missing score.
    with patch.object(judge, 'score', return_value=(99, [])) as jspy:
        for bad_tv, bad_sv in ((True, True), (False, False), ([1], 1), ({'v': 1}, {'s': 1})):
            lane_s = {'task_id': 'led-chaser', 'task_version': bad_tv, 'score_version': bad_sv, 'score': None}
            assert arena.ensure_score(tmp_cache, 'Z', lane_s) == (None, []), (bad_tv, bad_sv)
        jspy.assert_not_called()

print('PASS')
