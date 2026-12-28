"""R1 process replay capture checks: temp dirs and simulated contestants only, no real model calls."""
import hashlib, io, json, os, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def _fixture_drc_result(verdict='PASS', status='clean', failure_mode='none', problems=None, extra_meta=None):
    meta = dict(available=True, report_status=status, actionable_violations=0 if verdict == 'PASS' else 2,
                unconnected_items=0, courtyard_issues=0, completeness_problems=problems or [])
    if extra_meta:
        meta.update(extra_meta)
    sc = dict(verdict=verdict, failure_mode=failure_mode, metadata=meta, findings=[])
    return dict(structuredContent=sc, content=[{'type': 'text', 'text': 'DRC envelope text (never logged)'}])


if sys.argv[1:2] == ['replay-fixture']:
    # Simulated contestant subprocess: reads prompt, emits JSONL events, edits saved board files.
    sys.stdin.buffer.read()
    mode_arg, project = sys.argv[2], sys.argv[3]
    cwd = Path.cwd()
    side = cwd.name
    pcb = cwd / f'{project}.kicad_pcb'
    sch = cwd / f'{project}.kicad_sch'

    def emit(obj):
        print(json.dumps(obj, ensure_ascii=True), flush=True)

    def touch(path, tag):
        text = '\n(note "%s")\n' % tag if path.suffix == '.kicad_sch' else '\n  (gr_text "%s")\n' % tag
        path.write_bytes(path.read_bytes() + text.encode('utf-8'))
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))

    if mode_arg == 'submit':
        time.sleep(0.6)  # First render pass captures starter board before the contestant edits.
        emit(dict(type='item.started', item=dict(id='d0', type='mcp_tool_call', tool='run_drc', arguments={})))
        emit(dict(type='item.completed', item=dict(
            id='d0', type='mcp_tool_call', tool='run_drc', status='completed',
            result=_fixture_drc_result('FAIL', 'findings', 'design'))))
        emit(dict(type='item.started', item=dict(
            id='cmd1', type='command_execution', command='echo FIXTURE_SECRET_CMD')))
        emit(dict(type='item.started', item=dict(
            id='badtool', type='mcp_tool_call', tool='run_shell', arguments={'cmd': 'FIXTURE_SECRET_RUN_SHELL'})))
        touch(pcb, f'fixture-pcb-{side}-{time.time_ns()}')
        if side == 'A':
            touch(sch, f'fixture-sch-{side}-{time.time_ns()}')
        emit(dict(type='item.started', item=dict(
            id='w1', type='mcp_tool_call', tool='sch_add_wire', arguments={'note': 'FIXTURE_SECRET_WIRE'})))
        emit(dict(type='item.completed', item=dict(
            id='w1', type='mcp_tool_call', tool='sch_add_wire', status='completed',
            result={'content': [{'type': 'text', 'text': 'FIXTURE_SECRET_RESULT'}]})))
        time.sleep(0.6)
        emit(dict(type='item.started', item=dict(id='d1', type='mcp_tool_call', tool='run_drc', arguments={})))
        emit(dict(type='item.completed', item=dict(
            id='d1', type='mcp_tool_call', tool='run_drc', status='completed', result=_fixture_drc_result())))
        emit(dict(type='item.completed', item=dict(type='agent_message', text='FIXTURE_SECRET_MODEL_TEXT')))
        emit(dict(type='turn.completed', usage={'input_tokens': 10, 'output_tokens': 5}))
        sys.exit(0)

    if mode_arg == 'stop':
        emit(dict(type='item.started', item=dict(
            id='s0', type='mcp_tool_call', tool='sch_add_wire', arguments={})))
        emit(dict(type='item.completed', item=dict(
            id='s0', type='mcp_tool_call', tool='sch_add_wire', status='completed', result={'content': []})))
        emit(dict(type='item.started', item=dict(id='d0', type='mcp_tool_call', tool='run_drc', arguments={})))
        touch(pcb, f'stop-pcb-{side}-{time.time_ns()}')
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(0.2)
        sys.exit(0)

    sys.exit(2)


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

    def __init__(self):
        self.preview_calls = []

    def preview(self, cli, folder, review, kind, project='Chase'):
        self.preview_calls.append(kind)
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


def run_render(folder, review, s, done, project='Chase', judge_obj=None):
    j = judge_obj or RenderJudge()
    with patch.object(arena, 'lane_project', return_value=project), \
            patch.object(arena, 'lane_judge', return_value=j):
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
    j = RenderJudge()
    with patch.object(arena, 'start_time', t0), \
            patch.object(arena.subprocess, 'Popen', side_effect=AssertionError('replay must not spawn processes')), \
            patch.object(arena.subprocess, 'run', side_effect=AssertionError('replay must not run subprocesses')):
        run_render(folder, review, dict(seconds=0, events=[]), done, judge_obj=j)
    # render_loop alone performs 7 exports (sch x3: initial/touched/final, pcb x4: initial/touched/mid-change/final); replay adds zero.
    assert j.preview_calls == ['sch', 'pcb', 'sch', 'pcb', 'pcb', 'sch', 'pcb'], j.preview_calls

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


