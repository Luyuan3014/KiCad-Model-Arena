"""V3-02 batch 1: usage integrity, start price snapshots, dual price/currency and cost-per-pass checks."""
import io, json, math, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena

R1 = '20261227-130000-000001'
R2 = '20261227-130000-000002'
R3 = '20261227-130000-000003'
LEGACY = '20261227-130000-000009'


def post_json(addr, path, body):
    raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
    c = HTTPConnection(addr, timeout=10)
    c.request('POST', path, raw, headers={'Origin': 'http://' + addr, 'X-Arena': '1', 'Content-Type': 'application/json'})
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, b


def get_json(addr, path):
    c = HTTPConnection(addr, timeout=10)
    c.request('GET', path, headers={'Host': addr})
    r = c.getresponse()
    b = r.read()
    c.close()
    assert r.status == 200, (path, r.status, b[:200])
    return json.loads(b)


def run_consume(s, usage_events, folder_side_dir):
    review = folder_side_dir / 'A-review' if folder_side_dir.name != 'B' else folder_side_dir.parent / 'B-review'
    review.mkdir(parents=True, exist_ok=True)
    raw = '\n'.join(json.dumps(e, ensure_ascii=True) for e in usage_events) + ('\n' if usage_events else '')
    arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, review)


def turn_u(inp=None, cached=None, out=None, reasoning=None, raw_usage=None, omit_usage=False):
    if omit_usage:
        return {'type': 'turn.completed'}
    u = dict(raw_usage) if raw_usage is not None else {}
    if raw_usage is None:
        u = dict(input_tokens=inp, cached_input_tokens=cached, output_tokens=out)
        if reasoning is not None:
            u['reasoning_output_tokens'] = reasoning
    return {'type': 'turn.completed', 'usage': u}


