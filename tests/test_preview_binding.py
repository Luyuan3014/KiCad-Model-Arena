"""Offline checks for preview/board/report binding used only by DRC locating."""
import hashlib, io, json, os, sys, tempfile, threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge
from PIL import Image


def sha(data):
    return hashlib.sha256(data).hexdigest()


def report(typ='tracks_crossing', desc='Tracks crossing'):
    return {
        'coordinate_units': 'mm',
        'violations': [{
            'severity': 'error', 'type': typ, 'description': desc, 'layer': 'F.Cu',
            'pos': {'x': 108.73, 'y': 97.4},
            'items': [{'description': 'A', 'pos': {'x': 101.5, 'y': 97.4}, 'uuid': 'u-a'}],
        }],
        'unconnected_items': [], 'schematic_parity': [],
    }


def write_preview(review, board, kind='pcb', w=320, h=240):
    review.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (w, h), (244, 244, 239)).save(review/f'{kind}.png')
    png = (review/f'{kind}.png').read_bytes()
    meta = judge.preview_view(kind, judge.fitz.Rect(0, 0, w, h), 1.0, 0, 0, w, h, None)
    meta.update(png_sha256=sha(png), png_bytes=len(png))
    if kind == 'pcb':
        meta['board_sha256'] = sha(board)
    (review/f'{kind}.view.json').write_text(json.dumps(meta), encoding='utf-8')
    return meta


def setup_run(base, rid='20261227-110000-000001'):
    folder = base/'runs'/rid
    review = folder/'A-review'
    board = b'(kicad_pcb (version 1) (gr_text "v1" (at 0 0)))\n'
    (folder/'A').mkdir(parents=True)
    (folder/'A'/'Chase.kicad_pcb').write_bytes(board)
    meta = write_preview(review, board)
    drc = report()
    raw = json.dumps(drc, ensure_ascii=False).encode('utf-8')
    (review/'drc.json').write_bytes(raw)
    arena._write_preview_final(review, {'sch': {'ok': True, 'token': None},
                                        'pcb': {'ok': True, 'token': meta['png_sha256']}})
    binding = arena._write_drc_binding(folder, review, rid, 'A', 'Chase', sha(board), sha(board), True)
    return folder, review, board, raw, meta, binding


