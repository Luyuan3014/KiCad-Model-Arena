"""Offline checks for /history single-attempt attempts and per-task stats boards."""
import json, math, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks

TASK = tasks.get_task('led-chaser')
TASK2 = tasks.get_task('timer-led')
SV = arena.SCORE_VERSION
EXPECTED_ATTEMPT_KEYS = {
    'run', 'side', 'model', 'effort', 'name', 'task_id', 'task_version', 'score_version', 'limit',
    'task_title', 'task_difficulty', 'task_level', 'score', 'passed', 'seconds', 'cost',
}
assert len(EXPECTED_ATTEMPT_KEYS) == 16


def lane_rec(model, score=80, passed=True, effort='high', task_id='led-chaser', **kw):
    t = tasks.get_task(task_id)
    d = dict(
        model=model, effort=effort, status='已交卷', calls=5, events=[], seconds=120,
        sch=1, pcb=1, parts=t['parts'], nets=t['nets'], footprints=t['parts'],
        erc=0, drc=0 if passed else 3, open=0, parity=0, warns=0,
        passed=passed, score=score,
        score_detail=[dict(group='验证', name='ERC', got=4, max=4, ok=True, note='ok')],
        usage=dict(input_tokens=10000, cached_input_tokens=2000, output_tokens=1000, reasoning_output_tokens=100),
        audit_status='complete', task_id=task_id, task_version=t['version'],
        score_version=SV, limit=t['limit'],
    )
    d.update(kw)
    return d


def write_round(runs_dir, rid, lanes):
    folder = runs_dir/rid
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'results.json').write_text(json.dumps(lanes, ensure_ascii=False), encoding='utf-8')
    (folder/'自动评审.md').write_text('offline report\n', encoding='utf-8')
    return folder


def get_history(server_address):
    conn = HTTPConnection(server_address, timeout=15)
    try:
        conn.request('GET', '/history')
        res = conn.getresponse()
        raw = res.read()
        assert res.status == 200, (res.status, raw[:300])
        return json.loads(raw.decode('utf-8'))
    finally:
        conn.close()


def clear_caches():
    arena.score_cache.clear()
    with arena.history_cache_lock:
        arena.history_cache['key'] = None
        arena.history_cache['data'] = None


def check_attempt_contract(h):
    rmap = {r['run']: r for r in h['rounds']}
    for a in h['attempts']:
        assert set(a) == EXPECTED_ATTEMPT_KEYS, sorted(a)
        assert isinstance(a['run'], str) and a['side'] in ('A', 'B')
        assert a['passed'] is None or isinstance(a['passed'], bool)
        for k in ('score', 'cost', 'seconds'):
            v = a[k]
            assert v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)), (k, a)
        r = rmap[a['run']]
        v = r['lanes'][0 if a['side'] == 'A' else 1]
        assert not r['archive_only'] and not v['archive_only'] and v['score_counted'] is True
        assert v['score_version'] == SV and a['score_version'] == SV
        assert a['model'] == v['model'] and a['effort'] == v['effort']
        assert a['task_id'] == v['task_id'] and a['task_version'] == v['task_version'] and a['limit'] == v['limit']
        assert a['score'] == v['score'] and a['cost'] == v['cost'] and a['seconds'] == v['seconds']
        assert a['passed'] == v['passed']
        assert (a['task_title'], a['task_difficulty'], a['task_level']) == (r['task_title'], r['task_difficulty'], r['task_level'])
        assert a['name'] == (arena.OPTIONS.get(a['model'], {}).get('name') or a['model'])


R1 = '20261201-100000-000101'
R2 = '20261202-100000-000102'
R3 = '20261203-100000-000103'
R4 = '20261204-100000-000104'
R5 = '20261205-100000-000105'
R6 = '20261206-100000-000106'
R7 = '20261207-100000-000107'
R8 = '20261208-100000-000108'
R9 = '20261209-100000-000109'
R10 = '20261210-100000-000110'
R11 = '20261211-100000-000111'
R12 = '20261212-100000-000112'

