"""Playwright desktop/390px tests for unified V2 UI and legacy archive isolation."""
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import judge_v2
import tasks
import arena
from _v2_fixtures import BASE_GROUPS, make_case, write_netlist, write_reports, drc_item, seg_xml
from _v2_task_fixtures import make_task_case, write_task_pcb

self_txt = Path(__file__).read_text('utf-8')
assert ('Ru' + 'ns' + chr(47)) not in self_txt and ('Ru' + 'ns' + chr(92)) not in self_txt

from playwright.sync_api import sync_playwright, expect

XSS_TEXT = '<img src="x" onerror="window.__xss=1">'


def lane_from_res(task_id, model, res, *, mode='standard', limit=2700, effort='high'):
    t = tasks.get_task(task_id)
    return dict(
        model=model, effort=effort, status='已交卷', task_id=task_id, task_version=1, score_version=3,
        project=t['project'], score=res['score'], raw_score=res['raw_score'], score_caps=res['score_caps'],
        functional_checks=res['functional_checks'], score_detail=res['score_detail'], scope_note=res['scope_note'],
        passed=res['passed'], passed_reasons=res['passed_reasons'], audit_status=res['audit_status'],
        calls=5, events=['pcb_save'], seconds=300, sch=1, pcb=1, usage={},
        erc=0, drc=0 if res['passed'] else 1, open=0 if res['passed'] else 1, parity=0,
        footprints=t['parts'], parts=t['parts'], nets=res.get('functional_summary', {}).get('matched_nets', t['nets']),
        mode=mode, limit=limit, message='',
    )


