"""Playwright desktop/390px tests for V2-03 batch 3 UI (pure synthetic temp data)."""
import json
import shutil
import sys
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import judge
import judge_v2
import tasks
import arena
from _v2_fixtures import BASE_GROUPS, make_case, write_netlist, write_reports, drc_item, seg_xml

self_txt = Path(__file__).read_text('utf-8')
assert ('Ru' + 'ns' + chr(47)) not in self_txt and ('Ru' + 'ns' + chr(92)) not in self_txt

from playwright.sync_api import sync_playwright, expect

XSS_TEXT = '<img src="x" onerror="window.__xss=1">'


def lane_from_v2_result(side, model, res, note_extra=None):
    counts = res.get('functional_summary', {})
    return dict(
        model=model, effort='high', status='已交卷', task_id='led-chaser', task_version=1, score_version=2,
        score=res['score'], raw_score=res['raw_score'], score_caps=res['score_caps'],
        functional_checks=res['functional_checks'], score_detail=res['score_detail'],
        passed=res['passed'], passed_reasons=res['passed_reasons'], audit_status=res['audit_status'],
        calls=5, events=['pcb_save'], seconds=300, sch=1700000000000, pcb=1700000000000, usage={},
        erc=0, drc=1 if side == 'A' else 0, open=0, parity=0, footprints=20, parts=20, nets=17 if side == 'B' else 15,
        mode='standard', limit=2700, message=note_extra or '',
    )


