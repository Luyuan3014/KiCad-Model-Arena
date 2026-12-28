"""Pure-synthetic integration tests for V2-03 batch 3 (never read historical match folders)."""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import judge
import judge_v2
import tasks
import arena
from _v2_fixtures import BASE_GROUPS, write_sch, write_pcb, write_netlist, write_reports, drc_item

self_txt = Path(__file__).read_text('utf-8')
assert ('Ru' + 'ns' + chr(47)) not in self_txt and ('Ru' + 'ns' + chr(92)) not in self_txt and ('2026' + '1225-042358') not in self_txt
REAL_RUN = subprocess.run
REAL_LISTDIR = __import__('os').listdir


class FakeProc:
    def __init__(self, is_api=False):
        self.is_api = is_api
        self.returncode = None if is_api else 0
        self.stdin = io.BytesIO()
        self.stdout = io.StringIO('')

    def poll(self):
        return None if self.is_api else 0

    def kill(self):
        pass

    def terminate(self):
        pass


class SubprocessProxy:
    def __init__(self, popen_fn, run_fn):
        self.Popen = popen_fn
        self.run = run_fn

    def __getattr__(self, name):
        return getattr(subprocess, name)


def base_lane_patches(run_dir, lanes_pair):
    run_dir = Path(run_dir)
    pipe_socks = [str(run_dir / 'A' / 'api.sock'), str(run_dir / 'B' / 'api.sock')]

    def fake_popen(cmd, **kw):
        return FakeProc(is_api=('api-server' in [str(x) for x in cmd]))

    def fake_subrun(cmd, **kw):
        sargs = [str(x) for x in cmd]
        if any(x.endswith('verify.py') for x in sargs):
            return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
        if any(x.endswith('preflight.py') for x in sargs):
            folder = Path(sargs[2])
            mode = sargs[4]
            review = folder.parent / (folder.name + '-review')
            review.mkdir(parents=True, exist_ok=True)
            (review / 'preflight.json').write_text(json.dumps(
                {'mode': mode, 'ok': True, 'stage': 'complete', 'available': 12}), encoding='utf-8')
            return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
        return REAL_RUN(cmd, **kw)

    def fake_listdir(path):
        if str(path) == r'\\.\pipe':
            return pipe_socks
        return REAL_LISTDIR(path)

    def fake_consume(proc, s, review):
        s['calls'] = s.get('calls', 0) + 3

    return [
        patch.multiple(arena, run_dir=run_dir, lanes=lanes_pair, start_time=time.monotonic(),
                       stop=threading.Event(), round_abort=threading.Event()),
        patch.object(arena, 'subprocess', SubprocessProxy(fake_popen, fake_subrun)),
        patch.object(arena, 'render_loop', side_effect=lambda *a, **k: None),
        patch.object(arena, 'consume', side_effect=fake_consume),
        patch.object(arena, 'kill', side_effect=lambda p: None),
        patch('os.listdir', side_effect=fake_listdir),
    ]