def call_report(base, rid):
    with patch.object(arena, 'RUNS', base/'runs'):
        return arena.round_drc_report(rid, 'A')


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    rid = '20261227-110000-000001'
    folder, review, board, raw, meta, binding = setup_run(base, rid)
    assert binding['ok'] is True and binding['reason'] == ''
    data = call_report(base, rid)
    assert data['binding'] == {'ok': True, 'reason': ''}
    assert data['preview_token'] == meta['png_sha256']
    assert data['counts']['error'] == 1 and data['items'][0]['pos_mm'] == {'x': 108.73, 'y': 97.4}

    # A report replaced after binding must still be readable as evidence, but never locatable.
    before = (review/'drc.json').stat()
    old = raw.decode('utf-8')
    new_raw = old.replace('"description": "Tracks crossing"', '"description": "Tracks crossinG"').encode('utf-8')
    assert len(new_raw) == len(raw)
    (review/'drc.json').write_bytes(new_raw)
    os.utime(review/'drc.json', ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (review/'drc.json').stat().st_size == before.st_size
    sig_new = arena.state_lane(arena.fresh()[0], {'currency': '¥', 'models': {}}, review)['drc_report']['sig']
    assert sig_new == sha(new_raw) and sig_new != sha(raw)
    replaced = call_report(base, rid)
    assert replaced['binding'] == {'ok': False, 'reason': 'report_changed'}
    assert replaced['preview_token'] == meta['png_sha256']
    assert replaced['items'][0]['description'] == 'Tracks crossinG'
    (review/'drc.json').write_bytes(raw)

    # A board change after the preview invalidates only the binding, not the report evidence.
    board_v2 = b'(kicad_pcb (version 1) (gr_text "v2" (at 0 0)))\n'
    (folder/'A'/'Chase.kicad_pcb').write_bytes(board_v2)
    board_meta = arena._write_drc_binding(folder, review, rid, 'A', 'Chase', sha(board_v2), sha(board_v2), True)
    assert board_meta['ok'] is False and board_meta['reason'] == 'board_changed_before_audit'
    changed = call_report(base, rid)
    assert changed['binding']['ok'] is False and changed['binding']['reason'] == 'board_changed_before_audit'
    assert changed['counts']['error'] == 1 and changed['items'][0]['description'] == 'Tracks crossing'

    # A board changed during audit is also a binding failure only.
    during = arena._write_drc_binding(folder, review, rid, 'A', 'Chase', sha(board), sha(board_v2), True)
    assert during['ok'] is False and during['reason'] == 'board_changed_during_audit'
    assert call_report(base, rid)['binding']['reason'] == 'board_changed_during_audit'

    # Changing the board after a successful binding is detected at report read time.
    arena._write_drc_binding(folder, review, rid, 'A', 'Chase', sha(board), sha(board), True)
    (folder/'A'/'Chase.kicad_pcb').write_bytes(board_v2)
    after_bind = call_report(base, rid)
    assert after_bind['binding'] == {'ok': False, 'reason': 'board_changed'}
    assert after_bind['counts']['error'] == 1
    (folder/'A'/'Chase.kicad_pcb').write_bytes(board)

    # Final preview export failure disables locating even though an older preview remains visible.
    arena._write_preview_final(review, {'sch': {'ok': True, 'token': None}, 'pcb': {'ok': False, 'token': None}})
    failed = arena._write_drc_binding(folder, review, rid, 'A', 'Chase', sha(board), sha(board), True)
    assert failed['ok'] is False and failed['reason'] == 'preview_failed'
    failed_data = call_report(base, rid)
    assert failed_data['binding'] == {'ok': False, 'reason': 'preview_failed'}
    assert failed_data['counts']['error'] == 1

    # Old data without a separate binding record remains readable evidence.
    (review/'drc.binding.json').unlink()
    missing = call_report(base, rid)
    assert missing['binding'] == {'ok': False, 'reason': 'missing_binding'}
    assert missing['counts']['error'] == 1

    # The real final-render loop writes an explicit failure marker when PCB export fails.
    folder2 = base/'loop'/'A'
    review2 = base/'loop'/'A-review'
    folder2.mkdir(parents=True)
    review2.mkdir()
    (folder2/'Chase.kicad_sch').write_text('(kicad_sch)\n', encoding='utf-8')
    (folder2/'Chase.kicad_pcb').write_text('(kicad_pcb)\n', encoding='utf-8')

    class FakeJudge:
        def preview(self, cli, folder, review, kind, project='Chase'):
            if kind == 'pcb':
                raise RuntimeError('export failed')
            return False

    done = threading.Event()
    done.set()
    with patch.object(arena, 'lane_project', return_value='Chase'), \
            patch.object(arena, 'lane_judge', return_value=FakeJudge()):
        arena.render_loop(folder2, review2, {'seconds': 0, 'events': []}, done)
    final = json.loads((review2/'preview.final.json').read_text('utf-8'))
    assert final['kinds']['pcb']['ok'] is False

    # Real lane() wiring (processes simulated) must find A/Chase.kicad_pcb and bind successfully.
    lane_root = base/'lane-runs'/'20261227-120000-000001'
    lane_root.mkdir(parents=True)
    lane_s = dict(model=arena.OPTIONS[list(arena.OPTIONS)[0]]['name'], effort='high', status='就绪',
                  calls=0, events=[], seconds=1, sch=0, pcb=0, usage={}, score=None,
                  score_detail=[], audit_status='pending')
    lane_b = dict(lane_s, model='B', status='已交卷')
    lane_calls = []

    class FakePipe:
        def __init__(self, poll_value):
            self._poll = poll_value
            self.returncode = 0
            self.stdin = io.BytesIO()
            self.stdout = io.StringIO('')
        def poll(self):
            return self._poll
        def kill(self):
            pass

    class LaneJudge:
        def preview(self, cli, folder, review, kind, project='Chase'):
            review.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (320, 240), (244, 244, 239)).save(review/f'{kind}.png', 'PNG')
            raw = (review/f'{kind}.png').read_bytes()
            meta = judge.preview_view(kind, judge.fitz.Rect(0, 0, 320, 240), 1.0, 0, 0, 320, 240, None)
            meta.update(png_sha256=sha(raw), png_bytes=len(raw))
            if kind == 'pcb':
                meta['board_sha256'] = sha((folder/f'{project}.kicad_pcb').read_bytes())
            (review/f'{kind}.view.json').write_text(json.dumps(meta), encoding='utf-8')
            return True
        def netlist(self, *args, **kwargs):
            return {'nets': 17}
        def audit(self, cli, folder, review, state, project='Chase'):
            (review/'drc.json').write_text(json.dumps(report()), encoding='utf-8')
            state.update(passed=False, erc=0, drc=1, open=0, parity=0, bom=True, wiring=True)
        def score(self, *args, **kwargs):
            return 90, [dict(group='验证', name='DRC', got=0, max=4, ok=False, note='合成')]

    def fake_popen(*args, **kwargs):
        proc = FakePipe(None if not lane_calls else 0)
        lane_calls.append(proc)
        return proc

    def fake_run(args, **kwargs):
        parts = [str(x) for x in args]
        if parts[1].endswith('preflight.py'):
            folder = Path(parts[2])
            review = folder.parent/(folder.name+'-review')
            review.mkdir(parents=True, exist_ok=True)
            assert len(parts) == 4
            (review/'preflight.json').write_text(json.dumps({'ok': True, 'stage': 'complete'}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')

    trio = {'pro': b'(kicad_pro)\n', 'sch': b'(kicad_sch)\n',
            'pcb': b'(kicad_pcb (version 1) (gr_text "lane" (at 0 0)))\n'}
    with patch.multiple(arena, run_dir=lane_root, RUNS=lane_root.parent, lanes=[lane_s, lane_b],
                        lane_project=lambda s:'Chase', lane_judge=lambda s:LaneJudge(),
                        lane_runtime=lambda s:(trio, 'brief'), command=lambda *a, **k:['codex']), \
            patch.object(arena.subprocess, 'run', side_effect=fake_run), \
            patch.object(arena.subprocess, 'Popen', side_effect=fake_popen), \
            patch.object(arena.os, 'listdir', side_effect=lambda d:[str(lane_root/'A'/'api.sock')]), \
            patch.object(arena, 'consume', lambda p, st, r:st.update(calls=3)), \
            patch.object(arena, 'kill', lambda p:None):
        arena.lane(0, SimpleNamespace(wait=lambda timeout=None:0, abort=lambda:None))
    with patch.object(arena, 'RUNS', lane_root.parent):
        lane_data = arena.round_drc_report(lane_root.name, 'A')
    assert lane_data['binding'] == {'ok': True, 'reason': ''}, lane_data['binding']
    assert lane_data['preview_token']
    assert (lane_root/'A-review'/'drc.binding.json').is_file()

print('PREVIEW BINDING PASS')
