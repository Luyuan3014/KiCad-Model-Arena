"""Cross-document ViewTransition early opt-in and rapid multi-page navigation regression (offline)."""
import copy
import json
import sys
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

import arena
from playwright.sync_api import sync_playwright, expect


def api_json(base, path):
    conn = HTTPConnection(base.split('://', 1)[1], timeout=5)
    conn.request('GET', path)
    data = json.loads(conn.getresponse().read().decode('utf-8'))
    conn.close()
    return data

INLINE_VT = '<style>@view-transition{navigation:auto}</style>'

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    runs_root = tmp / 'runs'
    runs_root.mkdir()
    # Minimal valid saved round so files page can be requested too.
    rdir = runs_root / '20261226-140000-000001'
    rdir.mkdir()
    lanes = [dict(model=m, status='已交卷', events=[], calls=1, seconds=10, sch=1, pcb=1, score=80, score_detail=[])
             for m in ('mCrossA', 'mCrossB')]
    (rdir / 'results.json').write_text(json.dumps(lanes), encoding='utf-8')

    server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        with patch.multiple(arena, RUNS=runs_root, PRICING_FILE=tmp / 'no-pricing.json',
                            run_dir=None, lanes=arena.fresh(), busy=False):
            base = 'http://' + server.address
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    # 1. Runtime cross-document navigation stress (no sleeps, pageerror never ignored).
                    for i in range(10):
                        ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                        page = ctx.new_page()
                        page.set_default_timeout(10000)
                        errors, start_posts = [], []
                        page.on('pageerror', lambda e, bag=errors: bag.append(str(e)))
                        page.on('request', lambda r, bag=start_posts: bag.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                        def empty_history(route):
                            data = copy.deepcopy(api_json(base, '/history'))
                            data['rounds'] = []
                            data['stats'] = []
                            route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps(data, ensure_ascii=False))
                        page.route('**/history', empty_history)

                        page.goto(base + '/leaderboard', wait_until='domcontentloaded')
                        expect(page.locator('#emptyHistory')).to_be_visible()
                        expect(page.locator('#priceBtn')).to_be_visible()
                        expect(page.locator('#close')).to_be_visible()
                        page.locator('#emptyHistory a[href="/arena?new=1"]').click()
                        expect(page).to_have_url(base + '/arena?new=1')
                        expect(page.locator('#setupPanel')).to_be_visible()
                        expect(page.locator('#priceBtn')).to_be_visible()
                        expect(page.locator('#close')).to_be_visible()

                        for href in ('/leaderboard', '/history-records', '/task-library', '/', '/leaderboard'):
                            page.locator('.platform-sidebar a.nav-item[href="' + href + '"]').first.click()
                            page.wait_for_url(base + href, wait_until='domcontentloaded')
                            expect(page.locator('#priceBtn')).to_be_visible()
                            expect(page.locator('#close')).to_be_visible()

                        assert errors == [], f'iteration {i} cross-document pageerrors: {errors}'
                        assert start_posts == [], start_posts
                        ctx.close()
                    print('CROSS-DOC NAVIGATION RUNTIME PASS (10 chains x 6 hops)')

                    # Global close-service control works outside the arena page as well.
                    closed_posts = []
                    cctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                    cp = cctx.new_page()
                    def stub_close(route):
                        closed_posts.append(route.request.method)
                        route.fulfill(status=200, body='OK')
                    cp.route('**/close', stub_close)
                    cp.goto(base + '/history-records', wait_until='domcontentloaded')
                    close_btn = cp.locator('#close')
                    expect(cp.locator('#priceBtn')).to_be_visible()
                    expect(close_btn).to_be_visible()
                    expect(close_btn).to_have_attribute('title', '关闭服务')
                    close_btn.click()
                    expect(cp.locator('#link')).to_have_text('服务已关闭')
                    expect(close_btn).to_be_disabled()
                    assert closed_posts == ['POST'], closed_posts
                    cctx.close()

                    # 2. Early inline opt-in in <head> before external CSS on every HTML page response.
                    paths = ('/', '/arena?new=1', '/leaderboard', '/history-records', '/task-library',
                             '/rounds/20261226-140000-000001', '/rounds/bad-id',
                             '/files/20261226-140000-000001/')
                    for path in paths:
                        conn = HTTPConnection(server.address, timeout=5)
                        conn.request('GET', path)
                        resp = conn.getresponse()
                        html = resp.read().decode('utf-8')
                        conn.close()
                        h0, h1 = html.find('<head>'), html.find('</head>')
                        vt_pos = html.find(INLINE_VT)
                        css_pos = html.find('href="/assets/platform.css')
                        assert h0 != -1 and h0 < vt_pos < h1, (path, 'inline view-transition style not in <head>')
                        assert css_pos != -1 and vt_pos < css_pos, (path, 'inline opt-in must precede external platform.css')
                    print('EARLY HEAD INLINE VIEW-TRANSITION PASS (8 page types)')
                finally:
                    browser.close()
    finally:
        server.shutdown()

print('PASS')
