"""V3-02 budget gate and existing series interception tests (offline simulated consume only)."""
import io, json, math, sys, tempfile, threading, time
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena

RATES = {'input': 10, 'cached': 2, 'output': 30}


def req(addr, method, path, body=None):
    raw = json.dumps(body).encode('utf-8') if body is not None else (b'' if method == 'POST' else None)
    headers = {'Origin': 'http://' + addr, 'X-Arena': '1'}
    if raw is not None:
        headers['Content-Type'] = 'application/json'
    c = HTTPConnection(addr, timeout=20)
    c.request(method, path, raw, headers)
    r = c.getresponse()
    b = r.read()
    st = r.status
    c.close()
    return st, b


def turn_event(inp=1000, cached=400, out=200, raw_u=None, omit=False):
    if omit:
        return json.dumps({'type': 'turn.completed'})
    u = dict(input_tokens=inp, cached_input_tokens=cached, output_tokens=out) if raw_u is None else raw_u
    return json.dumps({'type': 'turn.completed', 'usage': u})


def run_scenario(scenario, rounds=3, budget='DEFAULT', extra_body=None, omit_budget=False):
    with tempfile.TemporaryDirectory(prefix='v302-budget-') as tmp:
        tmp = Path(tmp).resolve()
        runs = tmp / 'runs'
        runs.mkdir()
        pricing_file = tmp / 'pricing.json'
        mA, mB = arena.DEFAULTS[0], arena.DEFAULTS[1]
        default_pricing = {'currency': '¥', 'models': {mA: dict(RATES), mB: dict(RATES)}}
        start_pricing = scenario.get('pricing') or default_pricing

        def sim_lane(index, barrier):
            assert Path(arena.RUNS).resolve() != (ROOT / 'Runs').resolve(), 'must never use official Runs'
            s = arena.lanes[index]
            folder = arena.run_dir / ('A' if index == 0 else 'B')
            review = arena.run_dir / (folder.name + '-review')
            folder.mkdir(parents=True, exist_ok=True)
            review.mkdir(parents=True, exist_ok=True)
            try:
                barrier.wait(timeout=10)
            except Exception:
                barrier.abort()
            ridx = arena.round_series(arena.run_dir)['index']
            lines = scenario.get('lanes_lines', {}).get(ridx, {}).get(index)
            if lines is None:
                lines = [turn_event()]
            raw = '\n'.join(lines) + ('\n' if lines else '')
            arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, review)
            s.update(status='已交卷', audit_status='complete', score=50, passed=False, score_detail=[],
                     calls=max(1, s.get('calls', 0)))
            hook = (scenario.get('after_round') or {}).get(ridx)
            if hook is not None and index == 0:
                hook()

        with patch.multiple(
            arena, RUNS=runs, PRICING_FILE=pricing_file, run_dir=None, lanes=[], busy=False,
            round_ctx=None, series_plan=None, series_state=None, series_stop_reason=None,
            budget_state=None,
        ), patch.object(arena, '_build_preflight', return_value={'ready': True, 'checks': []}), \
                patch.object(arena, 'lane', side_effect=sim_lane):
            arena.stop.clear()
            arena.round_abort.clear()
            arena.series_abort.clear()
            arena.save_pricing(start_pricing)
            with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
                server.address = f'127.0.0.1:{server.server_port}'
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    addr = server.address
                    choices = [{'model': mA, 'effort': arena.OPTIONS[mA]['default']},
                               {'model': mB, 'effort': arena.OPTIONS[mB]['default']}]
                    body = {'task_id': 'led-chaser', 'mode': 'standard', 'rounds': rounds, 'lanes': choices}
                    if not omit_budget and budget != 'DEFAULT':
                        body['budget'] = budget
                    if extra_body is not None:
                        body = extra_body(body)
                    st, b = req(addr, 'POST', '/start', body)
                    if st != 200:
                        st_state, bs = req(addr, 'GET', '/state')
                        return st, json.loads(bs) if st_state == 200 else {}, [], [], []
                    deadline = time.monotonic() + 20
                    while arena.busy:
                        if time.monotonic() > deadline:
                            raise TimeoutError('budget race scenario timed out')
                        time.sleep(0.05)
                    time.sleep(0.2)
                    st_state, bs = req(addr, 'GET', '/state')
                    state = json.loads(bs)
                    dir_names = sorted(p.name for p in runs.iterdir() if p.is_dir())
                    lane_views = []
                    for rn in dir_names:
                        folder = runs / rn
                        if (folder / 'results.json').is_file():
                            rsaved = json.loads((folder / 'results.json').read_text(encoding='utf-8'))
                            cur_p = arena.load_pricing()
                            lane_views.append([arena.history_lane(folder, side, s, cur_p) for side, s in zip('AB', rsaved)])
                    snap_pricing = [json.loads((runs / n / 'task.json').read_text(encoding='utf-8')).get('pricing') for n in dir_names]
                    return st, state, dir_names, lane_views, snap_pricing
                finally:
                    arena.stop.set()
                    arena.round_abort.set()
                    arena.series_abort.set()
                    server.shutdown()
    raise AssertionError('unreachable')


