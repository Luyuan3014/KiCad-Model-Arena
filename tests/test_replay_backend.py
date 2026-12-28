"""R2 replay index/meta/frame backend checks: strict paths, fields, links and corrupt tails (offline)."""
import hashlib, io, json, os, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena, judge, tasks

RID = '20261227-100000-000001'
RID2 = '20261227-100000-000002'
OLD_ID = '20261227-100000-000003'
TAMPER_ID = '20261227-100000-000004'
TAIL_ID = '20261227-100000-000005'
LINK_ID = '20261227-100000-000006'


def sha(b):
    return hashlib.sha256(b).hexdigest()


def make_png(color, label=''):
    img = Image.new('RGB', (320, 200), color)
    if label:
        ImageDraw.Draw(img).text((10, 10), label, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


def lane_dict(status='已交卷', seconds=60, events=None):
    return dict(model=arena.DEFAULTS[0], effort='high', status=status, score=80, score_detail=[],
                calls=4, seconds=seconds, events=events if events is not None else ['00:05  run_drc'],
                sch=1, pcb=1, parts=3, nets=2, footprints=3, erc=0, drc=0, open=0, parity=0, warns=0,
                audit_status='complete', passed=False, score_version=1, task_version=1,
                task_id='led-chaser', limit=2700, mode='standard', usage={}, preflight={'ok': True})


def write_final_previews(folder, side):
    review = folder / f'{side}-review'
    review.mkdir(parents=True, exist_ok=True)
    for kind, col in (('sch', (240, 244, 238)), ('pcb', (210, 230, 220))):
        raw = make_png(col, f'final-{side}-{kind}')
        (review / f'{kind}.png').write_bytes(raw)
        meta = judge.preview_view(kind, judge.fitz.Rect(0, 0, 320, 200), 1.0, 0, 0, 320, 200, None)
        meta.update(png_sha256=sha(raw), png_bytes=len(raw))
        if kind == 'pcb':
            meta['board_sha256'] = sha(b'board')
        (review / f'{kind}.view.json').write_text(json.dumps(meta), encoding='utf-8')


def make_round(runs, rid, frames=None, events=None, extra_results=None):
    assert Path(arena.RUNS).resolve() != (ROOT / 'Runs').resolve(), 'tests must never write official repo Runs'
    folder = runs / rid
    folder.mkdir(parents=True)
    t = tasks.get_task('led-chaser')
    (folder / 'task.json').write_text(json.dumps(
        dict(task=tasks.public_task(t), brief='R2 测试题面', mode='standard'), ensure_ascii=False), encoding='utf-8')
    saved = [lane_dict(), lane_dict(status='已交卷', seconds=65)]
    if extra_results:
        for idx, patch_d in extra_results.items():
            saved[idx].update(patch_d)
    (folder / 'results.json').write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
    for side in 'AB':
        write_final_previews(folder, side)
    if frames is not None or events is not None:
        for side in 'AB':
            sframes = (frames or {}).get(side)
            sevents = (events or {}).get(side)
            if sframes is None and sevents is None:
                continue
            rdir = folder / f'{side}-review' / 'replay'
            rdir.mkdir(parents=True, exist_ok=True)
            lines = []
            for item in sframes or []:
                n = item['frame']
                raw = item['png']
                if type(n) is int and n >= 0:
                    (rdir / f'{n:06d}.png').write_bytes(raw)
                rec = dict(t_ms=item['t_ms'], frame=n, kind=item.get('kind', 'pcb'),
                           preview_v=judge.VIEW_VERSION, sha256=sha(raw), bytes=len(raw), file=(f'{n:06d}.png' if type(n) is int else str(n)+'.png'))
                if item.get('override'):
                    rec.update(item['override'])
                lines.append(json.dumps(rec, ensure_ascii=True))
            (rdir / 'frames.jsonl').write_text(('\n'.join(lines) + '\n') if lines else '', encoding='utf-8')
            ev_lines = [json.dumps(e, ensure_ascii=True) for e in (sevents or [])]
            (rdir / 'events.jsonl').write_text(('\n'.join(ev_lines) + '\n') if ev_lines else '', encoding='utf-8')
    return folder


def req(server_address, path):
    conn = HTTPConnection(server_address, timeout=15)
    conn.request('GET', path, headers={'Host': server_address})
    res = conn.getresponse()
    body = res.read()
    status, ctype = res.status, res.getheader('Content-Type') or ''
    conn.close()
    return status, ctype, body


def test_malformed_fields_deep_nesting_and_junctions(tmp):
    import shutil, subprocess
    runs = Path(arena.RUNS)
    runs.mkdir(parents=True, exist_ok=True)
    good_before = dict(t_ms=100, type='tool', tool='sch_add_wire', status='started')
    good_after = dict(t_ms=500, type='tool', tool='pcb_add_track', status='started')
    bad_json_ok_items = [
        dict(type='tool', tool=[], status='started', t_ms=110),
        dict(type='milestone', milestone={}, t_ms=120),
        dict(type='tool', tool='sch_add_wire', status=[], t_ms=130),
        dict(type=[], tool='run_drc', status='started', t_ms=140),
        dict(type='milestone', milestone=['first_drc_pass'], t_ms=150),
        dict(type='milestone', milestone=json.loads('['*1500+']'*1500), t_ms=160),
    ]
    rj = make_round(runs, '20261227-120000-000001', {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=make_png((1, 2, 3)))]},
                    {'A': [good_before] + bad_json_ok_items + [good_after]})
    # HTTP level check for valid JSON with wrong field types (must not 500 / drop connection).
    with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
        server.address = f'127.0.0.1:{server.server_port}'
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            st, _, body = req(server.address, f"/rounds/{'20261227-120000-000001'}/replay/A/index")
            assert st == 200, (st, body[:200])
            idx = json.loads(body)
            tools = [e['tool'] for e in idx['events'] if e.get('type') == 'tool']
            assert 'sch_add_wire' in tools and 'pcb_add_track' in tools, tools
            assert all(isinstance(e.get('tool'), str) if e.get('type') == 'tool' else isinstance(e.get('milestone'), str) for e in idx['events'])

            # Deeply nested JSON tail in events.jsonl and frames.jsonl -> RecursionError must not drop request.
            deep = ('{"type":"milestone","milestone":' + '[' * 10000 + ']' * 10000 + ',"t_ms":999}\n').encode('utf-8')
            with (rj / 'A-review' / 'replay' / 'events.jsonl').open('ab') as f:
                f.write(deep)
            st2, _, body2 = req(server.address, f"/rounds/{'20261227-120000-000001'}/replay/A/index")
            assert st2 == 200, st2
            idx2 = json.loads(body2)
            assert idx2['bad_tail'] is True
            tools2 = [e['tool'] for e in idx2['events'] if e.get('type') == 'tool']
            assert 'sch_add_wire' in tools2 and 'pcb_add_track' in tools2, tools2

            with (rj / 'A-review' / 'replay' / 'frames.jsonl').open('ab') as f:
                f.write(('{"frame":' + '[' * 10000 + ']' * 10000 + '}\n').encode('utf-8'))
            st3, _, body3 = req(server.address, f"/rounds/{'20261227-120000-000001'}/replay/A/index")
            assert st3 == 200, st3
            assert json.loads(body3)['frames'][0]['frame'] == 1 and json.loads(body3)['bad_tail'] is True

            # Windows junction on replay/ pointing outside must not be read or served.
            outside = tmp / 'junction-outside'
            outside.mkdir()
            out_png = make_png((9, 99, 9), 'JUNCTION_OUTSIDE')
            (outside / '000001.png').write_bytes(out_png)
            (outside / 'frames.jsonl').write_text(json.dumps(dict(
                t_ms=1, frame=1, kind='pcb', preview_v=2, sha256=sha(out_png), bytes=len(out_png), file='000001.png')) + '\n', encoding='utf-8')
            rid_j = '20261227-120000-000002'
            fj = make_round(runs, rid_j, {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=make_png((8, 8, 8)))]}, {'A': []})
            shutil.rmtree(fj / 'A-review' / 'replay')
            ps = (
                f"New-Item -ItemType Junction -Path '{fj / 'A-review' / 'replay'}' -Target '{outside}' | Out-Null"
            )
            cp = subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True)
            assert cp.returncode == 0 and os.path.isjunction(fj / 'A-review' / 'replay'), cp.stderr
            assert (fj / 'A-review' / 'replay' / 'frames.jsonl').read_text(encoding='utf-8').find(sha(out_png)) >= 0

            for path in (f'/rounds/{rid_j}/replay/A/index', f'/rounds/{rid_j}/replay/A/frames/1.png'):
                sj, _, bj = req(server.address, path)
                assert 400 <= sj < 500 and bj != out_png, (path, sj, bj[:80])

            # Junction directly on A-review directory itself also rejected.
            outside_rev = tmp / 'junction-review'
            outside_rev.mkdir()
            rid_j2 = '20261227-120000-000003'
            fj2 = make_round(runs, rid_j2, {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=make_png((7, 7, 7)))]}, {'A': []})
            shutil.rmtree(fj2 / 'A-review')
            (outside_rev / 'replay').mkdir()
            cp2 = subprocess.run(['powershell', '-NoProfile', '-Command',
                f"New-Item -ItemType Junction -Path '{fj2 / 'A-review'}' -Target '{outside_rev}' | Out-Null"],
                capture_output=True, text=True)
            assert cp2.returncode == 0 and os.path.isjunction(fj2 / 'A-review'), cp2.stderr
            for path in (f'/rounds/{rid_j2}/replay/A/index', f'/rounds/{rid_j2}/replay/A/frames/1.png'):
                sj2, _, bj2 = req(server.address, path)
                assert 400 <= sj2 < 500, (path, sj2)
        finally:
            server.shutdown()
    print('ok: malformed event fields, deep nesting and Windows junctions handled safely', flush=True)


