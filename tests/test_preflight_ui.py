"""Offline Chromium checks for V2-05 preflight panel, recheck and start gating."""
import copy, json, os, sys, tempfile, threading
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
sys.path.insert(0, str(ROOT/'tests'))
import arena
from test_preflight import write_fake_env, seed_old_round


def pf_idle(pg):
    pg.wait_for_function('typeof preflightLoading!=="undefined" && !preflightLoading && !preflightTimer')


with tempfile.TemporaryDirectory() as tmp_dir:
    tmp = Path(tmp_dir)
    env = write_fake_env(tmp/'env')
    runs = tmp/'runs'
    old_rid, old_dir, old_lanes = seed_old_round(runs)
    old_bytes = (old_dir/'results.json').read_bytes()
    orig_runtime = dict(conf=arena.CONF, catalog=arena.CATALOG, models=arena.MODELS,
                        options=arena.OPTIONS, cli=arena.CLI, codex=arena.CODEX)
    race_calls = []
    server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    patches = [
        patch.dict(os.environ, {'CODEX_HOME': str(env['codex_home']), 'APPDATA': str(env['appdata'])}),
        patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', KIPY=env['kipy'],
                       race=lambda: race_calls.append('race'), run_dir=old_dir,
                       lanes=copy.deepcopy(old_lanes), busy=False, round_ctx=None,
                       series_plan=None, series_state=None, series_stop_reason=None),
    ]
    for p in patches:
        p.start()

    try:
        arena._install_runtime(arena._read_disk_runtime())
        base_url = 'http://' + server.address
        conf_text = env['conf_path'].read_text(encoding='utf-8')
        cat_text = env['catalog_path'].read_text(encoding='utf-8')

        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                # 1. Broken config on load: auto-expanded blockers, old round visible, history link, keyboard toggle, XSS/redaction.
                env['conf_path'].write_text('API_KEY = "CANARY_UI_SECRET_123"\n[broken\n', encoding='utf-8')
                ctx = browser.new_context(viewport={'width': 1366, 'height': 900})
                page = ctx.new_page()
                page.set_default_timeout(8000)
                errors, pf_reqs, start_posts = [], [], []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('request', lambda r: pf_reqs.append(r.url) if '/preflight' in r.url and r.method == 'GET' else None)
                page.on('request', lambda r: start_posts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)

                page.goto(base_url + '/arena', wait_until='domcontentloaded')
                panel = page.locator('#preflightPanel')
                expect(panel).to_be_visible()
                expect(panel).to_have_attribute('data-ready', 'false')
                page.wait_for_function("document.querySelector('#preflightDetails').open === true")
                expect(page.locator('#preflightRetry')).to_be_visible()
                expect(page.locator('#preflightRetry')).to_contain_text('重新检查')
                expect(page.locator('#preflightList')).to_contain_text('config.toml')
                expect(page.locator('#preflightList .preflight-item[data-status="error"]').first).to_be_visible()
                assert 'CANARY_UI_SECRET_123' not in panel.inner_text()
                expect(page.locator('#roundScope')).to_contain_text(old_rid)
                expect(page.locator('#verdictBar')).to_be_visible()

                assert page.locator('#preflightHistory').get_attribute('href') == '/history-records'
                hp = ctx.new_page()
                hp.goto(base_url + '/history-records', wait_until='domcontentloaded')
                assert hp.locator('body').inner_text().strip()
                hp.close()

                # Keyboard can collapse the auto-opened details via summary focus + Enter.
                page.locator('#preflightDetails summary').focus()
                page.keyboard.press('Enter')
                page.wait_for_function("document.querySelector('#preflightDetails').open === false")
                page.keyboard.press('Enter')
                page.wait_for_function("document.querySelector('#preflightDetails').open === true")

                before_pf = len(pf_reqs)
                page.locator('#preflightRetry').click()
                pf_idle(page)
                assert len(pf_reqs) > before_pf and start_posts == [] and race_calls == []
                assert any('task_id=' in u for u in pf_reqs), pf_reqs

                def fake_pf(route):
                    route.fulfill(status=200, content_type='application/json; charset=utf-8', body=json.dumps({
                        'ready': False,
                        'checks': [{'name': '模拟项', 'status': 'error', 'message': '<img src=x onerror="window.__pfXss=1">可修复原因'}],
                    }, ensure_ascii=False))
                page.route('**/preflight*', fake_pf)
                page.locator('#preflightRetry').click()
                expect(page.locator('#preflightList')).to_contain_text('<img src=x')
                assert page.evaluate('window.__pfXss') is None
                page.unroute('**/preflight*', fake_pf)
                ctx.close()

                # 2. Ready defaults collapsed, pricing reminder summary visible, keyboard expand, no polling preflight requests,
                # model/effort changes refresh conclusion, busy hides panel.
                env['conf_path'].write_text(conf_text, encoding='utf-8')
                ctx2 = browser.new_context(viewport={'width': 1440, 'height': 900})
                p2 = ctx2.new_page()
                p2.set_default_timeout(8000)
                p2_errors, p2_pf = [], []
                p2.on('pageerror', lambda e: p2_errors.append(str(e)))
                p2.on('request', lambda r: p2_pf.append(r.url) if '/preflight' in r.url and r.method == 'GET' else None)
                p2.goto(base_url + '/arena?new=1', wait_until='domcontentloaded')
                p2pf = p2.locator('#preflightPanel')
                expect(p2pf).to_have_attribute('data-ready', 'true')
                pf_idle(p2)
                assert p2.evaluate("document.querySelector('#preflightDetails').open") is False
                expect(p2.locator('#preflightBadge')).to_contain_text('提醒')
                expect(p2.locator('#preflightNote')).to_contain_text('单价')
                expect(p2.locator('#preflightRetry')).to_be_visible()
                p2.locator('#preflightDetails summary').focus()
                p2.keyboard.press('Enter')
                p2.wait_for_function("document.querySelector('#preflightDetails').open === true")
                expect(p2.locator('#preflightList .preflight-item[data-status="warn"]').first).to_be_visible()
                p2.keyboard.press('Enter')
                p2.wait_for_function("document.querySelector('#preflightDetails').open === false")

                # Regular /state polling must not trigger /preflight.
                pf_count = len(p2_pf)
                p2.wait_for_timeout(1800)
                assert len(p2_pf) == pf_count, (pf_count, len(p2_pf))

                # Model and effort changes schedule preflight refresh and update conclusion.
                with p2.expect_response(lambda r: '/preflight' in r.url and r.request.method == 'GET'):
                    p2.locator('.model').nth(0).select_option('m-beta')
                pf_idle(p2)
                last_q = parse_qs(urlsplit(p2_pf[-1]).query)
                sent_lanes = json.loads(last_q['lanes'][0])
                assert sent_lanes[0]['model'] == 'm-beta', sent_lanes
                expect(p2pf).to_have_attribute('data-ready', 'true')

                with p2.expect_response(lambda r: '/preflight' in r.url and r.request.method == 'GET'):
                    p2.locator('.effort').nth(0).select_option('high')
                pf_idle(p2)
                sent_lanes = json.loads(parse_qs(urlsplit(p2_pf[-1]).query)['lanes'][0])
                assert sent_lanes[0]['effort'] == 'high', sent_lanes
                expect(p2pf).to_have_attribute('data-ready', 'true')

                # Catalog changes on disk: one manual recheck refreshes options and ends in accurate non-stale state.
                p2.evaluate("""() => {
                    const m0 = document.querySelectorAll('.model')[0];
                    m0.value = 'm-alpha'; m0.dispatchEvent(new Event('change'));
                    const m1 = document.querySelectorAll('.model')[1];
                    m1.value = 'm-beta'; m1.dispatchEvent(new Event('change'));
                }""")
                pf_idle(p2)
                cat = json.loads(cat_text)
                cat['models'][1]['supported_reasoning_levels'] = [{'effort': 'medium'}]
                cat['models'].append({'slug': 'm-ui-new', 'display_name': 'UI New', 'default_reasoning_level': 'high',
                                      'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'high'}]})
                env['catalog_path'].write_text(json.dumps(cat), encoding='utf-8')
                p2.locator('#preflightRetry').click()
                pf_idle(p2)
                expect(p2pf).to_have_attribute('data-ready', 'true')
                expect(p2.locator('.model').nth(0)).to_have_value('m-alpha')
                expect(p2.locator('.model').nth(1)).to_have_value('m-beta')
                opts_b = p2.locator('.effort').nth(1).locator('option').evaluate_all('(os)=>os.map(o=>o.value)')
                assert opts_b == ['medium'], opts_b
                assert p2.locator('.effort').nth(1).input_value() == 'medium'
                model_ids = p2.locator('.model').nth(0).locator('option').evaluate_all('(os)=>os.map(o=>o.value)')
                assert 'm-ui-new' in model_ids, model_ids

                # Stale/unknown model selection shows blocker via change event; selecting a valid model clears it automatically.
                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                with p2.expect_response(lambda r: '/preflight' in r.url and r.request.method == 'GET'):
                    p2.locator('.model').nth(1).select_option('m-alpha')
                pf_idle(p2)
                expect(p2pf).to_have_attribute('data-ready', 'true')
                p2.evaluate("""() => {
                    const s = document.querySelectorAll('.model')[1];
                    const o = new Option('ghost-model', 'ghost-model'); s.add(o); s.value = 'ghost-model';
                    s.dispatchEvent(new Event('change'));
                }""")
                pf_idle(p2)
                expect(p2pf).to_have_attribute('data-ready', 'false')
                assert p2.locator('.model').nth(1).input_value() == 'ghost-model'
                expect(p2.locator('#preflightRetry')).to_be_enabled()
                assert p2.evaluate("document.querySelector('#preflightDetails').open") is True
                with p2.expect_response(lambda r: '/preflight' in r.url and r.request.method == 'GET'):
                    p2.locator('.model').nth(1).select_option('m-beta')
                pf_idle(p2)
                expect(p2pf).to_have_attribute('data-ready', 'true')
                expect(p2.locator('.model').nth(1)).to_have_value('m-beta')

                # Busy match hides preflight panel; returning to idle shows it again.
                arena.busy = True
                p2.evaluate('poll()')
                expect(p2pf).to_be_hidden()
                arena.busy = False
                p2.evaluate('poll()')
                expect(p2pf).to_be_visible()
                assert p2_errors == [], p2_errors
                ctx2.close()

                # 3. Page check passes, then CLI breaks before POST /start; rejection shown inline and panel refreshed.
                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                env['write_conf']()
                ctx3 = browser.new_context(viewport={'width': 1280, 'height': 900})
                p3 = ctx3.new_page()
                p3.set_default_timeout(8000)
                p3_errors, p3_starts = [], []
                p3.on('pageerror', lambda e: p3_errors.append(str(e)))
                p3.on('request', lambda r: p3_starts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                p3.goto(base_url + '/arena?new=1', wait_until='domcontentloaded')
                expect(p3.locator('#preflightPanel')).to_have_attribute('data-ready', 'true')
                pf_idle(p3)
                expect(p3.locator('#go')).to_be_enabled()
                dirs_before = sorted(x.name for x in runs.iterdir())
                env['write_conf'](cli_value=tmp/'missing-after-check-cli.exe')
                with p3.expect_response(lambda r: r.url.endswith('/start') and r.request.method == 'POST') as resp_info:
                    p3.locator('#go').click()
                assert resp_info.value.status == 409, resp_info.value.status
                expect(p3.locator('#taskErrRow')).to_be_visible()
                expect(p3.locator('#taskError')).to_contain_text('开赛被拒绝')
                expect(p3.locator('#taskError')).to_contain_text('KiCad CLI')
                expect(p3.locator('#preflightPanel')).to_have_attribute('data-ready', 'false')
                pf_idle(p3)
                assert sorted(x.name for x in runs.iterdir()) == dirs_before
                assert race_calls == []
                assert p3.evaluate('state.run') == old_rid
                p3.goto(base_url + '/arena', wait_until='domcontentloaded')
                expect(p3.locator('#verdictBar')).to_be_visible()
                expect(p3.locator('#roundScope')).to_contain_text(old_rid)
                assert len(p3_starts) == 1 and p3_errors == [], (p3_starts, p3_errors)
                ctx3.close()

                # 4. Empty catalog at startup + 390px layout, single recheck recovery, no overflow/pageerror.
                env['catalog_path'].write_text(json.dumps({'models': []}), encoding='utf-8')
                arena._install_runtime(arena._read_disk_runtime())
                env['write_conf']()
                ctx4 = browser.new_context(viewport={'width': 390, 'height': 844})
                p4 = ctx4.new_page()
                p4.set_default_timeout(8000)
                p4_errors, p4_starts = [], []
                p4.on('pageerror', lambda e: p4_errors.append(str(e)))
                p4.on('request', lambda r: p4_starts.append(r.post_data) if r.method == 'POST' and r.url.endswith('/start') else None)
                p4.goto(base_url + '/arena', wait_until='domcontentloaded')
                expect(p4.locator('#preflightPanel')).to_have_attribute('data-ready', 'false')
                expect(p4.locator('#preflightList')).to_contain_text('模型')
                expect(p4.locator('#verdictBar')).to_be_visible()
                expect(p4.locator('#go')).to_be_disabled()
                assert p4.locator('.model').nth(0).locator('option').count() == 0
                p4.evaluate("action('start')")
                p4.wait_for_timeout(200)
                assert p4_starts == [], p4_starts
                assert p4.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                p4.locator('#preflightRetry').click()
                pf_idle(p4)
                expect(p4.locator('#preflightPanel')).to_have_attribute('data-ready', 'true')
                p4.wait_for_function("document.querySelectorAll('.model')[0].options.length === 2")
                assert p4.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                p4.locator('#preflightDetails summary').focus()
                p4.keyboard.press('Enter')
                p4.wait_for_function("document.querySelector('#preflightDetails').open === true")
                assert p4.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                p4.keyboard.press('Enter')
                p4.wait_for_function("document.querySelector('#preflightDetails').open === false")
                assert p4_errors == [], p4_errors
                ctx4.close()
            finally:
                browser.close()
        assert (old_dir/'results.json').read_bytes() == old_bytes
        print('PASS')
    finally:
        server.shutdown()
        server.server_close()
        for p in reversed(patches):
            p.stop()
        arena._install_runtime(orig_runtime)