def test_tool_whitelist_and_drc_milestones(base):
    review = base / 'Runs' / 'r-tools' / 'A-review'
    review.mkdir(parents=True)
    secrets = ['ARG_SECRET_A', 'TEXT_SECRET_B', 'ERR_SECRET_C', 'SHELL_SECRET_D', 'CMD_SECRET_E',
               'MSG_SECRET_F', 'THINK_SECRET_G', 'RUN_SHELL_SECRET_H']
    clean_sc = _fixture_drc_result('PASS', 'clean', 'none', extra_meta={
        'detail_mode': 'bounded', 'omitted_findings': 0, 'total_findings': 0,
    })
    clean_sc['structured_content'] = clean_sc.pop('structuredContent')
    events = [
        dict(type='item.started', item=dict(id='d1', type='mcp_tool_call', tool='run_drc', arguments={'token': 'ARG_SECRET_A'})),
        dict(type='item.completed', item=dict(
            id='d1', type='mcp_tool_call', tool='run_drc', status='completed',
            arguments={'token': 'ARG_SECRET_A'},
            result=_fixture_drc_result('FAIL', 'findings', 'design') | {'content': [{'type': 'text', 'text': 'TEXT_SECRET_B'}]})),
        # Continuation paging of an old report must NOT count as a fresh verified pass.
        dict(type='item.completed', item=dict(
            id='d2', type='mcp_tool_call', tool='run_drc', status='completed',
            arguments={'report_token': 'a' * 32, 'detail_limit': 5},
            result=_fixture_drc_result('PASS', 'clean', 'none', extra_meta={'detail_mode': 'bounded'}))),
        # Tool completed without error but DRC has warnings -> not a clean pass.
        dict(type='item.completed', item=dict(
            id='d3', type='mcp_tool_call', tool='run_drc', status='completed',
            arguments={}, result=_fixture_drc_result('WARN', 'findings', 'none'))),
        # Incomplete evidence -> not conclusive.
        dict(type='item.completed', item=dict(
            id='d4', type='mcp_tool_call', tool='run_drc', status='completed',
            arguments={}, result=_fixture_drc_result('PASS', 'incomplete', 'configuration', ['missing parity']))),
        # Bare completion with no verifiable verdict -> not a verified pass.
        dict(type='item.completed', item=dict(
            id='d5', type='mcp_tool_call', tool='run_drc', status='completed',
            result={'content': [{'type': 'text', 'text': 'ok done'}]})),
        # available=False even with PASS label -> not verified.
        dict(type='item.completed', item=dict(
            id='d6', type='mcp_tool_call', tool='run_drc', status='completed',
            arguments={}, result=_fixture_drc_result('PASS', 'clean', 'none', extra_meta={'available': False}))),
        # Failed tool call returning PASS payload must not count.
        dict(type='item.completed', item=dict(
            id='d7', type='mcp_tool_call', tool='run_drc', status='failed',
            arguments={}, error={'message': 'ERR_SECRET_C'}, result=_fixture_drc_result())),
        dict(type='item.started', item=dict(id='w1', type='mcp_tool_call', tool='sch_add_wire', arguments={'x': 'ARG_SECRET_A'})),
        dict(type='item.completed', item=dict(
            id='w1', type='mcp_tool_call', tool='sch_add_wire', status='completed',
            result={'content': [{'type': 'text', 'text': 'TEXT_SECRET_B'}]})),
        # Duplicate completion for same call id must not duplicate recorded terminal event.
        dict(type='item.completed', item=dict(id='w1', type='mcp_tool_call', tool='sch_add_wire', status='completed', result={})),
        dict(type='item.started', item=dict(id='e1', type='mcp_tool_call', tool='pcb_add_track', arguments={})),
        dict(type='item.failed', item=dict(
            id='e1', type='mcp_tool_call', tool='pcb_add_track', status='failed', error={'message': 'ERR_SECRET_C'})),
        # Non-whitelisted tools.
        dict(type='item.started', item=dict(id='x1', type='mcp_tool_call', tool='shell', arguments={'cmd': 'SHELL_SECRET_D'})),
        dict(type='item.completed', item=dict(id='x1', type='mcp_tool_call', tool='exec_command', result={})),
        dict(type='item.started', item=dict(id='x2', type='mcp_tool_call', tool='run_shell', arguments={'cmd': 'RUN_SHELL_SECRET_H'})),
        dict(type='item.started', item=dict(id='x3', type='mcp_tool_call', tool='mystery_tool', arguments={})),
        # Non-MCP items and model text must never land in events.jsonl.
        dict(type='item.started', item=dict(type='command_execution', command='CMD_SECRET_E')),
        dict(type='item.completed', item=dict(type='agent_message', text='MSG_SECRET_F')),
        dict(type='item.completed', item=dict(type='reasoning', text='THINK_SECRET_G')),
        dict(type='turn.completed', usage={'input_tokens': 7, 'output_tokens': 3}),
    ]
    # A genuinely clean fresh run_drc pass (snake_case structured_content + bounded detail view).
    events.append(dict(type='item.started', item=dict(id='d8', type='mcp_tool_call', tool='run_drc', arguments={'detail_limit': 0})))
    events.append(dict(type='item.completed', item=dict(
        id='d8', type='mcp_tool_call', tool='run_drc', status='completed', arguments={'detail_limit': 0}, result=clean_sc)))
    # A later clean pass must not emit a second first_drc_pass milestone.
    events.append(dict(type='item.completed', item=dict(
        id='d9', type='mcp_tool_call', tool='run_drc', status='completed', arguments={}, result=_fixture_drc_result())))

    raw_in = '\n'.join(json.dumps(e, ensure_ascii=False) for e in events) + '\n'
    for token in secrets:
        assert token in raw_in, f'fixture forgot to feed secret {token}'

    s = arena.fresh(mode='standard')[0]
    clock = [time.monotonic()]
    with patch.object(arena, 'start_time', clock[0] - 3.25), patch.object(arena.time, 'monotonic', lambda: clock[0]):
        arena.consume(SimpleNamespace(stdout=io.StringIO(raw_in)), s, review)

    ev_path = review / 'replay' / 'events.jsonl'
    raw_bytes = ev_path.read_bytes()
    for token in secrets:
        assert token.encode('utf-8') not in raw_bytes, token
    for forbidden_key in (b'arguments', b'result', b'command_execution', b'agent_message', b'reasoning', b'usage', b'"server"'):
        assert forbidden_key not in raw_bytes, forbidden_key

    records, complete = arena.read_replay_jsonl(ev_path)
    assert complete
    allowed_keys = {
        'tool': {'t_ms', 'type', 'tool', 'status', 'duration_ms'},
        'milestone': {'t_ms', 'type', 'milestone', 'tool'},
    }
    tool_records = [r for r in records if r.get('type') == 'tool']
    milestones = [r for r in records if r.get('type') == 'milestone']
    assert len(tool_records) + len(milestones) == len(records)
    tms = [r['t_ms'] for r in records]
    assert tms and all(v == 3250 for v in tms), tms
    for r in tool_records:
        assert set(r).issubset(allowed_keys['tool']) and set(r) >= {'t_ms', 'type', 'tool', 'status'}
        assert r['tool'] in arena.MODE_TOOLS['standard'], r
        assert r['status'] in ('started', 'completed', 'failed')
        if r['status'] != 'started':
            assert type(r.get('duration_ms')) is int and r['duration_ms'] >= 0, r
    for r in milestones:
        assert set(r).issubset(allowed_keys['milestone'])
        assert r['milestone'] in ('first_drc_call', 'first_drc_pass', 'submit', 'stop')

    seen_tools = {r['tool'] for r in tool_records}
    assert not ({'run_shell', 'shell', 'exec_command', 'mystery_tool'} & seen_tools)
    assert {'sch_add_wire', 'pcb_add_track', 'run_drc'} <= seen_tools
    assert len([r for r in tool_records if r.get('tool') == 'sch_add_wire' and r['status'] == 'completed']) == 1
    assert any(r['tool'] == 'run_drc' and r['status'] == 'completed' for r in tool_records)
    assert any(r['tool'] == 'pcb_add_track' and r['status'] == 'failed' for r in tool_records)

    calls_ms = [r for r in milestones if r['milestone'] == 'first_drc_call']
    pass_ms = [r for r in milestones if r['milestone'] == 'first_drc_pass']
    assert len(calls_ms) == 1 and len(pass_ms) == 1, milestones
    assert calls_ms[0]['t_ms'] <= pass_ms[0]['t_ms']
    assert records.index(calls_ms[0]) < records.index(pass_ms[0])
    assert any('首次通过' in m for m in s['events']), s['events']
    # Both distinct visible notices fit and appear separately on a short first-call -> first-pass sequence.
    rev_short = base / 'Runs' / 'r-tools-drc-notice' / 'A-review'
    rev_short.mkdir(parents=True, exist_ok=True)
    s_short = arena.fresh(mode='standard')[0]
    short_in = '\n'.join(json.dumps(e) for e in [
        dict(type='item.started', item=dict(id='sd', type='mcp_tool_call', tool='run_drc')),
        dict(type='item.completed', item=dict(
            id='sd', type='mcp_tool_call', tool='run_drc', status='completed', result=_fixture_drc_result())),
    ])
    arena.consume(SimpleNamespace(stdout=io.StringIO(short_in)), s_short, rev_short)
    joined_short = '\n'.join(s_short['events'])
    assert '首次调用 DRC' in joined_short and '首次通过' in joined_short, s_short['events']

    # Strict per-mode tool whitelist: legacy mode excludes standard-only pcb_delete_items.
    rev_leg = base / 'Runs' / 'r-tools' / 'B-review'
    rev_leg.mkdir(parents=True, exist_ok=True)
    s_leg = arena.fresh(mode='legacy')[0]
    leg_in = '\n'.join(json.dumps(e) for e in [
        dict(type='item.started', item=dict(id='l1', type='mcp_tool_call', tool='pcb_delete_items')),
        dict(type='item.started', item=dict(id='l2', type='mcp_tool_call', tool='sch_add_wire')),
    ])
    arena.consume(SimpleNamespace(stdout=io.StringIO(leg_in)), s_leg, rev_leg)
    leg_recs, _ = arena.read_replay_jsonl(rev_leg / 'replay' / 'events.jsonl')
    leg_tools = {r['tool'] for r in leg_recs if r.get('type') == 'tool'}
    assert 'sch_add_wire' in leg_tools and 'pcb_delete_items' not in leg_tools, leg_tools
    print('ok: strict tool whitelist and separate first DRC call/pass milestones', flush=True)


