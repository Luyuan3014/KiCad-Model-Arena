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
    'task_title', 'task_difficulty', 'task_level', 'score', 'passed', 'seconds', 'cost', 'rank',
}
assert len(EXPECTED_ATTEMPT_KEYS) == 17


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


def post_status(server_address, path, payload):
    conn = HTTPConnection(server_address, timeout=15)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        conn.request('POST', path, body=body, headers={
            'Content-Type': 'application/json', 'Origin': 'http://' + server_address, 'X-Arena': '1',
        })
        res = conn.getresponse()
        res.read()
        return res.status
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
        assert type(a['rank']) is int and a['rank'] >= 1
        for k in ('score', 'cost', 'seconds'):
            v = a[k]
            assert v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)), (k, a)
        r = rmap[a['run']]
        v = r['lanes'][0 if a['side'] == 'A' else 1]
        assert not r['archive_only'] and not v['archive_only'] and v['score_counted'] is True
        assert v['score_version'] == SV and a['score_version'] == SV
        assert a['model'] == v['model'] and a['effort'] == v['effort']
        assert a['task_id'] == v['task_id'] and a['task_version'] == v['task_version'] and a['limit'] == v['limit']
        assert a['score'] == v['score'] and a['cost'] == v['cost'] and a['seconds'] == arena._valid_seconds(v['seconds'])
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
                    assert [x['seconds'] for x in a[6:10]] == [40, None, None, None]
                    assert a[7]['model'] == 'm_80_none' and a[8]['model'] == 'm_80_neg'
                    assert a[6]['seconds'] == 40 and all(a[i]['seconds'] is None for i in (7, 8, 9))
                    assert a[14]['name'] == '命名模型' and isinstance(a[14]['cost'], (int, float)) and a[14]['cost'] > 0
                    assert [x['rank'] for x in a] == [1, 2, 3, 3, 3, 3, 7, 8, 8, 8, 11, 12, 13, 14, 1, 2, 1, 2], [
                        (x['model'], x['rank']) for x in a]
                    pos_by_model = {x['model']: i for i, x in enumerate(a)}
                    # Cross-run tie: m_yyy (R2) and m_aaa (R1) share passed/score/seconds and both rank 3; next distinct metric jumps to 7.
                    i_tie1, i_tie2 = pos_by_model['m_yyy'], pos_by_model['m_aaa']
                    assert i_tie2 == i_tie1 + 1 and a[i_tie1]['run'] != a[i_tie2]['run']
                    assert a[i_tie1]['passed'] is True and a[i_tie1]['score'] == a[i_tie2]['score'] == 90
                    assert a[i_tie1]['seconds'] == a[i_tie2]['seconds'] == 50
                    assert a[i_tie1]['rank'] == a[i_tie2]['rank'] == 3
                    next_distinct = next(x for x in a[i_tie2 + 1:] if x['rank'] != a[i_tie1]['rank'])
                    assert next_distinct['model'] == 'm_80_40' and next_distinct['rank'] == 7
                    # Same score 90 with different valid seconds does not tie.
                    assert a[pos_by_model['m_s20']]['score'] == a[i_tie1]['score'] == 90
                    assert a[pos_by_model['m_s20']]['seconds'] != a[i_tie1]['seconds']
                    assert a[pos_by_model['m_s20']]['rank'] == 2 and a[i_tie1]['rank'] == 3
                    a_groups_check = {}
                    for x in a:
                        a_groups_check.setdefault((x['task_id'], x['task_version'], x['score_version'], x['limit']), []).append(x)
                    for rows in a_groups_check.values():
                        first_seen = {}
                        for idx, row in enumerate(rows):
                            crit = (1 if row['passed'] is True else 0,
                                    row['score'] if row['score'] is not None else -float('inf'),
                                    row['seconds'] if row['seconds'] is not None and row['seconds'] > 0 else float('inf'))
                            first_seen.setdefault(crit, idx + 1)
                            assert row['rank'] == first_seen[crit]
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
                assert [row['rank'] for row in ea] == [1, 1]

                # 3. stats: sufficient_sample flag, success_rate-led four-tier sort and unchanged grouping/core metrics.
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
                    ('board_s_tie_a', [
                        (85, True, 110, False, 20), (85, True, 110, False, 20), (85, True, 110, False, 20),
                    ]),
                    ('board_s_tie_b', [
                        (85, True, 110, False, 20), (85, True, 110, False, 20), (85, True, 110, False, 20),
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
                    'board_s_score95', 'board_s_fast', 'board_s_med', 'board_s_tie_b', 'board_s_tie_a', 'board_s_low',
                    'board_u_perfect',
                ]
                assert [s['model'] for s in board_stats[:7]] == expected_models, [
                    (s['model'], s['sufficient_sample'], s['success_rate'], s['median_score'], s['median_seconds']) for s in board_stats]
                by_model = {s['model']: s for s in board_stats}
                assert {s['model'] for s in board_stats[7:]} == {'board_u_zero', 'board_u_timeout'}
                assert by_model['board_u_perfect']['valid_lanes'] == 2 and by_model['board_u_perfect']['sufficient_sample'] is False
                assert by_model['board_u_perfect']['pass_rate'] == 1.0
                assert by_model['board_s_fast']['valid_lanes'] == 3 and by_model['board_s_fast']['sufficient_sample'] is True
                assert all(s['sufficient_sample'] is True for s in board_stats[:6])
                assert all(s['sufficient_sample'] is False for s in board_stats[6:])
                assert [s['rank'] for s in board_stats[:6]] == [1, 2, 3, 4, 4, 6], [
                    (s['model'], s['success_rate'], s['median_score'], s['median_seconds'], s['rank']) for s in board_stats]
                assert all(type(s['rank']) is int for s in board_stats[:6])
                assert all(s['rank'] is None for s in board_stats[6:])

                st = by_model['board_s_med']
                assert (st['task_id'], st['task_version'], st['score_version'], st['limit'], st['model'], st['effort']) == (
                    'led-chaser', TASK['version'], SV, stats_limit, 'board_s_med', 'high')
                assert (st['rounds'], st['valid_lanes'], st['passes']) == (3, 3, 3)
                assert (st['wins'], st['losses'], st['draws'], st['games']) == (1, 1, 1, 3)
                assert (st['win_rate'], st['pass_rate'], st['median_score'], st['median_seconds']) == (0.3333, 1.0, 90, 120)
                assert (st['timeouts'], st['errors']) == (0, 0) and st['name'] == 'board_s_med'
                assert all(k in st for k in ('model', 'effort', 'task_id', 'pass_rate', 'median_score', 'median_seconds', 'wins', 'losses', 'draws', 'valid_lanes'))

                slow = by_model['board_s_low']
                assert (slow['passes'], slow['valid_lanes'], slow['pass_rate']) == (1, 3, 1 / 3)
                assert (slow['wins'], slow['losses'], slow['draws'], slow['win_rate']) == (1, 1, 0, 0.5)
                assert (slow['median_score'], slow['median_seconds']) == (100, 10)
                sto = by_model['board_u_timeout']
                assert (sto['valid_lanes'], sto['timeouts'], sto['pass_rate']) == (0, 3, None)
                assert sto['median_score'] is None and sto['median_seconds'] is None and sto['sufficient_sample'] is False

                # 4. Valid passed seconds (pass_time_n) and passed-only score statistics.
                assert arena._valid_seconds(100) == 100 and type(arena._valid_seconds(100)) is int
                assert arena._valid_seconds(0.5) == 0.5 and type(arena._valid_seconds(0.5)) is float
                for bad_sec in (None, 0, -5, '100', True, False, float('nan'), float('inf'), float('-inf')):
                    assert arena._valid_seconds(bad_sec) is None, bad_sec

                runs3 = tmp_path/'runs_validity'

                def put_target(model, rows, limit, start):
                    for n, (score, passed, sec) in enumerate(rows, start=start):
                        rid = f'20261218-13{n:04d}-{n:06d}'
                        target = lane_rec(model, score, passed, seconds=sec, limit=limit)
                        opp_sec = sec + 10 if isinstance(sec, (int, float)) and not isinstance(sec, bool) and sec > 0 else 30
                        opp = lane_rec(f'fill_v_{n:03d}', 10, False, seconds=opp_sec, limit=limit)
                        write_round(runs3, rid, [target, opp])

                put_target('time_partial_zero', [(80, True, 100), (80, True, 200), (80, True, 0)], 830001, 0)
                put_target('time_partial_missing', [(80, True, 100), (80, True, 200), (80, True, None)], 830002, 10)
                put_target('time_none', [(80, True, 0), (80, True, None), (80, True, 0)], 830003, 20)
                put_target('score_mixed', [(90, True, 100), (40, False, 50)], 830004, 30)
                put_target('score_nopass', [(40, False, 60), (80, False, 70)], 830005, 40)

                with patch.object(arena, 'RUNS', runs3):
                    clear_caches()
                    h3 = get_history(server.address)
                st3 = {s['model']: s for s in h3['stats'] if s['model'].startswith(('time_', 'score_'))}
                for m in ('time_partial_zero', 'time_partial_missing'):
                    s = st3[m]
                    assert (s['passes'], s['pass_time_n'], s['median_seconds']) == (3, 2, 150), s
                s_none = st3['time_none']
                assert s_none['passes'] == 3 and s_none['median_seconds'] is None and s_none['pass_time_n'] == 0, s_none

                a_partial = [a for a in h3['attempts'] if a['model'] == 'time_partial_zero']
                assert [a['seconds'] for a in a_partial] == [100, 200, None], a_partial
                a_none = [a for a in h3['attempts'] if a['model'] == 'time_none']
                assert len(a_none) == 3 and all(a['seconds'] is None for a in a_none), a_none

                s_mix = st3['score_mixed']
                assert (s_mix['avg_score'], s_mix['best_score'], s_mix['median_score'], s_mix['passes']) == (90, 90, 90, 1), s_mix
                s_np = st3['score_nopass']
                assert s_np['passes'] == 0 and s_np['avg_score'] is None and s_np['best_score'] is None and s_np['median_score'] is None, s_np

                # 5. Batch 3: success_rate vs pass_rate, rank ties/skips/zero, and exhaustive attribution.
                runs_b3 = tmp_path/'runs_b3'
                b3_limit = 850001

                def b3_lane(model, score=80, passed=True, **kw):
                    kw.setdefault('limit', b3_limit)
                    return lane_rec(model, score, passed, **kw)

                put_seq = [0]

                def put_target_b3(model, specs):
                    for item in specs:
                        kw = dict(item[2]) if len(item) > 2 else {}
                        target = b3_lane(model, item[0], item[1], **kw)
                        put_seq[0] += 1
                        n = put_seq[0]
                        opp = b3_lane(f'fill_b3_{n:03d}', 30, False, limit=b3_limit)
                        rid = f'20261219-14{n:04d}-{n:06d}'
                        write_round(runs_b3, rid, [target, opp] if n % 2 else [opp, target])

                put_target_b3('sr_tie_small', [(88, True, dict(seconds=50))] * 3)
                put_target_b3('sr_tie_large', [(88, True, dict(seconds=50))] * 6)
                put_target_b3('sr_sec_second', [(88, True, dict(seconds=80))] * 3)
                put_target_b3('sr_mixed_b', [
                    (70, True, dict(seconds=80)), (70, True, dict(seconds=120)),
                    (50, False, dict(seconds=90, audit_status='complete')),
                ])
                put_target_b3('sr_high_pr', [
                    (95, True, dict(seconds=60)), (95, True, dict(seconds=60)), (95, True, dict(seconds=60)),
                    (None, False, dict(status='已超时', seconds=45)), (None, False, dict(status='已超时', seconds=45)),
                ])
                put_target_b3('sr_zero_a', [(40, False), (45, False), (50, False)])
                put_target_b3('sr_zero_b', [(30, False), (35, False), (20, False)])
                put_target_b3('sr_timeout_1', [
                    (80, True, dict(seconds=100)), (None, False, dict(status='已超时')), (None, False, dict(status='已超时')),
                ])
                put_target_b3('sr_timeout_9', [(80, True)] + [(None, False, dict(status='已超时'))] * 9)
                put_target_b3('attr_all', [
                    (90, True, dict(seconds=120)),
                    (60, False, dict(seconds=100)),
                    (None, False, dict(status='已超时')),
                    (None, False, dict(status='已停止')),
                    (None, False, dict(status='调用异常')),
                    (None, False, dict(status='后台中断')),
                    (88, True, dict(audit_status='pending', seconds=90)),
                    (55, False, dict(audit_status='failed', seconds=70)),
                    (40, False, dict(status='已取消', audit_status='complete', seconds=60)),
                ])

                with patch.object(arena, 'RUNS', runs_b3):
                    clear_caches()
                    h_b3 = get_history(server.address)
                for st in h_b3['stats']:
                    a = st['attribution']
                    assert set(a) == {'passed', 'hard_gate_failed', 'timeouts', 'stopped', 'errors', 'audit_incomplete', 'other'}
                    assert sum(a.values()) == st['rounds'], st
                    assert a['passed'] == st['passes'], st
                    assert a['timeouts'] == st['timeouts'], st
                    assert a['errors'] == st['errors'], st
                    assert st['success_rate'] == (st['passes'] / st['rounds'] if st['rounds'] else None), st
                    assert st['pass_rate'] == (st['passes'] / st['valid_lanes'] if st['valid_lanes'] else None), st
                    assert st['rank_attempts'] + st['rank_excluded'] + st['rank_pending'] == st['rounds'], st
                    assert st['rank_success_rate'] == (st['passes'] / st['rank_attempts'] if st['rank_attempts'] else None), st

                b3_rows = [s for s in h_b3['stats']
                           if s['limit'] == b3_limit and s['model'].startswith(('sr_', 'attr_'))]
                assert [s['rank'] for s in b3_rows] == [1, 1, 3, 4, 5, 6, 6, None, None, None], [
                    (s['model'], s['success_rate'], s['pass_rate'], s['median_score'], s['median_seconds'], s['rank']) for s in b3_rows]
                assert {b3_rows[0]['model'], b3_rows[1]['model']} == {'sr_tie_small', 'sr_tie_large'}
                assert [b3_rows[i]['model'] for i in (2, 3, 4)] == ['sr_sec_second', 'sr_mixed_b', 'sr_high_pr']
                assert {b3_rows[5]['model'], b3_rows[6]['model']} == {'sr_zero_a', 'sr_zero_b'}
                assert [s['model'] for s in b3_rows[7:]] == ['sr_timeout_1', 'attr_all', 'sr_timeout_9']
                bm = {s['model']: s for s in b3_rows}

                t1 = bm['sr_timeout_1']
                assert (t1['rounds'], t1['passes'], t1['valid_lanes']) == (3, 1, 1)
                assert t1['pass_rate'] == 1.0 and t1['success_rate'] == 1 / 3
                assert (t1['rank_attempts'], t1['rank_success_rate']) == (3, 1 / 3)
                assert t1['sufficient_sample'] is False and t1['rank'] is None
                t9 = bm['sr_timeout_9']
                assert (t9['rounds'], t9['passes'], t9['valid_lanes'], t9['pass_rate']) == (10, 1, 1, 1.0)
                assert t9['success_rate'] == 0.1 and t9['rank'] is None

                mb = bm['sr_mixed_b']
                hp = bm['sr_high_pr']
                assert (mb['rounds'], mb['valid_lanes'], mb['passes']) == (3, 3, 2)
                assert mb['pass_rate'] == 2 / 3 and mb['success_rate'] == 2 / 3 and mb['rank_success_rate'] == 2 / 3
                assert hp['pass_rate'] == 1.0 and hp['success_rate'] == 0.6 and hp['rank_success_rate'] == 0.6
                assert mb['median_score'] < hp['median_score'] and mb['median_seconds'] > hp['median_seconds']
                assert mb['rank'] < hp['rank'] and b3_rows.index(mb) < b3_rows.index(hp)

                assert bm['sr_tie_small']['valid_lanes'] == 3 and bm['sr_tie_large']['valid_lanes'] == 6
                for k in ('success_rate', 'median_score', 'median_seconds'):
                    assert bm['sr_tie_small'][k] == bm['sr_tie_large'][k]
                assert bm['sr_tie_small']['rank'] == bm['sr_tie_large']['rank'] == 1
                assert bm['sr_sec_second']['rank'] == 3
                assert bm['sr_zero_a']['success_rate'] == 0.0 and bm['sr_zero_a']['rank'] == 6
                assert bm['sr_zero_b']['rank'] == 6

                at = bm['attr_all']
                expected_attr = dict(passed=1, hard_gate_failed=1, timeouts=1, stopped=1, errors=2, audit_incomplete=2, other=1)
                assert at['attribution'] == expected_attr, at['attribution']
                assert sum(at['attribution'].values()) == at['rounds'] == 9
                assert (at['passes'], at['valid_lanes'], at['pass_rate']) == (1, 2, 0.5)
                assert at['success_rate'] == 1 / 9 and at['rank_success_rate'] == 1 / 4
                assert (at['rank_attempts'], at['rank_excluded'], at['rank_pending'], at['stops_pending'], at['model_failures']) == (4, 1, 4, 1, 0)
                assert at['timeouts'] == at['attribution']['timeouts'] and at['errors'] == at['attribution']['errors']
                assert at['attribution']['passed'] == at['passes']

                # 6. P0-1 / P0-2: rank denominators, local ranking-review.json, exact Fraction ties and cache invalidation.
                p0_seq = [0]
                new_stat_fields = {
                    'rank_attempts', 'rank_success_rate', 'rank_excluded', 'rank_pending', 'stops_pending', 'model_failures',
                }

                def check_rank_invariants(h):
                    for s in h['stats']:
                        assert new_stat_fields <= set(s), s
                        assert s['sufficient_sample'] is (s['valid_lanes'] >= 3)
                        assert s['rank_attempts'] + s['rank_excluded'] + s['rank_pending'] == s['rounds'], s
                        assert 0 <= s['stops_pending'] <= s['rank_attempts'], s
                        assert 0 <= s['model_failures'] <= s['rank_attempts'], s
                        assert s['passes'] <= s['rank_attempts'], s
                        assert s['rank_success_rate'] == (s['passes'] / s['rank_attempts'] if s['rank_attempts'] else None), s
                        assert s['success_rate'] == (s['passes'] / s['rounds'] if s['rounds'] else None), s
                        assert s['pass_rate'] == (s['passes'] / s['valid_lanes'] if s['valid_lanes'] else None), s
                        a = s['attribution']
                        assert set(a) == {'passed', 'hard_gate_failed', 'timeouts', 'stopped', 'errors', 'audit_incomplete', 'other'}
                        assert sum(a.values()) == s['rounds'], s

                def put_p0(runs_dir, limit, target, seat='A', review=None, raw_review=None, review_path_kind='file'):
                    p0_seq[0] += 1
                    seq = p0_seq[0]
                    opp = lane_rec(f'fill_p0_{limit}_{seq:05d}', 10, False, seconds=50, limit=limit)
                    lanes = [target, opp] if seat == 'A' else [opp, target]
                    rid = f'20261220-{seq:06d}-{seq:06d}'
                    folder = write_round(runs_dir, rid, lanes)
                    rp = folder/'ranking-review.json'
                    if review_path_kind == 'dir':
                        rp.mkdir()
                    elif review_path_kind == 'symlink':
                        outside = runs_dir.parent/f'outside_review_{seq}.json'
                        outside.write_text(json.dumps({seat: {'decision': 'void', 'reason': '外部链接审核'}}, ensure_ascii=False), encoding='utf-8')
                        try:
                            rp.symlink_to(outside)
                        except OSError:
                            pass
                    elif raw_review is not None:
                        rp.write_bytes(raw_review if isinstance(raw_review, bytes) else raw_review.encode('utf-8'))
                    elif review is not None:
                        rp.write_text(json.dumps({seat: review}, ensure_ascii=False), encoding='utf-8')
                    return folder

                # 6a. A: 3 pass + 2 timeout = 60%; B: 3 pass + 2 unreviewed stops = 60%, voided -> 100%.
                runs_p0_ab = tmp_path/'runs_p0_ab'
                ab_limit = 860001
                for _ in range(3):
                    put_p0(runs_p0_ab, ab_limit, lane_rec('p0_m_a', 80, True, seconds=100, limit=ab_limit))
                for _ in range(2):
                    put_p0(runs_p0_ab, ab_limit, lane_rec('p0_m_a', 30, False, status='已超时', seconds=200, limit=ab_limit))
                b_folders = []
                for i, (seat, status) in enumerate([('B', '已交卷'), ('A', '已交卷'), ('B', '已交卷'), ('B', '已停止'), ('A', '已停止')]):
                    tl = (lane_rec('p0_m_b', 80, True, seconds=100, limit=ab_limit) if status == '已交卷'
                          else lane_rec('p0_m_b', 20, False, status=status, seconds=30, limit=ab_limit))
                    b_folders.append((seat, put_p0(runs_p0_ab, ab_limit, tl, seat=seat)))

                with patch.object(arena, 'RUNS', runs_p0_ab):
                    clear_caches()
                    h_ab1 = get_history(server.address)
                    check_rank_invariants(h_ab1)
                    bm_ab1 = {s['model']: s for s in h_ab1['stats'] if s['model'] in ('p0_m_a', 'p0_m_b')}
                    sa, sb = bm_ab1['p0_m_a'], bm_ab1['p0_m_b']
                    assert (sa['rounds'], sa['valid_lanes'], sa['passes']) == (5, 3, 3)
                    assert sa['rank_attempts'] == 5 and sa['rank_success_rate'] == 0.6 and sa['success_rate'] == 0.6
                    assert sa['pass_rate'] == 1.0 and sa['rank_excluded'] == 0 and sa['rank_pending'] == 0
                    assert (sb['rounds'], sb['valid_lanes'], sb['passes'], sb['pass_rate'], sb['success_rate']) == (5, 3, 3, 1.0, 0.6)
                    assert (sb['rank_attempts'], sb['rank_excluded'], sb['rank_pending'], sb['stops_pending']) == (5, 0, 0, 2)
                    assert sb['rank_success_rate'] == 0.6 and sb['sufficient_sample'] is True
                    assert sa['rank'] == sb['rank'] == 1, (sa['rank'], sb['rank'])
                    assert sa['cost_per_pass']['now']['attempts'] == 5 and sb['cost_per_pass']['now']['attempts'] == 5

                    raw_results_before = {f: (f/'results.json').read_bytes() for _, f in b_folders}
                    outcomes_before = {r['run']: (r['winner'], r['counted'], r['reason'], r['lanes']) for r in h_ab1['rounds']}
                    for seat, f in b_folders[-2:]:
                        (f/'ranking-review.json').write_text(
                            json.dumps({seat: {'decision': 'void', 'reason': '用户主动取消测试'}}, ensure_ascii=False), encoding='utf-8')
                    # Cache must invalidate on review creation without manual cache clearing.
                    h_ab2 = get_history(server.address)
                    check_rank_invariants(h_ab2)
                    bm_ab2 = {s['model']: s for s in h_ab2['stats'] if s['model'] in ('p0_m_a', 'p0_m_b')}
                    sa2, sb2 = bm_ab2['p0_m_a'], bm_ab2['p0_m_b']
                    assert (sb2['rank_attempts'], sb2['rank_excluded'], sb2['rank_pending'], sb2['stops_pending']) == (3, 2, 0, 0)
                    assert sb2['rank_success_rate'] == 1.0 and sb2['rank'] == 1 and sa2['rank'] == 2
                    assert sb2['success_rate'] == 0.6 and sb2['pass_rate'] == 1.0 and sb2['passes'] == 3 and sb2['valid_lanes'] == 3
                    assert sa2['rank_success_rate'] == 0.6 and sa2['rank_attempts'] == 5
                    for f, raw in raw_results_before.items():
                        assert (f/'results.json').read_bytes() == raw
                    for r in h_ab2['rounds']:
                        if r['run'] in outcomes_before:
                            assert (r['winner'], r['counted'], r['reason'], r['lanes']) == outcomes_before[r['run']]

                    # Modification + invalid review must invalidate cache and must not exempt the stop.
                    f4_seat, f4 = b_folders[-2]
                    (f4/'ranking-review.json').write_text(
                        json.dumps({f4_seat: {'decision': 'void', 'reason': ''}}, ensure_ascii=False), encoding='utf-8')
                    sb3 = {s['model']: s for s in get_history(server.address)['stats']}['p0_m_b']
                    assert (sb3['rank_attempts'], sb3['rank_excluded'], sb3['stops_pending']) == (4, 1, 1)
                    assert sb3['rank_success_rate'] == 3 / 4

                    # Removal of review also invalidates cache back to unreviewed.
                    for _, f in b_folders[-2:]:
                        (f/'ranking-review.json').unlink()
                    sb4 = {s['model']: s for s in get_history(server.address)['stats']}['p0_m_b']
                    assert (sb4['rank_attempts'], sb4['rank_excluded'], sb4['stops_pending']) == (5, 0, 2)
                    assert sb4['rank_success_rate'] == 0.6

                    # No HTTP write endpoint for review files.
                    f5_seat, f5 = b_folders[-1]
                    code = post_status(server.address, '/ranking-review', {f5_seat: {'decision': 'void', 'reason': 'x'}})
                    assert code == 409 and not (f5/'ranking-review.json').exists(), code

                # 6b. Confirmed model failures, platform faults, pending items, review applicability and unsafe files.
                runs_p0_mix = tmp_path/'runs_p0_mix'
                mix_limit = 860002
                mix_cases = [
                    (lane_rec('p0_mix', 90, True, seconds=100, limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 90, True, seconds=100, limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 40, False, seconds=80, limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 30, False, status='已超时', audit_status='failed', limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 20, False, status='已停止', limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 20, False, status='已停止', limit=mix_limit), 'B', dict(decision='void', reason='用户主动取消')),
                    (lane_rec('p0_mix', 20, False, status='后台中断', limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 20, False, status='启动或运行失败', preflight=dict(ok=False), limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 20, False, status='启动或运行失败', limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 20, False, status='调用异常', limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 20, False, status='调用异常', limit=mix_limit), 'A', dict(decision='model_failure', reason='已查明模型自身失败')),
                    (lane_rec('p0_mix', 20, False, status='后台中断', limit=mix_limit), 'B', dict(decision='model_failure', reason='查明模型死循环')),
                    (lane_rec('p0_mix', 20, False, status='调用异常', limit=mix_limit), 'A', dict(decision='platform_fault', reason='代理网关 502')),
                    (lane_rec('p0_mix', 88, True, audit_status='pending', seconds=90, limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 55, False, audit_status='failed', seconds=70, limit=mix_limit), 'A', None),
                    (lane_rec('p0_mix', 40, False, status='已取消', audit_status='complete', limit=mix_limit), 'B', None),
                    (lane_rec('p0_mix', 30, False, status='已超时', limit=mix_limit), 'A', dict(decision='void', reason='不能作废超时')),
                    (lane_rec('p0_mix', 30, False, status='已超时', limit=mix_limit), 'B', dict(decision='model_failure', reason='超时不能改判')),
                    (lane_rec('p0_mix', 90, True, seconds=100, limit=mix_limit), 'A', dict(decision='model_failure', reason='正常交卷不可改')),
                    (lane_rec('p0_mix', 90, True, seconds=100, limit=mix_limit), 'B', dict(decision='platform_fault', reason='正常交卷不可排除')),
                    (lane_rec('p0_mix', 20, False, status='已停止', limit=mix_limit), 'A', dict(decision='model_failure', reason='停止只能作废')),
                    (lane_rec('p0_mix', 20, False, status='已停止', limit=mix_limit), 'B', dict(decision='platform_fault', reason='停止不能按异常席位排除')),
                    (lane_rec('p0_mix', 80, True, status='已交卷', audit_status='pending', limit=mix_limit), 'A', dict(decision='void', reason='未复核交卷不可作废')),
                ]
                for tl, seat, rev in mix_cases:
                    put_p0(runs_p0_mix, mix_limit, tl, seat=seat, review=rev)

                inv_bad = [
                    ('raw', b'{"A": {"decision": "void", "reason": '),
                    ('raw', b'[1, 2, 3]'),
                    ('raw', b'"not an object"'),
                    ('raw', b'[' * 30000 + b']' * 30000),
                    ('entry', None),  # replaced per seat below
                    ('entry', dict(decision='void')),
                    ('entry', dict(decision='void', reason='')),
                    ('entry', dict(decision='void', reason='   ')),
                    ('entry', dict(decision='void', reason=123)),
                    ('entry', dict(decision=['void'], reason='ok')),
                    ('entry', dict(decision={'x': 1}, reason='ok')),
                    ('entry', dict(decision='unknown', reason='ok')),
                    ('dir', None),
                    ('symlink', None),
                ]
                for kind, payload in inv_bad:
                    seat = 'A' if p0_seq[0] % 2 == 0 else 'B'
                    tl = lane_rec('p0_invalid', 20, False, status='已停止', limit=mix_limit)
                    if kind == 'raw':
                        raw = payload.replace(b'"A"', f'"{seat}"'.encode('utf-8'))
                        put_p0(runs_p0_mix, mix_limit, tl, seat=seat, raw_review=raw)
                    elif kind == 'entry' and payload is None:
                        put_p0(runs_p0_mix, mix_limit, tl, seat=seat, raw_review=json.dumps({seat: 'void'}))
                    elif kind == 'entry':
                        put_p0(runs_p0_mix, mix_limit, tl, seat=seat, review=payload)
                    elif kind == 'dir':
                        put_p0(runs_p0_mix, mix_limit, tl, seat=seat, review_path_kind='dir')
                    else:
                        put_p0(runs_p0_mix, mix_limit, tl, seat=seat, review_path_kind='symlink')
                # Non-UTF8 / NaN payloads and oversized file
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_invalid', 20, False, status='已停止', limit=mix_limit),
                       seat='A', raw_review=b'\xff\xfe invalid utf8')
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_invalid', 20, False, status='已停止', limit=mix_limit),
                       seat='A', raw_review='{"A": {"decision": "void", "reason": NaN}}')
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_invalid', 20, False, status='已停止', limit=mix_limit),
                       seat='A', raw_review='{"A": {"decision": "void", "reason": "' + '长' * 70000 + '"}}')
                n_invalid_stops = len(inv_bad) + 3

                # Zero-denominator model: every round excluded.
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_zero', 20, False, status='后台中断', limit=mix_limit))
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_zero', 20, False, status='后台中断', limit=mix_limit))
                put_p0(runs_p0_mix, mix_limit, lane_rec('p0_zero', 20, False, status='已停止', limit=mix_limit),
                       seat='B', review=dict(decision='void', reason='人工确认作废'))

                with patch.object(arena, 'RUNS', runs_p0_mix):
                    clear_caches()
                    h_mix = get_history(server.address)
                check_rank_invariants(h_mix)
                mm = {s['model']: s for s in h_mix['stats'] if s['model'] in ('p0_mix', 'p0_invalid', 'p0_zero')}
                sm = mm['p0_mix']
                assert (sm['rounds'], sm['valid_lanes'], sm['passes']) == (23, 5, 4), sm
                assert (sm['rank_attempts'], sm['rank_excluded'], sm['rank_pending']) == (13, 5, 5), sm
                assert (sm['stops_pending'], sm['model_failures']) == (3, 2), sm
                assert sm['rank_success_rate'] == 4 / 13 and sm['success_rate'] == 4 / 23 and sm['pass_rate'] == 4 / 5

                si = mm['p0_invalid']
                assert (si['rounds'], si['valid_lanes'], si['passes']) == (n_invalid_stops, 0, 0), si
                assert (si['rank_attempts'], si['rank_excluded'], si['rank_pending'], si['stops_pending']) == (n_invalid_stops, 0, 0, n_invalid_stops), si
                assert si['model_failures'] == 0 and si['rank_success_rate'] == 0.0 and si['pass_rate'] is None
                assert si['sufficient_sample'] is False and si['rank'] is None

                sz = mm['p0_zero']
                assert (sz['rounds'], sz['rank_attempts'], sz['rank_excluded'], sz['rank_pending']) == (3, 0, 3, 0), sz
                assert sz['rank_success_rate'] is None and sz['success_rate'] == 0.0 and sz['pass_rate'] is None

                # 6c. Exact Fraction comparison and shared tie/skip logic.
                runs_p0_ex = tmp_path/'runs_p0_exact'
                ex_limit = 860003

                def put_rate(model, passes, total, score, sec):
                    for _ in range(passes):
                        put_p0(runs_p0_ex, ex_limit, lane_rec(model, score, True, seconds=sec, limit=ex_limit))
                    for _ in range(total - passes):
                        put_p0(runs_p0_ex, ex_limit, lane_rec(model, 20, False, seconds=50, limit=ex_limit))

                assert round(41 / 103, 4) == round(43 / 108, 4)
                put_rate('ex_41_103', 41, 103, 95, 100)
                put_rate('ex_43_108', 43, 108, 90, 100)
                put_rate('ex_41_103_s90', 41, 103, 90, 100)
                put_rate('ex_top', 9, 10, 85, 120)
                put_rate('ex_eq_small', 3, 5, 85, 120)
                put_rate('ex_eq_large', 6, 10, 85, 120)
                put_rate('ex_same_ms_low', 4, 10, 85, 120)

                with patch.object(arena, 'RUNS', runs_p0_ex):
                    clear_caches()
                    h_ex = get_history(server.address)
                check_rank_invariants(h_ex)
                em = {s['model']: s for s in h_ex['stats'] if s['model'].startswith('ex_')}
                assert em['ex_41_103']['median_score'] == 95 and em['ex_43_108']['median_score'] == 90
                assert em['ex_41_103']['rank_success_rate'] == 41 / 103 and em['ex_43_108']['rank_success_rate'] == 43 / 108
                assert em['ex_41_103']['rank'] > em['ex_43_108']['rank']
                assert em['ex_41_103']['rank'] == em['ex_43_108']['rank'] + 1
                ex_order = [s['model'] for s in h_ex['stats'] if s['model'].startswith('ex_')]
                assert ex_order.index('ex_41_103') == ex_order.index('ex_43_108') + 1

                s43, s41b = em['ex_43_108'], em['ex_41_103_s90']
                assert (s41b['median_score'], s41b['median_seconds']) == (s43['median_score'], s43['median_seconds']) == (90, 100)
                assert round(s41b['rank_success_rate'], 4) == round(s43['rank_success_rate'], 4) == 0.3981
                assert s41b['rank_success_rate'] != s43['rank_success_rate']
                assert s41b['rank'] != s43['rank'] and s41b['rank'] == s43['rank'] + 2
                assert ex_order.index('ex_41_103') == ex_order.index('ex_43_108') + 1
                assert ex_order.index('ex_41_103_s90') == ex_order.index('ex_43_108') + 2

                assert (em['ex_eq_small']['median_score'], em['ex_eq_small']['median_seconds']) == (85, 120)
                assert (em['ex_eq_large']['median_score'], em['ex_eq_large']['median_seconds']) == (85, 120)
                assert (em['ex_same_ms_low']['median_score'], em['ex_same_ms_low']['median_seconds']) == (85, 120)
                assert em['ex_eq_small']['rank_success_rate'] == em['ex_eq_large']['rank_success_rate'] == 0.6
                assert em['ex_same_ms_low']['rank_success_rate'] == 0.4
                assert em['ex_eq_small']['rank'] == em['ex_eq_large']['rank']
                assert em['ex_same_ms_low']['rank'] == em['ex_eq_small']['rank'] + 2
                assert em['ex_eq_small']['rank'] == em['ex_top']['rank'] + 1
    finally:
        server.shutdown()

print('PASS')
