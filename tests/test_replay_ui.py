"""R2 synchronized replay page and browser checks: timeline, events, races, legacy and entries (offline)."""
import hashlib, io, json, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena, judge, tasks

R_MAIN = '20261227-110000-000003'
R_TWO = '20261227-110000-000004'
R_SAME = '20261227-110000-000005'
R_SUBMIT = '20261227-110000-000006'
R_DEGRADE = '20261227-110000-000007'
R_OLD = '20261227-110000-000002'
R_NEIGHBOR = '20261227-110000-000008'
R_XSS = '20261227-110000-000009'
XSS = '</script><script>window.__xss=1</script>'


def sha(b):
    return hashlib.sha256(b).hexdigest()


def make_png(color, label=''):
    img = Image.new('RGB', (320, 200), color)
    ImageDraw.Draw(img).text((12, 12), label, fill=(10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


def lane_dict(status='已交卷', seconds=60, events=None, model=None):
    return dict(model=model or arena.DEFAULTS[0], effort='high', status=status, score=80, score_detail=[],
                calls=6, seconds=seconds, events=events if events is not None else ['00:05  run_drc'],
                sch=1, pcb=1, parts=3, nets=2, footprints=3, erc=0, drc=0, open=0, parity=0, warns=0,
                audit_status='complete', passed=False, score_version=1, task_version=1,
                task_id='led-chaser', limit=2700, mode='standard', usage={}, preflight={'ok': True})


def write_previews(folder, side):
    review = folder / f'{side}-review'
    review.mkdir(parents=True, exist_ok=True)
    for kind, col in (('sch', (242, 245, 238)), ('pcb', (205, 232, 214))):
        raw = make_png(col, f'final-{side}-{kind}')
        (review / f'{kind}.png').write_bytes(raw)
        meta = judge.preview_view(kind, judge.fitz.Rect(0, 0, 320, 200), 1.0, 0, 0, 320, 200, None)
        meta.update(png_sha256=sha(raw), png_bytes=len(raw))
        if kind == 'pcb':
            meta['board_sha256'] = sha(b'board-final')
        (review / f'{kind}.view.json').write_text(json.dumps(meta), encoding='utf-8')


def make_round(runs, rid, frames=None, events=None, seconds=(60, 60), title=None, lane_events=None):
    assert Path(arena.RUNS).resolve() != (ROOT / 'Runs').resolve(), 'tests must never write official repo Runs'
    folder = runs / rid
    assert folder.resolve().is_relative_to(Path(arena.RUNS).resolve())
    folder.mkdir(parents=True)
    t = tasks.public_task(tasks.get_task('led-chaser'))
    if title is not None:
        t['title'] = title
    (folder / 'task.json').write_text(json.dumps(
        dict(task=t, brief='R2 浏览器测试题面', mode='standard'), ensure_ascii=False), encoding='utf-8')
    le = lane_events or ['00:05  run_drc', '00:09  pcb_save']
    saved = [lane_dict(seconds=seconds[0], events=le), lane_dict(seconds=seconds[1], model=arena.DEFAULTS[1], events=le)]
    (folder / 'results.json').write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
    for side in 'AB':
        write_previews(folder, side)
    sha_map = {}
    if frames is not None or events is not None:
        sides_seen = set((frames or {}).keys()) | set((events or {}).keys())
        for side in sides_seen:
            rdir = folder / f'{side}-review' / 'replay'
            rdir.mkdir(parents=True, exist_ok=True)
            lines = []
            for item in (frames or {}).get(side, []):
                n = item['frame']
                raw = item['png']
                (rdir / f'{n:06d}.png').write_bytes(raw)
                sha_map[(side, n)] = sha(raw)
                lines.append(json.dumps(dict(
                    t_ms=item['t_ms'], frame=n, kind=item.get('kind', 'pcb'), preview_v=judge.VIEW_VERSION,
                    sha256=sha(raw), bytes=len(raw), file=f'{n:06d}.png'), ensure_ascii=True))
            (rdir / 'frames.jsonl').write_text(('\n'.join(lines) + '\n') if lines else '', encoding='utf-8')
            ev_lines = [json.dumps(e, ensure_ascii=True) for e in (events or {}).get(side, [])]
            (rdir / 'events.jsonl').write_text(('\n'.join(ev_lines) + '\n') if ev_lines else '', encoding='utf-8')
    return folder, sha_map


def write_summary(runs, rid, stopped=False, reason='', message='', sides_extra=None):
    sides = {}
    for s in 'AB':
        sides[s] = dict(frames=0, bytes=0, events=0)
        if (sides_extra or {}).get(s):
            sides[s].update(sides_extra[s])
    doc = dict(v=1, max_bytes=134217728, png_bytes=0, used_bytes=0, stopped=stopped, reason=reason,
               message=message, t_ms=0, sides=sides)
    (runs / rid / 'replay.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')


def http_get(addr, path):
    c = HTTPConnection(addr, timeout=10)
    c.request('GET', path, headers={'Host': addr})
    r = c.getresponse()
    b = r.read()
    st, ct = r.status, r.getheader('Content-Type') or ''
    c.close()
    return st, ct, b


def seek_slider(page, ms):
    page.locator('#replaySeek').evaluate(
        "(el, v) => { el.value = String(v); el.dispatchEvent(new Event('input', {bubbles:true})); }", ms)


def card(side):
    return f'#replayCard{side}'


def expect_card(page, side, frame=None, t_ms=None, state=None):
    loc = page.locator(card(side))
    if frame is not None:
        expect(loc).to_have_attribute('data-frame', str(frame))
    if t_ms is not None:
        expect(loc).to_have_attribute('data-t-ms', str(t_ms))
    if state is not None:
        expect(loc).to_have_attribute('data-state', state)


def seed_all(runs):
    sha_maps = {}
    frames_main = {
        'A': [dict(frame=1, t_ms=10000, kind='pcb', png=make_png((230, 60, 60), 'A10')),
              dict(frame=2, t_ms=12000, kind='sch', png=make_png((245, 240, 190), 'A12S')),
              dict(frame=3, t_ms=30000, kind='pcb', png=make_png((60, 90, 230), 'A30')),
              dict(frame=4, t_ms=40000, kind='pcb', png=make_png((40, 50, 140), 'A40')),
              dict(frame=5, t_ms=45000, kind='sch', png=make_png((230, 170, 90), 'A45S')),
              dict(frame=6, t_ms=50000, kind='pcb', png=make_png((150, 70, 200), 'A50'))],
        'B': [dict(frame=1, t_ms=20000, kind='pcb', png=make_png((60, 200, 90), 'B20')),
              dict(frame=2, t_ms=22000, kind='sch', png=make_png((210, 215, 220), 'B22S')),
              dict(frame=3, t_ms=40000, kind='pcb', png=make_png((40, 170, 150), 'B40')),
              dict(frame=4, t_ms=48000, kind='sch', png=make_png((240, 170, 200), 'B48S')),
              dict(frame=5, t_ms=52000, kind='pcb', png=make_png((30, 60, 110), 'B52'))],
    }
    events_main = {
        'A': [dict(t_ms=2000, type='tool', tool='run_drc', status='started'),
              dict(t_ms=2500, type='milestone', milestone='first_drc_call', tool='run_drc'),
              dict(t_ms=9000, type='tool', tool='run_drc', status='completed', duration_ms=7000),
              dict(t_ms=18000, type='milestone', milestone='first_drc_pass', tool='run_drc'),
              dict(t_ms=56000, type='milestone', milestone='submit')],
        'B': [dict(t_ms=4000, type='milestone', milestone='first_drc_call', tool='run_drc'),
              dict(t_ms=22000, type='tool', tool='pcb_add_track', status='started'),
              dict(t_ms=23000, type='tool', tool='pcb_add_track', status='completed', duration_ms=1000),
              dict(t_ms=60000, type='milestone', milestone='submit')],
    }
    _, sm = make_round(runs, R_MAIN, frames_main, events_main, seconds=(56, 60))
    sha_maps[R_MAIN] = sm
    _, sm2 = make_round(runs, R_TWO,
        {'A': [dict(frame=1, t_ms=5000, kind='pcb', png=make_png((100, 220, 220), 'R2-A5')),
               dict(frame=2, t_ms=15000, kind='pcb', png=make_png((70, 150, 230), 'R2-A15'))],
         'B': [dict(frame=1, t_ms=8000, kind='pcb', png=make_png((220, 200, 80), 'R2-B8'))]},
        {'A': [dict(t_ms=20000, type='milestone', milestone='submit')]}, seconds=(20, 20))
    sha_maps[R_TWO] = sm2
    make_round(runs, R_SAME,
        {'A': [dict(frame=1, t_ms=25000, kind='pcb', png=make_png((210, 80, 80), 'same1')),
               dict(frame=2, t_ms=25000, kind='pcb', png=make_png((80, 80, 230), 'same2'))],
         'B': [dict(frame=1, t_ms=25000, kind='pcb', png=make_png((80, 210, 80), 'sameB'))]},
        {'A': [dict(t_ms=30000, type='milestone', milestone='submit')]}, seconds=(30, 30))
    _, sm_sub = make_round(runs, R_SUBMIT,
        {'A': [dict(frame=1, t_ms=8000, kind='pcb', png=make_png((200, 100, 60), 'pre-submit')),
               dict(frame=2, t_ms=20500, kind='pcb', png=make_png((60, 200, 170), 'close-final'))],
         'B': [dict(frame=1, t_ms=9000, kind='pcb', png=make_png((120, 120, 200), 'B9'))]},
        {'A': [dict(t_ms=20000, type='milestone', milestone='submit')],
         'B': [dict(t_ms=30000, type='milestone', milestone='submit')]}, seconds=(20, 30))
    write_summary(runs, R_SUBMIT, sides_extra={'A': {'submit_ms': 20000}, 'B': {'submit_ms': 30000}})
    sha_maps[R_SUBMIT] = sm_sub
    make_round(runs, R_DEGRADE,
        {'A': [dict(frame=1, t_ms=5000, kind='pcb', png=make_png((180, 140, 60), 'deg1')),
               dict(frame=2, t_ms=10000, kind='pcb', png=make_png((120, 180, 60), 'deg2'))]},
        {'A': [dict(t_ms=4000, type='tool', tool='sch_add_wire', status='started')]}, seconds=(20, 20))
    write_summary(runs, R_DEGRADE, stopped=True, reason='write_error',
                  message='回放快照写入失败，已停止追加快照；最终预览与比赛结果不受影响',
                  sides_extra={'A': {'events_stopped': True, 'events_reason': 'index_corrupt'}})
    make_round(runs, R_OLD, None, None, lane_events=['00:05  run_drc', '00:09  pcb_save'])
    r_noi = make_round(runs, '20261227-110000-000001', None, None)[0]
    (r_noi / 'A-review' / 'pcb.png').unlink()
    make_round(runs, R_NEIGHBOR,
        {'A': [dict(frame=1, t_ms=3000, kind='pcb', png=make_png((90, 90, 240), 'nb'))]},
        {'A': [dict(t_ms=10000, type='milestone', milestone='submit')]})
    make_round(runs, R_XSS,
        {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=make_png((60, 60, 60), 'xss'))]}, None, title=XSS)
    return sha_maps


