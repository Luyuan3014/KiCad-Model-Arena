"""Offline backend + Chromium checks for read-only historical round review."""
import hashlib, io, json, re, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks

def make_png(w=320, h=240):
    buf = io.BytesIO()
    Image.new('RGB', (w, h), (244, 244, 239)).save(buf, 'PNG')
    return buf.getvalue()

PNG_320 = make_png()
PV_TOKEN = hashlib.sha256(PNG_320).hexdigest()
GROUP_MAX = list(arena.GROUP_MAX.items())
MODELS = list(arena.OPTIONS)
mA = MODELS[0]
mB = MODELS[1] if len(MODELS) > 1 else mA
eA = arena.OPTIONS[mA]['default']
eB = arena.OPTIONS[mB]['default']
if mA == mB and eA == eB:
    levels = arena.OPTIONS[mA]['efforts']
    eB = levels[1] if levels[0] == eA else levels[0]
PAYLOAD = '</script><img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'


def lane(model, effort, score, passed, tid, mode, limit, seconds, calls, tin, *,
         status='已交卷', audit='complete', note='离线测试'):
    gvals = [20, 8, 12, 12, 12, 12] if model == mA else [18, 7, 10, 11, 11, 11]
    detail = [dict(group=g, name=f'{g}评分', got=gvals[i], max=mx, ok=gvals[i] >= mx, note=note)
              for i, (g, mx) in enumerate(GROUP_MAX)]
    return dict(
        model=model, effort=effort, status=status, score=score, passed=passed, calls=calls,
        events=['pcb_save', 'erc_check'], seconds=seconds, sch=1700000000000, pcb=1700000000000,
        parts=20, nets=17, footprints=20, erc=0, drc=0 if passed else 2,
        open=0 if passed else 1, parity=0, warns=0, audit_status=audit,
        score_version=2, task_version=1, task_id=tid, limit=limit, mode=mode,
        tool_failures=1 if mode == 'standard' else 0, truncated_evidence=0,
        usage=dict(input_tokens=tin, cached_input_tokens=tin//2, output_tokens=tin//4,
                   reasoning_output_tokens=tin//10),
        score_detail=detail, message=note,
    )


def write_snapshot(folder, tid, mode, brief='冻结题面', series=None, task_overrides=None):
    task = tasks.public_task(tasks.get_task(tid))
    if task_overrides:
        task.update(task_overrides)
    doc = dict(task=task, brief=brief, mode=mode)
    if series:
        doc['series'] = series
    (folder/'task.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')


def write_png(folder, side, kind):
    review = folder/(side+'-review')
    review.mkdir(exist_ok=True)
    (review/(kind+'.png')).write_bytes(PNG_320)


def write_view(folder, side, kind, focus=None):
    review = folder/(side+'-review')
    review.mkdir(exist_ok=True)
    meta = dict(v=2, kind=kind, w=320, h=240, k=2.0, ox=10, oy=10,
                png_sha256=hashlib.sha256(PNG_320).hexdigest(), png_bytes=len(PNG_320),
                crop=[0, 0, 320, 240], layers=['sch'] if kind == 'sch' else ['F.Cu'],
                board=None if kind == 'sch' else [10, 10, 150, 110],
                focus=focus or [0, 0, 320, 240])
    (review/(kind+'.view.json')).write_text(json.dumps(meta), encoding='utf-8')


def http_request(server_address, path):
    conn = HTTPConnection(server_address, timeout=10)
    conn.request('GET', path)
    res = conn.getresponse()
    body = res.read()
    status, kind = res.status, res.getheader('Content-Type')
    conn.close()
    return status, kind, body


def extract_round_data(html):
    m = re.search(r'<script id="roundData" type="application/json">(.*?)</script>', html, re.S)
    assert m, 'roundData script missing'
    return json.loads(m.group(1))


def file_snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns,
                                       hashlib.sha256(p.read_bytes()).hexdigest())
            for p in sorted(root.rglob('*')) if p.is_file()}


def fmt_tok(n):
    return ('%.2fM' % (n/1e6)) if n >= 1e6 else (('%.1fk' % (n/1e3)) if n >= 1e4 else f'{n:,}')


