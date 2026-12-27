"""Offline V2-02 DRC parser and read-only round DRC endpoint tests."""
import copy, hashlib, json, math, os, sys, tempfile, threading
from collections import Counter
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge


def ev_item(desc='', x=None, y=None, uuid=None):
    d = {'description': desc}
    if x is not None:
        d['pos'] = {'x': x, 'y': y}
    if uuid is not None:
        d['uuid'] = uuid
    return d


def violation(typ, severity='error', description='desc', layer='F.Cu', pos=None, items=None):
    d = {'type': typ, 'severity': severity, 'description': description, 'items': items or []}
    if layer is not None:
        d['layer'] = layer
    if pos is not None:
        d['pos'] = {'x': pos[0], 'y': pos[1]}
    return d


def report(violations=None, unconnected=None, parity=None, units='mm'):
    d = {
        'violations': violations or [],
        'unconnected_items': unconnected or [],
        'schematic_parity': parity or [],
    }
    if units is not None:
        d['coordinate_units'] = units
    return d


def http_json(server_address, path):
    conn = HTTPConnection(server_address, timeout=10)
    conn.request('GET', path)
    res = conn.getresponse()
    body = res.read()
    status, kind = res.status, res.getheader('Content-Type')
    conn.close()
    try:
        data = json.loads(body.decode('utf-8'))
    except (UnicodeError, ValueError):
        data = body.decode('utf-8', 'replace')
    return status, kind, data


def file_snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns,
                                       hashlib.sha256(p.read_bytes()).hexdigest())
            for p in sorted(root.rglob('*')) if p.is_file()}


# Pure parser: categories, original arrays/indices, own pos, units, no guessing/merging.
sample = report(
    violations=[
        violation('tracks_crossing', 'error', 'Tracks crossing', 'F.Cu', (108.73, 97.4),
                  [ev_item('走线 A', 101.5, 97.4, 'u-a'), ev_item('走线 B', 108.73, 111.0, 'u-b')]),
        violation('silk_overlap', 'warning', 'Silk warning', None, (50, 50)),
        violation('copper_edge_clearance', 'error', 'Copper to edge', 'Edge.Cuts', (129.0, 105.862731)),
        violation('tracks_crossing', 'error', 'Same position different objects', 'F.Cu', (108.73, 97.4),
                  [ev_item('走线 C', 108.73, 97.4, 'u-c')]),
    ],
    unconnected=[{'type': 'unconnected', 'description': 'Net open', 'layer': 'F.Cu',
                  'pos': {'x': 120, 'y': 95}, 'items': [ev_item('Net A', 120, 95, 'u-d')]}],
    parity=[{'type': 'missing_footprint', 'description': 'Footprint missing',
             'pos': {'x': 100, 'y': 80}, 'items': [ev_item('U1', 100, 80, 'u-e')]}],
)
parsed = judge.parse_drc_report(sample)
assert parsed['counts'] == {'error': 3, 'warning': 1, 'unconnected': 1, 'parity': 1, 'total': 6}
assert parsed['zero_issues'] is False
assert parsed['coordinate_units'] == 'mm' and parsed['units_known'] is True and parsed['unit_status'] == 'known'
assert parsed['arrays'] == {'violations': sample['violations'],
                            'unconnected_items': sample['unconnected_items'],
                            'schematic_parity': sample['schematic_parity']}
assert [it['id'] for it in parsed['items']] == [
    'violations:0', 'violations:1', 'violations:2', 'violations:3',
    'unconnected_items:0', 'schematic_parity:0']
