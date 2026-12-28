"""R1 process replay capture checks: temp dirs and simulated contestants only, no real model calls."""
import hashlib, io, json, os, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import arena, judge  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


def render_png(text, w=320, h=240):
    img = Image.new('RGB', (w, h), (244, 244, 239))
    draw = ImageDraw.Draw(img)
    digest = hashlib.sha256(text.encode('utf-8')).digest()
    for i in range(4):
        x0 = 12 + i * 65 + (digest[i] % 7)
        y0 = 20 + (digest[i + 4] % 30)
        draw.rectangle((x0, y0, x0 + 45, y0 + 40), outline=(20, 40, 60), fill=(digest[i + 8], 120, 160))
    draw.text((14, 210), digest.hex()[:20], fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue(), w, h


class RenderJudge:
    """Deterministic in-process preview renderer; never invokes KiCad."""

    def preview(self, cli, folder, review, kind, project='Chase'):
        folder, review = Path(folder), Path(review)
        board_sha = sha((folder / f'{project}.kicad_pcb').read_bytes())
        src = (folder / f'{project}.kicad_{kind}').read_bytes()
        raw, w, h = render_png(kind + ':' + sha(src))
        review.mkdir(parents=True, exist_ok=True)
        tmp = review / f'{kind}.part.png'
        tmp.write_bytes(raw)
        tmp.replace(review / f'{kind}.png')
        meta = judge.preview_view(kind, judge.fitz.Rect(0, 0, w, h), 1.0, 0, 0, w, h, None)
        meta.update(png_sha256=sha(raw), png_bytes=len(raw))
        if kind == 'pcb':
            meta['board_sha256'] = board_sha
        mtmp = review / f'{kind}.view.json.part'
        mtmp.write_text(json.dumps(meta), encoding='utf-8')
        mtmp.replace(review / f'{kind}.view.json')
        return True

    def netlist(self, *a, **kw):
        return {'nets': 16}

    def audit(self, cli, folder, review, state, project='Chase'):
        review = Path(review)
        report = dict(coordinate_units='mm', violations=[], unconnected_items=[], schematic_parity=[])
        (review / 'drc.json').write_text(json.dumps(report), encoding='utf-8')
        state.update(erc=0, drc=0, open=0, parity=0, warns=0, nets=16, passed=True)

    def score(self, *a, **kw):
        return 88, [dict(group='验证', name='DRC 无错误', got=4, max=4, ok=True, note='合成裁判')]


class ScriptedDone:
    """Event stand-in whose wait() runs scripted mutations between 10s render ticks."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.flag = False
        self.timeouts = []

    def is_set(self):
        return self.flag

    def set(self):
        self.flag = True

    def wait(self, timeout=None):
        self.timeouts.append(timeout)
        if not self.steps:
            self.flag = True
            return True
        action = self.steps.pop(0)
        if isinstance(action, tuple) and action[0] == 'FINISH_WITH':
            action[1]()
            self.flag = True
        elif action == 'FINISH':
            self.flag = True
        elif action is not None:
            action()
        return self.flag


def write_starter(folder, project='Chase'):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{project}.kicad_pro').write_text('(kicad_pro)\n', encoding='utf-8')
    (folder / f'{project}.kicad_sch').write_text('(kicad_sch (version 20241229) (property "Reference" "R1"))\n', encoding='utf-8')
    (folder / f'{project}.kicad_pcb').write_text('(kicad_pcb (version 20241229))\n', encoding='utf-8')


def bump(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))


def run_render(folder, review, s, done, project='Chase'):
    with patch.object(arena, 'lane_project', return_value=project), \
            patch.object(arena, 'lane_judge', return_value=RenderJudge()):
        arena.render_loop(folder, review, s, done)


def test_consecutive_dedupe_per_kind_and_final_frame(base):
    rroot = base / 'Runs' / 'r-dedupe'
    folder, review = rroot / 'A', rroot / 'A-review'
    write_starter(folder)
    sch_path = folder / 'Chase.kicad_sch'
    pcb_path = folder / 'Chase.kicad_pcb'

    def same_bytes():
        bump(sch_path)
        bump(pcb_path)

    def change_pcb_mid():
        pcb_path.write_text(pcb_path.read_text(encoding='utf-8') + '  (gr_text "mid")\n', encoding='utf-8')
        bump(pcb_path)

    def change_both_late():
        sch_path.write_text(sch_path.read_text(encoding='utf-8') + ' (note "late-sch")\n', encoding='utf-8')
        pcb_path.write_text(pcb_path.read_text(encoding='utf-8') + '  (gr_text "late-pcb")\n', encoding='utf-8')
        bump(sch_path)
        bump(pcb_path)

    done = ScriptedDone([same_bytes, change_pcb_mid, ('FINISH_WITH', change_both_late)])
    t0 = time.monotonic() - 10.0
    with patch.object(arena, 'start_time', t0), \
            patch.object(arena.subprocess, 'Popen', side_effect=AssertionError('replay must not spawn processes')), \
            patch.object(arena.subprocess, 'run', side_effect=AssertionError('replay must not run subprocesses')):
        run_render(folder, review, dict(seconds=0, events=[]), done)

    assert done.timeouts and all(t == 10 for t in done.timeouts), done.timeouts
    records, complete = arena.read_replay_jsonl(review / 'replay' / 'frames.jsonl')
    assert complete
    # Tick 0: sch+pcb (2); tick 1: identical content despite mtime bump (0); tick 2: pcb change (1);
    # final close pass after last change: late sch + late pcb (2). Total = 5.
    assert len(records) == 5, records
    assert [r['frame'] for r in records] == [1, 2, 3, 4, 5]
    assert [r['kind'] for r in records] == ['sch', 'pcb', 'pcb', 'sch', 'pcb']
    t_vals = [r['t_ms'] for r in records]
    assert all(type(v) is int and v >= 0 for v in t_vals) and t_vals == sorted(t_vals), t_vals
    rdir = review / 'replay'
    for r in records:
        raw = (rdir / r['file']).read_bytes()
        assert r['sha256'] == sha(raw) and r['bytes'] == len(raw)
        assert r['preview_v'] == judge.VIEW_VERSION
    final = json.loads((review / 'preview.final.json').read_text('utf-8'))
    for kind in ('sch', 'pcb'):
        token = final['kinds'][kind]['token']
        kind_frames = [r for r in records if r['kind'] == kind]
        assert kind_frames[-1]['sha256'] == token == sha((review / f'{kind}.png').read_bytes())
    assert (rdir / '000001.png').is_file()

    # Non-consecutive v0 -> vB -> v0 per kind is kept (vB in between), consecutive repeat of vB is dropped.
    folder2, review2 = base / 'Runs' / 'r-dedupe2' / 'A', base / 'Runs' / 'r-dedupe2' / 'A-review'
    write_starter(folder2)
    sch2 = folder2 / 'Chase.kicad_sch'

    def only_sch(tag):
        sch2.write_text(f'(kicad_sch (note "{tag}"))\n', encoding='utf-8')
        bump(sch2)

    only_sch('v0')
    done2 = ScriptedDone([
        lambda: only_sch('vB'), lambda: only_sch('vB'), lambda: only_sch('v0'), 'FINISH',
    ])
    with patch.object(arena, 'start_time', t0):
        run_render(folder2, review2, dict(seconds=0, events=[]), done2)
    rec2, ok2 = arena.read_replay_jsonl(review2 / 'replay' / 'frames.jsonl')
    assert ok2
    sch_shas = [r['sha256'] for r in rec2 if r['kind'] == 'sch']
    assert len(sch_shas) == 3 and sch_shas[0] != sch_shas[1] and sch_shas[0] == sch_shas[2], sch_shas
    assert [r['kind'] for r in rec2 if r['kind'] == 'pcb'] == ['pcb']
    assert [r['frame'] for r in rec2] == list(range(1, len(rec2) + 1))
    assert arena.replay_round_status(rroot)['sides']['A']['frames'] == 5
    print('ok: per-side per-kind consecutive dedupe and final close frame', flush=True)


def test_shared_monotonic_zero(base):
    rroot = base / 'Runs' / 'r-clock'
    rev_a, rev_b = rroot / 'A-review', rroot / 'B-review'
    folder_a, folder_b = rroot / 'A', rroot / 'B'
    write_starter(folder_a)
    write_starter(folder_b)
    t0 = 1000.0
    clock = [t0 + 1.25]
    with patch.object(arena, 'start_time', t0), patch.object(arena.time, 'monotonic', lambda: clock[0]):
        done_a = threading.Event()
        done_a.set()
        run_render(folder_a, rev_a, dict(seconds=0, events=[]), done_a)
        clock[0] = t0 + 2.5
        done_b = threading.Event()
        done_b.set()
        run_render(folder_b, rev_b, dict(seconds=0, events=[]), done_b)

    a_fr, ok_a = arena.read_replay_jsonl(rev_a / 'replay' / 'frames.jsonl')
    b_fr, ok_b = arena.read_replay_jsonl(rev_b / 'replay' / 'frames.jsonl')
    assert ok_a and ok_b and a_fr and b_fr
    assert all(r['t_ms'] == 1250 for r in a_fr), a_fr
    assert all(r['t_ms'] == 2500 for r in b_fr), b_fr
    print('ok: both seats share start_time monotonic zero in ms', flush=True)


def test_shared_capacity_and_untouched_other_rounds(base):
    runs = base / 'Runs'
    other = runs / '20261226-000000-000001'
    (other / 'A-review').mkdir(parents=True)
    sentinel = other / 'A-review' / 'sch.png'
    sentinel.write_bytes(b'OTHER_ROUND_SENTINEL')
    (other / 'results.json').write_text('[{"keep": 1}]', encoding='utf-8')

    # Measure deterministic initial sch PNG size in a scratch area outside Runs.
    scratch = base / 'scratch' / 'A'
    write_starter(scratch)
    scratch_rev = base / 'scratch' / 'A-review'
    RenderJudge().preview(arena.CLI, scratch, scratch_rev, 'sch', project='Chase')
    one_sch = (scratch_rev / 'sch.png').stat().st_size

    folder_a, rev_a = runs / 'r-cap' / 'A', runs / 'r-cap' / 'A-review'
    folder_b, rev_b = runs / 'r-cap' / 'B', runs / 'r-cap' / 'B-review'
    write_starter(folder_a)
    write_starter(folder_b)
    s_a, s_b = dict(seconds=0, events=[]), dict(seconds=0, events=[])
    # Budget fits exactly ONE initial sch PNG for the WHOLE round. B goes first, takes it, and then B's
    # pcb (and all later frames on either seat) cannot fit. If capacity were per-seat, A would still save.
    with patch.object(arena, 'REPLAY_MAX_BYTES', one_sch):
        run_render(folder_b, rev_b, s_b, ScriptedDone(['FINISH']))
        run_render(folder_a, rev_a, s_a, ScriptedDone(['FINISH']))

    fb, _ = arena.read_replay_jsonl(rev_b / 'replay' / 'frames.jsonl')
    fa, _ = arena.read_replay_jsonl(rev_a / 'replay' / 'frames.jsonl')
    assert len(fb) == 1 and fb[0]['kind'] == 'sch', fb
    assert fa == [], fa
    assert not (rev_b / 'replay' / '000002.png').exists(), 'rejected frame must not leave a final PNG'
    st = arena.replay_round_status(runs / 'r-cap')
    assert st is not None and st['stopped'] is True and st['reason'] == 'capacity', st
    assert st['max_bytes'] == one_sch and st['png_bytes'] <= one_sch and st['used_bytes'] >= st['png_bytes']
    assert st['message'] and any('容量' in m for m in s_b['events']), s_b['events']
    assert arena.state_lane(s_a, {'currency': '¥', 'models': {}}, rev_a)['replay']['reason'] == 'capacity'
    assert sentinel.read_bytes() == b'OTHER_ROUND_SENTINEL'
    assert (other / 'results.json').read_text(encoding='utf-8') == '[{"keep": 1}]'
    print('ok: round-shared capacity stop, visible degradation, other rounds untouched', flush=True)


def test_frame_write_failures_and_corrupt_tail(base):
    real_write_bytes = Path.write_bytes
    real_open = Path.open

    # 1) PNG write failure (disk full) -> no index entry, snapshots stop, final preview still intact.
    folder1, rev1 = base / 'Runs' / 'r-pngfail' / 'A', base / 'Runs' / 'r-pngfail' / 'A-review'
    write_starter(folder1)
    s1 = dict(seconds=0, events=[])

    def fail_replay_png(self, data, *a, **kw):
        if self.parent.name == 'replay' and self.name.endswith('.png'):
            raise OSError(28, 'No space left on device')
        return real_write_bytes(self, data, *a, **kw)

    with patch.object(Path, 'write_bytes', fail_replay_png):
        run_render(folder1, rev1, s1, ScriptedDone(['FINISH']))
    fr1, _ = arena.read_replay_jsonl(rev1 / 'replay' / 'frames.jsonl')
    assert fr1 == []
    st1 = arena.replay_round_status(base / 'Runs' / 'r-pngfail')
    assert st1['stopped'] is True and st1['reason'] == 'write_error' and st1['message']
    assert any('回放' in m for m in s1['events']), s1['events']
    fin1 = json.loads((rev1 / 'preview.final.json').read_text('utf-8'))
    for kind in ('sch', 'pcb'):
        assert fin1['kinds'][kind]['ok'] is True
        assert fin1['kinds'][kind]['token'] == sha((rev1 / f'{kind}.png').read_bytes())

    # 2) Index append failure AFTER PNG write -> caught, stops snapshots, final preview intact.
    folder2, rev2 = base / 'Runs' / 'r-idxfail' / 'A', base / 'Runs' / 'r-idxfail' / 'A-review'
    write_starter(folder2)

    def fail_frames_open(self, mode='r', *a, **kw):
        if self.name == 'frames.jsonl' and 'a' in mode:
            raise OSError(28, 'No space left on device')
        return real_open(self, mode, *a, **kw)

    with patch.object(Path, 'open', fail_frames_open):
        run_render(folder2, rev2, dict(seconds=0, events=[]), ScriptedDone(['FINISH']))
    st2 = arena.replay_round_status(base / 'Runs' / 'r-idxfail')
    assert st2['stopped'] is True and st2['reason'] == 'write_error', st2
    fin2 = json.loads((rev2 / 'preview.final.json').read_text('utf-8'))
    assert fin2['kinds']['pcb']['ok'] is True

    # 3) Corrupt last line of frames.jsonl mid-round -> stops snapshots with notice, never appends onto
    # broken tail, final preview still updated; reader skips corrupt last line.
    folder3, rev3 = base / 'Runs' / 'r-corrupt-fr' / 'A', base / 'Runs' / 'r-corrupt-fr' / 'A-review'
    write_starter(folder3)
    run_render(folder3, rev3, dict(seconds=0, events=[]), ScriptedDone(['FINISH']))
    fp3 = rev3 / 'replay' / 'frames.jsonl'
    with fp3.open('ab') as f:
        f.write(b'{"t_ms": 999, "frame":')
    before_raw = fp3.read_bytes()
    pcb3 = folder3 / 'Chase.kicad_pcb'
    pcb3.write_text(pcb3.read_text(encoding='utf-8') + '  (gr_text "after-corrupt")\n', encoding='utf-8')
    bump(pcb3)
    run_render(folder3, rev3, dict(seconds=0, events=[]), ScriptedDone(['FINISH']))
    assert fp3.read_bytes() == before_raw, 'writer must not append after a corrupt trailing line'
    st3 = arena.replay_round_status(base / 'Runs' / 'r-corrupt-fr')
    assert st3['stopped'] is True and st3['reason'] == 'index_corrupt', st3
    rec3, complete3 = arena.read_replay_jsonl(fp3)
    assert len(rec3) == 2 and complete3 is False, (len(rec3), complete3)
    fin3 = json.loads((rev3 / 'preview.final.json').read_text('utf-8'))
    assert fin3['kinds']['pcb']['token'] == sha((rev3 / 'pcb.png').read_bytes())
    print('ok: frame PNG/index write failures and corrupt last line preserve final preview', flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix='arena-r1-frames-') as tmp:
        root = Path(tmp).resolve()
        for i, fn in enumerate((
            test_consecutive_dedupe_per_kind_and_final_frame,
            test_shared_monotonic_zero,
            test_shared_capacity_and_untouched_other_rounds,
            test_frame_write_failures_and_corrupt_tail,
        )):
            d = root / f'u{i}'
            d.mkdir()
            fn(d)
    print('R1 REPLAY FRAMES PASS', flush=True)


if __name__ == '__main__':
    main()