def main():
    png_a1, png_a2, png_b1 = make_png((220, 60, 60), 'A1'), make_png((60, 80, 220), 'A2'), make_png((60, 200, 90), 'B1')
    png_other = make_png((12, 12, 12), 'other')
    frames_a = [
        dict(frame=1, t_ms=10000, kind='pcb', png=png_a1),
        dict(frame=2, t_ms=30000, kind='pcb', png=png_a2),
    ]
    events_a = [
        dict(t_ms=2000, type='milestone', milestone='first_drc_call', tool='run_drc'),
        dict(t_ms=9000, type='tool', tool='run_drc', status='completed', duration_ms=6500,
             arguments={'secret': 'BACKEND_SECRET_ARG'}, result={'text': 'BACKEND_SECRET_RES'}),
        dict(t_ms=18000, type='milestone', milestone='first_drc_pass', tool='run_drc'),
        dict(t_ms=56000, type='milestone', milestone='submit'),
    ]

    with tempfile.TemporaryDirectory(prefix='r2-backend-') as tmp, patch.multiple(
            arena, RUNS=Path(tmp) / 'runs', PRICING_FILE=Path(tmp) / 'pricing.json'):
        runs = Path(tmp) / 'runs'
        runs.mkdir()
        f1 = make_round(runs, RID, {'A': frames_a, 'B': [dict(frame=1, t_ms=20000, kind='pcb', png=png_b1)]},
                        {'A': events_a, 'B': [dict(t_ms=20000, type='milestone', milestone='first_drc_call', tool='run_drc')]})
        # Tampered records: path-like file field, bad frame types, hash-mismatched PNG on disk, duplicates.
        tframes = [
            dict(frame=1, t_ms=1000, kind='pcb', png=png_a1, override={'file': '../../../../results.json'}),
            dict(frame='2', t_ms=2000, kind='pcb', png=png_a2),   # string frame rejected
            dict(frame=True, t_ms=2001, kind='pcb', png=png_a2),  # bool frame rejected
            dict(frame=-3, t_ms=2002, kind='pcb', png=png_a2),    # negative rejected
            dict(frame=3, t_ms=-5, kind='pcb', png=png_a2),       # negative t_ms rejected
            dict(frame=4, t_ms=4000, kind='evil', png=png_a2),    # bad kind rejected
            dict(frame=5, t_ms=5000, kind='pcb', png=png_a2, override={'sha256': 'not-a-hash'}),
            dict(frame=6, t_ms=6000, kind='pcb', png=png_a2),     # PNG replaced on disk after hash recorded -> 422
            dict(frame=7, t_ms=7000, kind='pcb', png=png_a2),
            dict(frame=7, t_ms=7999, kind='pcb', png=png_a2),     # duplicate frame number skipped (first kept)
        ]
        ftamper = make_round(runs, TAMPER_ID, {'A': tframes}, {'A': []})
        (ftamper / 'A-review' / 'replay' / '000006.png').write_bytes(png_other)

        # Corrupt tail on frames.jsonl and events.jsonl.
        ftail = make_round(runs, TAIL_ID, {'A': [
            dict(frame=1, t_ms=1000, kind='pcb', png=png_a1),
            dict(frame=2, t_ms=2000, kind='pcb', png=png_a2),
        ]}, {'A': events_a})
        with (ftail / 'A-review' / 'replay' / 'frames.jsonl').open('ab') as f:
            f.write(b'{"t_ms": 3000, "frame": 3,')
        # Second corrupt-tail variant: full bad JSON line with newline then a valid record after it.
        fdir2 = runs / (RID2)
        make_round(runs, RID2, {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=png_a1),
                                      dict(frame=2, t_ms=2000, kind='pcb', png=png_a2)]}, {'A': []})
        fp2 = fdir2 / 'A-review' / 'replay' / 'frames.jsonl'
        original2 = fp2.read_bytes().split(b'\n')
        good_line1 = original2[0]
        extra_frame = b'{"t_ms":9000,"frame":9,"kind":"pcb","preview_v":2,"sha256":"' + sha(png_a1).encode() + b'","bytes":1,"file":"000009.png"}\n'
        fp2.write_bytes(good_line1 + b'\n{not json}\n' + extra_frame)
        (fdir2 / 'A-review' / 'replay' / '000009.png').write_bytes(png_a1)

        # Symlink escapes (when OS allows): replay dir -> outside dir, frame file -> outside file.
        flink = make_round(runs, LINK_ID, {'A': [dict(frame=1, t_ms=1000, kind='pcb', png=png_a1)]}, {'A': []})
        outside = Path(tmp) / 'outside'
        outside.mkdir()
        (outside / 'secret.json').write_text('{"outside_secret": 12345}', encoding='utf-8')
        links_ok = True
        try:
            # Symlink frame PNG on seat B to outside file.
            b_replay = flink / 'B-review' / 'replay'
            b_replay.mkdir(parents=True, exist_ok=True)
            os.symlink(outside / 'secret.json', b_replay / '000001.png')
            # Symlink whole replay dir on A? Keep A normal for first checks; test rdir symlink on separate review C not used -> replace B dir test below.
        except OSError:
            links_ok = False

        make_round(runs, OLD_ID, None, None)

        with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
            server.address = f'127.0.0.1:{server.server_port}'
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                base = server.address
                st, ct, body = req(base, f'/rounds/{RID}/replay/A/index')
                assert st == 200 and 'application/json' in ct, (st, body[:200])
                idx = json.loads(body)
                assert idx['v'] == 1 and idx['run'] == RID and idx['side'] == 'A' and idx['captured'] is True
                assert idx['bad_tail'] is False and idx['submit_ms'] == 56000
                assert [f['frame'] for f in idx['frames']] == [1, 2]
                for fr in idx['frames']:
                    assert set(fr) == {'frame', 't_ms', 'kind', 'preview_v', 'sha256'}, fr
                for ev in idx['events']:
                    assert ev['type'] in ('tool', 'milestone')
                    if ev['type'] == 'tool':
                        assert set(ev).issubset({'t_ms', 'type', 'tool', 'status', 'duration_ms'}), ev
                    else:
                        assert set(ev).issubset({'t_ms', 'type', 'milestone', 'tool'}), ev
                raw_idx_text = body.decode('utf-8')
                assert 'BACKEND_SECRET_ARG' not in raw_idx_text and 'BACKEND_SECRET_RES' not in raw_idx_text

                # Frame serving by bounded integer: canonical .png and plain integer.
                st1, ct1, body1 = req(base, f'/rounds/{RID}/replay/A/frames/1.png')
                assert st1 == 200 and 'image/png' in ct1 and body1 == png_a1, (st1, ct1)
                st1b, _, body1b = req(base, f'/rounds/{RID}/replay/A/frames/2')
                assert st1b == 200 and body1b == png_a2
                st_b1, _, body_b1 = req(base, f'/rounds/{RID}/replay/B/frames/1.png')
                assert st_b1 == 200 and body_b1 == png_b1

                # Invalid runs, sides, frame numbers and path traversal strings never leak files.
                bad_paths = [
                    '/rounds/not-a-run/replay/A/index', '/rounds/..%2f..%2fetc/replay/A/index',
                    '/rounds/20261227/replay/A/index', f'/rounds/{RID}/replay/C/index',
                    f'/rounds/{RID}/replay/a/index', f'/rounds/{RID}/replay/AB/index',
                    f'/rounds/{RID}/replay/..%2findex', f'/rounds/{RID}/replay/A%2f..%2fB/index',
                    f'/rounds/{RID}/replay/A/frames/0.png', f'/rounds/{RID}/replay/A/frames/0',
                    f'/rounds/{RID}/replay/A/frames/-1.png', f'/rounds/{RID}/replay/A/frames/+1.png',
                    f'/rounds/{RID}/replay/A/frames/1000000.png', f'/rounds/{RID}/replay/A/frames/99999999.png',
                    f'/rounds/{RID}/replay/A/frames/1.5.png', f'/rounds/{RID}/replay/A/frames/abc.png',
                    f'/rounds/{RID}/replay/A/frames/1.png.exe',
                    f'/rounds/{RID}/replay/A/frames/..%2f..%2fresults.json',
                    f'/rounds/{RID}/replay/A/frames/%2e%2e%2f%2e%2e%2ftask.json',
                    f'/rounds/{RID}/replay/A/frames/..%2f..%2f..%2f..%2fconfig.toml.png',
                    f'/rounds/{RID}/replay/A/frames/999.png',  # not present in index
                    f'/rounds/{RID}/replay/A/frames', f'/rounds/{RID}/replay/A/frames/1.png/extra',
                    f'/rounds/{RID}/replay/A/index/extra', f'/rounds/{RID}/replay/unknown',
                    f'/rounds/{RID}/replay/meta/extra', '/rounds/%2e%2e/replay/meta',
                    f'/files/{RID}/A-review/replay/000001.png',  # replay PNGs not in /files whitelist
                ]
                for p in bad_paths:
                    s, _, b = req(base, p)
                    assert 400 <= s < 500, (p, s, b[:200])
                    assert b != png_a1 and b != png_a2 and b'outside_secret' not in b, (p, s)

                # Meta endpoint and round_review stay strict and whitelisted.
                st_m, ct_m, b_m = req(base, f'/rounds/{RID}/replay/meta')
                assert st_m == 200 and 'application/json' in ct_m
                meta = json.loads(b_m)
                assert meta['run'] == RID and len(meta['lanes']) == 2 and isinstance(meta['neighbors'], dict)
                assert set(meta['lanes'][0]) <= {'side', 'model', 'effort', 'status', 'seconds', 'calls', 'previews', 'legacy_events'}
                assert set(meta['lanes'][0]['previews']['pcb']) <= {'available', 'sha256'}
                assert meta['lanes'][0]['legacy_events'] == ['00:05  run_drc']
                st_m404, _, _ = req(base, f'/rounds/20261227-199999-999999/replay/meta')
                assert st_m404 == 404

                # Old round without replay: captured=False, empty frames, still 200 index.
                st_o, _, b_o = req(base, f'/rounds/{OLD_ID}/replay/A/index')
                assert st_o == 200
                idx_o = json.loads(b_o)
                assert idx_o['captured'] is False and idx_o['frames'] == [] and idx_o['legacy_events'] == ['00:05  run_drc']

                # Tampered index: file field ignored, bad records skipped, hash-mismatched disk image rejected.
                s_ti, _, bt_i = req(base, f'/rounds/{TAMPER_ID}/replay/A/index')
                assert s_ti == 200
                ti = json.loads(bt_i)
                t_nums = [f['frame'] for f in ti['frames']]
                assert t_nums == [1, 6, 7], t_nums
                assert req(base, f'/rounds/{TAMPER_ID}/replay/A/frames/7.png')[2] == png_a2
                st77, _, bt77 = req(base, f'/rounds/{TAMPER_ID}/replay/A/frames/1.png')
                assert st77 == 200 and bt77 == png_a1  # real 000001.png served, never results.json
                s6, ct6, b6 = req(base, f'/rounds/{TAMPER_ID}/replay/A/frames/6.png')
                assert s6 == 422 and 'image/png' not in ct6 and b6 != png_other, (s6, b6[:120])

                # Corrupt tails: prior intact records kept, post-corrupt entries never served.
                s_tail, _, bt = req(base, f'/rounds/{TAIL_ID}/replay/A/index')
                assert s_tail == 200
                it = json.loads(bt)
                assert it['bad_tail'] is True and [f['frame'] for f in it['frames']] == [1, 2], it
                assert req(base, f'/rounds/{TAIL_ID}/replay/A/frames/1.png')[0] == 200
                assert req(base, f'/rounds/{TAIL_ID}/replay/A/frames/3.png')[0] == 404

                it2 = json.loads(req(base, f'/rounds/{RID2}/replay/A/index')[2])
                assert [f['frame'] for f in it2['frames']] == [1] and it2['bad_tail'] is True, it2
                assert req(base, f'/rounds/{RID2}/replay/A/frames/9.png')[0] == 404

                # Symlink tests for rdir and events.jsonl must be rejected with 4xx and no target bytes leaked.
                if not links_ok:
                    raise AssertionError('OS did not permit symlink creation for link-escape verification')
                sb, _, bb = req(base, f'/rounds/{LINK_ID}/replay/B/frames/1.png')
                assert 400 <= sb < 500 and b'outside_secret' not in bb, (sb, bb[:100])
                import shutil
                shutil.rmtree(flink / 'A-review' / 'replay')
                (outside / 'frames.jsonl').write_text(
                    json.dumps(dict(t_ms=1, frame=1, kind='pcb', preview_v=2, sha256=sha(png_a1), bytes=len(png_a1), file='000001.png')) + '\n',
                    encoding='utf-8')
                (outside / '000001.png').write_bytes(png_a1)
                os.symlink(outside, flink / 'A-review' / 'replay', target_is_directory=True)
                for p in (f'/rounds/{LINK_ID}/replay/A/index', f'/rounds/{LINK_ID}/replay/A/frames/1.png'):
                    sx, _, bx = req(base, p)
                    assert 400 <= sx < 500 and bx != png_a1, (p, sx)
                # Symlink events.jsonl inside a real replay dir is also refused.
                os.rmdir(flink / 'A-review' / 'replay')
                real_rdir = flink / 'A-review' / 'replay'
                real_rdir.mkdir()
                os.symlink(outside / 'secret.json', real_rdir / 'events.jsonl')
                sev, _, bev = req(base, f'/rounds/{LINK_ID}/replay/A/index')
                assert 400 <= sev < 500 and b'outside_secret' not in bev, (sev, bev[:100])
            finally:
                server.shutdown()
    with tempfile.TemporaryDirectory(prefix='r2-backend-edge-') as tmp:
        edge_runs = Path(tmp).resolve() / 'runs'
        edge_runs.mkdir(parents=True)
        with patch.object(arena, 'RUNS', edge_runs):
            test_malformed_fields_deep_nesting_and_junctions(Path(tmp).resolve())
    print('R2 BACKEND PASS', flush=True)


if __name__ == '__main__':
    main()