with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tmp_path = Path(tmp)
    pricing_path = tmp_path/'pricing.json'
    pricing_path.write_text(json.dumps({
        'currency': '¥', 'models': {'m_named': {'input': 2, 'cached': 0.5, 'output': 10}},
    }), encoding='utf-8')
    try:
        with patch.multiple(arena, PRICING_FILE=pricing_path, race=lambda: None, run_dir=None, lanes=[], busy=False, round_ctx=None):
            with patch.dict(arena.OPTIONS, {'m_named': dict(name='命名模型', efforts=['high'], default='high')}):
                # 1. attempts: contract, inclusion/exclusion and full within-group ordering over HTTP.
                runs1 = tmp_path/'runs_attempts'
                g1_limit = 910001

                def g1(model, score, passed, seconds):
                    return lane_rec(model, score, passed, seconds=seconds, limit=g1_limit)

                write_round(runs1, R1, [g1('m_aaa', 90, True, 50), g1('m_bbb', 90, True, 50)])
                write_round(runs1, R2, [g1('m_zzz', 90, True, 50), g1('m_yyy', 90, True, 50)])
                write_round(runs1, R3, [g1('m_s20', 90, True, 20), g1('m_s95', 95, True, 200)])
                write_round(runs1, R4, [g1('m_f100', 100, False, 10), g1('m_p10', 10, True, 10)])
                write_round(runs1, R5, [g1('m_f15', 60, False, 15), g1('m_f10', 60, False, 10)])
                write_round(runs1, R6, [g1('m_80_40', 80, True, 40), g1('m_80_0a', 80, True, 0)])
                write_round(runs1, R7, [g1('m_80_none', 80, True, None), g1('m_80_neg', 80, True, -5)])
                write_round(runs1, R8, [
                    lane_rec('m_named', 99, True, seconds=1, limit=910002),
                    lane_rec('m_limit2_b', 88, True, seconds=2, limit=910002),
                ])
                write_round(runs1, R9, [
                    lane_rec('m_timer_a', 70, True, task_id='timer-led', seconds=12, limit=5),
                    lane_rec('m_timer_b', 80, True, task_id='timer-led', seconds=11, limit=5),
                ])
                write_round(runs1, R10, [
                    lane_rec('ex_partner_in_archive', 99, True, limit=910010),
                    lane_rec('ex_archive_lane', 88, True, score_version=SV - 1, limit=910010),
                ])
                write_round(runs1, R11, [
                    lane_rec('ex_audit_pending', 97, True, audit_status='pending', limit=910011),
                    lane_rec('ex_audit_failed', 96, True, audit_status='failed', limit=910011),
                ])
                write_round(runs1, R12, [
                    lane_rec('ex_timeout', 96, False, status='已超时', limit=910012),
                    lane_rec('ex_stopped', 95, False, status='已停止', limit=910012),
                ])
                with patch.object(arena, 'RUNS', runs1):
                    clear_caches()
                    h = get_history(server.address)
                    assert {'rounds', 'stats', 'attempts', 'totals', 'pricing'} <= set(h)
                    check_attempt_contract(h)
                    assert len(h['attempts']) == 18, len(h['attempts'])
                    rmap = {r['run']: r for r in h['rounds']}
                    assert rmap[R10]['archive_only'] is True
                    assert rmap[R10]['lanes'][0]['archive_only'] is False and rmap[R10]['lanes'][0]['score_counted'] is True
                    assert rmap[R10]['lanes'][1]['archive_only'] is True and rmap[R10]['lanes'][1]['score_version'] == SV - 1
                    for rid in (R11, R12):
                        assert not rmap[rid]['archive_only']
                        assert all(v['archive_only'] is False and v['score_counted'] is False for v in rmap[rid]['lanes'])

                    expected_pairs = [
                        (R3, 'B'),
                        (R3, 'A'), (R2, 'A'), (R2, 'B'), (R1, 'A'), (R1, 'B'),
                        (R6, 'A'), (R7, 'A'), (R7, 'B'), (R6, 'B'),
                        (R4, 'B'), (R4, 'A'), (R5, 'B'), (R5, 'A'),
                        (R8, 'A'), (R8, 'B'),
                        (R9, 'B'), (R9, 'A'),
                    ]
                    assert [(a['run'], a['side']) for a in h['attempts']] == expected_pairs, [
                        (a['run'], a['side'], a['passed'], a['score'], a['seconds']) for a in h['attempts']]
                    a = h['attempts']
                    assert a[10]['passed'] is True and a[10]['score'] == 10
                    assert a[11]['passed'] is False and a[11]['score'] == 100
                    assert [x['seconds'] for x in a[6:10]] == [40, 0, -5, 0]
                    assert a[7]['model'] == 'm_80_none' and a[8]['model'] == 'm_80_neg'
                    assert a[14]['name'] == '命名模型' and isinstance(a[14]['cost'], (int, float)) and a[14]['cost'] > 0
                    for row in a[-2:]:
                        assert (row['task_id'], row['task_title'], row['task_difficulty'], row['task_level']) == (
                            'timer-led', TASK2['title'], TASK2.get('difficulty') or '', TASK2.get('level') or '')
                    assert all('sufficient_sample' in s and 'mode' not in s for s in h['stats'])
                    assert get_history(server.address)['attempts'] == h['attempts']
                    clear_caches()
                    assert get_history(server.address)['attempts'] == h['attempts']

                # 2. attempts edge cases: exact score_version/score_counted gates, NaN/Inf cleanup, None group keys.
                runs_edge = tmp_path/'runs_edge'
                write_round(runs_edge, '20261220-100000-000201', [lane_rec('m_base_a', 80, True), lane_rec('m_base_b', 70, False)])
                write_round(runs_edge, '20261220-100000-000202', [lane_rec('m_base_c', 80, True), lane_rec('m_base_d', 70, False)])
                real_history_lane = arena.history_lane

                def patched_history_lane(folder, side, s, pricing):
                    v = real_history_lane(folder, side, s, pricing)
                    if folder.name == '20261220-100000-000201':
                        if side == 'A':
                            v.update(model='m_named', score=88, cost=1.25, seconds=30, passed=True,
                                     task_id='led-chaser', task_version=None, score_version=SV,
                                     limit=800, archive_only=False, score_counted=True)
                        else:
                            v.update(model='edge_bad_sv', score_version=SV - 1,
                                     archive_only=False, score_counted=True)
                    elif folder.name == '20261220-100000-000202':
                        if side == 'A':
                            v.update(model='edge_not_counted', score_counted=False, archive_only=False, score_version=SV)
                        else:
                            v.update(model='edge_nan', task_id=None, task_version=None, limit=None,
                                     score=float('nan'), cost=float('inf'), seconds=float('-inf'), passed='yes',
                                     score_counted=True, archive_only=False, score_version=SV)
                    return v

                with patch.object(arena, 'RUNS', runs_edge), patch.object(arena, 'history_lane', patched_history_lane):
                    clear_caches()
                    h_edge = arena._build_history_uncached()
                ea = h_edge['attempts']
                assert all(set(row) == EXPECTED_ATTEMPT_KEYS for row in ea)
                json.dumps(ea, allow_nan=False)
                assert [row['model'] for row in ea] == ['m_named', 'edge_nan'], ea
                assert (ea[0]['name'], ea[0]['score'], ea[0]['cost'], ea[0]['seconds'], ea[0]['passed']) == ('命名模型', 88, 1.25, 30, True)
                assert ea[0]['task_version'] is None
                assert ea[1]['score'] is None and ea[1]['cost'] is None and ea[1]['seconds'] is None and ea[1]['passed'] is None
                assert ea[1]['task_id'] is None and ea[1]['task_version'] is None and ea[1]['limit'] is None

                # 3. stats: sufficient_sample flag, new four-tier sort and unchanged grouping/core metrics.
                runs2 = tmp_path/'runs_stats'
                stats_limit = 820001
                stats_cases = [
                    ('board_s_score95', [
                        (95, True, 200, False, 20), (95, True, 200, False, 20), (95, True, 200, False, 20),
                    ]),
                    ('board_s_fast', [
                        (90, True, 60, False, 10), (90, True, 60, False, 10), (90, True, 60, False, 10),
                    ]),
                    ('board_s_med', [
                        (90, True, 120, True, 80), (90, True, 120, True, 95), (90, True, 120, True, 90),
                    ]),
                    ('board_s_low', [
                        (100, True, 10, False, 20), (70, False, 50, True, 80), (50, False, 50, False, 60),
                    ]),
                    ('board_u_perfect', [
                        (100, True, 5, False, 10), (100, True, 5, False, 10),
                    ]),
                    ('board_u_zero', [
                        (50, False, 50, True, 80), (50, False, 50, True, 80),
                    ]),
                ]
                seq = 0
                for model, rows in stats_cases:
                    for score, passed, sec, opp_passed, opp_score in rows:
                        seq += 1
                        rid = f'20261215-12{seq:04d}-{seq:06d}'
                        target = lane_rec(model, score, passed, seconds=sec, limit=stats_limit)
                        opp = lane_rec(f'fill_{seq:03d}_{rid}', opp_score, opp_passed, seconds=sec + 10, limit=stats_limit)
                        lanes = [target, opp] if seq % 2 else [opp, target]
                        write_round(runs2, rid, lanes)
                for _ in range(3):
                    seq += 1
                    rid = f'20261215-12{seq:04d}-{seq:06d}'
                    target = lane_rec('board_u_timeout', 50, False, status='已超时', seconds=45, limit=stats_limit)
                    opp = lane_rec(f'fill_{seq:03d}_{rid}', 40, False, seconds=55, limit=stats_limit)
                    write_round(runs2, rid, [target, opp])

                with patch.object(arena, 'RUNS', runs2):
                    clear_caches()
                    hs = get_history(server.address)
                board_stats = [s for s in hs['stats'] if s['model'].startswith('board_')]
                expected_models = [
                    'board_s_score95', 'board_s_fast', 'board_s_med', 'board_s_low',
                    'board_u_perfect', 'board_u_zero', 'board_u_timeout',
                ]
                assert [s['model'] for s in board_stats] == expected_models, [
                    (s['model'], s['sufficient_sample'], s['pass_rate'], s['median_score'], s['median_seconds']) for s in board_stats]
                by_model = {s['model']: s for s in board_stats}
                assert by_model['board_u_perfect']['valid_lanes'] == 2 and by_model['board_u_perfect']['sufficient_sample'] is False
                assert by_model['board_u_perfect']['pass_rate'] == 1.0
                assert by_model['board_s_fast']['valid_lanes'] == 3 and by_model['board_s_fast']['sufficient_sample'] is True
                assert all(s['sufficient_sample'] is True for s in board_stats[:4])
                assert all(s['sufficient_sample'] is False for s in board_stats[4:])

                st = by_model['board_s_med']
                assert (st['task_id'], st['task_version'], st['score_version'], st['limit'], st['model'], st['effort']) == (
                    'led-chaser', TASK['version'], SV, stats_limit, 'board_s_med', 'high')
                assert (st['rounds'], st['valid_lanes'], st['passes']) == (3, 3, 3)
                assert (st['wins'], st['losses'], st['draws'], st['games']) == (1, 1, 1, 3)
                assert (st['win_rate'], st['pass_rate'], st['median_score'], st['median_seconds']) == (0.3333, 1.0, 90, 120)
                assert (st['timeouts'], st['errors']) == (0, 0) and st['name'] == 'board_s_med'
                assert all(k in st for k in ('model', 'effort', 'task_id', 'pass_rate', 'median_score', 'median_seconds', 'wins', 'losses', 'draws', 'valid_lanes'))

                slow = by_model['board_s_low']
                assert (slow['passes'], slow['valid_lanes'], slow['pass_rate']) == (1, 3, 0.3333)
                assert (slow['wins'], slow['losses'], slow['draws'], slow['win_rate']) == (1, 1, 0, 0.5)
                assert (slow['median_score'], slow['median_seconds']) == (100, 10)
                sto = by_model['board_u_timeout']
                assert (sto['valid_lanes'], sto['timeouts'], sto['pass_rate']) == (0, 3, None)
                assert sto['median_score'] is None and sto['median_seconds'] is None and sto['sufficient_sample'] is False
    finally:
        server.shutdown()

print('PASS')
