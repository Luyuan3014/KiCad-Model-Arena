"""V3-02 cost/budget UI browser checks (Playwright, offline temp dirs, no real contestant calls)."""
import io, json, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena

P1 = {'input': 10, 'cached': 2, 'output': 30}
P2 = {'input': 20, 'cached': 4, 'output': 60}
R_MAIN1 = '20261227-140000-000001'
R_MAIN2 = '20261227-140000-000002'
R_USD = '20261227-140000-000003'
R_LEG = '20261227-140000-000004'
R_PART = '20261227-140000-000005'


def lane_base(model, effort='high', passed=True, usage=None, um=None, snap=None):
    d = dict(model=model, effort=effort, mode='standard', status='已交卷', score=80, score_detail=[],
             calls=2, seconds=40, events=['00:10  run_drc'], sch=1, pcb=1, parts=20, nets=17, footprints=20,
             erc=0, drc=0, open=0, parity=0, warns=0, audit_status='complete', passed=passed,
             score_version=3, task_version=1, task_id='led-chaser', limit=2700,
             usage=usage or {}, preflight={'ok': True})
    if um is not None:
        d['usage_meta'] = um
    if snap is not None:
        d['pricing_snapshot'] = snap
    return d


def put_round(runs, rid, la, lb, ps_round=None):
    folder = runs / rid
    folder.mkdir(parents=True, exist_ok=True)
    t = {k: arena.DEFAULT_TASK[k] for k in arena.tasks.PUBLIC_FIELDS}
    doc = dict(task=t, brief='V3-02 UI 测试题面', mode='standard')
    if ps_round is not None:
        doc['pricing'] = ps_round
    (folder / 'task.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    (folder / 'results.json').write_text(json.dumps([la, lb], ensure_ascii=False), encoding='utf-8')
    (folder / '自动评审.md').write_text('auto report', encoding='utf-8')
    return folder


def consume_u(s, folder, events):
    review = Path(folder).parent / (Path(folder).name + '-review')
    review.mkdir(parents=True, exist_ok=True)
    raw = '\n'.join(json.dumps(e) for e in events) + '\n'
    arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, review)


