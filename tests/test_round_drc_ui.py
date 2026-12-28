"""Offline Chromium tests for round-page DRC diagnosis and PCB locating."""
import hashlib, io, json, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks

GROUP_MAX = list(arena.GROUP_MAX.items())
MODELS = list(arena.OPTIONS)
mA = MODELS[0]
mB = MODELS[1] if len(MODELS) > 1 else mA
eA = arena.OPTIONS[mA]['default']
eB = arena.OPTIONS[mB]['default']
if mA == mB and eA == eB:
    levels = arena.OPTIONS[mA]['efforts']
    eB = levels[1] if levels[0] == eA else levels[0]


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


def make_lane(idx, drc, *, opened=0, parity=0, warns=0, legacy=False):
    model, effort = (mA, eA) if idx == 0 else (mB, eB)
    detail = [dict(group=g, name=f'{g}评分', got=mx, max=mx, ok=True, note='合成评分')
              for g, mx in GROUP_MAX]
    d = dict(model=model, effort=effort, status='已交卷', score=80 + idx*5, passed=not drc,
             calls=12 + idx, events=[], seconds=180 + idx*30, sch=1700000000000, pcb=1700000000000,
             parts=20, nets=17, footprints=20, erc=0, drc=drc, open=opened, parity=parity, warns=warns,
             audit_status='complete', score_version=2, task_version=1, task_id='led-chaser',
             limit=2700, mode='standard', tool_failures=0, truncated_evidence=0,
             usage=dict(input_tokens=20000 + idx*5000, cached_input_tokens=10000,
                        output_tokens=5000, reasoning_output_tokens=1000),
             score_detail=detail)
    if legacy:
        for key in ('effort', 'mode', 'task_id', 'task_version', 'score_version', 'limit', 'audit_status'):
            d.pop(key, None)
    return d


def write_snapshot(folder, tid='led-chaser', mode='standard'):
    doc = dict(task=tasks.public_task(tasks.get_task(tid)), brief='合成题面', mode=mode)
    (folder/'task.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')


def write_png(folder, side, kind, w=320, h=240):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (w, h), (244, 244, 239)).save(review/(kind+'.png'), 'PNG')


def write_meta(folder, side, kind, *, w=320, h=240, k=2.0, ox=10.0, oy=10.0, focus=None):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    raw = (review/(kind+'.png')).read_bytes()
    meta = dict(v=2, kind=kind, w=w, h=h, k=k, ox=ox, oy=oy, focus=focus or [0, 0, w, h],
                png_sha256=hashlib.sha256(raw).hexdigest(), png_bytes=len(raw),
                crop=[0, 0, w, h], layers=['sch'] if kind == 'sch' else ['F.Cu'])
    if kind == 'pcb':
        board = folder/side/'Chase.kicad_pcb'
        meta['board_sha256'] = hashlib.sha256(board.read_bytes()).hexdigest()
        meta['board'] = [100, 80, 160, 118]
    (review/(kind+'.view.json')).write_text(json.dumps(meta), encoding='utf-8')


def write_drc(folder, side, payload):
    review = folder/(side+'-review')
    review.mkdir(parents=True, exist_ok=True)
    path = review/'drc.json'
    if isinstance(payload, str):
        path.write_text(payload, encoding='utf-8')
    else:
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')


