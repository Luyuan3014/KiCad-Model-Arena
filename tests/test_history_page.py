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


def matched_non_archive_lanes(rounds):
    return [l for r in rounds if not r.get('archive_only') for l in r['lanes'] if not l.get('archive_only')]


def lane_totals_values(lanes):
    ins = sum(l['tokens']['input'] for l in lanes if l.get('tokens'))
    cached = sum(l['tokens']['cached'] for l in lanes if l.get('tokens'))
    out = sum(l['tokens']['output'] for l in lanes if l.get('tokens'))
    cost = sum(l['cost'] for l in lanes if l.get('cost') is not None)
    return ins, cached, out, round(cost, 4), len(lanes)


def expected_totals_text(rounds):
    ins, cached, _, cost, _ = lane_totals_values(matched_non_archive_lanes(rounds))
    return ins, cached, cost


def minsec_text(s):
    s = max(0, int(s))
    return f'{s // 60:02d}:{s % 60:02d}'


GROUP_FIELDS = ('task_id', 'task_version', 'score_version', 'limit')


def group_key_json(item):
    return json.dumps([item.get(k) for k in GROUP_FIELDS], ensure_ascii=False, separators=(',', ':'))


def stats_in_group(hist, key):
    return [s for s in hist['stats'] if group_key_json(s) == key]


def check_stats_headers(table_loc):
    headers = [t.strip() for t in table_loc.locator('thead th').all_text_contents()]
    assert len(headers) == 8, headers
    assert headers[0] == '名次' and headers[-1] == '详情', headers
    assert headers[2] == '排名成功率', headers
    for tok in ('成功率', '中位分', '最佳分', '用时', '成本'):
        assert any(tok in h for h in headers), (tok, headers)
    for bad in ('工具失败', '截断证据', '胜-负-平'):
        assert not any(bad in h for h in headers), (bad, headers)


def js_pct(x):
    return '—' if x is None else f'{x * 100:.1f}%'


def js_num(v):
    if v is None:
        return '—'
    f = float(v)
    return str(int(f)) if f.is_integer() else str(v)


def assert_board_summary(page, rows, is_stats):
    models = len({r['model'] for r in rows})
    n = sum(int(s['rounds']) for s in rows) if is_stats else len(rows)
    passes = sum(int(s['passes']) for s in rows) if is_stats else sum(1 for a in rows if a.get('passed') is True)
    rate = js_pct(passes / n) if n else '—'
    for key, expected in (('models', str(models)), ('tests', str(n)), ('passes', str(passes)), ('rate', rate)):
        loc = page.locator(f'#boardSummary [data-summary="{key}"]')
        assert loc.count() == 1, (key, loc.count())
        got = loc.locator('strong').text_content().strip()
        assert got == expected, (key, got, expected)
    assert page.locator('#boardSummary [data-summary="tests"] span').text_content() == ('测试次数' if is_stats else '有效交卷数')
    rate_card = page.locator('#boardSummary [data-summary="rate"]')
    assert rate_card.locator('span').text_content() == ('实际成功率' if is_stats else '交卷通过率')
    rate_small = rate_card.locator('small').text_content()
    assert f'{passes} / {n}' in rate_small and ('合格/全部出场' if is_stats else '合格/有效交卷') in rate_small, rate_small
    assert '非排名成功率' in (rate_card.get_attribute('title') or '')
    sum_txt = page.locator('#boardSummary').text_content()
    for bad in ('passes', 'rounds', 'rank_', '#'):
        assert bad not in sum_txt, (bad, sum_txt)


def rank_rate_expected(s):
    ra = s['rank_attempts'] if 'rank_attempts' in s else s.get('rounds')
    if 'rank_success_rate' in s:
        rs = s['rank_success_rate']
    else:
        rs = (s.get('passes') or 0) / ra if isinstance(ra, (int, float)) and ra > 0 else None
    p = s.get('passes', 0)
    ra_txt = '—' if ra is None else ra
    if not isinstance(rs, (int, float)) or not isinstance(ra, (int, float)) or ra <= 0:
        return '—', f'合格 {p} / 应计 {ra_txt}', '排名成功率：—（应计次数为 0，暂无比例）'
    return f'{rs * 100:.1f}%', f'合格 {p} / 应计 {ra}', f'排名成功率：{rs * 100:.6f}%（{p}/{ra}）'


def group_scope_lanes(rounds, key, model=None):
    out = []
    for r in rounds:
        if r.get('archive_only'):
            continue
        for v in r['lanes']:
            if v.get('archive_only') or group_key_json(v) != key:
                continue
            if model is None or v.get('model') == model:
                out.append(v)
    return out


BANNED_UI_JARGON = ('四元组', 'passes', 'rounds', 'rank_', 'success_rate', 'pass_rate', 'valid_lanes',
                    '#histTotals', '#boardSummary', '恒等式', '回退全局', '前端尊重后端',
                    'ranking-review.json', 'score_version=')