first = parsed['items'][0]
assert first['source'] == 'violations' and first['index'] == 0 and first['category'] == 'error'
assert first['severity'] == 'error' and first['type'] == 'tracks_crossing'
assert first['description'] == 'Tracks crossing' and first['layer'] == 'F.Cu'
assert first['pos'] == {'x': 108.73, 'y': 97.4}
assert first['pos_mm'] == {'x': 108.73, 'y': 97.4} and first['locatable'] is True
assert first['items'][0]['index'] == 0 and first['items'][0]['uuid'] == 'u-a'
assert first['items'][0]['pos'] == {'x': 101.5, 'y': 97.4}
assert first['raw'] == sample['violations'][0]
assert parsed['items'][3]['id'] == 'violations:3' and parsed['items'][3]['pos'] == first['pos']
assert parsed['items'][1]['category'] == 'warning' and parsed['items'][1]['severity'] == 'warning'
assert parsed['items'][4]['category'] == 'unconnected' and parsed['items'][5]['category'] == 'parity'

# Missing own pos: items[].pos is evidence only and must not become a problem coordinate.
no_pos = report(violations=[{
    'type': 'tracks_crossing', 'severity': 'error', 'description': 'no own pos',
    'items': [ev_item('line', 1, 2, 'u-no-pos')],
}])
no_pos_item = judge.parse_drc_report(no_pos)['items'][0]
assert no_pos_item['pos'] is None and no_pos_item['pos_mm'] is None and no_pos_item['locatable'] is False
assert no_pos_item['locate_reason'] == 'missing_pos'
assert no_pos_item['items'][0]['pos'] == {'x': 1, 'y': 2}

# Missing/unknown units keep the list readable but reject locating.
missing_units = judge.parse_drc_report(report(violations=[violation('clearance', pos=(1, 2))], units=None))
assert missing_units['unit_status'] == 'missing' and missing_units['units_known'] is False
assert missing_units['items'][0]['pos'] == {'x': 1, 'y': 2}
assert missing_units['items'][0]['locatable'] is False and missing_units['items'][0]['locate_reason'] == 'missing_units'
unknown_units = judge.parse_drc_report(report(violations=[violation('clearance', pos=(1, 2))], units='furlong'))
assert unknown_units['unit_status'] == 'unknown' and unknown_units['items'][0]['locate_reason'] == 'unknown_units'
mil_units = judge.parse_drc_report(report(violations=[violation('clearance', pos=(1000, 2000))], units='mil'))
assert mil_units['units_known'] is True
assert abs(mil_units['items'][0]['pos_mm']['x'] - 25.4) < 1e-9
assert abs(mil_units['items'][0]['pos_mm']['y'] - 50.8) < 1e-9

zero = judge.parse_drc_report(report())
assert zero['counts'] == {'error': 0, 'warning': 0, 'unconnected': 0, 'parity': 0, 'total': 0}
assert zero['zero_issues'] is True and zero['items'] == []