def setup_round(runs, rid, a_report, b_report, *, a_drc=1, b_drc=0, a_open=0, a_parity=0,
                legacy=False, task_json=True, images_a=('sch', 'pcb'), images_b=('sch', 'pcb'),
                meta_a='match', meta_b='match', png_a=(320, 240), png_b=(320, 240)):
    folder = runs/rid
    folder.mkdir()
    lanes = [make_lane(0, a_drc, opened=a_open, parity=a_parity, legacy=legacy), make_lane(1, b_drc, legacy=legacy)]
    (folder/'results.json').write_text(json.dumps(lanes, ensure_ascii=False), encoding='utf-8')
    if task_json:
        write_snapshot(folder)
    for side, images, meta, size in (('A', images_a, meta_a, png_a), ('B', images_b, meta_b, png_b)):
        (folder/side).mkdir(parents=True, exist_ok=True)
        (folder/side/'Chase.kicad_pcb').write_text('(kicad_pcb (version 1))\n', encoding='utf-8')
        for kind in images:
            write_png(folder, side, kind, *size)
        if 'pcb' in images:
            if meta in ('match', 'mismatch'):
                write_meta(folder, side, 'pcb', w=size[0], h=size[1],
                           focus=[20, 15, 200, 160] if side == 'A' and size[0] >= 240 and size[1] >= 200 else [0, 0, size[0], size[1]])
        if 'sch' in images and meta in ('match', 'mismatch'):
            write_meta(folder, side, 'sch', w=size[0], h=size[1])
    if a_report is not None:
        write_drc(folder, 'A', a_report)
    if b_report is not None:
        write_drc(folder, 'B', b_report)
    for side in 'AB':
        review = folder/(side+'-review')
        meta_pcb = arena._load_preview_views(review).get('pcb')
        drc_path = review/'drc.json'
        if meta_pcb and drc_path.is_file():
            board = folder/side/'Chase.kicad_pcb'
            drc_raw = drc_path.read_bytes()
            binding = dict(v=1, run=folder.name, side=side, project='Chase', kind='pcb', preview_v=2,
                           png_sha256=meta_pcb['png_sha256'], board_sha256=hashlib.sha256(board.read_bytes()).hexdigest(),
                           drc_sha256=hashlib.sha256(drc_raw).hexdigest(), ok=True, reason='')
            (review/'drc.binding.json').write_text(json.dumps(binding), encoding='utf-8')
            arena._write_preview_final(review, {'pcb': {'ok': True, 'token': meta_pcb['png_sha256']}})
    return folder


def file_snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns,
                                       hashlib.sha256(p.read_bytes()).hexdigest())
            for p in sorted(root.rglob('*')) if p.is_file()}


ui_id = '20261227-100000-000001'
old_id = '20261227-100000-000002'
noimg_id = '20261227-100000-000003'
mismatch_id = '20261227-100000-000004'
edge_id = '20261227-100000-000005'
zero_id = '20261227-100000-000006'
bad_id = '20261227-100000-000007'
xss_id = '20261227-100000-000008'
report_changed_id = '20261227-100000-000009'

# A: 3 errors + 1 warning + 1 unconnected + 1 parity; first crossing uses own pos, not item starts.
a_ui = make_report(
    violations=[
        violation('tracks_crossing', 'error', 'Tracks crossing', 'F.Cu', (108.73, 97.4),
                  [ev_item('走线 A', 101.5, 97.4, 'u-a'), ev_item('走线 B', 108.73, 111.0, 'u-b')]),
        violation('tracks_crossing', 'error', 'Second crossing', 'F.Cu', (115, 100),
                  [ev_item('走线 C', 115, 100, 'u-c')]),
        violation('copper_edge_clearance', 'error', 'Copper to edge', 'Edge.Cuts', (129.0, 105.862731),
                  [ev_item('铜皮', 129, 105.862731, 'u-d')]),
        violation('silk_overlap', 'warning', 'Silk warning', 'F.SilkS', (50, 50)),
    ],
    unconnected=[{'type': 'unconnected', 'description': 'Net open', 'layer': 'F.Cu',
                  'pos': {'x': 120, 'y': 95}, 'items': [ev_item('Net A', 120, 95, 'u-open')]}],
    parity=[{'type': 'missing_footprint', 'description': 'Footprint missing', 'layer': 'F.Cu',
             'pos': {'x': 100, 'y': 80}, 'items': [ev_item('U1', 100, 80, 'u-parity')]}],
)
b_ui_violations = []
for typ, n in [('shorting_items', 5), ('solder_mask_bridge', 5), ('clearance', 4),
               ('tracks_crossing', 4), ('courtyard_overlap', 1)]:
    for i in range(n):
        b_ui_violations.append(violation(typ, 'error', f'{typ} {i}', 'F.Cu',
                                         (110 + i*2, 90 + len(b_ui_violations)), []))
