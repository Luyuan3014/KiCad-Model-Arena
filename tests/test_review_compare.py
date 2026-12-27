"""Offline browser tests for review comparison zone (backend outcome remains sole verdict source)."""
import base64, copy, json, sys, tempfile, threading, urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks

PNG_1PX = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
GROUP_MAX = list(arena.GROUP_MAX.items())
MODELS = list(arena.OPTIONS)
mA = MODELS[0]
mB = MODELS[1] if len(MODELS) > 1 else mA
eA = arena.OPTIONS[mA]['default']
eB = arena.OPTIONS[mB]['default']


def lane(idx, score, passed=True, audit='complete', status='已交卷', groups=None, **kw):
    gvals = [32, 9, 18, 21, 12] if idx == 0 else [26, 7, 15, 20, 12]
    gs = {g: [gvals[i], mx] for i, (g, mx) in enumerate(GROUP_MAX)} if groups is None else groups
    tok_in = 120000 if idx == 0 else 150000
    d = dict(
        model=mA if idx == 0 else mB, effort=eA if idx == 0 else eB, status=status,
        score=score, passed=passed, audit_status=audit, calls=40+idx*5, events=['pcb_save', 'erc_check'],
        seconds=600 if idx == 0 else 750, sch=1700000000000, pcb=1700000000000,
        parts=20, nets=17, footprints=20, erc=idx, drc=idx*3+1, open=idx, parity=idx, warns=idx,
        groups=gs, score_detail=[dict(group=g, name='项', got=mx, max=mx, ok=True, note='离线') for g, mx in GROUP_MAX],
        tokens=dict(input=tok_in, cached=tok_in//2, output=tok_in//4, total=tok_in+tok_in//4, reasoning=5000, cache_hit=0.5),
        cost=1.2+idx*0.4, tool_failures=0, truncated_evidence=0, message='离线对比测试', limit=2700, mode='standard',
        task_id='led-chaser', task_version=1, score_version=1,
    )
    d.update(kw)
    return d


def state_fixture(base_state, a, b, outcome, busy=False, run='20261226-150000-000001'):
    s = copy.deepcopy(base_state)
    s.update(busy=busy, lanes=[a, b], outcome=outcome if not busy else None, run=run, mode='standard', limit=2700)
    s['task'] = tasks.public_task(tasks.get_task('led-chaser'))
    s['series'] = {'id': run or 'pending', 'index': 1, 'total': 1}
    return s


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        run_id = '20261226-150000-000001'
        fake_history_dir = tmp/'runs'/run_id
        fake_history_dir.mkdir(parents=True)
        (fake_history_dir/'自动评审.md').write_text('报告\n', encoding='utf-8')
        init_lanes = arena.fresh()
        with patch.multiple(arena, RUNS=tmp/'runs', PRICING_FILE=tmp/'pricing.json', run_dir=None, lanes=init_lanes, busy=False, round_ctx=None):
            base_state = json.loads(urllib.request.urlopen('http://' + server.address + '/state').read().decode('utf-8'))
            base_url = 'http://' + server.address
            from playwright.sync_api import sync_playwright, expect

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 1000})
                    ctx.add_init_script("""
                    (() => {
                      const timers = new Set(), origSet = window.setInterval.bind(window);
                      window.setInterval = (fn, ms, ...args) => { const id = origSet(fn, ms, ...args); timers.add(id); return id; };
                      window.__clearTrackedTimers = () => { for (const id of timers) clearInterval(id); timers.clear(); };
                      window.__activeFetches = 0;
                      const origFetch = window.fetch.bind(window);
                      window.fetch = (...args) => { window.__activeFetches += 1; return origFetch(...args).finally(() => { window.__activeFetches -= 1; }); };
                    })();
                    """)
                    page = ctx.new_page()
                    page.set_default_timeout(10000)
                    errors, start_posts = [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: start_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)

                    current = {'state': None, 'history': {'rounds': [], 'stats': []}}
                    def json_fulfill(route, obj):
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(obj, ensure_ascii=False))
                    page.route('**/state', lambda r: json_fulfill(r, current['state']))
                    page.route('**/history', lambda r: json_fulfill(r, current['history']))
                    for pat in ('**/sch.png*', '**/pcb.png*'):
                        page.route(pat, lambda r: r.fulfill(status=200, content_type='image/png', body=PNG_1PX))

                    def push(st, hist=None):
                        current['state'] = st
                        if hist is not None:
                            current['history'] = hist
                        page.evaluate('poll()')

                    a1, b1 = lane(0, 92, True), lane(1, 80, True)
                    o1 = dict(outcome_version=2, reason='higher_score', winner='A', leader='A', counted=True, mirror=False, note='双方通过硬门槛，A 组总分较高')
                    full_state = state_fixture(base_state, a1, b1, o1)
                    # History deliberately disagrees on winner/note; compare must use /state.outcome only.
                    hist_conflict = {'rounds': [{'run': run_id, 'winner': 'B', 'note': '历史假结论', 'manual': False}], 'stats': []}

                    # Setup pre-start first: comparison is hidden.
                    pre_state = state_fixture(base_state, lane(0, None, None, 'pending', '等待开赛', sch=0, pcb=0, seconds=0), lane(1, None, None, 'pending', '等待开赛', sch=0, pcb=0, seconds=0), None, run='')
                    current['state'] = pre_state
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    expect(page.locator('#phaseBadge')).to_have_text('赛前配置')
                    expect(page.locator('#reviewCompare')).to_be_hidden()
                    expect(page.locator('#compareJump')).to_be_hidden()

                    # Complete A-win review: hierarchy stays verdict -> drawings -> comparison -> next config.
                    push(full_state, hist_conflict)
                    expect(page.locator('#phaseBadge')).to_have_text('赛后复盘')
                    expect(page.locator('#reviewCompare')).to_be_visible()
                    expect(page.locator('#verdictBar')).to_be_visible()
                    expect(page.locator('#cards article .view').first).to_be_visible()
                    assert float(page.locator('#cards article .view').first.bounding_box()['height']) >= 390
                    rb = page.locator('#reviewCompare').bounding_box()
                    cb = page.locator('#cards').bounding_box()
                    nb = page.locator('#nextConfig').bounding_box()
                    assert rb['y'] >= cb['y'] + cb['height'] - 1 and rb['y'] + rb['height'] <= nb['y'] + 1, (cb, rb, nb)

                    expect(page.locator('#compareScoreDiff')).to_have_text('+12')
                    expect(page.locator('#compareScoreLead')).to_contain_text('A 组')
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：A 组胜')
                    expect(page.locator('#compareDataBadge')).to_have_text('数据完整')
                    expect(page.locator('#compareGateSummary')).to_contain_text('硬门槛通过')
                    assert page.locator('#compareGateSummary .gate-tag.ok').count() == 2
                    expect(page.locator('#compareMaxGroup')).to_have_text('电路连接（+6 分）')
                    assert page.locator('#compareGroupsTable tbody tr').count() == 5
                    assert page.locator('#compareGroupsTable .max-tag').count() == 1
                    r0 = page.locator('#compareGroupsTable tbody tr').nth(0)
                    assert r0.locator('td').nth(1).text_content() == '32 / 34'
                    assert r0.locator('td').nth(2).text_content() == '26 / 34'
                    assert r0.locator('td').nth(3).text_content() == '+6'
                    assert page.locator('#compareGroupsTable .pair-bars').count() == 5
                    assert 'A 组 32 / 34' in page.locator('#compareGroupsTable .pair-bars').first.get_attribute('aria-label')
                    assert page.locator('#compareGroupsTable .pair-bars i').first.evaluate('el => Number.isFinite(parseFloat(el.style.width)) && parseFloat(el.style.width) > 0')
                    labels = page.locator('#compareMetricsTable tbody tr td.group-label-cell').all_text_contents()
                    assert labels == ['ERC 错误', 'DRC 错误', '未连接', '图板差异', '交卷用时', '总 Token'], labels
                    assert page.locator('#compareMetricsTable tbody tr').count() == 6
                    trow = page.locator('#compareMetricsTable tbody tr').nth(4)
                    assert trow.locator('td').nth(1).text_content() == '10:00' and trow.locator('td').nth(2).text_content() == '12:30'
                    assert trow.locator('td').nth(3).text_content() == '-150 秒', trow.text_content()
                    assert page.locator('#compareMetricsTable tbody tr').nth(5).locator('td').nth(3).text_content() == '-37.5k', page.locator('#compareMetricsTable tbody tr').nth(5).text_content()
                    expect(page.locator('#compareOutcomeNote')).to_have_text(o1['note'])

                    # Jump link reaches the comparison section without hiding verdict/drawings.
                    page.locator('#compareJump').click()
                    expect(page.locator('#reviewCompare')).to_be_focused()

                    # Both failed: scores/groups still compared, never formal win.
                    af = lane(0, 96, False, groups={'电路连接': [33, 34], '元件与封装': [10, 10], '原理图可读性': [18, 20], 'PCB': [23, 24], '验证': [12, 12]})
                    bf = lane(1, 88, False, groups={'电路连接': [28, 34], '元件与封装': [8, 10], '原理图可读性': [16, 20], 'PCB': [24, 24], '验证': [12, 12]})
                    of = dict(outcome_version=2, reason='both_failed', winner=None, leader='A', counted=False, mirror=False, note='双方未通过，A 组分项领先，不计正式胜负')
                    push(state_fixture(base_state, af, bf, of), {'rounds': []})
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：不计正式胜负')
                    expect(page.locator('#compareScoreDiff')).to_have_text('+8')
                    expect(page.locator('#compareScoreLead')).to_contain_text('非正式胜方')
                    expect(page.locator('#compareOutcomeNote')).to_have_text(of['note'])
                    expect(page.locator('#compareDataBadge')).to_have_text('数据完整')
                    txt_both_fail = page.locator('#reviewCompare').text_content()
                    assert '正式胜方：A' not in txt_both_fail and 'A 组获胜' not in txt_both_fail
                    assert page.locator('#compareGroupsTable tbody tr').count() == 5

                    # Official tie and mirror non-counted outcomes still follow backend outcome only.
                    ot = dict(outcome_version=2, reason='draw', winner='tie', leader=None, counted=True, mirror=False, note='双方通过且总分相同，正式平局')
                    push(state_fixture(base_state, lane(0, 85, True), lane(1, 85, True), ot), {'rounds': []})
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：双方平局')
                    expect(page.locator('#compareScoreDiff')).to_have_text('0')
                    expect(page.locator('#compareScoreLead')).to_have_text('双方总分相同')
                    om = dict(outcome_version=2, reason='mirror', winner=None, leader=None, counted=False, mirror=True, note='镜像对照，不计正式胜负')
                    push(state_fixture(base_state, lane(0, 86, True), lane(1, 81, True), om), {'rounds': []})
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：不计正式胜负')
                    expect(page.locator('#compareScoreLead')).to_contain_text('非正式胜方')

                    # Next-round drafts (task, mode, rounds, model/effort) never change current compare.
                    back_to_full = state_fixture(base_state, a1, b1, o1)
                    push(back_to_full, {'rounds': []})
                    html_before = page.locator('#reviewCompare').inner_html()
                    page.locator('#taskPickBtn').click()
                    page.locator('.task-opt[data-task-id="timer-led"] .task-use-btn').click()
                    page.locator('#taskConfirm').click()
                    page.locator('#runModeSelect').select_option('full')
                    page.locator('#repeatSelect').select_option('3')
                    fold0 = page.locator('#cards article .settings-fold').nth(0)
                    fold0.locator('summary').click()
                    sel0 = page.locator('#cards article .model').nth(0)
                    other_model = next(m for m in arena.OPTIONS if m != sel0.input_value()) if len(arena.OPTIONS) > 1 else sel0.input_value()
                    sel0.select_option(other_model)
                    draft_model = sel0.input_value()
                    cur_header_model = page.locator('#cards article .subline code').nth(0).text_content()
                    assert cur_header_model == a1['model']
                    page.evaluate('poll()')
                    assert page.locator('#reviewCompare').inner_html() == html_before
                    assert sel0.input_value() == draft_model
                    assert page.evaluate('selectedTaskId') == 'timer-led'
                    assert start_posts == [], start_posts

                    # Pending -> unverified -> stopped/missing fields -> poll back to complete.
                    ap = lane(0, None, None, 'pending', '已交卷', groups={'电路连接': [20, 34], '元件与封装': [6, 10], '原理图可读性': [], '验证': [10, 12]})
                    bp = lane(1, 88, False, 'complete', groups={'电路连接': [26, 34], '元件与封装': [7, 10], '原理图可读性': [15, 20], 'PCB': [20, 24], '验证': [12, 12]}, erc=None, tokens=None)
                    push(state_fixture(base_state, ap, bp, None), {'rounds': []})
                    expect(page.locator('#compareDataBadge')).to_have_text('数据不完整')
                    expect(page.locator('#compareScopeNote')).to_contain_text('数据不完整，仅供定位差异')
                    expect(page.locator('#compareScoreDiff')).to_have_text('—')
                    expect(page.locator('#compareFormalVerdict')).to_contain_text('暂不判胜')
                    assert page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(1).text_content() == '—'
                    assert page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(3).text_content() == '—'
                    assert page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(2).text_content() == '26 / 34'
                    expect(page.locator('#compareMaxGroup')).to_have_text('暂无成对分项数据')
                    assert page.locator('#compareGroupsTable tbody tr').nth(2).locator('td').nth(1).text_content() == '—'
                    assert page.locator('#compareGroupsTable tbody tr').nth(3).locator('td').nth(1).text_content() == '—'
                    assert page.locator('#compareMetricsTable tbody tr').nth(0).locator('td').nth(2).text_content() == '—'
                    assert page.locator('#compareMetricsTable tbody tr').nth(5).locator('td').nth(3).text_content() == '—'
                    txt_pending = page.locator('#reviewCompare').text_content()
                    assert 'NaN' not in txt_pending and 'undefined' not in txt_pending and 'Infinity' not in txt_pending and '-0' not in txt_pending

                    ou = dict(outcome_version=2, reason='unverified', winner=None, leader=None, counted=False, mirror=False, note='复核证据未完整，不计正式胜负')
                    push(state_fixture(base_state, lane(0, None, None, 'failed'), b1, ou), {'rounds': []})
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：不计正式胜负')
                    expect(page.locator('#compareOutcomeNote')).to_have_text(ou['note'])
                    expect(page.locator('#compareScoreDiff')).to_have_text('—')

                    # Stopped, missing max lengths, -0 score normalization.
                    gs_a = {'电路连接': [5], '元件与封装': [4, 10, 99], '原理图可读性': [6, 20]}
                    as_stop = lane(0, -0.0, False, 'complete', '已停止', groups=gs_a, drc=None)
                    bs_zero = lane(1, 0.0, False, 'complete', '已交卷')
                    os_inc = dict(outcome_version=2, reason='incomplete', winner=None, leader=None, counted=False, mirror=False, note='A 组已停止，保留已有分项')
                    push(state_fixture(base_state, as_stop, bs_zero, os_inc), {'rounds': []})
                    expect(page.locator('#compareScoreDiff')).to_have_text('0')
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：不计正式胜负')
                    expect(page.locator('#compareDataBadge')).to_have_text('数据不完整')
                    assert page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(1).text_content() == '5 / —'
                    assert page.locator('#compareGroupsTable tbody tr').nth(3).locator('td').nth(1).text_content() == '—'
                    assert page.locator('#compareMetricsTable tbody tr').nth(1).locator('td').nth(1).text_content() == '—'
                    assert '-0' not in page.locator('#reviewCompare').text_content()

                    # Pure builder tolerates lanes array lengths and non-array/malformed tuples without NaN.
                    pure = page.evaluate("""() => {
                      const st = state; // lexical global from arena.js (current stopped scenario)
                      const one = ReviewCompare.buildModel({...st, lanes: [st.lanes[0]]});
                      const zero = ReviewCompare.buildModel({...st, lanes: []});
                      const badTuples = ReviewCompare.buildModel({...st, lanes: [{...st.lanes[0], groups: {'电路连接': null, 'PCB': 'bad'}}, st.lanes[1]]});
                      return {oneB: one.rows[0].diff, zeroDiff: zero.scoreDiffText, badDiff: badTuples.rows[0].diff, s: JSON.stringify([one, zero, badTuples])};
                    }""")
                    assert pure['oneB'] is None and pure['zeroDiff'] == '—' and pure['badDiff'] is None
                    assert 'NaN' not in pure['s'] and 'undefined' not in pure['s'] and 'Infinity' not in pure['s']

                    # Poll updates current review again (late completion).
                    push(back_to_full, {'rounds': []})
                    expect(page.locator('#compareDataBadge')).to_have_text('数据完整')
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：A 组胜')
                    expect(page.locator('#compareScoreDiff')).to_have_text('+12')

                    # Live hides comparison and preserves large drawing stage.
                    push(state_fixture(base_state, lane(0, None, None, 'pending', '模型设计中'), lane(1, None, None, 'pending', '模型设计中'), None, busy=True), {'rounds': []})
                    expect(page.locator('#phaseBadge')).to_have_text('赛中观赛')
                    expect(page.locator('#reviewCompare')).to_be_hidden()
                    expect(page.locator('#verdictBar')).to_be_hidden()
                    expect(page.locator('.stage-toolbar')).to_be_visible()

                    # XSS payloads in model/effort/outcome note stay text only.
                    xs_a = lane(0, 91, True, model='<img src=x onerror="window.__xss=41">', effort='<script>window.__xss=42</script>')
                    payload = '<img src=x onerror="window.__xss=43"><script>window.__xss=44</script>'
                    ox = dict(o1, note=payload)
                    push(state_fixture(base_state, xs_a, b1, ox), {'rounds': []})
                    expect(page.locator('#reviewCompare')).to_contain_text('<img src=x')
                    assert page.locator('#reviewCompare img, #reviewCompare script').count() == 0
                    assert '&lt;img' in page.locator('#reviewCompare').inner_html()
                    assert page.evaluate('window.__xss || 0') == 0

                    # 390px: review verdict, drawings, comparison and next config all readable without page overflow.
                    push(back_to_full, {'rounds': []})
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.wait_for_timeout(150)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#verdictBar', '#cards', '#reviewCompare', '#nextConfig'):
                        b = page.locator(sel).bounding_box()
                        assert b['x'] >= 0 and b['x'] + b['width'] <= 391, (sel, b)
                    expect(page.locator('#compareGroupsTable')).to_be_attached()
                    for row in page.locator('#compareGroupsTable tbody tr').all():
                        vals = row.locator('td').all_text_contents()
                        assert len(vals) == 5 and all('—' in v or any(ch.isdigit() for ch in v) for v in vals[1:4]), vals
                    page.locator('#compareJump').click()
                    expect(page.locator('#reviewCompare')).to_be_focused()
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

                    assert errors == [] and start_posts == [], (errors, start_posts)
                    page.evaluate('window.__clearTrackedTimers()')
                    page.wait_for_function('window.__activeFetches === 0')
                    ctx.close()
                    print('REVIEW COMPARE BROWSER PASS')
                finally:
                    browser.close()
    finally:
        server.shutdown()

print('PASS')
