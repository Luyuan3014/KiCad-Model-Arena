"""Offline Chromium tests for /arena DRC diagnosis and version-bound PCB locating."""
import hashlib, json, sys, tempfile, threading, time, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, tasks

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


def ev_item(desc='', x=None, y=None, uuid=None, **extra):
    d = {'description': desc, **extra}
    if x is not None:
        d['pos'] = {'x': x, 'y': y}
    if uuid is not None:
        d['uuid'] = uuid
    return d


def violation(typ, severity='error', description='desc', layer='F.Cu', pos=None, items=None, **extra):
    d = {'type': typ, 'severity': severity, 'description': description, 'items': items or [], **extra}
    if layer is not None:
        d['layer'] = layer
    if pos is not None:
        d['pos'] = {'x': pos[0], 'y': pos[1]}
    return d


def make_report(violations=None, unconnected=None, parity=None, units='mm'):
    d = {'violations': violations or [], 'unconnected_items': unconnected or [], 'schematic_parity': parity or []}
    if units is not None:
        d['coordinate_units'] = units
    return d


def make_lane(idx, drc=None, *, opened=0, parity=0, warns=0, busy=False, audit='complete'):
    model, effort = (mA, eA) if idx == 0 else (mB, eB)
    detail = [dict(group=g, name=f'{g}评分', got=mx, max=mx, ok=True, note='合成评分')
              for g, mx in GROUP_MAX]
    return dict(model=model, effort=effort, status='原理图设计' if busy else '已交卷',
                score=None if busy else (80 + idx*5), passed=None if busy else not drc,
                calls=10 + idx, events=['20:00  pcb_save'], seconds=120 + idx*20,
                sch=1700000000000, pcb=1700000000000, parts=20, nets=17, footprints=20,
                erc=0, drc=drc, open=opened, parity=parity, warns=warns,
                audit_status=audit, score_version=1, task_version=1, task_id='led-chaser',
                limit=2700, mode='standard', tool_failures=0, truncated_evidence=0,
                usage=dict(input_tokens=20000, output_tokens=5000), score_detail=[] if busy else detail)


def write_png(folder, side, kind, w=320, h=240):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (w, h), (244, 244, 239)).save(review/(kind+'.png'), 'PNG')


def write_meta(folder, side, kind, *, version=2, w=320, h=240, k=2.0, ox=10.0, oy=10.0):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    raw = (review/(kind+'.png')).read_bytes()
    meta = dict(v=version, kind=kind, w=w, h=h, k=k, ox=ox, oy=oy, focus=[0, 0, w, h],
                crop=[0, 0, w, h], layers=['sch'] if kind == 'sch' else ['F.Cu', 'B.Cu', 'F.Silkscreen', 'Edge.Cuts'])
    if kind == 'pcb':
        meta['board'] = [100, 80, 160, 118]
    if version == 2:
        meta['png_sha256'] = hashlib.sha256(raw).hexdigest()
        meta['png_bytes'] = len(raw)
        if kind == 'pcb':
            meta['board_sha256'] = hashlib.sha256((folder/side/'Chase.kicad_pcb').read_bytes()).hexdigest()
    (review/(kind+'.view.json')).write_text(json.dumps(meta), encoding='utf-8')
    return meta


def write_drc(folder, side, payload):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    raw = payload.encode('utf-8') if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    (review/'drc.json').write_bytes(raw)


def write_binding(folder, side):
    review = folder/(side+'-review')
    meta_pcb = arena._load_preview_views(review).get('pcb')
    drc_path = review/'drc.json'
    if not meta_pcb or not drc_path.is_file():
        return
    board = folder/side/'Chase.kicad_pcb'
    binding = dict(v=1, run=folder.name, side=side, project='Chase', kind='pcb', preview_v=2,
                   png_sha256=meta_pcb['png_sha256'],
                   board_sha256=hashlib.sha256(board.read_bytes()).hexdigest(),
                   drc_sha256=hashlib.sha256(drc_path.read_bytes()).hexdigest(), ok=True, reason='')
    (review/'drc.binding.json').write_text(json.dumps(binding), encoding='utf-8')
    arena._write_preview_final(review, {'pcb': {'ok': True, 'token': meta_pcb['png_sha256']}})