def main():
    with tempfile.TemporaryDirectory(prefix='r2-ui-') as tmp, patch.multiple(
            arena, RUNS=Path(tmp) / 'runs', PRICING_FILE=Path(tmp) / 'pricing.json'):
        runs = Path(tmp) / 'runs'
        runs.mkdir()
        sha_maps = seed_all(runs)

        with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
            server.address = f'127.0.0.1:{server.server_port}'
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            base_url = 'http://' + server.address
            try:
                # Static page, asset and history/round-review entry checks.
                st, ct, body = http_get(server.address, f'/rounds/{R_MAIN}/replay')
                assert st == 200 and 'text/html' in ct and b'id="replayData"' in body, (st, body[:160])
                st_bad, _, _ = http_get(server.address, '/rounds/not-a-run/replay')
                assert st_bad == 404
                for asset in ('/assets/replay.js', '/assets/replay.css'):
                    sa, _, _ = http_get(server.address, asset)
                    assert sa == 200, (asset, sa)
                st_hist_js, _, hj = http_get(server.address, '/assets/history.js')
                assert st_hist_js == 200 and (b'/replay' in hj), 'history.js must link to /rounds/<run>/replay'

                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    try:
                        page = browser.new_page(viewport={'width': 1440, 'height': 950})
                        page.set_default_timeout(10000)

                        # 1) Initial load: waiting before first frames, zero frame requests at cursor 0, 25s A10/B20.
                        requested_frames = []
                        page.on('request', lambda r: requested_frames.append(r.url) if '/replay/' in r.url and '/frames/' in r.url else None)
                        page.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        expect(page.locator('#replayLegacyBanner')).to_be_hidden()
                        expect(page.locator('#replayNotice')).to_be_hidden()
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        expect_card(page, 'A', state='waiting')
                        expect_card(page, 'B', state='waiting')
                        assert requested_frames == [], ('no frames should be pulled before first frame', requested_frames)

                        seek_slider(page, 25000)
                        expect_card(page, 'A', frame='1', t_ms='10000', state='ready')
                        expect_card(page, 'B', frame='1', t_ms='20000', state='ready')
                        a_src = page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')
                        b_src = page.locator(card('B') + ' img.replay-frame-img').get_attribute('src')
                        assert f'/rounds/{R_MAIN}/replay/A/frames/1.png' in a_src, a_src
                        assert f'/rounds/{R_MAIN}/replay/B/frames/1.png' in b_src, b_src
                        page.wait_for_timeout(400)  # allow debounced neighbor prefetch to settle
                        unique_f = sorted(set(u.split('?')[0] for u in requested_frames))
                        assert len(unique_f) <= 6, ('only current and adjacent frames requested', unique_f)
                        assert not any(u.endswith('/A/frames/6.png') for u in unique_f), unique_f

                        # 2) Kind switching (per-kind selection and pre-first-frame waiting).
                        page.locator('#replayKindSwitch button[data-kind="sch"]').click()
                        expect_card(page, 'A', frame='2', t_ms='12000', state='ready')
                        expect_card(page, 'B', frame='2', t_ms='22000', state='ready')
                        seek_slider(page, 5000)
                        expect_card(page, 'A', state='waiting')
                        expect_card(page, 'B', state='waiting')
                        assert page.locator(card('A') + ' .replay-placeholder').is_visible()
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        expect_card(page, 'A', state='waiting')
                        expect_card(page, 'B', state='waiting')
                        seek_slider(page, 10000)  # exact timestamp equality counts
                        expect_card(page, 'A', frame='1', t_ms='10000', state='ready')
                        expect_card(page, 'B', state='waiting')

                        # Last frame after last frame time (before submit) and after submit.
                        seek_slider(page, 54500)
                        expect_card(page, 'A', frame='6', t_ms='50000', state='ready')
                        expect_card(page, 'B', frame='5', t_ms='52000', state='ready')
                        seek_slider(page, 60000)
                        expect_card(page, 'A', state='submitted')
                        expect_card(page, 'B', state='submitted')

                        # 3) Event jumps and distinct DRC call/pass milestones.
                        page.locator('#replayMilestones button[data-side="A"][data-milestone="first_drc_call"]').click()
                        assert page.locator('#replaySeek').input_value() == '2500'
                        page.locator('#replayMilestones button[data-side="A"][data-milestone="first_drc_pass"]').click()
                        assert page.locator('#replaySeek').input_value() == '18000'
                        page.locator('#replayNextEvent').click()
                        assert int(page.locator('#replaySeek').input_value()) > 18000
                        page.locator('#replayPrevEvent').click()
                        assert page.locator('#replaySeek').input_value() == '18000'
                        page.locator('.replay-event[data-t-ms="22000"]').first.click()
                        assert page.locator('#replaySeek').input_value() == '22000'
                        assert page.locator('#replayTimeLabel').get_attribute('data-ms') == '22000'

                        # 4) Same-millisecond tie-break (later frame number wins).
                        page.goto(f'{base_url}/rounds/{R_SAME}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        seek_slider(page, 25000)
                        expect_card(page, 'A', frame='2', t_ms='25000', state='ready')
                        expect_card(page, 'B', frame='1', t_ms='25000')
                        seek_slider(page, 24999)
                        expect_card(page, 'A', state='waiting')

                        # 5) Hard rule t_ms <= cursor even after submit; terminal frame only from its own timestamp.
                        page.goto(f'{base_url}/rounds/{R_SUBMIT}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        seek_slider(page, 15000)
                        expect_card(page, 'A', frame='1', t_ms='8000', state='ready')
                        expect(page.locator(card('A'))).to_have_attribute('data-terminal', 'false')
                        seek_slider(page, 20000)
                        expect_card(page, 'A', frame='1', t_ms='8000', state='submitted')
                        expect(page.locator(card('A'))).to_have_attribute('data-terminal', 'false')
                        assert '定格末帧' not in page.locator(card('A') + ' .replay-frame-label').text_content()
                        seek_slider(page, 20500)
                        expect_card(page, 'A', frame='2', t_ms='20500', state='submitted')
                        expect(page.locator(card('A'))).to_have_attribute('data-terminal', 'true')
                        assert page.locator(card('A') + ' img.replay-frame-img').is_visible()
                        seek_slider(page, 25000)
                        expect_card(page, 'A', frame='2', t_ms='20500', state='submitted')
                        # Pure selector never returns future frames regardless of submitMs.
                        pure_ok = page.evaluate('''() => {
                          const list = [{frame:1,t_ms:8000},{frame:2,t_ms:20500}];
                          return ReplayCore.selectFrame(list,20000,20000).frame === 1 &&
                                 ReplayCore.selectFrame(list,20500,20000).frame === 2 &&
                                 ReplayCore.selectFrame(list,25000,20000).frame === 2;
                        }''')
                        assert pure_ok, 'pure selectFrame must enforce t_ms <= cursor'

                        # 6) R1 capture failure/degradation notice while preserving captured frames.
                        page.goto(f'{base_url}/rounds/{R_DEGRADE}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        expect(page.locator('#replayNotice')).to_be_visible()
                        assert '回放' in page.locator('#replayNotice').text_content()
                        seek_slider(page, 8000)
                        expect_card(page, 'A', frame='1', t_ms='5000')

                        # 7) Old round: explicit unrecorded banner, only final images and legacy events.
                        legacy_frame_reqs = []
                        page.on('request', lambda r: legacy_frame_reqs.append(r.url) if '/replay/' in r.url and '/frames/' in r.url else None)
                        page.goto(f'{base_url}/history-records', wait_until='domcontentloaded')
                        old_link = page.locator(f'#historyTable a[href="/rounds/{R_OLD}/replay"]')
                        expect(old_link).to_be_visible()
                        expect(old_link).to_have_text('回放')
                        old_link.click()
                        expect(page).to_have_url(f'{base_url}/rounds/{R_OLD}/replay')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        expect(page.locator('#replayLegacyBanner')).to_be_visible()
                        assert '本轮未采集回放' in page.locator('#replayLegacyBanner').text_content()
                        expect(page.locator('#replayPlayBtn')).to_be_disabled()
                        expect(page.locator('#replaySeek')).to_be_disabled()
                        page.locator('#replayKindSwitch button[data-kind="sch"]').click()
                        expect(page.locator(card('A'))).to_have_attribute('data-mode', 'legacy')
                        expect(page.locator(card('A') + ' img.replay-frame-img')).to_be_visible()
                        expect(page.locator(card('A') + ' img.replay-frame-img')).to_have_attribute(
                            'src', __import__('re').compile(rf'.*/rounds/{R_OLD}/previews/A/sch\.png.*'))
                        assert '最终预览' in page.locator(card('A') + ' .replay-frame-label').text_content()
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        expect(page.locator(card('B') + ' img.replay-frame-img')).to_have_attribute(
                            'src', __import__('re').compile(rf'.*/rounds/{R_OLD}/previews/B/pcb\.png.*'))
                        assert 'run_drc' in page.locator('#replayEvents').text_content()
                        page.goto(f'{base_url}/rounds/20261227-110000-000001/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        expect(page.locator(card('A'))).to_have_attribute('data-state', 'legacy')
                        expect(page.locator(card('A'))).to_have_attribute('data-frame', '')
                        expect(page.locator(card('A') + ' .replay-placeholder')).to_contain_text('最终')
                        assert legacy_frame_reqs == [], ('legacy round must not fetch process frames', legacy_frame_reqs)

                        # Round review page entry link to process replay and back.
                        page.goto(f'{base_url}/rounds/{R_OLD}', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        rev_link = page.locator('#roundProcessReplay')
                        expect(rev_link).to_be_visible()
                        expect(rev_link).to_have_attribute('href', f'/rounds/{R_OLD}/replay')
                        rev_link.click()
                        expect(page).to_have_url(f'{base_url}/rounds/{R_OLD}/replay')

                        # 8) XSS escaping in embedded replay data.
                        page.goto(f'{base_url}/rounds/{R_XSS}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        assert page.evaluate('typeof window.__xss') == 'undefined'
                        assert XSS in page.locator('#replayTitle').text_content() or 'script' in page.locator('#replayTitle').text_content()

                        # 9) Late image races on scrub, kind switch and round switch.
                        def install_hold():
                            held, hold_set = [], set()
                            def handler(route):
                                resp = route.fetch()
                                clean_url = route.request.url.split('?')[0]
                                if clean_url in hold_set:
                                    held.append((clean_url, route, resp))
                                else:
                                    route.fulfill(response=resp)
                            page.route('**/replay/*/frames/*', handler)
                            return held, hold_set

                        def flush_held(held):
                            for _, route, resp in held:
                                try:
                                    route.fulfill(response=resp)
                                except Exception:
                                    pass
                            held.clear()
                            page.wait_for_timeout(200)

                        # 9a) Drag scrub race.
                        page.unroute('**/replay/*/frames/*')
                        held, hold_set = install_hold()
                        page.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        expect_card(page, 'A', state='waiting')
                        hold_set.add(f'{base_url}/rounds/{R_MAIN}/replay/A/frames/3.png')
                        seek_slider(page, 30000)
                        for _ in range(60):
                            if held:
                                break
                            page.wait_for_timeout(50)
                        assert held, 'expected frame 3 request to be held'
                        seek_slider(page, 40000)
                        expect_card(page, 'A', frame='4', t_ms='40000')
                        flush_held(held)
                        expect_card(page, 'A', frame='4', t_ms='40000')
                        assert f'/A/frames/4.png' in page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')

                        # 9b) Kind switch race.
                        page.unroute('**/replay/*/frames/*')
                        page.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        held, hold_set = install_hold()
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        hold_set.add(f'{base_url}/rounds/{R_MAIN}/replay/A/frames/3.png')
                        seek_slider(page, 30000)
                        for _ in range(60):
                            if held:
                                break
                            page.wait_for_timeout(50)
                        assert held, 'expected pcb frame 3 request to be held for kind switch test'
                        page.locator('#replayKindSwitch button[data-kind="sch"]').click()
                        expect_card(page, 'A', frame='2', t_ms='12000', state='ready')
                        flush_held(held)
                        expect_card(page, 'A', frame='2', t_ms='12000')
                        assert f'/A/frames/2.png' in page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')
                        assert page.locator(card('A')).get_attribute('data-kind') == 'sch'

                        # 9c) Round switch race (in-page switchRound + prev/next neighbor link).
                        page.unroute('**/replay/*/frames/*')
                        page.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        held, hold_set = install_hold()
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        hold_set.add(f'{base_url}/rounds/{R_MAIN}/replay/A/frames/1.png')
                        seek_slider(page, 10000)
                        for _ in range(60):
                            if held:
                                break
                            page.wait_for_timeout(50)
                        assert held, 'expected round1 frame request to be held for round switch test'
                        page.locator('#replayRoundSelect').select_option(R_TWO)
                        expect(page).to_have_url(f'{base_url}/rounds/{R_TWO}/replay')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        seek_slider(page, 10000)
                        expect_card(page, 'A', frame='1', t_ms='5000')
                        src_two = page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')
                        assert f'/rounds/{R_TWO}/' in src_two, src_two
                        flush_held(held)
                        src_after = page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')
                        assert f'/rounds/{R_TWO}/' in src_after, src_after
                        assert page.evaluate('window.ReplayView.getState().run') == R_TWO
                        # Neighbor link navigation in replay page.
                        nxt = page.locator('#replayNextRound')
                        if nxt.evaluate("el => el.tagName === 'A'"):
                            target_href = nxt.get_attribute('href')
                            nxt.click()
                            expect(page).to_have_url(base_url + target_href)
                            expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.unroute('**/replay/*/frames/*')

                        # 9d) Pending same-frame loads are not restarted on repeated refreshes during playback/scrub.
                        page.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        page.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        seek_slider(page, 10000)
                        expect_card(page, 'A', frame='1', t_ms='10000')
                        held_slow, a3_hits = [], []
                        target_a3 = f'{base_url}/rounds/{R_MAIN}/replay/A/frames/3.png'

                        def slow_handler(route):
                            resp = route.fetch()
                            clean_url = route.request.url.split('?')[0]
                            if clean_url == target_a3:
                                a3_hits.append(clean_url)
                                held_slow.append((route, resp))
                            else:
                                route.fulfill(response=resp)

                        page.route('**/replay/*/frames/*', slow_handler)
                        seek_slider(page, 30000)
                        for _ in range(80):
                            if a3_hits:
                                break
                            page.wait_for_timeout(25)
                        assert len(a3_hits) == 1, a3_hits
                        # Many refreshes while same frame response is still pending must not rebuild preloader.
                        page.evaluate("""() => {
                          for (let ms = 30000; ms < 32000; ms += 61) ReplayView.seek(ms);
                        }""")
                        page.evaluate('ReplayView.play()')
                        page.wait_for_timeout(350)
                        page.evaluate('ReplayView.pause()')
                        page.wait_for_timeout(200)
                        for route, resp in held_slow:
                            try:
                                route.fulfill(response=resp)
                            except Exception:
                                pass
                        held_slow.clear()
                        assert len(a3_hits) == 1, ('pending frame re-requested on refreshes', len(a3_hits))
                        expect_card(page, 'A', frame='3', t_ms='30000')
                        assert '/A/frames/3.png' in page.locator(card('A') + ' img.replay-frame-img').get_attribute('src')
                        page.unroute('**/replay/*/frames/*')

                        # 9e) 390px mobile viewport never overflows horizontally (boot, seek, kind, round switch).
                        mobile = browser.new_page(viewport={'width': 390, 'height': 844})
                        mobile.set_default_timeout(10000)
                        mobile.goto(f'{base_url}/rounds/{R_SUBMIT}/replay', wait_until='domcontentloaded')
                        expect(mobile.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        mobile.evaluate("ReplayView.setKind('pcb')")
                        seek_slider(mobile, 20000)
                        expect_card(mobile, 'A', frame='1', t_ms='8000', state='submitted')
                        seek_slider(mobile, 20500)
                        expect_card(mobile, 'A', frame='2', t_ms='20500', state='submitted')
                        mobile.evaluate(f"ReplayView.switchRound('{R_MAIN}')")
                        expect(mobile.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        seek_slider(mobile, 25000)
                        expect_card(mobile, 'A', state='ready')
                        for url_suffix in (f'/rounds/{R_OLD}/replay',):
                            assert mobile.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), (
                                'mobile overflow on', 'main', mobile.evaluate('document.documentElement.scrollWidth'))
                        mobile.goto(f'{base_url}/rounds/{R_OLD}/replay', wait_until='domcontentloaded')
                        expect(mobile.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        assert mobile.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), (
                            'mobile overflow on legacy', mobile.evaluate('document.documentElement.scrollWidth'))
                        mobile.close()

                        # 10) Playback pause/play and speed changes using deterministic fake clock.
                        ctx = browser.new_context(viewport={'width': 1440, 'height': 950})
                        pg = ctx.new_page()
                        pg.set_default_timeout(10000)
                        pg.clock.install()
                        pg.goto(f'{base_url}/rounds/{R_MAIN}/replay', wait_until='domcontentloaded')
                        expect(pg.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                        pg.locator('#replayKindSwitch button[data-kind="pcb"]').click()
                        pg.evaluate('window.ReplayView.seek(10000)')
                        expect_card(pg, 'A', frame='1', t_ms='10000')
                        pg.locator('#replaySpeed').select_option('4')
                        pg.locator('#replayPlayBtn').click()
                        expect(pg.locator('#replayPlayBtn')).to_have_attribute('aria-pressed', 'true')
                        pg.clock.run_for(1000)
                        c1 = pg.evaluate('window.ReplayView.getState().cursorMs')
                        d1 = c1 - 10000
                        assert 3500 <= d1 <= 4400, ('4x speed advance over ~1s', d1)
                        pg.locator('#replaySpeed').select_option('0.5')
                        c_before = pg.evaluate('window.ReplayView.getState().cursorMs')
                        pg.clock.run_for(1000)
                        d2 = pg.evaluate('window.ReplayView.getState().cursorMs') - c_before
                        assert 380 <= d2 <= 650, ('0.5x speed advance over ~1s', d2)
                        pg.locator('#replayPlayBtn').click()
                        expect(pg.locator('#replayPlayBtn')).to_have_attribute('aria-pressed', 'false')
                        v_pause = int(pg.locator('#replaySeek').input_value())
                        pg.clock.run_for(2000)
                        assert int(pg.locator('#replaySeek').input_value()) == v_pause
                        # Play to end holds submitted terminal frames and stops.
                        pg.locator('#replaySpeed').select_option('4')
                        pg.locator('#replayPlayBtn').click()
                        pg.clock.run_for(25000)
                        assert pg.evaluate('window.ReplayView.getState().playing') is False
                        dur = pg.evaluate('window.ReplayView.getState().durationMs')
                        assert pg.evaluate('window.ReplayView.getState().cursorMs') == dur
                        expect_card(pg, 'A', state='submitted')
                        expect_card(pg, 'B', state='submitted')
                        ctx.close()

                        page.close()
                    finally:
                        browser.close()
            finally:
                server.shutdown()
    print('R2 REPLAY UI PASS', flush=True)


if __name__ == '__main__':
    main()