def put_result_round(runs, rid, lane_a, lane_b, pricing_snap_round=None):
    folder = runs / rid
    folder.mkdir(parents=True)
    t = arena.DEFAULT_TASK
    doc = dict(task={k: t[k] for k in arena.tasks.PUBLIC_FIELDS}, brief='V3-02 测试题面', mode='standard')
    if pricing_snap_round is not None:
        doc['pricing'] = pricing_snap_round
    (folder / 'task.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    (folder / 'results.json').write_text(json.dumps([lane_a, lane_b], ensure_ascii=False), encoding='utf-8')
    (folder / '自动评审.md').write_text('test report', encoding='utf-8')
    return folder


def base_lane(model, effort='high', passed=True, status='已交卷', usage_meta=None, usage=None):
    d = dict(model=model, effort=effort, mode='standard', status=status, score=80, score_detail=[],
             calls=1, seconds=30, events=[], sch=1, pcb=1, parts=20, nets=17, footprints=20,
             erc=0, drc=0, open=0, parity=0, warns=0, audit_status='complete', passed=passed,
             score_version=1, task_version=1, task_id='led-chaser', limit=2700,
             usage=usage if usage is not None else {}, preflight={'ok': True})
    if usage_meta is not None:
        d['usage_meta'] = usage_meta
    return d


def main():
    tmp_ctx = tempfile.TemporaryDirectory(prefix='v302-snap-')
    tmp = Path(tmp_ctx.name).resolve()
    runs = tmp / 'runs'
    runs.mkdir()
    arena.score_cache.clear()
    arena.history_cache['key'] = None
    try:
        with patch.multiple(
            arena, RUNS=runs, PRICING_FILE=tmp / 'pricing.json', race=lambda: None,
            run_dir=None, lanes=[], busy=False, round_ctx=None, series_plan=None, series_state=None,
        ), patch.object(arena, '_build_preflight', return_value={'ready': True, 'checks': []}):
            with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
                server.address = f'127.0.0.1:{server.server_port}'
                threading.Thread(target=server.serve_forever, daemon=True).start()
                addr = server.address
                try:
                    mA, mB = arena.DEFAULTS[0], arena.DEFAULTS[1]
                    p1 = {'currency': '¥', 'models': {mA: {'input': 10, 'cached': 2, 'output': 30}, mB: {'input': 10, 'cached': 2, 'output': 30}}}
                    assert post_json(addr, '/pricing', p1)[0] == 200
                    pricing = arena.load_pricing()

                    # Formula example: input 1000 (cached 400), output 200 (reasoning 80) -> 0.0128; double price -> 0.0256.
                    t = arena.token_info(dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200, reasoning_output_tokens=80))
                    assert t['total'] == 1200 and t['reasoning'] == 80
                    assert arena.lane_cost(mA, t, pricing) == 0.0128
                    p2 = {'currency': '¥', 'models': {mA: {'input': 20, 'cached': 4, 'output': 60}, mB: {'input': 20, 'cached': 4, 'output': 60}}}
                    assert arena.lane_cost(mA, t, arena.clean_pricing(p2)) == 0.0256
                    zero_p = arena.clean_pricing({'currency': '¥', 'models': {mA: {'input': 0, 'cached': 0, 'output': 0}}})
                    assert arena.lane_cost(mA, t, zero_p) == 0
                    assert arena.token_info({}) is None and arena.token_info(dict(input_tokens=0, output_tokens=0)) is None
                    for bad_v in (True, False, -5, float('nan'), float('inf'), '100', [], {}):
                        assert arena.token_info(dict(input_tokens=bad_v, output_tokens=10)) is None, bad_v
                        assert arena.token_info(dict(input_tokens=10, output_tokens=bad_v)) is None, bad_v

                    # consume usage integrity: multi-turn valid sum + reasoning subset.
                    s_ok = arena.fresh(mode='standard')[0]
                    run_consume(s_ok, [
                        turn_u(600, 200, 120, 50),
                        turn_u(400, 200, 80, 30),
                    ], tmp / 'c1' / 'A')
                    st_ok = arena.state_lane(s_ok, pricing)
                    assert st_ok['tokens']['input'] == 1000 and st_ok['tokens']['cached'] == 400 and st_ok['tokens']['output'] == 200
                    assert st_ok['tokens']['reasoning'] == 80 and st_ok['usage_state'] == 'complete' and st_ok['usage_complete'] is True
                    assert st_ok['cost'] == 0.0128

                    # Missing one turn's usage in multi-turn -> partial, never silently treated as complete.
                    s_part = arena.fresh(mode='standard')[0]
                    run_consume(s_part, [turn_u(600, 200, 120, 50), turn_u(omit_usage=True)], tmp / 'c2' / 'A')
                    st_part = arena.state_lane(s_part, pricing)
                    assert st_part['usage_state'] == 'partial' and st_part['usage_complete'] is False and st_part['usage_reason']
                    assert st_part['cost_complete'] is False and st_part['cost_reason']

                    # Missing turn.completed entirely -> missing usage, tokens/cost None (not 0).
                    s_miss = arena.fresh(mode='standard')[0]
                    run_consume(s_miss, [dict(type='item.started', item=dict(type='mcp_tool_call', tool='run_drc', id='t1'))], tmp / 'c3' / 'A')
                    st_miss = arena.state_lane(s_miss, pricing)
                    assert st_miss['usage_state'] == 'missing' and st_miss['tokens'] is None and st_miss['cost'] is None
                    assert st_miss['cost_reason']

                    # Bad values not added to sums: bool, negative, string, NaN.
                    s_bad = arena.fresh(mode='standard')[0]
                    run_consume(s_bad, [
                        turn_u(100, 40, 20),
                        turn_u(raw_usage={'input_tokens': -50, 'output_tokens': True, 'cached_input_tokens': 10}),
                        turn_u(raw_usage={'input_tokens': 100, 'output_tokens': '50', 'cached_input_tokens': 'x'}),
                        turn_u(raw_usage={'input_tokens': float('nan'), 'output_tokens': 10, 'cached_input_tokens': 0}),
                    ], tmp / 'c4' / 'A')
                    assert s_bad['usage']['input_tokens'] == 200 and s_bad['usage']['output_tokens'] == 30 and s_bad['usage']['cached_input_tokens'] == 40, s_bad['usage']  # cache pair summed only when subset valid
                    st_bad = arena.state_lane(s_bad, pricing)
                    assert st_bad['usage_state'] == 'partial' and st_bad['cost_complete'] is False

                    # Known-zero reported usage is distinct from unreported: tokens=0 and cost=0 (not None).
                    s_zero = arena.fresh(mode='standard')[0]
                    run_consume(s_zero, [turn_u(0, 0, 0)], tmp / 'c5' / 'A')
                    st_zero = arena.state_lane(s_zero, pricing)
                    assert st_zero['usage_state'] == 'complete' and st_zero['tokens'] is not None and st_zero['tokens']['total'] == 0
                    assert st_zero['cost'] == 0 and st_zero['cost_complete'] is True

                    # Snapshot creation at /start (task.json) and results.json via lanes; old protocol (no budget field) intact.
                    choices = [dict(model=s['model'], effort=s['effort']) for s in arena.fresh()]
                    code_start, b_start = post_json(addr, '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'lanes': choices})
                    assert code_start == 200, (code_start, b_start)
                    folder1 = arena.run_dir
                    assert folder1 is not None and folder1.parent.resolve() == runs.resolve()
                    doc1 = json.loads((folder1 / 'task.json').read_text(encoding='utf-8'))
                    assert isinstance(doc1.get('pricing'), dict), doc1.keys()
                    ps1 = doc1['pricing']
                    assert ps1['currency'] == '¥' and ps1.get('unit') and ps1.get('source') and ps1.get('time')
                    for lane_s in arena.lanes:
                        u = turn_u(1000, 400, 200, 80)
                        run_consume(lane_s, [u], folder1 / (lane_s['model'] == mA and 'A' or 'B'))
                        lane_s.update(status='已交卷', audit_status='complete', score=80, passed=False)
                    arena.lanes[0]['passed'] = True
                    # Simulate race persistence of results.json (without running real race).
                    (folder1 / 'results.json').write_text(json.dumps(arena.lanes, ensure_ascii=False), encoding='utf-8')
                    saved1 = json.loads((folder1 / 'results.json').read_text(encoding='utf-8'))
                    assert saved1[0].get('pricing_snapshot'), saved1[0].keys()

                    arena.busy = False
                    arena.history_cache['key'] = None
                    lv = arena.history_lane(folder1, 'A', saved1[0], arena.load_pricing())
                    assert lv['cost_at_start'] == 0.0128 and lv['cost'] == 0.0128, lv
                    assert lv['cost_at_start_currency'] == '¥' and lv['cost_currency'] == '¥'
                    assert lv['cost_at_start_complete'] is True and lv['usage_state'] == 'complete'
                    assert isinstance(lv.get('pricing_snapshot'), dict)

                    # Reprice x2: snapshot fixed at 0.0128, current recompute becomes 0.0256; results/task bytes untouched.
                    res_before = (folder1 / 'results.json').read_bytes()
                    task_before = (folder1 / 'task.json').read_bytes()
                    assert post_json(addr, '/pricing', p2)[0] == 200
                    pricing_now = arena.load_pricing()
                    lv2 = arena.history_lane(folder1, 'A', saved1[0], pricing_now)
                    assert lv2['cost_at_start'] == 0.0128 and lv2['cost'] == 0.0256, (lv2['cost_at_start'], lv2['cost'])
                    assert lv2['cost_at_start_currency'] == '¥' and lv2['cost_currency'] == '¥'
                    get_json(addr, '/history')
                    get_json(addr, '/state')
                    assert (folder1 / 'results.json').read_bytes() == res_before
                    assert (folder1 / 'task.json').read_bytes() == task_before

                    # Legacy round without snapshot: only current recompute, explicit reason for at_start, never back-derived.
                    leg_a = base_lane(mA, effort='grp-legacy', passed=True, usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200})
                    leg_b = base_lane(mB, effort='grp-legacy', passed=False, usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200})
                    f_leg = put_result_round(runs, LEGACY, leg_a, leg_b, None)
                    lv_leg = arena.history_lane(f_leg, 'A', leg_a, pricing_now)
                    assert lv_leg['cost_at_start'] is None and lv_leg['cost'] == 0.0256 and lv_leg['cost_at_start_reason']
                    assert '快照' in lv_leg['cost_at_start_reason']

                    # Per-pass example: same config/model group with 1 pass + 1 fail, each snapshot cost 0.0128 -> 0.0256 per pass.
                    snap_p1_round = arena.build_pricing_snapshot(p1, [mA, mB])
                    lane_sa = arena.lane_snapshot_from_round(snap_p1_round, mA)
                    la_pass = base_lane(mA, effort='grp-main', passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_fail = base_lane(mA, effort='grp-main', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_pass['pricing_snapshot'] = lane_sa
                    la_fail['pricing_snapshot'] = lane_sa
                    # Round A: pass + mB filler; Round B: mA fail (same mA group -> 2 attempts, 1 pass) at p1 snapshot.
                    mB_fill = base_lane(mB, effort='grp-other', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    mB_fill['pricing_snapshot'] = arena.lane_snapshot_from_round(snap_p1_round, mB)
                    mB_fill2 = dict(mB_fill)
                    put_result_round(runs, R1, la_pass, mB_fill, snap_p1_round)
                    put_result_round(runs, R2, la_fail, mB_fill2, snap_p1_round)
                    # Group containing only mA pass+fail: use effort distinct for clean isolated group.
                    # la_pass and la_fail share mA/high; mB fillers are mB/high -> mA group has 2 attempts (pass+fail) across R1,R2.
                    h = arena._build_history_uncached()
                    row = next(s for s in h['stats'] if s['model'] == mA and s['task_id'] == 'led-chaser' and s['effort'] == 'grp-main')
                    cpp = row.get('cost_per_pass')
                    assert cpp is not None, row.keys()
                    assert cpp['now']['passes'] == 1 and cpp['now']['attempts'] == 2 and cpp['now']['per_pass'] == 0.0512, cpp
                    assert len(cpp['at_start']) == 1 and cpp['at_start'][0]['currency'] == '¥'
                    a_entry = cpp['at_start'][0]
                    assert a_entry['per_pass'] == 0.0256 and a_entry['cost'] == 0.0256 and a_entry['complete'] is True and not a_entry['reason'], a_entry

                    # Reset current price to p1 to compare exact current per_pass too; add zero-pass group and partial-usage group.
                    post_json(addr, '/pricing', p1)
                    h_clean = arena._build_history_uncached()
                    row_c = next(s for s in h_clean['stats'] if s['model'] == mA and s['task_id'] == 'led-chaser' and s['effort'] == 'grp-main')
                    assert row_c['cost_per_pass']['now']['per_pass'] == 0.0256 and row_c['cost_per_pass']['now']['complete'] is True
                    assert row_c['cost_per_pass']['now']['reason'] in ('', None)

                    # Zero passes group: distinct effort 'low' with 2 failed lanes across rounds -> denominator 0 reason.
                    la_z1 = base_lane(mA, effort='grp-zero', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_z1['pricing_snapshot'] = lane_sa
                    put_result_round(runs, '20261227-130000-000011', la_z1, dict(mB_fill), snap_p1_round)
                    put_result_round(runs, '20261227-130000-000012', dict(la_z1), dict(mB_fill), snap_p1_round)
                    h_zero = arena._build_history_uncached()
                    rz = next(s for s in h_zero['stats'] if s['model'] == mA and s['effort'] == 'grp-zero')
                    assert rz['passes'] == 0 and rz['cost_per_pass']['now']['per_pass'] is None and rz['cost_per_pass']['now']['reason']
                    assert '合格' in rz['cost_per_pass']['now']['reason']
                    assert rz['cost_per_pass']['at_start'][0]['per_pass'] is None and rz['cost_per_pass']['at_start'][0]['reason']

                    # Partial usage attempt in group makes per-pass incomplete with reason (not silently treated as full cost).
                    um_part = dict(turns=2, reported_turns=1, missing_cached=0, bad_values=0)
                    la_partial = base_lane(mA, effort='grp-part', passed=False, usage={'input_tokens': 500, 'cached_input_tokens': 200, 'output_tokens': 100}, usage_meta=um_part)
                    la_partial['pricing_snapshot'] = lane_sa
                    la_p_ok = base_lane(mA, effort='grp-part', passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_p_ok['pricing_snapshot'] = lane_sa
                    put_result_round(runs, '20261227-130000-000013', la_partial, dict(mB_fill), snap_p1_round)
                    put_result_round(runs, '20261227-130000-000014', la_p_ok, dict(mB_fill), snap_p1_round)
                    h_part = arena._build_history_uncached()
                    rp = next(s for s in h_part['stats'] if s['model'] == mA and s['effort'] == 'grp-part')
                    assert rp['cost_per_pass']['now']['per_pass'] is None and rp['cost_per_pass']['now']['complete'] is False
                    assert rp['cost_per_pass']['now']['reason'] and rp['cost_per_pass']['at_start'][0]['per_pass'] is None

                    # Multi-currency start snapshots ($ and ¥) never mixed into one sum.
                    ps_usd = arena.build_pricing_snapshot({'currency': '$', 'models': p1['models']}, [mA, mB])
                    # Use separate task_id/timer-led? Keep led-chaser but effort 'max' not valid -> use different task_version/limit via effort 'low'? Low group has 0 passes already; use model mB high with USD snapshot in fresh group with 1 pass.
                    la_usd = base_lane(mB, passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_usd['pricing_snapshot'] = arena.lane_snapshot_from_round(ps_usd, mB)
                    # Put USD mB lanes in a group where mB high already has ¥ snapshot attempts? Avoid mixing with existing by unique effort 'medium' for mB.
                    la_usd['effort'] = 'grp-usd'
                    la_usd_fail = base_lane(mB, effort='grp-usd', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_usd_fail['pricing_snapshot'] = arena.lane_snapshot_from_round(snap_p1_round, mB)
                    put_result_round(runs, '20261227-130000-000015', la_usd, la_usd_fail, ps_usd)
                    h_usd = arena._build_history_uncached()
                    rm = next(s for s in h_usd['stats'] if s['model'] == mB and s['effort'] == 'grp-usd')
                    cur_entries = {e['currency']: e for e in rm['cost_per_pass']['at_start']}
                    assert '$' in cur_entries and '¥' in cur_entries, list(cur_entries)
                    assert cur_entries['$']['passes'] == 1 and cur_entries['$']['attempts'] == 1 and cur_entries['$']['per_pass'] == 0.0128, cur_entries['$']
                    # ¥ bucket here has 1 fail, 0 pass -> denominator zero in that currency explained.
                    assert cur_entries['¥']['passes'] == 0 and cur_entries['¥']['per_pass'] is None and cur_entries['¥']['reason']
                finally:
                    server.shutdown()
    finally:
        tmp_ctx.cleanup()
"""V3-02 batch 1: usage integrity, start price snapshots, dual price/currency and cost-per-pass checks."""
import io, json, math, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena

R1 = '20261227-130000-000001'
R2 = '20261227-130000-000002'
R3 = '20261227-130000-000003'
LEGACY = '20261227-130000-000009'


def post_json(addr, path, body):
    raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
    c = HTTPConnection(addr, timeout=10)
    c.request('POST', path, raw, headers={'Origin': 'http://' + addr, 'X-Arena': '1', 'Content-Type': 'application/json'})
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, b


def get_json(addr, path):
    c = HTTPConnection(addr, timeout=10)
    c.request('GET', path, headers={'Host': addr})
    r = c.getresponse()
    b = r.read()
    c.close()
    assert r.status == 200, (path, r.status, b[:200])
    return json.loads(b)


def run_consume(s, usage_events, folder_side_dir):
    review = folder_side_dir / 'A-review' if folder_side_dir.name != 'B' else folder_side_dir.parent / 'B-review'
    review.mkdir(parents=True, exist_ok=True)
    raw = '\n'.join(json.dumps(e, ensure_ascii=True) for e in usage_events) + ('\n' if usage_events else '')
    arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, review)


def turn_u(inp=None, cached=None, out=None, reasoning=None, raw_usage=None, omit_usage=False):
    if omit_usage:
        return {'type': 'turn.completed'}
    u = dict(raw_usage) if raw_usage is not None else {}
    if raw_usage is None:
        u = dict(input_tokens=inp, cached_input_tokens=cached, output_tokens=out)
        if reasoning is not None:
            u['reasoning_output_tokens'] = reasoning
    return {'type': 'turn.completed', 'usage': u}


def put_result_round(runs, rid, lane_a, lane_b, pricing_snap_round=None):
    folder = runs / rid
    folder.mkdir(parents=True)
    t = arena.DEFAULT_TASK
    doc = dict(task={k: t[k] for k in arena.tasks.PUBLIC_FIELDS}, brief='V3-02 测试题面', mode='standard')
    if pricing_snap_round is not None:
        doc['pricing'] = pricing_snap_round
    (folder / 'task.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    (folder / 'results.json').write_text(json.dumps([lane_a, lane_b], ensure_ascii=False), encoding='utf-8')
    (folder / '自动评审.md').write_text('test report', encoding='utf-8')
    return folder


def base_lane(model, effort='high', passed=True, status='已交卷', usage_meta=None, usage=None):
    d = dict(model=model, effort=effort, mode='standard', status=status, score=80, score_detail=[],
             calls=1, seconds=30, events=[], sch=1, pcb=1, parts=20, nets=17, footprints=20,
             erc=0, drc=0, open=0, parity=0, warns=0, audit_status='complete', passed=passed,
             score_version=1, task_version=1, task_id='led-chaser', limit=2700,
             usage=usage if usage is not None else {}, preflight={'ok': True})
    if usage_meta is not None:
        d['usage_meta'] = usage_meta
    return d


def main():
    tmp_ctx = tempfile.TemporaryDirectory(prefix='v302-snap-')
    tmp = Path(tmp_ctx.name).resolve()
    runs = tmp / 'runs'
    runs.mkdir()
    arena.score_cache.clear()
    arena.history_cache['key'] = None
    try:
        with patch.multiple(
            arena, RUNS=runs, PRICING_FILE=tmp / 'pricing.json', race=lambda: None,
            run_dir=None, lanes=[], busy=False, round_ctx=None, series_plan=None, series_state=None,
        ), patch.object(arena, '_build_preflight', return_value={'ready': True, 'checks': []}):
            with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
                server.address = f'127.0.0.1:{server.server_port}'
                threading.Thread(target=server.serve_forever, daemon=True).start()
                addr = server.address
                try:
                    mA, mB = arena.DEFAULTS[0], arena.DEFAULTS[1]
                    p1 = {'currency': '¥', 'models': {mA: {'input': 10, 'cached': 2, 'output': 30}, mB: {'input': 10, 'cached': 2, 'output': 30}}}
                    assert post_json(addr, '/pricing', p1)[0] == 200
                    pricing = arena.load_pricing()

                    # Formula example: input 1000 (cached 400), output 200 (reasoning 80) -> 0.0128; double price -> 0.0256.
                    t = arena.token_info(dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200, reasoning_output_tokens=80))
                    assert t['total'] == 1200 and t['reasoning'] == 80
                    assert arena.lane_cost(mA, t, pricing) == 0.0128
                    p2 = {'currency': '¥', 'models': {mA: {'input': 20, 'cached': 4, 'output': 60}, mB: {'input': 20, 'cached': 4, 'output': 60}}}
                    assert arena.lane_cost(mA, t, arena.clean_pricing(p2)) == 0.0256
                    zero_p = arena.clean_pricing({'currency': '¥', 'models': {mA: {'input': 0, 'cached': 0, 'output': 0}}})
                    assert arena.lane_cost(mA, t, zero_p) == 0
                    assert arena.token_info({}) is None and arena.token_info(dict(input_tokens=0, output_tokens=0)) is None
                    for bad_v in (True, False, -5, float('nan'), float('inf'), '100', [], {}):
                        assert arena.token_info(dict(input_tokens=bad_v, output_tokens=10)) is None, bad_v
                        assert arena.token_info(dict(input_tokens=10, output_tokens=bad_v)) is None, bad_v

                    # consume usage integrity: multi-turn valid sum + reasoning subset.
                    s_ok = arena.fresh(mode='standard')[0]
                    run_consume(s_ok, [
                        turn_u(600, 200, 120, 50),
                        turn_u(400, 200, 80, 30),
                    ], tmp / 'c1' / 'A')
                    st_ok = arena.state_lane(s_ok, pricing)
                    assert st_ok['tokens']['input'] == 1000 and st_ok['tokens']['cached'] == 400 and st_ok['tokens']['output'] == 200
                    assert st_ok['tokens']['reasoning'] == 80 and st_ok['usage_state'] == 'complete' and st_ok['usage_complete'] is True
                    assert st_ok['cost'] == 0.0128

                    # Missing one turn's usage in multi-turn -> partial, never silently treated as complete.
                    s_part = arena.fresh(mode='standard')[0]
                    run_consume(s_part, [turn_u(600, 200, 120, 50), turn_u(omit_usage=True)], tmp / 'c2' / 'A')
                    st_part = arena.state_lane(s_part, pricing)
                    assert st_part['usage_state'] == 'partial' and st_part['usage_complete'] is False and st_part['usage_reason']
                    assert st_part['cost_complete'] is False and st_part['cost_reason']

                    # Missing turn.completed entirely -> missing usage, tokens/cost None (not 0).
                    s_miss = arena.fresh(mode='standard')[0]
                    run_consume(s_miss, [dict(type='item.started', item=dict(type='mcp_tool_call', tool='run_drc', id='t1'))], tmp / 'c3' / 'A')
                    st_miss = arena.state_lane(s_miss, pricing)
                    assert st_miss['usage_state'] == 'missing' and st_miss['tokens'] is None and st_miss['cost'] is None
                    assert st_miss['cost_reason']

                    # Bad values not added to sums: bool, negative, string, NaN.
                    s_bad = arena.fresh(mode='standard')[0]
                    run_consume(s_bad, [
                        turn_u(100, 40, 20),
                        turn_u(raw_usage={'input_tokens': -50, 'output_tokens': True, 'cached_input_tokens': 10}),
                        turn_u(raw_usage={'input_tokens': 100, 'output_tokens': '50', 'cached_input_tokens': 'x'}),
                        turn_u(raw_usage={'input_tokens': float('nan'), 'output_tokens': 10, 'cached_input_tokens': 0}),
                    ], tmp / 'c4' / 'A')
                    assert s_bad['usage']['input_tokens'] == 200 and s_bad['usage']['output_tokens'] == 30 and s_bad['usage']['cached_input_tokens'] == 40, s_bad['usage']  # cache pair summed only when subset valid
                    st_bad = arena.state_lane(s_bad, pricing)
                    assert st_bad['usage_state'] == 'partial' and st_bad['cost_complete'] is False

                    # Known-zero reported usage is distinct from unreported: tokens=0 and cost=0 (not None).
                    s_zero = arena.fresh(mode='standard')[0]
                    run_consume(s_zero, [turn_u(0, 0, 0)], tmp / 'c5' / 'A')
                    st_zero = arena.state_lane(s_zero, pricing)
                    assert st_zero['usage_state'] == 'complete' and st_zero['tokens'] is not None and st_zero['tokens']['total'] == 0
                    assert st_zero['cost'] == 0 and st_zero['cost_complete'] is True

                    # Snapshot creation at /start (task.json) and results.json via lanes; old protocol (no budget field) intact.
                    choices = [dict(model=s['model'], effort=s['effort']) for s in arena.fresh()]
                    code_start, b_start = post_json(addr, '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'lanes': choices})
                    assert code_start == 200, (code_start, b_start)
                    folder1 = arena.run_dir
                    assert folder1 is not None and folder1.parent.resolve() == runs.resolve()
                    doc1 = json.loads((folder1 / 'task.json').read_text(encoding='utf-8'))
                    assert isinstance(doc1.get('pricing'), dict), doc1.keys()
                    ps1 = doc1['pricing']
                    assert ps1['currency'] == '¥' and ps1.get('unit') and ps1.get('source') and ps1.get('time')
                    for lane_s in arena.lanes:
                        u = turn_u(1000, 400, 200, 80)
                        run_consume(lane_s, [u], folder1 / (lane_s['model'] == mA and 'A' or 'B'))
                        lane_s.update(status='已交卷', audit_status='complete', score=80, passed=False)
                    arena.lanes[0]['passed'] = True
                    # Simulate race persistence of results.json (without running real race).
                    (folder1 / 'results.json').write_text(json.dumps(arena.lanes, ensure_ascii=False), encoding='utf-8')
                    saved1 = json.loads((folder1 / 'results.json').read_text(encoding='utf-8'))
                    assert saved1[0].get('pricing_snapshot'), saved1[0].keys()

                    arena.busy = False
                    arena.history_cache['key'] = None
                    lv = arena.history_lane(folder1, 'A', saved1[0], arena.load_pricing())
                    assert lv['cost_at_start'] == 0.0128 and lv['cost'] == 0.0128, lv
                    assert lv['cost_at_start_currency'] == '¥' and lv['cost_currency'] == '¥'
                    assert lv['cost_at_start_complete'] is True and lv['usage_state'] == 'complete'
                    assert isinstance(lv.get('pricing_snapshot'), dict)

                    # Reprice x2: snapshot fixed at 0.0128, current recompute becomes 0.0256; results/task bytes untouched.
                    res_before = (folder1 / 'results.json').read_bytes()
                    task_before = (folder1 / 'task.json').read_bytes()
                    assert post_json(addr, '/pricing', p2)[0] == 200
                    pricing_now = arena.load_pricing()
                    lv2 = arena.history_lane(folder1, 'A', saved1[0], pricing_now)
                    assert lv2['cost_at_start'] == 0.0128 and lv2['cost'] == 0.0256, (lv2['cost_at_start'], lv2['cost'])
                    assert lv2['cost_at_start_currency'] == '¥' and lv2['cost_currency'] == '¥'
                    get_json(addr, '/history')
                    get_json(addr, '/state')
                    assert (folder1 / 'results.json').read_bytes() == res_before
                    assert (folder1 / 'task.json').read_bytes() == task_before

                    # Legacy round without snapshot: only current recompute, explicit reason for at_start, never back-derived.
                    leg_a = base_lane(mA, effort='grp-legacy', passed=True, usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200})
                    leg_b = base_lane(mB, effort='grp-legacy', passed=False, usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200})
                    f_leg = put_result_round(runs, LEGACY, leg_a, leg_b, None)
                    lv_leg = arena.history_lane(f_leg, 'A', leg_a, pricing_now)
                    assert lv_leg['cost_at_start'] is None and lv_leg['cost'] == 0.0256 and lv_leg['cost_at_start_reason']
                    assert '快照' in lv_leg['cost_at_start_reason']

                    # Per-pass example: same config/model group with 1 pass + 1 fail, each snapshot cost 0.0128 -> 0.0256 per pass.
                    snap_p1_round = arena.build_pricing_snapshot(p1, [mA, mB])
                    lane_sa = arena.lane_snapshot_from_round(snap_p1_round, mA)
                    la_pass = base_lane(mA, effort='grp-main', passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_fail = base_lane(mA, effort='grp-main', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_pass['pricing_snapshot'] = lane_sa
                    la_fail['pricing_snapshot'] = lane_sa
                    # Round A: pass + mB filler; Round B: mA fail (same mA group -> 2 attempts, 1 pass) at p1 snapshot.
                    mB_fill = base_lane(mB, effort='grp-other', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    mB_fill['pricing_snapshot'] = arena.lane_snapshot_from_round(snap_p1_round, mB)
                    mB_fill2 = dict(mB_fill)
                    put_result_round(runs, R1, la_pass, mB_fill, snap_p1_round)
                    put_result_round(runs, R2, la_fail, mB_fill2, snap_p1_round)
                    # Group containing only mA pass+fail: use effort distinct for clean isolated group.
                    # la_pass and la_fail share mA/high; mB fillers are mB/high -> mA group has 2 attempts (pass+fail) across R1,R2.
                    h = arena._build_history_uncached()
                    row = next(s for s in h['stats'] if s['model'] == mA and s['task_id'] == 'led-chaser' and s['effort'] == 'grp-main')
                    cpp = row.get('cost_per_pass')
                    assert cpp is not None, row.keys()
                    assert cpp['now']['passes'] == 1 and cpp['now']['attempts'] == 2 and cpp['now']['per_pass'] == 0.0512, cpp
                    assert len(cpp['at_start']) == 1 and cpp['at_start'][0]['currency'] == '¥'
                    a_entry = cpp['at_start'][0]
                    assert a_entry['per_pass'] == 0.0256 and a_entry['cost'] == 0.0256 and a_entry['complete'] is True and not a_entry['reason'], a_entry

                    # Reset current price to p1 to compare exact current per_pass too; add zero-pass group and partial-usage group.
                    post_json(addr, '/pricing', p1)
                    h_clean = arena._build_history_uncached()
                    row_c = next(s for s in h_clean['stats'] if s['model'] == mA and s['task_id'] == 'led-chaser' and s['effort'] == 'grp-main')
                    assert row_c['cost_per_pass']['now']['per_pass'] == 0.0256 and row_c['cost_per_pass']['now']['complete'] is True
                    assert row_c['cost_per_pass']['now']['reason'] in ('', None)

                    # Zero passes group: distinct effort 'low' with 2 failed lanes across rounds -> denominator 0 reason.
                    la_z1 = base_lane(mA, effort='grp-zero', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_z1['pricing_snapshot'] = lane_sa
                    put_result_round(runs, '20261227-130000-000011', la_z1, dict(mB_fill), snap_p1_round)
                    put_result_round(runs, '20261227-130000-000012', dict(la_z1), dict(mB_fill), snap_p1_round)
                    h_zero = arena._build_history_uncached()
                    rz = next(s for s in h_zero['stats'] if s['model'] == mA and s['effort'] == 'grp-zero')
                    assert rz['passes'] == 0 and rz['cost_per_pass']['now']['per_pass'] is None and rz['cost_per_pass']['now']['reason']
                    assert '合格' in rz['cost_per_pass']['now']['reason']
                    assert rz['cost_per_pass']['at_start'][0]['per_pass'] is None and rz['cost_per_pass']['at_start'][0]['reason']

                    # Partial usage attempt in group makes per-pass incomplete with reason (not silently treated as full cost).
                    um_part = dict(turns=2, reported_turns=1, missing_cached=0, bad_values=0)
                    la_partial = base_lane(mA, effort='grp-part', passed=False, usage={'input_tokens': 500, 'cached_input_tokens': 200, 'output_tokens': 100}, usage_meta=um_part)
                    la_partial['pricing_snapshot'] = lane_sa
                    la_p_ok = base_lane(mA, effort='grp-part', passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_p_ok['pricing_snapshot'] = lane_sa
                    put_result_round(runs, '20261227-130000-000013', la_partial, dict(mB_fill), snap_p1_round)
                    put_result_round(runs, '20261227-130000-000014', la_p_ok, dict(mB_fill), snap_p1_round)
                    h_part = arena._build_history_uncached()
                    rp = next(s for s in h_part['stats'] if s['model'] == mA and s['effort'] == 'grp-part')
                    assert rp['cost_per_pass']['now']['per_pass'] is None and rp['cost_per_pass']['now']['complete'] is False
                    assert rp['cost_per_pass']['now']['reason'] and rp['cost_per_pass']['at_start'][0]['per_pass'] is None

                    # Multi-currency start snapshots ($ and ¥) never mixed into one sum.
                    ps_usd = arena.build_pricing_snapshot({'currency': '$', 'models': p1['models']}, [mA, mB])
                    # Use separate task_id/timer-led? Keep led-chaser but effort 'max' not valid -> use different task_version/limit via effort 'low'? Low group has 0 passes already; use model mB high with USD snapshot in fresh group with 1 pass.
                    la_usd = base_lane(mB, passed=True, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_usd['pricing_snapshot'] = arena.lane_snapshot_from_round(ps_usd, mB)
                    # Put USD mB lanes in a group where mB high already has ¥ snapshot attempts? Avoid mixing with existing by unique effort 'medium' for mB.
                    la_usd['effort'] = 'grp-usd'
                    la_usd_fail = base_lane(mB, effort='grp-usd', passed=False, usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200))
                    la_usd_fail['pricing_snapshot'] = arena.lane_snapshot_from_round(snap_p1_round, mB)
                    put_result_round(runs, '20261227-130000-000015', la_usd, la_usd_fail, ps_usd)
                    h_usd = arena._build_history_uncached()
                    rm = next(s for s in h_usd['stats'] if s['model'] == mB and s['effort'] == 'grp-usd')
                    cur_entries = {e['currency']: e for e in rm['cost_per_pass']['at_start']}
                    assert '$' in cur_entries and '¥' in cur_entries, list(cur_entries)
                    assert cur_entries['$']['passes'] == 1 and cur_entries['$']['attempts'] == 1 and cur_entries['$']['per_pass'] == 0.0128, cur_entries['$']
                    # ¥ bucket here has 1 fail, 0 pass -> denominator zero in that currency explained.
                    assert cur_entries['¥']['passes'] == 0 and cur_entries['¥']['per_pass'] is None and cur_entries['¥']['reason']
                finally:
                    server.shutdown()
    finally:
        tmp_ctx.cleanup()
    with tempfile.TemporaryDirectory(prefix='v302-turn-') as tdir:
        test_strict_per_turn_and_huge_int(Path(tdir))
    print('V3-02 SNAPSHOT COST PASS', flush=True)


def test_strict_per_turn_and_huge_int(tmp_base):
    pricing = arena.clean_pricing({'currency': '¥', 'models': {arena.DEFAULTS[0]: {'input': 10, 'cached': 2, 'output': 30}}})
    model = arena.DEFAULTS[0]
    assert arena.token_info({'input_tokens': 1050.5, 'output_tokens': 10}) is None
    assert arena.token_info({'input_tokens': 10**400, 'output_tokens': 10}) is None

    cases = [
        ('frac', [dict(type='turn.completed', usage={'input_tokens': 1050.5, 'cached_input_tokens': 100, 'output_tokens': 50})], None),
        ('over-cache', [dict(type='turn.completed', usage={'input_tokens': 100, 'cached_input_tokens': 150, 'output_tokens': 50})], '缓存'),
        ('over-reason', [dict(type='turn.completed', usage={'input_tokens': 100, 'cached_input_tokens': 50, 'output_tokens': 20, 'reasoning_output_tokens': 25})], '推理'),
        ('unfinished', [
            dict(type='turn.completed', usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200}),
            dict(type='turn.started'),
        ], '未完成'),
        ('failed', [
            dict(type='turn.completed', usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200}),
            dict(type='turn.failed', error={'message': 'boom'}),
        ], '失败'),
    ]
    for name, evs, reason_kw in cases:
        s = arena.fresh(mode='standard')[0]
        d = tmp_base / name
        (d / 'A-review').mkdir(parents=True)
        raw = '\n'.join(json.dumps(e) for e in evs) + '\n'
        arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, d / 'A-review')
        st = arena.state_lane(s, pricing)
        assert st['usage_state'] != 'complete' and st['usage_complete'] is False, (name, st['usage_state'])
        assert st['usage_reason'], name
        if reason_kw:
            assert reason_kw in st['usage_reason'], (name, st['usage_reason'])

    # Prior compliant usage preserved on unfinished/failed follow-up turns.
    # (loop bodies above already asserted incomplete state; explicit sum retention below)
    # Huge int token in one turn does not break consume, and later valid turn is still accumulated.
    s_huge = arena.fresh(mode='standard')[0]
    dh = tmp_base / 'huge'
    (dh / 'A-review').mkdir(parents=True)
    huge_line = '{"type":"turn.completed","usage":{"input_tokens":' + str(10**400) + ',"cached_input_tokens":0,"output_tokens":10}}\n'
    good_line = json.dumps(dict(type='turn.completed', usage=dict(input_tokens=500, cached_input_tokens=100, output_tokens=40))) + '\n'
    arena.consume(SimpleNamespace(stdout=io.StringIO(huge_line + good_line)), s_huge, dh / 'A-review')
    assert s_huge['usage']['input_tokens'] == 500, s_huge['usage']
    st_h = arena.state_lane(s_huge, pricing)
    assert st_h['usage_state'] != 'complete' and st_h['usage_complete'] is False

    # Properly paired turn.started -> turn.completed IS complete.
    s_pair = arena.fresh(mode='standard')[0]
    dp = tmp_base / 'paired'
    (dp / 'A-review').mkdir(parents=True)
    pair_evs = [
        dict(type='turn.started'),
        dict(type='turn.completed', usage={'input_tokens': 1000, 'cached_input_tokens': 400, 'output_tokens': 200, 'reasoning_output_tokens': 50}),
    ]
    arena.consume(SimpleNamespace(stdout=io.StringIO('\n'.join(json.dumps(e) for e in pair_evs) + '\n')), s_pair, dp / 'A-review')
    st_p = arena.state_lane(s_pair, pricing)
    assert st_p['usage_state'] == 'complete' and st_p['cost_complete'] is True, st_p['usage_state']
    print('ok: strict per-turn integer/subset/lifecycle validation and huge-int resilience', flush=True)


if __name__ == '__main__':
    main()



if __name__ == '__main__':
    main()