tmp_obj = tempfile.TemporaryDirectory()
if True:
    tmp = Path(tmp_obj.name)
    runs_root = tmp / 'history_root'
    runs_root.mkdir()

    # Build V2 round A (wrong reset + proven power-ground cross -> caps 49/59/79) and B (qualified 100 pass).
    # A uses make_case with extra crossing segments on F.Cu for +5V and GND.
    fA, rA = make_case(tmp, 'v2_A', extra_segments=[
        seg_xml('ps-a', 100, 105, 120, 105, '+5V'),
        seg_xml('ps-b', 110, 95, 110, 115, 'GND'),
    ])
    gb = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    gb[1] += ' U2.15'; gb.append('U2.1')
    write_netlist(rA, gb)
    write_reports(rA, drc_v=[drc_item('tracks_crossing', (110, 105), ['ps-a', 'ps-b'], desc='cross')])
    resA = judge_v2.score_v2(fA, rA, {})
    assert resA['applied_cap'] == 49 and resA['score'] == 49 and resA['passed'] is False

    fB, rB = make_case(tmp, 'v2_B')
    resB = judge_v2.score_v2(fB, rB, {})
    assert resB['score'] == 100 and resB['passed'] is True

    mVA, mVB = 'model-v-a', 'model-v-b'
    v2_lanes = [lane_from_v2_result('A', mVA, resA), lane_from_v2_result('B', mVB, resB)]
    # Add model-controlled HTML injection markers in functional rule and cap reason to verify escaping.
    v2_lanes[0]['functional_checks'] = [dict(r) for r in v2_lanes[0]['functional_checks']]
    for r in v2_lanes[0]['functional_checks']:
        if r['rule'] == 'reset_feedback':
            r['actual'] = r['actual'] + '；模型标签 ' + XSS_TEXT
    v2_lanes[0]['score_caps'] = [dict(c, reasons=list(c['reasons']) + [XSS_TEXT]) for c in v2_lanes[0]['score_caps']]

    run_v2_id = '20261226-130000-000101'
    run_v2 = runs_root / run_v2_id
    run_v2.mkdir()
    (run_v2 / 'results.json').write_text(json.dumps(v2_lanes, ensure_ascii=False, indent=2), encoding='utf-8')
    (run_v2 / 'task.json').write_text(json.dumps({'task': tasks.public_task(tasks.get_task('led-chaser')),
                                                  'brief': 'synthetic brief', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    arena.write_report(run_v2, v2_lanes)

    # V1 round with SAME models/mode/limit so only score_version differs -> separate leaderboard rows.
    v1_detail = [dict(group=g, name=g + ' 子项', got=mx, max=mx, ok=True, note='V1 旧规则明细') for g, mx in judge.GROUP_MAX.items()]
    v1_lanes = []
    for m, sc in ((mVA, 96), (mVB, 88)):
        v1_lanes.append(dict(
            model=m, effort='high', status='已交卷', task_id='led-chaser', task_version=1, score_version=1,
            score=sc, score_detail=v1_detail, passed=False, audit_status='complete',
            calls=5, events=[], seconds=300, sch=1, pcb=1, usage={}, erc=0, drc=3, open=0, parity=0,
            footprints=20, parts=20, nets=17, mode='standard', limit=2700, groups={},
        ))
    run_v1_id = '20261226-130000-000102'
    run_v1 = runs_root / run_v1_id
    run_v1.mkdir()
    (run_v1 / 'results.json').write_text(json.dumps(v1_lanes, ensure_ascii=False, indent=2), encoding='utf-8')
    (run_v1 / 'task.json').write_text(json.dumps({'task': tasks.public_task(tasks.get_task('led-chaser')),
                                                  'brief': 'b', 'mode': 'standard'}, ensure_ascii=False), encoding='utf-8')
    (run_v1 / '自动评审.md').write_text('# 旧 V1 报告\n电路/34\n', encoding='utf-8')

    # Missing-detail V2 round: only final scores kept, score_detail absent -> never fabricate 0 groups.
    run_nd_id = '20261226-130000-000103'
    run_nd = runs_root / run_nd_id
    run_nd.mkdir()
    nd_lanes = []
    for src_s in v2_lanes:
        s2 = {k: v for k, v in src_s.items() if k != 'score_detail'}
        nd_lanes.append(s2)
    nd_lanes[0].update(passed=False, passed_reasons=[])
    nd_lanes[1].update(passed=True, audit_status='failed', passed_reasons=[])
    arena.write_report(run_nd, nd_lanes)
    incomplete_report = (run_nd / '自动评审.md').read_text(encoding='utf-8')
    assert incomplete_report.count('未保存具体原因') == 2 and 'passed=True' not in incomplete_report
    (run_nd / 'results.json').write_text(json.dumps(nd_lanes, ensure_ascii=False), encoding='utf-8')
    (run_nd / '自动评审.md').write_text('缺明细旧报告\n', encoding='utf-8')

    protected_before = {p.relative_to(runs_root): p.read_bytes() for p in runs_root.rglob('*') if p.is_file()}

    server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

base_url = 'http://' + server.address
try:
    with patch.multiple(arena, RUNS=runs_root, PRICING_FILE=tmp / 'pricing.json', busy=False), \
         sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            for width, height, label in ((1440, 1000, 'desktop'), (390, 844, 'mobile390')):
                ctx = browser.new_context(viewport={'width': width, 'height': height})
                page = ctx.new_page()
                page.set_default_timeout(12000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))

                # 1. V2 read-only recap page from real backend.
                page.goto(base_url + '/rounds/' + run_v2_id, wait_until='domcontentloaded')
                expect(page.locator('#roundMeta')).to_contain_text('评分 v2')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                expect(page.locator('#compareGroupsTable tbody tr').nth(0)).to_contain_text('电路功能')
                expect(page.locator('#compareGroupsTable tbody tr').nth(5)).to_contain_text('工程验证')
                assert '30' in page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(1).text_content()
                expect(page.locator('#compareScoreLead')).to_contain_text('原始分')
                h3_txt = page.locator('#compareGroupsTable').evaluate("el => el.closest('.compare-table-card').querySelector('h3').textContent")
                assert ('六' in h3_txt) or ('6' in h3_txt), h3_txt

                extra_a = page.locator('.round-score-card[data-side="A"] .round-v2-extra')
                expect(extra_a).to_be_visible()
                for tok in ('最终分', '原始分', '49', '59', '79', '五拍', 'U2.1', 'U2.15'):
                    expect(extra_a).to_contain_text(tok)
                # V2 detail rows from real score_v2 (47 items); V2 info uses ul/li so row count exact.
                assert page.locator('.round-score-card[data-side="A"] .round-score-table tbody tr').count() == 47
                assert page.evaluate('window.__xss || 0') == 0
                assert page.locator('img[src="x"]').count() == 0
                assert '<img' in extra_a.text_content()  # marker rendered as text, never HTML
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # 2. V1 recap stays V1 (5 groups, no V2 extras).
                page.goto(base_url + '/rounds/' + run_v1_id, wait_until='domcontentloaded')
                expect(page.locator('#roundMeta')).to_contain_text('评分 v1')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(5)
                assert page.locator('.round-v2-extra').count() == 0
                assert page.locator('.round-score-card[data-side="A"] .round-score-table tbody tr').count() == 5
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # 3. Missing-detail V2 round never fabricates 0 subscores.
                page.goto(base_url + '/rounds/' + run_nd_id, wait_until='domcontentloaded')
                expect(page.locator('#compareGroupsTable tbody tr')).to_have_count(6)
                cell0 = page.locator('#compareGroupsTable tbody tr').nth(0).locator('td').nth(1).text_content()
                assert '—' in cell0 and '0 /' not in cell0, cell0
                expect(page.locator('#roundScoreDetail')).to_contain_text('未保存逐项评分明细')
                expect(page.locator('#roundScoreDetail')).to_contain_text('未保存具体原因')
                assert page.locator('#roundScoreDetail .round-score-table').count() == 0
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # 4. Mixed-version leaderboard: separate rows per score_version, labeled.
                page.goto(base_url + '/leaderboard', wait_until='domcontentloaded')
                expect(page.locator('#statsTable tbody tr')).to_have_count(4)
                sv_vals = page.locator('#statsTable tbody tr').evaluate_all("trs => trs.map(t => t.getAttribute('data-score-version'))")
                assert sorted(sv_vals) == ['1', '1', '2', '2'], sv_vals
                expect(page.locator('#statsTable')).to_contain_text('评分 v1')
                expect(page.locator('#statsTable')).to_contain_text('评分 v2')
                page.goto(base_url + '/history-records', wait_until='domcontentloaded')
                expect(page.locator('#historyTable tbody tr')).to_have_count(3)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), label

                # 5. Live arena /state driven V2 score modal & V1 score modal.
                with patch.multiple(arena, run_dir=run_v2, lanes=v2_lanes, busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.wait_for_selector('#laneCards .score-btn:not([disabled]), .score-btn:not([disabled])', timeout=10000)
                    # Use first visible enabled score button in card list.
                    btns = page.locator('.score-btn:not([disabled])')
                    assert btns.count() >= 2, btns.count()
                    btns.nth(0).click()
                    expect(page.locator('#scoreModal')).to_be_visible()
                    expect(page.locator('#scoreModal .score-group')).to_have_count(6)
                    sb = page.locator('#scoreBody')
                    for tok in ('最终分', '原始分', '上限', '五拍', 'U2.1', 'U2.15'):
                        expect(sb).to_contain_text(tok)
                    assert page.locator('#scoreBody .v2-caps-box').count() == 1
                    assert page.evaluate('window.__xss || 0') == 0 and page.locator('#scoreBody img[src="x"]').count() == 0
                    box = page.locator('#scoreModal').bounding_box()
                    assert box and box['width'] <= width + 1, (width, box)
                    page.evaluate("document.getElementById('scoreModal').close()")

                no_reason = dict(v2_lanes[0], passed=False, passed_reasons=[])
                with patch.multiple(arena, run_dir=run_v2, lanes=[no_reason, v2_lanes[1]], busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.locator('.score-btn:not([disabled])').first.click()
                    expect(page.locator('#scoreBody')).to_contain_text('未保存具体原因')

                with patch.multiple(arena, run_dir=run_v1, lanes=v1_lanes, busy=False):
                    page.goto(base_url + '/arena', wait_until='domcontentloaded')
                    page.wait_for_selector('.score-btn:not([disabled])', timeout=10000)
                    page.locator('.score-btn:not([disabled])').nth(0).click()
                    expect(page.locator('#scoreModal')).to_be_visible()
                    expect(page.locator('#scoreModal .score-group')).to_have_count(5)
                    assert page.locator('#scoreBody .v2-caps-box').count() == 0

                assert errors == [], (label, errors)
                ctx.close()
            print('BROWSER V2/V1 RECAP, MODAL, LEADERBOARD DESKTOP+390 PASS')
        finally:
            browser.close()
finally:
    server.shutdown()

try:
    for rel_p, b in protected_before.items():
        assert (runs_root / rel_p).read_bytes() == b, ('file modified during read-only page views', str(rel_p))
finally:
    tmp_obj.cleanup()

print('PASS')
