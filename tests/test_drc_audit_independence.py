"""Regression: strict replay DRC parser must not affect formal judge.audit semantics."""
import json, sys, tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_v2


def write_case(base, drc):
    folder = base/'board'
    review = base/'review'
    folder.mkdir(parents=True)
    review.mkdir()
    board = '\n'.join(f'(footprint "fp{i}"' for i in range(20))
    (folder/'Chase.kicad_pcb').write_text(board + '\n', encoding='utf-8')
    (review/'erc.json').write_text(json.dumps({'sheets': [{'violations': []}]}), encoding='utf-8')
    (review/'drc.json').write_text(json.dumps(drc, ensure_ascii=False), encoding='utf-8')
    return folder, review


malformed = {
    'coordinate_units': 123,
    'violations': [
        {'severity': 'error', 'type': 123, 'description': ['bad'], 'pos': {'x': 'bad', 'y': 1}, 'items': 'bad'},
        {'severity': 'warning', 'type': 'silk', 'pos': None},
    ],
    'unconnected_items': [{'pos': 'bad', 'items': 42}],
    'schematic_parity': [{'description': {'bad': True}}],
}

# Replay parser and endpoint remain strict about damaged/format-invalid reports.
try:
    judge.parse_drc_report(malformed)
except ValueError:
    pass
else:
    raise AssertionError('replay parser accepted malformed optional diagnostic fields')

missing_severity = {'violations': [{'type': 'tracks_crossing'}], 'unconnected_items': [], 'schematic_parity': []}
try:
    judge.parse_drc_report(missing_severity)
except ValueError:
    pass
else:
    raise AssertionError('replay parser accepted a violation without severity')

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    runs = tmp/'runs'
    bad = runs/'20261227-100000-000001'
    (bad/'A-review').mkdir(parents=True)
    (bad/'A-review'/'drc.json').write_text(json.dumps(malformed), encoding='utf-8')
    with patch.object(arena, 'RUNS', runs):
        try:
            arena.round_drc_report(bad.name, 'A')
        except arena.RoundReviewError as e:
            assert e.code == 422
        else:
            raise AssertionError('replay endpoint accepted malformed diagnostic fields')
    bad2 = runs/'20261227-100000-000002'
    (bad2/'A-review').mkdir(parents=True)
    (bad2/'A-review'/'drc.json').write_text(json.dumps(missing_severity), encoding='utf-8')
    with patch.object(arena, 'RUNS', runs):
        try:
            arena.round_drc_report(bad2.name, 'A')
        except arena.RoundReviewError as e:
            assert e.code == 422
        else:
            raise AssertionError('replay endpoint accepted a violation without severity')

    # Raw judge.audit records CLI counts without judging pass; strict V2 scorer validates report structure.
    folder, review = write_case(tmp/'malformed', malformed)
    state = {}
    with patch.object(judge, 'netlist', return_value={'bom': True, 'wiring': True}), \
            patch.object(judge, 'run'):
        judge.audit('kicad-cli', folder, review, state, project='Chase')
    assert state['drc'] == 1 and state['warns'] == 1, state
    assert state['open'] == 1 and state['parity'] == 1, state
    assert state['footprints'] == 20 and 'passed' not in state, state
    assert judge_v2._parse_drc_report_full(review/'drc.json')['ok'] is False

    # Minimal empty arrays are accepted by both raw audit and strict V2 report parser.
    clean = {'violations': [], 'unconnected_items': [], 'schematic_parity': []}
    folder, review = write_case(tmp/'clean', clean)
    state = {}
    with patch.object(judge, 'netlist', return_value={'bom': True, 'wiring': True}), \
            patch.object(judge, 'run'):
        judge.audit('kicad-cli', folder, review, state, project='Chase')
    assert state['drc'] == 0 and state['warns'] == 0 and state['open'] == 0 and state['parity'] == 0, state
    assert state['footprints'] == 20 and 'passed' not in state, state
    assert judge_v2._parse_drc_report_full(review/'drc.json')['ok'] is True

    # Original exception semantics: missing severity is a formal audit KeyError.
    folder, review = write_case(tmp/'missing-severity', missing_severity)
    state = {}
    with patch.object(judge, 'netlist', return_value={'bom': True, 'wiring': True}), \
            patch.object(judge, 'run'):
        try:
            judge.audit('kicad-cli', folder, review, state, project='Chase')
        except KeyError as e:
            assert e.args == ('severity',), e
        else:
            raise AssertionError('formal audit silently accepted a violation without severity')

print('AUDIT INDEPENDENCE PASS')