b_ui = make_report(violations=b_ui_violations)
single_error = make_report(violations=[violation('clearance', 'error', 'Clearance', 'F.Cu', (50, 60), [])])
edge_report = make_report(
    violations=[
        violation('clearance', 'error', 'unknown units', 'F.Cu', (10, 20), []),
        {'type': 'tracks_crossing', 'severity': 'error', 'description': 'no own pos', 'layer': 'F.Cu',
         'items': [ev_item('line', 10, 20, 'u-no-pos')]},
    ], units='furlong')
xss_payload = '</script><img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
xss_report = make_report(violations=[
    violation(xss_payload, 'error', xss_payload, xss_payload, (50, 60),
              [ev_item(xss_payload, 1, 2, xss_payload, note=xss_payload)], extra=xss_payload)
])


class SlowHandler(arena.Handler):
    def do_GET(self):
        delay = getattr(self.server, 'delays', {}).get(urlsplit(self.path).path)
        if delay:
            time.sleep(delay)
        return super().do_GET()


with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), SlowHandler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    server.delays = {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()
        setup_round(runs, ui_id, a_ui, b_ui, a_drc=3, b_drc=19, a_open=1, a_parity=1)
        setup_round(runs, old_id, single_error, None, a_drc=1, legacy=True, task_json=False,
                    images_b=(), meta_a=None)
        setup_round(runs, noimg_id, single_error, None, a_drc=1, images_a=('sch',), images_b=('sch',), meta_a=None, meta_b=None)
        setup_round(runs, mismatch_id, single_error, None, a_drc=1, meta_a='mismatch', meta_b='match')
        setup_round(runs, edge_id, edge_report, None, a_drc=2)
        setup_round(runs, zero_id, make_report(), make_report(), a_drc=0, b_drc=0)
        setup_round(runs, bad_id, '{bad json', None, a_drc=1)
        setup_round(runs, xss_id, xss_report, None, a_drc=1)
        setup_round(runs, report_changed_id, single_error, None, a_drc=1)
        rc_report = dict(single_error, violations=[dict(single_error['violations'][0], description='报告已替换后的证据')])
        write_drc(runs/report_changed_id, 'A', rc_report)
        before_files = file_snapshot(runs)
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', run_dir=None,
                            lanes=[], busy=False, round_ctx=None):
            base_url = 'http://' + server.address
            from playwright.sync_api import sync_playwright, expect

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    ctx = browser.new_context(viewport={'width': 1440, 'height': 930})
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
                    def track(r):
                        requests.append((r.method, r.url))
                        if r.method != 'GET':
                            posts.append(r.url)
                    page.on('request', track)
                    page.on('pageerror', lambda e: errors.append(str(e)))

                    page.goto(base_url + f'/rounds/{ui_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    a_btn = page.locator('button.round-drc-btn[data-side="A"]')
                    b_btn = page.locator('button.round-drc-btn[data-side="B"]')
                    expect(a_btn).to_have_count(1)
                    expect(a_btn).to_contain_text('3')
                    expect(b_btn).to_contain_text('19')
                    assert not any(url.endswith('/drc') for _, url in requests)

                    # Keyboard opens A on demand; B is not fetched until requested.
                    a_btn.focus()
                    page.keyboard.press('Enter')
                    expect(page.locator('#roundDrcPanel')).to_be_visible()
                    expect(page.locator('.drc-item')).to_have_count(6)
                    expect(page.locator('#roundDrcNote')).to_contain_text('Alt+R')
                    assert '不合并猜测' not in page.locator('#roundDrcNote').text_content()
                    assert any(url.endswith(f'/rounds/{ui_id}/A/drc') for _, url in requests)
                    assert not any(url.endswith(f'/rounds/{ui_id}/B/drc') for _, url in requests)
                    expect(page.locator('.drc-side-card[data-side="A"]')).to_have_attribute('aria-pressed', 'true')
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="error"]')).to_have_text('3')
                    expect(page.locator('#drcCompareTable td[data-side="B"][data-cat="error"]')).to_have_text('未加载')

                    # Category and type filters.
                    page.locator('#drcCategoryFilters button[data-category="warning"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    expect(page.locator('#drcItems')).to_contain_text('silk_overlap')
                    page.locator('#drcCategoryFilters button[data-category="unconnected"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    expect(page.locator('#drcItems')).to_contain_text('Net open')
                    page.locator('#drcCategoryFilters button[data-category="parity"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    expect(page.locator('#drcItems')).to_contain_text('Footprint missing')
                    page.locator('#drcCategoryFilters button[data-category="all"]').click()
                    expect(page.locator('.drc-item')).to_have_count(6)
                    page.locator('#drcTypeFilter').select_option('t:tracks_crossing')
                    expect(page.locator('.drc-item')).to_have_count(2)

                    # Original evidence expands by keyboard and keeps raw item UUID/positions as text.
                    first_item = page.locator('.drc-item[data-item-id="violations:0"]')
                    summary = first_item.locator('details.drc-evidence summary')
                    summary.focus()
                    page.keyboard.press('Enter')
                    assert first_item.locator('details.drc-evidence').evaluate('el => el.open') is True
                    expect(first_item.locator('.drc-raw')).to_contain_text('"uuid": "u-a"')
                    expect(first_item.locator('.drc-raw')).to_contain_text('"x": 101.5')
                    expect(first_item.locator('.drc-evidence-items')).to_contain_text('u-b')

                    # Locate A: use own top-level pos (108.73, 97.4), not items[].pos (101.5, 97.4).
                    first_item.locator('button.drc-locate-btn').click()
                    expect(page.locator('#roundViewSwitch button[data-kind="pcb"]')).to_have_attribute('aria-pressed', 'true')
                    pin = page.locator('.round-viewer[data-side="A"] .round-world svg.round-drc-pins .round-drc-pin')
                    expect(pin).to_be_visible()
                    transform = pin.get_attribute('transform') or ''
                    nums = [float(v) for v in __import__('re').findall(r'-?\d+(?:\.\d+)?', transform)]
                    assert len(nums) == 2 and abs(nums[0] - 227.46) < 0.03 and abs(nums[1] - 204.8) < 0.03, transform
                    assert abs(nums[0] - 213.0) > 1, 'item start pos was used instead of problem pos'
                    vp = page.locator('.round-viewer[data-side="A"] .round-viewport')
                    pc = pin.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    vc = vp.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    assert abs(pc['x'] - vc['x']) <= 4 and abs(pc['y'] - vc['y']) <= 4, (pc, vc)
                    vb = vp.bounding_box()
                    assert vb['y'] >= 0 and vb['y'] + vb['height'] <= 930, vb
                    assert 0 <= pc['x'] <= 1440 and 0 <= pc['y'] <= 930, pc
                    assert vp.evaluate('el => document.activeElement === el') is True
                    zoom = int(page.locator('.round-viewer[data-side="A"] .round-zoom-val').text_content().rstrip('%'))
                    assert zoom >= 240, zoom
                    expect(page.locator('#drcLocateStatus')).to_contain_text('108.73')
                    ctx_a = page.locator('.round-viewer[data-side="A"] .round-viewer-drc-context')
                    expect(ctx_a).to_be_visible()
                    expect(ctx_a).to_contain_text('F.Cu')
                    expect(ctx_a).to_contain_text('tracks_crossing')
                    expect(ctx_a).to_contain_text('108.73')
                    expect(ctx_a).to_contain_text('97.4')
                    expect(ctx_a).to_contain_text('多层叠图可能遮挡走线')
                    expect(page.locator('.round-viewer[data-side="B"] .round-viewer-drc-context')).to_be_hidden()
                    # Keyboard continues on the focused PCB viewport; Alt+R returns to the issue.
                    page.keyboard.press('=')
                    assert int(page.locator('.round-viewer[data-side="A"] .round-zoom-val').text_content().rstrip('%')) > zoom
                    left_before = page.locator('.round-viewer[data-side="A"] .round-world').evaluate('el => el.style.left')
                    page.keyboard.press('ArrowRight')
                    assert page.locator('.round-viewer[data-side="A"] .round-world').evaluate('el => el.style.left') != left_before
                    page.keyboard.press('Alt+r')
                    expect(first_item.locator('button.drc-locate-btn')).to_be_focused()
                    item_rect = first_item.evaluate('el => { const r=el.getBoundingClientRect(); return {top:r.top,bottom:r.bottom}; }')
                    assert item_rect['bottom'] > 0 and item_rect['top'] < 930, item_rect
                    page.locator('#drcStepNav button[data-drc-step="1"]').click()
                    expect(page.locator('.drc-item[data-item-id="violations:1"]')).to_have_attribute('data-active', 'true')
                    expect(ctx_a).to_contain_text('115')
                    page.locator('.round-viewer[data-side="A"] .round-viewer-drc-context button[data-drc-step="-1"]').click()
                    expect(first_item).to_have_attribute('data-active', 'true')
                    expect(ctx_a).to_contain_text('108.73')
                    page.keyboard.press('Alt+r')
                    expect(first_item.locator('button.drc-locate-btn')).to_be_focused()

                    # B loads on demand, both sides compare, and B gets its own PCB highlight.
                    b_btn.click()
                    expect(page.locator('.drc-item')).to_have_count(19)
                    assert any(url.endswith(f'/rounds/{ui_id}/B/drc') for _, url in requests)
                    expect(page.locator('.drc-side-card[data-side="B"]')).to_have_attribute('aria-pressed', 'true')
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="error"]')).to_have_text('3')
                    expect(page.locator('#drcCompareTable td[data-side="B"][data-cat="error"]')).to_have_text('19')
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="warning"]')).to_have_text('1')
                    expect(page.locator('#drcCompareTable td[data-side="B"][data-cat="warning"]')).to_have_text('0')
                    expect(page.locator('#drcItems')).to_contain_text('shorting_items')
                    assert 'copper_edge_clearance' not in page.locator('#drcItems').text_content()
                    page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn').click()
                    pin_b = page.locator('.round-viewer[data-side="B"] .round-world svg.round-drc-pins .round-drc-pin')
                    expect(pin_b).to_be_visible()
                    assert page.locator('.round-viewer[data-side="A"] .round-drc-pin').count() == 0
                    tb = pin_b.get_attribute('transform') or ''
                    nb = [float(v) for v in __import__('re').findall(r'-?\d+(?:\.\d+)?', tb)]
                    assert len(nb) == 2 and abs(nb[0] - 230) < 0.03 and abs(nb[1] - 190) < 0.03, tb
                    vpb = page.locator('.round-viewer[data-side="B"] .round-viewport')
                    pcb = pin_b.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    vcb = vpb.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    assert abs(pcb['x'] - vcb['x']) <= 4 and abs(pcb['y'] - vcb['y']) <= 4, (pcb, vcb)
                    vbb = vpb.bounding_box()
                    assert vbb['y'] >= 0 and vbb['y'] + vbb['height'] <= 930, vbb
                    assert 0 <= pcb['x'] <= 1440 and 0 <= pcb['y'] <= 930, pcb
                    assert vpb.evaluate('el => document.activeElement === el') is True
                    expect(page.locator('.round-viewer[data-side="A"] .round-viewer-drc-context')).to_be_hidden()
                    ctx_b = page.locator('.round-viewer[data-side="B"] .round-viewer-drc-context')
                    expect(ctx_b).to_be_visible()
                    expect(ctx_b).to_contain_text('F.Cu')
                    expect(ctx_b).to_contain_text('shorting_items')
                    expect(ctx_b).to_contain_text('110')
                    expect(ctx_b).to_contain_text('90')
                    expect(ctx_b).to_contain_text('多层叠图可能遮挡走线')
                    page.locator('.round-viewer[data-side="B"] button[data-act="drc-return"]').click()
                    expect(page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn')).to_be_focused()
                    # Filter switch clears the selected issue context and highlight.
                    page.locator('#drcCategoryFilters button[data-category="warning"]').click()
                    expect(page.locator('.round-viewer-drc-context:visible')).to_have_count(0)
                    assert page.locator('.round-drc-pin').count() == 0

                    # Escape closes and returns focus to the last DRC trigger.
                    page.locator('#drcClose').focus()
                    page.keyboard.press('Escape')
                    expect(page.locator('#roundDrcPanel')).to_be_hidden()
                    expect(b_btn).to_be_focused()
                    expect(a_btn).to_have_attribute('aria-expanded', 'false')
                    assert posts == [] and all(method == 'GET' for method, _ in requests), requests
                    assert not any(any(part in url for part in ('/state', '/history', '/tasks', '/pricing'))
                                   for _, url in requests), requests
                    assert page.evaluate('window.__intervals') == 0
                    assert errors == [], errors

                    # Mobile: DRC panel, filters, compare table and located PCB stay inside 390px.
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.goto(base_url + f'/rounds/{ui_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-item')).to_have_count(6)
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    for sel in ('#roundDrcPanel', '.drc-side-card[data-side="A"]', '#drcCompareTable',
                                '#drcToolbar', '.drc-item'):
                        b = page.locator(sel).first.bounding_box()
                        assert b and b['x'] >= -1 and b['x'] + b['width'] <= 391, (sel, b)
                    page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn').click()
                    pin_a_mobile = page.locator('.round-viewer[data-side="A"] .round-drc-pin')
                    expect(pin_a_mobile).to_be_visible()
                    pc_a = pin_a_mobile.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    assert 0 <= pc_a['x'] <= 390 and 0 <= pc_a['y'] <= 844, pc_a
                    assert page.locator('.round-viewer[data-side="A"] .round-viewport').evaluate('el => document.activeElement === el') is True
                    ctx_a_mobile = page.locator('.round-viewer[data-side="A"] .round-viewer-drc-context')
                    expect(ctx_a_mobile).to_be_visible()
                    expect(ctx_a_mobile).to_contain_text('F.Cu')
                    expect(ctx_a_mobile).to_contain_text('tracks_crossing')
                    expect(ctx_a_mobile).to_contain_text('108.73')
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    # Narrow-screen B group: filter, locate, keep marker and viewport visible in browser viewport.
                    page.goto(base_url + f'/rounds/{ui_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="B"]').click()
                    expect(page.locator('.drc-item')).to_have_count(19)
                    page.locator('#drcTypeFilter').select_option('t:shorting_items')
                    expect(page.locator('.drc-item')).to_have_count(5)
                    page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn').click()
                    pin_b_mobile = page.locator('.round-viewer[data-side="B"] .round-drc-pin')
                    expect(pin_b_mobile).to_be_visible()
                    pc_b = pin_b_mobile.evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; }")
                    vp_b_mobile = page.locator('.round-viewer[data-side="B"] .round-viewport')
                    vb_b = vp_b_mobile.bounding_box()
                    assert 0 <= pc_b['x'] <= 390 and 0 <= pc_b['y'] <= 844, pc_b
                    assert vb_b['y'] >= 0 and vb_b['y'] + vb_b['height'] <= 844, vb_b
                    assert vp_b_mobile.evaluate('el => document.activeElement === el') is True
                    expect(page.locator('.round-viewer[data-side="B"] button[data-act="drc-return"]')).to_be_visible()
                    ctx_b_mobile = page.locator('.round-viewer[data-side="B"] .round-viewer-drc-context')
                    expect(ctx_b_mobile).to_be_visible()
                    expect(ctx_b_mobile).to_contain_text('F.Cu')
                    expect(ctx_b_mobile).to_contain_text('shorting_items')
                    expect(ctx_b_mobile).to_contain_text('110')
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

                    # Old round without .view.json: readable list, no guessed marker, explicit reason.
                    page.set_viewport_size({'width': 1440, 'height': 930})
                    page.goto(base_url + f'/rounds/{old_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    expect(page.locator('#roundMeta')).to_contain_text('历史档案（不计分）')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    assert page.locator('.drc-item .drc-locate-btn:disabled').count() == 1
                    expect(page.locator('#drcItems')).to_contain_text('仅查看坐标')
                    expect(page.locator('#drcItems')).to_contain_text('缺少坐标变换')
                    assert page.locator('.round-drc-pin').count() == 0

                    # Missing PCB image: no marker, explicit missing-image reason.
                    page.goto(base_url + f'/rounds/{noimg_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    assert page.locator('.drc-item .drc-locate-btn:disabled').count() == 1
                    expect(page.locator('#drcItems')).to_contain_text('仅查看坐标')
                    expect(page.locator('#drcItems')).to_contain_text('缺少 PCB 预览图')
                    assert page.locator('.round-drc-pin').count() == 0

                    # Image natural size differs from sidecar: reject marker and explain.
                    mismatch_buf = io.BytesIO()
                    Image.new('RGB', (400, 300), (240, 240, 240)).save(mismatch_buf, 'PNG')
                    page.route(f'**/rounds/{mismatch_id}/previews/A/pcb.png*',
                               lambda route: route.fulfill(status=200, content_type='image/png', body=mismatch_buf.getvalue()))
                    page.goto(base_url + f'/rounds/{mismatch_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-item')).to_have_count(1)
                    page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn').click()
                    expect(page.locator('#drcLocateStatus')).to_contain_text('尺寸')
                    expect(page.locator('#drcLocateStatus')).to_contain_text('不一致')
                    assert page.locator('.round-drc-pin').count() == 0

                    # Missing own pos / unknown units: list stays readable, locate buttons are disabled.
                    page.goto(base_url + f'/rounds/{edge_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-item')).to_have_count(2)
                    assert page.locator('.drc-item .drc-locate-btn:disabled').count() == 2
                    expect(page.locator('#drcItems')).to_contain_text('缺少问题自身坐标')
                    expect(page.locator('#drcItems')).to_contain_text('坐标单位无法识别')
                    assert page.locator('.round-drc-pin').count() == 0

                    # Replaced drc.json (same preview) stays readable evidence without PCB locating.
                    page.goto(base_url + f'/rounds/{report_changed_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('#drcItems .drc-item')).to_have_count(1)
                    expect(page.locator('#drcItems')).to_contain_text('报告已替换后的证据')
                    expect(page.locator('#drcItems .drc-locate-btn:disabled')).to_have_count(1)
                    assert page.locator('.round-drc-pin').count() == 0

                    # Valid zero report is distinct from unavailable report.
                    page.goto(base_url + f'/rounds/{zero_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-zero')).to_contain_text('真正零问题')
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="total"]')).to_have_text('0')
                    assert '报告不可用' not in page.locator('#roundDrcPanel').text_content()

                    page.goto(base_url + f'/rounds/{bad_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(page.locator('.drc-state.drc-error')).to_contain_text('报告不可用')
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="error"]')).to_have_text('不可用')
                    assert page.locator('.drc-zero').count() == 0
                    page.locator('.drc-side-card[data-side="B"]').click()
                    expect(page.locator('.drc-side-card[data-side="B"]')).to_have_attribute('aria-pressed', 'true')
                    expect(page.locator('.drc-state.drc-error')).to_contain_text('报告不可用')
                    expect(page.locator('#drcCompareTable td[data-side="B"][data-cat="error"]')).to_have_text('不可用')

                    # Hostile type/description/layer/UUID/raw strings stay text only.
                    xctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    xctx.add_init_script('window.__xss = 0;')
                    xp = xctx.new_page()
                    xerrors = []
                    xp.on('pageerror', lambda e: xerrors.append(str(e)))
                    xp.goto(base_url + f'/rounds/{xss_id}', wait_until='domcontentloaded')
                    expect(xp.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    xp.locator('button.round-drc-btn[data-side="A"]').click()
                    expect(xp.locator('.drc-item')).to_have_count(1)
                    xp.locator('.drc-item details.drc-evidence summary').click()
                    expect(xp.locator('.drc-raw')).to_contain_text('<img src=x')
                    expect(xp.locator('#roundDrcPanel')).to_contain_text('<img src=x')
                    assert xp.locator('#roundDrcPanel img[src="x"], #roundDrcPanel script').count() == 0
                    assert '<img src=x' not in xp.locator('#roundDrcPanel').inner_html()
                    assert xp.evaluate('window.__xss || 0') == 0 and xerrors == [], xerrors
                    xp.locator('.drc-item button.drc-locate-btn').click()
                    expect(xp.locator('.round-viewer[data-side="A"] .round-drc-pin')).to_be_visible()
                    assert xp.evaluate('window.__xss || 0') == 0 and xerrors == []
                    xctx.close()

                    # Stale delayed A report must not overwrite the active B diagnosis.
                    server.delays[f'/rounds/{ui_id}/A/drc'] = 0.5
                    page.goto(base_url + f'/rounds/{ui_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="A"]').click()
                    page.locator('button.round-drc-btn[data-side="B"]').click()
                    expect(page.locator('.drc-item')).to_have_count(19)
                    page.wait_for_timeout(750)
                    expect(page.locator('.drc-side-card[data-side="B"]')).to_have_attribute('aria-pressed', 'true')
                    expect(page.locator('#drcItems')).to_contain_text('shorting_items')
                    assert 'copper_edge_clearance' not in page.locator('#drcItems').text_content()
                    expect(page.locator('#drcCompareTable td[data-side="A"][data-cat="error"]')).to_have_text('3')
                    expect(page.locator('#drcCompareTable td[data-side="B"][data-cat="error"]')).to_have_text('19')
                    assert page.locator('.round-drc-pin').count() == 0
                    server.delays.clear()

                    # Stale delayed PCB image after switching away must not leave a guessed marker.
                    server.delays[f'/rounds/{ui_id}/previews/B/pcb.png'] = 0.5
                    page.goto(base_url + f'/rounds/{ui_id}', wait_until='domcontentloaded')
                    expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                    page.locator('button.round-drc-btn[data-side="B"]').click()
                    expect(page.locator('.drc-item')).to_have_count(19)
                    page.locator('.drc-item[data-item-id="violations:0"] button.drc-locate-btn').click()
                    page.locator('#roundViewSwitch button[data-kind="sch"]').click()
                    page.wait_for_timeout(750)
                    assert page.locator('.round-drc-pin').count() == 0
                    expect(page.locator('#drcLocateStatus')).to_contain_text('取消')
                    expect(page.locator('.round-viewer-drc-context:visible')).to_have_count(0)
                    server.delays.clear()
                    assert errors == [], errors
                finally:
                    browser.close()
            assert file_snapshot(runs) == before_files
    finally:
        server.shutdown()

print('ROUND DRC UI PASS')