def test_drc_pass_strict_evidence_and_paging(base):
    clean_md = dict(available=True, report_status='clean', actionable_violations=0,
                    unconnected_items=0, courtyard_issues=0, completeness_problems=[])

    def run_case(name, md, paging_started=False, paging_completed=False, start_anon=False, end_anon=False,
                 sc_extra=None, res_extra=None, end_extra=None, expect_pass=False):
        review = base / 'Runs' / ('r-drc-' + name) / 'A-review'
        review.mkdir(parents=True)
        s = dict(events=[], calls=0, seconds=0, mode='standard')
        item = dict(type='mcp_tool_call', id='probe', tool='run_drc')
        if start_anon:
            item.pop('id', None)
            end_item_base = {k: v for k, v in item.items()}
        else:
            end_item_base = dict(item)
        if end_anon:
            end_item_base.pop('id', None)
        start_args = {'report_token': 'PAGED_SECRET_TOKEN_' + name, 'detail_limit': 5} if paging_started else {'note': 'ARGS_SECRET_' + name}
        end = dict(type='item.completed', item=dict(end_item_base, status='completed',
                   result=dict(structuredContent=dict(verdict='PASS', failure_mode='none', metadata=md,
                                                     findings=[]))))
        if paging_completed:
            end['item']['arguments'] = {'report_token': 'PAGED_SECRET_TOKEN_' + name}
        if sc_extra:
            end['item']['result']['structuredContent'].update(sc_extra)
        if res_extra:
            end['item']['result'].update(res_extra)
        if end_extra:
            end['item'].update(end_extra)
        lines = [dict(type='item.started', item=dict(item, arguments=start_args)), end]
        raw = '\n'.join(json.dumps(x) for x in lines) + '\n'
        arena.consume(SimpleNamespace(stdout=io.StringIO(raw)), s, review)
        raw_ev = (review / 'replay' / 'events.jsonl').read_text(encoding='utf-8')
        assert 'PAGED_SECRET_TOKEN_' + name not in raw_ev
        assert 'ARGS_SECRET_' + name not in raw_ev
        assert 'PAGED_SECRET_TOKEN' not in json.dumps(s, ensure_ascii=False)
        assert 'ARGS_SECRET_' + name not in json.dumps(s, ensure_ascii=False)
        recs, ok = arena.read_replay_jsonl(review / 'replay' / 'events.jsonl')
        assert ok
        tools = [r for r in recs if r.get('type') == 'tool']
        # Call records are preserved regardless of whether DRC pass was proven.
        assert any(r['tool'] == 'run_drc' and r['status'] == 'started' for r in tools), (name, tools)
        end_tools = [r for r in tools if r['tool'] == 'run_drc' and r['status'] != 'started']
        assert end_tools and all('duration_ms' in r and 'arguments' not in r for r in end_tools), (name, end_tools)
        ms = [r['milestone'] for r in recs if r.get('type') == 'milestone']
        assert ms.count('first_drc_call') == 1, (name, ms)
        assert ('first_drc_pass' in ms) == expect_pass, (name, 'got pass=' + str('first_drc_pass' in ms), recs)
        return review, s, recs

    run_case('valid', clean_md, expect_pass=True)
    run_case('empty-md', {}, expect_pass=False)
    # Every single required metadata key is mandatory.
    for key in list(clean_md.keys()):
        md_missing = {k: v for k, v in clean_md.items() if k != key}
        run_case('missing-' + key, md_missing, expect_pass=False)
    # Unknown or non-clean report_status strings never pass.
    for bad_status in ('unknown', 'partial', 'incomplete', 'findings', '', None, 1):
        run_case('status-' + str(bad_status), dict(clean_md, report_status=bad_status), expect_pass=False)
    # available must be explicit True (False, 1, missing rejected).
    for bad_avail in (False, 1, 0, 'true'):
        run_case('avail-' + str(bad_avail), dict(clean_md, available=bad_avail), expect_pass=False)
    # Non-zero or non-int counts rejected.
    for field in ('actionable_violations', 'unconnected_items', 'courtyard_issues'):
        run_case('count1-' + field, dict(clean_md, **{field: 1}), expect_pass=False)
        run_case('countbool-' + field, dict(clean_md, **{field: False}), expect_pass=False)
    # Non-empty or non-list completeness_problems rejected.
    run_case('comp-nonempty', dict(clean_md, completeness_problems=['x']), expect_pass=False)
    run_case('comp-str', dict(clean_md, completeness_problems=''), expect_pass=False)  # str '' is falsy but not list

    # Paging token only on item.started (completed has no arguments at all), with and without call id.
    run_case('paged-started-only', clean_md, paging_started=True, paging_completed=False, expect_pass=False)
    run_case('paged-completed-only', clean_md, paging_started=False, paging_completed=True, expect_pass=False)
    run_case('paged-anon', clean_md, paging_started=True, paging_completed=False, start_anon=True, end_anon=True,
             expect_pass=False)
    # Failed terminal item carrying a PASS payload never passes and is recorded as failed.
    run_case('failed-item-pass-payload', clean_md, end_extra={'status': 'failed', 'error': {'message': 'SECRET_FAIL_MSG'}},
             expect_pass=False)
    # Explicit error flags inside result or structured content override PASS text.
    run_case('isError-result', clean_md, res_extra={'isError': True}, expect_pass=False)
    run_case('is_error-sc', clean_md, sc_extra={'is_error': True}, expect_pass=False)
    run_case('error-field-sc', clean_md, sc_extra={'error': 'SECRET_SC_ERR'}, expect_pass=False)
    run_case('md-nonempty-count-str', dict(clean_md, actionable_violations='0'), expect_pass=False)
    run_case('failure-mode-md', dict(clean_md, failure_mode='environment'), expect_pass=False)
    run_case('failure-mode-sc', clean_md, sc_extra={'failure_mode': 'environment'}, expect_pass=False)
    # Truncation signals at result, structuredContent and metadata levels all block pass.
    run_case('truncated-result', clean_md, res_extra={'truncated': True}, expect_pass=False)
    run_case('truncated-text', clean_md, res_extra={'content': [{'type': 'text', 'text': 'evidence is incomplete or potentially truncated'}]},
             expect_pass=False)
    run_case('truncated-sc', clean_md, sc_extra={'truncated': True}, expect_pass=False)
    run_case('truncated-md', dict(clean_md, truncated=True), expect_pass=False)
    run_case('omitted-findings-md', dict(clean_md, omitted_findings=2), expect_pass=False)

    # After many rejected look-alikes, one genuine clean report still earns the single first_drc_pass.
    review = base / 'Runs' / 'r-drc-eventually-valid' / 'A-review'
    review.mkdir(parents=True)
    s = dict(events=[], calls=0, seconds=0, mode='standard')
    seq = [
        dict(type='item.started', item=dict(id='p1', type='mcp_tool_call', tool='run_drc',
                                           arguments={'report_token': 'SECRET_PAGING', 'detail_limit': 5})),
        dict(type='item.completed', item=dict(id='p1', type='mcp_tool_call', tool='run_drc', status='completed',
                                              result=dict(structuredContent=dict(
                                                  verdict='PASS', failure_mode='none', metadata=clean_md, findings=[])))),
        dict(type='item.completed', item=dict(id='e1', type='mcp_tool_call', tool='run_drc', status='completed',
                                              result=dict(structuredContent=dict(
                                                  verdict='PASS', failure_mode='none', metadata={}, findings=[])))),
        dict(type='item.started', item=dict(id='ok1', type='mcp_tool_call', tool='run_drc', arguments={})),
        dict(type='item.completed', item=dict(id='ok1', type='mcp_tool_call', tool='run_drc', status='completed',
                                              result=dict(structuredContent=dict(
                                                  verdict='PASS', failure_mode='none', metadata=clean_md, findings=[])))),
    ]
    arena.consume(SimpleNamespace(stdout=io.StringIO('\n'.join(json.dumps(x) for x in seq))), s, review)
    raw_ev = (review / 'replay' / 'events.jsonl').read_text(encoding='utf-8')
    assert 'SECRET_PAGING' not in raw_ev
    assert raw_ev.count('first_drc_pass') == 1
    recs, _ = arena.read_replay_jsonl(review / 'replay' / 'events.jsonl')
    assert len([r for r in recs if r.get('type') == 'tool' and r['tool'] == 'run_drc' and r['status'] == 'completed']) == 3
    print('ok: DRC pass requires explicit clean complete report and blocks paged/error/truncated cases', flush=True)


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


