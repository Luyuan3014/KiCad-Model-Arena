"""Offline Chromium checks for UI-P0/P1 visual layout, focus mode and pin overlays."""
import hashlib, json, sys, tempfile, threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks
from PIL import Image, ImageDraw


def write_png(path, w, h, bg, rect=None):
    im = Image.new('RGB', (w, h), bg)
    if rect:
        d = ImageDraw.Draw(im)
        d.rectangle(rect, outline=(40, 90, 200), width=4)
    im.save(path)


def make_lane(idx, t):
    det = [
        dict(group='电路功能', name='电源网络', got=20, max=20, note='正确'),
        dict(group='电路功能', name='信号网络', got=4, max=10, note='缺少 3 条连接'),
        dict(group='元件与封装', name='位号与值', got=10, max=10, note='一致'),
        dict(group='原理图可读性', name='分区布局', got=12, max=15, note='两处标签靠近'),
        dict(group='PCB 布局', name='板框定位', got=11, max=15, note='位置偏差'),
        dict(group='PCB 布线', name='布线', got=15, max=15, note='已布通'),
        dict(group='工程验证', name='ERC', got=15, max=15, note='通过'),
    ]
    groups = {'电路功能': [24, 30], '元件与封装': [10, 10], '原理图可读性': [12, 15],
              'PCB 布局': [11, 15], 'PCB 布线': [15, 15], '工程验证': [15, 15]}
    return dict(model='global:model-' + ('a' if idx == 0 else 'b'), effort='high', status='已交卷', calls=120 + idx,
                events=['21:03  pcb_save', '21:02  pcb_get_board_summary'], seconds=900 + idx * 60,
                sch=1700000000000, pcb=1700000000000, parts=20, nets=17, footprints=20,
                erc=1 if idx == 0 else 0, drc=3 if idx == 0 else 2, open=1 if idx == 0 else 0, parity=0, warns=2,
                score=87 + idx * 3, raw_score=87 + idx * 3, score_detail=det, passed=False, audit_status='complete',
                message='自动项完成。\n\n**完成情况**\n- 已保存 <script>window.__xss=1</script> 文件',
                usage=dict(input_tokens=2000000, cached_input_tokens=1800000, output_tokens=40000),
                task_id=t['id'], task_version=1, score_version=2, limit=t['limit'], groups=groups)


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    tmp = Path(tmp)
    runs = tmp/'runs'
    run_id = '20261226-120000-000001'
    folder = runs/run_id
    (folder/'A-review').mkdir(parents=True)
    (folder/'B-review').mkdir(parents=True)
    (folder/'A').mkdir()
    (folder/'B').mkdir()
    write_png(folder/'A-review'/'pcb.png', 1200, 840, (250, 250, 248), (100, 90, 700, 510))
    write_png(folder/'A-review'/'sch.png', 1200, 840, (244, 244, 239), (120, 100, 900, 620))
    write_png(folder/'B-review'/'pcb.png', 1200, 840, (250, 250, 248), (80, 80, 900, 700))
    write_png(folder/'B-review'/'sch.png', 1200, 840, (244, 244, 239))
    for side in 'AB':
        (folder/side/'Chase.kicad_pcb').write_text('(kicad_pcb (version 1))\n', encoding='utf-8')
        for kind in 'sch', 'pcb':
            png = (folder/f'{side}-review'/(kind+'.png')).read_bytes()
            meta = dict(v=2, kind=kind, w=1200, h=840, k=6.0 if kind == 'pcb' else 5.0, ox=-50 if kind == 'pcb' else 0, oy=-30 if kind == 'pcb' else 0,
                        crop=[0, 0, 200, 140], focus=[100, 90, 600, 420] if kind == 'pcb' else [0, 0, 1200, 840],
                        board=[100, 80, 160, 118] if kind == 'pcb' else None, layers=['sch'] if kind == 'sch' else ['F.Cu'],
                        png_sha256=hashlib.sha256(png).hexdigest(), png_bytes=len(png))
            if kind == 'pcb':
                meta['board_sha256'] = hashlib.sha256((folder/f'{side}/Chase.kicad_pcb').read_bytes()).hexdigest()
            (folder/f'{side}-review'/f'{kind}.view.json').write_text(json.dumps(meta), encoding='utf-8')
    (folder/'A-review'/'drc.json').write_text(json.dumps({
        'coordinate_units': 'mm',
        'violations': [
            {'severity': 'error', 'type': 'tracks_crossing', 'description': 'Tracks crossing', 'layer': 'F.Cu', 'pos': {'x': 110, 'y': 90}, 'items': [{'description': '走线 [+5V]'}]},
            {'severity': 'error', 'type': 'clearance', 'description': 'Clearance violation', 'layer': 'B.Cu', 'pos': {'x': 130, 'y': 100}, 'items': []},
            {'severity': 'warning', 'type': 'silk', 'description': 'Silk warning (should not pin)', 'pos': {'x': 100, 'y': 100}},
            {'severity': 'error', 'type': 'outside', 'description': 'Outside preview', 'pos': {'x': 500, 'y': 500}},
        ],
        'unconnected_items': [{'pos': {'x': 120, 'y': 95}, 'items': [{'description': 'Net A'}, {'description': 'Net B'}]}],
        'schematic_parity': [],
    }), encoding='utf-8')
    (folder/'A-review'/'erc.json').write_text(json.dumps({'sheets': [{'violations': [
        {'severity': 'error', 'type': 'pin_not_connected', 'description': 'Pin not connected', 'pos': {'x': 80, 'y': 60}},
        {'severity': 'warning', 'type': 'power', 'description': 'Power warning', 'pos': {'x': 90, 'y': 60}},
    ]}]}), encoding='utf-8')
    (folder/'B-review'/'drc.json').write_text(json.dumps({'coordinate_units': 'mm', 'violations': [
        {'severity': 'error', 'type': 'tracks_crossing', 'description': 'B cross', 'layer': 'F.Cu', 'pos': {'x': 112, 'y': 92}, 'items': []},
    ], 'unconnected_items': [], 'schematic_parity': []}), encoding='utf-8')
    for side in 'AB':
        review = folder/f'{side}-review'
        meta_pcb = json.loads((review/'pcb.view.json').read_text('utf-8'))
        binding = dict(v=1, run=run_id, side=side, project='Chase', kind='pcb', preview_v=2,
                       png_sha256=meta_pcb['png_sha256'], board_sha256=meta_pcb['board_sha256'],
                       drc_sha256=hashlib.sha256((review/'drc.json').read_bytes()).hexdigest(), ok=True, reason='')
        (review/'drc.binding.json').write_text(json.dumps(binding), encoding='utf-8')
    (folder/'B-review'/'erc.json').write_text(json.dumps({'sheets': []}), encoding='utf-8')

    t = arena.DEFAULT_TASK
    saved = [make_lane(0, t), make_lane(1, t)]
    (folder/'results.json').write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
    (folder/'task.json').write_text(json.dumps({'task': tasks.public_task(t), 'brief': '测试题面内容'}, ensure_ascii=False), encoding='utf-8')

    with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', run_dir=folder, lanes=saved, busy=False, round_ctx=None):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = 'http://' + server.address
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                page = ctx.new_page()
                page.set_default_timeout(8000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.goto(base_url + '/arena', wait_until='domcontentloaded')
                expect(page.locator('#clock')).to_have_text('29:00')
                assert page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(11, 15, 20)'
                assert page.locator('body').get_attribute('data-phase') == 'review'
                expect(page.locator('#phaseBadge')).to_have_text('赛后复盘')
                expect(page.locator('#clockWrap')).to_be_hidden()
                expect(page.locator('#setupPanel')).to_be_hidden()
                expect(page.locator('#nextConfig')).to_be_visible()
                expect(page.locator('#verdictGates')).to_contain_text('未过硬门槛')
                assert page.locator('#verdictGates .gate-tag.no').count() == 2
                expect(page.locator('#cards article .scorebar').nth(0)).to_be_visible()
                assert float(page.locator('#cards article .view').nth(0).bounding_box()['height']) >= 390
                score_box = page.locator('#cards article .scorebar').nth(0).bounding_box()
                fold_box = page.locator('#cards article .settings-fold').nth(0).bounding_box()
                assert fold_box['y'] >= score_box['y'] + score_box['height'] - 1, (score_box, fold_box)
                assert page.locator('#historyPanel, #statsTable, #historyTable').count() == 0
                expect(page.locator('#leaderboardLink')).to_be_visible()
                expect(page.locator('#reviewCompare')).to_be_visible()
                assert page.locator('#compareGroupsTable tbody tr').count() == 6
                assert page.locator('#compareMetricsTable tbody tr').count() == 6
                expect(page.locator('#compareFormalVerdict')).to_contain_text('不计正式胜负')
                expect(page.locator('#verdictBar')).to_be_visible()
                assert page.locator('#verdictTitle').text_content() == '未分胜负'
                assert '双方均未过硬门槛' in page.locator('#verdictSub').text_content()
                c0 = page.locator('#cards article .score-num strong').nth(0)
                assert c0.evaluate('el => getComputedStyle(el).color') == 'rgb(231, 234, 239)'
                assert page.locator('#cards article .seg').count() == 12

                page.wait_for_function("document.querySelectorAll('#cards article')[0].querySelectorAll('.pins-svg .pin').length === 1")
                page.locator('#mode button[data-k="pcb"]').click()
                page.wait_for_function("document.querySelectorAll('#cards article')[0].querySelectorAll('.pins-svg .pin').length === 3")
                world = page.locator('#cards article').nth(0).locator('.stage-world')
                w_focus = float(world.bounding_box()['width'])
                page.locator('#focusBtn').click()
                expect(page.locator('#focusBtn span')).to_have_text('完整画布')
                w_full = float(world.bounding_box()['width'])
                assert w_focus > w_full * 1.5, (w_focus, w_full)  # Focus zooms the full canvas so board fills stage

                pin = page.locator('#cards article').nth(0).locator('.pins-svg .pin').nth(0)
                pb = pin.bounding_box()
                world_b = world.bounding_box()
                exp_x = world_b['x'] + (610 / 1200) * world_b['width']
                exp_y = world_b['y'] + (510 / 840) * world_b['height']
                got_x = pb['x'] + pb['width'] / 2
                got_y = pb['y'] + pb['height'] / 2
                assert abs(got_x - exp_x) < 2.0 and abs(got_y - exp_y) < 2.0, (got_x, got_y, exp_x, exp_y)

                page.locator('#focusBtn').click()
                expect(page.locator('#focusBtn span')).to_have_text('板框聚焦')
                page.locator('#cards article').nth(0).locator('.pins-svg .pin').nth(1).click()
                pop = page.locator('#cards article').nth(0).locator('.issue-pop')
                expect(pop).to_be_visible()
                assert '2 / 3' in pop.locator('.issue-pop-head').text_content()
                assert 'Clearance violation' in pop.text_content()
                assert '另有 1 处超出当前预览范围' in pop.text_content()
                z_before = page.locator('#cards article').nth(0).locator('.zoom-val').text_content()
                pop.locator('button[data-act="locate"]').click()
                z_after = page.locator('#cards article').nth(0).locator('.zoom-val').text_content()
                assert z_before != z_after
                page.keyboard.press('Escape')
                expect(pop).to_be_hidden()
                page.locator('#cards article').nth(0).locator('.issue-btn').click()
                expect(pop).to_be_visible()
                assert '1 / 3' in pop.locator('.issue-pop-head').text_content()
                pop.locator('button[data-act="next"]').click()
                assert '2 / 3' in pop.locator('.issue-pop-head').text_content()

                log = page.locator('#cards article').nth(0).locator('.log')
                assert log.evaluate('el => el.open') is False
                msg = log.locator('.msg')
                assert '**' not in msg.text_content() and '完成情况' in msg.text_content()
                assert log.locator('.msg script').count() == 0
                assert log.locator('.msg strong').first.text_content() == '完成情况'
                assert page.evaluate('window.__xss || 0') == 0
                log.locator('summary').click()
                assert log.evaluate('el => el.open') is True

                page.locator('#cards article .score-btn').nth(0).click()
                expect(page.locator('#scoreModal')).to_be_visible()
                assert page.locator('#scoreModal .score-group').count() == 6
                assert page.locator('#scoreModal .miss-row').count() == 3
                page.keyboard.press('Escape')
                expect(page.locator('#scoreModal')).to_be_hidden()
                # Fullscreen zoom modal: wheel zooms image under cursor, page behind never scrolls.
                page.evaluate('window.scrollTo(0, 90)')
                scroll_before = page.evaluate('window.scrollY')
                assert scroll_before > 0
                page.evaluate('openZoom(0)')
                expect(page.locator('#zoom')).to_be_visible()
                assert page.evaluate("getComputedStyle(document.documentElement).overflow") == 'hidden'
                zstage = page.locator('#zoomStage')
                sb = zstage.bounding_box()
                cx, cy = sb['x'] + sb['width'] / 2, sb['y'] + sb['height'] / 2
                page.mouse.move(cx, cy)
                def mscale():
                    return page.locator('#zoomImg').evaluate("el => new DOMMatrix(getComputedStyle(el).transform).a")
                s0 = mscale()
                for _ in range(3):
                    page.mouse.wheel(0, -300)
                page.wait_for_timeout(80)
                s1 = mscale()
                assert s1 > s0 * 1.3, (s0, s1)
                assert page.evaluate('window.scrollY') == scroll_before, 'background scrolled during wheel zoom'
                assert page.locator('#zoomPct').text_content() != '100%'
                page.mouse.down()
                page.mouse.move(cx + 60, cy + 30, steps=4)
                page.mouse.up()
                assert page.evaluate('window.scrollY') == scroll_before
                page.locator('#zoomStage').dblclick(position={'x': 40, 'y': 40})
                assert page.locator('#zoomPct').text_content() == '100%'
                page.locator('#zoomIn').click()
                assert page.locator('#zoomPct').text_content() != '100%'
                page.keyboard.press('Escape')
                expect(page.locator('#zoom')).to_be_hidden()
                assert page.evaluate("getComputedStyle(document.documentElement).overflow") != 'hidden'
                assert page.evaluate('window.scrollY') == scroll_before
                page.evaluate('window.scrollTo(0, 0)')

                page.locator('#taskPickBtn').click()
                expect(page.locator('#taskModal')).to_be_visible()
                assert page.locator('#taskList .task-opt').count() == len(tasks.REGISTRY)
                assert page.locator('#taskList .task-thumb svg').count() == len(tasks.REGISTRY)
                assert page.locator('[data-task-id="open-led"] .task-thumb svg').inner_html() != page.locator('[data-task-id="repair-led"] .task-thumb svg').inner_html()
                assert page.locator('#taskList img').count() == 0
                page.locator('.task-opt[data-task-id="timer-led"]').click()
                assert page.locator('.task-opt.sel').get_attribute('data-task-id') == 'timer-led'
                assert '555 单灯指示板' in page.locator('#taskDetailHero').text_content()
                page.locator('.task-opt[data-task-id="timer-led"] .task-brief-btn').click()
                expect(page.locator('#taskBriefPre')).to_contain_text('Timer')
                page.locator('#taskConfirm').click()
                expect(page.locator('#taskModal')).to_be_hidden()
                # Next-task choice does not overwrite the currently displayed round.
                expect(page.locator('#taskTitle')).to_have_text('五灯流水板')
                assert '555 单灯指示板' in page.locator('#pickInfo').text_content()

                page.set_viewport_size({'width': 390, 'height': 844})
                page.wait_for_timeout(200)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                cb = page.locator('#cards article').nth(0).bounding_box()
                mb = page.locator('#cards article .metrics').nth(0).bounding_box()
                assert mb['x'] >= cb['x'] - 1 and mb['x'] + mb['width'] <= cb['x'] + cb['width'] + 1, (cb, mb)
                expect(page.locator('#nextConfig')).to_be_visible()
                expect(page.locator('#nextConfig #go')).to_be_visible()
                ctx.close()

                c2 = browser.new_context(viewport={'width': 1280, 'height': 900})
                p2 = c2.new_page()
                def strip_views(route):
                    import urllib.request
                    data = json.loads(urllib.request.urlopen(base_url + '/state').read().decode('utf-8'))
                    for lane in data['lanes']:
                        lane.pop('previews', None)
                    route.fulfill(status=200, content_type='application/json', body=json.dumps(data))
                p2.route('**/state', strip_views)
                p2.goto(base_url + '/arena', wait_until='domcontentloaded')
                p2.locator('#mode button[data-k="pcb"]').click()
                p2.wait_for_timeout(600)
                assert p2.locator('.pins-svg .pin').count() == 0
                p2.locator('#cards article').nth(0).locator('.issue-btn').click()
                expect(p2.locator('#cards article').nth(0).locator('.issue-pop')).to_contain_text('不会猜测标点')
                c2.close()
                assert errors == [], errors
            finally:
                browser.close()
                server.shutdown()
print('PASS')
