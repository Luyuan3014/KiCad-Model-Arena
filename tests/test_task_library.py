"""Offline /task-library browser checks: catalog, briefs, cross-page select, busy lock and XSS."""
import base64, json, sys, tempfile, threading, urllib.request
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks

PNG_1PX = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
MODELS = list(arena.OPTIONS)
mA = MODELS[0]
mB = MODELS[1] if len(MODELS) > 1 else mA
eA = arena.OPTIONS[mA]['default']
eB = arena.OPTIONS[mB]['default']
if mA == mB and eA == eB:
    levels = arena.OPTIONS[mA]['efforts']
    eB = levels[1] if levels[0] == eA else levels[0]


def fmt_clock(t):
    t = int(t)
    return f'{t//60:02d}:{t%60:02d}'


def expected_order(items):
    return [t['id'] for t in sorted(items, key=lambda t: (int(t['level'][1:]) if str(t.get('level', '')).startswith('L') and t['level'][1:].isdigit() else 999, t['id']))]


def http_get(server_address, path):
    conn = HTTPConnection(server_address, timeout=10)
    conn.request('GET', path)
    res = conn.getresponse()
    body = res.read()
    out = (res.status, res.getheader('Content-Type'), body)
    conn.close()
    return out


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        review_id = '20261226-140000-000001'
        review_dir = runs/review_id
        (review_dir/'A-review').mkdir(parents=True)
        (review_dir/'B-review').mkdir()
        tid = 'led-indicator'
        tinfo = tasks.get_task(tid)
        saved_lanes = []
        for side, m, e, score in [('A', mA, eA, 92), ('B', mB, eB, 85)]:
            for kind in ('sch', 'pcb'):
                (review_dir/f'{side}-review/{kind}.png').write_bytes(PNG_1PX)
            saved_lanes.append(dict(
                model=m, effort=e, status='已交卷', score=score, passed=True, calls=12, events=['pcb_save'],
                seconds=120 + (0 if side == 'A' else 20), sch=1700000000000, pcb=1700000000000,
                parts=tinfo['parts'], nets=tinfo['nets'], footprints=tinfo['parts'], erc=0, drc=0, open=0, parity=0,
                audit_status='complete', score_version=tinfo['score_version'], task_version=tinfo['version'],
                task_id=tid, limit=tinfo['limit'], mode='standard', tool_failures=0, truncated_evidence=0,
                usage=dict(input_tokens=20000, cached_input_tokens=10000, output_tokens=4000),
                score_detail=[dict(group=g, name='项', got=mx, max=mx, ok=True, note='离线') for g, mx in arena.GROUP_MAX.items()],
            ))
        (review_dir/'results.json').write_text(json.dumps(saved_lanes, ensure_ascii=False), encoding='utf-8')
        (review_dir/'task.json').write_text(json.dumps({'task': tasks.public_task(tinfo), 'brief': 'Indicator 工程', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
        (review_dir/'自动评审.md').write_text('自动评审测试报告\n', encoding='utf-8')
        files_href = '/files/' + review_id + '/'
        init_lanes = arena.fresh()

        with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', race=lambda: None,
                            run_dir=None, lanes=init_lanes, busy=False, round_ctx=None):
            code, kind, body = http_get(server.address, '/task-library')
            assert code == 200 and kind.startswith('text/html') and b'/assets/task-library.js' in body and b'/assets/task-topology.js' in body
            assert http_get(server.address, '/task-library/')[0] == 200
            code, kind, body = http_get(server.address, '/tasks')
            assert code == 200 and kind.startswith('application/json') and len(json.loads(body)) == len(tasks.REGISTRY)

            base_url = 'http://' + server.address
            from playwright.sync_api import sync_playwright, expect

            init_script = """
            (() => {
              const timers = new Set();
              const origSet = window.setInterval.bind(window);
              window.setInterval = (fn, ms, ...args) => { const id = origSet(fn, ms, ...args); timers.add(id); return id; };
              window.__clearTrackedTimers = () => { for (const id of timers) clearInterval(id); timers.clear(); };
              window.__activeFetches = 0;
              const origFetch = window.fetch.bind(window);
              window.fetch = (...args) => { window.__activeFetches += 1; return origFetch(...args).finally(() => { window.__activeFetches -= 1; }); };
            })();
            """

            def quiesce(pg):
                pg.evaluate('window.__clearTrackedTimers && window.__clearTrackedTimers()')
                pg.wait_for_function('window.__activeFetches === 0', timeout=5000)

            def clean_goto(pg, url):
                quiesce(pg)
                pg.goto(url, wait_until='domcontentloaded')

            def clean_close(ctx, pg):
                quiesce(pg)
                ctx.close()

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    ctx.add_init_script(init_script)
                    page = ctx.new_page()
                    page.set_default_timeout(10000)
                    errors, start_posts, nav_urls = [], [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: start_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    page.on('framenavigated', lambda f: nav_urls.append(f.url) if f.parent_frame is None else None)

                    # Top navigation from all three existing pages leads to the real library page with aria-current.
                    origins = ['/', '/arena', '/leaderboard', files_href]
                    for origin in origins:
                        clean_goto(page, base_url + origin)
                        expect(page.locator('.platform-nav a[data-nav="tasks"]')).to_have_attribute('href', '/task-library')
                        page.locator('.platform-nav a[data-nav="tasks"]').click()
                        expect(page).to_have_url(base_url + '/task-library')
                        expect(page.locator('.platform-nav a[data-nav="tasks"]')).to_have_attribute('aria-current', 'page')
                        assert page.locator('.platform-nav a[aria-current="page"]').count() == 1
                        expect(page.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))

                    # Direct refresh preserves the page and reloads cards.
                    quiesce(page)
                    page.reload(wait_until='domcontentloaded')
                    expect(page).to_have_url(base_url + '/task-library')
                    expect(page.locator('.platform-nav a[data-nav="tasks"]')).to_have_attribute('aria-current', 'page')
                    expect(page.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))

                    # Cards expose title, difficulty/level, specs, summary and SVG topology in L1 -> L3 order.
                    order_ids = page.locator('#taskGrid .task-card').evaluate_all('els => els.map(e => e.dataset.taskId)')
                    assert order_ids == expected_order(list(tasks.REGISTRY.values())), order_ids
                    for t in tasks.REGISTRY.values():
                        card = page.locator(f'#taskGrid .task-card[data-task-id="{t["id"]}"]')
                        txt = card.text_content()
                        assert t['title'] in txt and t['difficulty'] in txt and t['level'] in txt and fmt_clock(t['limit']) in txt, txt
                        assert str(t['parts']) in txt and str(t['nets']) in txt and t['summary'] in txt, txt
                        assert card.locator('.topology-thumb svg').count() == 1
                        assert t['title'] in card.locator('.topology-thumb').get_attribute('aria-label')
                    assert page.locator('.task-card[data-task-id="open-led"] .topology-thumb svg').inner_html() != page.locator('.task-card[data-task-id="repair-led"] .topology-thumb svg').inner_html()

                    # Shared topology SVG is identical between library and arena quick-pick modal.
                    lib_svg = page.locator('.task-card[data-task-id="led-chaser"] .topology-thumb svg').inner_html()
                    clean_goto(page, base_url + '/arena')
                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    modal_svg = page.locator('#taskList .task-opt[data-task-id="led-chaser"] .task-thumb svg').inner_html()
                    assert modal_svg == lib_svg
                    assert page.evaluate('taskTopology === window.TaskTopology') is True
                    page.keyboard.press('Escape')

                    # Difficulty filter, title/summary search, L-order retention and zero-result reset.
                    clean_goto(page, base_url + '/task-library')
                    expect(page.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))
                    page.locator('#libDifficultyFilter').select_option('简单')
                    easy_items = [t for t in tasks.REGISTRY.values() if t['difficulty'] == '简单']
                    assert page.locator('#taskGrid .task-card').count() == len(easy_items)
                    assert page.locator('#taskGrid .task-card').evaluate_all('els => els.map(e => e.dataset.taskId)') == expected_order(easy_items)
                    page.locator('#libResetFilters').click()
                    page.locator('#libSearch').fill('555')
                    want_555 = [t for t in tasks.REGISTRY.values() if '555' in (t['title'] + t['summary']).lower()]
                    assert page.locator('#taskGrid .task-card').evaluate_all('els => els.map(e => e.dataset.taskId)') == expected_order(want_555)
                    summary_probe = next(t for t in tasks.REGISTRY.values() if t['id'] == 'led-indicator')['summary'][:5]
                    page.locator('#libSearch').fill(summary_probe)
                    want_summary = [t for t in tasks.REGISTRY.values() if summary_probe.lower() in (t['title'] + t['summary']).lower()]
                    assert page.locator('#taskGrid .task-card').evaluate_all('els => els.map(e => e.dataset.taskId)') == expected_order(want_summary)
                    page.locator('#libSearch').fill('zzz-无匹配')
                    expect(page.locator('#libEmpty')).to_be_visible()
                    assert page.locator('#taskGrid .task-card').count() == 0 and '没有符合筛选或搜索条件' in page.locator('#libEmpty').text_content()
                    page.locator('#libEmptyReset').click()
                    expect(page.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))
                    assert page.locator('#libSearch').input_value() == '' and page.locator('#libDifficultyFilter').input_value() == ''

                    # Full brief success, failure error (never default brief), keyboard retry and focus return.
                    card_timer = page.locator('.task-card[data-task-id="timer-led"]')
                    card_timer.locator('.task-brief-card-btn').click()
                    expect(page.locator('#libBriefModal')).to_be_visible()
                    expect(page.locator('#libBriefTitle')).to_contain_text('555 单灯指示板')
                    want_timer_brief = (ROOT/'task/timer-led/brief.txt').read_text('utf-8').strip()
                    expect(page.locator('#libBriefText')).to_have_text(want_timer_brief)
                    page.keyboard.press('Escape')
                    expect(page.locator('#libBriefModal')).to_be_hidden()
                    expect(page.locator('[data-brief-task="timer-led"]')).to_be_focused()

                    brief_attempts = {'n': 0}
                    def brief_fail_once(route):
                        brief_attempts['n'] += 1
                        if brief_attempts['n'] == 1:
                            route.fulfill(status=500, body='brief broken')
                        else:
                            route.continue_()
                    page.route('**/brief?task_id=led-indicator', brief_fail_once)
                    card_led = page.locator('.task-card[data-task-id="led-indicator"]')
                    card_led.locator('.task-brief-card-btn').click()
                    expect(page.locator('#libBriefError')).to_be_visible()
                    expect(page.locator('#libBriefText')).to_have_text('')
                    assert '不会改用其他题目' in page.locator('#libBriefError').text_content()
                    expect(page.locator('#libBriefRetry')).to_be_focused()
                    page.keyboard.press('Enter')
                    expect(page.locator('#libBriefError')).to_be_hidden()
                    expect(page.locator('#libBriefText')).to_contain_text('Indicator 工程')
                    assert brief_attempts['n'] == 2
                    page.locator('#libBriefClose').click()
                    page.unroute('**/brief?task_id=led-indicator', brief_fail_once)

                    # /tasks failure and explicit retry; no fallback task is selected.
                    tctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    tctx.add_init_script(init_script)
                    tp = tctx.new_page()
                    tp_errors, tp_starts = [], []
                    tp.on('pageerror', lambda e: tp_errors.append(str(e)))
                    tp.on('request', lambda r: tp_starts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    tasks_fail = {'fail': True}
                    def task_route(route):
                        if tasks_fail['fail']:
                            route.fulfill(status=503, body='catalog down')
                        else:
                            route.continue_()
                    tp.route('**/tasks', task_route)
                    tp.goto(base_url + '/task-library', wait_until='domcontentloaded')
                    expect(tp.locator('#libLoadError')).to_be_visible()
                    expect(tp.locator('#libLoadError')).to_contain_text('题库加载失败')
                    assert '不会回退默认题' in tp.locator('#libLoadError').text_content()
                    assert tp.locator('.task-card').count() == 0 and tp.locator('.task-select-btn').count() == 0
                    tasks_fail['fail'] = False
                    tp.locator('#libRetryTasks').click()
                    expect(tp.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))
                    expect(tp.locator('#libLoadError')).to_be_hidden()
                    expect(tp.locator('.task-select-btn').first).to_be_enabled()
                    assert tp_starts == [] and tp_errors == [], (tp_starts, tp_errors)
                    tp.route('**/state', lambda r: r.abort('failed'))
                    quiesce(tp)
                    tp.reload(wait_until='domcontentloaded')
                    expect(tp.locator('#taskGrid .task-card')).to_have_count(len(tasks.REGISTRY))
                    expect(tp.locator('#libSelectBanner')).to_contain_text('连接服务端失败')
                    assert tp.locator('.task-select-btn').evaluate_all('els => els.every(b => b.disabled)')
                    assert tp.locator('.task-select-btn').first.get_attribute('aria-describedby') == 'libSelectHint libSelectBanner'
                    assert tp_starts == [], tp_starts
                    clean_close(tctx, tp)

                    # XSS safety in cards, filter options and brief text.
                    xctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    xctx.add_init_script(init_script)
                    xp = xctx.new_page()
                    payload = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
                    base_tasks = json.loads(urllib.request.urlopen(base_url + '/tasks').read().decode('utf-8'))
                    hostile_tid = base_tasks[0]['id']
                    base_tasks[0].update(title=payload, summary=payload, difficulty=payload, level=payload)
                    def json_fulfill(route, obj):
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(obj, ensure_ascii=False))
                    xp.route('**/tasks', lambda r: json_fulfill(r, base_tasks))
                    xp.route('**/brief*', lambda r: r.fulfill(status=200, content_type='text/plain; charset=utf-8', body=payload))
                    xp_errors = []
                    xp.on('pageerror', lambda e: xp_errors.append(str(e)))
                    xp.goto(base_url + '/task-library', wait_until='domcontentloaded')
                    expect(xp.locator('#taskGrid')).to_contain_text('<img src=x')
                    assert xp.locator('#taskGrid img, #taskGrid script, #libDifficultyFilter script').count() == 0
                    xp.locator(f'.task-card[data-task-id="{hostile_tid}"] .task-brief-card-btn').click()
                    expect(xp.locator('#libBriefText')).to_have_text(payload)
                    assert xp.locator('#libBriefText script, #libBriefText img').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xp_errors == [], xp_errors
                    xp.locator('#libBriefClose').click()
                    clean_close(xctx, xp)

                    # Selection with no current round: explicit URL param, validated task, no modal and no auto-start.
                    clean_goto(page, base_url + '/task-library')
                    expect(page.locator('.task-select-btn').first).to_be_enabled()
                    page.locator('.task-select-btn[data-select-task="timer-led"]').click()
                    expect(page.locator('#phaseBadge')).to_have_text('赛前配置')
                    expect(page.locator('#taskTitle')).to_have_text('555 单灯指示板')
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert any('/arena?task_id=timer-led&new=1' in u for u in nav_urls), nav_urls[-5:]
                    assert page.evaluate('selectedTaskId') == 'timer-led' and page.url.endswith('/arena?new=1')
                    expect(page.locator('#go')).to_be_enabled()
                    page.wait_for_timeout(3200)
                    assert page.locator('#taskTitle').text_content() == '555 单灯指示板' and start_posts == [], start_posts

                    # Invalid and duplicate task_id parameters never replace current selection or fire start.
                    default_tid = tasks.DEFAULT_TASK_ID
                    clean_goto(page, base_url + '/?task_id=not-a-task')
                    expect(page.locator('#taskError')).to_contain_text('无效')
                    assert page.evaluate('selectedTaskId') == default_tid and page.locator('#taskTitle').text_content() == tasks.get_task(default_tid)['title']
                    clean_goto(page, base_url + '/?task_id=timer-led&task_id=led-chaser')
                    expect(page.locator('#taskError')).to_contain_text('无效')
                    assert page.evaluate('selectedTaskId') == default_tid
                    clean_goto(page, base_url + '/?task_id=%3Cscript%3Ewindow.__xss%3D9%3C/script%3E')
                    expect(page.locator('#taskError')).to_contain_text('无效')
                    assert page.evaluate('window.__xss || 0') == 0 and page.locator('#taskTitle script').count() == 0
                    assert start_posts == [], start_posts

                    # Switch server state to an ended round: library selection enters clean setup without changing the saved round.
                    arena.lanes = saved_lanes
                    arena.run_dir = review_dir
                    arena.busy = False
                    clean_goto(page, base_url + '/arena')
                    expect(page.locator('#phaseBadge')).to_have_text('赛后复盘')
                    expect(page.locator('#autoReport')).to_be_visible()
                    before = {
                        'title': page.locator('#taskTitle').text_content(),
                        'summary': page.locator('#taskSummary').text_content(),
                        'metrics': page.locator('#cards article .metrics').nth(0).text_content(),
                        'clock': page.locator('#clock').text_content(),
                        'img': page.locator('#cards article img').nth(0).get_attribute('src'),
                        'score': page.locator('#cards article .score-num strong').nth(0).text_content(),
                        'files': page.locator('#files').get_attribute('href'),
                        'auto': page.locator('#autoReport').get_attribute('href'),
                    }
                    assert before['title'] == 'LED 指示板'
                    quiesce(page)
                    page.locator('.platform-nav a[data-nav="tasks"]').click()
                    expect(page).to_have_url(base_url + '/task-library')
                    expect(page.locator('.task-select-btn').first).to_be_enabled()
                    repair_title = tasks.get_task('repair-led')['title']
                    page.locator('.task-select-btn[data-select-task="repair-led"]').click()
                    expect(page).to_have_url(base_url + '/arena?new=1')
                    expect(page.locator('#phaseBadge')).to_have_text('赛前配置')
                    expect(page.locator('#taskTitle')).to_have_text(repair_title)
                    expect(page.locator('#taskLabel')).to_have_text('本轮拟用题')
                    expect(page.locator('#setupPanel')).to_be_visible()
                    expect(page.locator('#nextConfig')).to_be_hidden()
                    assert page.evaluate('selectedTaskId') == 'repair-led' and page.locator('#taskModal').is_hidden()
                    assert start_posts == [], start_posts
                    clean_goto(page, base_url + '/arena')
                    expect(page.locator('#phaseBadge')).to_have_text('赛后复盘')
                    after = {
                        'title': page.locator('#taskTitle').text_content(),
                        'summary': page.locator('#taskSummary').text_content(),
                        'metrics': page.locator('#cards article .metrics').nth(0).text_content(),
                        'clock': page.locator('#clock').text_content(),
                        'img': page.locator('#cards article img').nth(0).get_attribute('src'),
                        'score': page.locator('#cards article .score-num strong').nth(0).text_content(),
                        'files': page.locator('#files').get_attribute('href'),
                        'auto': page.locator('#autoReport').get_attribute('href'),
                    }
                    assert after == before, (before, after)
                    assert start_posts == [], start_posts

                    # Busy: library remains readable but selection is disabled with reason; URL param rejected too.
                    arena.busy = True
                    clean_goto(page, base_url + '/task-library')
                    expect(page.locator('#libSelectBanner')).to_be_visible()
                    expect(page.locator('#libSelectBanner')).to_contain_text('比赛正在进行')
                    assert page.locator('.task-select-btn').count() == len(tasks.REGISTRY)
                    assert page.locator('.task-select-btn').evaluate_all('els => els.every(b => b.disabled)')
                    busy_brief_card = page.locator('.task-card[data-task-id="timer-led"] .task-brief-card-btn')
                    expect(busy_brief_card).to_be_enabled()
                    busy_brief_card.click()
                    expect(page.locator('#libBriefModal')).to_be_visible()
                    expect(page.locator('#libBriefText')).not_to_have_text('')
                    page.locator('#libBriefClose').click()
                    page.evaluate("document.querySelector('.task-select-btn').click()")
                    page.wait_for_timeout(150)
                    assert page.url.endswith('/task-library')
                    clean_goto(page, base_url + '/?task_id=timer-led')
                    expect(page.locator('#phaseBadge')).to_have_text('赛中观赛')
                    expect(page.locator('#taskTitle')).to_have_text('LED 指示板')
                    expect(page.locator('#taskError')).to_contain_text('比赛进行中')
                    assert page.evaluate('selectedTaskId') == default_tid and start_posts == []

                    clean_goto(page, base_url + '/task-library')
                    expect(page.locator('.task-select-btn').first).to_be_disabled()
                    arena.busy = False
                    expect(page.locator('.task-select-btn').first).to_be_enabled(timeout=5000)
                    expect(page.locator('#libSelectBanner')).to_be_hidden()

                    # 390px: grid, filters and brief dialog never cause page-level horizontal overflow.
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.wait_for_timeout(120)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#libDifficultyFilter', '#libSearch'):
                        b = page.locator(sel).bounding_box()
                        assert b['x'] >= 0 and b['x'] + b['width'] <= 391, (sel, b)
                    cb = page.locator('.task-card').first.bounding_box()
                    assert cb['x'] >= 0 and cb['x'] + cb['width'] <= 391, cb
                    page.locator('.task-brief-card-btn').first.click()
                    expect(page.locator('#libBriefModal')).to_be_visible()
                    expect(page.locator('#libBriefText')).not_to_have_text('正在读取题面…')
                    mb = page.locator('#libBriefModal').bounding_box()
                    assert mb['x'] >= 0 and mb['x'] + mb['width'] <= 391, mb
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    page.keyboard.press('Escape')

                    # Old ?taskPicker=1 still opens arena's quick modal without starting a match.
                    clean_goto(page, base_url + '/?taskPicker=1')
                    expect(page).to_have_url(base_url + '/arena?new=1')
                    expect(page.locator('#taskModal')).to_be_visible()
                    page.keyboard.press('Escape')
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert page.locator('#taskTitle').text_content() == tasks.get_task(tasks.DEFAULT_TASK_ID)['title'] and start_posts == []

                    assert errors == [], errors
                    clean_close(ctx, page)
                    print('TASK LIBRARY BROWSER PASS')
                finally:
                    browser.close()
    finally:
        server.shutdown()

print('PASS')