def assert_stats_in_group(page, hist):
    key = page.locator('#boardGroupSelect').input_value()
    assert key
    both_sel = '#statsTable tbody tr[data-group-key], #observeTable tbody tr[data-group-key]'
    dom_keys = page.locator(both_sel).evaluate_all('rows=>rows.map(r=>r.dataset.groupKey)')
    assert all(k == key for k in dom_keys), (key, dom_keys)
    expected = stats_in_group(hist, key)
    assert len(dom_keys) == len(expected), (len(dom_keys), len(expected))
    is_off = lambda s: s['rank'] is not None and s['sufficient_sample'] is not False
    expected_off, expected_obs = [s for s in expected if is_off(s)], [s for s in expected if not is_off(s)]
    off_rows = page.locator('#statsTable tbody tr[data-group-key]')
    obs_rows = page.locator('#observeTable tbody tr[data-group-key]')
    assert off_rows.evaluate_all('rows=>rows.map(r=>r.dataset.model)') == [s['model'] for s in expected_off]
    assert obs_rows.evaluate_all('rows=>rows.map(r=>r.dataset.model)') == [s['model'] for s in expected_obs]
    assert [t.strip() for t in off_rows.locator('td:first-child').all_text_contents()] == [str(s['rank']) for s in expected_off]
    assert all(t.strip() == '–' for t in obs_rows.locator('td:first-child').all_text_contents())
    assert page.locator('#observeBoard').evaluate('el=>el.hidden') == (len(expected_obs) == 0)
    return key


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
                    assert page.locator('#attemptGroupSelect').count() == 0
                    assert page.locator('#boardGroupPicker').is_visible()
                    assert page.locator('#boardGroupSelect').is_enabled()
                    check_stats_headers(page.locator('#statsTable'))
                    check_stats_headers(page.locator('#observeTable'))
                    expect(page.locator('#boardSummary')).to_be_visible()
                    first_key = assert_stats_in_group(page, hist)
                    assert len(stats_in_group(hist, first_key)) < len(hist['stats'])
                    g_lanes = group_scope_lanes(hist['rounds'], first_key)
                    assert 0 < len(g_lanes) < len(matched_non_archive_lanes(hist['rounds']))
                    ins, cached, _, cost, _ = lane_totals_values(g_lanes)
                    tot_txt = page.locator('#histTotals').text_content()
                    assert fmt_tok(ins) in tot_txt and fmt_tok(cached) in tot_txt and f'¥{cost:.4f}' in tot_txt, tot_txt
                    assert f'现价已覆盖全部 {len(g_lanes)} 个匹配席位' in tot_txt, tot_txt
                    assert page.locator('#histTaskFilter option').count() == len(tasks.REGISTRY) + 1
                    assert page.locator('#histFootLeaderboard').is_visible()

                    # Direct refresh stays on /leaderboard and reloads the ranking data.
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url+'/leaderboard')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert_stats_in_group(page, hist)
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
                    expect(page.locator('#boardGroupPicker')).to_be_hidden()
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
                    assert_stats_in_group(page, hist)
                    page.goto(base_url+'/history-records', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')

                    # Task, difficulty and mode filters recompute rounds, leaderboard and summary over the same subset.
                    page.locator('#histTaskFilter').select_option('timer-led')
                    sub = [r for r in hist['rounds'] if r['task_id'] == 'timer-led']
                    assert page.locator('#historyTable tbody tr').count() == len(sub)
                    t_key = assert_stats_in_group(page, hist)
                    assert json.loads(t_key)[0] == 'timer-led'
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
                    expect(page.locator('#boardGroupSelect')).to_be_disabled()
                    assert page.locator('#boardGroupSelect').text_content().strip() == '无匹配的同口径分组'
                    assert '当前筛选条件下暂无榜单记录。' in page.locator('#statsTable').text_content()
                    assert '当前筛选条件下暂无历史轮次。' in page.locator('#historyTable').text_content()
                    expect(page.locator('#emptyHistory')).to_be_hidden()
                    assert '筛选后显示 0 / 6 轮' in page.locator('#histFoot').text_content()
                    page.locator('#histResetFilter').click()
                    expect(page.locator('#historyTable tbody tr')).to_have_count(6)
                    expect(page.locator('#boardGroupSelect')).to_be_enabled()
                    expect(page.locator('#histModeFilter')).to_have_count(0)
                    assert 'boards' not in hist and 'modes' not in hist and all('mode' not in s for s in hist['stats'])

                    # Keyword query narrows rounds, leaderboard and totals, with a clean reset.
                    page.locator('#histSearch').fill('单灯')
                    expect(page.locator('#historyTable tbody tr')).to_have_count(2)
                    kw_key = page.locator('#boardGroupSelect').input_value()
                    kw_expected = [s for s in stats_in_group(hist, kw_key) if '单灯' in (s['task_title'] or '')]
                    kw_rows = page.locator('#statsTable tbody tr[data-group-key], #observeTable tbody tr[data-group-key]')
                    assert kw_expected and kw_rows.count() == len(kw_expected)
                    assert kw_rows.evaluate_all('(rows,k)=>rows.every(r=>r.dataset.groupKey===k)', kw_key)
                    assert sorted(int(x) for x in page.locator('#statsTable tbody tr[data-group-key] td:first-child').all_text_contents()) == sorted(
                        s['rank'] for s in kw_expected if s['rank'] is not None and s['sufficient_sample'] is not False)
                    assert '筛选后显示 2 / 6 轮' in page.locator('#histFoot').text_content()
                    page.locator('#histSearch').fill('不存在的关键词')
                    expect(page.locator('#historyTable tbody tr')).to_have_count(1)
                    expect(page.locator('#boardGroupSelect')).to_be_disabled()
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
                        ('led-chaser', 3611, 'm_tie_run1', 92, True, 80, 'm_tie_opp1', 40, False, 200),
                        ('led-chaser', 3611, 'm_tie_run2', 92, True, 80, 'm_tie_opp2', 41, False, 201),
                        ('led-chaser', 3611, 'm_tie_next', 92, True, 90, 'm_tie_opp3', 42, False, 202),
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

                            # 1. Default board is 单题实力榜 scoped to the shared group; insufficient-sample badge and rank contract.
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'false')
                            expect(lp.locator('#statsBoardPanel')).to_be_visible()
                            expect(lp.locator('#statsTable')).to_be_visible()
                            expect(lp.locator('#attemptsPanel')).to_be_hidden()
                            expect(lp.locator('#attemptsTable')).to_be_hidden()
                            sub_txt = lp.locator('#historyPageSubtitle').text_content()
                            assert '单题实力榜' in sub_txt and '单次成绩榜' in sub_txt, sub_txt
                            assert '样本充足' in lp.locator('#boardHeadNote').text_content()
                            assert lp.locator('#attemptGroupSelect').count() == 0
                            assert lp.locator('#boardGroupPicker').is_visible()
                            check_stats_headers(lp.locator('#statsTable'))
                            check_stats_headers(lp.locator('#observeTable'))
                            assert '每个合格工程成本' not in lp.locator('#statsTable thead').text_content()
                            g1_key = gkey_js(('led-chaser', 1, 3, 3611))
                            assert lp.locator('#boardGroupSelect').input_value() == g1_key
                            g1_stats = [s for s in hist_lb['stats'] if gkey_py(s) == ('led-chaser', 1, 3, 3611)]
                            is_off = lambda st: st['rank'] is not None and st['sufficient_sample'] is not False
                            g1_off, g1_obs = [s for s in g1_stats if is_off(s)], [s for s in g1_stats if not is_off(s)]
                            stats_dom_models = lp.locator('#statsTable tbody tr[data-group-key]').evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                            assert stats_dom_models == [s['model'] for s in g1_off], (stats_dom_models, len(g1_off))
                            obs_dom_models = lp.locator('#observeTable tbody tr[data-group-key]').evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                            assert obs_dom_models == [s['model'] for s in g1_obs], (obs_dom_models, len(g1_obs))
                            assert len(stats_dom_models) + len(obs_dom_models) < len(hist_lb['stats'])
                            dom_gkeys = lp.locator('#statsTable tbody tr[data-group-key], #observeTable tbody tr[data-group-key]').evaluate_all('rows=>rows.map(r=>r.dataset.groupKey)')
                            assert dom_gkeys and all(k == g1_key for k in dom_gkeys)
                            r_suff = lp.locator('#statsTable tbody tr[data-group-key]', has_text='m_suff_low')
                            r_insuff = lp.locator('#observeTable tbody tr[data-group-key]', has_text='m_insuff_high')
                            expect(r_suff).to_have_count(1)
                            expect(r_insuff).to_have_count(1)
                            expect(lp.locator('#statsTable tbody tr', has_text='m_insuff_high')).to_have_count(0)
                            expect(lp.locator('#observeTable tbody tr', has_text='m_suff_low')).to_have_count(0)
                            st_suff = next(s for s in hist_lb['stats'] if s['model'] == 'm_suff_low' and s['limit'] == 3611)
                            st_insuff = next(s for s in hist_lb['stats'] if s['model'] == 'm_insuff_high' and s['limit'] == 3611)
                            assert st_suff['valid_lanes'] >= 3 and st_suff['sufficient_sample'] is True and st_suff['pass_rate'] < 1.0
                            assert st_suff['rank'] == 1 and st_insuff['rank'] is None
                            assert st_insuff['valid_lanes'] < 3 and st_insuff['sufficient_sample'] is False and st_insuff['pass_rate'] == 1.0

                            assert r_suff.locator('td').count() == 8 and r_insuff.locator('td').count() == 8
                            assert r_insuff.locator('td').first.text_content().strip() == '–'
                            assert r_insuff.locator('td').first.locator('span.muted').count() == 1
                            assert r_suff.locator('td').first.locator('b.mono').text_content() == '1'
                            rs_txt, s_txt, t_txt = rank_rate_expected(st_suff)
                            expect(r_suff.locator('td').nth(2)).to_contain_text(rs_txt)
                            expect(r_suff.locator('td').nth(2)).to_contain_text(s_txt)
                            assert r_suff.locator('td').nth(2).get_attribute('title') == t_txt
                            expect(r_insuff.locator('td').nth(2)).to_contain_text('100.0%')
                            assert '应计' in r_insuff.locator('td').nth(2).text_content()
                            assert '观察区' in lp.locator('#observeHeading').text_content()
                            expect(lp.locator('#observeBoard')).to_contain_text('样本不足，仅展示参考指标，不参与正式排名')
                            y_off = lp.locator('#officialBoard').bounding_box()['y']
                            y_obs = lp.locator('#observeBoard').bounding_box()['y']
                            assert y_off < y_obs, (y_off, y_obs)
                            assert_stats_in_group(lp, hist_lb)

                            obs_btn = r_insuff.locator('button[data-detail-key]')
                            expect(obs_btn).to_have_text('展开')
                            obs_btn.click()
                            obs_dkey = obs_btn.get_attribute('data-detail-key')
                            obs_det = lp.locator(f'tr.stats-detail-row[data-detail-for="{obs_dkey}"]')
                            expect(obs_det).to_be_visible()
                            expect(obs_btn).to_have_attribute('aria-expanded', 'true')
                            expect(obs_det).to_contain_text('样本不足（2/3）')
                            expect(obs_det.locator('[data-section="ref"]')).to_contain_text('交卷通过率')
                            expect(obs_det.locator('[data-section="ref"]')).to_contain_text('2 / 2')
                            obs_btn.click()
                            expect(obs_det).to_have_count(0)
                            expect(obs_btn).to_have_attribute('aria-expanded', 'false')

                            off_btn = r_suff.locator('button[data-detail-key]')
                            off_btn.click()
                            off_dkey = off_btn.get_attribute('data-detail-key')
                            off_det = lp.locator(f'tr.stats-detail-row[data-detail-for="{off_dkey}"]')
                            expect(off_det).to_be_visible()
                            ref_txt = off_det.locator('[data-section="ref"]').text_content()
                            assert f"{st_suff['wins']}-{st_suff['losses']}-{st_suff['draws']}" in ref_txt and '胜-负-平' in ref_txt and '胜率' in ref_txt
                            assert '实际成功率' in ref_txt and js_pct(st_suff['success_rate']) in ref_txt and f"{st_suff['passes']} / {st_suff['rounds']}" in ref_txt
                            assert '排名成功率' in ref_txt
                            assert js_pct(st_suff['pass_rate']) in ref_txt and f"{st_suff['passes']} / {st_suff['valid_lanes']}" in ref_txt
                            assert js_pct(st_suff['timeout_rate']) in ref_txt and js_pct(st_suff['error_rate']) in ref_txt
                            scope_txt = off_det.locator('[data-section="scope"]').text_content()
                            assert '样本充足' in scope_txt and '测试次数' in scope_txt and '有效交卷' in scope_txt
                            usage_txt = off_det.locator('[data-section="usage"]').text_content()
                            assert fmt_tok(st_suff['avg_total']) in usage_txt and '缓存命中率' in usage_txt
                            assert '工具失败' in usage_txt and '截断证据' in usage_txt
                            cost_txt = off_det.locator('[data-section="cost"]').text_content()
                            assert '每个合格工程成本' in cost_txt and '现价' in cost_txt and '当时' in cost_txt
                            off_btn.click()
                            expect(off_det).to_have_count(0)

                            assert_stats_in_group(lp, hist_lb)
                            assert lp.locator('#boardSummary [data-summary="models"]').is_visible()
                            note_stats = lp.locator('#boardHeadNote').text_content()
                            rules_txt = lp.locator('.history-controls details.rules').text_content()
                            assert '评分 v3' in rules_txt and '硬门槛通过优先' in rules_txt and '样本充足' in rules_txt
                            assert '并列' in rules_txt and '1、1、3' in rules_txt and '原始名次' in rules_txt
                            assert '筛选与汇总口径' in rules_txt and '不含对手信息' in rules_txt and '排名成功率' in rules_txt
                            for ui_txt in (rules_txt, note_stats, lp.locator('#totalsCaption').text_content(), lp.locator('#histFootLeaderboard').text_content()):
                                for bad in BANNED_UI_JARGON:
                                    assert bad not in ui_txt, (bad, ui_txt)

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
                            assert lp.locator('#boardGroupSelect').input_value() == g1_key

                            expected_group_keys = []
                            for a in hist_lb['attempts']:
                                k = gkey_py(a)
                                if k not in expected_group_keys:
                                    expected_group_keys.append(k)
                            assert (('led-chaser', 1, 3, 3611) in expected_group_keys
                                    and ('led-chaser', 1, 3, 3622) in expected_group_keys
                                    and ('timer-led', 1, 3, 1500) in expected_group_keys), expected_group_keys
                            assert len(expected_group_keys) == 3
                            opt_texts = lp.locator('#boardGroupSelect option').all_text_contents()
                            assert len(opt_texts) == len(expected_group_keys), (opt_texts, expected_group_keys)
                            for txt, g in zip(opt_texts, expected_group_keys):
                                assert f'题目 v{g[1]}' in txt and f'评分 v{g[2]}' in txt and f'限时 {minsec_text(g[3])}' in txt, txt
                                cnt = sum(1 for a in hist_lb['attempts'] if gkey_py(a) == g)
                                assert txt.endswith(f'（{cnt} 条）'), txt
                            expect(lp.locator('#boardGroupSelect option:checked')).to_contain_text(f'限时 {minsec_text(3611)}')
                            expect(lp.locator('label[for="boardGroupSelect"]')).to_have_text('同口径分组')

                            g1 = [a for a in hist_lb['attempts'] if gkey_py(a) == ('led-chaser', 1, 3, 3611)]
                            dom_keys = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>[r.dataset.run,r.dataset.side])')
                            assert dom_keys == [[a['run'], a['side']] for a in g1], (dom_keys, g1)
                            ranks = [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()]
                            assert ranks == [str(a['rank']) for a in g1], (ranks, [a['rank'] for a in g1])
                            pos_model = {a['model']: i for i, a in enumerate(g1)}
                            i_t1, i_t2 = sorted((pos_model['m_tie_run1'], pos_model['m_tie_run2']))
                            assert i_t2 == i_t1 + 1 and g1[i_t1]['run'] != g1[i_t2]['run'], [
                                (a['model'], a['passed'], a['score'], a['seconds'], a['rank']) for a in g1]
                            assert g1[i_t1]['passed'] is g1[i_t2]['passed'] is True
                            assert g1[i_t1]['score'] == g1[i_t2]['score'] == 92 and g1[i_t1]['seconds'] == g1[i_t2]['seconds'] == 80
                            assert ranks[i_t1] == ranks[i_t2] == '5'
                            assert g1[i_t2 + 1]['model'] == 'm_tie_next' and ranks[i_t2 + 1] == '7'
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

                            # 3. Group switch shows only that exact scope and displays backend rank.
                            lp.locator('#boardGroupSelect').select_option(gkey_js(('led-chaser', 1, 3, 3622)))
                            g2_expected = [a for a in hist_lb['attempts'] if gkey_py(a) == ('led-chaser', 1, 3, 3622)]
                            dom_keys2 = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>[r.dataset.run,r.dataset.side])')
                            assert dom_keys2 == [[a['run'], a['side']] for a in g2_expected] and len(dom_keys2) > 0
                            assert all(a['task_id'] == 'led-chaser' and a['limit'] == 3622 for a in g2_expected)
                            ranks2 = [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()]
                            assert ranks2 == [str(a['rank']) for a in g2_expected], ranks2

                            # Task filter syncs group dropdown options and active group.
                            lp.locator('#histTaskFilter').select_option('timer-led')
                            expect(lp.locator('#boardGroupSelect option')).to_have_count(1)
                            assert '555 单灯指示板' in lp.locator('#boardGroupSelect option:checked').text_content()
                            assert f'限时 {minsec_text(1500)}' in lp.locator('#boardGroupSelect option:checked').text_content()
                            g3_expected = [a for a in hist_lb['attempts'] if a['task_id'] == 'timer-led']
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(len(g3_expected))
                            dom_runs_g3 = lp.locator('#attemptsTable tbody tr').evaluate_all('rows=>rows.map(r=>r.dataset.run)')
                            assert dom_runs_g3 == [a['run'] for a in g3_expected]
                            assert all(r in (lb_rids[8],) for r in dom_runs_g3)

                            # Task with zero matching groups disables picker and shows clear empty states in both tables.
                            lp.locator('#histTaskFilter').select_option('led-indicator')
                            expect(lp.locator('#boardGroupSelect option')).to_have_count(1)
                            expect(lp.locator('#boardGroupSelect')).to_be_disabled()
                            assert '无匹配的同口径分组' in lp.locator('#boardGroupSelect option').first.text_content()
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(1)
                            assert '当前筛选条件下暂无匹配的同口径分组' in lp.locator('#attemptsTable').text_content()
                            assert 'g3_model_a' not in lp.locator('#attemptsTable').text_content()
                            assert '显示 0 条' in lp.locator('#histFootLeaderboard').text_content()
                            expect(lp.locator('#statsTable tbody tr')).to_have_count(1)
                            assert '暂无' in lp.locator('#statsTable').text_content()

                            # 4. Keyword, difficulty and reset filters in attempts board.
                            lp.locator('#histResetFilter').click()
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            assert lp.locator('#histTaskFilter').input_value() == ''
                            assert lp.locator('#histDiffFilter').input_value() == ''
                            assert lp.locator('#histSearch').input_value() == ''
                            expect(lp.locator('#boardGroupSelect')).to_be_enabled()
                            lp.locator('#boardGroupSelect').select_option(g1_key)

                            lp.locator('#histSearch').fill('m_fail_highscore')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(1)
                            expected_fail_rank = str(next(a['rank'] for a in g1 if a['model'] == 'm_fail_highscore'))
                            assert expected_fail_rank != '1'
                            assert lp.locator('#attemptsTable tbody tr td:first-child').text_content().strip() == expected_fail_rank
                            assert 'm_fail_highscore' in lp.locator('#attemptsTable tbody tr').text_content()
                            expect(lp.locator('#boardGroupSelect option')).to_have_count(1)
                            assert lp.locator('#boardGroupSelect').input_value() == g1_key

                            lp.locator('#histSearch').fill('M_SUFF_LOW')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(3)
                            expected_low_ranks = [str(a['rank']) for a in g1 if a['model'] == 'm_suff_low']
                            assert [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()] == expected_low_ranks
                            assert expected_low_ranks != ['1', '2', '3']

                            lp.locator('#histSearch').fill(rid_pass_slow)
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(2)
                            expected_rid_ranks = [str(a['rank']) for a in g1 if a['run'] == rid_pass_slow]
                            assert [t.strip() for t in lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents()] == expected_rid_ranks
                            assert expected_rid_ranks != ['1', '2']

                            # A single rank-3 row keeps original rank 3 after narrowing to its keyword, then restores full list with ties 5,5 -> 7.
                            rank3_row = next(a for a in g1 if a['rank'] == 3)
                            lp.locator('#histSearch').fill(rank3_row['run'])
                            rank3_dom = lp.locator(f'#attemptsTable tbody tr[data-run="{rank3_row["run"]}"][data-side="{rank3_row["side"]}"]')
                            expect(rank3_dom).to_have_count(1)
                            assert rank3_dom.locator('td:first-child').text_content().strip() == '3'

                            lp.locator('#histSearch').fill('m_tie_run')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(2)
                            assert lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents() == ['5', '5']

                            lp.locator('#histSearch').fill('')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))
                            assert lp.locator('#attemptsTable tbody tr td:first-child').all_text_contents() == [str(a['rank']) for a in g1]
                            assert lp.locator('#boardGroupSelect').input_value() == g1_key

                            lp.locator('#histSearch').fill('五灯流水')
                            opt_texts_kw = lp.locator('#boardGroupSelect option').all_text_contents()
                            assert len(opt_texts_kw) == 2 and all('五灯流水板' in t for t in opt_texts_kw), opt_texts_kw
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))

                            lp.locator('#histSearch').fill('no_such_attempt_xyz_999')
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(0)
                            expect(lp.locator('#attemptsTable tbody tr')).to_have_count(1)
                            assert '暂无' in lp.locator('#attemptsTable').text_content()
                            expect(lp.locator('#boardGroupSelect')).to_be_disabled()
                            assert '暂无' in lp.locator('#statsTable').text_content()

                            lp.locator('#histResetFilter').click()
                            assert lp.locator('#histSearch').input_value() == ''
                            expect(lp.locator('#boardGroupSelect')).to_be_enabled()
                            lp.locator('#boardGroupSelect').select_option(g1_key)
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))
                            lp.locator('#histDiffFilter').select_option('简单')
                            for t in lp.locator('#boardGroupSelect option').all_text_contents():
                                assert '555 单灯指示板' in t, t
                            diff_runs = lp.locator('#attemptsTable tbody tr[data-side]').evaluate_all('rows=>rows.map(r=>r.dataset.run)')
                            assert set(diff_runs) == {lb_rids[8]} and diff_runs, diff_runs
                            lp.locator('#histResetFilter').click()
                            assert lp.locator('#histDiffFilter').input_value() == ''
                            expect(lp.locator('#boardGroupSelect option')).to_have_count(len(expected_group_keys))
                            lp.locator('#boardGroupSelect').select_option(g1_key)
                            expect(lp.locator('#attemptsTable tbody tr[data-side]')).to_have_count(len(g1))

                            # 5. Tab switch keeps selected group and statsTable never mixes other groups; refresh keeps Tab and group.
                            g2_key = gkey_js(('led-chaser', 1, 3, 3622))
                            lp.locator('#boardGroupSelect').select_option(g2_key)
                            lp.locator('#boardTabStats').click()
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#statsTable')).to_be_visible()
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key
                            assert_stats_in_group(lp, hist_lb)
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key
                            g2_all_stats = [s for s in hist_lb['stats'] if gkey_py(s) == ('led-chaser', 1, 3, 3622)]
                            g2_off = [s['model'] for s in g2_all_stats if s['rank'] is not None and s['sufficient_sample'] is not False]
                            g2_obs = [s['model'] for s in g2_all_stats if not (s['rank'] is not None and s['sufficient_sample'] is not False)]
                            g2_stats_models = lp.locator('#statsTable tbody tr[data-group-key]').evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                            assert g2_stats_models == g2_off
                            g2_obs_models = lp.locator('#observeTable tbody tr[data-group-key]').evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                            assert g2_obs_models == g2_obs
                            assert '暂无达到排名门槛（有效交卷 ≥ 3 次）的模型' in lp.locator('#statsTable').text_content()
                            for txt, g in zip(lp.locator('#boardGroupSelect option').all_text_contents(), expected_group_keys):
                                cnt = sum(1 for s in hist_lb['stats'] if gkey_py(s) == g)
                                assert txt.endswith(f'（{cnt} 条）'), txt
                            lp.locator('#boardTabAttempts').click()
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key
                            lp.locator('#histRefresh').click()
                            expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(lp.locator('#histRefresh')).to_be_enabled()
                            expect(lp.locator('#boardTabAttempts')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#attemptsPanel')).to_be_visible()
                            expect(lp.locator('#statsTable')).to_be_hidden()
                            expect(lp.locator('#boardGroupSelect option:checked')).to_contain_text(f'限时 {minsec_text(3622)}')
                            lp.locator('#boardTabStats').click()
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key
                            assert_stats_in_group(lp, hist_lb)
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key
                            lp.locator('#histRefresh').click()
                            expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                            expect(lp.locator('#boardTabStats')).to_have_attribute('aria-pressed', 'true')
                            expect(lp.locator('#statsTable')).to_be_visible()
                            expect(lp.locator('#attemptsPanel')).to_be_hidden()
                            assert lp.locator('#boardGroupSelect').input_value() == g2_key

                            # pass_time_n drives time median n; null avg/best scores never render "null".
                            def stat_meta_history(route):
                                payload = copy.deepcopy(api_json('/history'))
                                for s in payload['stats']:
                                    if s['model'] == 'm_suff_low' and s['limit'] == 3611:
                                        s['passes'] = 5
                                        s['pass_time_n'] = 2
                                        s['median_seconds'] = 150
                                        s['avg_score'] = None
                                        s['best_score'] = None
                                route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(payload, ensure_ascii=False))
                            lp.route('**/history', stat_meta_history)
                            try:
                                lp.locator('#histRefresh').click()
                                expect(lp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                                lp.locator('#boardGroupSelect').select_option(g1_key)
                                row_meta = lp.locator('#statsTable tbody tr[data-group-key]', has_text='m_suff_low')
                                time_cell = row_meta.locator('td').nth(5)
                                expect(time_cell).to_contain_text('(n=2)')
                                assert '(n=5)' not in time_cell.text_content()
                                assert time_cell.get_attribute('title') == '通过作品用时中位数（仅计有效用时）'
                                score_title = row_meta.locator('td').nth(3).get_attribute('title') or ''
                                assert 'null' not in score_title and '均分 —' in score_title and '最高 —' in score_title, score_title
                                assert row_meta.locator('td').nth(4).text_content().strip() == '—'
                            finally:
                                lp.unroute('**/history', stat_meta_history)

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

                    # Batch 3 browser checks: official/observe split, success_rate lead, attribution detail, summary cards, filters.
                    runs_b3 = tmp/'runs_b3'
                    runs_b3.mkdir()
                    pricing_b3 = tmp/'pricing_b3.json'
                    pricing_b3.write_text(json.dumps({
                        'currency': '¥', 'models': {mA: {'input': 10, 'cached': 2, 'output': 30}},
                    }), encoding='utf-8')

                    def b3_lane(model, score, passed, lim, status='已交卷', audit='complete', seconds=100):
                        d = lane_dict(model, eA, score, passed, 'led-chaser', 'standard', lim, seconds, 100000)
                        d['status'] = status
                        d['audit_status'] = audit
                        return d

                    lim1, lim2 = 3701, 3702
                    b3_plan = []
                    for mdl in ('m_b3_top_a', 'm_b3_top_b'):
                        b3_plan.extend((mdl, 90, True, dict(seconds=100)) for _ in range(3))
                    b3_plan.extend([
                        ('m_b3_second', 70, True, dict(seconds=120)), ('m_b3_second', 70, True, dict(seconds=120)),
                        ('m_b3_second', 50, False, dict(seconds=120)),
                    ])
                    b3_plan.extend([
                        ('m_b3_attr', 90, True, dict(seconds=100)),
                        ('m_b3_attr', 85, True, dict(seconds=110)),
                        ('m_b3_attr', 80, True, dict(seconds=120)),
                        ('m_b3_attr', 40, False, dict(seconds=60)),
                        ('m_b3_attr', None, False, dict(status='已超时', seconds=30)),
                        ('m_b3_attr', None, False, dict(status='已超时', seconds=35)),
                        ('m_b3_attr', None, False, dict(status='已停止', seconds=40)),
                        ('m_b3_attr', None, False, dict(status='调用异常', seconds=20)),
                        ('m_b3_attr', 66, False, dict(audit='pending', seconds=50)),
                        ('m_b3_attr', 55, False, dict(audit='failed', seconds=55)),
                        ('m_b3_attr', 44, False, dict(status='已取消', audit='complete', seconds=60)),
                    ])
                    b3_plan.extend([
                        (mA, 60, True, dict(seconds=50)), (mA, 40, False, dict(seconds=60)), (mA, 45, False, dict(seconds=65)),
                        (mA, None, False, dict(status='已超时', seconds=30)), (mA, None, False, dict(status='已超时', seconds=32)),
                    ])
                    b3_plan.extend([('m_b3_obs_perfect', 96, True, dict(seconds=90)), ('m_b3_obs_perfect', 98, True, dict(seconds=110))])
                    b3_plan.extend([
                        ('m_b3_obs_one', 80, True, dict(seconds=70)),
                        ('m_b3_obs_one', None, False, dict(status='已超时', seconds=30)),
                        ('m_b3_obs_one', None, False, dict(status='已超时', seconds=31)),
                    ])
                    for n, (mdl, sc, ps, kw) in enumerate(b3_plan, start=1):
                        folder = runs_b3/f'20261228-12{n:04d}-{n:06d}'
                        folder.mkdir()
                        ls = [b3_lane(mdl, sc, ps, lim1, **kw), b3_lane(f'm_b3_fill_{n}', 20, False, lim1, seconds=80 + n)]
                        (folder/'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
                        (folder/'自动评审.md').write_text('# 离线 B3 测试\n', encoding='utf-8')
                    for n, (sa, sb) in enumerate(((92, 91), (93, 90)), start=1):
                        folder = runs_b3/f'20261228-13{n:04d}-{n:06d}'
                        folder.mkdir()
                        ls = [b3_lane('m_b3_g2_obs', sa, True, lim2), b3_lane(f'm_b3_g2_fill_{n}', 30, False, lim2)]
                        (folder/'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
                        (folder/'自动评审.md').write_text('# 离线 B3 G2\n', encoding='utf-8')

                    g1_b3_key = gkey_js(('led-chaser', 1, 3, lim1))
                    g2_b3_key = gkey_js(('led-chaser', 1, 3, lim2))
                    b3ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    b3p = b3ctx.new_page()
                    b3p.set_default_timeout(10000)
                    b3_errors = []
                    b3p.on('pageerror', lambda e: b3_errors.append(str(e)))
                    try:
                        with patch.object(arena, 'RUNS', runs_b3), patch.object(arena, 'PRICING_FILE', pricing_b3):
                            arena.history_cache['key'] = None
                            try:
                                hist_b3 = api_json('/history')
                                b3p.goto(base_url+'/leaderboard', wait_until='domcontentloaded')
                                expect(b3p.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                                b3p.locator('#boardGroupSelect').select_option(g1_b3_key)
                                assert b3p.locator('#boardGroupSelect').input_value() == g1_b3_key

                                check_stats_headers(b3p.locator('#statsTable'))
                                check_stats_headers(b3p.locator('#observeTable'))
                                g1_b3_stats = [s for s in hist_b3['stats'] if gkey_py(s) == ('led-chaser', 1, 3, lim1)]
                                is_off_b3 = lambda st: st['rank'] is not None and st['sufficient_sample'] is not False
                                exp_off_b3 = [s for s in g1_b3_stats if is_off_b3(s)]
                                exp_obs_b3 = [s for s in g1_b3_stats if not is_off_b3(s)]
                                assert len(exp_off_b3) == 5 and len(exp_obs_b3) >= 2, (len(exp_off_b3), len(exp_obs_b3))

                                off_tr = b3p.locator('#statsTable tbody tr[data-group-key]')
                                obs_tr = b3p.locator('#observeTable tbody tr[data-group-key]')
                                assert off_tr.count() == 5 and obs_tr.count() == len(exp_obs_b3)
                                assert [t.strip() for t in off_tr.locator('td:first-child').all_text_contents()] == [str(s['rank']) for s in exp_off_b3] == ['1', '1', '3', '4', '5']
                                off_models_dom = off_tr.evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                                assert {off_models_dom[0], off_models_dom[1]} == {'m_b3_top_a', 'm_b3_top_b'}
                                assert off_models_dom[2:] == ['m_b3_second', 'm_b3_attr', mA]
                                assert all(t.strip() == '–' for t in obs_tr.locator('td:first-child').all_text_contents())
                                obs_models_dom = obs_tr.evaluate_all('rows=>rows.map(r=>r.dataset.model)')
                                assert 'm_b3_obs_perfect' in obs_models_dom and 'm_b3_obs_one' in obs_models_dom
                                expect(b3p.locator('#statsTable tr', has_text='m_b3_obs_perfect')).to_have_count(0)
                                expect(b3p.locator('#statsTable tr', has_text='m_b3_obs_one')).to_have_count(0)
                                obs_one_main = b3p.locator('#observeTable tbody tr[data-group-key]', has_text='m_b3_obs_one')
                                expect(obs_one_main.locator('td').nth(2)).to_contain_text('33.3%')
                                expect(obs_one_main.locator('td').nth(2)).to_contain_text('合格 1 / 应计 3')
                                assert_board_summary(b3p, g1_b3_stats, True)
                                note_b3 = b3p.locator('#boardHeadNote').text_content()
                                assert '排名成功率' in note_b3 and '观察区' in note_b3 and '并列同名次' in note_b3, note_b3

                                obs_per_row = b3p.locator('#observeTable tbody tr[data-group-key]', has_text='m_b3_obs_perfect')
                                obs_per_btn = obs_per_row.locator('button[data-detail-key]')
                                obs_per_btn.click()
                                obs_per_key = obs_per_btn.get_attribute('data-detail-key')
                                det_obs_per = b3p.locator(f'tr.stats-detail-row[data-detail-for="{obs_per_key}"]')
                                expect(det_obs_per).to_be_visible()
                                expect(det_obs_per.locator('[data-section="scope"]')).to_contain_text('样本不足（2/3）')
                                expect(det_obs_per.locator('[data-section="ref"]')).to_contain_text('交卷通过率')
                                expect(det_obs_per.locator('[data-section="ref"]')).to_contain_text('100.0%')
                                obs_per_btn.click()
                                expect(det_obs_per).to_have_count(0)

                                attr_row = b3p.locator('#statsTable tbody tr[data-group-key]', has_text='m_b3_attr')
                                st_attr = next(s for s in exp_off_b3 if s['model'] == 'm_b3_attr')
                                assert (st_attr['rounds'], st_attr['valid_lanes'], st_attr['passes']) == (11, 4, 3)
                                assert (st_attr['rank_attempts'], st_attr['rank_excluded'], st_attr['rank_pending'], st_attr['stops_pending'], st_attr['model_failures']) == (7, 0, 4, 1, 0), st_attr
                                assert abs(st_attr['rank_success_rate'] - 3 / 7) < 1e-12 and abs(st_attr['success_rate'] - 3 / 11) < 1e-12 and abs(st_attr['pass_rate'] - 0.75) < 1e-12
                                attr_main_rate = attr_row.locator('td').nth(2)
                                expect(attr_main_rate).to_contain_text(js_pct(3 / 7))
                                expect(attr_main_rate).to_contain_text('合格 3 / 应计 7')
                                assert '27.3%' not in attr_main_rate.text_content() and '75.0%' not in attr_main_rate.text_content()
                                assert attr_main_rate.get_attribute('title') == f'排名成功率：{3 / 7 * 100:.6f}%（3/7）'
                                attr_btn = attr_row.locator('button[data-detail-key]')
                                attr_btn.click()
                                dkey = attr_btn.get_attribute('data-detail-key')
                                det = b3p.locator(f'tr.stats-detail-row[data-detail-for="{dkey}"]')
                                expect(det).to_be_visible()
                                assert det.locator('td').get_attribute('colspan') == '8'
                                scope_d = det.locator('[data-section="scope"]')
                                expect(scope_d).to_contain_text(st_attr['task_title'])
                                expect(scope_d).to_contain_text('题目 v1')
                                expect(scope_d).to_contain_text('评分 v3')
                                expect(scope_d).to_contain_text(f"{st_attr['limit']}s")
                                expect(scope_d).to_contain_text('样本充足')
                                ref_d = det.locator('[data-section="ref"]')
                                expect(ref_d).to_contain_text('实际成功率')
                                expect(ref_d).to_contain_text(js_pct(st_attr['success_rate']))
                                expect(ref_d).to_contain_text(f"{st_attr['passes']} / {st_attr['rounds']}")
                                expect(ref_d).to_contain_text(js_pct(st_attr['pass_rate']))
                                expect(ref_d).to_contain_text('3 / 4')
                                expect(ref_d).to_contain_text(js_num(st_attr['avg_score']))
                                expect(ref_d).to_contain_text(f"{st_attr['wins']}-{st_attr['losses']}-{st_attr['draws']}")
                                expect(ref_d).to_contain_text(js_pct(st_attr['timeout_rate']))
                                expect(ref_d).to_contain_text(js_pct(st_attr['error_rate']))
                                attr_card = det.locator('[data-section="attr"]')
                                expected_buckets = dict(passed=3, hard_gate_failed=1, timeouts=2, stopped=1, errors=1, audit_incomplete=2, other=1)
                                for bk, bv in expected_buckets.items():
                                    assert st_attr['attribution'][bk] == bv, (bk, st_attr['attribution'])
                                    btxt = attr_card.locator(f'[data-attr="{bk}"]').text_content()
                                    assert str(bv) in btxt, (bk, btxt)
                                for label in ('硬门槛通过', '未过硬门槛', '超时', '主动停止', '调用/运行异常', '复核不完整', '其他'):
                                    expect(attr_card).to_contain_text(label)
                                expect(attr_card).to_contain_text('归因合计')
                                expect(attr_card).to_contain_text('11')
                                for fld, fv in (('rank_attempts', 7), ('rank_excluded', 0), ('rank_pending', 4), ('stops_pending', 1), ('model_failures', 0)):
                                    assert attr_card.locator(f'[data-rank-field="{fld}"]').text_content().strip() == str(fv), fld
                                for lbl in ('应计次数', '排除次数', '暂缓次数', '待审停止', '确认模型失败'):
                                    expect(attr_card).to_contain_text(lbl)
                                cost_d = det.locator('[data-section="cost"]')
                                expect(cost_d).to_contain_text('每个合格工程成本')
                                expect(cost_d).to_contain_text('现价')
                                expect(cost_d).to_contain_text('当时')
                                usage_d = det.locator('[data-section="usage"]')
                                for tok in ('平均输入 Token', '平均输出 Token', '平均总 Token', '缓存命中率', '累计成本', '工具失败', '截断证据'):
                                    expect(usage_d).to_contain_text(tok)
                                expect(usage_d).to_contain_text(js_pct(st_attr['cache_hit']))

                                attr_btn.focus()
                                b3p.keyboard.press('Enter')
                                expect(det).to_have_count(0)
                                expect(attr_btn).to_have_attribute('aria-expanded', 'false')
                                b3p.keyboard.press('Space')
                                expect(b3p.locator(f'tr.stats-detail-row[data-detail-for="{dkey}"]')).to_be_visible()
                                attr_btn.click()
                                expect(b3p.locator('tr.stats-detail-row')).to_have_count(0)

                                row_ma = b3p.locator('#statsTable tbody tr[data-group-key]').filter(has=b3p.locator('td', has_text=mA))
                                st_ma = next(s for s in exp_off_b3 if s['model'] == mA)
                                row_ma = b3p.locator(f'#statsTable tbody tr[data-group-key][data-model="{mA}"]')
                                expect(row_ma).to_have_count(1)
                                ma_cost_cell = row_ma.locator('td').nth(6)
                                expect(ma_cost_cell).to_contain_text(f"¥{st_ma['avg_cost']:.4f}")
                                expect(ma_cost_cell).to_contain_text('现价估算')
                                ma_btn = row_ma.locator('button[data-detail-key]')
                                ma_btn.click()
                                ma_det = b3p.locator(f"tr.stats-detail-row[data-detail-for='{ma_btn.get_attribute('data-detail-key')}']")
                                expect(ma_det.locator('[data-section="cost"]')).to_contain_text(f"¥{st_ma['total_cost']:.4f}")
                                expect(ma_det.locator('[data-section="cost"]')).to_contain_text('每个合格工程成本')
                                ma_btn.click()
                                expect(b3p.locator('tr.stats-detail-row')).to_have_count(0)

                                unpr_btn = obs_per_row.locator('button[data-detail-key]')
                                unpr_btn.click()
                                price_open_btn = det_obs_per.locator('button.price-open').first
                                expect(price_open_btn).to_be_visible()
                                price_open_btn.click()
                                expect(b3p.locator('#priceModal')).to_be_visible()
                                b3p.keyboard.press('Escape')
                                expect(b3p.locator('#priceModal')).to_be_hidden()
                                expect(det_obs_per).to_be_visible()
                                unpr_btn.click()
                                expect(b3p.locator('tr.stats-detail-row')).to_have_count(0)

                                b3p.locator('#histSearch').fill('m_b3_second')
                                expect(b3p.locator('#statsTable tbody tr[data-group-key]')).to_have_count(1)
                                assert b3p.locator('#statsTable tbody tr[data-group-key] td:first-child').text_content().strip() == '3'
                                expect(b3p.locator('#observeTable tbody tr[data-group-key]')).to_have_count(0)
                                expect(b3p.locator('#observeBoard')).to_be_hidden()
                                sec_row_stat = next(s for s in g1_b3_stats if s['model'] == 'm_b3_second')
                                assert_board_summary(b3p, [sec_row_stat], True)

                                b3p.locator('#histSearch').fill('m_b3_obs')
                                expect(b3p.locator('#statsTable tbody tr[data-group-key]')).to_have_count(0)
                                expect(b3p.locator('#observeTable tbody tr[data-group-key]')).to_have_count(2)
                                assert '暂无达到排名门槛（有效交卷 ≥ 3 次）的模型' in b3p.locator('#statsTable').text_content()
                                exp_obs_kw = [s for s in g1_b3_stats if 'm_b3_obs' in s['model']]
                                assert_board_summary(b3p, exp_obs_kw, True)

                                b3p.locator('#histResetFilter').click()
                                b3p.locator('#boardGroupSelect').select_option(g1_b3_key)
                                b3p.locator('#boardTabAttempts').click()
                                expect(b3p.locator('#attemptsPanel')).to_be_visible()
                                g1_b3_att = [a for a in hist_b3['attempts'] if gkey_py(a) == ('led-chaser', 1, 3, lim1)]
                                assert len(g1_b3_att) == b3p.locator('#attemptsTable tbody tr[data-side]').count()
                                assert_board_summary(b3p, g1_b3_att, False)

                                b3p.locator('#boardTabStats').click()
                                b3p.locator('#boardGroupSelect').select_option(g2_b3_key)
                                expect(b3p.locator('#statsTable tbody tr[data-group-key]')).to_have_count(0)
                                g2_b3_stats = [s for s in hist_b3['stats'] if gkey_py(s) == ('led-chaser', 1, 3, lim2)]
                                assert b3p.locator('#observeTable tbody tr[data-group-key]').count() == len(g2_b3_stats)
                                expect(b3p.locator('#observeBoard')).to_be_visible()
                                assert '暂无达到排名门槛（有效交卷 ≥ 3 次）的模型' in b3p.locator('#statsTable').text_content()
                                assert_board_summary(b3p, g2_b3_stats, True)
                                assert b3_errors == [], b3_errors
                            finally:
                                arena.history_cache['key'] = None
                    finally:
                        b3ctx.close()

                    # Batch 4 summary scope: seat-level Token/cost totals, archive exclusion, visible board summary sync.
                    sctx4 = browser.new_context(viewport={'width': 1440, 'height': 960})
                    sp4 = sctx4.new_page()
                    sp4.set_default_timeout(10000)
                    s4_errors = []
                    sp4.on('pageerror', lambda e: s4_errors.append(str(e)))
                    try:
                        def s4_lane(model, tin, tc, tout, cost, cstart, passed, score, tid, lim, archive=False):
                            return dict(model=model, effort='high', status='已交卷', score=None if archive else score,
                                        score_version=3, task_version=1, task_id=tid, limit=lim,
                                        passed=None if archive else passed, audit_status='archive' if archive else 'complete',
                                        archive_only=archive, seconds=100, score_detail=[], groups={}, note='rival_note_only',
                                        tokens={'input': tin, 'cached': tc, 'output': tout, 'total': tin + tout},
                                        cost=cost, cost_complete=True, usage_state='complete',
                                        cost_at_start=cstart, cost_at_start_currency='¥', cost_at_start_complete=True)

                        t1_diff = tasks.get_task('led-chaser')['difficulty'] or ''
                        t2_diff = tasks.get_task('timer-led')['difficulty'] or ''
                        sum_rounds = []

                        def add_sum_round(rid, tid, lim, diff, la, lb, r_arch=False):
                            sum_rounds.append(dict(run=rid, lanes=[la, lb], task_id=tid, task_version=1, score_version=3,
                                                   task_title=tasks.get_task(tid)['title'], task_difficulty=diff,
                                                   archive_only=r_arch, legacy=r_arch, winner='A', counted=not r_arch, note='轮次备注关键词'))

                        add_sum_round('20261228-120000-000001', 'led-chaser', 1200, t1_diff,
                                      s4_lane('alpha_model_x', 1000, 200, 300, 0.5, 0.4, True, 90, 'led-chaser', 1200),
                                      s4_lane('beta_model_y', 4000, 1000, 1000, 10.0, 8.0, False, 30, 'led-chaser', 1200))
                        add_sum_round('20261228-120000-000002', 'led-chaser', 1200, t1_diff,
                                      s4_lane('alpha_model_x', 2000, 400, 600, 1.0, 0.8, False, 60, 'led-chaser', 1200),
                                      s4_lane('beta_model_y', 5000, 1500, 2000, 20.0, 16.0, True, 95, 'led-chaser', 1200))
                        add_sum_round('20261228-120000-000003', 'led-chaser', 1200, t1_diff,
                                      s4_lane('alpha_model_x', 3000, 600, 900, 1.5, 1.2, True, 88, 'led-chaser', 1200),
                                      s4_lane('beta_model_y', 9000, 3000, 3000, 30.0, 24.0, False, 50, 'led-chaser', 1200))
                        # Archive round whose lane A reuses alpha_model_x id and carries big usage.
                        add_sum_round('20261228-120000-000004', 'led-chaser', 1200, t1_diff,
                                      s4_lane('alpha_model_x', 7000, 1000, 2000, 50.0, 40.0, False, None, 'led-chaser', 1200, archive=True),
                                      s4_lane('beta_model_y', 8000, 1000, 3000, 60.0, 50.0, False, None, 'led-chaser', 1200, archive=True), r_arch=True)
                        # Non-archive round containing one archive-only seat plus a normal rival seat.
                        add_sum_round('20261228-120000-000005', 'timer-led', 1500, t2_diff,
                                      s4_lane('alpha_model_x', 500, 100, 200, 0.2, 0.2, True, 85, 'timer-led', 1500),
                                      s4_lane('beta_model_y', 1500, 300, 500, 2.0, 2.0, False, 55, 'timer-led', 1500))
                        add_sum_round('20261228-120000-000006', 'led-chaser', 1200, t1_diff,
                                      s4_lane('alpha_model_x', 6500, 500, 1500, 40.0, 30.0, False, None, 'led-chaser', 1200, archive=True),
                                      s4_lane('beta_model_y', 2500, 500, 1000, 5.0, 4.0, True, 91, 'led-chaser', 1200))

                        sum_stats, sum_attempts, acc = [], [], {}
                        for r in sum_rounds:
                            if r['archive_only']:
                                continue
                            for side, v in zip('AB', r['lanes']):
                                if v.get('archive_only'):
                                    continue
                                sum_attempts.append(dict(run=r['run'], side=side, model=v['model'], name=v['model'], effort=v['effort'],
                                    task_id=v['task_id'], task_version=v['task_version'], score_version=v['score_version'], limit=v['limit'],
                                    task_title=r['task_title'], task_difficulty=r['task_difficulty'],
                                    score=v['score'], passed=v['passed'], seconds=v['seconds'], cost=v['cost'], rank=1))
                                k = (v['task_id'], v['task_version'], v['score_version'], v['limit'], v['model'])
                                acc.setdefault(k, []).append(v)
                        for (tid, tv, sv, lim, model), vs in acc.items():
                            r0 = next(r for r in sum_rounds if r['task_id'] == tid and r['lanes'][0]['limit'] == lim)
                            rnds, passes, valid = len(vs), sum(1 for v in vs if v['passed'] is True), len(vs)
                            sum_stats.append(dict(model=model, name=model, effort='high', task_id=tid, task_version=tv, score_version=sv, limit=lim,
                                task_title=r0['task_title'], task_difficulty=r0['task_difficulty'], rounds=rnds, valid_lanes=valid, passes=passes,
                                sufficient_sample=valid >= 3, pass_rate=round(passes / valid, 4) if valid else None,
                                success_rate=round(passes / rnds, 4) if rnds else None, median_score=80, best_score=90, avg_score=80,
                                median_seconds=100, pass_time_n=passes, wins=0, losses=0, draws=0, games=0, rank=None, attribution={},
                                rank_attempts=rnds, rank_success_rate=(passes / rnds if rnds else None),
                                rank_excluded=0, rank_pending=0, stops_pending=0, model_failures=0))
                        for gk in {(s['task_id'], s['task_version'], s['score_version'], s['limit']) for s in sum_stats}:
                            grp = sorted([s for s in sum_stats if (s['task_id'], s['task_version'], s['score_version'], s['limit']) == gk],
                                         key=lambda s: (s['sufficient_sample'], s['success_rate']), reverse=True)
                            last_r, prev = 0, None
                            for i, s in enumerate(grp):
                                if s['sufficient_sample']:
                                    if i == 0 or s['success_rate'] != prev:
                                        last_r = i + 1
                                    prev = s['success_rate']
                                    s['rank'] = last_r
                        sum_hist = dict(rounds=sum_rounds, stats=sum_stats, attempts=sum_attempts, pricing={'currency': '¥'}, totals={})

                        def s4_hist(route):
                            route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(sum_hist, ensure_ascii=False))

                        def assert_totals(expected_lanes):
                            ins, cached, out, cost, nlanes = lane_totals_values(expected_lanes)
                            txt = sp4.locator('#histTotals').text_content()
                            assert f'输入+输出 {fmt_tok(ins + out)}' in txt, (txt, ins + out)
                            assert f'其中缓存 {fmt_tok(cached)}' in txt, txt
                            if nlanes:
                                assert f'¥{cost:.4f}' in txt, (txt, cost)
                            assert '当时估算' in txt, txt
                            if nlanes and cost is not None:
                                assert f'现价已覆盖全部 {nlanes} 个匹配席位' in txt, txt

                        sp4.route('**/history', s4_hist)
                        sp4.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                        expect(sp4.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        assert 'Token 与成本汇总不含历史档案' in sp4.locator('.totals-caption').text_content()
                        g1_skey = group_key_json(sum_stats[0])
                        assert json.loads(g1_skey) == ['led-chaser', 1, 3, 1200]
                        assert sp4.locator('#boardGroupSelect').input_value() == g1_skey
                        g1_all_stats = [s for s in sum_stats if group_key_json(s) == g1_skey]
                        assert sp4.locator('#statsTable tbody tr[data-group-key]').count() == 2
                        assert_board_summary(sp4, g1_all_stats, True)
                        all_non_arch = matched_non_archive_lanes(sum_rounds)
                        assert len(all_non_arch) == 9, len(all_non_arch)
                        g1_lanes = group_scope_lanes(sum_rounds, g1_skey)
                        assert len(g1_lanes) == 7, len(g1_lanes)
                        assert_totals(g1_lanes)

                        # Keyword matching model A only counts A non-archive seats (not rival B, not archive round/lane).
                        sp4.locator('#histSearch').fill('alpha_model_x')
                        expect(sp4.locator('#statsTable tbody tr[data-group-key]')).to_have_count(1)
                        assert sp4.locator('#statsTable tbody tr[data-group-key]').get_attribute('data-model') == 'alpha_model_x'
                        assert sp4.locator('#statsTable tbody tr[data-group-key] td:first-child').text_content().strip() == '1'
                        alpha_g1_stat = next(s for s in g1_all_stats if s['model'] == 'alpha_model_x')
                        assert_board_summary(sp4, [alpha_g1_stat], True)
                        alpha_non_arch = [v for r in sum_rounds if not r['archive_only'] for v in r['lanes'] if not v.get('archive_only') and v['model'] == 'alpha_model_x']
                        assert len(alpha_non_arch) == 4
                        alpha_g1_lanes = group_scope_lanes(sum_rounds, g1_skey, model='alpha_model_x')
                        assert len(alpha_g1_lanes) == 3
                        assert_totals(alpha_g1_lanes)
                        tot_a_txt = sp4.locator('#histTotals').text_content()
                        assert '当时估算：¥2.4000' in tot_a_txt and '现价汇总不完整' not in tot_a_txt and '当时汇总不完整' not in tot_a_txt, tot_a_txt
                        expect(sp4.locator('#histTotals .cost-summary-card')).to_have_attribute('data-now-complete', 'true')
                        expect(sp4.locator('#histTotals .cost-summary-card')).to_have_attribute('data-start-complete', 'true')

                        # Attempts tab + boardSummary also reflect only visible matching rows in selected group.
                        sp4.locator('#boardTabAttempts').click()
                        att_rows = sp4.locator('#attemptsTable tbody tr[data-side]')
                        expect(att_rows).to_have_count(3)
                        assert att_rows.evaluate_all('rows => rows.map(r => r.dataset.side)') == ['A', 'A', 'A']
                        assert all('beta_model_y' not in t for t in att_rows.all_text_contents())
                        alpha_g1_att = [a for a in sum_attempts if group_key_json(a) == g1_skey and a['model'] == 'alpha_model_x']
                        assert_board_summary(sp4, alpha_g1_att, False)
                        assert_totals(alpha_g1_lanes)

                        # Archive-only round run id matches zero summary seats (archive excluded).
                        sp4.locator('#boardTabStats').click()
                        sp4.locator('#histSearch').fill('20261228-120000-000004')
                        assert_totals([])
                        assert '暂无匹配席位记录' in sp4.locator('#histTotals').text_content()
                        assert sp4.locator('#histTotals strong').first.text_content().strip() == '0'
                        assert sp4.locator('#histTotals .cost-summary-card strong').text_content().strip() == '—'
                        assert_board_summary(sp4, [], True)

                        # Task filter + keyword narrows totals, group and summary together; reset restores.
                        sp4.locator('#histResetFilter').click()
                        sp4.locator('#histTaskFilter').select_option('timer-led')
                        assert json.loads(sp4.locator('#boardGroupSelect').input_value())[0] == 'timer-led'
                        t2_stats = [s for s in sum_stats if s['task_id'] == 'timer-led']
                        assert_board_summary(sp4, t2_stats, True)
                        assert_totals(matched_non_archive_lanes([r for r in sum_rounds if r['task_id'] == 'timer-led']))
                        sp4.locator('#histSearch').fill('alpha_model_x')
                        a_g2_stats = [s for s in t2_stats if s['model'] == 'alpha_model_x']
                        assert_board_summary(sp4, a_g2_stats, True)
                        assert sp4.locator('#statsTable tbody tr[data-group-key]').count() == 0
                        assert sp4.locator('#observeTable tbody tr[data-group-key]').count() == 1
                        a_t2_lanes = [v for r in sum_rounds if r['task_id'] == 'timer-led' and not r['archive_only'] for v in r['lanes'] if not v.get('archive_only') and v['model'] == 'alpha_model_x']
                        assert_totals(a_t2_lanes)

                        # Difficulty filter narrows non-archive seats by difficulty; reset restores full non-archive seats.
                        sp4.locator('#histResetFilter').click()
                        sp4.locator('#histDiffFilter').select_option(t1_diff)
                        assert sp4.locator('#boardGroupSelect').input_value() == g1_skey
                        assert_totals(g1_lanes)
                        sp4.locator('#histResetFilter').click()
                        assert sp4.locator('#histSearch').input_value() == '' and sp4.locator('#histTaskFilter').input_value() == '' and sp4.locator('#histDiffFilter').input_value() == ''
                        assert_totals(g1_lanes)
                        assert_board_summary(sp4, g1_all_stats, True)

                        # /history-records keeps round-level note search and full-lane totals (incl. archive).
                        sp4.goto(base_url + '/history-records', wait_until='domcontentloaded')
                        expect(sp4.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        sp4.locator('#histSearch').fill('轮次备注关键词')
                        expect(sp4.locator('#historyTable button[data-delete-run]')).to_have_count(len(sum_rounds))
                        rec_ins, rec_cached, rec_out, _, _ = lane_totals_values([v for r in sum_rounds for v in r['lanes']])
                        assert f'输入+输出 {fmt_tok(rec_ins + rec_out)}' in sp4.locator('#histTotals').text_content()
                        assert '含历史档案' in sp4.locator('#totalsCaption').text_content()
                        sp4.locator('#histResetFilter').click()
                        expect(sp4.locator('#historyTable button[data-delete-run]')).to_have_count(len(sum_rounds))
                        assert s4_errors == [], s4_errors
                    finally:
                        sctx4.close()

                    # P0 synthetic board checks: rank_success_rate main column, raw display formatting, hover precision,
                    # backend rank/order preserved, observation rank rate, explicit null vs zero denominator, legacy fallback.
                    p0ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    p0p = p0ctx.new_page()
                    p0p.set_default_timeout(10000)
                    p0_errors = []
                    p0p.on('pageerror', lambda e: p0_errors.append(str(e)))

                    def mk_st(model, rank, sufficient, passes, rounds, ra, rsr, valid, sr, pr, **extra):
                        d = dict(model=model, name=model, effort='high', rank=rank, sufficient_sample=sufficient,
                                 task_id='led-chaser', task_version=1, score_version=3, limit=4200,
                                 task_title='五灯流水板', task_difficulty=tasks.get_task('led-chaser')['difficulty'] or '',
                                 rounds=rounds, passes=passes, valid_lanes=valid,
                                 rank_attempts=ra, rank_success_rate=rsr, success_rate=sr, pass_rate=pr,
                                 rank_excluded=0, rank_pending=0, stops_pending=0, model_failures=0,
                                 median_score=80, best_score=90, avg_score=80, median_seconds=100, pass_time_n=passes,
                                 wins=0, losses=0, draws=0, win_rate=None, timeout_rate=0.0, error_rate=0.0,
                                 attribution=dict(passed=passes, hard_gate_failed=max(0, valid - passes), timeouts=0,
                                                  stopped=0, errors=0, audit_incomplete=0, other=max(0, rounds - valid)),
                                 avg_cost=None, unpriced_lanes=0)
                        d.update(extra)
                        return d

                    st_43108 = mk_st('m_r_43108', 1, True, 43, 108, 108, 43 / 108, 108, 43 / 108, 43 / 108, median_score=90)
                    st_41103 = mk_st('m_r_41103', 2, True, 41, 103, 103, 41 / 103, 103, 41 / 103, 41 / 103, median_score=95)
                    st_zpass = mk_st('m_zero_pass', 3, True, 0, 5, 5, 0.0, 3, 0.0, 0.0)
                    st_legacy = mk_st('m_legacy_no_new_keys', 5, True, 3, 4, 4, 0.75, 4, 0.75, 0.75)
                    del st_legacy['rank_attempts'], st_legacy['rank_success_rate']
                    st_null = mk_st('m_null_rate', None, False, 0, 5, 0, None, 0, 0.0, None,
                                    rank_excluded=3, rank_pending=2)
                    st_trap = mk_st('m_trap_null', None, False, 0, 4, 0, None, 0, 0.75, None, rank_excluded=4)
                    st_obs_pr = mk_st('m_obs_pr', None, False, 1, 5, 5, 0.2, 1, 0.2, 1.0)
                    p0_stats = [st_43108, st_41103, st_zpass, st_legacy, st_null, st_trap, st_obs_pr]
                    p0_hist = dict(rounds=[], stats=p0_stats, attempts=[], pricing={'currency': '¥'}, totals={})

                    try:
                        p0p.route('**/history', lambda r: r.fulfill(
                            status=200, content_type='application/json; charset=utf-8',
                            body=json.dumps(p0_hist, ensure_ascii=False)))
                        p0p.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                        expect(p0p.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        check_stats_headers(p0p.locator('#statsTable'))
                        check_stats_headers(p0p.locator('#observeTable'))
                        off_rows = p0p.locator('#statsTable tbody tr[data-group-key]')
                        assert off_rows.evaluate_all('rows => rows.map(r => r.dataset.model)') == [
                            'm_r_43108', 'm_r_41103', 'm_zero_pass', 'm_legacy_no_new_keys']
                        assert [t.strip() for t in off_rows.locator('td:first-child').all_text_contents()] == ['1', '2', '3', '5']
                        r_a = off_rows.nth(0).locator('td').nth(2)
                        r_b = off_rows.nth(1).locator('td').nth(2)
                        assert r_a.locator('b').text_content() == r_b.locator('b').text_content() == '39.8%'
                        assert r_a.get_attribute('title') == '排名成功率：39.814815%（43/108）'
                        assert r_b.get_attribute('title') == '排名成功率：39.805825%（41/103）'
                        assert r_a.locator('small').text_content() == '合格 43 / 应计 108'
                        assert r_b.locator('small').text_content() == '合格 41 / 应计 103'
                        r_zp = off_rows.nth(2).locator('td').nth(2)
                        assert r_zp.locator('b').text_content() == '0.0%'
                        assert r_zp.get_attribute('title') == '排名成功率：0.000000%（0/5）'
                        r_lg = off_rows.nth(3).locator('td').nth(2)
                        assert r_lg.locator('b').text_content() == '75.0%'
                        assert r_lg.locator('small').text_content() == '合格 3 / 应计 4'
                        off_txt = ' '.join(off_rows.all_text_contents())
                        assert 'undefined' not in off_txt and 'NaN' not in off_txt

                        obs_rows = p0p.locator('#observeTable tbody tr[data-group-key]')
                        assert obs_rows.evaluate_all('rows => rows.map(r => r.dataset.model)') == [
                            'm_null_rate', 'm_trap_null', 'm_obs_pr']
                        r_nul = obs_rows.nth(0).locator('td').nth(2)
                        assert r_nul.locator('b').text_content() == '—'
                        assert r_nul.get_attribute('title') == '排名成功率：—（应计次数为 0，暂无比例）'
                        assert '%' not in (r_nul.get_attribute('title') or '')
                        assert r_nul.locator('small').text_content() == '合格 0 / 应计 0'
                        r_trp = obs_rows.nth(1).locator('td').nth(2)
                        assert r_trp.locator('b').text_content() == '—'
                        r_opr = obs_rows.nth(2).locator('td').nth(2)
                        assert r_opr.locator('b').text_content() == '20.0%'
                        assert r_opr.locator('small').text_content() == '合格 1 / 应计 5'

                        btn_null = obs_rows.nth(0).locator('button[data-detail-key]')
                        btn_null.click()
                        expect(p0p.locator('.stats-detail-row')).to_have_count(1)
                        det_null = p0p.locator('.stats-detail-row').first
                        expect(det_null).to_be_visible()
                        ref_null = det_null.locator('[data-section="ref"]').text_content()
                        assert '实际成功率' in ref_null and '0.0%' in ref_null and '交卷通过率' in ref_null
                        for fld, fv in (('rank_attempts', '0'), ('rank_excluded', '3'), ('rank_pending', '2'),
                                        ('stops_pending', '0'), ('model_failures', '0')):
                            assert det_null.locator(f'[data-rank-field="{fld}"]').text_content().strip() == fv
                        expect(det_null.locator('[data-section="attr"]')).to_contain_text('应计次数为 0 时显示 —')
                        btn_null.click()

                        btn_opr = obs_rows.nth(2).locator('button[data-detail-key]')
                        btn_opr.click()
                        det_opr = p0p.locator('.stats-detail-row').first
                        ref_opr = det_opr.locator('[data-section="ref"]').text_content()
                        assert '100.0%' in ref_opr and '1 / 1' in ref_opr and '20.0%' in ref_opr and '1 / 5' in ref_opr
                        btn_opr.click()

                        ui_text = ' '.join(p0p.locator(s).text_content() for s in (
                            '#historyPageSubtitle', '#boardHeadNote', '#totalsCaption', '.rules', '#histFootLeaderboard',
                            '#boardSummary', '#statsBoardPanel', '#observeBoard', '#attemptsPanel'))
                        for bad in BANNED_UI_JARGON:
                            assert bad not in ui_text, (bad, ui_text)
                        all_titles = p0p.locator('#leaderboardPanel [title]').evaluate_all('els => els.map(e => e.getAttribute("title"))')
                        for t in all_titles:
                            for bad in BANNED_UI_JARGON + ('cost=',):
                                assert bad not in t, (bad, t)
                        p0p.locator('#boardTabAttempts').click()
                        assert_board_summary(p0p, [], False)
                        assert p0p.locator('#boardSummary [data-summary="rate"] strong').text_content().strip() == '—'
                        p0p.locator('#boardTabStats').click()
                        assert p0_errors == [], p0_errors
                    finally:
                        p0ctx.close()
                    print('P0 rank rate main column, hover precision, null/legacy and copy checks ok')

                    # P1-1 & P1-2 synthetic checks: tab-specific 4 summary cards and group+seat-scoped Token/cost totals.
                    c1ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    p1p = c1ctx.new_page()
                    p1p.set_default_timeout(10000)
                    p1_errors = []
                    p1p.on('pageerror', lambda e: p1_errors.append(str(e)))

                    def c_lane(model, lim, tin, tc, tout, cost, cstart, passed, score, status='已交卷', archive=False):
                        return dict(model=model, effort='high', status=status, score=None if archive else score,
                                    score_version=3, task_version=1, task_id='led-chaser', limit=lim,
                                    passed=None if archive else passed, audit_status='archive' if archive else 'complete',
                                    archive_only=archive, seconds=60, score_detail=[], groups={},
                                    tokens={'input': tin, 'cached': tc, 'output': tout, 'total': tin + tout},
                                    cost=cost, cost_complete=True, usage_state='complete',
                                    cost_at_start=cstart, cost_at_start_currency=('¥' if cstart is not None else None),
                                    cost_at_start_complete=(cstart is not None))

                    t_diff = tasks.get_task('led-chaser')['difficulty'] or ''
                    t_title = tasks.get_task('led-chaser')['title']
                    cost_rounds, cost_attempts = [], []

                    def add_cr(rid, lim, la, lb, arch=False):
                        cost_rounds.append(dict(run=rid, lanes=[la, lb], task_id='led-chaser', task_version=1,
                                                score_version=3, task_title=t_title, task_difficulty=t_diff,
                                                archive_only=arch, legacy=arch, winner=None, counted=False, note=''))
                        if not arch:
                            for side, v in zip('AB', (la, lb)):
                                if v['status'] == '已交卷' and not v.get('archive_only'):
                                    cost_attempts.append(dict(run=rid, side=side, model=v['model'], name=v['model'],
                                        effort=v['effort'], task_id='led-chaser', task_version=1, score_version=3,
                                        limit=lim, task_title=t_title, task_difficulty=t_diff, score=v['score'],
                                        passed=v['passed'], seconds=60, cost=v['cost'], rank=1))

                    for i in range(5):
                        passed_a = i < 3
                        la = c_lane('m_p11_cost', 600, 10000, 2000, 2000, 0.2, 0.1, passed_a,
                                    90 if passed_a else None, '已交卷' if passed_a else '已超时')
                        lb = c_lane('m_rival_other', 600, 77777, 1000, 1000, 7.0, 7.0, False, 40)
                        add_cr(f'20261228-15000{i + 1}-00000{i + 1}', 600, la, lb)
                    add_cr('20261228-150006-000006', 900,
                           c_lane('m_p11_cost', 900, 10000, 1000, 500, 0.04, None, True, 88),
                           c_lane('m_rival_other', 900, 55555, 500, 500, 9.0, 9.0, False, 30))
                    add_cr('20261228-150007-000007', 600,
                           c_lane('m_p11_cost', 600, 999999, 0, 0, 99.0, 99.0, False, None, archive=True),
                           c_lane('m_rival_other', 600, 999999, 0, 0, 99.0, 99.0, False, None, archive=True), arch=True)

                    cost_stats = [
                        mk_st('m_p11_cost', 1, True, 3, 5, 5, 0.6, 3, 0.6, 1.0, limit=600, median_score=90, best_score=90, avg_score=90, pass_time_n=3,
                              attribution=dict(passed=3, hard_gate_failed=0, timeouts=2, stopped=0, errors=0, audit_incomplete=0, other=0)),
                        mk_st('m_rival_other', 2, True, 0, 5, 5, 0.0, 5, 0.0, 0.0, limit=600, median_score=None, best_score=None, avg_score=None, pass_time_n=0,
                              attribution=dict(passed=0, hard_gate_failed=5, timeouts=0, stopped=0, errors=0, audit_incomplete=0, other=0)),
                        mk_st('m_p11_cost', None, False, 1, 1, 1, 1.0, 1, 1.0, 1.0, limit=900, median_score=88, best_score=88, avg_score=88, pass_time_n=1,
                              attribution=dict(passed=1, hard_gate_failed=0, timeouts=0, stopped=0, errors=0, audit_incomplete=0, other=0)),
                        mk_st('m_rival_other', None, False, 0, 1, 1, 0.0, 1, 0.0, 0.0, limit=900, median_score=None, best_score=None, avg_score=None, pass_time_n=0,
                              attribution=dict(passed=0, hard_gate_failed=1, timeouts=0, stopped=0, errors=0, audit_incomplete=0, other=0)),
                    ]
                    g600_key = group_key_json(dict(task_id='led-chaser', task_version=1, score_version=3, limit=600))
                    g900_key = group_key_json(dict(task_id='led-chaser', task_version=1, score_version=3, limit=900))
                    cost_hist = dict(rounds=cost_rounds, stats=cost_stats, attempts=cost_attempts, pricing={'currency': '¥'}, totals={})

                    try:
                        p1p.route('**/history', lambda r: r.fulfill(
                            status=200, content_type='application/json; charset=utf-8',
                            body=json.dumps(cost_hist, ensure_ascii=False)))
                        p1p.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                        expect(p1p.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        assert p1p.locator('#boardGroupSelect').input_value() == g600_key
                        p1p.locator('#histSearch').fill('m_p11_cost')
                        expect(p1p.locator('#boardGroupSelect option')).to_have_count(2)
                        assert p1p.locator('#boardGroupSelect').input_value() == g600_key

                        s_a600 = [s for s in cost_stats if s['limit'] == 600 and s['model'] == 'm_p11_cost']
                        assert_board_summary(p1p, s_a600, True)
                        assert p1p.locator('#boardSummary [data-summary="tests"] strong').text_content().strip() == '5'
                        assert p1p.locator('#boardSummary [data-summary="rate"] strong').text_content().strip() == '60.0%'
                        in_strong = p1p.locator('#histTotals strong').nth(0)
                        assert ''.join(ch for ch in (in_strong.get_attribute('title') or '') if ch.isdigit()) == '50000'
                        assert in_strong.text_content() == '50.0k'
                        tot_g6 = p1p.locator('#histTotals').text_content()
                        assert f'其中缓存 {fmt_tok(10000)}' in tot_g6 and f'输入+输出 {fmt_tok(60000)}' in tot_g6, tot_g6
                        assert '¥1.0000' in tot_g6 and '当时估算：¥0.5000' in tot_g6
                        assert '现价已覆盖全部 5 个匹配席位' in tot_g6 and '当时完整覆盖' in tot_g6
                        assert p1p.locator('#histTotals .cost-summary-card').get_attribute('data-now-complete') == 'true'
                        assert p1p.locator('#histTotals .cost-summary-card').get_attribute('data-start-complete') == 'true'

                        p1p.locator('#boardTabAttempts').click()
                        assert p1p.locator('#boardGroupSelect').input_value() == g600_key
                        a_a600 = [a for a in cost_attempts if a['limit'] == 600 and a['model'] == 'm_p11_cost']
                        assert len(a_a600) == 3
                        assert_board_summary(p1p, a_a600, False)
                        assert p1p.locator('#boardSummary [data-summary="tests"] strong').text_content().strip() == '3'
                        assert p1p.locator('#boardSummary [data-summary="rate"] strong').text_content().strip() == '100.0%'
                        assert ''.join(ch for ch in (p1p.locator('#histTotals strong').nth(0).get_attribute('title') or '') if ch.isdigit()) == '50000'
                        assert '现价已覆盖全部 5 个匹配席位' in p1p.locator('#histTotals').text_content()

                        p1p.locator('#boardGroupSelect').select_option(g900_key)
                        assert p1p.locator('#boardGroupSelect').input_value() == g900_key
                        in900 = p1p.locator('#histTotals strong').nth(0)
                        assert ''.join(ch for ch in (in900.get_attribute('title') or '') if ch.isdigit()) == '10000'
                        assert in900.text_content() == '10.0k'
                        tot_g9 = p1p.locator('#histTotals').text_content()
                        assert '¥0.0400' in tot_g9 and '现价已覆盖全部 1 个匹配席位' in tot_g9 and '当时汇总不完整' in tot_g9, tot_g9
                        assert p1p.locator('#histTotals .cost-summary-card').get_attribute('data-now-complete') == 'true'
                        assert p1p.locator('#histTotals .cost-summary-card').get_attribute('data-start-complete') == 'false'
                        a_a900 = [a for a in cost_attempts if a['limit'] == 900 and a['model'] == 'm_p11_cost']
                        assert_board_summary(p1p, a_a900, False)

                        p1p.locator('#boardTabStats').click()
                        assert p1p.locator('#boardGroupSelect').input_value() == g900_key
                        s_a900 = [s for s in cost_stats if s['limit'] == 900 and s['model'] == 'm_p11_cost']
                        assert_board_summary(p1p, s_a900, True)
                        assert ''.join(ch for ch in (p1p.locator('#histTotals strong').nth(0).get_attribute('title') or '') if ch.isdigit()) == '10000'

                        p1p.locator('#histSearch').fill('')
                        assert ''.join(ch for ch in (p1p.locator('#histTotals strong').nth(0).get_attribute('title') or '') if ch.isdigit()) == str(10000 + 55555)
                        assert '现价已覆盖全部 2 个匹配席位' in p1p.locator('#histTotals').text_content()
                        p1p.locator('#boardGroupSelect').select_option(g600_key)
                        assert ''.join(ch for ch in (p1p.locator('#histTotals strong').nth(0).get_attribute('title') or '') if ch.isdigit()) == str(50000 + 5 * 77777)
                        assert '现价已覆盖全部 10 个匹配席位' in p1p.locator('#histTotals').text_content()

                        p1p.locator('#histSearch').fill('20261228-150001-000001')
                        assert p1p.locator('#boardGroupSelect').input_value() == g600_key
                        assert ''.join(ch for ch in (p1p.locator('#histTotals strong').nth(0).get_attribute('title') or '') if ch.isdigit()) == str(10000 + 77777)
                        assert '现价已覆盖全部 2 个匹配席位' in p1p.locator('#histTotals').text_content()

                        p1p.locator('#histSearch').fill('no_such_token_xyz_999')
                        expect(p1p.locator('#boardGroupSelect')).to_be_disabled()
                        assert p1p.locator('#histTotals strong').nth(0).text_content().strip() == '0'
                        assert p1p.locator('#histTotals .cost-summary-card strong').text_content().strip() == '—'
                        assert '暂无匹配席位记录' in p1p.locator('#histTotals').text_content()
                        assert_board_summary(p1p, [], True)
                        assert p1_errors == [], p1_errors
                    finally:
                        c1ctx.close()
                    print('P1 tab summary cards and group/seat-scoped Token/cost totals checks ok')

                    # Real backend + local ranking-review.json end-to-end check (isolated temp Runs, no mock of /history).
                    runs_rev = tmp/'runs_rev'
                    runs_rev.mkdir()
                    lim_rev = 3611
                    rev_plan = [
                        ('已交卷', True, 90, 'complete'),
                        ('已交卷', True, 85, 'complete'),
                        ('已交卷', True, 88, 'complete'),
                        ('已停止', False, None, 'complete'),
                        ('后台中断', False, None, 'complete'),
                        ('启动或运行失败', False, None, 'complete'),
                        ('调用异常', False, None, 'complete'),
                    ]
                    rev_rids = []
                    for n, (st_a, ps_a, sc_a, au_a) in enumerate(rev_plan, start=1):
                        rid = f'20261228-16{n:04d}-{n:06d}'
                        rev_rids.append(rid)
                        folder = runs_rev/rid
                        folder.mkdir()
                        la = b3_lane('m_rev_model', sc_a, ps_a, lim_rev, status=st_a, audit=au_a)
                        lb = b3_lane(f'm_rev_fill_{n}', 20, False, lim_rev)
                        (folder/'results.json').write_text(json.dumps([la, lb], ensure_ascii=False), encoding='utf-8')
                        (folder/'自动评审.md').write_text('# 离线复核测试\n', encoding='utf-8')
                    rvctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    rvp = rvctx.new_page()
                    rvp.set_default_timeout(10000)
                    rv_errors = []
                    rvp.on('pageerror', lambda e: rv_errors.append(str(e)))
                    try:
                        with patch.object(arena, 'RUNS', runs_rev):
                            arena.history_cache['key'] = None
                            try:
                                rvp.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                                expect(rvp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                                row_rev = rvp.locator('#statsTable tbody tr[data-group-key][data-model="m_rev_model"]')
                                expect(row_rev).to_have_count(1)
                                # Unreviewed stop (1) in rank_attempts; 后台中断+启动或运行失败 (2) excluded; 调用异常 (1) pending.
                                expect(row_rev.locator('td').nth(2).locator('b')).to_have_text('75.0%')
                                expect(row_rev.locator('td').nth(2)).to_contain_text('合格 3 / 应计 4')
                                btn_rev = row_rev.locator('button[data-detail-key]')
                                btn_rev.click()
                                det_rev = rvp.locator('.stats-detail-row').first
                                for fld, fv in (('rank_attempts', '4'), ('rank_excluded', '2'), ('rank_pending', '1'),
                                                ('stops_pending', '1'), ('model_failures', '0')):
                                    assert det_rev.locator(f'[data-rank-field="{fld}"]').text_content().strip() == fv, fld
                                btn_rev.click()

                                # Review: void the stopped seat, mark the 调用异常 seat as confirmed model failure.
                                (runs_rev/rev_rids[3]/'ranking-review.json').write_text(
                                    json.dumps({'A': {'decision': 'void', 'reason': '主动取消测试'}}, ensure_ascii=False), encoding='utf-8')
                                (runs_rev/rev_rids[6]/'ranking-review.json').write_text(
                                    json.dumps({'A': {'decision': 'model_failure', 'reason': '查明是模型自身失败'}}, ensure_ascii=False), encoding='utf-8')
                                rvp.locator('#histRefresh').click()
                                expect(rvp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                                expect(rvp.locator('#histRefresh')).to_be_enabled()
                                row_rev2 = rvp.locator('#statsTable tbody tr[data-group-key][data-model="m_rev_model"]')
                                expect(row_rev2.locator('td').nth(2).locator('b')).to_have_text('75.0%')
                                expect(row_rev2.locator('td').nth(2)).to_contain_text('合格 3 / 应计 4')
                                row_rev2.locator('button[data-detail-key]').click()
                                det_rev2 = rvp.locator('.stats-detail-row').first
                                for fld, fv in (('rank_attempts', '4'), ('rank_excluded', '3'), ('rank_pending', '0'),
                                                ('stops_pending', '0'), ('model_failures', '1')):
                                    assert det_rev2.locator(f'[data-rank-field="{fld}"]').text_content().strip() == fv, fld
                                expect(det_rev2.locator('[data-section="ref"]')).to_contain_text('100.0%')
                                assert rv_errors == [], rv_errors
                            finally:
                                arena.history_cache['key'] = None
                    finally:
                        rvctx.close()
                    print('Real-backend ranking-review browser checks ok')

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
                    xp.locator('#statsBoardPanel button[data-detail-key]').first.click()
                    expect(xp.locator('#statsBoardPanel')).to_contain_text('<img src=x')
                    expect(xp.locator('#statsBoardPanel .stats-detail-row')).to_be_visible()
                    assert xp.locator('#historyTable img, #historyTable script, #statsBoardPanel img, #statsBoardPanel script, #histTaskFilter option img').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], (xp_errors,)
                    xp.locator('#boardTabAttempts').click()
                    expect(xp.locator('#attemptsTable')).to_contain_text('<img src=x')
                    assert '<img src=x' in xp.locator('#boardGroupSelect').text_content()
                    assert xp.locator('#attemptsTable img, #attemptsTable script, #boardGroupSelect option img, #statsBoardPanel img, #statsBoardPanel script').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], (xp_errors,)
                    xp.goto(base_url+'/history-records', wait_until='domcontentloaded')
                    expect(xp.locator('#historyTable')).to_contain_text('<img src=x')
                    assert xp.locator('#historyTable img, #historyTable script, #statsBoardPanel img, #statsBoardPanel script, #histTaskFilter option img').count() == 0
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
                    assert ep.locator('#boardGroupSelect option').count() == 1
                    expect(ep.locator('#boardGroupSelect')).to_be_disabled()
                    assert ep.locator('#boardGroupSelect').text_content().strip() == '无匹配的同口径分组'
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