def test_event_write_failures_and_corrupt_tail(base):
    real_open = Path.open
    # 4) Corrupt last line of events.jsonl injected DURING consume -> consume keeps counting usage/calls,
    # never appends onto corrupt tail, marks events_stopped visibly.
    rev4 = base / 'Runs' / 'r-corrupt-ev' / 'A-review'
    rev4.mkdir(parents=True, exist_ok=True)
    ev4_lines = [
        dict(type='item.started', item=dict(id='k1', type='mcp_tool_call', tool='sch_add_wire')),
        dict(type='item.completed', item=dict(id='k1', type='mcp_tool_call', tool='sch_add_wire', status='completed', result={})),
        dict(type='item.started', item=dict(id='k2', type='mcp_tool_call', tool='run_drc')),
        dict(type='item.completed', item=dict(
            id='k2', type='mcp_tool_call', tool='run_drc', status='completed', result=_fixture_drc_result())),
        dict(type='item.completed', item=dict(type='agent_message', text='later message survives in message')),
        dict(type='turn.completed', usage={'input_tokens': 33, 'output_tokens': 7}),
    ]
    lines_str = [json.dumps(e) + '\n' for e in ev4_lines]
    ev4_path = rev4 / 'replay' / 'events.jsonl'
    frag = b'{"t_ms": 1, "type": "bro'

    class CleanHookStream:
        def __init__(self):
            self.idx = 0
            self.corrupted = False

        def __iter__(self):
            return self

        def __next__(self):
            if not self.corrupted and self.idx == 2:
                self.corrupted = True
                ev4_path.parent.mkdir(parents=True, exist_ok=True)
                with ev4_path.open('ab') as f:
                    f.write(frag)
            if self.idx >= len(lines_str):
                raise StopIteration
            line = lines_str[self.idx]
            self.idx += 1
            return line

    s4 = arena.fresh()[0]
    arena.consume(SimpleNamespace(stdout=CleanHookStream()), s4, rev4)
    assert s4['calls'] == 2 and s4['usage']['input_tokens'] == 33 and s4['usage']['output_tokens'] == 7, s4
    assert s4['message'] == 'later message survives in message'
    raw4 = ev4_path.read_bytes()
    assert raw4.endswith(frag) and raw4.count(frag) == 1, raw4[-200:]
    rec4, ok4 = arena.read_replay_jsonl(ev4_path)
    assert ok4 is False and rec4 and all(r.get('type') in ('tool', 'milestone') for r in rec4)
    st4 = arena.replay_round_status(base / 'Runs' / 'r-corrupt-ev')
    assert st4['sides']['A']['events_stopped'] is True and st4['sides']['A']['events_reason'], st4

    # 5) Direct OSError opening events.jsonl for append -> consume never raises, stats unaffected.
    rev5 = base / 'Runs' / 'r-evos' / 'A-review'
    rev5.mkdir(parents=True, exist_ok=True)

    def fail_events_open(self, mode='r', *a, **kw):
        if self.name == 'events.jsonl' and 'a' in mode:
            raise OSError(5, 'I/O error')
        return real_open(self, mode, *a, **kw)

    s5 = arena.fresh()[0]
    raw5 = '\n'.join(json.dumps(e) for e in ev4_lines) + '\n'
    with patch.object(Path, 'open', fail_events_open):
        arena.consume(SimpleNamespace(stdout=io.StringIO(raw5)), s5, rev5)
    assert s5['calls'] == 2 and s5['usage']['input_tokens'] == 33
    st5 = arena.replay_round_status(base / 'Runs' / 'r-evos')
    assert st5['sides']['A']['events_stopped'] is True
    print('ok: events write/corrupt-tail degradation never breaks consume stats', flush=True)