def main():
    mA, mB = arena.DEFAULTS[0], arena.DEFAULTS[1]

    # 1) Budget set but price missing -> do not launch paid round, no dir created.
    st, state, names, _, _ = run_scenario(
        {'pricing': {'currency': '¥', 'models': {mA: dict(RATES)}}}, rounds=3, budget=1.0)
    assert st in (400, 409) and names == [], (st, names, state)
    for bad_b in (-1, True, '1', 1.5e20, float('nan')):
        st_b, _, names_b, _, _ = run_scenario({}, budget=bad_b)
        assert st_b == 400 and names_b == [], (bad_b, st_b, names_b)
    st_x, _, names_x, _, _ = run_scenario({}, extra_body=lambda b: dict(b, unexpected_key=1))
    assert st_x == 400 and names_x == []
    st_old, st_old_state, names_old, _, _ = run_scenario(
        {'pricing': {'currency': '¥', 'models': {}}}, rounds=1, omit_budget=True)
    assert st_old == 200 and len(names_old) == 1, (st_old, names_old)
    assert st_old_state.get('budget') is None

    # 2) Zero price IS configured: budget 0.05 allows all 3 rounds; budget 0 runs round 1 then stops at >=0 boundary.
    zpricing = {'currency': '¥', 'models': {mA: {'input': 0, 'cached': 0, 'output': 0}, mB: {'input': 0, 'cached': 0, 'output': 0}}}
    st_z, zstate, znames, _, _ = run_scenario({'pricing': zpricing}, rounds=3, budget=0.05)
    assert st_z == 200 and len(znames) == 3, (st_z, znames)
    assert zstate['budget'] and zstate['budget']['paused'] is False
    st_z0, z0state, z0names, _, _ = run_scenario({'pricing': zpricing}, rounds=3, budget=0)
    assert st_z0 == 200 and len(z0names) == 1 and z0state['budget']['paused'] is True and z0state['budget']['reason_code'] == 'budget_reached', (z0names, z0state['budget'])

    # 3) Cumulative spend from snapshot reaches budget: each lane 0.0128, both seats -> 0.0256/round.
    st_c, cstate, cnames, _, _ = run_scenario({}, rounds=3, budget=0.05)
    assert st_c == 200 and len(cnames) == 2, (len(cnames), cstate['budget'])
    b = cstate['budget']
    assert b['paused'] is True and b['reason_code'] == 'budget_reached' and b['reason']
    assert abs(b['spent'] - 0.0512) < 1e-6 and abs(b['limit'] - 0.05) < 1e-9 and b['currency'] == '¥'
    assert cstate.get('series_stop_reason')
    st_e, estate, enames, _, _ = run_scenario({}, rounds=3, budget=0.0256)
    assert len(enames) == 1 and estate['budget']['reason_code'] == 'budget_reached', enames

    # 4) Incomplete / missing usage in round 1 -> block round 2 with usage_incomplete, never assume 0 cost.
    st_p, pstate, pnames, _, _ = run_scenario({'lanes_lines': {1: {0: [turn_event(), turn_event(omit=True)], 1: [turn_event()]}}}, rounds=3, budget=10)
    assert len(pnames) == 1 and pstate['budget']['paused'] is True and pstate['budget']['reason_code'] == 'usage_incomplete', (pnames, pstate['budget'])
    st_m, mstate, mnames, _, _ = run_scenario({'lanes_lines': {1: {0: [turn_event()], 1: []}}}, rounds=3, budget=10)
    assert len(mnames) == 1 and mstate['budget']['reason_code'] == 'usage_incomplete' and mstate['budget']['paused'] is True

    # 5) Currency change between rounds -> block with currency_changed and preserve budget currency ¥.
    def change_currency():
        p = arena.load_pricing()
        p['currency'] = '$'
        arena.save_pricing(p)
    st_cc, ccstate, ccnames, _, _ = run_scenario({'after_round': {1: change_currency}}, rounds=3, budget=1.0)
    assert len(ccnames) == 1 and ccstate['budget']['reason_code'] == 'currency_changed' and ccstate['budget']['currency'] == '¥', (ccnames, ccstate['budget'])
    assert ccstate['budget']['paused'] is True

    # 6) Price cleared between rounds -> next round not created with price_missing.
    def clear_prices():
        arena.save_pricing({'currency': '¥', 'models': {}})
    st_pm, pmstate, pmnames, _, _ = run_scenario({'after_round': {1: clear_prices}}, rounds=3, budget=1.0)
    assert len(pmnames) == 1 and pmstate['budget']['reason_code'] == 'price_missing' and pmstate['budget']['paused'] is True

    # 7) Price change between rounds: round 2 snapshot uses new price, round 1 fixed, budget sums snapshot spend.
    def double_price():
        p = arena.load_pricing()
        for m in (mA, mB):
            p['models'][m] = {'input': 20, 'cached': 4, 'output': 60}
        arena.save_pricing(p)
    st_dp, dpstate, dpnames, dplvs, dpsnaps = run_scenario({'after_round': {1: double_price}}, rounds=3, budget=0.06)
    assert st_dp == 200 and len(dpnames) == 2 and dpstate['budget']['paused'] is True and dpstate['budget']['reason_code'] == 'budget_reached', (st_dp, dpnames, dpstate['budget'])
    assert abs(dpstate['budget']['spent'] - (0.0256 + 0.0512)) < 1e-6, dpstate['budget']
    # dplvs[0] = round 1 lanes (snapshot 0.0128, current recomputed at doubled price 0.0256); dplvs[1] = round 2 lanes (both 0.0256).
    assert dplvs[0][0]['cost_at_start'] == 0.0128 and dplvs[0][0]['cost'] == 0.0256, dplvs[0][0]
    assert dplvs[1][0]['cost_at_start'] == 0.0256 and dplvs[1][0]['cost'] == 0.0256, dplvs[1][0]
    assert dpsnaps[0]['models'][mA]['input'] == 10 and dpsnaps[1]['models'][mA]['input'] == 20

    # Rework cases from independent review: must not start round 2, must report usage_incomplete.
    rework_cases = {
        'fraction': [turn_event(inp=1050.5)],
        'over_cache': [turn_event(inp=100, cached=150)],
        'over_reason': [json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 20, 'reasoning_output_tokens': 25}})],
        'unfinished': [turn_event(), json.dumps({'type': 'turn.started'})],
        'failed': [turn_event(), json.dumps({'type': 'turn.failed', 'error': {'message': 'failed'}})],
        'huge-int-token': [json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10**400, 'cached_input_tokens': 0, 'output_tokens': 50}})],
    }
    for label, lines in rework_cases.items():
        st_r, st_state, rnames, rviews, _ = run_scenario({'lanes_lines': {1: {0: lines}}}, budget=0.05)
        assert st_r == 200 and len(rnames) == 1, (label, st_r, len(rnames), st_state.get('budget'))
        assert st_state['budget']['reason_code'] == 'usage_incomplete' and st_state['budget']['paused'] is True, (label, st_state['budget'])
    # Preserve compliant report from turn 1 on unfinished/failed follow-up.
    for key in ('unfinished', 'failed'):
        lines = rework_cases[key]
        _, st_state, _, rviews, _ = run_scenario({'lanes_lines': {1: {0: lines}}}, budget=0.05)
        assert rviews[0][0]['tokens'] is not None and rviews[0][0]['tokens']['input'] == 1000, (key, rviews[0][0]['tokens'])
        assert rviews[0][0]['cost_at_start'] is not None and rviews[0][0]['cost_complete'] is False

    # Huge integer budget must return 400 cleanly without breaking HTTP /start.
    st_hb, _, hnames, _, _ = run_scenario({}, budget=10**400)
    assert st_hb == 400 and hnames == [], (st_hb, hnames)
    # Zero budget with non-zero unit price rejected before creating round directory.
    st_zb, zbstate, zbnames, _, _ = run_scenario({}, budget=0)
    assert st_zb in (400, 409) and zbnames == [], (st_zb, zbnames)
    # Zero budget with zero unit price still allowed to run current zero-cost round.


    # Cumulative overflow via real consume in race budget loop must block next round (not free zero complete).
    over_lines = [
        json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10**15, 'cached_input_tokens': 0, 'output_tokens': 10}}),
        json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10**15, 'cached_input_tokens': 0, 'output_tokens': 10}}),
    ]
    st_ov, state_ov, names_ov, views_ov, _ = run_scenario({'lanes_lines': {1: {0: over_lines}}}, budget=1.0)
    assert st_ov == 200 and len(names_ov) == 1 and state_ov['budget']['reason_code'] == 'usage_incomplete', (st_ov, len(names_ov), state_ov['budget'])
    assert views_ov[0][0]['cost_at_start'] is None, views_ov[0][0]

    print('V3-02 BUDGET BACKEND PASS', flush=True)


if __name__ == '__main__':
    main()