bad_reports = [
    [],
    {},
    {'violations': [], 'unconnected_items': []},
    {'violations': {}, 'unconnected_items': [], 'schematic_parity': []},
    {'violations': ['bad'], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'pos': {'x': '1', 'y': 2}}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'pos': {'x': True, 'y': 2}}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'pos': {'x': float('nan'), 'y': 2}}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'items': 'bad'}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'items': [1]}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'items': [{'uuid': 123}]}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'type': 123}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [{'type': 'clearance'}], 'unconnected_items': [], 'schematic_parity': []},
    {'violations': [], 'unconnected_items': [], 'schematic_parity': [], 'coordinate_units': 123},
]
for bad in bad_reports:
    try:
        judge.parse_drc_report(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(('bad report accepted', bad))

print('PARSER PASS')

good_id = '20261227-100000-000001'
zero_id = '20261227-100000-000002'
missing_id = '20261227-100000-000003'
corrupt_id = '20261227-100000-000004'
format_id = '20261227-100000-000005'
no_units_id = '20261227-100000-000006'
bad_units_id = '20261227-100000-000007'
nan_id = '20261227-100000-000008'
symlink_id = '20261227-100000-000009'
live_id = '20261227-100000-000010'
missing_sev_id = '20261227-100000-000011'

with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
    server.address = '127.0.0.1:' + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tmp = Path(tmp)
        runs = tmp/'runs'
        runs.mkdir()

        def put_report(rid, side, payload):
            review = runs/rid/(side+'-review')
            review.mkdir(parents=True, exist_ok=True)
            path = review/'drc.json'
            if isinstance(payload, str):
                path.write_text(payload, encoding='utf-8')
            else:
                path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            return path

        a_report = report(
            violations=[
                violation('tracks_crossing', 'error', 'Tracks crossing', 'F.Cu', (108.73, 97.4),
                          [ev_item('走线 A', 101.5, 97.4, 'u-a'), ev_item('走线 B', 108.73, 111.0, 'u-b')]),
                violation('tracks_crossing', 'error', 'Second crossing same pos', 'F.Cu', (108.73, 97.4),
                          [ev_item('走线 C', 108.73, 97.4, 'u-c')]),
                violation('copper_edge_clearance', 'error', 'Copper to edge', 'Edge.Cuts', (129.0, 105.862731)),
                violation('silk_overlap', 'warning', 'Silk warning', None, (50, 50)),
            ],
            unconnected=[{'type': 'unconnected', 'description': 'Net open', 'layer': 'F.Cu',
                          'pos': {'x': 120, 'y': 95}, 'items': [ev_item('Net A', 120, 95, 'u-open')]}],
            parity=[{'type': 'missing_footprint', 'description': 'Footprint missing',
                     'pos': {'x': 100, 'y': 80}, 'items': [ev_item('U1', 100, 80, 'u-parity')]}],
        )
        put_report(good_id, 'A', a_report)
        b_specs = [('shorting_items', 5), ('solder_mask_bridge', 5), ('clearance', 4),
                   ('tracks_crossing', 4), ('courtyard_overlap', 1)]
        b_violations = []
        for typ, n in b_specs:
            for i in range(n):
                b_violations.append(violation(typ, 'error', f'{typ} {i}', 'F.Cu',
                                              (110 + i*2, 90 + len(b_violations)), []))
        put_report(good_id, 'B', report(violations=b_violations))
        put_report(good_id, 'A', a_report)
        (runs/good_id/'A-review'/'other.json').write_text(
            json.dumps(report(violations=[violation('clearance')]*100)), encoding='utf-8')

        put_report(zero_id, 'A', report())
        (runs/missing_id/'A-review').mkdir(parents=True)
        put_report(corrupt_id, 'A', '{not json')
        put_report(format_id, 'A', {'violations': [{'pos': {'x': 'bad', 'y': 1}}],
                                    'unconnected_items': [], 'schematic_parity': []})
        put_report(no_units_id, 'A', report(violations=[violation('clearance', pos=(10, 20))], units=None))
        put_report(bad_units_id, 'A', report(violations=[violation('clearance', pos=(10, 20))], units='furlong'))
        put_report(nan_id, 'A', '{"violations":[{"pos":{"x":NaN,"y":1}}],"unconnected_items":[],"schematic_parity":[]}')
        put_report(missing_sev_id, 'A', {'violations': [{'type': 'clearance'}],
                                         'unconnected_items': [], 'schematic_parity': []})
        put_report(live_id, 'A', report(violations=[violation('clearance')]*99))

        outside = tmp/'outside-drc.json'
        outside.write_text(json.dumps(report()), encoding='utf-8')
        symlink_made = False
        try:
            sym = runs/symlink_id/'A-review'
            sym.mkdir(parents=True)
            os.symlink(outside, sym/'drc.json')
            symlink_made = True
        except OSError:
            pass

        before_files = file_snapshot(runs)
        with patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json',
                            run_dir=runs/live_id, lanes=[], busy=True, round_ctx=None):
            code, kind, data = http_json(server.address, f'/rounds/{good_id}/A/drc')
            assert code == 200 and kind.startswith('application/json'), (code, kind)
            assert data['run'] == good_id and data['side'] == 'A'
            assert data['counts'] == {'error': 3, 'warning': 1, 'unconnected': 1, 'parity': 1, 'total': 6}
            assert data['zero_issues'] is False and data['units_known'] is True
            assert len(data['items']) == 6
            assert data['items'][0]['id'] == 'violations:0'
            assert data['items'][0]['pos'] == {'x': 108.73, 'y': 97.4}
            assert data['items'][0]['pos_mm'] == {'x': 108.73, 'y': 97.4}
            assert data['items'][0]['items'][0]['uuid'] == 'u-a'
            assert data['items'][1]['id'] == 'violations:1' and data['items'][1]['pos'] == data['items'][0]['pos']
            assert data['arrays']['violations'] == a_report['violations']
            assert data['arrays']['unconnected_items'] == a_report['unconnected_items']
            assert data['arrays']['schematic_parity'] == a_report['schematic_parity']

            code, _, bdata = http_json(server.address, f'/rounds/{good_id}/B/drc')
            assert code == 200
            assert bdata['counts'] == {'error': 19, 'warning': 0, 'unconnected': 0, 'parity': 0, 'total': 19}
            assert Counter(it['type'] for it in bdata['items']) == Counter({
                'shorting_items': 5, 'solder_mask_bridge': 5, 'clearance': 4,
                'tracks_crossing': 4, 'courtyard_overlap': 1})
            assert [it['index'] for it in bdata['items'][:5]] == [0, 1, 2, 3, 4]

            code, _, zdata = http_json(server.address, f'/rounds/{zero_id}/A/drc')
            assert code == 200 and zdata['zero_issues'] is True
            assert zdata['counts'] == {'error': 0, 'warning': 0, 'unconnected': 0, 'parity': 0, 'total': 0}
            assert zdata['items'] == []

            for rid, expected, needle in [
                (missing_id, 404, '不存在'),
                (corrupt_id, 422, '损坏'),
                (format_id, 422, '格式错误'),
                (nan_id, 422, '损坏'),
                (missing_sev_id, 422, '格式错误'),
            ]:
                code, kind, err = http_json(server.address, f'/rounds/{rid}/A/drc')
                assert code == expected and kind.startswith('application/json'), (rid, code, kind)
                assert isinstance(err, dict) and needle in err.get('error', ''), (rid, err)

            code, _, ndata = http_json(server.address, f'/rounds/{no_units_id}/A/drc')
            assert code == 200 and ndata['unit_status'] == 'missing' and ndata['units_known'] is False
            assert ndata['items'][0]['pos'] == {'x': 10, 'y': 20}
            assert ndata['items'][0]['locatable'] is False and ndata['items'][0]['locate_reason'] == 'missing_units'
            code, _, udata = http_json(server.address, f'/rounds/{bad_units_id}/A/drc')
            assert code == 200 and udata['unit_status'] == 'unknown' and udata['units_known'] is False
            assert udata['items'][0]['locatable'] is False and udata['items'][0]['locate_reason'] == 'unknown_units'

            if symlink_made:
                code, _, err = http_json(server.address, f'/rounds/{symlink_id}/A/drc')
                assert code == 422 and isinstance(err, dict), (code, err)

            for path, expected in [
                ('/rounds/not-a-run/A/drc', 404),
                (f'/rounds/{good_id}/C/drc', 404),
                (f'/rounds/{good_id}/a/drc', 404),
                (f'/rounds/{good_id}/A/drc/extra', 404),
                (f'/rounds/{good_id}/A/../B/drc', 404),
                ('/rounds/%2e%2e/A/drc', 404),
            ]:
                code, _, _ = http_json(server.address, path)
                assert code == expected, (path, code)

            assert file_snapshot(runs) == before_files
    finally:
        server.shutdown()

print('ROUND DRC BACKEND PASS')