class FakeApi:
    def poll(self):
        return None

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


def _run_simulated_race(base, case, watchdog_fn=None):
    import subprocess as sp
    runs = base / 'Runs'
    meta = {k: arena.DEFAULT_TASK[k] for k in arena.tasks.PUBLIC_FIELDS}
    limit = 60
    mode = arena.DEFAULT_MODE
    brief_text = 'R1 离线模拟题面'
    real_popen = sp.Popen
    real_run = sp.run
    real_listdir = os.listdir
    known_sockets = set()
    fixture_procs = []

    with patch.object(arena, 'RUNS', runs):
        runs.mkdir(parents=True, exist_ok=True)
        folder, _ = arena._create_round_dir(meta, brief_text, mode, 1)
    next_lanes = arena.fresh()
    for s in next_lanes:
        s.update(task_id=meta['id'], task_version=meta.get('task_version', meta.get('version', 1)),
                 score_version=meta['score_version'], limit=limit, project=meta['project'])

    def fake_command(f, model, effort, m=arena.DEFAULT_MODE):
        return [sys.executable, '-B', str(Path(__file__).resolve()), 'replay-fixture', case, meta['project']]

    def guarded_popen(args, *a, **kw):
        sargs = [str(x) for x in args]
        if 'replay-fixture' in sargs:
            assert Path(sargs[0]).resolve() == Path(sys.executable).resolve()
            assert Path(kw['cwd']).resolve().is_relative_to(runs.resolve())
            p = real_popen(args, *a, **kw)
            fixture_procs.append(p)
            return p
        if len(sargs) > 1 and sargs[1] == 'api-server':
            if '--socket' in sargs:
                known_sockets.add(sargs[sargs.index('--socket') + 1])
            return FakeApi()
        raise AssertionError(f'Unexpected child process (real model/KiCad forbidden): {sargs[:4]}')

    def guarded_run(args, *a, **kw):
        sargs = [str(x) for x in args]
        assert len(sargs) >= 4 and sargs[1].endswith(('verify.py', 'preflight.py')), f'Unexpected subprocess.run: {sargs}'
        if sargs[1].endswith('preflight.py'):
            assert len(sargs) >= 5
            fdir = Path(sargs[2])
            rdir = fdir.parent / (fdir.name + '-review')
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / 'preflight.json').write_text(
                json.dumps({'mode': sargs[4], 'ok': True, 'stage': 'complete'}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')

    def guarded_listdir(p):
        if str(p) == r'\\.\pipe':
            return list(known_sockets)
        return real_listdir(p)

    def safe_kill(p):
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass

    wd = None
    with patch.multiple(
        arena, RUNS=runs, PRICING_FILE=base / 'pricing.json', run_dir=folder, lanes=next_lanes,
        round_ctx=None, series_plan=None, series_state=None, series_stop_reason=None, busy=True,
    ), patch.object(arena, 'lane_judge', return_value=RenderJudge()), \
            patch.object(arena, 'command', fake_command), \
            patch.object(arena.subprocess, 'Popen', side_effect=guarded_popen), \
            patch.object(arena.subprocess, 'run', side_effect=guarded_run), \
            patch.object(arena.os, 'listdir', side_effect=guarded_listdir), \
            patch.object(arena, 'kill', side_effect=safe_kill):
        arena.stop.clear()
        arena.round_abort.clear()
        arena.series_abort.clear()
        try:
            if watchdog_fn is not None:
                wd = threading.Thread(target=watchdog_fn, args=(folder,), daemon=True)
                wd.start()
            arena.race()
        finally:
            saved_stop = arena.stop.is_set()
            arena.stop.clear()
            arena.round_abort.clear()
            arena.series_abort.clear()
            for p in fixture_procs:
                if p.poll() is None:
                    p.kill()
                try:
                    p.wait(timeout=5)
                except Exception:
                    pass
            if wd is not None:
                wd.join(timeout=5)
            assert saved_stop or case != 'stop'
    return folder, meta


def test_integration_submit(base):
    from http.client import HTTPConnection
    folder, meta = _run_simulated_race(base, 'submit')
    results = json.loads((folder / 'results.json').read_text('utf-8'))
    assert [s['status'] for s in results] == ['已交卷', '已交卷'], [s['status'] for s in results]
    assert all(s['preflight']['ok'] and s['calls'] >= 2 for s in results)
    assert (folder / '自动评审.md').is_file()

    round_frames_bytes = 0
    for side in 'AB':
        review = folder / f'{side}-review'
        rdir = review / 'replay'
        assert rdir.is_dir()
        frames, ok_f = arena.read_replay_jsonl(rdir / 'frames.jsonl')
        events, ok_e = arena.read_replay_jsonl(rdir / 'events.jsonl')
        assert ok_f and ok_e and frames and events
        assert [r['frame'] for r in frames] == list(range(1, len(frames) + 1))
        tms = [r['t_ms'] for r in events]
        assert all(type(v) is int and v >= 0 for v in tms) and tms == sorted(tms)
        for r in frames:
            raw = (rdir / r['file']).read_bytes()
            assert sha(raw) == r['sha256'] and len(raw) == r['bytes']
            round_frames_bytes += r['bytes']
        final = json.loads((review / 'preview.final.json').read_text('utf-8'))
        pcb_frames = [r for r in frames if r['kind'] == 'pcb']
        assert len(pcb_frames) >= 2, (side, frames)
        assert pcb_frames[-1]['sha256'] == final['kinds']['pcb']['token'] == sha((review / 'pcb.png').read_bytes())

        raw_ev = (rdir / 'events.jsonl').read_bytes()
        for secret in (b'FIXTURE_SECRET', b'run_shell', b'command_execution', b'agent_message', b'arguments'):
            assert secret not in raw_ev, (side, secret)
        ms = [r['milestone'] for r in events if r.get('type') == 'milestone']
        assert ms.count('first_drc_call') == 1 and ms.count('first_drc_pass') == 1 and ms.count('submit') == 1, ms
        assert ms.index('first_drc_call') < ms.index('first_drc_pass') < ms.index('submit'), ms

        st_side = arena.replay_round_status(folder)['sides'][side]
        assert isinstance(st_side['first_drc_call_ms'], int) and isinstance(st_side['first_drc_pass_ms'], int)
        assert st_side['first_drc_call_ms'] <= st_side['first_drc_pass_ms'] <= st_side['submit_ms'], st_side

        with patch.object(arena, 'RUNS', folder.parent):
            rep = arena.round_drc_report(folder.name, side)
        assert rep['binding']['ok'] is True and rep['preview_token'] == final['kinds']['pcb']['token'], rep['binding']
        assert (review / 'drc.binding.json').is_file()

    rst = arena.replay_round_status(folder)
    assert rst['stopped'] is False and rst['reason'] == '' and rst['png_bytes'] == round_frames_bytes
    assert rst['sides']['A']['frames'] > 0 and rst['sides']['B']['frames'] > 0

    with patch.object(arena, 'RUNS', folder.parent):
        rr = arena.round_review(folder.name)
        assert rr['replay']['png_bytes'] == round_frames_bytes and rr['replay']['stopped'] is False
        assert 'replay.json' in arena.files_for(meta['project'])
        with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
            server.address = f'127.0.0.1:{server.server_port}'
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                for path in (f'/rounds/{folder.name}', f'/files/{folder.name}/', f'/files/{folder.name}/replay.json', '/state'):
                    conn = HTTPConnection(server.address, timeout=10)
                    conn.request('GET', path, headers={'Origin': 'http://' + server.address, 'X-Arena': '1'})
                    resp = conn.getresponse()
                    body = resp.read()
                    assert resp.status == 200 and body, (path, resp.status)
                    conn.close()
            finally:
                server.shutdown()

    # Corrupt trailing lines AFTER round close: review, DRC binding and outcome must still work.
    with (folder / 'A-review' / 'replay' / 'frames.jsonl').open('ab') as f:
        f.write(b'\x00corrupt-trailing-fragment')
    with (folder / 'B-review' / 'replay' / 'events.jsonl').open('ab') as f:
        f.write(b'{"broken":')
    with patch.object(arena, 'RUNS', folder.parent):
        rr_after = arena.round_review(folder.name)
        assert rr_after['outcome'] == rr['outcome']
        assert arena.round_drc_report(folder.name, 'A')['binding']['ok'] is True
    print('ok: simulated dual-seat submit race, milestones, binding and post-close corrupt tail tolerance', flush=True)


def test_integration_stop(base):
    def stopper(fdir):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            fa = fdir / 'A-review' / 'replay' / 'frames.jsonl'
            fb = fdir / 'B-review' / 'replay' / 'frames.jsonl'
            try:
                if fa.exists() and fb.exists() and fa.read_bytes().count(b'\n') >= 1 and fb.read_bytes().count(b'\n') >= 1:
                    time.sleep(0.2)
                    arena.stop.set()
                    return
            except OSError:
                pass
            time.sleep(0.1)

    folder2, _ = _run_simulated_race(base, 'stop', watchdog_fn=stopper)
    results2 = json.loads((folder2 / 'results.json').read_text('utf-8'))
    assert [s['status'] for s in results2] == ['已停止', '已停止'], [s['status'] for s in results2]
    with patch.object(arena, 'RUNS', folder2.parent):
        rr2 = arena.round_review(folder2.name)
        assert rr2['outcome']['counted'] is False and rr2['outcome']['reason'] == 'incomplete', rr2['outcome']
    for side in 'AB':
        review = folder2 / f'{side}-review'
        frames, ok_f = arena.read_replay_jsonl(review / 'replay' / 'frames.jsonl')
        events, ok_e = arena.read_replay_jsonl(review / 'replay' / 'events.jsonl')
        assert ok_f and ok_e and frames
        final = json.loads((review / 'preview.final.json').read_text('utf-8'))
        assert final['kinds']['pcb']['token'] == sha((review / 'pcb.png').read_bytes())
        pcb_frames = [r for r in frames if r['kind'] == 'pcb']
        assert pcb_frames and pcb_frames[-1]['sha256'] == final['kinds']['pcb']['token']
        assert any(r.get('milestone') == 'stop' for r in events), events
    print('ok: mid-way stop still finalizes previews, replay indexes and results cleanly', flush=True)


def _tree_sig(root):
    sig = {}
    if root.exists():
        for p in sorted(root.rglob('*')):
            st = p.lstat()
            sig[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns, p.is_dir())
    return sig


def main():
    selected = set(sys.argv[1:]) or {'frames', 'events', 'integration'}
    repo_runs_before = _tree_sig(ROOT / 'Runs')
    if 'frames' in selected:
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
    if 'events' in selected:
        with tempfile.TemporaryDirectory(prefix='arena-r1-events-') as tmp:
            root = Path(tmp).resolve()
            for i, fn in enumerate((test_tool_whitelist_and_drc_milestones, test_event_write_failures_and_corrupt_tail, test_drc_pass_strict_evidence_and_paging)):
                d = root / f'e{i}'
                d.mkdir()
                fn(d)
    if 'integration' in selected:
        for label, fn in (('submit', test_integration_submit), ('stop', test_integration_stop)):
            with tempfile.TemporaryDirectory(prefix=f'arena-r1-int-{label}-') as tmp:
                fn(Path(tmp).resolve())
    assert _tree_sig(ROOT / 'Runs') == repo_runs_before, 'Official repo Runs directory must never change'
    print('R1 REPLAY CAPTURE PASS (' + ','.join(sorted(selected)) + ')', flush=True)


if __name__ == '__main__':
    main()