tmp_obj = tempfile.TemporaryDirectory()
server = None
try:
    tmp = Path(tmp_obj.name)
    runs_root = tmp / 'history_root'
    runs_root.mkdir()

    fA, rA = make_case(tmp, 'v2_A', extra_segments=[
        seg_xml('ps-a', 100, 105, 120, 105, '+5V'),
        seg_xml('ps-b', 110, 95, 110, 115, 'GND'),
    ])
    gb = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    gb[1] += ' U2.15'
    gb.append('U2.1')
    write_netlist(rA, gb)
    write_reports(rA, drc_v=[drc_item('tracks_crossing', (110, 105), ['ps-a', 'ps-b'], desc='cross')])
    resA = judge_v2.score_v2(fA, rA, {})
    assert resA['applied_cap'] == 49 and resA['score'] == 49 and resA['passed'] is False
    fB, rB = make_case(tmp, 'v2_B')
    resB = judge_v2.score_v2(fB, rB, {})
    assert resB['score'] == 100 and resB['passed'] is True

    mVA, mVB = 'model-v-a', 'model-v-b'
    v2_lanes = [lane_from_res('led-chaser', mVA, resA), lane_from_res('led-chaser', mVB, resB)]
    v2_lanes[0]['functional_checks'] = [dict(r) for r in v2_lanes[0]['functional_checks']]
    for r in v2_lanes[0]['functional_checks']:
        if r['rule'] == 'reset_feedback':
            r['actual'] += '；模型标签 ' + XSS_TEXT
    v2_lanes[0]['score_caps'] = [dict(c, reasons=list(c['reasons']) + [XSS_TEXT]) for c in v2_lanes[0]['score_caps']]

    run_v2_id = '20261226-130000-000101'
    run_v2 = runs_root / run_v2_id
    run_v2.mkdir()
    (run_v2 / 'results.json').write_text(json.dumps(v2_lanes, ensure_ascii=False), encoding='utf-8')
    (run_v2 / 'task.json').write_text(json.dumps({'task': tasks.public_task(tasks.get_task('led-chaser')),
                                                  'brief': 'synthetic brief', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    arena.write_report(run_v2, v2_lanes)

    # Legacy score_version=1 archive round (must never enter leaderboard stats or be recomputed).
    legacy_detail = [dict(group=g, name='旧分项', got=mx, max=mx, ok=True, note='legacy') for g, mx in
                     [('电路连接', 34), ('元件与封装', 10), ('原理图可读性', 20), ('PCB', 24), ('验证', 12)]]
    legacy_lanes = []
    for m, sc in ((mVA, 96), (mVB, 88)):
        legacy_lanes.append(dict(
            model=m, effort='high', status='已交卷', task_id='led-chaser', task_version=1, score_version=1,
            score=sc, score_detail=legacy_detail, passed=True, audit_status='complete',
            calls=5, events=[], seconds=300, sch=1, pcb=1, usage={}, erc=0, drc=0, open=0, parity=0,
            footprints=20, parts=20, nets=17, mode='standard', limit=2700, groups={}))
    run_leg_id = '20261226-130000-000102'
    run_leg = runs_root / run_leg_id
    run_leg.mkdir()
    (run_leg / 'results.json').write_text(json.dumps(legacy_lanes, ensure_ascii=False), encoding='utf-8')
    (run_leg / 'task.json').write_text(json.dumps({'task': tasks.public_task(tasks.get_task('led-chaser')),
                                                   'brief': 'b', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    (run_leg / '自动评审.md').write_text('# 历史自动报告（保留不改）\n', encoding='utf-8')

    # Non-chaser V2 timer round: functional rules exist, five-step UI must not appear.
    t_timer = tasks.get_task('timer-led')
    tj = t_timer['judge']
    ftA, rtA = make_task_case(tmp, 'timer-led', 'timerA')
    ftB, rtB = make_task_case(tmp, 'timer-led', 'timerB')
    write_task_pcb(ftB, tj.spec, positions={'J1': (110, 100), 'U1': (111, 100), 'D1': (152, 100)})
    rtA_dict = tj._score(ftA, rtA, {}, project='Timer')
    rtB_dict = tj._score(ftB, rtB, {}, project='Timer')
    assert rtA_dict['passed'] and not rtB_dict['passed']
    timer_lanes = [lane_from_res('timer-led', 'model-t-a', rtA_dict, mode='standard', limit=1500),
                   lane_from_res('timer-led', 'model-t-b', rtB_dict, mode='standard', limit=1500)]
    run_t_id = '20261226-130000-000104'
    run_t = runs_root / run_t_id
    run_t.mkdir()
    (run_t / 'results.json').write_text(json.dumps(timer_lanes, ensure_ascii=False), encoding='utf-8')
    (run_t / 'task.json').write_text(json.dumps({'task': tasks.public_task(t_timer), 'brief': 'timer brief',
                                                 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    arena.write_report(run_t, timer_lanes)
    timer_report = (run_t / '自动评审.md').read_text(encoding='utf-8')
    assert '五拍' not in timer_report and '功能规则核对' in timer_report and '电路功能/30' in timer_report

    # Missing-detail V2 round.
    run_nd_id = '20261226-130000-000103'
    run_nd = runs_root / run_nd_id
    run_nd.mkdir()
    nd_lanes = [{k: v for k, v in src.items() if k != 'score_detail'} for src in v2_lanes]
    nd_lanes[0].update(passed=False, passed_reasons=[])
    nd_lanes[1].update(passed=True, audit_status='failed', passed_reasons=[])
    arena.write_report(run_nd, nd_lanes)
    (run_nd / 'results.json').write_text(json.dumps(nd_lanes, ensure_ascii=False), encoding='utf-8')
    (run_nd / '自动评审.md').write_text('缺明细既有报告\n', encoding='utf-8')

    arena.history_cache['key'] = None
    arena.score_cache.clear()
    with patch.multiple(arena, RUNS=runs_root, PRICING_FILE=tmp / 'pricing.json', busy=False):
        h = arena.build_history()
        assert len(h['stats']) == 4, h['stats']  # only V2 timer (2) + V2 chaser (2) models, legacy excluded
        leg_round = next(r for r in h['rounds'] if r['run'] == run_leg_id)
        assert leg_round['archive_only'] and leg_round['reason'] == 'unscored' and not leg_round['counted']
        assert leg_round['lanes'][0]['score_counted'] is False and leg_round['lanes'][0]['audit_status'] == 'archive'
        assert all(v[0] is None for v in leg_round['lanes'][0]['groups'].values())
    arena.history_cache['key'] = None

    protected_before = {p.relative_to(runs_root): p.read_bytes() for p in runs_root.rglob('*') if p.is_file()}
    server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    base_url = 'http://' + server.address
    with patch.multiple(arena, RUNS=runs_root, PRICING_FILE=tmp / 'pricing.json', busy=False), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            for width, height, label in ((1440, 1000, 'desktop'), (390, 844, 'mobile390')):
                ctx = browser.new_context(viewport={'width': width, 'height': height})
                page = ctx.new_page()
                page.set_default_timeout(12000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))

                page.goto(base_url + '/rounds/' + run_v2_id, wait_until='domcontentloaded')
                expect(page.locator('#roundMeta')).to_contain_text('评分 v3')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                expect(page.locator('#compareGroupsTable tbody tr').nth(0)).to_contain_text('电路功能')
                expect(page.locator('#compareGroupsTable tbody tr').nth(5)).to_contain_text('工程验证')
                expect(page.locator('#compareScoreLead')).to_contain_text('原始分')
                extra_a = page.locator('.round-score-card[data-side="A"] .round-v2-extra')
                for tok in ('最终分', '原始分', '49', '59', '79', '五拍', 'U2.1', 'U2.15'):
                    expect(extra_a).to_contain_text(tok)
                assert page.evaluate('window.__xss || 0') == 0 and page.locator('img[src="x"]').count() == 0
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # Non-chaser recap: six groups and functional rules, never five-beat UI.
                page.goto(base_url + '/rounds/' + run_t_id, wait_until='domcontentloaded')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                body_text = page.locator('#roundScoreDetail').text_content()
                assert '五拍' not in body_text, body_text
                expect(page.locator('#roundScoreDetail')).to_contain_text('功能规则核对')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # Legacy archive recap: archive notice, six null group rows, no old five groups, no V2 extras.
                page.goto(base_url + '/rounds/' + run_leg_id, wait_until='domcontentloaded')
                expect(page.locator('#roundMeta')).to_contain_text('历史档案（不计分）')
                expect(page.locator('#roundVerdictText')).to_contain_text('历史档案')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                for tr in page.locator('#compareGroupsTable tbody tr').all():
                    assert '—' in tr.text_content()
                assert '电路连接' not in page.locator('#roundScoreDetail').text_content()
                expect(page.locator('#roundScoreDetail')).to_contain_text('历史档案（不计分）')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # Missing-detail V2 round never fabricates 0 groups.
                page.goto(base_url + '/rounds/' + run_nd_id, wait_until='domcontentloaded')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                cell0 = page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(1).text_content()
                assert '—' in cell0 and '0 /' not in cell0
                expect(page.locator('#roundScoreDetail')).to_contain_text('未保存逐项评分明细')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # Leaderboard excludes legacy; history shows archive rows.
                page.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                expect(page.locator('#mainContent')).to_have_attribute('aria-busy', 'false')
                group_opts = page.locator('#boardGroupSelect option').evaluate_all('opts => opts.map(o => o.value)')
                assert group_opts
                sv_vals = []
                for gk in group_opts:
                    page.locator('#boardGroupSelect').select_option(gk)
                    cur_sv = page.locator('#statsTable tbody tr[data-group-key], #observeTable tbody tr[data-group-key]').evaluate_all(
                        "trs => trs.filter(t => t.getClientRects().length > 0).map(t => t.getAttribute('data-score-version'))")
                    assert cur_sv and all(v == '3' for v in cur_sv), (gk, cur_sv)
                    sv_vals.extend(cur_sv)
                assert sv_vals == ['3', '3', '3', '3'], sv_vals
                page.goto(base_url + '/history-records', wait_until='domcontentloaded')
                expect(page.locator('#historyTable tbody tr')).to_have_count(4)
                expect(page.locator('#historyTable')).to_contain_text('历史档案（不计分）')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # Live arena V2 modal and non-chaser modal without five-beat.
                with patch.multiple(arena, run_dir=run_v2, lanes=v2_lanes, busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.wait_for_selector('.score-btn:not([disabled])', timeout=10000)
                    page.locator('.score-btn:not([disabled])').nth(0).click()
                    expect(page.locator('#scoreModal')).to_be_visible()
                    expect(page.locator('#scoreModal .score-group')).to_have_count(6)
                    for tok in ('最终分', '原始分', '上限', '五拍', 'U2.1', 'U2.15'):
                        expect(page.locator('#scoreBody')).to_contain_text(tok)
                    assert page.evaluate('window.__xss || 0') == 0
                    page.evaluate("document.getElementById('scoreModal').close()")

                with patch.multiple(arena, run_dir=run_t, lanes=timer_lanes, busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.wait_for_selector('.score-btn:not([disabled])', timeout=10000)
                    page.locator('.score-btn:not([disabled])').nth(0).click()
                    expect(page.locator('#scoreBody')).to_contain_text('功能规则核对说明')
                    assert '五拍' not in page.locator('#scoreBody').text_content()
                    page.evaluate("document.getElementById('scoreModal').close()")

                with patch.multiple(arena, run_dir=run_leg, lanes=legacy_lanes, busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    expect(page.locator('#verdictBar')).to_contain_text('历史档案')

                assert errors == [], (label, errors)
                ctx.close()
            print('BROWSER UNIFIED V2 + ARCHIVE PASS')
        finally:
            browser.close()
finally:
    if server is not None:
        server.shutdown()

for rel_p, b in protected_before.items():
    assert (runs_root / rel_p).read_bytes() == b, ('file modified during read-only page views', str(rel_p))
tmp_obj.cleanup()
print('PASS')