old_id = '20261218-100000-000000'
older_id = '20261220-100000-000001'
middle_id = '20261221-100000-000002'
newer_id = '20261222-100000-000003'
hostile_id = '20261223-100000-000005'
missing_id = '20261224-100000-000006'
corrupt_id = '20261225-100000-000007'
badsnap_id = '20261226-100000-000008'
tail_id = '20261227-100000-000009'

with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()

        # Old round: no task snapshot, no effort/mode/task_id/audit_status, no view transforms.
        old = runs/old_id
        old.mkdir()
        old_a = lane(mA, eA, 80, True, 'led-chaser', 'legacy', 2700, 310, 24, 100000, audit=None, note='旧轮 A')
        old_b = lane(mB, eB, 70, False, 'led-chaser', 'legacy', 2700, 360, 29, 120000, audit=None, note='旧轮 B')
        for s in (old_a, old_b):
            for k in ('effort', 'mode', 'task_id', 'task_version', 'score_version', 'limit', 'audit_status'):
                s.pop(k, None)
            s.pop('score_detail')
        (old/'results.json').write_text(json.dumps([old_a, old_b], ensure_ascii=False), encoding='utf-8')
        write_png(old, 'A', 'sch')
        write_png(old, 'A', 'pcb')

        # Modern rounds with snapshots, transforms, a missing image and a corrupt sidecar.
        older = runs/older_id
        older.mkdir()
        older_lanes = [
            lane(mA, eA, 94, True, 'led-chaser', 'standard', 2700, 520, 41, 120000),
            lane(mB, eB, 82, True, 'led-chaser', 'standard', 2700, 610, 48, 150000),
        ]
        (older/'results.json').write_text(json.dumps(older_lanes, ensure_ascii=False), encoding='utf-8')
        write_snapshot(older, 'led-chaser', 'standard', '标准模式冻结题面',
                       {'id': older_id, 'index': 1, 'total': 2})
        for side in 'AB':
            write_png(older, side, 'sch')
            write_png(older, side, 'pcb')
        write_view(older, 'A', 'sch')
        write_view(older, 'A', 'pcb', [20, 15, 200, 160])
        write_view(older, 'B', 'sch')
        (older/'B-review'/'pcb.view.json').write_text('{broken', encoding='utf-8')

        middle = runs/middle_id
        middle.mkdir()
        middle_lanes = [
            lane(mA, eA, 88, True, 'timer-led', 'full', 1500, 700, 55, 140000),
            lane(mB, eB, 91, True, 'timer-led', 'full', 1500, 650, 60, 160000),
        ]
        (middle/'results.json').write_text(json.dumps(middle_lanes, ensure_ascii=False), encoding='utf-8')
        write_snapshot(middle, 'timer-led', 'full', '增强模式冻结题面',
                       {'id': older_id, 'index': 2, 'total': 2})
        write_png(middle, 'A', 'sch')
        write_png(middle, 'A', 'pcb')
        write_png(middle, 'B', 'sch')
        write_view(middle, 'A', 'sch')
        write_view(middle, 'A', 'pcb', [10, 10, 180, 140])
        write_view(middle, 'B', 'sch')

        newer = runs/newer_id
        newer.mkdir()
        newer_lanes = [
            lane(mA, eA, 74, False, 'led-indicator', 'legacy', 900, 400, 20, 80000),
            lane(mB, eB, 86, True, 'led-indicator', 'legacy', 900, 380, 22, 90000),
        ]
        (newer/'results.json').write_text(json.dumps(newer_lanes, ensure_ascii=False), encoding='utf-8')
        write_snapshot(newer, 'led-indicator', 'legacy', '传统模式冻结题面')
        write_png(newer, 'A', 'sch')
        write_png(newer, 'A', 'pcb')

        hostile = runs/hostile_id
        hostile.mkdir()
        hostile_lanes = [
            lane(PAYLOAD, PAYLOAD, 60, False, 'led-chaser', 'standard', 2700, 100, 3, 10000, note=PAYLOAD),
            lane(mB, eB, 90, True, 'led-chaser', 'standard', 2700, 120, 4, 12000, status=PAYLOAD, note=PAYLOAD),
        ]
        (hostile/'results.json').write_text(json.dumps(hostile_lanes, ensure_ascii=False), encoding='utf-8')
        write_snapshot(hostile, 'led-chaser', 'standard', PAYLOAD,
                       task_overrides={'title': PAYLOAD, 'summary': PAYLOAD, 'difficulty': PAYLOAD})

        missing = runs/missing_id
        missing.mkdir()
        write_snapshot(missing, 'led-chaser', 'standard')

        corrupt = runs/corrupt_id
        corrupt.mkdir()
        write_snapshot(corrupt, 'led-chaser', 'standard')
        (corrupt/'results.json').write_text('{not json', encoding='utf-8')

        badsnap = runs/badsnap_id
        badsnap.mkdir()
        (badsnap/'results.json').write_text(json.dumps(newer_lanes, ensure_ascii=False), encoding='utf-8')
        (badsnap/'task.json').write_text('{not json', encoding='utf-8')

        tail = runs/tail_id
        tail.mkdir()
        tail_lanes = [
            lane(mA, eA, 93, True, 'led-chaser', 'standard', 2700, 480, 38, 110000),
            lane(mB, eB, 81, True, 'led-chaser', 'standard', 2700, 500, 44, 130000),
        ]
        (tail/'results.json').write_text(json.dumps(tail_lanes, ensure_ascii=False), encoding='utf-8')
        write_snapshot(tail, 'led-chaser', 'standard', '最新有效轮冻结题面')
        write_png(tail, 'A', 'sch')
        write_png(tail, 'A', 'pcb')

        before_files = file_snapshot(runs)
        pricing_path = tmp/'pricing.json'
        live_folder = newer
        live_lanes = newer_lanes
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=pricing_path, run_dir=live_folder,
                            lanes=live_lanes, busy=True, round_ctx={'dir': live_folder, 'brief': 'LIVE-MATCH'}):
            # Backend contract: target round data comes from disk and ignores live match globals.
            code, kind, body = http_request(server.address, f'/rounds/{older_id}')
            assert code == 200 and kind.startswith('text/html'), (code, kind)
            html = body.decode('utf-8')
            data = extract_round_data(html)
            assert data['run'] == older_id
            assert data['task']['title'] == tasks.get_task('led-chaser')['title']
            assert data['mode']['id'] == 'standard' and data['mode']['label'] == '标准模式'
            assert data['series'] == {'id': older_id, 'index': 1, 'total': 2}
            assert data['neighbors'] == {'older': old_id, 'newer': middle_id}
            assert data['snapshot'] is True and data['legacy'] is False
            assert data['brief'] == '标准模式冻结题面'
            assert len(data['lanes']) == 2 and len(data['lanes'][0]['score_detail']) == 6
            assert data['lanes'][0]['model'] == mA and data['lanes'][0]['effort'] == eA
            assert data['lanes'][0]['previews']['pcb']['available'] is True
            assert data['lanes'][0]['previews']['pcb']['meta']['focus'] == [20, 15, 200, 160]
            assert data['lanes'][0]['previews']['pcb']['meta']['v'] == 2
            pcb_token = data['lanes'][0]['previews']['pcb']['meta']['png_sha256']
            assert data['lanes'][1]['previews']['pcb']['available'] is True
            assert data['lanes'][1]['previews']['pcb']['meta'] is None
            assert data['models'][mA]['name'] == arena.OPTIONS[mA]['name']
            expected_views = [arena.history_lane(older, side, s, {'currency': '¥', 'models': {}})
                              for side, s in zip('AB', older_lanes)]
            assert data['outcome'] == arena.round_outcome(expected_views)
            for got, exp in zip(data['lanes'], expected_views):
                for key in ('model', 'effort', 'status', 'score', 'passed', 'audit_status', 'seconds',
                            'calls', 'tokens', 'groups', 'tool_failures', 'truncated_evidence'):
                    assert got[key] == exp[key], (key, got[key], exp[key])

            # Adjacent rounds and missing-image metadata stay isolated per round.
            code, _, body = http_request(server.address, f'/rounds/{middle_id}')
            middle_data = extract_round_data(body.decode('utf-8'))
            assert code == 200 and middle_data['outcome']['winner'] == 'B'
            assert middle_data['neighbors'] == {'older': older_id, 'newer': newer_id}
            assert middle_data['lanes'][1]['previews']['pcb'] == {'available': False, 'meta': None}
            code, _, body = http_request(server.address, f'/rounds/{newer_id}')
            newer_data = extract_round_data(body.decode('utf-8'))
            assert code == 200 and newer_data['outcome']['winner'] == 'B'
            assert newer_data['task']['id'] == 'led-indicator'
            assert newer_data['lanes'][0]['score'] != older_lanes[0]['score']

            # Neighbor search only parses outward until the first openable round on each side.
            orig_read = arena._read_round_results
            seen = []
            def counted_read(folder):
                seen.append(Path(folder).name)
                return orig_read(folder)
            with patch.object(arena, '_read_round_results', side_effect=counted_read):
                code, _, _ = http_request(server.address, f'/rounds/{older_id}')
            assert code == 200 and len(seen) == 3 and seen.count(older_id) == 1, seen

            # Old round without snapshot/transforms still renders data and falls back to legacy fields.
            code, _, body = http_request(server.address, f'/rounds/{old_id}')
            old_data = extract_round_data(body.decode('utf-8'))
            assert code == 200
            assert old_data['snapshot'] is False and old_data['brief'] is None and old_data['legacy'] is True
            assert old_data['mode']['id'] == 'legacy' and old_data['lanes'][0]['effort'] == 'high'
            assert old_data['lanes'][0]['audit_status'] == 'archive' and old_data['lanes'][0]['archive_only'] is True
            assert old_data['lanes'][0]['score_counted'] is False
            assert old_data['lanes'][0]['previews']['sch'] == {'available': True, 'meta': None}
            assert old_data['lanes'][1]['previews']['sch']['available'] is False
            assert old_data['neighbors'] == {'older': None, 'newer': older_id}
            assert old_data['lanes'][0]['score_detail'] == []
            assert old_data['lanes'][0]['groups'] == {g: [None, mx] for g, mx in GROUP_MAX}
            assert old_data['lanes'][1]['groups'] == {g: [None, mx] for g, mx in GROUP_MAX}
            raw_old = [arena.history_lane(old, side, s, {'currency': '¥', 'models': {}})
                       for side, s in zip('AB', json.loads((old/'results.json').read_text('utf-8')))]
            assert all(g[0] is None for g in raw_old[0]['groups'].values())
            assert old_data['outcome']['winner'] is None and old_data['outcome']['reason'] == 'unscored' and not old_data['outcome']['counted']

            # Hostile strings are JSON-escaped in the page source, not executable markup.
            code, _, body = http_request(server.address, f'/rounds/{hostile_id}')
            hostile_html = body.decode('utf-8')
            assert code == 200
            assert PAYLOAD not in hostile_html and '<img src=x' not in hostile_html
            hostile_data = extract_round_data(hostile_html)
            assert hostile_data['task']['title'] == PAYLOAD
            assert hostile_data['neighbors'] == {'older': newer_id, 'newer': tail_id}
            assert all(hostile_data['neighbors'][k] not in (missing_id, corrupt_id, badsnap_id)
                       for k in ('older', 'newer'))

            # Missing/corrupt files and invalid run/path combinations fail explicitly.
            for path, expected_status, needle in [
                ('/rounds/not-a-run', 404, '轮次编号或路径无效'),
                ('/rounds/%2e%2e%2fsecret', 404, '轮次编号或路径无效'),
                (f'/rounds/{missing_id}', 404, '轮次结果缺失'),
                (f'/rounds/{corrupt_id}', 422, '轮次结果损坏'),
                (f'/rounds/{badsnap_id}', 422, '题目快照损坏'),
            ]:
                code, kind, body = http_request(server.address, path)
                text = body.decode('utf-8')
                assert code == expected_status and kind.startswith('text/html'), (path, code, kind)
                assert needle in text and '返回排行榜' in text, (path, text[:200])

            # Restricted preview route serves only exact round/side/kind files.
            code, kind, body = http_request(server.address, f'/rounds/{older_id}/previews/A/pcb.png')
            assert code == 200 and kind == 'image/png' and body == PNG_320
            code, kind, body = http_request(server.address, f'/rounds/{older_id}/previews/A/pcb.png?pv={pcb_token}')
            assert code == 200 and kind == 'image/png' and body == PNG_320
            png_path = older/'A-review'/'pcb.png'
            reads = []
            original_read = Path.read_bytes
            def flaky_read(self):
                if Path(self) == png_path:
                    reads.append(1)
                    return PNG_320 if len(reads) == 1 else b'changed-after-validation'
                return original_read(self)
            with patch.object(Path, 'read_bytes', flaky_read):
                code, kind, body = http_request(server.address, f'/rounds/{older_id}/previews/A/pcb.png?pv={pcb_token}')
            assert code == 200 and kind == 'image/png' and body == PNG_320 and len(reads) == 1, (code, len(reads), body[:20])
            for bad_token in ('0' * 64, pcb_token[:-1]):
                code, _, _ = http_request(server.address, f'/rounds/{older_id}/previews/A/pcb.png?pv={bad_token}')
                assert code == 409, (bad_token, code)
            code, _, _ = http_request(server.address, f'/rounds/{older_id}/previews/B/pcb.png?pv={pcb_token}')
            assert code == 409
            for bad_path in (
                f'/rounds/{middle_id}/previews/B/pcb.png',
                f'/rounds/{older_id}/previews/A/sch.txt',
                f'/rounds/{older_id}/previews/C/sch.png',
                f'/rounds/{older_id}/previews/A/..%2FB/pcb.png',
                f'/rounds/{missing_id}/previews/A/sch.png',
            ):
                code, _, _ = http_request(server.address, bad_path)
                assert code == 404, (bad_path, code)

            base_url = 'http://' + server.address
            from playwright.sync_api import sync_playwright, expect

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 1000})
                    ctx.add_init_script("""
                    (() => {
                      const origSet = window.setInterval.bind(window);
                      window.__intervals = 0;
                      window.setInterval = (...args) => { window.__intervals += 1; return origSet(...args); };
                      window.__xss = 0;
                    })();
                    """)
                    page = ctx.new_page()
                    page.set_default_timeout(10000)
                    requests, errors, posts = [], [], []
                    def track_request(r):
                        requests.append((r.method, r.url))
                        if r.method != 'GET':
                            posts.append(r.url)
                    page.on('request', track_request)
                    page.on('pageerror', lambda e: errors.append(str(e)))

                    page.goto(base_url + f'/rounds/{older_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundTitle')).to_have_text(tasks.get_task('led-chaser')['title'])
                    expect(page.locator('#roundMeta')).to_contain_text('标准模式')
                    expect(page.locator('#roundMeta')).to_contain_text('第 1 / 2 轮')
                    expect(page.locator('#roundVerdictText')).to_have_text('A 组胜')
                    expect(page.locator('#compareFormalVerdict')).to_have_text('正式判定：A 组胜')
                    expect(page.locator('#compareDataBadge')).to_have_text('数据完整')
                    expect(page.locator('#compareScopeNote')).to_contain_text('磁盘结果')
                    assert page.locator('#compareGroupsTable tbody tr').count() == 6
                    assert page.locator('#compareMetricsTable tbody tr').count() == 6
                    a_lane = page.locator('.round-lane[data-side="A"]')
                    expect(a_lane).to_contain_text(arena.OPTIONS[mA]['name'])
                    expect(a_lane).to_contain_text(eA)
                    expect(a_lane).to_contain_text('08:40')
                    expect(a_lane).to_contain_text('41')
                    expect(a_lane).to_contain_text(fmt_tok(150000))
                    assert page.locator('.round-score-card[data-side="A"] tbody tr').count() == 6
                    expect(page.locator('#roundBrief')).to_have_text('标准模式冻结题面')
                    assert page.locator('#roundPrev').get_attribute('href') == f'/rounds/{old_id}'
                    assert page.locator('#roundNext').get_attribute('href') == f'/rounds/{middle_id}'
                    assert page.locator('#roundLeaderboard').get_attribute('href') == '/leaderboard'
                    assert page.locator('#roundFiles').get_attribute('href') == f'/files/{older_id}/'

                    # Direct refresh keeps the route and data.
                    page.reload(wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page).to_have_url(base_url + f'/rounds/{older_id}')
                    expect(page.locator('#roundVerdictText')).to_have_text('A 组胜')

                    # Next/previous navigation swaps the whole round without live-state leakage.
                    page.locator('#roundNext').click()
                    expect(page).to_have_url(base_url + f'/rounds/{middle_id}')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundTitle')).to_have_text(tasks.get_task('timer-led')['title'])
                    expect(page.locator('#roundMeta')).to_contain_text('增强模式')
                    expect(page.locator('#roundVerdictText')).to_have_text('B 组胜')
                    expect(page.locator('.round-lane[data-side="A"]')).to_contain_text('88')
                    page.locator('#roundPrev').click()
                    expect(page).to_have_url(base_url + f'/rounds/{older_id}')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundVerdictText')).to_have_text('A 组胜')

                    # Schematic/PCB switch, transform focus toggle, zoom, wheel and drag.
                    a_viewer = page.locator('.round-viewer[data-side="A"]')
                    b_viewer = page.locator('.round-viewer[data-side="B"]')
                    expect(a_viewer.locator('img.round-preview-img')).to_have_attribute(
                        'src', f'/rounds/{older_id}/previews/A/sch.png?pv={PV_TOKEN}')
                    page.locator('#roundViewSwitch button[data-kind="pcb"]').click()
                    expect(a_viewer.locator('img.round-preview-img')).to_have_attribute(
                        'src', f'/rounds/{older_id}/previews/A/pcb.png?pv={PV_TOKEN}')
                    expect(b_viewer.locator('img.round-preview-img')).to_have_attribute(
                        'src', f'/rounds/{older_id}/previews/B/pcb.png')
                    expect(a_viewer.locator('button[data-act="focus"]')).to_be_visible()
                    expect(b_viewer.locator('button[data-act="focus"]')).to_be_hidden()
                    width_before = a_viewer.locator('.round-world').evaluate('el => parseFloat(el.style.width)')
                    a_viewer.locator('button[data-act="focus"]').click()
                    expect(a_viewer.locator('button[data-act="focus"]')).to_have_text('聚焦板框')
                    width_after = a_viewer.locator('.round-world').evaluate('el => parseFloat(el.style.width)')
                    assert width_after < width_before, (width_before, width_after)
                    a_viewer.locator('button[data-act="in"]').click()
                    expect(a_viewer.locator('.round-zoom-val')).to_have_text('125%')
                    viewport = a_viewer.locator('.round-viewport')
                    viewport.hover()
                    page.mouse.wheel(0, -180)
                    zoom_after_wheel = int(a_viewer.locator('.round-zoom-val').text_content().rstrip('%'))
                    assert zoom_after_wheel > 125, zoom_after_wheel
                    left_before = a_viewer.locator('.round-world').evaluate('el => el.style.left')
                    box = viewport.bounding_box()
                    page.mouse.move(box['x'] + box['width']/2, box['y'] + box['height']/2)
                    page.mouse.down()
                    page.mouse.move(box['x'] + box['width']/2 + 30, box['y'] + box['height']/2 + 20)
                    page.mouse.up()
                    left_after = a_viewer.locator('.round-world').evaluate('el => el.style.left')
                    assert left_after != left_before, (left_before, left_after)
                    a_viewer.locator('button[data-act="fit"]').click()
                    expect(a_viewer.locator('.round-zoom-val')).to_have_text('100%')

                    # Missing image in the next round becomes a friendly placeholder.
                    page.goto(base_url + f'/rounds/{middle_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('#roundViewSwitch button[data-kind="pcb"]').click()
                    expect(page.locator('.round-viewer[data-side="A"] img.round-preview-img')).to_be_visible()
                    expect(page.locator('.round-viewer[data-side="B"] .round-placeholder')).to_be_visible()
                    expect(page.locator('.round-viewer[data-side="B"] .round-placeholder')).to_contain_text('暂无PCB预览')
                    assert not any(url.endswith(f'/rounds/{middle_id}/previews/B/pcb.png') for _, url in requests)

                    # Old round: no snapshot, no transforms, still shows image and zooms; missing side is explicit.
                    page.goto(base_url + f'/rounds/{old_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundMeta')).to_contain_text('历史档案（不计分）')
                    expect(page.locator('#roundBriefSection')).to_be_hidden()
                    expect(page.locator('#compareDataBadge')).to_have_text('数据不完整')
                    expect(page.locator('#compareMaxGroup')).to_have_text('暂无成对分项数据')
                    old_group_row = page.locator('#compareGroupsTable tbody tr').first
                    assert old_group_row.locator('td').nth(1).text_content() == '—'
                    assert old_group_row.locator('td').nth(2).text_content() == '—'
                    assert old_group_row.locator('td').nth(3).text_content() == '—'
                    assert '0 / 34' not in page.locator('#compareGroupsTable').text_content()
                    expect(page.locator('#roundScoreDetail')).to_contain_text('未保存逐项评分明细')
                    assert page.locator('#roundScoreDetail .round-score-table').count() == 0
                    old_a = page.locator('.round-viewer[data-side="A"]')
                    expect(old_a.locator('img.round-preview-img')).to_be_visible()
                    expect(old_a.locator('button[data-act="focus"]')).to_be_hidden()
                    expect(page.locator('.round-viewer[data-side="B"] .round-placeholder')).to_contain_text('暂无原理图预览')
                    old_a.locator('button[data-act="in"]').click()
                    expect(old_a.locator('.round-zoom-val')).to_have_text('125%')
                    page.locator('#roundViewSwitch button[data-kind="pcb"]').click()
                    expect(old_a.locator('img.round-preview-img')).to_have_attribute(
                        'src', f'/rounds/{old_id}/previews/A/pcb.png')
                    expect(page.locator('.round-viewer[data-side="B"] .round-placeholder')).to_contain_text('暂无PCB预览')

                    # No /state, no polling and no mutating requests on round pages.
                    assert posts == [], posts
                    assert all(method == 'GET' for method, _ in requests), requests
                    assert not any(any(part in url for part in ('/state', '/history', '/tasks', '/pricing'))
                                   for _, url in requests), requests
                    assert page.evaluate('window.__intervals') == 0
                    assert errors == [], errors

                    # 390px mobile: no page overflow, cards/controls/compare/score detail fit.
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.goto(base_url + f'/rounds/{older_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#roundTitle', '#roundNav', '.round-lane[data-side="A"]',
                                '.round-viewer[data-side="A"]', '#reviewCompare', '#roundScoreDetail'):
                        b = page.locator(sel).bounding_box()
                        assert b and b['x'] >= -1 and b['x'] + b['width'] <= 391, (sel, b)
                    wrap = page.locator('#compareGroupsTable').locator('xpath=..').evaluate(
                        "el => { const s=getComputedStyle(el); return {sw:el.scrollWidth,cw:el.clientWidth,ox:s.overflowX}; }")
                    assert wrap['ox'] in ('auto', 'scroll') and wrap['sw'] >= wrap['cw'], wrap
                    assert page.locator('#roundViewSwitch button[data-kind="pcb"]').is_visible()
                    page.locator('#roundViewSwitch button[data-kind="pcb"]').click()
                    expect(page.locator('.round-viewer[data-side="A"] img.round-preview-img')).to_be_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

                    # Hostile task/model/status/note/brief strings stay text only.
                    xctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    xp = xctx.new_page()
                    xerrors = []
                    xp.on('pageerror', lambda e: xerrors.append(str(e)))
                    xp.goto(base_url + f'/rounds/{hostile_id}', wait_until='domcontentloaded')
                    expect(xp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(xp.locator('#roundTitle')).to_contain_text('<img src=x')
                    expect(xp.locator('#roundBrief')).to_contain_text('<script>window.__xss=2</script>')
                    assert xp.locator('#roundTitle img, #roundLanes img[src="x"], #roundScoreDetail img[src="x"], '
                                      '#reviewCompare img[src="x"], #roundTitle script, #roundLanes script, '
                                      '#roundScoreDetail script, #reviewCompare script').count() == 0
                    assert xp.evaluate('window.__xss || 0') == 0 and xerrors == [], (xerrors,)
                    xp.locator('#roundViewSwitch button[data-kind="pcb"]').click()
                    assert xp.evaluate('window.__xss || 0') == 0 and xerrors == []
                    raw = xp.content()
                    assert '<img src=x' not in raw and '</script><img' not in raw
                    xctx.close()

                    # Corrupt/missing rounds render explicit error pages with a working way back.
                    resp = page.goto(base_url + f'/rounds/{corrupt_id}', wait_until='domcontentloaded')
                    assert resp.status == 422
                    expect(page.locator('#roundError')).to_contain_text('轮次结果损坏')
                    expect(page.locator('#roundErrorBack')).to_have_attribute('href', '/leaderboard')
                    resp = page.goto(base_url + f'/rounds/{missing_id}', wait_until='domcontentloaded')
                    assert resp.status == 404
                    expect(page.locator('#roundError')).to_contain_text('轮次结果缺失')
                    ctx.close()
                finally:
                    browser.close()

            # The round route and browser never mutate any round file or create a report.
            assert file_snapshot(runs) == before_files
            assert not (older/'自动评审.md').exists() and not (old/'自动评审.md').exists()
    finally:
        server.shutdown()

print('ROUND REVIEW PASS')
