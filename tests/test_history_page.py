"""Offline /leaderboard browser checks: filters, modes, pricing, legacy links, XSS and empty states."""
import copy, json, sys, tempfile, threading, time, urllib.request
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks, judge_v2

MODELS = list(arena.OPTIONS)
mA = MODELS[0]
mB = MODELS[1] if len(MODELS) > 1 else mA
eA = arena.OPTIONS[mA]['default']
eB = arena.OPTIONS[mB]['default']
if mA == mB and eA == eB:
    levels = arena.OPTIONS[mA]['efforts']
    eB = levels[1] if levels[0] == eA else levels[0]


def lane_dict(model, effort, score, passed, tid, mode, limit, seconds, usage_in):
    t = tasks.get_task(tid)
    return dict(
        model=model, effort=effort, status='已交卷', score=score, passed=passed,
        calls=6, events=[], seconds=seconds, sch=1700000000000, pcb=1700000000000,
        parts=t['parts'], nets=t['nets'], footprints=t['parts'],
        erc=0, drc=0 if passed else 2, open=0 if passed else 1, parity=0, warns=0,
        audit_status='complete', score_version=t['score_version'], task_version=t['version'],
        task_id=tid, limit=limit, mode=mode, tool_failures=1 if mode == 'standard' else 0,
        truncated_evidence=0,
        usage=dict(input_tokens=usage_in, cached_input_tokens=usage_in//2, output_tokens=usage_in//4, reasoning_output_tokens=usage_in//10),
        score_detail=[dict(group=g, name='项', got=mx, max=mx, ok=True, note='离线测试') for g, mx in (judge_v2.GROUP_MAX if t['score_version'] == 3 else arena.GROUP_MAX).items()]
    )


def fmt_tok(n):
    return ('%.2fM' % (n/1e6)) if n >= 1e6 else (('%.1fk' % (n/1e3)) if n >= 1e4 else f'{n:,}')


def expected_totals_text(rounds):
    ins = sum(l['tokens']['input'] for r in rounds for l in r['lanes'] if l.get('tokens'))
    cached = sum(l['tokens']['cached'] for r in rounds for l in r['lanes'] if l.get('tokens'))
    cost = sum(l['cost'] for r in rounds for l in r['lanes'] if l.get('cost') is not None)
    return ins, cached, round(cost, 4)


def http_request(server_address, path):
    conn = HTTPConnection(server_address, timeout=10)
    conn.request('GET', path)
    res = conn.getresponse()
    body = res.read()
    status, kind = res.status, res.getheader('Content-Type')
    conn.close()
    return status, kind, body


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()
        pricing_path = tmp/'pricing.json'
        pricing_path.write_text(json.dumps({
            'currency': '¥',
            'models': {mA: {'input': 2, 'cached': 0.5, 'output': 10}, mB: {'input': 4, 'cached': 1, 'output': 12}},
        }), encoding='utf-8')
        specs = [
            ('20261220-100000-000001', 'led-chaser', 'legacy', 88, True, 78, True, 100000),
            ('20261221-100000-000002', 'led-chaser', 'legacy', 70, False, 85, True, 120000),
            ('20261222-100000-000003', 'timer-led', 'legacy', 90, True, 80, True, 110000),
            ('20261223-100000-000004', 'led-indicator', 'standard', 91, True, 84, True, 90000),
            ('20261224-100000-000005', 'timer-led', 'standard', 88, True, 90, True, 130000),
            ('20261225-100000-000006', 'led-chaser', 'standard', 95, True, 82, False, 140000),
        ]
        for idx, (rid, tid, mode, sa, pa, sb, pb, tin) in enumerate(specs):
            folder = runs/rid
            folder.mkdir()
            t = tasks.get_task(tid)
            ls = [lane_dict(mA, eA, sa, pa, tid, mode, t['limit'], 300+idx*20, tin),
                  lane_dict(mB, eB, sb, pb, tid, mode, t['limit'], 340+idx*20, tin+20000)]
            (folder/'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
            (folder/'自动评审.md').write_text('# 自动评分报告\n\n离线测试报告\n', encoding='utf-8')
            if idx == 0:
                (folder/'赛后评审.md').write_text('人工复盘记录\n', encoding='utf-8')
        files_href = '/files/' + specs[0][0] + '/'
        init_lanes = arena.fresh()

        with patch.multiple(arena, RUNS=runs, PRICING_FILE=pricing_path, run_dir=None, lanes=init_lanes, busy=False, round_ctx=None):
            code, kind, body = http_request(server.address, '/leaderboard')
            assert code == 200 and kind.startswith('text/html') and b'history.js' in body
            code, kind, body = http_request(server.address, '/history')
            assert code == 200 and kind.startswith('application/json') and len(json.loads(body)['rounds']) == 6

            base_url = 'http://' + server.address
            from playwright.sync_api import sync_playwright, expect

            def api_json(path):
                return json.loads(urllib.request.urlopen(base_url+path, timeout=10).read().decode('utf-8'))

            def api_post(path, body, auth=True):
                conn = HTTPConnection(server.address, timeout=10)
                headers = {'Origin': 'http://'+server.address, 'Content-Type': 'application/json; charset=utf-8'}
                if auth: headers['X-Arena'] = '1'
                conn.request('POST', path, json.dumps(body, ensure_ascii=False).encode('utf-8'), headers)
                res = conn.getresponse(); raw = res.read(); status = res.status
                conn.close()
                return status, raw

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    page = ctx.new_page()
                    page.set_default_timeout(10000)
                    errors, start_posts = [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: start_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)

                    # Navigate from arena to the dedicated leaderboard and history pages.
                    page.goto(base_url+'/arena', wait_until='domcontentloaded')
                    expect(page.locator('#setupPanel')).to_be_visible(timeout=8000)
                    assert page.locator('.platform-nav a').count() == 5
                    page.locator('.platform-nav a[data-nav="leaderboard"]').click()
                    expect(page).to_have_url(base_url+'/leaderboard')
                    expect(page.locator('.platform-nav a[data-nav="leaderboard"]')).to_have_attribute('aria-current', 'page')
                    assert page.locator('.platform-nav a[aria-current="page"]').count() == 1
                    assert page.locator('.platform-nav a[data-nav="leaderboard"]').get_attribute('href') == '/leaderboard'
                    assert page.locator('.platform-nav a[data-nav="history"]').get_attribute('href') == '/history-records'
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#leaderboardPanel')).to_be_visible()
                    expect(page.locator('#recordsPanel')).to_be_hidden()
                    assert page.locator('.history-controls details.rules').first.evaluate('el => el.open') is False

                    hist = api_json('/history')
                    ins, cached, cost = expected_totals_text(hist['rounds'])
                    assert page.locator('#statsTable tbody tr').count() == len(hist['stats'])
                    tot_txt = page.locator('#histTotals').text_content()
                    assert fmt_tok(ins) in tot_txt and fmt_tok(cached) in tot_txt and f'¥{cost:.4f}' in tot_txt, tot_txt
                    assert page.locator('#histTaskFilter option').count() == len(tasks.REGISTRY) + 1
                    assert page.locator('#histFootLeaderboard').is_visible()

                    # Direct refresh stays on /leaderboard and reloads the ranking data.
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/leaderboard')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#statsTable tbody tr')).to_have_count(len(hist['stats']))
                    expect(page.locator('.platform-nav a[data-nav="leaderboard"]')).to_have_attribute('aria-current', 'page')

                    # Separate history-records entry: refreshable and every round links to replay.
                    page.locator('.platform-nav a[data-nav="history"]').click()
                    expect(page).to_have_url(base_url+'/history-records')
                    expect(page.locator('.platform-nav a[data-nav="history"]')).to_have_attribute('aria-current', 'page')
                    assert page.locator('.platform-nav a[aria-current="page"]').count() == 1
                    expect(page.locator('#recordsPanel')).to_be_visible()
                    expect(page.locator('#leaderboardPanel')).to_be_hidden()
                    expect(page.locator('#boardTabStats')).to_be_hidden()
                    expect(page.locator('#boardTabAttempts')).to_be_hidden()
                    expect(page.locator('#attemptsPanel')).to_be_hidden()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    assert page.locator('#historyTable').text_content().find('人工') >= 0
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/history-records')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    expect(page.locator('.platform-nav a[data-nav="history"]')).to_have_attribute('aria-current', 'page')

                    # Every round row has a read-only replay link; the route survives refresh and returns to the board.
                    for rid, *_ in specs:
                        expect(page.locator(f'#historyTable a[href="/rounds/{rid}"]')).to_have_text('复盘')
                    page.locator(f'#historyTable a[href="/rounds/{specs[0][0]}"]').click()
                    expect(page).to_have_url(base_url+'/rounds/'+specs[0][0])
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundTitle')).to_have_text(tasks.get_task(specs[0][1])['title'])
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/rounds/'+specs[0][0])
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('#roundLeaderboard').click()
                    expect(page).to_have_url(base_url+'/leaderboard')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#statsTable tbody tr')).to_have_count(len(hist['stats']))
                    page.goto(base_url+'/history-records', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')

                    # Task, difficulty and mode filters recompute rounds, leaderboard and summary over the same subset.
                    page.locator('#histTaskFilter').select_option('timer-led')
                    sub = [r for r in hist['rounds'] if r['task_id'] == 'timer-led']
                    assert page.locator('#historyTable tbody tr').count() == len(sub)
                    assert page.locator('#statsTable tbody tr').count() == sum(1 for s in hist['stats'] if s['task_id'] == 'timer-led')
                    ins_s, cached_s, cost_s = expected_totals_text(sub)
                    tot_txt = page.locator('#histTotals').text_content()
                    assert fmt_tok(ins_s) in tot_txt and fmt_tok(cached_s) in tot_txt and f'¥{cost_s:.4f}' in tot_txt, tot_txt
                    assert '筛选后显示 2 / 6 轮' in page.locator('#histFoot').text_content()

                    page.locator('#histTaskFilter').select_option('')
                    page.locator('#histDiffFilter').select_option('入门')
                    sub_d = [r for r in hist['rounds'] if r['task_difficulty'] == '入门']
                    assert len(sub_d) == 1 and page.locator('#historyTable tbody tr').count() == 1
                    ins_d, _, cost_d = expected_totals_text(sub_d)
                    tot_txt = page.locator('#histTotals').text_content()
                    assert fmt_tok(ins_d) in tot_txt and f'¥{cost_d:.4f}' in tot_txt

                    # No filter matches is not mistaken for global empty history.
                    page.locator('#histTaskFilter').select_option('timer-led')
                    assert '当前筛选条件下暂无榜单记录。' in page.locator('#statsTable').text_content()
                    assert '当前筛选条件下暂无历史轮次。' in page.locator('#historyTable').text_content()
                    expect(page.locator('#emptyHistory')).to_be_hidden()
                    assert '筛选后显示 0 / 6 轮' in page.locator('#histFoot').text_content()
                    page.locator('#histResetFilter').click()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    expect(page.locator('#histModeFilter')).to_have_count(0)
                    assert 'boards' not in hist and 'modes' not in hist and all('mode' not in s for s in hist['stats'])

                    # Keyword query narrows rounds, leaderboard and totals, with a clean reset.
                    page.locator('#histSearch').fill('单灯')
                    expect(page.locator('#historyTable tbody tr')).to_have_count(2)
                    assert page.locator('#statsTable tbody tr').count() == sum(1 for s in hist['stats'] if '单灯' in s['task_title'])
                    assert '筛选后显示 2 / 6 轮' in page.locator('#histFoot').text_content()
                    page.locator('#histSearch').fill('不存在的关键词')
                    expect(page.locator('#historyTable tbody tr')).to_have_count(1)
                    assert '当前筛选条件下暂无历史轮次。' in page.locator('#historyTable').text_content()
                    assert '当前筛选条件下暂无榜单记录。' in page.locator('#statsTable').text_content()
                    page.locator('#histResetFilter').click()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    assert page.locator('#histSearch').input_value() == ''

                    # Price modal persists to pricing.json, refreshes costs and works from keyboard.
                    page.locator('#priceOpenBtn').click()
                    expect(page.locator('#priceModal')).to_be_visible()
                    page.locator('#curInput').fill('$')
                    for model, rates in [(mA, ('4', '1', '10')), (mB, ('5', '2', '15'))]:
                        idx = page.locator('#priceTable tbody tr').evaluate_all('(rows,id)=>rows.findIndex(r=>r.querySelector("code").textContent===id)', model)
                        assert idx >= 0
                        for field, val in zip(('input', 'cached', 'output'), rates):
                            page.locator('#priceTable tbody tr').nth(idx).locator(f'input[data-k="{field}"]').fill(val)
                    page.locator('#priceSave').click()
                    expect(page.locator('#priceModal')).to_be_hidden()
                    expect(page.locator('#histTotals')).to_contain_text('$')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    deadline = time.monotonic() + 5
                    saved_pricing = None
                    while time.monotonic() < deadline:
                        saved_pricing = api_json('/pricing')
                        if saved_pricing.get('currency') == '$':
                            break
                        page.wait_for_timeout(60)
                    assert saved_pricing['currency'] == '$' and saved_pricing['models'][mA]['input'] == 4
                    disk_pricing = json.loads(pricing_path.read_text('utf-8'))
                    assert disk_pricing['currency'] == '$' and disk_pricing['models'][mB]['cached'] == 2

                    page.reload(wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    hist_after = api_json('/history')
                    new_cost = hist_after['totals']['cost']
                    assert new_cost is not None and abs(new_cost - cost) > 0.01
                    tot_txt = page.locator('#histTotals').text_content()
                    assert f'${new_cost:.4f}' in tot_txt, (tot_txt, new_cost)
                    page.locator('#priceOpenBtn').click()
                    expect(page.locator('#priceModal')).to_be_visible()
                    page.keyboard.press('Escape')
                    expect(page.locator('#priceModal')).to_be_hidden()
                    expect(page.locator('#priceOpenBtn')).to_be_focused()

                    # Old bookmarks and old file-page hash links land on the history records page.
                    page.goto(base_url+'/#historyPanel', wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/history-records')
                    expect(page.locator('.platform-nav a[data-nav="history"]')).to_have_attribute('aria-current', 'page')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.goto(base_url+files_href, wait_until='domcontentloaded')
                    page.locator('.platform-nav a[data-nav="history"]').click()
                    expect(page).to_have_url(base_url+'/history-records')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.goto(base_url+files_href+'#historyPanel', wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/history-records')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')

                    # Deletion is confirmed, removes the full round directory and clears its history row.
                    extra_id = '20261226-235959-999999'
                    extra_dir = runs/extra_id
                    extra_dir.mkdir()
                    (extra_dir/'results.json').write_bytes((runs/specs[0][0]/'results.json').read_bytes())
                    (extra_dir/'自动评审.md').write_text('待删除轮次\n', encoding='utf-8')
                    page.locator('#histRefresh').click()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(7)
                    assert api_post('/history/delete', {'run': extra_id}, auth=False)[0] == 403
                    assert api_post('/history/delete', {'run': '../' + extra_id})[0] == 400
                    assert api_post('/history/delete', {'run': '20261226-000000-000000'})[0] == 404
                    with patch.object(arena, 'busy', True), patch.object(arena, 'run_dir', extra_dir):
                        assert api_post('/history/delete', {'run': extra_id})[0] == 409
                    assert extra_dir.is_dir()
                    page.locator('#histSearch').fill(extra_id)
                    delete_btn = page.locator(f'button[data-delete-run="{extra_id}"]')
                    expect(delete_btn).to_have_count(1)
                    page.once('dialog', lambda d: d.dismiss())
                    delete_btn.click()
                    page.wait_for_timeout(120)
                    assert extra_dir.is_dir() and delete_btn.count() == 1
                    page.once('dialog', lambda d: d.accept())
                    delete_btn.click()
                    expect(delete_btn).to_have_count(0, timeout=6000)
                    expect(page.locator('#historyError')).to_be_hidden()
                    assert not extra_dir.exists()
                    page.locator('#histResetFilter').click()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    assert all(r['run'] != extra_id for r in api_json('/history')['rounds'])
                    idle_id = '20261226-235958-999998'
                    idle_dir = runs/idle_id
                    idle_dir.mkdir()
                    (idle_dir/'results.json').write_bytes((runs/specs[0][0]/'results.json').read_bytes())
                    with patch.object(arena, 'run_dir', idle_dir), patch.object(arena, 'lanes', [{'model': mA}]):
                        assert api_post('/history/delete', {'run': idle_id})[0] == 200
                        assert not idle_dir.exists() and arena.run_dir is None and arena.lanes == []

                    # Narrow screen: document never overflows; tables scroll internally; modal fits.
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.wait_for_timeout(150)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#histSearch', '#histTaskFilter', '#histDiffFilter'):
                        b = page.locator(sel).bounding_box()
                        assert b['x'] >= 0 and b['x'] + b['width'] <= 391, (sel, b)
                    wrap = page.locator('#historyTable').evaluate('el => { const w=el.parentElement, s=getComputedStyle(w); return {sw:w.scrollWidth,cw:w.clientWidth,ox:s.overflowX}; }')
                    assert wrap['sw'] > wrap['cw'] and wrap['ox'] in ('auto', 'scroll'), wrap
                    page.locator('#priceOpenBtn').click()
                    expect(page.locator('#priceModal')).to_be_visible()
                    mb = page.locator('#priceModal').bounding_box()
                    assert mb['x'] >= 0 and mb['x'] + mb['width'] <= 391, mb
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    page.keyboard.press('Escape')
                    ctx.close()

                    # Double-board /leaderboard checks over an isolated real history fixture.
                    runs_lb = tmp/'runs_lb'
                    runs_lb.mkdir()
                    lb_specs = [
                        ('led-chaser', 3611, 'm_suff_low', 70, True, 300, 'm_fill_1', 60, False, 310),
                        ('led-chaser', 3611, 'm_suff_low', 65, False, 320, 'm_fill_2', 50, False, 330),
                        ('led-chaser', 3611, 'm_suff_low', 68, False, 340, 'm_insuff_high', 95, True, 110),
                        ('led-chaser', 3611, 'm_insuff_high', 97, True, 100, mA, 88, True, 200),
                        ('led-chaser', 3611, 'm_fail_highscore', 99, False, 50, 'm_pass_tie_fast', 95, True, 90),
                        ('led-chaser', 3611, 'm_pass_tie_slow', 95, True, 150, mB, 80, True, 180),
                        ('led-chaser', 3622, 'g2_model_a', 91, True, 120, 'g2_model_b', 85, False, 130),
                        ('led-chaser', 3622, 'g2_model_c', 77, True, 140, mA, 66, False, 150),
                        ('timer-led', 1500, 'g3_model_a', 86, True, 100, mA, 72, True, 140),
                    ]
                    lb_rids = []
                    for idx, (tid, lim, ma, sa, pa, tsa, mb, sb, pb, tsb) in enumerate(lb_specs, start=1):
                        rid = f'20261227-11{idx:02d}00-{idx:06d}'
                        lb_rids.append(rid)
                        folder = runs_lb/rid
                        folder.mkdir()
                        ls = [lane_dict(ma, eA, sa, pa, tid, 'standard', lim, tsa, 100000),
                              lane_dict(mb, eA, sb, pb, tid, 'standard', lim, tsb, 120000)]
                        (folder/'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
                        (folder/'自动评审.md').write_text('# 离线双榜测试\n', encoding='utf-8')

                    gkey_py = lambda a: (a['task_id'], a['task_version'], a['score_version'], a['limit'])
                    gkey_js = lambda g: json.dumps(list(g), ensure_ascii=False, separators=(',', ':'))
                    lbctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    lp = lbctx.new_page()
                    lp.set_default_timeout(10000)
                    lp_errors = []
                    lp.on('pageerror', lambda e: lp_errors.append(str(e)))
                    try:
                        with patch.object(arena, 'RUNS', runs_lb):
                            hist_lb = api_json('/history')
                            lp.goto(base_url+'/leaderboard', wait_until='domcontentloaded')
                            expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')

                            # 1. Default board is 单题实力榜; insufficient-sample badge and backend order preserved.
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'false')
                            expect(lp.locator('#statsBoardPanel')).to_be_visible()
                            expect(lp.locator('#statsTable')).to_be_visible()
                            expect(lp.locator('#attemptsPanel')).to_be_hidden()
                            expect(lp.locator('#attemptsTable')).to_be_hidden()
                            sub_txt = lp.locator('#historyPageSubtitle').text_content()
                            assert '单题实力榜' in sub_txt and '单次成绩榜' in sub_txt, sub_txt
                            assert '样本充足' in lp.locator('#boardHeadNote').text_content()
                            stats_dom_models = lp.locator('#statsTable tbody tr td:nth-child(2) code').all_text_contents()
                            assert stats_dom_models == [s['model'] for s in hist_lb['stats']], (stats_dom_models[:5], len(stats_dom_models))
                            r_suff = lp.locator('#statsTable tbody tr', has_text='m_suff_low')
                            r_insuff = lp.locator('#statsTable tbody tr', has_text='m_insuff_high')
                            expect(r_suff).to_have_count(1)
                            expect(r_insuff).to_have_count(1)
                            expect(r_suff).to_contain_text('3 次')
                            assert '样本不足' not in r_suff.text_content()
                            expect(r_insuff).to_contain_text('2 次')
                            expect(r_insuff.locator('.pill.warn')).to_contain_text('样本不足')
                            idx_pair = lp.locator('#statsTable tbody tr').evaluate_all(
                                'rows=>[rows.findIndex(r=>r.textContent.includes("m_suff_low")),rows.findIndex(r=>r.textContent.includes("m_insuff_high"))]')
                            assert 0 <= idx_pair[0] < idx_pair[1], idx_pair
                            st_suff = next(s for s in hist_lb['stats'] if s['model'] == 'm_suff_low' and s['limit'] == 3611)
                            st_insuff = next(s for s in hist_lb['stats'] if s['model'] == 'm_insuff_high' and s['limit'] == 3611)
                            assert st_suff['valid_lanes'] >= 3 and st_suff['sufficient_sample'] is True and st_suff['pass_rate'] < 1.0
                            assert st_insuff['valid_lanes'] < 3 and st_insuff['sufficient_sample'] is False and st_insuff['pass_rate'] == 1.0
                            note_stats = lp.locator('#boardHeadNote').text_content()
                            rules_txt = lp.locator('.history-controls details.rules').text_content()
                            assert 'score_version=3' in rules_txt and '硬门槛通过优先' in rules_txt and '样本充足' in rules_txt

                            # 2. Keyboard switch to 单次成绩榜 and rank rule verification.
                            lp.locator('#boardTabStats').focus()
                            lp.keyboard.press('Tab')
                            expect(lp.locator('#boardTabAttempts')).to_be_focused()
                            lp.keyboard.press('Enter')
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'false')
                            expect(lp.locator('#statsBoardPanel')).to_be_hidden()
                            expect(lp.locator('#statsTable')).to_be_hidden()
                            expect(lp.locator('#attemptsPanel')).to_be_visible()
                            expect(lp.locator('#attemptsTable')).to_be_visible()
                            assert lp.locator('#boardHeadNote').text_content() != note_stats

                            expected_group_keys = []
                            for a in hist_lb['attempts']:
                                k = gkey_py(a)
                                if k not in expected_group_keys:
                                    expected_group_keys.append(k)
                            assert (('led-chaser', 1, 3, 3611) in expected_group_keys
                                    and ('led-chaser', 1, 3, 3622) in expected_group_keys
                                    and ('timer-led', 1, 3, 1500) in expected_group_keys), expected_group_keys
                            opt_texts = lp.locator('#attemptGroupSelect option').all_text_contents()
                            assert len(opt_texts) == len(expected_group_keys), (opt_texts, expected_group_keys)
                            for txt, g in zip(opt_texts, expected_group_keys):
                                assert f'题目 v{g[1]}' in txt and f'评分 v{g[2]}' in txt and f'限时 {g[3]}s' in txt, txt
                            expect(lp.locator('#attemptGroupSelect option:checked')).to_contain_text('限时 3611s')
                            expect(lp.locator('label[for="attemptGroupSelect"]')).to_have_text('同口径分组')

                            g1 = [a for a in hist_lb['attempts'] if a['limit'] == 3611]
                            dom_keys = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>[r.dataset.run,r.dataset.side])')
                            assert dom_keys == [[a['run'], a['side']] for a in g1], (dom_keys, g1)
                            ranks = [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()]
                            assert ranks == [str(i) for i in range(1, len(g1)+1)], ranks
                            # passed=True (score 95) outranks passed=False (score 99); same score 95 sorts by seconds asc.
                            pos = {a['run']+a['side']: i for i, a in enumerate(g1)}
                            rid_pass_fast, rid_pass_slow = lb_rids[4], lb_rids[5]
                            rid_fail_99 = lb_rids[4]
                            pos_fast = pos[rid_pass_fast+'B']
                            pos_slow = pos[rid_pass_slow+'A']
                            pos_fail99 = pos[rid_fail_99+'A']
                            assert pos_fast < pos_slow < pos_fail99, (pos_fast, pos_slow, pos_fail99)
                            row_fail99 = lp.locator(f'#attemptsTable tbody tr[data-run="{rid_fail_99}"][data-side="A"]')
                            assert row_fail99.locator('td').nth(2).text_content().strip() == '99'
                            expect(row_fail99.locator('td').nth(3)).to_contain_text('未过硬门槛')
                            expect(row_fail99.locator('td').nth(3).locator('.pill')).to_have_count(1)
                            row_pass1 = lp.locator(f'#attemptsTable tbody tr[data-run="{rid_pass_fast}"][data-side="B"]')
                            expect(row_pass1.locator('td').nth(3)).to_contain_text('硬门槛过')
                            assert row_pass1.locator('td').nth(1).locator('b').text_content() == g1[pos_fast]['name']
                            assert row_pass1.locator('td').nth(4).text_content().strip() == '01:30'
                            assert '复核未结束' not in lp.locator('#attemptsTable').text_content()
                            row_unpriced = lp.locator(f'#attemptsTable tbody tr[data-run="{lb_rids[0]}"][data-side="A"]')
                            assert row_unpriced.locator('td').nth(5).text_content().strip() == '—', row_unpriced.text_content()
                            row_priced = lp.locator(f'#attemptsTable tbody tr[data-run="{lb_rids[3]}"][data-side="B"]')
                            cur_lb = hist_lb['pricing']['currency']
                            assert cur_lb in row_priced.locator('td').nth(5).text_content(), row_priced.text_content()
                            expect(row_pass1.locator('a[href="/rounds/'+rid_pass_fast+'"]')).to_be_visible()
                            assert '当前分组' in lp.locator('#histFootLeaderboard').text_content()
                            assert '显示 ' in lp.locator('#histFootLeaderboard').text_content()
                            assert '硬门槛通过' in lp.locator('#histFootLeaderboard').text_content()

                            # 3. Group switch shows only that exact scope and restarts rank numbering.
                            lp.locator('#attemptGroupSelect').select_option(gkey_js(('led-chaser', 1, 3, 3622)))
                            g2_expected = [a for a in hist_lb['attempts'] if gkey_py(a) == ('led-chaser', 1, 3, 3622)]
                            dom_keys2 = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>[r.dataset.run,r.dataset.side])')
                            assert dom_keys2 == [[a['run'], a['side']] for a in g2_expected] and len(dom_keys2) > 0
                            assert all(a['task_id'] == 'led-chaser' and a['limit'] == 3622 for a in g2_expected)
                            ranks2 = [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()]
                            assert ranks2 == [str(i) for i in range(1, len(g2_expected)+1)], ranks2

                            # Task filter syncs group dropdown options and active group.
                            lp.locator('#histTaskFilter').select_option('timer-led')
                            expect(lp.locator('#attemptGroupSelect option')).to_have_count(1)
                            assert '555 单灯指示板' in lp.locator('#attemptGroupSelect option:checked').text_content()
                            assert '限时 1500s' in lp.locator('#attemptGroupSelect option:checked').text_content()
                            g3_expected = [a for a in hist_lb['attempts'] if a['task_id'] == 'timer-led']
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(len(g3_expected))
                            dom_runs_g3 = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>r.dataset.run)')
                            assert dom_runs_g3 == [a['run'] for a in g3_expected]
                            assert all(r in (lb_rids[8],) for r in dom_runs_g3)

                            # Task with zero attempt groups shows explicit empty state and no stale rows.
                            lp.locator('#histTaskFilter').select_option('led-indicator')
                            expect(lp.locator('#attemptGroupSelect option')).to_have_count(1)
                            assert '无匹配' in lp.locator('#attemptGroupSelect option').first.text_content()
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(1)
                            assert '当前筛选条件下暂无匹配的同口径分组' in lp.locator('#attemptsTable').text_content()
                            assert 'g3_model_a' not in lp.locator('#attemptsTable').text_content()
                            assert '显示 0 条' in lp.locator('#histFootLeaderboard').text_content()

                            # 4. Keyword, difficulty and reset filters in attempts board.
                            lp.locator('#histResetFilter').click()
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            assert lp.locator('#histTaskFilter').input_value() == ''
                            assert lp.locator('#histDiffFilter').input_value() == ''
                            assert lp.locator('#histSearch').input_value() == ''
                            lp.locator('#attemptGroupSelect').select_option(gkey_js(('led-chaser', 1, 3, 3611)))

                            lp.locator('#histSearch').fill('m_fail_highscore')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(1)
                            assert lp.locator('#attemptsTable tbody tr td:first-child').text_content().strip() == '1'
                            assert 'm_fail_highscore' in lp.locator('#attemptsTable tbody tr').text_content()
                            expect(lp.locator('#attemptGroupSelect option')).to_have_count(1)

                            lp.locator('#histSearch').fill('M_SUFF_LOW')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(3)
                            assert [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()] == ['1', '2', '3']

                            lp.locator('#histSearch').fill(rid_pass_slow)
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(2)
                            assert [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()] == ['1', '2']

                            lp.locator('#histSearch').fill('五灯流水')
                            opt_texts_kw = lp.locator('#attemptGroupSelect option').all_text_contents()
                            assert len(opt_texts_kw) == 2 and all('五灯流水板' in t for t in opt_texts_kw), opt_texts_kw
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))

                            lp.locator('#histSearch').fill('no_such_attempt_xyz_999')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(0)
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(1)
                            assert '暂无' in lp.locator('#attemptsTable').text_content()

                            lp.locator('#histResetFilter').click()
                            assert lp.locator('#histSearch').input_value() == ''
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))
                            lp.locator('#histDiffFilter').select_option('简单')
                            for t in lp.locator('#attemptGroupSelect option').all_text_contents():
                                assert '555 单灯指示板' in t, t
                            diff_runs = lp.locator('#attemptsTable tbody tr[data-side]').evaluate_all('rows=>rows.map(r=>r.dataset.run)')
                            assert set(diff_runs) == {lb_rids[8]} and diff_runs, diff_runs
                            lp.locator('#histResetFilter').click()
                            assert lp.locator('#histDiffFilter').input_value() == ''
                            expect(lp.locator('#attemptGroupSelect option')).to_have_count(len(expected_group_keys))
                            lp.locator('#attemptGroupSelect').select_option(gkey_js(('led-chaser', 1, 3, 3611)))
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))

                            # 5. Refresh keeps current Tab and selected attempt group.
                            lp.locator('#attemptGroupSelect').select_option(gkey_js(('led-chaser', 1, 3, 3622)))
                            lp.locator('#histRefresh').click()
                            expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(lp.locator('#histRefresh')).to_be_enabled()
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#attemptsPanel')).to_be_visible()
                            expect(lp.locator('#statsTable')).to_be_hidden()
                            expect(lp.locator('#attemptGroupSelect option:checked')).to_contain_text('限时 3622s')
                            lp.locator('#boardTabStats').click()
                            lp.locator('#histRefresh').click()
                            expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#statsTable')).to_be_visible()
                            expect(lp.locator('#attemptsPanel')).to_be_hidden()

                            # Narrow screen keeps attempts table scrollable inside .table-wrap without page overflow.
                            lp.locator('#boardTabAttempts').click()
                            lp.set_viewport_size({'width': 390, 'height': 844})
                            lp.wait_for_timeout(100)
                            assert lp.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                            wrap_a = lp.locator('#attemptsTable').evaluate('el => { const w=el.parentElement, s=getComputedStyle(w); return {sw:w.scrollWidth,cw:w.clientWidth,ox:s.overflowX}; }')
                            assert wrap_a['sw'] > wrap_a['cw'] and wrap_a['ox'] in ('auto', 'scroll'), wrap_a
                        assert lp_errors == [], lp_errors
                    finally:
                        lbctx.close()

                    # Hostile strings in history payload remain text only on both pages.
                    xctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    xp = xctx.new_page()
                    payload = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
                    def hostile_history(route):
                        data = copy.deepcopy(api_json('/history'))
                        for r in data['rounds']:
                            r['task_title'] = payload
                            r['task_difficulty'] = payload
                            r['note'] = payload
                            r['lanes'][0]['status'] = payload
                        for s in data['stats']:
                            s['task_title'] = payload
                            s['task_difficulty'] = payload
                            s['name'] = payload
                            s['model'] = payload
                            s['effort'] = payload
                        for a in data.get('attempts', []):
                            a['name'] = payload
                            a['model'] = payload
                            a['effort'] = payload
                            a['task_title'] = payload
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))
                    xp.route('**/history', hostile_history)
                    xp_errors = []
                    xp.on('pageerror', lambda e: xp_errors.append(str(e)))
                    xp.goto(base_url+'/leaderboard', wait_until='domcontentloaded')
                    expect(xp.locator('#statsTable')).to_contain_text('<img src=x')
                    assert xp.locator('#historyTable img, #historyTable script, #statsTable img, #statsTable script, #histTaskFilter option img').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], (xp_errors,)
                    xp.locator('#boardTabAttempts').click()
                    expect(xp.locator('#attemptsTable')).to_contain_text('<img src=x')
                    assert '<img src=x' in xp.locator('#attemptGroupSelect').text_content()
                    assert xp.locator('#attemptsTable img, #attemptsTable script, #attemptGroupSelect option img, #statsTable img').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], (xp_errors,)
                    xp.goto(base_url+'/history-records', wait_until='domcontentloaded')
                    expect(xp.locator('#historyTable')).to_contain_text('<img src=x')
                    assert xp.locator('#historyTable img, #historyTable script, #statsTable img, #statsTable script, #histTaskFilter option img').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], (xp_errors,)
                    xctx.close()

                    # Genuine empty history has a clear empty state and a real arena CTA.
                    ectx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    ep = ectx.new_page()
                    ep_errors, ep_starts = [], []
                    ep.on('pageerror', lambda e: ep_errors.append(str(e)))
                    ep.on('request', lambda r: ep_starts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    def empty_history(route):
                        data = copy.deepcopy(api_json('/history'))
                        data['rounds'] = []
                        data['stats'] = []
                        data['attempts'] = []
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))
                    ep.route('**/history', empty_history)
                    ep.goto(base_url+'/leaderboard', wait_until='domcontentloaded')
                    expect(ep.locator('#emptyHistory')).to_be_visible()
                    expect(ep.locator('#statsTable')).to_contain_text('暂无已保存的比赛记录，开赛交卷后自动生成战绩。')
                    expect(ep.locator('#historyTable')).to_contain_text('暂无历史轮次。运行一轮后 results.json 与赛后评审.md 会保存在 Runs 下。')
                    assert '共收录 0 轮' in ep.locator('#histFoot').text_content()
                    ep.locator('#boardTabAttempts').click()
                    expect(ep.locator('#attemptsTable')).to_contain_text('暂无符合收录口径的单次成绩')
                    assert ep.locator('#attemptsTable tbody tr[data-side]').count() == 0
                    assert ep.locator('#attemptGroupSelect option').count() == 1
                    assert ep_errors == [] and ep_starts == [] and start_posts == [], (ep_errors, ep_starts, start_posts)
                    ep.locator('#emptyHistory a[href="/arena?new=1"]').click()
                    expect(ep).to_have_url(base_url+'/arena?new=1')
                    expect(ep.locator('#setupPanel')).to_be_visible()
                    expect(ep.locator('#cards article .view').first).to_be_hidden()
                    assert ep_errors == [] and ep_starts == [] and start_posts == [], (ep_errors, ep_starts, start_posts)
                    ectx.close()
                    assert errors == [], errors
                    print('HISTORY BROWSER PASS')
                finally:
                    browser.close()
    finally:
        server.shutdown()

print('PASS')