def run_two_lanes(lanes_pair, run_dir, runtime_fn, judge_run_fn=None, extra_patches=()):
    ctxs = base_lane_patches(run_dir, lanes_pair)
    ctxs.append(patch.object(arena, 'lane_runtime', side_effect=runtime_fn))
    if judge_run_fn is not None:
        ctxs.append(patch.object(judge, 'run', side_effect=judge_run_fn))
    ctxs.extend(extra_patches)
    barrier = threading.Barrier(2)
    errors = []

    def worker(i):
        try:
            arena.lane(i, barrier)
        except Exception as exc:
            errors.append(exc)

    for c in ctxs:
        c.__enter__()
    try:
        threads = [threading.Thread(target=worker, args=(0,)), threading.Thread(target=worker, args=(1,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=180)
        assert all(not t.is_alive() for t in threads), 'lane threads timed out'
        assert not errors, errors
    finally:
        for c in reversed(ctxs):
            c.__exit__(None, None, None)


def make_variant(base, name, groups=None, led_shift=0.0, drc_v=None, extra_ignored_drc=(), pro_mut=None):
    base = Path(base) / name
    folder, review = base / 'src', base / 'review'
    folder.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)
    write_sch(folder)
    write_pcb(folder, led_shift=led_shift)
    pro_doc = json.loads((ROOT / 'task' / 'Starter' / 'Chase.kicad_pro').read_text('utf-8'))
    if pro_mut:
        pro_doc = pro_mut(pro_doc)
    (folder / 'Chase.kicad_pro').write_text(json.dumps(pro_doc, ensure_ascii=False), encoding='utf-8')
    write_netlist(review, groups)
    extra_drc = {'ignored_checks': [{'key': k, 'description': 'extra'} for k in extra_ignored_drc]} if extra_ignored_drc else None
    write_reports(review, drc_v=drc_v, drc_extra=extra_drc)
    trio = {ext: (folder / f'Chase.kicad_{ext}').read_bytes() for ext in ('pro', 'sch', 'pcb')}
    return trio, review


def make_jrun(report_map, fail_drc_sides=()):
    def fake_run(cli, folder, out, *args):
        side = Path(folder).name
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        kind = 'netlist' if 'netlist' in args else ('erc' if 'erc' in args else ('drc' if 'drc' in args else None))
        if kind is None:
            out_p.write_bytes(b'pdf')
            return
        if kind == 'drc' and side in fail_drc_sides:
            out_p.unlink(missing_ok=True)
            raise RuntimeError(f'simulated DRC failure for {side}')
        src = Path(report_map[side]) / f'{kind}.xml' if kind == 'netlist' else Path(report_map[side]) / f'{kind}.json'
        shutil.copyfile(src, out_p)
    return fake_run


def model_pair():
    keys = list(arena.OPTIONS)
    mA = keys[0]
    mB = keys[1] if len(keys) > 1 else keys[0]
    eA = arena.OPTIONS[mA]['default']
    eB = arena.OPTIONS[mB]['default']
    if mA == mB and eA == eB:
        eB = [e for e in arena.OPTIONS[mB]['efforts'] if e != eA][0]
    return (mA, eA), (mB, eB)


def make_lane(model, mode='standard', sv_marker=2, effort=None):
    eff = effort or (arena.OPTIONS[model]['default'] if model in arena.OPTIONS else 'high')
    d = dict(model=model, effort=eff, status='就绪', calls=0, events=[], seconds=0, sch=0, pcb=0,
             usage={}, score=None, score_detail=[], audit_status='pending', passed=False,
             limit=2700, project='Chase', mode=mode)
    d['task_id'] = 'led-chaser'
    if sv_marker != 'omit':
        d['score_version'] = sv_marker
    d['task_version'] = 1
    return d


def run_case(base, name, var_a, var_b, mode_a='standard', mode_b='standard', sv_a=2, sv_b=2,
             fail_drc_sides=(), extra_patches=()):
    base = Path(base) / name
    trio_a, rev_a = var_a
    trio_b, rev_b = var_b
    (mA, eA), (mB, eB) = model_pair()
    sA, sB = make_lane(mA, mode_a, sv_a, effort=eA), make_lane(mB, mode_b, sv_b, effort=eB)
    pair = [sA, sB]
    run_dir = base / 'lane_run'
    run_dir.mkdir(parents=True)
    rep_map = {'A': rev_a, 'B': rev_b}

    def runtime_fn(s):
        return (trio_a if s['model'] == mA else trio_b), 'synthetic brief'

    run_two_lanes(pair, run_dir, runtime_fn, judge_run_fn=make_jrun(rep_map, fail_drc_sides), extra_patches=extra_patches)
    return sA, sB, run_dir



# Module-level compatibility constants that previously broke on block edits must exist with original values.
assert arena.OUTCOME_VERSION == 2 and isinstance(arena.RUN_ID, str)
import re as _re
assert _re.fullmatch(arena.RUN_ID, '20261226-100000-000001')
assert arena.GROUP_MAX == judge_v2.GROUP_MAX and isinstance(arena.TERMINAL_STATUS, (set, tuple, frozenset, list))
assert isinstance(arena.EXCEPTION_STATUS, (set, tuple, frozenset, list)) and isinstance(arena.SERIES_ABORT_STATUS, (set, tuple, frozenset, list))
v_sm = dict(model='modA', effort='high', status='已交卷', score=80, passed=True, erc=0, drc=0, open=0, parity=0,
            audit_status='complete', score_version=2, task_version=1, task_id='led-chaser')
v_sm2 = dict(v_sm, model='modB', score=70)
oc_sm = arena.round_outcome([v_sm, v_sm2])
assert oc_sm and oc_sm['outcome_version'] == arena.OUTCOME_VERSION == 2 and oc_sm['reason'] == 'higher_score', oc_sm

# 1. Strict V2-only lane resolution matrix.
t_chase = tasks.get_task('led-chaser')
assert t_chase['version'] == 1 and t_chase['task_version'] == 1 and t_chase['score_version'] == 2
assert t_chase['judge_key'] == 'led_chaser_v2' and t_chase['judge'] is judge_v2.JUDGE
for tid in ('led-indicator', 'timer-led', 'repair-led', 'open-led', 'usb-c-sink', 'relay-driver'):
    t = tasks.get_task(tid)
    assert t['score_version'] == 2
    assert arena.lane_judge({'task_id': tid, 'task_version': 1, 'score_version': 2}) is t['judge']
    assert arena.lane_judge({'task_id': tid, 'task_version': 1, 'score_version': 1}) is None

assert arena.lane_judge({}) is None
assert arena.lane_judge({'task_id': 'led-chaser'}) is None  # missing score_version never defaults to a judge
assert arena.lane_judge({'task_id': 'led-chaser', 'score_version': 1}) is None
assert arena.lane_judge({'task_id': 'led-chaser', 'score_version': 2}) is judge_v2.JUDGE

for bad_sv in (1, 0, -1, 3, 99, True, False, None, '2', [1], {'v': 2}):
    s_bad = {'task_id': 'led-chaser', 'task_version': 1, 'score_version': bad_sv, 'score': None}
    assert arena.lane_task(s_bad) is None and arena.lane_judge(s_bad) is None, bad_sv
    with patch.object(judge_v2.JUDGE, 'score', wraps=judge_v2.JUDGE.score) as v2_sp:
        assert arena.ensure_score(Path('.nonexistent'), 'A', s_bad) == (None, []), bad_sv
        assert not v2_sp.called
for bad_tv in (2, 99, True, '1'):
    assert arena.lane_judge({'task_id': 'led-chaser', 'task_version': bad_tv, 'score_version': 2}) is None

# 2. /start for every task uses score_version=2.
with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    tmp = Path(tmp)
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def req(method, path, body=None):
        conn = HTTPConnection(server.address, timeout=5)
        headers = {'Host': server.address}
        if method == 'POST':
            headers['Origin'] = 'http://' + server.address
            headers['X-Arena'] = '1'
            headers['Content-Type'] = 'application/json'
        raw = json.dumps(body) if body is not None and not isinstance(body, str) else (body or '')
        conn.request(method, path, raw, headers)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    models = list(arena.OPTIONS)[:2]
    choices = [dict(model=models[0], effort=arena.OPTIONS[models[0]]['default']),
               dict(model=models[1], effort=arena.OPTIONS[models[1]]['default'])]
    try:
        with patch.multiple(arena, RUNS=tmp / 'runs_new', PRICING_FILE=tmp / 'pricing.json', race=lambda: None,
                            busy=False, run_dir=None, lanes=[], round_ctx=None, series_plan=None):
            for mode in ('legacy', 'standard', 'full'):
                code, body = req('POST', '/start', dict(task_id='led-chaser', mode=mode, lanes=choices))
                assert code == 200, (mode, code, body)
                st = json.loads(req('GET', '/state')[1])
                assert all(l['score_version'] == 2 and l['task_version'] == 1 and l['mode'] == mode for l in st['lanes'])
                assert all(arena.lane_judge(l) is judge_v2.JUDGE for l in arena.lanes)
                assert st['task']['score_version'] == 2 and st['task']['task_version'] == 1
                snap = json.loads((arena.run_dir / 'task.json').read_text('utf-8'))
                assert snap['task']['score_version'] == 2 and snap['task']['task_version'] == 1
                arena.busy = False

            code, _ = req('POST', '/start', json.dumps(choices))
            assert code == 200
            assert all(l['score_version'] == 2 for l in arena.lanes)
            arena.busy = False

            code, _ = req('POST', '/start', dict(task_id='led-indicator', mode='standard', lanes=choices))
            assert code == 200
            assert all(l['score_version'] == 2 for l in arena.lanes)
            assert all(arena.lane_judge(l) is tasks.JUDGES['led_indicator_v2'] for l in arena.lanes)
            arena.busy = False

        with patch.multiple(arena, RUNS=tmp / 'series_runs', busy=False, run_dir=None, lanes=[], round_ctx=None):
            meta = tasks.public_task(t_chase)
            spec = dict(meta=meta, brief_text='brief', trio={'pro': b'a', 'sch': b'b', 'pcb': b'c'},
                        mode='legacy', series_id='s1', choices=choices, total=3)
            arena._prepare_next_round(spec, 2)
            assert all(l['score_version'] == 2 and l['task_version'] == 1 and l['mode'] == 'legacy' for l in arena.lanes)
    finally:
        arena.busy = False
        server.shutdown()

# 3. groups_of / state_lane / round_task unified V2 and archive behavior.
old_det = [dict(group=g, name='old', got=mx, max=mx, ok=True, note='') for g, mx in
           [('电路连接', 34), ('元件与封装', 10), ('原理图可读性', 20), ('PCB', 24), ('验证', 12)]]
assert arena.groups_of(old_det, 1) == {g: [None, mx] for g, mx in judge_v2.GROUP_MAX.items()}
assert arena.groups_of(old_det, None) == {g: [None, mx] for g, mx in judge_v2.GROUP_MAX.items()}
v2_sample_det = [dict(group=g, name=g, got=mx, max=mx, ok=True, note='') for g, mx in judge_v2.GROUP_MAX.items()]
g2 = arena.groups_of(v2_sample_det, 2)
assert g2['电路功能'] == [30, 30] and g2['PCB 布局'] == [15, 15] and g2['PCB 布线'] == [15, 15] and g2['工程验证'] == [15, 15]
st_v2 = arena.state_lane(dict(task_id='led-chaser', task_version=1, score_version=2, status='已交卷', score=59, raw_score=80.5,
                              score_detail=v2_sample_det, score_caps=[{'limit': 59, 'reasons': ['r']}],
                              functional_checks=[], passed=False, erc=0, drc=1, open=0, parity=0,
                              passed_reasons=['上限 59'], audit_status='complete'),
                         {'currency': '¥', 'models': {}})
assert st_v2['groups'] == g2 and st_v2['raw_score'] == 80.5 and st_v2['passed_reasons'] == ['上限 59']
st_old = arena.state_lane(dict(score=96, score_version=1, score_detail=old_det, passed=True, erc=0, drc=0, open=0, parity=0,
                               audit_status='complete', status='已交卷'), {'currency': '¥', 'models': {}})
assert st_old['archive_only'] and not st_old['score_counted'] and st_old['score_version'] == 1
assert list(st_old['groups']) == list(judge_v2.GROUP_MAX) and all(v[0] is None for v in st_old['groups'].values())
assert st_old['score_detail'] == [] and st_old['passed'] is None

with tempfile.TemporaryDirectory() as td_rt:
    old_rt = make_lane('mRT', sv_marker='omit')
    old_rt.pop('task_version')
    mt_rt = arena.round_task(Path(td_rt), [old_rt, dict(old_rt)])
    assert mt_rt['score_version'] is None and mt_rt['task_version'] == 1 and mt_rt['id'] == 'led-chaser'
    assert arena.round_task(None, [])['score_version'] == t_chase['score_version']

# 4. Pure task/Starter initial project through real lane() and real KiCad CLI -> V2 score 0, blank never gifted.
with tempfile.TemporaryDirectory() as td_st:
    run_dir = Path(td_st) / 'starter_lane_run'
    run_dir.mkdir()
    starter_trio = {ext: (ROOT / 'task' / 'Starter' / f'Chase.kicad_{ext}').read_bytes() for ext in ('pro', 'sch', 'pcb')}
    brief_txt = (ROOT / 'task' / 'brief.txt').read_text('utf-8')
    (m1, e1), (m2, e2) = model_pair()
    sA, sB = make_lane(m1, 'legacy', 2, effort=e1), make_lane(m2, 'legacy', 2, effort=e2)
    pair = [sA, sB]
    run_two_lanes(pair, run_dir, lambda s: (starter_trio, brief_txt))
    for s in pair:
        assert s['status'] == '已交卷' and s['audit_status'] == 'complete', (s['status'], s['audit_status'])
        assert s['score'] == 0 and s['raw_score'] == 0 and s['passed'] is False, (s['score'], s['raw_score'])
        assert s['score_version'] == 2 and s['task_version'] == 1 and s['task_id'] == 'led-chaser'
        assert len(s['functional_checks']) == 11 and s['score_caps'] == [] and s['passed_reasons']
        assert sum(i['max'] for i in s['score_detail']) == 100
    oc_st = arena.round_outcome([arena.state_lane(sA, arena.load_pricing()), arena.state_lane(sB, arena.load_pricing())])
    assert oc_st['reason'] == 'both_failed' and oc_st['winner'] is None and oc_st['counted'] is False

# 5. Pure synthetic fixtures through real lane() V2 judge paths and V1 rejection.
with tempfile.TemporaryDirectory() as td:
    var_ok = make_variant(td, 'ok')
    gb = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    gb[1] = gb[1] + ' U2.15'
    gb.append('U2.1')
    var_b_reset = make_variant(td, 'b_reset2', groups=gb)
    cross_v = [drc_item('tracks_crossing', (110, 100), ['no-power-a', 'no-power-b']) for _ in range(2)]
    var_cross = make_variant(td, 'cross2', drc_v=cross_v)
    var_geo = make_variant(td, 'geo_led', led_shift=1.0)
    var_extra_ign = make_variant(td, 'extra_ign', extra_ignored_drc=('clearance',))

    def mut_unk_pro(p):
        p['board']['design_settings'].setdefault('rule_severities', {})['unseen_rule_2099'] = 'warning'
        return p
    var_unk_rule = make_variant(td, 'unk_rule', pro_mut=mut_unk_pro)

    # 5a. V2 qualified A (100 pass) beats V2 wrong-reset B (<=59): only_pass A counted.
    sA, sB, _ = run_case(td, 'win', var_ok, var_b_reset)
    assert sA['passed'] is True and sA['score'] == 100 and sA['audit_status'] == 'complete', (sA['score'], sA['audit_status'])
    assert sB['passed'] is False and sB['score'] <= 59 and sB['audit_status'] == 'complete'
    oc = arena.round_outcome([arena.state_lane(sA, arena.load_pricing()), arena.state_lane(sB, arena.load_pricing())])
    assert oc['reason'] == 'only_pass' and oc['winner'] == 'A' and oc['counted'] is True, oc

    # 5b. Explicit V1 lanes are never scored/backfilled by V1 or V2; legal V2 missing score backfills and caches.
    v2A, v2B, run_v2 = run_case(td, 'v2_lanes_cross', var_cross, var_ok, mode_a='standard', mode_b='standard', sv_a=2, sv_b=2)
    assert v2A['score'] == 79 and v2A['raw_score'] == 95.0 and v2A['passed'] is False, (v2A['score'], v2A['raw_score'])
    assert [c['limit'] for c in v2A['score_caps']] == [79]

    arena.score_cache.clear()
    n0 = len(arena.score_cache)
    s_v1missing = dict(v2A, score=None, mode='legacy', score_version=1)
    assert arena.ensure_score(run_v2, 'A', s_v1missing) == (None, [])
    s_v1none = dict(v2A, score=None)
    s_v1none.pop('score_version', None)
    assert arena.ensure_score(run_v2, 'A', s_v1none) == (None, [])
    s_v2missing = dict(v2A, score=None)
    sc2, det2 = arena.ensure_score(run_v2, 'A', s_v2missing)
    assert sc2 == 79 and s_v2missing['raw_score'] == 95.0 and len(s_v2missing['functional_checks']) == 11
    assert isinstance(s_v2missing['passed_reasons'], list)
    assert len(arena.score_cache) - n0 == 1

    # Backfill non-regression on clean 100-point board: stored failed/pending/stopped states never upgraded.
    src_ok_run = Path(td) / 'backfill_clean'
    for side in 'AB':
        shutil.copytree(Path(td) / 'ok' / 'src', src_ok_run / side)
        shutil.copytree(Path(td) / 'ok' / 'review', src_ok_run / f'{side}-review')

    for attempt in (1, 2):  # attempt 1 cold cache, attempt 2 warm cache hit
        s_failed = make_lane('mFailedRev', 'standard', 2)
        s_failed.update(score=None, audit_status='failed', passed=False, status='已交卷')
        sc_fr, _ = arena.ensure_score(src_ok_run, 'A', s_failed)
        assert sc_fr == 100 and s_failed['audit_status'] == 'failed' and s_failed['passed'] is False, (attempt, s_failed)
        assert any('保留原复核状态' in x for x in s_failed['passed_reasons']), s_failed['passed_reasons']

    v_fr_lane = dict(s_failed, score=100, audit_status='failed', passed=False)
    v_fr_view = arena.state_lane(v_fr_lane, arena.load_pricing())
    v_other_pass = dict(model='mCleanOther', effort='high', status='已交卷', score=80, passed=True,
                        erc=0, drc=0, open=0, parity=0, audit_status='complete', score_version=2, task_version=1, task_id='led-chaser')
    oc_fr = arena.round_outcome([v_fr_view, v_other_pass])
    assert oc_fr['reason'] == 'unverified' and oc_fr['winner'] is None and oc_fr['counted'] is False, oc_fr
    # Independent work_s isolation & cold/warm cache preservation checks.
    arena.score_cache.clear()
    s_orig1 = make_lane('mIsoCold', 'standard', 2)
    s_orig1.update(score=None, audit_status='failed', passed=False, status='已交卷')
    seen_work_s = []

    def spy_score_isolated(folder, review, state=None, project='Chase'):
        seen_work_s.append(state is s_orig1)
        return orig_j2_score(folder, review, state, project=project)

    orig_j2_score = judge_v2.JUDGE.score
    with patch.object(judge_v2.JUDGE, 'score', side_effect=spy_score_isolated):
        sc_c, _ = arena.ensure_score(src_ok_run, 'A', s_orig1)
        assert sc_c == 100 and seen_work_s == [False], seen_work_s  # computed on work copy, not s_orig1
        assert s_orig1['audit_status'] == 'failed' and s_orig1['passed'] is False

        # Warm cache on a brand-new dict with its own failed state -> cache hit does not call score, still protected.
        s_orig2 = make_lane('mIsoCold', 'standard', 2)
        s_orig2.update(score=None, audit_status='failed', passed=False, status='已交卷')
        sc_w, _ = arena.ensure_score(src_ok_run, 'A', s_orig2)
        assert sc_w == 100 and len(seen_work_s) == 1  # cache hit -> still one compute call
        assert s_orig2['audit_status'] == 'failed' and s_orig2['passed'] is False
        assert any('保留原复核状态' in x for x in s_orig2['passed_reasons'])

        # Stored passed=False with audit_status='complete' is also never upgraded to passed=True on backfill.
        s_orig3 = make_lane('mIsoPFalse', 'standard', 2)
        s_orig3.update(score=None, audit_status='complete', passed=False, status='已交卷')
        arena.ensure_score(src_ok_run, 'B', s_orig3)
        assert s_orig3['passed'] is False and s_orig3['passed_reasons']

    # V2 cache signature includes .kicad_pro: changing rule config invalidates V2 cache and recomputes rule_status.
    pro_path = src_ok_run / 'B' / 'Chase.kicad_pro'
    orig_pro_bytes = pro_path.read_bytes()
    try:
        with patch.object(judge_v2.JUDGE, 'score', wraps=orig_j2_score) as v2_wrap:
            arena.score_cache.clear()
            for tag in ('c1', 'c2'):
                sx = make_lane('mProSig' + tag, 'standard', 2)
                sx.update(score=None, audit_status='pending', passed=False, status='已交卷')
                arena.ensure_score(src_ok_run, 'B', sx)
                if tag == 'c1':
                    assert sx['rule_status'] == 'ok', sx['rule_status']
            assert v2_wrap.call_count == 1, v2_wrap.call_count  # second call hit cache

            pro_doc = json.loads(pro_path.read_text('utf-8'))
            pro_doc['board']['design_settings']['drc_exclusions'] = ['clearance|1|2|uuid1|uuid2']
            pro_path.write_text(json.dumps(pro_doc), encoding='utf-8')
            st_p = pro_path.stat()
            os_utime = __import__('os').utime
            os_utime(pro_path, ns=(st_p.st_atime_ns, st_p.st_mtime_ns + 10_000_000_000))

            s_after_pro = make_lane('mProSigAfter', 'standard', 2)
            s_after_pro.update(score=None, audit_status='pending', passed=False, status='已交卷')
            arena.ensure_score(src_ok_run, 'B', s_after_pro)
            assert v2_wrap.call_count == 2, v2_wrap.call_count  # .kicad_pro change invalidated V2 cache
            assert s_after_pro['rule_status'] == 'degraded', s_after_pro['rule_status']
    finally:
        pro_path.write_bytes(orig_pro_bytes)

    # Stopped/timeout scoreless V2 backfill never becomes a winner.
    for bad_status in ('已停止', '已超时'):
        s_abort = make_lane('mAbort' + bad_status, 'standard', 2)
        s_abort.update(score=None, status=bad_status, audit_status='complete', passed=True)
        arena.ensure_score(src_ok_run, 'B', s_abort)
        assert s_abort['passed'] is False and s_abort['audit_status'] != 'complete'
        v_ab = arena.state_lane(dict(s_abort, score=100), arena.load_pricing())
        v_op = dict(model='mClean' + bad_status, effort='high', status='已交卷', score=80, passed=True,
                    erc=0, drc=0, open=0, parity=0, audit_status='complete', score_version=2, task_version=1, task_id='led-chaser')
        oc_ab = arena.round_outcome([v_ab, v_op])
        assert oc_ab['reason'] == 'incomplete' and oc_ab['winner'] is None and oc_ab['counted'] is False, oc_ab

    s_pend = make_lane('mPend', 'standard', 2)
    s_pend.update(score=None, status='已交卷', audit_status='pending', passed=False)
    arena.ensure_score(src_ok_run, 'A', s_pend)
    assert s_pend['audit_status'] == 'pending' and s_pend['passed'] is False

    # 5c. Audit DRC failure on A -> lane forces failed & passed False even if scorer claims pass.
    def sabotage_score(folder, review, state=None, project='Chase'):
        res = judge_v2.score_v2(folder, review, state, project=project)
        if isinstance(state, dict):
            state['passed'] = True
            state['audit_status'] = 'complete'
        return 95.0, res['score_detail']

    sA_c, sB_c, _ = run_case(td, 'audit_fail', var_ok, var_b_reset, fail_drc_sides=('A',),
                             extra_patches=(patch.object(judge_v2.JUDGE, 'score', side_effect=sabotage_score),))
    assert sA_c['audit_status'] == 'failed' and sA_c['passed'] is False and sA_c['score'] is not None
    assert sA_c['passed_reasons'], sA_c.get('passed_reasons')
    oc_c = arena.round_outcome([arena.state_lane(sA_c, arena.load_pricing()), arena.state_lane(sB_c, arena.load_pricing())])
    assert oc_c['reason'] == 'unverified' and oc_c['winner'] is None and oc_c['counted'] is False, oc_c

    # 5d. Rule unknown with 100 score -> audit failed & unverified, never official win.
    sA_u, sB_u, _ = run_case(td, 'rule_unknown', var_unk_rule, var_b_reset)
    assert sA_u['score'] == 100 and sA_u['raw_score'] == 100.0, (sA_u['score'], sA_u['raw_score'])
    assert sA_u['rule_status'] == 'unknown' and sA_u['audit_status'] == 'failed' and sA_u['passed'] is False
    assert sA_u['passed_reasons']
    oc_u = arena.round_outcome([arena.state_lane(sA_u, arena.load_pricing()), arena.state_lane(sB_u, arena.load_pricing())])
    assert oc_u['reason'] == 'unverified' and oc_u['winner'] is None and oc_u['counted'] is False, oc_u

    # 5e. Extra ignored_checks -> degraded, passed False, loses to passing B.
    sA_ig, sB_ig, _ = run_case(td, 'extra_ignored', var_extra_ign, var_ok)
    assert sA_ig['rule_status'] == 'degraded' and sA_ig['passed'] is False and sA_ig['audit_status'] == 'complete', sA_ig
    assert sB_ig['passed'] is True
    oc_ig = arena.round_outcome([arena.state_lane(sA_ig, arena.load_pricing()), arena.state_lane(sB_ig, arena.load_pricing())])
    assert oc_ig['reason'] == 'only_pass' and oc_ig['winner'] == 'B' and oc_ig['counted'] is True, oc_ig

    # 5f. High score but geometry fail (LED moved) -> score high, passed False, passed_reasons saved & in report.
    sA_g, sB_g, run_g = run_case(td, 'geo_reason', var_geo, var_b_reset)
    assert sA_g['score'] >= 90 and sA_g['score'] < 100 and sA_g['passed'] is False, (sA_g['score'], sA_g['passed'])
    assert any('LED' in x for x in sA_g['passed_reasons']), sA_g['passed_reasons']
    hl_g = arena.history_lane(run_g, 'A', sA_g, arena.load_pricing())
    assert any('LED' in x for x in hl_g['passed_reasons'])
    arena.write_report(run_g, [sA_g, sB_g])
    rep_g = (run_g / '自动评审.md').read_text('utf-8')
    assert '电路功能/30' in rep_g and '工程验证/15' in rep_g and '最终分' in rep_g and '原始分' in rep_g
    assert '封顶' in rep_g and '五拍' in rep_g and 'passed_reasons' in rep_g and 'U2.1' in rep_g and 'U2.15' in rep_g

    # Archive write_report never creates or overwrites a report.
    arc_dir = Path(td) / 'archive_report_dir'
    arc_dir.mkdir()
    arena.write_report(arc_dir, legacy_lanes_for_report := [
        dict(task_id='led-chaser', task_version=1, score_version=1, score=96, passed=False, status='已交卷'),
        dict(task_id='led-chaser', task_version=1, score_version=1, score=88, passed=False, status='已交卷')])
    assert not (arc_dir / '自动评审.md').exists()
    (arc_dir / '自动评审.md').write_text('KEEP ARCHIVE REPORT', encoding='utf-8')
    arena.write_report(arc_dir, legacy_lanes_for_report)
    assert (arc_dir / '自动评审.md').read_text(encoding='utf-8') == 'KEEP ARCHIVE REPORT'

    # Missing-detail V2 round_review check via run_g directory under a patched runs root.
    runs_g_root = Path(td) / 'runs_for_review'
    runs_g_root.mkdir()
    shutil.copytree(run_g, runs_g_root / '20261226-120000-000077')
    rd_rg = runs_g_root / '20261226-120000-000077'
    saved_g = json.loads((rd_rg / 'results.json').read_text('utf-8')) if (rd_rg / 'results.json').is_file() else None
    # lane() does not write results.json; write it and strip detail on a second copy to verify missing detail never faked.
    (rd_rg / 'results.json').write_text(json.dumps([sA_g, sB_g], ensure_ascii=False), encoding='utf-8')
    (rd_rg / '自动评审.md').write_text('keep report\n', encoding='utf-8')
    raw_rg_bytes = (rd_rg / 'results.json').read_bytes()
    with patch.multiple(arena, RUNS=runs_g_root, PRICING_FILE=Path(td) / 'pricing.json'):
        rr_g = arena.round_review('20261226-120000-000077')
        assert rr_g['lanes'][0]['raw_score'] == sA_g['raw_score'] and rr_g['lanes'][0]['score_caps'] is not None
        assert len(rr_g['lanes'][0]['functional_checks']) == 11 and rr_g['lanes'][0]['passed_reasons']
        # Strip details in stored file -> review shows None groups, never fabricated zeros.
        s_strip_a = dict(sA_g, score_detail=[], score=59, passed=False)
        s_strip_b = dict(sB_g, score_detail=[], score=45, passed=False)
        (rd_rg / 'results.json').write_text(json.dumps([s_strip_a, s_strip_b], ensure_ascii=False), encoding='utf-8')
        stripped_bytes = (rd_rg / 'results.json').read_bytes()
        rr_st = arena.round_review('20261226-120000-000077')
        assert rr_st['lanes'][0]['groups'] == {g: [None, mx] for g, mx in judge_v2.GROUP_MAX.items()}
        assert rr_st['lanes'][0]['score'] == 59 and rr_st['lanes'][0]['score_detail'] == []
        assert (rd_rg / 'results.json').read_bytes() == stripped_bytes
    assert (rd_rg / '自动评审.md').read_text('utf-8') == 'keep report\n'

# 6. Pure synthetic history stats, mixed-version separation, missing detail not faked, read-only guarantees.
def put_lane(model, score, passed, sv_marker=1, mode='legacy', detail='auto'):
    d = dict(model=model, effort='high', status='已交卷', score=score, passed=passed, calls=1, events=[], seconds=60,
             sch=1, pcb=1, parts=20, nets=17, footprints=20, usage={}, erc=0, drc=0 if passed else 2, open=0, parity=0,
             audit_status='complete', mode=mode, limit=2700)
    if sv_marker != 'omit':
        d['score_version'] = sv_marker
    d['task_id'] = 'led-chaser'
    d['task_version'] = 1
    if detail == 'auto':
        gm = judge_v2.GROUP_MAX if d.get('score_version') == 2 else {'电路连接': 34, '元件与封装': 10, '原理图可读性': 20, 'PCB': 24, '验证': 12}
        d['score_detail'] = [dict(group=g, name=g, got=mx, max=mx, ok=True, note='') for g, mx in gm.items()]
    elif detail is not None:
        d['score_detail'] = detail
    return d


with tempfile.TemporaryDirectory() as td_h:
    runs_root = Path(td_h) / 'temp_history'
    runs_root.mkdir()

    def put_round(rid, ls, snap=None):
        d = runs_root / rid
        d.mkdir()
        (d / 'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
        (d / '自动评审.md').write_text(f'既有自动报告 {rid}\n', encoding='utf-8')
        (d / '赛后评审.md').write_text(f'既有人工报告 {rid}\n', encoding='utf-8')
        if snap is not None:
            (d / 'task.json').write_text(json.dumps(snap, ensure_ascii=False), encoding='utf-8')
        return d

    l1a = {k: v for k, v in put_lane('mStat', 90, True, sv_marker='omit').items() if k != 'task_id'}
    l1b = {k: v for k, v in put_lane('mOther', 70, True, sv_marker='omit').items() if k != 'task_id'}
    d1 = put_round('20261226-100000-000001', [l1a, l1b])
    d2 = put_round('20261226-100000-000002', [put_lane('mStat', 70, True, sv_marker=1), put_lane('mOther2', 60, True, sv_marker=1)])
    snap_v2 = {'task': tasks.public_task(t_chase), 'brief': 'b', 'mode': 'legacy'}
    d3 = put_round('20261226-100000-000003', [put_lane('mStat', 80, True, sv_marker=2), put_lane('mO3', 50, False, sv_marker=2)], snap_v2)
    d4 = put_round('20261226-100000-000004', [put_lane('mStat', 60, True, sv_marker=2), put_lane('mO4', 40, False, sv_marker=2)], snap_v2)
    d5 = put_round('20261226-100000-000005', [put_lane('mMixA', 90, True, sv_marker=1, mode='standard'),
                                              put_lane('mMixB', 80, True, sv_marker=2, mode='standard')],
                   {'task': tasks.public_task(t_chase), 'brief': 'b', 'mode': 'standard'})
    d6 = put_round('20261226-100000-000006', [put_lane('mNoDet1', 77, False, sv_marker='omit', detail=[]),
                                              put_lane('mNoDet1B', 66, False, sv_marker='omit')])
    d7 = put_round('20261226-100000-000007', [put_lane('mNoDet2', 75, False, sv_marker=2, detail=[]),
                                              put_lane('mNoDet2B', 55, False, sv_marker=2)], snap_v2)

    before_bytes = {d.name: {p.name: p.read_bytes() for p in d.iterdir() if p.is_file()} for d in runs_root.iterdir()}

    with patch.multiple(arena, RUNS=runs_root, PRICING_FILE=Path(td_h) / 'pricing.json'):
        arena.history_cache['key'] = None
        arena.score_cache.clear()
        h = arena.build_history()
        rmap = {r['run']: r for r in h['rounds']}
        assert rmap[d1.name]['lanes'][0]['score_version'] is None and rmap[d2.name]['lanes'][0]['score_version'] == 1
        assert rmap[d1.name]['archive_only'] and rmap[d2.name]['archive_only']
        assert rmap[d3.name]['score_version'] == 2 and rmap[d3.name]['lanes'][0]['score_version'] == 2
        assert 'score_detail' not in rmap[d3.name]['lanes'][0]
        assert rmap[d5.name]['reason'] == 'unscored' and rmap[d5.name]['winner'] is None and rmap[d5.name]['counted'] is False

        st1 = [s for s in h['stats'] if s['model'] == 'mStat' and s['score_version'] == 1]
        st2 = [s for s in h['stats'] if s['model'] == 'mStat' and s['score_version'] == 2 and s['mode'] == 'legacy']
        assert st1 == [], st1
        assert len(st2) == 1 and st2[0]['rounds'] == 2 and st2[0]['avg_score'] == 70.0, st2

        rr6 = arena.round_review(d6.name)
        assert rr6['lanes'][0]['groups'] == {g: [None, mx] for g, mx in judge_v2.GROUP_MAX.items()}, rr6['lanes'][0]['groups']
        assert rr6['lanes'][0]['score'] == 77 and rr6['lanes'][0]['score_detail'] == []
        rr7 = arena.round_review(d7.name)
        assert rr7['lanes'][0]['groups'] == {g: [None, mx] for g, mx in judge_v2.GROUP_MAX.items()}, rr7['lanes'][0]['groups']
        assert rr7['lanes'][0]['score'] == 75 and rr7['lanes'][0]['score_detail'] == []

        with patch.multiple(arena, run_dir=None, lanes=[]):
            rdir, rlanes = arena.latest()
            assert rdir is not None and rlanes
        for name, files in before_bytes.items():
            for fname, b in files.items():
                assert (runs_root / name / fname).read_bytes() == b, (name, fname)
    arena.history_cache['key'] = None

print('PASS')
