"""Offline tests for V2-03 trusted ignored-check baseline and ChaserV2Judge adapter (batch 3A)."""
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

import judge
import judge_v2
from _v2_fixtures import make_case, write_reports, write_netlist, drc_item

ERC_IGNORED = ['footprint_filter', 'four_way_junction', 'simulation_model_issue', 'single_global_label']
DRC_IGNORED = [
    'footprint_filters_mismatch', 'footprint_type_mismatch', 'missing_courtyard',
    'track_not_centered_on_via', 'tuning_profile_track_geometries',
]


def baseline_report_ignored(review):
    write_reports(
        review,
        erc_extra={'ignored_checks': [{'key': k, 'description': 'default ignored'} for k in sorted(ERC_IGNORED)]},
        drc_extra={'ignored_checks': [{'key': k, 'description': 'default ignored'} for k in sorted(DRC_IGNORED)]},
    )


with tempfile.TemporaryDirectory() as td:
    # 1. Bundled reference carries trusted ignored_checks baseline inside src (never reads work/).
    ref = judge_v2.load_rule_reference()
    assert ref and 'work' not in str(judge_v2.RULE_REFERENCE_PATH)
    ign = ref.get('starter_ignored_checks')
    assert isinstance(ign, dict) and sorted(ign.get('erc', [])) == sorted(ERC_IGNORED), ign
    assert sorted(ign.get('drc', [])) == sorted(DRC_IGNORED), ign

    # Default ignored checks matching baseline pass rule check even without starter_review directory.
    f1, r1 = make_case(td, 'baseline_ignored_ok')
    baseline_report_ignored(r1)
    res1 = judge_v2.score_v2(f1, r1, {})
    assert res1['rule_status'] == 'ok' and res1['passed'] is True and res1['score'] == 100, res1['rule_check']

    # Ignoring fewer checks than default (empty ignored_checks) is stricter and still ok (already covered by make_case default).

    # 2. Any extra ignored_checks key beyond default baseline -> degraded, passed=False, audit complete (confirmed violation).
    f2, r2 = make_case(td, 'extra_drc_ignored')
    baseline_report_ignored(r2)
    doc = json.loads((r2 / 'drc.json').read_text('utf-8'))
    doc['ignored_checks'].append({'key': 'clearance', 'description': 'tampered ignore'})
    (r2 / 'drc.json').write_text(json.dumps(doc), encoding='utf-8')
    res2 = judge_v2.score_v2(f2, r2, {})
    assert res2['rule_status'] == 'degraded' and res2['passed'] is False, res2['rule_check']
    assert res2['audit_status'] == 'complete'
    assert any('clearance' in s for s in res2['rule_check']['issues']), res2['rule_check']

    f2e, r2e = make_case(td, 'extra_erc_ignored')
    baseline_report_ignored(r2e)
    edoc = json.loads((r2e / 'erc.json').read_text('utf-8'))
    edoc['ignored_checks'].append({'key': 'pin_not_connected', 'description': 'tampered erc ignore'})
    (r2e / 'erc.json').write_text(json.dumps(edoc), encoding='utf-8')
    res2e = judge_v2.score_v2(f2e, r2e, {})
    assert res2e['rule_status'] == 'degraded' and res2e['passed'] is False, res2e['rule_check']

    # 3. Rule unknown -> audit_status='failed' (not complete), never counted as verified pass.
    f3, r3 = make_case(td, 'rule_unknown_audit')
    pro = json.loads((f3 / 'Chase.kicad_pro').read_text('utf-8'))
    pro['board']['design_settings']['rule_severities'] = {'unseen_check_2099': 'warning'}
    (f3 / 'Chase.kicad_pro').write_text(json.dumps(pro), encoding='utf-8')
    res3 = judge_v2.score_v2(f3, r3, {})
    assert res3['rule_status'] == 'unknown' and res3['passed'] is False and res3['audit_status'] == 'failed', res3

    # 4. ChaserV2Judge four-method adapter interface and metadata propagation.
    j2 = judge_v2.JUDGE
    assert j2.score_version == 2
    for m in ('preview', 'netlist', 'audit', 'score'):
        assert callable(getattr(j2, m, None)), m

    with patch.object(judge, 'preview', return_value=True) as p_prev:
        assert j2.preview('cli', Path('f'), Path('r'), 'pcb', project='Chase') is True
        p_prev.assert_called_once()
    with patch.object(judge, 'netlist', return_value={'nets': 17}) as p_net:
        assert j2.netlist('cli', Path('f'), Path('r'), project='Chase')['nets'] == 17
        p_net.assert_called_once()

    f_ok, r_ok = make_case(td, 'judge_score_ok')
    st = {'passed': False, 'score_version': 2}
    sc, det = j2.score(f_ok, r_ok, st, project='Chase')
    assert sc == 100 and sum(i['max'] for i in det) == 100
    assert st['passed'] is True and st['audit_status'] == 'complete' and st['raw_score'] == 100
    assert len(st['score_caps']) == 0 and len(st['functional_checks']) == 11

    # Incomplete evidence never turns into passed even if caller state had passed=True.
    f_inc, r_inc = make_case(td, 'judge_score_incomplete')
    (r_inc / 'drc.json').unlink()
    st_inc = {'passed': True, 'score_version': 2, 'audit_status': 'complete'}
    sc_inc, det_inc = j2.score(f_inc, r_inc, st_inc, project='Chase')
    assert st_inc['passed'] is False and st_inc['audit_status'] == 'failed' and st_inc['score_caps'] == []
    assert sc_inc > 0 and len(det_inc) > 0  # verifiable subitems preserved

    # audit() delegates KiCad export to judge.audit then applies V2 passed/audit_status on state.
    f_b, r_b = make_case(td, 'judge_audit_b_reset')
    from _v2_fixtures import BASE_GROUPS
    gb = [g for g in BASE_GROUPS if g != 'U2.1 U2.15']
    gb[1] += ' U2.15'; gb.append('U2.1')
    write_netlist(r_b, gb)
    write_reports(r_b)

    def fake_v1_audit(cli, folder, review, state, project='Chase', check_fn=None):
        # Reports already present (simulating CLI export done); V1 audit says wiring/passed state.
        state.update(nets=15, erc=0, drc=0, open=0, parity=0, bom=True, wiring=False, passed=True)

    st_a = {'passed': True}
    with patch.object(judge, 'audit', side_effect=fake_v1_audit):
        j2.audit('cli', f_b, r_b, st_a, project='Chase')
    assert st_a['passed'] is False and st_a['audit_status'] == 'complete', st_a
    assert st_a['functional_checks'] and isinstance(st_a['raw_score'], (int, float)) and st_a['raw_score'] > 0

    # When audit raises (interrupted) and reports missing, subsequent score never marks passed=True.
    f_c, r_c = make_case(td, 'judge_audit_crash')
    def crash_audit(*a, **kw):
        (Path(r_c) / 'drc.json').unlink(missing_ok=True)
        raise RuntimeError('kicad drc crashed')
    st_c = {'passed': True}
    try:
        with patch.object(judge, 'audit', side_effect=crash_audit):
            j2.audit('cli', f_c, r_c, st_c, project='Chase')
    except RuntimeError:
        pass
    else:
        raise AssertionError('audit crash must propagate to lane')
    j2.score(f_c, r_c, st_c, project='Chase')
    assert st_c['passed'] is False and st_c['audit_status'] == 'failed'

print('PASS')