def setup_round(runs, rid, a_report, b_report, *, a_lane=None, b_lane=None, sidecars_a=True, bind=True):
    folder = runs/rid
    folder.mkdir()
    for side in 'AB':
        (folder/side).mkdir(parents=True)
        (folder/side/'Chase.kicad_pcb').write_text('(kicad_pcb (version 1))\n', encoding='utf-8')
        for kind in ('sch', 'pcb'):
            write_png(folder, side, kind)
            if side == 'A' or sidecars_a:
                write_meta(folder, side, kind)
    if a_report is not None:
        write_drc(folder, 'A', a_report)
    if b_report is not None:
        write_drc(folder, 'B', b_report)
    if bind:
        for side in 'AB':
            write_binding(folder, side)
    lanes = [a_lane or make_lane(0, 4 if a_report else 0), b_lane or make_lane(1, 2 if b_report else 0)]
    (folder/'results.json').write_text(json.dumps(lanes, ensure_ascii=False), encoding='utf-8')
    t = tasks.get_task('led-chaser')
    (folder/'task.json').write_text(json.dumps({'task': tasks.public_task(t), 'brief': '合成题面', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    return folder, lanes


class SlowHandler(arena.Handler):
    def do_GET(self):
        path = urlsplit(self.path).path
        delay = getattr(self.server, 'delays', {}).get(path, 0)
        if delay:
            time.sleep(delay)
        return super().do_GET()


a_ui = make_report(
    violations=[
        violation('tracks_crossing', 'error', 'First crossing', 'F.Cu', (108.73, 97.4),
                  [ev_item('线 A', 101.5, 97.4, 'u-a'), ev_item('线 B', 108.73, 111.0, 'u-b')]),
        violation('tracks_crossing', 'error', 'Second crossing', 'B.Cu', (115, 100),
                  [ev_item('线 C', 115, 100, 'u-c'), ev_item('线 D', 115, 108, 'u-d')]),
        violation('unknown_drc_rule', 'error', 'Unknown rule keeps text', 'F.Cu', (122, 102), []),
        violation('silk_overlap', 'warning', 'Silk warning', 'F.SilkS', (105, 95), []),
        violation(PAYLOAD, 'error', PAYLOAD, PAYLOAD, (112, 98), [ev_item(PAYLOAD, 1, 2, PAYLOAD)]),
    ],
    unconnected=[{'type': 'unconnected', 'description': 'Net open', 'layer': 'F.Cu',
                  'pos': {'x': 120, 'y': 95}, 'items': [ev_item('Net A', 120, 95, 'u-open')]}],
    parity=[{'type': 'missing_footprint', 'description': 'Footprint missing', 'layer': 'F.Cu',
             'pos': {'x': 110, 'y': 90}, 'items': [ev_item('U1', 110, 90, 'u-parity')]}],
)
b_ui = make_report([
    violation('clearance', 'error', 'B clearance 0', 'F.Cu', (110, 90), []),
    violation('clearance', 'error', 'B clearance 1', 'F.Cu', (111, 91), []),
])
run2_a = make_report([violation('run2_only_type', 'error', 'RUN2 UNIQUE REPORT', 'F.Cu', (108, 96), [])])
old_a = make_report([violation('clearance', 'error', 'LEGACY EVIDENCE ONLY', 'F.Cu', (108, 96), [])])

with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), SlowHandler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    server.delays = {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()
        ui_id = '20261227-130000-000001'
        live_id = '20261227-130000-000002'
        run2_id = '20261227-130000-000003'
        old_id = '20261227-130000-000004'
        race_id = '20261227-130000-000006'
        ui_folder, ui_lanes = setup_round(runs, ui_id, a_ui, b_ui)
        live_a = make_lane(0, 4, audit='complete')
        live_b = make_lane(1, None, busy=True, audit='pending')
        live_folder, _ = setup_round(runs, live_id, a_ui, None, a_lane=live_a, b_lane=live_b)
        run2_folder, run2_lanes = setup_round(runs, run2_id, run2_a, None, bind=True)
        old_folder, _ = setup_round(runs, old_id, old_a, None, sidecars_a=False, bind=False)
        write_meta(old_folder, 'A', 'pcb', version=1)
        old_lanes = [make_lane(0, 1), make_lane(1, 0)]
        race_report = make_report([violation('tracks_crossing', 'error', 'BIND RACE EVIDENCE', 'F.Cu', (108.73, 97.4), [])])
        race_folder, race_lanes = setup_round(runs, race_id, race_report, None, bind=False)
        results_before = {str(p.relative_to(runs)): p.read_bytes() for p in runs.rglob('results.json')}

        from playwright.sync_api import sync_playwright, expect
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', run_dir=ui_folder,
                            lanes=ui_lanes, busy=False, round_ctx=None), \
                patch.object(judge, 'audit', side_effect=AssertionError('UI must never run live DRC/audit')):
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    base_url = 'http://' + server.address
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 960})
                    ctx.add_init_script('window.__xss = 0;')
                    page = ctx.new_page()
                    page.set_default_timeout(8000)
                    errors, requests = [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('request', lambda r: requests.append((r.method, r.url)))

                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    a_btn = page.locator('button.round-drc-btn[data-side="A"]')
                    b_btn = page.locator('button.round-drc-btn[data-side="B"]')
                    expect(a_btn).to_be_visible()
                    expect(a_btn).to_contain_text('4')
                    assert not any(url.endswith('/drc') for _, url in requests)
                    a_btn.focus()
                    page.keyboard.press('Enter')
                    expect(page.locator('#roundDrcPanel')).to_be_visible()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(7)
                    assert any(url.endswith(f'/rounds/{ui_id}/A/drc') for _, url in requests)
                    assert not any(url.endswith(f'/rounds/{ui_id}/B/drc') for _, url in requests)

                    page.locator('#drcCategoryFilters button[data-category="warning"]').click()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(1)
                    page.locator('#drcCategoryFilters button[data-category="unconnected"]').click()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(1)
                    page.locator('#drcCategoryFilters button[data-category="parity"]').click()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(1)
                    page.locator('#drcCategoryFilters button[data-category="all"]').click()
                    page.locator('#drcTypeFilter').select_option('t:tracks_crossing')
                    expect(page.locator('#drcItems .drc-item')).to_have_count(2)
                    page.locator('#drcTypeFilter').select_option('')
                    page.locator('#drcCategoryFilters button[data-category="all"]').click()
                    xss_item = page.locator('#drcItems .drc-item').filter(has_text='img src=x').first
                    summary = xss_item.locator('details.drc-evidence summary')
                    summary.focus()
                    page.keyboard.press('Enter')
                    expect(xss_item.locator('.drc-raw')).to_contain_text('onerror')
                    assert page.locator('#roundDrcPanel img[src="x"], #roundDrcPanel script').count() == 0
                    assert page.evaluate('window.__xss || 0') == 0
                    summary.focus()
                    page.evaluate('poll()')
                    expect(summary).to_be_focused()
                    assert xss_item.locator('details.drc-evidence').evaluate('el => el.open') is True
                    xss_item.locator('.drc-locate-btn').click()
                    expect(page.locator('#cards article').nth(0).locator('.drc-selected-pin')).to_be_visible()
                    assert page.locator('.drc-stage-context img[src="x"], .drc-stage-context script').count() == 0
                    assert page.evaluate('window.__xss || 0') == 0

                    first_item = page.locator('.drc-item[data-item-id="violations:0"]')
                    first_item.locator('.drc-locate-btn').click()
                    pin = page.locator('#cards article').nth(0).locator('.drc-selected-svg .drc-selected-pin')
                    expect(pin).to_be_visible()
                    expect(page.locator('#mode button[data-k="pcb"]')).to_have_attribute('aria-pressed', 'true')
                    tr = pin.get_attribute('transform') or ''
                    vals = [float(v) for v in __import__('re').findall(r'-?\d+(?:\.\d+)?', tr)]
                    assert len(vals) == 2 and abs(vals[0] - 227.46) < 0.05 and abs(vals[1] - 204.8) < 0.05, tr
                    assert abs(vals[0] - (101.5*2 + 10)) > 10
                    vb = page.locator('#cards article').nth(0).locator('.view').bounding_box()
                    pb = pin.bounding_box()
                    assert abs((pb['x'] + pb['width']/2) - (vb['x'] + vb['width']/2)) <= 5, (pb, vb)
                    assert abs((pb['y'] + pb['height']/2) - (vb['y'] + vb['height']/2)) <= 5, (pb, vb)
                    ctx_box = page.locator('#cards article').nth(0).locator('.drc-stage-context')
                    expect(ctx_box).to_be_visible()
                    expect(ctx_box).to_contain_text('F.Cu')
                    expect(ctx_box).to_contain_text('图例')
                    expect(page.locator('.drc-item[data-item-id="violations:0"]')).to_have_attribute('data-active', 'true')

                    page.locator('#drcStepNav button[data-drc-step="1"]').click()
                    expect(page.locator('.drc-item[data-item-id="violations:1"]')).to_have_attribute('data-active', 'true')
                    page.locator('#cards article').nth(0).locator('.drc-stage-context button[data-drc-step="-1"]').click()
                    expect(page.locator('.drc-item[data-item-id="violations:0"]')).to_have_attribute('data-active', 'true')
                    page.locator('#drcStepNav button[data-drc-reset]').click()
                    page.locator('#drcStepNav button[data-drc-return]').click()
                    expect(first_item.locator('.drc-locate-btn')).to_be_focused()
                    page.keyboard.press('Escape')
                    expect(page.locator('#roundDrcPanel')).to_be_hidden()
                    expect(a_btn).to_be_focused()

                    a_btn.click()
                    expect(page.locator('#roundDrcPanel')).to_be_visible()
                    first_item.locator('.drc-locate-btn').click()
                    expect(pin).to_be_visible()
                    page.keyboard.press('Alt+r')
                    expect(first_item.locator('.drc-locate-btn')).to_be_focused()

                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.locator('#roundDrcPanel').evaluate('el => el.scrollIntoView()')
                    page.wait_for_timeout(100)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#roundDrcPanel', '#drcToolbar', '#drcStepNav', '.drc-item'):
                        box = page.locator(sel).first.bounding_box()
                        assert box and box['x'] >= -1 and box['x'] + box['width'] <= 391, (sel, box)
                    page.locator('.drc-item[data-item-id="violations:1"] .drc-locate-btn').click()
                    expect(pin).to_be_visible()
                    cb = ctx_box.bounding_box()
                    assert cb and cb['x'] >= -1 and cb['x'] + cb['width'] <= 391, cb
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    page.set_viewport_size({'width': 1440, 'height': 960})

                    server.delays[f'/rounds/{ui_id}/A/drc'] = 0.5
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.evaluate('window.__xss = 0')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    page.locator('button.round-drc-btn[data-side="B"]').click()
                    expect(page.locator('#drcItems')).to_contain_text('B clearance 0')
                    page.wait_for_timeout(650)
                    expect(page.locator('#drcItems')).to_contain_text('B clearance 0')
                    assert 'First crossing' not in page.locator('#drcItems').text_content()
                    server.delays.clear()

                    arena.run_dir, arena.lanes, arena.busy = ui_folder, ui_lanes, False
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    server.delays['/A/pcb.png'] = 0.6
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    page.locator('.drc-item[data-item-id="violations:0"] .drc-locate-btn').click()
                    page.locator('button.round-drc-btn[data-side="B"]').click()
                    page.locator('.drc-item[data-item-id="violations:0"] .drc-locate-btn').click()
                    expect(page.locator('#cards article').nth(1).locator('.drc-selected-pin')).to_be_visible()
                    page.wait_for_timeout(700)
                    expect(page.locator('#cards article').nth(0).locator('.drc-selected-pin')).to_have_count(0)
                    expect(page.locator('#cards article').nth(1).locator('.drc-selected-pin')).to_have_count(1)
                    server.delays.clear()

                    arena.run_dir, arena.lanes, arena.busy = ui_folder, ui_lanes, False
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    server.delays[f'/rounds/{ui_id}/A/drc'] = 0.5
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    arena.run_dir, arena.lanes, arena.busy = run2_folder, run2_lanes, False
                    page.evaluate('poll()')
                    expect(page.locator('#roundDrcPanel')).to_contain_text('RUN2 UNIQUE REPORT')
                    assert 'First crossing' not in page.locator('#drcItems').text_content()
                    assert page.locator('.drc-selected-svg .drc-selected-pin').count() == 0
                    server.delays.clear()

                    arena.run_dir, arena.lanes, arena.busy = ui_folder, ui_lanes, False
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    page.locator('.drc-item[data-item-id="violations:0"] .drc-locate-btn').click()
                    expect(page.locator('.drc-selected-pin')).to_have_count(1)
                    changed_report = json.loads(json.dumps(a_ui))
                    changed_report['violations'][0]['description'] = 'REPLACED REPORT TEXT'
                    write_drc(ui_folder, 'A', changed_report)
                    page.evaluate('poll()')
                    expect(page.locator('#roundDrcPanel')).to_contain_text('REPLACED REPORT TEXT')
                    expect(page.locator('#drcItems .drc-locate-btn:not([disabled])')).to_have_count(0)
                    assert page.locator('.drc-selected-svg .drc-selected-pin').count() == 0

                    write_drc(ui_folder, 'A', a_ui)
                    write_binding(ui_folder, 'A')
                    arena.run_dir, arena.lanes, arena.busy = old_folder, old_lanes, False
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('#drcItems')).to_contain_text('LEGACY EVIDENCE ONLY')
                    expect(page.locator('#drcItems .drc-locate-btn:disabled')).to_have_count(1)
                    assert page.locator('.drc-selected-svg .drc-selected-pin').count() == 0

                    arena.run_dir, arena.lanes, arena.busy = race_folder, race_lanes, False
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('#drcItems')).to_contain_text('BIND RACE EVIDENCE')
                    expect(page.locator('#drcItems .drc-locate-btn:disabled')).to_have_count(1)
                    race_drc = race_folder/'A-review'/'drc.json'
                    race_bytes, race_mtime = race_drc.read_bytes(), race_drc.stat().st_mtime_ns
                    st_before = json.loads(urllib.request.urlopen(base_url + '/state').read().decode('utf-8'))
                    assert st_before['lanes'][0]['drc_binding'] == {'available': False, 'sig': None}, st_before['lanes'][0].get('drc_binding')
                    meta_pcb = arena._load_preview_views(race_folder/'A-review')['pcb']
                    binding_only = dict(v=1, run=race_id, side='A', project='Chase', kind='pcb', preview_v=2,
                                        png_sha256=meta_pcb['png_sha256'],
                                        board_sha256=hashlib.sha256((race_folder/'A'/'Chase.kicad_pcb').read_bytes()).hexdigest(),
                                        drc_sha256=hashlib.sha256(race_bytes).hexdigest(), ok=True, reason='')
                    (race_folder/'A-review'/'drc.binding.json').write_text(json.dumps(binding_only), encoding='utf-8')
                    assert race_drc.read_bytes() == race_bytes and race_drc.stat().st_mtime_ns == race_mtime
                    st_after = json.loads(urllib.request.urlopen(base_url + '/state').read().decode('utf-8'))
                    assert st_after['lanes'][0]['drc_report']['sig'] == st_before['lanes'][0]['drc_report']['sig']
                    assert st_after['lanes'][0]['drc_binding']['sig']
                    page.evaluate('poll()')
                    expect(page.locator('#drcItems .drc-locate-btn:not([disabled])')).to_have_count(1)
                    page.locator('#drcItems .drc-locate-btn').click()
                    expect(page.locator('#cards article').nth(0).locator('.drc-selected-pin')).to_be_visible()
                    (race_folder/'A-review'/'drc.binding.json').unlink()
                    page.evaluate('poll()')
                    expect(page.locator('.drc-selected-pin')).to_have_count(0)
                    expect(page.locator('#drcItems .drc-locate-btn:disabled')).to_have_count(1)
                    expect(page.locator('#drcItems')).to_contain_text('BIND RACE EVIDENCE')
                    arena.run_dir, arena.lanes, arena.busy = live_folder, [live_a, live_b], True
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    expect(page.locator('body')).to_have_attribute('data-phase', 'live')
                    la_btn = page.locator('button.round-drc-btn[data-side="A"]')
                    lb_btn = page.locator('button.round-drc-btn[data-side="B"]')
                    expect(la_btn).to_be_visible()
                    expect(lb_btn).to_be_visible()
                    la_btn.click()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(7)
                    page.locator('.drc-item[data-item-id="violations:0"] .drc-locate-btn').click()
                    expect(page.locator('#cards article').nth(0).locator('.drc-selected-pin')).to_be_visible()
                    lb_btn.click()
                    expect(page.locator('#roundDrcPanel')).to_contain_text('尚无复核报告')
                    assert '报告不可用' not in page.locator('#drcItems').text_content()
                    assert '真正零问题' not in page.locator('#drcItems').text_content()
                    write_drc(live_folder, 'B', b_ui)
                    write_binding(live_folder, 'B')
                    live_b.update(status='已交卷', audit_status='complete', drc=2)
                    page.evaluate('poll()')
                    expect(page.locator('#drcItems')).to_contain_text('B clearance 0')
                    assert not any(m != 'GET' for m, _ in requests), requests
                    ctx.close()

                    # Real kicad-cli publish path: locate in /arena, then tamper PNG to invalidate transform/locate.
                    if arena.CLI and Path(arena.CLI).is_file():
                        real_id = '20261227-130000-000007'
                        real_folder = runs/real_id
                        (real_folder/'A').mkdir(parents=True)
                        (real_folder/'B').mkdir(parents=True)
                        (real_folder/'A'/'Chase.kicad_pcb').write_bytes((ROOT/'task'/'Starter'/'Chase.kicad_pcb').read_bytes())
                        (real_folder/'A'/'Chase.kicad_pro').write_bytes((ROOT/'task'/'Starter'/'Chase.kicad_pro').read_bytes())
                        board_text = (real_folder/'A'/'Chase.kicad_pcb').read_text(encoding='utf-8').rstrip()[:-1]
                        board_text += '\n  (gr_rect (start 100 80) (end 160 118) (stroke (width 0.2) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "00000000-0000-0000-0000-0000000000aa"))\n)\n'
                        (real_folder/'A'/'Chase.kicad_pcb').write_text(board_text, encoding='utf-8')
                        (real_folder/'B'/'Chase.kicad_pcb').write_bytes((real_folder/'A'/'Chase.kicad_pcb').read_bytes())
                        assert judge.preview(arena.CLI, real_folder/'A', real_folder/'A-review', 'pcb', project='Chase') is True
                        real_report = make_report([violation('tracks_crossing', 'error', 'Real published cross', 'F.Cu', (108.73, 97.4), [])])
                        write_drc(real_folder, 'A', real_report)
                        write_binding(real_folder, 'A')
                        real_lane_a = make_lane(0, 1)
                        real_lane_a['sch'], real_lane_a['pcb'] = 0, int(time.time()*1000)
                        real_lanes = [real_lane_a, make_lane(1, 0)]
                        (real_folder/'results.json').write_text(json.dumps(real_lanes), encoding='utf-8')
                        t = tasks.get_task('led-chaser')
                        (real_folder/'task.json').write_text(json.dumps({'task': tasks.public_task(t), 'brief': 'real', 'mode': 'standard'}), encoding='utf-8')
                        arena.run_dir, arena.lanes, arena.busy = real_folder, real_lanes, False
                        rctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                        rp = rctx.new_page()
                        rp_errors = []
                        rp.on('pageerror', lambda e: rp_errors.append(str(e)))
                        rp.goto(base_url + '/arena', wait_until='domcontentloaded')
                        rp.locator('button.round-drc-btn[data-side="A"]').click()
                        rp.locator('.drc-locate-btn').click()
                        rpin = rp.locator('#cards article').nth(0).locator('.drc-selected-pin')
                        expect(rpin).to_be_visible()
                        meta_real = json.loads((real_folder/'A-review'/'pcb.view.json').read_text('utf-8'))
                        ex, ey = 108.73*meta_real['k']+meta_real['ox'], 97.4*meta_real['k']+meta_real['oy']
                        rtr = rpin.get_attribute('transform') or ''
                        rvals = [float(v) for v in __import__('re').findall(r'-?\d+(?:\.\d+)?', rtr)]
                        assert len(rvals) == 2 and abs(rvals[0]-ex) < 0.1 and abs(rvals[1]-ey) < 0.1, (rvals, ex, ey)
                        expect(rp.locator('#cards article').nth(0).locator('img')).to_have_attribute('src', __import__('re').compile(r'pv=' + meta_real['png_sha256']))
                        Image.new('RGB', (meta_real['w'], meta_real['h']), (10, 20, 30)).save(real_folder/'A-review'/'pcb.png')
                        rp.evaluate('poll()')
                        expect(rp.locator('.drc-selected-pin')).to_have_count(0)
                        expect(rp.locator('#drcItems .drc-locate-btn:not([disabled])')).to_have_count(0)
                        expect(rp.locator('#drcItems')).to_contain_text('Real published cross')
                        assert not rp_errors, rp_errors
                        rctx.close()
                    else:
                        print('SKIP real kicad-cli arena publish check (CLI not found)')

                    # Report preview_token mismatch disables locating even with valid evidence.
                    tctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    tp = tctx.new_page()
                    token_body = urllib.request.urlopen(base_url + f'/rounds/{run2_id}/A/drc').read().decode('utf-8')
                    token_json = json.loads(token_body)
                    token_json['preview_token'] = '0'*64
                    tp.route(f'**/rounds/{run2_id}/A/drc', lambda route: route.fulfill(
                        status=200, content_type='application/json', body=json.dumps(token_json)))
                    arena.run_dir, arena.lanes, arena.busy = run2_folder, run2_lanes, False
                    tp.goto(base_url + '/arena', wait_until='domcontentloaded')
                    tp.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(tp.locator('#drcItems')).to_contain_text('RUN2 UNIQUE REPORT')
                    expect(tp.locator('#drcItems .drc-locate-btn:disabled')).to_have_count(1)
                    tctx.close()
                    assert not errors, errors
                finally:
                    browser.close()
        for rel, data in results_before.items():
            assert (runs/rel).read_bytes() == data, rel
        assert not (old_folder/'A-review'/'drc.binding.json').exists()
    finally:
        server.shutdown()

print('ARENA DRC UI PASS')
