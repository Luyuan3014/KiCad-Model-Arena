"""Offline home, routing, sidebar and clean-setup regression checks (no model/KiCad calls)."""
import copy, json, sys, tempfile, threading, time, urllib.error, urllib.request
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


def lane(model, effort, score, passed, tid, mode, seconds, usage_in):
    t = tasks.get_task(tid)
    return dict(
        model=model, effort=effort, status='已交卷', score=score, passed=passed,
        calls=6, events=[], seconds=seconds, sch=1700000000000, pcb=1700000000000,
        parts=t['parts'], nets=t['nets'], footprints=t['parts'], erc=0,
        drc=0 if passed else 2, open=0 if passed else 1, parity=0, warns=0,
        audit_status='complete', score_version=t['score_version'],
        task_version=t['version'], task_id=tid, limit=t['limit'], mode=mode,
        tool_failures=0, truncated_evidence=0,
        usage=dict(input_tokens=usage_in, cached_input_tokens=usage_in//2,
                   output_tokens=usage_in//4, reasoning_output_tokens=usage_in//10),
        score_detail=[dict(group=g, name='项', got=mx, max=mx, ok=True, note='离线')
                      for g, mx in (judge_v2.GROUP_MAX if t['score_version'] == 3 else arena.GROUP_MAX).items()]
    )


def make_run(runs, rid, tid, mode, sa, pa, sb, pb, seconds, usage_in=100000):
    folder = runs/rid
    folder.mkdir(parents=True)
    t = tasks.get_task(tid)
    saved = [
        lane(mA, eA, sa, pa, tid, mode, seconds, usage_in),
        lane(mB, eB, sb, pb, tid, mode, seconds + 20, usage_in + 20000),
    ]
    (folder/'results.json').write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
    (folder/'task.json').write_text(json.dumps({
        'task': tasks.public_task(t), 'brief': '测试题面', 'mode': mode,
    }, ensure_ascii=False), encoding='utf-8')
    (folder/'自动评审.md').write_text('# 自动评审\n', encoding='utf-8')
    return folder, saved


def fmt_tok(n):
    return ('%.2fM' % (n/1e6)) if n >= 1e6 else (('%.1fk' % (n/1e3)) if n >= 1e4 else f'{n:,}')


def expected_home_rank(s):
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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_get(server_address, path, follow=True):
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    try:
        r = opener.open('http://' + server_address + path, timeout=10)
        return r.status, r.headers.get('Location'), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get('Location'), e.read()


def http_request(server_address, path, headers=None):
    conn = HTTPConnection(server_address, timeout=10)
    conn.request('GET', path, headers=headers or {})
    r = conn.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    conn.close()
    return out


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()
        specs = [
            ('20261220-100000-000001', 'led-chaser', 'standard', 88, True, 78, True, 300, 100000),
            ('20261221-100000-000002', 'led-chaser', 'standard', 70, False, 50, False, 320, 120000),
            ('20261222-100000-000003', 'timer-led', 'standard', 90, True, 80, True, 340, 110000),
            ('20261223-100000-000004', 'led-indicator', 'legacy', 91, True, 84, True, 360, 90000),
            ('20261224-100000-000005', 'timer-led', 'standard', 88, True, 90, True, 380, 130000),
            ('20261225-100000-000006', 'led-chaser', 'standard', 70, False, 50, False, 400, 140000),
        ]
        for rid, tid, mode, sa, pa, sb, pb, sec, uin in specs:
            make_run(runs, rid, tid, mode, sa, pa, sb, pb, sec, uin)
        led_folder, led_saved = make_run(runs, '20261226-100000-000007', 'led-indicator', 'standard', 92, True, 80, True, 60, 50000)
        pricing_path = tmp/'pricing.json'
        pricing_path.write_text(json.dumps({
            'currency': '¥',
            'models': {mA: {'input': 2, 'cached': 0.5, 'output': 10},
                       mB: {'input': 4, 'cached': 1, 'output': 12}},
        }), encoding='utf-8')
        init_lanes = arena.fresh()
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=pricing_path, race=lambda: None,
                            run_dir=None, lanes=init_lanes, busy=False, round_ctx=None):
            base = 'http://' + server.address

            # HTTP route and legacy redirect checks.
            code, _, body = http_get(server.address, '/')
            assert code == 200 and b'/assets/home.js' in body and b'data-page="home"' in body and b'id="taskTitle"' not in body
            assert b'src="/assets/platform.js?v=' in body and b'href="/assets/home.css?v=' in body
            code, _, body = http_get(server.address, '/arena')
            assert code == 200 and b'id="taskTitle"' in body
            positions = [body.find(x) for x in (b'data-platform-header="arena"', b'src="/assets/platform.js?v=', b'class="platform-main"', b'<main')]
            assert all(p >= 0 for p in positions) and positions == sorted(positions), positions
            code, _, body = http_get(server.address, '/history-records')
            assert code == 200 and b'/assets/history.js' in body
            code, _, body = http_get(server.address, '/history')
            assert code == 200 and len(json.loads(body)['rounds']) == 7
            cached_a = arena.build_history()
            cached_b = arena.build_history()
            assert cached_a is cached_b
            _, _, home_html = http_request(server.address, '/')
            import re
            asset = re.search(rb'src="(/assets/platform\.js\?v=[^"]+)"', home_html).group(1).decode('ascii')
            code, headers, asset_body = http_request(server.address, asset)
            assert code == 200 and 'immutable' in headers['cache-control'] and headers.get('etag')
            code2, _, body2 = http_request(server.address, asset, {'If-None-Match': headers['etag']})
            assert code2 == 304 and body2 == b''
            code, loc, _ = http_get(server.address, '/?task_id=timer-led', follow=False)
            assert code == 302 and loc == '/arena?task_id=timer-led&new=1', (code, loc)
            code, loc, _ = http_get(server.address, '/?taskPicker=1', follow=False)
            assert code == 302 and loc == '/arena?taskPicker=1&new=1', (code, loc)

            state_api = json.loads(http_get(server.address, '/state')[2].decode('utf-8'))
            fresh = state_api['fresh_lanes']
            hist_api = json.loads(http_get(server.address, '/history')[2].decode('utf-8'))

            from playwright.sync_api import sync_playwright, expect
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    page = ctx.new_page()
                    page.set_default_timeout(10000)
                    errors, starts, history_requests = [], [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: starts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    page.on('request', lambda r: history_requests.append(r.url) if r.url.endswith('/history') else None)

                    page.goto(base + '/', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert page.locator('.platform-nav a').count() == 5
                    assert page.locator('.platform-nav a[data-nav="home"]').get_attribute('aria-current') == 'page'
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 220
                    expect(page.locator('#homeTitle')).to_have_text('KiCad AI 硬件设计评测平台')
                    expect(page.locator('.hero-lead')).to_have_text('从原理图到 PCB，见证 AI 的硬件设计能力。')
                    art = page.locator('.hero-art').inner_html()
                    assert 'MODEL A' in art and 'MODEL B' in art and 'A · DESIGN' not in art and 'B · VERIFY' not in art
                    assert page.locator('main img').count() == 0
                    assert page.locator('#statRounds').text_content() == '7'
                    assert page.locator('#statModels').text_content() == '2'
                    assert page.locator('#statTasks').text_content() == str(len(tasks.REGISTRY))
                    expected_tokens = hist_api['totals']['input'] + hist_api['totals']['output']
                    assert page.locator('#statTokens').text_content() == fmt_tok(expected_tokens)
                    assert page.locator('#homePrimaryCta').get_attribute('href') == '/arena?new=1'
                    assert '创建新比赛' in page.locator('#homePrimaryCta').text_content()
                    assert page.locator('#homeSecondaryCta').get_attribute('href') == '/rounds/20261226-100000-000007'
                    assert '复盘上轮比赛' in page.locator('#homeSecondaryCta').text_content()

                    rows = page.locator('.home-recent-row')
                    assert rows.count() == 5
                    failed = page.locator('.home-recent-row[data-run="20261225-100000-000006"]')
                    assert '未分胜负' in failed.locator('.home-verdict-line').text_content()
                    assert 'A 组分项领先' in failed.locator('.home-verdict-note').text_content()
                    assert failed.locator('.home-replay').get_attribute('href') == '/rounds/20261225-100000-000006'
                    def hkey(s):
                        return json.dumps([s.get('task_id'), s.get('task_version'), s.get('score_version'), s.get('limit')], ensure_ascii=False, separators=(',', ':'))
                    official_keys = []
                    for s in hist_api['stats']:
                        if s.get('rank') is not None and s.get('sufficient_sample') is not False and hkey(s) not in official_keys:
                            official_keys.append(hkey(s))
                    assert official_keys, hist_api['stats']
                    assert '同口径分组内按排名成功率排名，有效交卷 ≥ 3 进入正式榜' in page.locator('#homeBoardTitle').locator('..').text_content()
                    expect(page.locator('#homeBoardPicker')).to_be_visible()
                    page.locator('#homeBoardGroup').select_option(official_keys[0])
                    keys = page.locator('.home-board-row').evaluate_all('els => els.map(e => e.dataset.groupKey)')
                    assert len(set(keys)) == 1 and keys[0] == official_keys[0] and 1 <= len(keys) <= 5, keys
                    exp_off = [s for s in hist_api['stats'] if hkey(s) == official_keys[0] and s.get('rank') is not None and s.get('sufficient_sample') is not False][:5]
                    assert page.locator('.home-board-row .board-rank').all_text_contents() == [str(s['rank']) for s in exp_off]
                    assert page.locator('.home-board-row').evaluate_all('els => els.map(e => e.dataset.rank)') == [str(s['rank']) for s in exp_off]
                    exp_rates = [expected_home_rank(s) for s in exp_off]
                    assert page.locator('.home-board-row .board-rate b').all_text_contents() == [r[0] for r in exp_rates]
                    for row, s in zip(page.locator('.home-board-row').all(), exp_off):
                        b_txt, s_txt, t_txt = expected_home_rank(s)
                        assert row.locator('.board-rate small').text_content() == s_txt
                        assert row.locator('.board-rate').get_attribute('title') == t_txt
                    assert '按排名成功率（合格 / 应计）排名，仅展示达到门槛的正式 Top 5' in page.locator('#homeBoardScope').text_content()
                    if len(official_keys) > 1:
                        page.locator('#homeBoardGroup').select_option(official_keys[1])
                        keys2 = page.locator('.home-board-row').evaluate_all('els => els.map(e => e.dataset.groupKey)')
                        assert keys2 and len(set(keys2)) == 1 and keys2[0] == official_keys[1], keys2
                    obs_only = {}
                    for s in hist_api['stats']:
                        obs_only.setdefault(hkey(s), []).append(s)
                    obs_key = next((k for k, rows in obs_only.items() if all(s.get('rank') is None or s.get('sufficient_sample') is False for s in rows)), None)
                    if obs_key:
                        page.locator('#homeBoardGroup').select_option(obs_key)
                        assert page.locator('.home-board-row').count() == 0
                        assert '该分组暂无达到排名门槛（有效交卷 ≥ 3）的模型' in page.locator('#homeLeaderboard').text_content()
                        assert f"有 {len(obs_only[obs_key])} 个模型样本不足" in page.locator('#homeLeaderboard').text_content()
                    assert page.locator('.home-rec-card').count() == 3
                    assert page.locator('.home-rec-card .home-rec-topo svg').count() == 3
                    rec_link = page.locator('#homeRecommended a[data-rec-task]').first
                    rec_href = rec_link.get_attribute('href')
                    assert rec_href.startswith('/arena?task_id=') and rec_href.endswith('&new=1'), rec_href
                    rec_link.focus()
                    page.evaluate('el => window.__homeRecEl = el', rec_link.element_handle())
                    before_hist = len(history_requests)
                    page.wait_for_timeout(2300)
                    assert page.evaluate('document.activeElement === window.__homeRecEl') is True
                    assert len(history_requests) == before_hist, history_requests

                    # Busy/run transitions update hero/recommendations and refresh history once per transition.
                    arena.run_dir = led_folder
                    arena.lanes = led_saved
                    arena.busy = True
                    expect(page.locator('#homePrimaryCta')).to_contain_text('进入实时观赛', timeout=6000)
                    expect(page.locator('#homeSecondaryCta')).to_contain_text('查看历史战绩')
                    assert page.locator('.home-rec-select').first.is_disabled()
                    expect(page.locator('#arenaLiveBadge')).to_be_visible()
                    expect(page.locator('#arenaLiveBadge')).to_contain_text('进行中')
                    assert len(history_requests) == before_hist + 1, history_requests
                    after_busy = len(history_requests)
                    arena.busy = False
                    expect(page.locator('#homePrimaryCta')).to_contain_text('创建新比赛', timeout=6000)
                    expect(page.locator('#homeSecondaryCta')).to_have_attribute('href', '/rounds/20261226-100000-000007')
                    expect(page.locator('#arenaLiveBadge')).to_be_hidden()
                    assert len(history_requests) == after_busy + 1, history_requests
                    assert starts == [] and errors == [], (starts, errors)
                    print('home dashboard, focus, grouping and state transitions ok')

                    # Clean setup after an old run: fresh defaults, task brief, refresh persistence.
                    page.goto(base + '/?task_id=led-indicator', wait_until='domcontentloaded')
                    expect(page).to_have_url(base + '/arena?new=1')
                    expect(page.locator('#phaseBadge')).to_have_text('赛前配置')
                    expect(page.locator('#taskTitle')).to_have_text('LED 指示板')
                    expect(page.locator('#clock')).to_have_text('15:00')
                    expect(page.locator('#go')).to_contain_text('同时开赛')
                    selected = page.locator('#cards article').evaluate_all('els => els.map(e => ({model:e.querySelector(".model").value, effort:e.querySelector(".effort").value}))')
                    assert selected == fresh, (selected, fresh)
                    page.locator('#brief').click()
                    expect(page.locator('#modal h2')).to_have_text('LED 指示板')
                    expect(page.locator('#modal pre')).to_contain_text('Indicator 工程')
                    assert 'Chase 工程' not in page.locator('#modal pre').text_content()
                    page.keyboard.press('Escape')
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base + '/arena?new=1')
                    expect(page.locator('#phaseBadge')).to_have_text('赛前配置')
                    expect(page.locator('#taskTitle')).to_have_text('LED 指示板')
                    expect(page.locator('#clock')).to_have_text('15:00')
                    expect(page.locator('#go')).to_contain_text('同时开赛')
                    selected_reload = page.locator('#cards article').evaluate_all('els => els.map(e => ({model:e.querySelector(".model").value, effort:e.querySelector(".effort").value}))')
                    assert selected_reload == fresh, (selected_reload, fresh)

                    # Manual task switch in clean setup updates the navigation-entry state.
                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    page.locator('#taskList .task-opt[data-task-id="timer-led"] .task-use-btn').click()
                    page.locator('#taskConfirm').click()
                    expect(page.locator('#taskTitle')).to_have_text('555 单灯指示板')
                    expect(page.locator('#clock')).to_have_text('25:00')
                    expect(page).to_have_url(base + '/arena?new=1')
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base + '/arena?new=1')
                    expect(page.locator('#taskTitle')).to_have_text('555 单灯指示板')
                    expect(page.locator('#clock')).to_have_text('25:00')

                    # Busy ignores the stored clean-setup task and shows the real live run.
                    arena.run_dir = led_folder
                    arena.lanes = led_saved
                    arena.busy = True
                    page.reload(wait_until='domcontentloaded')
                    expect(page.locator('#phaseBadge')).to_have_text('赛中观赛')
                    expect(page.locator('#taskTitle')).to_have_text('LED 指示板')
                    expect(page.locator('#taskLabel')).to_have_text('本轮赛题')
                    expect(page.locator('#clock')).to_have_text('13:40')
                    expect(page).to_have_url(base + '/arena')
                    assert page.locator('#files').get_attribute('href') == '/files/20261226-100000-000007/'
                    assert '本轮 20261226-100000-000007' in page.locator('#roundScope').text_content()
                    expect(page.locator('#taskErrRow')).to_be_hidden()
                    arena.busy = False

                    # A fresh /arena?new=1 entry without stored state defaults to the five-lamp task.
                    page.goto(base + '/arena?new=1', wait_until='domcontentloaded')
                    expect(page.locator('#taskTitle')).to_have_text('五灯流水板')
                    expect(page.locator('#clock')).to_have_text('45:00')
                    expect(page.locator('#go')).to_contain_text('同时开赛')
                    selected2 = page.locator('#cards article').evaluate_all('els => els.map(e => ({model:e.querySelector(".model").value, effort:e.querySelector(".effort").value}))')
                    assert selected2 == fresh, (selected2, fresh)
                    print('clean setup, fresh defaults and task brief ok')

                    # Navigating from the expanded home page keeps the arena sidebar expanded.
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 220
                    page.locator('#sidebarToggle').click()
                    page.wait_for_timeout(250)
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 64
                    page.reload(wait_until='domcontentloaded')
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 64
                    page.locator('#sidebarToggle').click()
                    page.wait_for_timeout(250)
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 220
                    page.reload(wait_until='domcontentloaded')
                    assert page.locator('#platformSidebar').bounding_box()['width'] == 220
                    page.locator('#platformStatusBtn').click()
                    expect(page.locator('#statusModal')).to_be_visible()
                    expect(page.locator('#statusConnection')).to_contain_text('本机服务已连接')
                    assert page.locator('#statusDeps .status-row').count() >= 1
                    assert page.locator('#statusModels .status-row').count() >= 1
                    page.keyboard.press('Escape')
                    expect(page.locator('#platformStatusBtn')).to_be_focused()
                    page.locator('#sidebarPriceBtn').click()
                    expect(page.locator('#priceModal')).to_be_visible()
                    page.keyboard.press('Escape')
                    print('sidebar persistence and status dialog ok')
                    ctx.close()

                    # A fresh direct arena visit still defaults collapsed; navigating with an open sidebar keeps it open.
                    actx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    ap = actx.new_page()
                    ap.goto(base + '/arena', wait_until='domcontentloaded')
                    assert ap.locator('#platformSidebar').bounding_box()['width'] == 64
                    actx.close()

                    sctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    sp = sctx.new_page()
                    sp.goto(base + '/', wait_until='domcontentloaded')
                    expect(sp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert sp.locator('#platformSidebar').bounding_box()['width'] == 220
                    sp.locator('.platform-nav a[data-nav="arena"]').click()
                    expect(sp).to_have_url(base + '/arena')
                    expect(sp.locator('#phaseBadge')).to_have_text('赛后复盘')
                    sp.wait_for_timeout(150)
                    assert sp.locator('#platformSidebar').bounding_box()['width'] == 220
                    sp.locator('#sidebarToggle').click()
                    sp.wait_for_timeout(250)
                    assert sp.locator('#platformSidebar').bounding_box()['width'] == 64
                    sp.locator('.platform-nav a[data-nav="home"]').click()
                    expect(sp).to_have_url(base + '/')
                    expect(sp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    sp.wait_for_timeout(150)
                    assert sp.locator('#platformSidebar').bounding_box()['width'] == 64
                    sp.reload(wait_until='domcontentloaded')
                    assert sp.locator('#platformSidebar').bounding_box()['width'] == 64
                    sctx.close()
                    print('sidebar navigation state preservation ok')

                    # Single-group board hides the group picker; empty/failed data has clear states.
                    gctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    gp = gctx.new_page()
                    off0 = next(s for s in hist_api['stats'] if s.get('rank') is not None and s.get('sufficient_sample') is not False)
                    sg_key = (off0['task_id'], off0['task_version'], off0['score_version'], off0['limit'])

                    def single_group(route):
                        data = copy.deepcopy(hist_api)
                        data['stats'] = [s for s in data['stats'] if (s['task_id'], s['task_version'], s['score_version'], s['limit']) == sg_key]
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))
                    gp.route('**/history', single_group)
                    gp.goto(base + '/', wait_until='domcontentloaded')
                    expect(gp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(gp.locator('#homeBoardPicker')).to_be_hidden()
                    assert gp.locator('#homeLeaderboard .home-board-row').count() >= 1
                    exp_ranks = [str(s['rank']) for s in hist_api['stats'] if (s['task_id'], s['task_version'], s['score_version'], s['limit']) == sg_key and s.get('rank') is not None and s.get('sufficient_sample') is not False][:5]
                    assert gp.locator('.home-board-row .board-rank').all_text_contents() == exp_ranks
                    gctx.close()

                    # Top 5 uses official rank/success_rate, excludes observation rows, and separates scope keys.
                    t5ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    t5p = t5ctx.new_page()
                    t5_errors = []
                    t5p.on('pageerror', lambda e: t5_errors.append(str(e)))

                    def top5_history(route):
                        data = copy.deepcopy(hist_api)

                        miss = object()

                        def st(model, rank, sufficient, sr, pr, passes, rounds, tid='led-chaser', tv=1, lim=1200, ra=miss, rsr=miss):
                            return dict(model=model, name=model, effort='high', rank=rank, sufficient_sample=sufficient,
                                        success_rate=sr, pass_rate=pr, passes=passes, valid_lanes=rounds, rounds=rounds,
                                        rank_attempts=(rounds if ra is miss else ra),
                                        rank_success_rate=(sr if rsr is miss else rsr),
                                        task_id=tid, task_version=tv, score_version=3, limit=lim,
                                        task_title='五灯流水板' if tid == 'led-chaser' else '测试赛题',
                                        median_score=80, median_seconds=100, wins=1, losses=1, draws=0)

                        items_a = [
                            st('obs_decoy_model', None, False, 1.0, 1.0, 1, 2),
                            st('tie_a_model', 1, True, 0.5, 1.0, 2, 4, ra=8, rsr=0.25),
                            st('tie_b_model', 1, True, 0.5, 1.0, 2, 4, ra=8, rsr=0.25),
                            st('third_model', 3, True, 0.4, 0.5, 2, 5),
                            st('fourth_model', 4, True, 0.25, 0.3, 1, 4),
                            st('fifth_model', 5, True, 0.2, 0.5, 1, 5),
                            st('sixth_model', 6, True, 0.1, 0.5, 1, 10),
                            st('obs_tail_model', None, False, 0.9, 1.0, 1, 3),
                        ]
                        legacy = st('legacy_cached_model', None, True, 0.3, 0.6, 3, 10, tid='led-chaser', tv=2, lim=1200)
                        del legacy['rank'], legacy['rank_attempts'], legacy['rank_success_rate']
                        items_b = [
                            st('tv2_ranked_model', 1, True, 0.8, 1.0, 43, 108, tid='led-chaser', tv=2, lim=1200, ra=108, rsr=43/108),
                            st('tv2_frac_41103', 2, True, 0.5, 1.0, 41, 103, tid='led-chaser', tv=2, lim=1200, ra=103, rsr=41/103),
                            st('tv2_null_rate', 3, True, 0.75, 0.0, 0, 4, tid='led-chaser', tv=2, lim=1200, ra=0, rsr=None),
                            legacy,
                        ]
                        items_c = [st('obs_only_limit_model', None, False, 1.0, 1.0, 2, 2, tid='led-chaser', tv=1, lim=1800)]
                        data['stats'] = items_a + items_b + items_c
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))

                    t5p.route('**/history', top5_history)
                    t5p.goto(base + '/', wait_until='domcontentloaded')
                    expect(t5p.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(t5p.locator('#homeBoardPicker')).to_be_visible()
                    opt_vals = t5p.locator('#homeBoardGroup option').evaluate_all('opts => opts.map(o => o.value)')
                    assert len(opt_vals) == 3 and len(set(opt_vals)) == 3, opt_vals
                    assert json.loads(opt_vals[0]) == ['led-chaser', 1, 3, 1200] and json.loads(opt_vals[1]) == ['led-chaser', 2, 3, 1200] and json.loads(opt_vals[2]) == ['led-chaser', 1, 3, 1800], opt_vals
                    opt_labels = t5p.locator('#homeBoardGroup option').all_text_contents()
                    assert opt_labels[0] == '五灯流水板 · 题目 v1 · 评分 v3 · 限时 20:00', opt_labels
                    assert '限时 20:00' in t5p.locator('#homeBoardScope').text_content() and '限时 30:00' not in t5p.locator('#homeBoardScope').text_content()
                    rows5 = t5p.locator('.home-board-row')
                    assert rows5.count() == 5
                    assert rows5.evaluate_all('els => els.map(e => e.dataset.model)') == ['tie_a_model', 'tie_b_model', 'third_model', 'fourth_model', 'fifth_model']
                    assert t5p.locator('.home-board-row .board-rank').all_text_contents() == ['1', '1', '3', '4', '5']
                    assert rows5.evaluate_all('els => els.map(e => e.dataset.rank)') == ['1', '1', '3', '4', '5']
                    assert 'obs_decoy_model' not in t5p.locator('#homeLeaderboard').text_content()
                    assert 'sixth_model' not in t5p.locator('#homeLeaderboard').text_content()
                    tie_rate = t5p.locator('.home-board-row[data-model="tie_a_model"] .board-rate')
                    assert tie_rate.locator('b').text_content() == '25.0%'
                    assert tie_rate.locator('small').text_content() == '合格 2 / 应计 8'
                    assert tie_rate.get_attribute('title') == '排名成功率：25.000000%（2/8）'
                    more_note = t5p.locator('#homeLeaderboard .home-board-more-note')
                    assert more_note.count() == 1 and more_note.get_attribute('class').find('home-board-row') == -1
                    assert '另有 2 组样本不足' in more_note.text_content()

                    t5p.locator('#homeBoardGroup').select_option(opt_vals[2])
                    assert t5p.locator('.home-board-row').count() == 0
                    assert '该分组暂无达到排名门槛（有效交卷 ≥ 3）的模型' in t5p.locator('#homeLeaderboard').text_content()
                    assert '有 1 个模型样本不足' in t5p.locator('#homeLeaderboard').text_content()
                    assert t5p.locator('#homeLeaderboard .board-rank').count() == 0
                    assert t5p.locator('#homeLeaderboard .home-board-more-note').count() == 0

                    t5p.locator('#homeBoardGroup').select_option(opt_vals[1])
                    b_rows = t5p.locator('.home-board-row')
                    assert b_rows.count() == 4
                    assert b_rows.evaluate_all('els => els.map(e => e.dataset.model)') == [
                        'tv2_ranked_model', 'tv2_frac_41103', 'tv2_null_rate', 'legacy_cached_model']
                    assert b_rows.evaluate_all('els => els.map(e => e.dataset.taskVersion)') == ['2', '2', '2', '2']
                    assert all(k == opt_vals[1] for k in b_rows.evaluate_all('els => els.map(e => e.dataset.groupKey)'))
                    r_43108 = t5p.locator('.home-board-row[data-model="tv2_ranked_model"] .board-rate')
                    r_41103 = t5p.locator('.home-board-row[data-model="tv2_frac_41103"] .board-rate')
                    assert r_43108.locator('b').text_content() == r_41103.locator('b').text_content() == '39.8%'
                    assert r_43108.get_attribute('title') == '排名成功率：39.814815%（43/108）'
                    assert r_41103.get_attribute('title') == '排名成功率：39.805825%（41/103）'
                    assert r_43108.locator('small').text_content() == '合格 43 / 应计 108'
                    assert r_41103.locator('small').text_content() == '合格 41 / 应计 103'
                    r_null = t5p.locator('.home-board-row[data-model="tv2_null_rate"] .board-rate')
                    assert r_null.locator('b').text_content() == '—'
                    assert '%' not in (r_null.get_attribute('title') or '')
                    assert r_null.locator('small').text_content() == '合格 0 / 应计 0'
                    r_leg = t5p.locator('.home-board-row[data-model="legacy_cached_model"] .board-rate')
                    assert r_leg.locator('b').text_content() == '30.0%'
                    assert r_leg.locator('small').text_content() == '合格 3 / 应计 10'
                    assert t5p.locator('#homeLeaderboard .home-board-more-note').count() == 0
                    assert t5_errors == [], t5_errors
                    t5ctx.close()
                    print('Top 5 official rank, success_rate, observation and scope checks ok')

                    ectx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    ep = ectx.new_page()
                    def empty_data(route):
                        data = copy.deepcopy(hist_api)
                        data['rounds'] = []; data['stats'] = []; data['totals'].update(rounds=0, input=0, cached=0, output=0)
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))
                    ep.route('**/history', empty_data)
                    ep.goto(base + '/', wait_until='domcontentloaded')
                    expect(ep.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert ep.locator('#statRounds').text_content() == '0' and ep.locator('#statModels').text_content() == '0' and ep.locator('#statTokens').text_content() == '0'
                    assert '还没有已保存的比赛' in ep.locator('#homeRecentList').text_content()
                    assert '排行榜暂无记录' in ep.locator('#homeLeaderboard').text_content()
                    ectx.close()

                    fctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    fp = fctx.new_page()
                    fp.route('**/history', lambda r: r.fulfill(status=503, body='history down'))
                    fp.route('**/tasks', lambda r: r.fulfill(status=503, body='tasks down'))
                    fp_errors = []
                    fp.on('pageerror', lambda e: fp_errors.append(str(e)))
                    fp.goto(base + '/', wait_until='domcontentloaded')
                    expect(fp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(fp.locator('#homeNotice')).to_be_visible()
                    assert '历史战绩读取失败' in fp.locator('#homeNotice').text_content() and '赛题库读取失败' in fp.locator('#homeNotice').text_content()
                    expect(fp.locator('#homeRecentList [data-home-retry]')).to_be_visible()
                    assert fp_errors == [], fp_errors
                    fctx.close()
                    print('single-group, empty and failure states ok')

                    # Mobile drawer inert/Escape/Shift+Tab/resize and files long-path wrapping.
                    mctx = browser.new_context(viewport={'width': 390, 'height': 844})
                    mp = mctx.new_page()
                    mp.goto(base + '/', wait_until='domcontentloaded')
                    expect(mp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert mp.locator('#platformSidebar').get_attribute('inert') is not None
                    assert mp.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    mp.locator('#sidebarMenuBtn').click()
                    expect(mp.locator('#platformSidebar')).to_have_class('platform-sidebar drawer-open')
                    assert mp.locator('#platformSidebar').get_attribute('inert') is None
                    mp.keyboard.press('Escape')
                    expect(mp.locator('#sidebarMenuBtn')).to_be_focused()
                    assert mp.locator('#platformSidebar').get_attribute('inert') is not None
                    mp.keyboard.press('Shift+Tab')
                    assert mp.evaluate('document.activeElement.id') != 'platformStatusBtn'
                    mp.set_viewport_size({'width': 1000, 'height': 844})
                    mp.wait_for_timeout(150)
                    assert mp.locator('#platformSidebar').get_attribute('inert') is None
                    mp.set_viewport_size({'width': 390, 'height': 844})
                    mp.wait_for_timeout(150)
                    assert mp.locator('#platformSidebar').get_attribute('inert') is not None
                    arena.busy = True
                    mp.goto(base + '/files/20261226-100000-000007/', wait_until='domcontentloaded')
                    expect(mp.locator('#arenaLiveBadge')).to_be_visible()
                    expect(mp.locator('#arenaLiveBadge')).to_contain_text('进行中')
                    assert mp.locator('.platform-nav a[data-nav="history"]').get_attribute('aria-current') == 'page'
                    mp.evaluate("document.querySelector('#folderPath').textContent='D:\\\\'+('very-long-directory-name\\\\'.repeat(18))+'Runs\\\\20261226-100000-000007'")
                    assert mp.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    wrap = mp.locator('#folderPath').evaluate('el => { const s=getComputedStyle(el); return {wrap:s.overflowWrap, right:el.getBoundingClientRect().right}; }')
                    assert wrap['wrap'] == 'anywhere' and wrap['right'] <= 390, wrap
                    arena.busy = False
                    mctx.close()
                    print('mobile inert/resize and files wrapping ok')

                    print('HOME DASHBOARD BROWSER PASS')
                finally:
                    browser.close()
    finally:
        server.shutdown()

print('PASS')
