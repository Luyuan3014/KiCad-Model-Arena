"""Offline V3-01D tests: backend history metadata and real Chromium UI checks (no model/KiCad calls)."""
import base64, json, sys, tempfile, threading, time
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
    efforts = arena.OPTIONS[mA]['efforts']
    assert len(efforts) > 1
    eB = efforts[1] if efforts[0] == eA else efforts[0]
assert (mA, eA) != (mB, eB)
user_choices = [dict(model=mA, effort=eA), dict(model=mB, effort=eB)]


def lane_dict(model, effort, score, passed, tid, tv=1, limit=2700, usage_in=1000, cost_rate=True):
    t = tasks.get_task(tid)
    return dict(model=model, effort=effort, status='已交卷', score=score, passed=passed,
                calls=4, events=[], seconds=150, sch=1, pcb=1, nets=t['nets'], parts=t['parts'], footprints=t['parts'],
                erc=0, drc=0 if passed else 1, open=0, parity=0, audit_status='complete', score_version=1,
                task_id=tid, task_version=tv, limit=limit,
                usage=dict(input_tokens=usage_in, cached_input_tokens=usage_in//2, output_tokens=usage_in//4),
                score_detail=[dict(group=g, name='项', got=m, max=m, ok=True, note='离线') for g, m in arena.GROUP_MAX.items()])


def fmt_tok(n):
    return ('%.2fM' % (n/1e6)) if n >= 1e6 else (('%.1fk' % (n/1e3)) if n >= 1e4 else f'{n:,}')


def expected_totals_text(rounds):
    ins = sum(l['tokens']['input'] for r in rounds for l in r['lanes'] if l.get('tokens'))
    cached = sum(l['tokens']['cached'] for r in rounds for l in r['lanes'] if l.get('tokens'))
    cost = sum(l['cost'] for r in rounds for l in r['lanes'] if l.get('cost') is not None)
    return ins, cached, round(cost, 4)


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    try:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = Path(tmp)
        runs = tmp/'runs'
        finish_ev = threading.Event()
        finish_ev.set()  # default: immediate finish unless scenario holds it

        def fake_race():
            try:
                finish_ev.wait(timeout=15)
                folder = arena.run_dir
                for i, s in enumerate(arena.lanes):
                    side = 'AB'[i]
                    rev = folder/(side+'-review')
                    rev.mkdir(exist_ok=True)
                    (rev/'sch.png').write_bytes(PNG_1PX)
                    (rev/'pcb.png').write_bytes(PNG_1PX)
                    t = tasks.get_task(s['task_id'])
                    s.update(status='已交卷', sch=1700000000000+i, pcb=1700000000000+i, seconds=120 + i*30, parts=t['parts'], nets=t['nets'], footprints=t['parts'],
                             erc=0, drc=0, open=0, parity=0, score=90 - i*5, passed=True, audit_status='complete',
                             usage=dict(input_tokens=2000, cached_input_tokens=1000, output_tokens=500),
                             score_detail=[dict(group=g, name='项', got=m, max=m, ok=True, note='离线') for g, m in arena.GROUP_MAX.items()])
                (folder/'results.json').write_text(json.dumps(arena.lanes, ensure_ascii=False), encoding='utf-8')
                arena.write_report(folder, arena.lanes)
            finally:
                arena.busy = False

        init_lanes = arena.fresh()
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', race=fake_race,
                            run_dir=None, lanes=init_lanes, busy=False, round_ctx=None):
            (tmp/'pricing.json').write_text(json.dumps({'currency': '¥', 'default': {'input': 2, 'output': 10}, 'models': {}}), encoding='utf-8')
            base_url = 'http://' + server.address

            # Seed 4 historical rounds across tasks/difficulties AFTER first-match scenario? Seed before: page shows restored latest round then.
            # For clean pre-start first scenario we start with empty RUNS, then seed after scenario 1 & 2.

            from playwright.sync_api import sync_playwright, expect

            t0 = time.monotonic()
            def mark(msg):
                print(f'[{time.monotonic()-t0:.2f}s] {msg}', flush=True)

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    page = ctx.new_page()
                    page.set_default_timeout(8000)
                    mark('chromium launched')
                    errors = []
                    start_posts = []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: start_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)

                    page.goto(base_url + '/', wait_until='domcontentloaded')
                    # Fresh empty RUNS -> default led-chaser pre-start.
                    expect(page.locator('#taskTitle')).to_have_text('五灯流水板', timeout=8000)
                    tm0 = page.locator('#taskMeta').text_content()
                    assert '中等' in tm0 and 'L3' in tm0 and '45:00' in tm0 and '2700' not in tm0, tm0
                    assert '五灯流水板' not in page.locator('#taskBar').text_content()  # no duplicate title in bar
                    full_html = page.content()
                    assert '来源 /brief?task_id=' not in full_html and '下轮题（本轮进行中已锁定）' not in full_html
                    assert page.locator('#clock').text_content() == '45:00'
                    m0_txt = page.locator('#cards article').nth(0).locator('.metrics').text_content()
                    assert '/ 20' in m0_txt and '/ 17' in m0_txt, m0_txt

                    # Desktop two columns side by side, no horizontal overflow.
                    b0 = page.locator('#cards article').nth(0).bounding_box()
                    b1 = page.locator('#cards article').nth(1).bounding_box()
                    assert abs(b0['y'] - b1['y']) < 5 and b0['x'] < b1['x'], (b0, b1)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

                    # User chooses non-default models/efforts; selection must survive task switch and polls.
                    sels = page.locator('#cards article .model')
                    effs = page.locator('#cards article .effort')
                    sels.nth(0).select_option(mA)
                    effs.nth(0).select_option(eA)
                    sels.nth(1).select_option(mB)
                    effs.nth(1).select_option(eB)

                    mark('initial default ok')
                    # Open task picker via keyboard Enter.
                    page.locator('#taskPickBtn').focus()
                    page.keyboard.press('Enter')
                    expect(page.locator('#taskModal')).to_be_visible()
                    assert page.locator('#taskList .task-opt').count() == len(tasks.REGISTRY)
                    order_ids = page.locator('#taskList .task-opt').evaluate_all('els => els.map(e => e.dataset.taskId)')
                    exp_order = [t['id'] for t in sorted(tasks.REGISTRY.values(), key=lambda t: (int(t['level'][1:]) if str(t.get('level','')).startswith('L') and t['level'][1:].isdigit() else 999, t['id']))]
                    assert order_ids == exp_order, (order_ids, exp_order)  # L1 -> L2 -> L3, id tiebreak
                    assert page.locator('.task-opt.sel').get_attribute('data-task-id') == 'led-chaser'  # default still chaser

                    # Repro: chaser selected, filter simple -> simple tasks only, no selected row, confirm disabled.
                    expect(page.locator('#taskBriefPre')).to_have_text('点击「查看完整题面」预览题面')
                    page.locator('.task-opt[data-task-id="led-chaser"] .task-brief-btn').click()
                    expect(page.locator('#taskBriefPre')).to_contain_text('Chase 工程')
                    page.locator('#taskDiffFilter').select_option('简单')
                    easy_cnt = sum(1 for t in tasks.REGISTRY.values() if t['difficulty'] == '简单')
                    assert page.locator('#taskList .task-opt').count() == easy_cnt
                    assert page.locator('.task-opt.sel').count() == 0 and page.locator('.task-radio:checked').count() == 0
                    expect(page.locator('#taskConfirm')).to_be_disabled()
                    assert '不在筛选结果中' in page.locator('#taskChosenHint').text_content()
                    assert 'Chase 工程' not in page.locator('#taskBriefPre').text_content()
                    page.evaluate("const b=document.querySelector('#taskConfirm');b.disabled=false;b.click();")
                    expect(page.locator('#taskModal')).to_be_visible()
                    assert page.locator('#taskConfirm').is_disabled()
                    assert '不在当前筛选结果中' in page.locator('#taskModalError').text_content()
                    assert page.locator('#taskTitle').text_content() == '五灯流水板' and len(start_posts) == 0

                    # Zero results also disables confirm; choosing visible row updates hint; cancel discards.
                    page.locator('#taskSearch').fill('zzz-none')
                    assert page.locator('#taskList .task-opt').count() == 0
                    expect(page.locator('#taskConfirm')).to_be_disabled()
                    page.locator('#taskSearch').fill('')
                    assert page.locator('#taskList .task-opt').count() == easy_cnt
                    expect(page.locator('#taskConfirm')).to_be_disabled()
                    page.locator('.task-opt[data-task-id="timer-led"] .task-use-btn').click()
                    expect(page.locator('#taskConfirm')).to_be_enabled()
                    assert '已选中：555 单灯指示板' in page.locator('#taskChosenHint').text_content()
                    page.locator('#taskCancel').click()
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert page.locator('#taskTitle').text_content() == '五灯流水板'

                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    assert page.locator('#taskList .task-opt').count() == len(tasks.REGISTRY)

                    # Difficulty filter and search by title & summary.
                    page.locator('#taskDiffFilter').select_option('入门')
                    assert page.locator('#taskList .task-opt').count() == 1
                    assert 'LED 指示板' in page.locator('#taskList').text_content()
                    page.locator('#taskDiffFilter').select_option('')
                    page.locator('#taskSearch').fill('限流')
                    n_ql = sum(1 for t in tasks.REGISTRY.values() if '限流' in (t['title'] + t['summary']))
                    assert page.locator('#taskList .task-opt').count() == n_ql and 'LED 指示板' in page.locator('#taskList').text_content()
                    page.locator('#taskSearch').fill('555')
                    n_555 = sum(1 for t in tasks.REGISTRY.values() if '555' in (t['title'] + t['summary']))
                    assert page.locator('#taskList .task-opt').count() == n_555 and n_555 >= 2
                    page.locator('#taskSearch').fill('单灯')
                    n_dt = sum(1 for t in tasks.REGISTRY.values() if '单灯' in (t['title'] + t['summary']))
                    assert page.locator('#taskList .task-opt').count() == n_dt and '单灯' in page.locator('#taskList .task-opt b').first.text_content()
                    page.locator('#taskSearch').fill('zzz-none-match')
                    assert page.locator('#taskList .task-opt').count() == 0
                    page.locator('#taskSearch').fill('')
                    assert page.locator('#taskList .task-opt').count() == len(tasks.REGISTRY)

                    # View full brief for timer-led, then brief error path, then success recovery.
                    page.locator('.task-opt[data-task-id="timer-led"] .task-brief-btn').click()
                    expect(page.locator('#taskBriefPre')).not_to_have_text('正在读取题面…')
                    want_timer_brief = (ROOT/'task'/'timer-led'/'brief.txt').read_text('utf-8')
                    assert page.locator('#taskBriefPre').text_content().strip() == want_timer_brief.strip()

                    page.route('**/brief?task_id=led-indicator', lambda r: r.fulfill(status=500, body='brief broken'))
                    page.locator('.task-opt[data-task-id="led-indicator"] .task-brief-btn').click()
                    expect(page.locator('#taskModalError')).to_be_visible()
                    assert '题面加载失败' in page.locator('#taskModalError').text_content()
                    page.unroute('**/brief?task_id=led-indicator')
                    page.locator('.task-opt[data-task-id="led-indicator"] .task-brief-btn').click()
                    expect(page.locator('#taskModalError')).to_be_hidden()
                    expect(page.locator('#taskBriefPre')).to_contain_text('Indicator')

                    # Select led-indicator and confirm: no match started, pre-start view/denominators/limit updated, models kept.
                    page.locator('.task-opt[data-task-id="led-indicator"] .task-use-btn').click()
                    assert page.locator('#taskModal').is_visible()
                    assert page.locator('#taskTitle').text_content() == '五灯流水板'  # not applied before confirm
                    page.locator('#taskConfirm').click()
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert len(start_posts) == 0, start_posts
                    expect(page.locator('#taskTitle')).to_have_text('LED 指示板')
                    tm_led = page.locator('#taskMeta').text_content()
                    assert '入门' in tm_led and 'L1' in tm_led and '15:00' in tm_led and '秒' not in tm_led, tm_led
                    assert 'LED 指示板' not in page.locator('#taskBar').text_content()
                    assert page.locator('#clock').text_content() == '15:00'
                    m_txt = page.locator('#cards article').nth(0).locator('.metrics').text_content()
                    assert '/ 3' in m_txt and '/ 20' not in m_txt and '/ 17' not in m_txt, m_txt

                    # Wait multiple poll cycles: selection and model choices never overwritten.
                    page.wait_for_timeout(3300)
                    assert page.locator('#taskTitle').text_content() == 'LED 指示板'
                    assert page.locator('#taskTitle').text_content() == 'LED 指示板'
                    assert sels.nth(0).input_value() == mA and effs.nth(0).input_value() == eA
                    assert sels.nth(1).input_value() == mB and effs.nth(1).input_value() == eB

                    # Esc cancels modal without changing selection; backdrop click & cancel also close.
                    page.locator('#taskPickBtn').click()
                    page.locator('.task-opt[data-task-id="led-chaser"] .task-use-btn').click()
                    page.keyboard.press('Escape')
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert page.evaluate('document.activeElement.id') == 'taskPickBtn'
                    assert page.locator('#taskTitle').text_content() == 'LED 指示板'

                    page.locator('#taskPickBtn').click()
                    page.mouse.click(2, 2)
                    expect(page.locator('#taskModal')).to_be_hidden()

                    mark('picker modal & pre-start sync ok')
                    # Start via button: POST body must be {task_id, lanes}; hold busy to verify lock & read-only.
                    finish_ev.clear()
                    page.locator('#go').click()
                    expect(page.locator('#taskPickBtn')).to_be_disabled(timeout=5000)
                    assert page.locator('#go').text_content().find('停止本轮') >= 0
                    assert not page.locator('#cards article .settings').nth(0).is_visible()
                    assert page.evaluate("openTaskModal() || document.querySelector('#taskModal').open") is False
                    assert page.locator('#taskLabel').text_content() == '本轮赛题'
                    tmeta_busy = page.locator('#taskMeta').text_content()
                    assert '难度' in tmeta_busy and '限时' in tmeta_busy and '15:00' in tmeta_busy and '入门' in tmeta_busy
                    assert page.locator('#pickRole').text_content() == '下轮设置' and '锁定' not in page.locator('#taskBar').text_content()
                    assert len(start_posts) == 1
                    body0 = json.loads(start_posts[0])
                    assert set(body0) == {'task_id', 'mode', 'rounds', 'lanes'} and body0['task_id'] == 'led-indicator', body0
                    assert body0['mode'] == 'standard' and body0['rounds'] == 1, body0
                    assert body0['lanes'] == user_choices, (body0['lanes'], user_choices)

                    finish_ev.set()
                    expect(page.locator('#taskPickBtn')).to_be_enabled(timeout=8000)
                    expect(page.locator('#go')).to_contain_text('再赛一轮')

                    # Existing results: current round title/summary/metrics/clock/img/files preserved when picking next task.
                    cur_title = page.locator('#taskTitle').text_content()
                    cur_sum = page.locator('#taskSummary').text_content()
                    cur_metrics = page.locator('#cards article').nth(0).locator('.metrics').text_content()
                    cur_clock = page.locator('#clock').text_content()
                    files_href = page.locator('#files').get_attribute('href')
                    img_src = page.locator('#cards article img').nth(0).get_attribute('src')
                    assert cur_title == 'LED 指示板' and cur_metrics.find('/ 3') >= 0 and files_href.endswith('/') and files_href != '/files//'
                    assert page.locator('#cards article img').nth(0).is_visible()

                    page.locator('#taskPickBtn').click()
                    page.locator('#taskDiffFilter').select_option('简单')
                    assert page.locator('#taskList .task-opt').count() == easy_cnt
                    page.locator('.task-opt[data-task-id="timer-led"] .task-use-btn').click()
                    page.locator('#taskConfirm').click()
                    expect(page.locator('#taskModal')).to_be_hidden()
                    assert len(start_posts) == 1  # confirming next task still never starts a match
                    assert page.locator('#taskTitle').text_content() == cur_title
                    assert page.locator('#taskSummary').text_content() == cur_sum
                    assert page.locator('#cards article').nth(0).locator('.metrics').text_content() == cur_metrics
                    assert page.locator('#clock').text_content() == cur_clock
                    assert page.locator('#files').get_attribute('href') == files_href
                    assert page.locator('#cards article img').nth(0).get_attribute('src') == img_src
                    assert page.locator('#pickRole').text_content() == '下轮设置' and '锁定' not in page.locator('#taskBar').text_content()
                    pinfo = page.locator('#pickInfo').text_content()
                    assert '555 单灯指示板' in pinfo and '25:00' in pinfo and '简单' in pinfo and '1500' not in pinfo, pinfo
                    assert page.locator('#taskLabel').text_content() == '本轮赛题' and '15:00' in page.locator('#taskMeta').text_content()
                    assert '下轮模型' in page.locator('#cards article .settings label').nth(0).text_content()
                    # Bare brief modal shows CURRENT round brief even when next task differs.
                    page.locator('#brief').click()
                    expect(page.locator('#modal pre')).to_contain_text('Indicator 工程')
                    page.locator('#modal button').click()

                    mark('simulated busy/complete & next-task preservation ok')
                    # Seed extra history rounds for led-chaser and timer-led to test filters & summary consistency.
                    extra_specs = [
                        ('20261120-090000-000001', 'led-chaser', 1, 2700, 88, 300000),
                        ('20261121-090000-000002', 'led-chaser', 1, 2700, 76, 400000),
                        ('20261122-090000-000003', 'timer-led', 1, 1500, 91, 250000),
                        ('20261123-090000-000004', 'timer-led', 1, 1500, 85, 350000),
                    ]
                    for rid, tid, tv, lim, sc, tin in extra_specs:
                        d = runs/rid
                        d.mkdir(parents=True)
                        ls = [lane_dict(mA, eA, sc, True, tid, tv, lim, tin), lane_dict(mB, eB, sc-10, False, tid, tv, lim, tin)]
                        (d/'results.json').write_text(json.dumps(ls, ensure_ascii=False), encoding='utf-8')
                    page.locator('#histRefresh').click()
                    expect(page.locator('#histTaskFilter')).to_contain_text('555 单灯指示板')
                    page.wait_for_function("document.querySelectorAll('#historyTable tbody tr').length === 5")

                    # Unfiltered stats/rounds show title, version, difficulty.
                    assert '555 单灯指示板' in page.locator('#historyTable').text_content()
                    assert '中等 L3' in page.locator('#statsTable').text_content() or '入门 L1' in page.locator('#statsTable').text_content()

                    # Verify backend fields and hand-computed filter consistency.
                    import urllib.request
                    hist_json = json.loads(urllib.request.urlopen(base_url + '/history').read().decode('utf-8'))
                    assert all('task_title' in s and 'task_difficulty' in s for s in hist_json['stats'])
                    assert all('task_title' in r and 'task_id' in r for r in hist_json['rounds'])

                    page.locator('#histTaskFilter').select_option('timer-led')
                    assert page.locator('#historyTable tbody tr').count() == 2
                    for i in range(page.locator('#historyTable tbody tr').count()):
                        cell_txt = page.locator('#historyTable tbody tr').nth(i).locator('td').nth(1).text_content()
                        assert '555 单灯指示板' in cell_txt and '简单' in cell_txt, cell_txt
                    for i in range(page.locator('#statsTable tbody tr').count()):
                        cell_txt = page.locator('#statsTable tbody tr').nth(i).locator('td').nth(0).text_content()
                        assert '555 单灯指示板' in cell_txt and '简单' in cell_txt
                    exp_in, exp_cached, exp_cost = expected_totals_text([r for r in hist_json['rounds'] if r['task_id'] == 'timer-led'])
                    tot_txt = page.locator('#histTotals').text_content()
                    assert fmt_tok(exp_in) in tot_txt and f'{exp_cost:.4f}' in tot_txt, (tot_txt, exp_in, exp_cost)
                    assert '筛选后显示 2 / 5 轮' in page.locator('#histFoot').text_content(), page.locator('#histFoot').text_content()

                    # Difficulty filter: 入门 only -> only led-indicator rows and matching summary totals.
                    page.locator('#histTaskFilter').select_option('')
                    page.locator('#histDiffFilter').select_option('入门')
                    assert page.locator('#historyTable tbody tr').count() == 1
                    assert 'LED 指示板' in page.locator('#historyTable tbody tr td').nth(1).text_content()
                    exp_in2, _, exp_cost2 = expected_totals_text([r for r in hist_json['rounds'] if r['task_difficulty'] == '入门'])
                    tot_txt2 = page.locator('#histTotals').text_content()
                    assert fmt_tok(exp_in2) in tot_txt2 and f'{exp_cost2:.4f}' in tot_txt2, (tot_txt2, exp_in2, exp_cost2)
                    page.locator('#histResetFilter').click()
                    assert page.locator('#historyTable tbody tr').count() == 5

                    mark('history filters & totals ok')
                    # Mode leaderboard: legacy (no mode field) vs standard kept in separate buckets and filterable.
                    std_rid = '20261225-170000-000001'
                    std_dir = runs/std_rid
                    std_dir.mkdir(parents=True, exist_ok=True)
                    std_ls = [lane_dict(mA, eA, 92, True, 'led-indicator'), lane_dict(mB, eB, 85, True, 'led-indicator')]
                    for l in std_ls:
                        l.update(mode='standard', tool_failures=3, truncated_evidence=1, tool_failure_kinds={'timeout': 3})
                    (std_dir/'results.json').write_text(json.dumps(std_ls, ensure_ascii=False), encoding='utf-8')
                    page.locator('#histRefresh').click()
                    page.wait_for_function("document.querySelectorAll('#historyTable tbody tr').length === 6")
                    h_modes = json.loads(urllib.request.urlopen(base_url + '/history').read().decode('utf-8'))
                    n_std = sum(1 for r in h_modes['rounds'] if r['mode'] == 'standard')
                    n_leg = sum(1 for r in h_modes['rounds'] if r['mode'] == 'legacy')
                    assert n_std == 2 and n_leg == 4 and all(s['mode'] in arena.MODE_IDS for s in h_modes['stats'])
                    page.locator('#histModeFilter').select_option('standard')
                    assert page.locator('#historyTable tbody tr').count() == n_std
                    assert '标准模式' in page.locator('#historyTable tbody tr').first.text_content()
                    assert '工具失败' in page.locator('#statsTable').text_content()
                    assert set(h_modes['boards']) == {'legacy', 'standard', 'full', 'engineer'}
                    page.locator('#histModeFilter').select_option('legacy')
                    assert page.locator('#historyTable tbody tr').count() == n_leg
                    page.locator('#histResetFilter').click()
                    assert page.locator('#historyTable tbody tr').count() == 6 and page.locator('#histModeFilter').input_value() == ''
                    mark('history mode board ok')

                    # Desktop 1440x900 with unexpanded brief: all three tasks fully visible without list clipping.
                    page.set_viewport_size({'width': 1440, 'height': 900})
                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    um = page.evaluate("""() => {
                        const l = document.querySelector('#taskList');
                        const opts = [...l.querySelectorAll('.task-opt')].map(e => e.getBoundingClientRect());
                        const lb = l.getBoundingClientRect();
                        return {n: opts.length, scrollH: l.scrollHeight, clientH: l.clientHeight,
                                lastBottom: opts[opts.length - 1].bottom, listBottom: lb.bottom};
                    }""")
                    assert um['n'] == len(tasks.REGISTRY) and um['scrollH'] <= um['clientH'] + 1 and um['lastBottom'] <= um['listBottom'] + 1, um

                    # Expand long brief: confirm remains visible in viewport and clickable.
                    page.locator('.task-opt[data-task-id="timer-led"] .task-brief-btn').click()
                    expect(page.locator('#taskBriefPre')).to_contain_text('Timer 工程')
                    assert page.locator('#taskModal').evaluate("el => el.classList.contains('brief-open')")
                    cb = page.locator('#taskConfirm').bounding_box()
                    assert cb['y'] >= 0 and cb['y'] + cb['height'] <= 900 and page.locator('#taskConfirm').is_enabled(), cb
                    page.locator('#taskConfirm').click()
                    expect(page.locator('#taskModal')).to_be_hidden()

                    # Short screen keeps bounded list scrolling when brief unexpanded.
                    page.set_viewport_size({'width': 1440, 'height': 600})
                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    mh_short = float(page.evaluate("getComputedStyle(document.querySelector('#taskList')).maxHeight").replace('px', ''))
                    assert abs(mh_short - 192) < 1, mh_short  # 32vh of 600px
                    assert page.evaluate("getComputedStyle(document.querySelector('#taskList')).overflowY") in ('auto', 'scroll')
                    page.locator('#taskClose').click()
                    expect(page.locator('#taskModal')).to_be_hidden()

                    # Mobile layout 390px: single column, no page horizontal overflow, modal fits & closes by button.
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.wait_for_timeout(200)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    b0 = page.locator('#cards article').nth(0).bounding_box()
                    b1 = page.locator('#cards article').nth(1).bounding_box()
                    assert b1['y'] > b0['y'] + 50, (b0, b1)
                    page.locator('#taskPickBtn').click()
                    expect(page.locator('#taskModal')).to_be_visible()
                    assert page.evaluate("getComputedStyle(document.querySelector('#taskList')).maxHeight") != 'none'  # phone keeps bounded scroll
                    mb = page.locator('#taskModal').bounding_box()
                    assert mb['x'] >= 0 and mb['x'] + mb['width'] <= 391, mb
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    page.locator('#taskConfirm').scroll_into_view_if_needed()
                    page.locator('#taskCancel').click()
                    expect(page.locator('#taskModal')).to_be_hidden()
                    ctx.close()
                    mark('mobile layout ok')

                    # XSS safety: hostile strings in tasks/state/history rendered as text only.
                    xss_ctx = browser.new_context(viewport={'width': 1280, 'height': 800})
                    xp = xss_ctx.new_page()
                    xp.set_default_timeout(8000)
                    payload = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
                    hostile_task = dict(id='evil-task', title=payload, summary=payload, difficulty=payload, level='L9',
                                        limit=600, parts=1, nets=1, version=1, task_version=1, score_version=1, project='Evil')
                    def json_route(route, obj):
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(obj, ensure_ascii=False))
                    real_state = json.loads(urllib.request.urlopen(base_url + '/state').read().decode('utf-8'))
                    real_state['task'] = hostile_task
                    real_hist = json.loads(urllib.request.urlopen(base_url + '/history').read().decode('utf-8'))
                    for r in real_hist['rounds']:
                        r['task_title'] = payload
                        r['task_difficulty'] = payload
                    xp.route('**/tasks', lambda r: json_route(r, [hostile_task]))
                    xp.route('**/state', lambda r: json_route(r, real_state))
                    xp.route('**/history', lambda r: json_route(r, real_hist))
                    xp.goto(base_url + '/', wait_until='domcontentloaded')
                    expect(xp.locator('#taskTitle')).to_contain_text('<img', timeout=8000)
                    xp.locator('#taskPickBtn').click()
                    expect(xp.locator('#taskList')).to_contain_text('<script>')
                    assert xp.evaluate('window.__xss || 0') == 0
                    assert xp.locator('#taskBar img, #taskList img, #taskTitle img, #historyTable img').count() == 0
                    xp.keyboard.press('Escape')
                    xss_ctx.close()
                    mark('xss safety ok')

                    # Network failure scenarios: never fall back to default task start.
                    # (a) /tasks fails (503) while /state works.
                    c1 = browser.new_context()
                    p1 = c1.new_page()
                    p1.set_default_timeout(8000)
                    p1_posts = []
                    p1.on('request', lambda r: p1_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    p1.route('**/tasks', lambda r: r.fulfill(status=503, body='题库不可用'))
                    p1.goto(base_url + '/', wait_until='domcontentloaded')
                    expect(p1.locator('#taskErrRow')).to_be_visible(timeout=8000)
                    assert '题库加载失败' in p1.locator('#taskError').text_content()
                    expect(p1.locator('#go')).to_be_disabled()
                    p1.evaluate("action('start')")
                    p1.wait_for_timeout(300)
                    assert p1_posts == [], p1_posts
                    p1.unroute('**/tasks')
                    p1.locator('#taskRetry').click()
                    expect(p1.locator('#taskErrRow')).to_be_hidden(timeout=8000)
                    expect(p1.locator('#go')).to_be_enabled()
                    c1.close()

                    # (b) /state network failure: clear connection prompt, start disabled & cannot fire.
                    c2 = browser.new_context()
                    p2 = c2.new_page()
                    p2.set_default_timeout(8000)
                    p2_posts = []
                    p2.on('request', lambda r: p2_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                    p2.route('**/state', lambda r: r.abort('failed'))
                    p2.goto(base_url + '/', wait_until='domcontentloaded')
                    expect(p2.locator('#link')).to_have_text('服务未连接', timeout=8000)
                    expect(p2.locator('#taskErrRow')).to_be_visible()
                    expect(p2.locator('#go')).to_be_disabled()
                    p2.evaluate("render(); action('start')")
                    p2.wait_for_timeout(300)
                    assert p2_posts == [] and p2.locator('#go').is_disabled()
                    c2.close()

                    # (c) /start rejected 400: inline clear error shown without alert.
                    c3 = browser.new_context()
                    p3 = c3.new_page()
                    p3.set_default_timeout(8000)
                    p3_errors = []
                    p3.on('pageerror', lambda e: p3_errors.append(str(e)))
                    p3.route('**/start', lambda r: r.fulfill(status=400, body='mock 非法赛题拒绝'))
                    p3.goto(base_url + '/', wait_until='domcontentloaded')
                    expect(p3.locator('#go')).to_be_enabled(timeout=8000)
                    p3.locator('#go').click()
                    expect(p3.locator('#taskError')).to_contain_text('开赛被拒绝', timeout=5000)
                    assert 'mock 非法赛题拒绝' in p3.locator('#taskError').text_content()
                    assert p3_errors == [], p3_errors
                    c3.close()

                    # Mode switch, repeat selector, Shift+H shortcut and dependency badges; intercept start so no match runs.
                    mc = browser.new_context(viewport={'width': 1440, 'height': 900})
                    mp = mc.new_page()
                    mp.set_default_timeout(8000)
                    mc_posts = []
                    synthetic = {'busy': False}
                    def state_route(route):
                        if not synthetic['busy']:
                            route.continue_()
                            return
                        raw = json.loads(urllib.request.urlopen(base_url + '/state').read().decode('utf-8'))
                        raw.update(busy=True, outcome=None, series={'id': '20261226-000000-000001', 'index': 2, 'total': 3},
                                   series_running=True, series_completed=1)
                        route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(raw, ensure_ascii=False))
                    mp.route('**/state', state_route)
                    def start_route(route):
                        mc_posts.append(json.loads(route.request.post_data))
                        route.fulfill(status=200, body='OK')
                    mp.route('**/start', start_route)
                    mp.route('**/stop', lambda r: r.fulfill(status=200, body='OK'))
                    mc.on('dialog', lambda d: d.accept())
                    mp.goto(base_url + '/', wait_until='domcontentloaded')
                    expect(mp.locator('#runModeSelect')).to_have_value('standard', timeout=8000)
                    expect(mp.locator('#roundsPlan')).to_have_text('将启动 1 轮')
                    mp.locator('#runModeSelect').select_option('full')
                    expect(mp.locator('#modeDepBadges')).to_be_visible()
                    dep_txt = mp.locator('#modeDepBadges').text_content()
                    assert 'FreeRouting' in dep_txt and 'ngspice' in dep_txt, dep_txt
                    mp.locator('#repeatSelect').select_option('3')
                    expect(mp.locator('#roundsPlan')).to_have_text('将启动 3 轮')
                    assert '3' in mp.locator('#go').text_content()
                    mp.locator('#go').click()
                    deadline_m = time.monotonic() + 5
                    while len(mc_posts) < 1 and time.monotonic() < deadline_m:
                        mp.wait_for_timeout(50)
                    assert len(mc_posts) == 1 and mc_posts[0]['mode'] == 'full' and mc_posts[0]['rounds'] == 3, mc_posts
                    assert mc_posts[0]['task_id'] == 'led-chaser'
                    mp.wait_for_function('!pending && !document.querySelector("#go").disabled')
                    mp.locator('#taskPickBtn').click()
                    mp.locator('.task-opt[data-task-id="open-led"] .task-use-btn').click()
                    mp.locator('#taskConfirm').click()
                    expect(mp.locator('#runModeSelect')).to_have_value('engineer')
                    enabled_modes = mp.evaluate("[...document.querySelectorAll('#runModeSelect option')].filter(o=>!o.disabled).map(o=>o.value)")
                    assert enabled_modes == ['engineer'], enabled_modes
                    mp.locator('#taskPickBtn').click()
                    mp.locator('.task-opt[data-task-id="repair-led"] .task-use-btn').click()
                    mp.locator('#taskConfirm').click()
                    expect(mp.locator('#runModeSelect')).to_have_value('standard')
                    assert len(mc_posts) == 1  # task selection never started a match
                    mp.evaluate("""() => { for (const c of document.querySelectorAll('#cards article')) { c.querySelector('.effort').selectedIndex = 0; } }""")
                    mp.evaluate("document.activeElement && document.activeElement.blur()")
                    mp.keyboard.press('Shift+H')
                    exp_max = mp.evaluate("""() => [...document.querySelectorAll('#cards article')].map(c => {
                        const m = c.querySelector('.model').value; return state.models[m].efforts.at(-1);
                    })""")
                    got_eff = mp.evaluate("[...document.querySelectorAll('#cards article .effort')].map(e => e.value)")
                    assert got_eff == exp_max, (got_eff, exp_max)
                    mp.locator('#taskPickBtn').click()
                    mp.locator('#taskSearch').focus()
                    mp.keyboard.press('Shift+H')
                    assert mp.locator('#taskSearch').input_value().lower() == 'h'
                    mp.locator('#taskCancel').click()
                    synthetic['busy'] = True
                    mp.evaluate('poll()')
                    expect(mp.locator('#go')).to_contain_text('停止对测', timeout=5000)
                    expect(mp.locator('#roundsPlan')).to_contain_text('第 2 / 3 轮')
                    synthetic['busy'] = False
                    mp.evaluate('poll()')
                    mp.wait_for_timeout(200)
                    mc.close()
                    mark('mode/rounds/shortcut UI ok')

                    mark('network/start failure protection ok')
                    assert errors == [], errors
                finally:
                    browser.close()

    finally:
        server.shutdown()

print('PASS')
print('BROWSER PASS')