def main():
    mA, mB = arena.DEFAULTS[0], arena.DEFAULTS[1]
    tmp_ctx = tempfile.TemporaryDirectory(prefix='v302-ui-')
    tmp = Path(tmp_ctx.name).resolve()
    runs = tmp / 'runs'
    runs.mkdir()
    pricing_file = tmp / 'pricing.json'
    arena.score_cache.clear()
    arena.history_cache['key'] = None

    try:
        with patch.multiple(
            arena, RUNS=runs, PRICING_FILE=pricing_file, race=lambda: None,
            run_dir=None, lanes=[], busy=False, round_ctx=None, series_plan=None, series_state=None,
            series_stop_reason=None, budget_state=None,
        ), patch.object(arena, '_build_preflight', return_value={'ready': True, 'checks': []}):
            arena.save_pricing({'currency': '¥', 'models': {mA: dict(P1), mB: dict(P1)}})
            # Create one live-state round via real /start (race mocked -> no workers) so task.json & lanes have snapshots.
            ps_live = arena.build_pricing_snapshot(arena.load_pricing(), [mA, mB])

            # Build history seed rounds.
            snap_cny_a = arena.lane_snapshot_from_round(ps_live, mA)
            snap_cny_b = arena.lane_snapshot_from_round(ps_live, mB)
            u_good = dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200, reasoning_output_tokens=80)
            # Group g1 (mA effort ui-main): R_MAIN1 pass + R_MAIN2 fail -> per-pass = (0.0128+0.0128)/1 = 0.0256
            la1 = lane_base(mA, effort='ui-main', passed=True, usage=u_good, snap=snap_cny_a)
            lb1 = lane_base(mB, effort='ui-fill1', passed=False, usage=u_good, snap=snap_cny_b)
            la2 = lane_base(mA, effort='ui-main', passed=False, usage=u_good, snap=snap_cny_a)
            lb2 = lane_base(mB, effort='ui-fill1', passed=False, usage=u_good, snap=snap_cny_b)
            put_round(runs, R_MAIN1, la1, lb1, ps_live)
            put_round(runs, R_MAIN2, la2, lb2, ps_live)
            # USD group (mB effort ui-usd): $ snapshot pass 0.0128 + $ snapshot fail? Make 1 pass only so per_pass $0.0128
            ps_usd = arena.build_pricing_snapshot({'currency': '$', 'models': {mA: dict(P1), mB: dict(P1)}}, [mA, mB])
            usd_snap_b = arena.lane_snapshot_from_round(ps_usd, mB)
            lu_a = lane_base(mB, effort='ui-usd', passed=True, usage=u_good, snap=usd_snap_b)
            lu_b = lane_base(mA, effort='ui-usd-fill', passed=False, usage=u_good, snap=snap_cny_a)
            put_round(runs, R_USD, lu_a, lu_b, ps_usd)
            # Legacy round (no snapshot): 当时 column shows 无快照; still has 现价.
            leg_a = lane_base(mA, effort='ui-leg', passed=False, usage=u_good)
            leg_b = lane_base(mB, effort='ui-leg', passed=False, usage=u_good)
            put_round(runs, R_LEG, leg_a, leg_b, None)
            # Partial-usage group (mA effort ui-part, 0 pass or partial usage) -> reason visible in stats table
            part_um = dict(turns=2, reported_turns=1, missing_core=1, missing_cached=0, bad_values=0)
            pa = lane_base(mA, effort='ui-part', passed=False, usage=dict(input_tokens=500, cached_input_tokens=200, output_tokens=100), um=part_um, snap=snap_cny_a)
            pb = lane_base(mB, effort='ui-part-fill', passed=False, usage=u_good, snap=snap_cny_b)
            put_round(runs, R_PART, pa, pb, ps_live)
            arena.history_cache['key'] = None

            with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
                server.address = f'127.0.0.1:{server.server_port}'
                threading.Thread(target=server.serve_forever, daemon=True).start()
                base_url = 'http://' + server.address
                try:
                    with sync_playwright() as p:
                        browser = p.chromium.launch()
                        try:
                            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                            page.set_default_timeout(12000)

                            # A) Budget UI input & POST body protocol on /arena (intercept /start only).
                            posted = []
                            def on_start(route):
                                posted.append(route.request.post_data_json)
                                route.fulfill(status=200, content_type='text/plain', body='OK')
                            page.route('**/start', on_start)
                            page.goto(base_url + '/arena', wait_until='domcontentloaded')
                            page.wait_for_selector('.tokenbar', state='attached', timeout=12000)
                            expect(page.locator('#budgetInput')).to_be_visible()
                            expect(page.locator('#budgetInput')).to_be_enabled()

                            page.locator('#budgetInput').fill('0.5')
                            page.locator('#repeatSelect').select_option('3')
                            page.locator('#go').click()
                            for _ in range(40):
                                if posted:
                                    break
                                page.wait_for_timeout(50)
                            assert len(posted) == 1 and posted[0].get('budget') == 0.5 and posted[0]['rounds'] == 3, posted
                            expect(page.locator('#go')).to_be_enabled()
                            assert set(posted[0]) <= {'task_id', 'lanes', 'rounds', 'budget'}

                            # Clearing budget restores exact old protocol (no budget key).
                            page.locator('#budgetInput').fill('')
                            page.locator('#go').click()
                            for _ in range(40):
                                if len(posted) >= 2:
                                    break
                                page.wait_for_timeout(50)
                            assert len(posted) == 2 and 'budget' not in posted[1], posted

                            # Negative budget blocked client-side: no new POST, visible error text.
                            page.locator('#budgetInput').fill('-2')
                            expect(page.locator('#go')).to_be_disabled()
                            expect(page.locator('#budgetStatus')).to_contain_text('预算无效')
                            page.wait_for_timeout(200)
                            assert len(posted) == 2
                            page.locator('#budgetInput').fill('')
                            page.unroute('**/start')

                            # B) Dual price & uncached/reasoning token breakdown on arena cards, plus budget pause status.
                            # Populate arena.lanes via real /start with race mocked, then consume usage and double current price.
                            arena.busy = False
                            pairs = [dict(model=mA, effort=arena.OPTIONS[mA]['default']), dict(model=mB, effort=arena.OPTIONS[mB]['default'])]
                            c = HTTPConnection(server.address, timeout=10)
                            c.request('POST', '/start', json.dumps({'task_id': 'led-chaser', 'lanes': pairs}), headers={
                                'Origin': 'http://' + server.address, 'X-Arena': '1', 'Content-Type': 'application/json'})
                            assert c.getresponse().status == 200
                            c.close()
                            arena.busy = False
                            folder_live = arena.run_dir
                            for idx, ls in enumerate(arena.lanes):
                                review = folder_live / (('A' if idx == 0 else 'B') + '-review')
                                review.mkdir(exist_ok=True)
                                raw = '\n'.join(json.dumps(e) for e in [
                                    dict(type='turn.completed', usage=dict(input_tokens=1000, cached_input_tokens=400, output_tokens=200, reasoning_output_tokens=80))
                                ])
                                arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), ls, review)
                                ls.update(status='已交卷', audit_status='complete', score=80, passed=False)
                            arena.save_pricing({'currency': '¥', 'models': {mA: dict(P2), mB: dict(P2)}})  # double current price
                            page.goto(base_url + '/arena', wait_until='domcontentloaded')
                            page.wait_for_selector('.tokenbar', timeout=12000)
                            tb0 = page.locator('.tokenbar').nth(0)
                            expect(tb0).to_contain_text('未缓存输入')
                            expect(tb0).to_contain_text('600')
                            expect(tb0).to_contain_text('80')
                            expect(tb0).to_contain_text('当时')
                            expect(tb0).to_contain_text('0.0128')
                            expect(tb0).to_contain_text('现价')
                            expect(tb0).to_contain_text('0.0256')
                            expect(tb0.locator('.cost-at-start')).to_be_visible()

                            # Partial usage marker & missing usage label
                            with arena.publish_lock:
                                arena.lanes[0]['usage_meta'] = dict(turns=2, reported_turns=1, missing_core=1, missing_cached=0, bad_values=0)
                                arena.lanes[1].pop('usage', None)
                                arena.lanes[1]['usage'] = {}
                                arena.lanes[1].pop('usage_meta', None)
                            # Make lane B tracked missing via usage_meta turns=0 (fresh consume with no turn.completed would create meta only on turn; set via consume of a missing turn)
                            review_b = folder_live / 'B-review'
                            arena.consume(SimpleNamespace(stdout=io.StringIO(json.dumps({'type': 'turn.completed'}) + '\n')), arena.lanes[1], review_b)
                            # Clear prior usage_meta before missing-only simulation so it reflects only missing turn? For lane 1 it already had valid turn -> now partial too.
                            # Set lane B to pure missing usage_meta + empty usage dict to represent process without turn.completed:
                            with arena.publish_lock:
                                arena.lanes[1]['usage'] = {}
                                arena.lanes[1]['usage_meta'] = dict(turns=0, reported_turns=0, missing_core=0, missing_cached=0, bad_values=0)
                            page.reload(wait_until='domcontentloaded')
                            page.wait_for_selector('.tokenbar', timeout=12000)
                            expect(page.locator('.tokenbar').nth(0)).to_contain_text('不完整')
                            expect(page.locator('.tokenbar').nth(1)).to_contain_text('未上报')

                            # Rework UI checks: unknown cost due to missing usage with configured price is '—' (not 0 or '未设单价');
                            # partial cost has incomplete marker; placeholder statically states budget only limits next round.
                            assert '下轮' in page.locator('#budgetInput').get_attribute('placeholder')
                            expect(page.locator('.tokenbar').nth(0).locator('.cost-inc-note').first).to_be_visible()
                            b_cost_start = page.locator('.tokenbar').nth(1).locator('.cost-at-start')
                            expect(b_cost_start).to_have_text('—')
                            expect(b_cost_start).to_have_attribute('title', __import__('re').compile('.*用量.*'))
                            expect(page.locator('.tokenbar').nth(1)).not_to_contain_text('0.0000')

                            # Budget paused state and reason shown in #budgetStatus (kept for V3-03 recovery).
                            with arena.publish_lock:
                                arena.budget_state = dict(
                                    limit=0.05, currency='¥', spent=0.0512, rounds_done=2, unpriced_lanes=0,
                                    incomplete_lanes=0, currency_mismatch=False, paused=True, status='paused',
                                    reason_code='budget_reached',
                                    reason='累计快照估算成本 ¥0.051200 已达到预算上限 ¥0.05，未创建下一轮')
                            expect(page.locator('#budgetStatus')).to_contain_text('预算')
                            expect(page.locator('#budgetStatus')).to_contain_text('已达到预算')
                            with arena.publish_lock:
                                arena.budget_state = None

                            # C) History-records page: 现价 / 当时 columns, currency-specific snapshot cells, legacy marker.
                            page.goto(base_url + '/history-records', wait_until='domcontentloaded')
                            expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(page.locator('#historyTable')).to_be_visible()
                            expect(page.locator('#historyTable thead')).to_contain_text('当时估算')
                            expect(page.locator('#historyTable')).to_contain_text('¥0.0128')
                            expect(page.locator('#historyTable')).to_contain_text('$0.0128')
                            expect(page.locator('#historyTable')).to_contain_text('无快照')
                            expect(page.locator('#histTotals')).to_contain_text('当时估算')

                            # D) Leaderboard stats: cost per qualified pass (includes failed attempts in numerator) and reasons.
                            page.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                            expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(page.locator('#statsTable')).to_be_visible()
                            assert page.locator('#statsTable thead th').count() == 8
                            expect(page.locator('#statsTable thead')).to_contain_text('详情')
                            expect(page.locator('#statsTable thead')).to_contain_text('成本')
                            assert '每个合格工程成本' not in page.locator('#statsTable thead').text_content()
                            assert '¥0.0256' not in page.locator('#statsTable').text_content()
                            for tsel in ('#statsTable', '#observeTable'):
                                btns = page.locator(f'{tsel} tbody button[data-detail-key]')
                                for i in range(btns.count()):
                                    btns.nth(i).click()
                            detail_rows = page.locator('#statsBoardPanel tr.stats-detail-row')
                            assert detail_rows.count() > 0
                            for dtr in detail_rows.all():
                                expect(dtr).to_be_visible()
                            panel_txt = page.locator('#statsBoardPanel').text_content()
                            for tok in ('每个合格工程成本', '¥0.0256', '$0.0128', '无合格工程', '用量'):
                                assert tok in panel_txt, (tok, panel_txt[:600])
                            first_btn = page.locator('#statsBoardPanel tbody button[data-detail-key]').first
                            first_key = first_btn.get_attribute('data-detail-key')
                            first_btn.click()
                            expect(page.locator(f'tr.stats-detail-row[data-detail-for="{first_key}"]')).to_have_count(0)
                            expect(first_btn).to_have_attribute('aria-expanded', 'false')

                            # E) Final frontend rework checks: badInput blocking, partial totals flags, costAtStartHtml no-price mislabel.
                            # 1) Sequential '1e' yields value='' and badInput=true: must block start button and POST sending.
                            bad_posts = []
                            page.route('**/start', lambda route: (bad_posts.append(route.request.post_data_json), route.fulfill(status=200, body='OK')))
                            page.goto(base_url + '/arena', wait_until='domcontentloaded')
                            expect(page.locator('#go')).to_be_enabled()
                            page.locator('#budgetInput').press_sequentially('1e')
                            bi_state = page.locator('#budgetInput').evaluate('el => ({v: el.value, bad: el.validity.badInput})')
                            assert bi_state['bad'] is True and bi_state['v'] == '', bi_state
                            expect(page.locator('#go')).to_be_disabled()
                            expect(page.locator('#budgetStatus')).to_contain_text('预算无效')
                            page.evaluate("document.getElementById('go').click()")
                            page.wait_for_timeout(150)
                            assert bad_posts == [], bad_posts
                            page.locator('#budgetInput').fill('')
                            expect(page.locator('#go')).to_be_enabled()
                            page.unroute('**/start')

                            # 2) Partial usage lane A + complete lane B on history summary: neither now nor at_start claims full coverage.
                            page.goto(base_url + '/history-records', wait_until='domcontentloaded')
                            expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            body_text = page.locator('body').inner_text()
                            assert '已覆盖全部' not in body_text, body_text
                            expect(page.locator('#histTotals .cost-now-note')).to_contain_text('现价汇总不完整')
                            expect(page.locator('#histTotals .cost-start-note')).to_contain_text('当时汇总不完整')
                            expect(page.locator('#histTotals .cost-summary-card')).to_have_attribute('data-now-complete', 'false')
                            expect(page.locator('#histTotals .cost-summary-card')).to_have_attribute('data-start-complete', 'false')

                            # 3) costAtStartHtml with rates present and missing usage shows '—', never '未设单价', with usage title.
                            html_bare = page.evaluate('Platform.costAtStartHtml({pricing_snapshot:{rates:{input:10,output:30}},usage_state:"missing",cost_at_start:null})')
                            assert '未设单价' not in html_bare and '—' in html_bare, html_bare
                            title_bare = page.evaluate("""() => {
                              const d = document.createElement('div');
                              d.innerHTML = Platform.costAtStartHtml({pricing_snapshot:{rates:{input:10,output:30}},usage_state:'missing',cost_at_start:null});
                              return d.firstElementChild.getAttribute('title') || '';
                            }""")
                            assert '用量' in title_bare, title_bare

                            # Legacy-only rounds: now summary complete independently of missing start snapshots.
                            tmp_legacy_only = Path(tempfile.mkdtemp(prefix='r-v302-legacy-only-')).resolve()
                            legacy_dir = tmp_legacy_only / R_LEG
                            legacy_dir.parent.mkdir(parents=True, exist_ok=True)
                            # Copy existing legacy round folder into isolated root so RUNS has only legacy complete rounds.
                            import shutil as _sh
                            _sh.copytree(runs / R_LEG, legacy_dir)
                            with patch.object(arena, 'RUNS', tmp_legacy_only):
                                arena.history_cache['key'] = None
                                with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as srv2:
                                    srv2.address = f'127.0.0.1:{srv2.server_port}'
                                    threading.Thread(target=srv2.serve_forever, daemon=True).start()
                                    try:
                                        pg2 = browser.new_page(viewport={'width': 1280, 'height': 900})
                                        pg2.goto('http://' + srv2.address + '/history-records', wait_until='domcontentloaded')
                                        expect(pg2.locator('#historyTable tbody tr').first).to_be_visible()
                                        card_sum = pg2.locator('#histTotals .cost-summary-card')
                                        expect(card_sum).to_have_attribute('data-now-complete', 'true')
                                        expect(card_sum).to_have_attribute('data-start-complete', 'false')
                                        expect(pg2.locator('#histTotals .cost-now-note')).to_contain_text('已覆盖全部')
                                        expect(pg2.locator('#histTotals .cost-now-note')).not_to_contain_text('现价汇总不完整')
                                        expect(pg2.locator('#histTotals .cost-start-note')).to_contain_text('当时汇总不完整')
                                        assert card_sum.locator('.cost-now-badge').count() == 0
                                        pg2.close()
                                        srv2.shutdown()
                                    finally:
                                        arena.history_cache['key'] = None

                            page.close()
                        finally:
                            browser.close()
                finally:
                    server.shutdown()
    finally:
        tmp_ctx.cleanup()
    print('V3-02 COST UI PASS', flush=True)


if __name__ == '__main__':
    main()
