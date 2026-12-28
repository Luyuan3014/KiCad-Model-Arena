"""Offline V3-01B tests: multi-task start, race wiring, whitelist, history and restart."""
import io, json, os, runpy, shutil, sys, tempfile, threading, time, types
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_v2, tasks

real_listdir = os.listdir


class _In(io.BytesIO):
    def close(self):
        pass


class _Proc:
    def __init__(self, is_api=False, gate=None):
        self.is_api = is_api
        self.gate = gate
        self.dead = False
        self.polls = 0
        self.returncode = 0
        self.stdin = _In()
        ev = {'type': 'item.started', 'item': {'type': 'mcp_tool_call', 'tool': 'sch_add_wire'}}
        self.stdout = io.StringIO(json.dumps(ev) + '\n')

    def poll(self):
        if self.dead:
            return 0
        if self.is_api:
            return None
        if self.gate is not None and not self.gate.is_set():
            return None
        self.polls += 1
        return None if self.polls <= 1 else 0

    def kill(self):
        self.dead = True
        self.returncode = -9


def make_task_files(bank, rel, tid, title, brief, project, limit, version=1, parts=6, nets=4):
    d = bank / rel
    st = d / 'Starter'
    st.mkdir(parents=True, exist_ok=True)
    (d / 'task.json').write_text(json.dumps({'title': title, 'summary': title + '摘要'}, ensure_ascii=False), encoding='utf-8')
    (d / 'brief.txt').write_text(brief, encoding='utf-8')
    for ext in ('pro', 'sch', 'pcb'):
        body = '(kicad_sch (property "Reference" "R1" "R"))\n' if ext == 'sch' else f'({project} {ext})\n'
        (st / f'{project}.kicad_{ext}').write_text(body, encoding='utf-8')
    jkey = tid.replace('-', '_') + '_test_v2'
    test_j = SimpleNamespace(
        task_id=tid, task_version=version, score_version=2, spec={'project': project},
        preview=lambda *a, **k: True, netlist=lambda *a, **k: {'nets': nets},
        audit=lambda *a, **k: None, score=lambda *a, **k: (0, []))
    tasks.JUDGES[jkey] = test_j
    return dict(id=tid, difficulty='困难', level='L4', limit=limit, parts=parts, nets=nets, version=version,
                score_version=2, project=project, judge=jkey,
                meta=f'{rel}/task.json', brief=f'{rel}/brief.txt', starter=f'{rel}/Starter')


def outcome_view(task_id='led-chaser', tv=1, sv=2, limit=None, score=90, passed=True, model='mA', mode=None):
    d = dict(model=model, effort='high', status='已交卷', score=score, passed=passed, audit_status='complete',
             erc=0, drc=0 if passed else 1, open=0, parity=0, task_version=tv, score_version=sv)
    if mode is not None:
        d['mode'] = mode
    if task_id is not None:
        d['task_id'] = task_id
    if limit is not None:
        d['limit'] = limit
    return d


def run_verify_script(folder, argv_tail, board_name, version='11.0.3'):
    fake_kipy = types.ModuleType('kipy')
    fake_mod = types.ModuleType('kipy.kicad')
    class FakeKiCad:
        def __init__(self, socket_path=None, timeout_ms=None):
            self.socket_path = socket_path
        def get_board(self):
            return SimpleNamespace(document=SimpleNamespace(
                project=SimpleNamespace(path=str(folder)), board_filename=board_name))
        def get_version(self):
            return version
    fake_mod.KiCad = FakeKiCad
    fake_kipy.kicad = fake_mod
    with patch.dict(sys.modules, {'kipy': fake_kipy, 'kipy.kicad': fake_mod}), \
         patch.object(sys, 'argv', [str(ROOT/'src'/'verify.py'), str(folder)] + argv_tail):
        runpy.run_path(str(ROOT/'src'/'verify.py'), run_name='__main__')


def pf_ok_run(args, **kw):
    sargs = [str(a) for a in args]
    if len(sargs) > 1 and sargs[1].endswith('preflight.py'):
        fdir = Path(sargs[2])
        review = fdir.parent / (fdir.name + '-review')
        review.mkdir(parents=True, exist_ok=True)
        (review/'preflight.json').write_text(json.dumps({'mode': sargs[4], 'ok': True, 'stage': 'complete'}), encoding='utf-8')
    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')


def simulated_env(runs_dir, pricing_file, project, parts, nets, judge_obj=None):
    judge_obj = judge_obj or judge_v2.JUDGE_CHASER
    state = {'popen_args': [], 'sockets': [], 'verify_calls': [], 'previews': [], 'netlists': [],
             'audits': [], 'scores': [], 'preflight_calls': [], 'preflight_timeouts': [],
             'preflight_hook': None, 'proc_order': [], 'codex_procs': [], 'gate': None}
    def fake_popen(args, **kw):
        sargs = [str(a) for a in args]
        state['popen_args'].append((sargs, kw.get('cwd')))
        cwd = Path(kw['cwd'])
        if 'api-server' in sargs:
            state['sockets'].append(sargs[sargs.index('--socket') + 1])
            return _Proc(is_api=True)
        folder = Path(cwd)
        (folder / f'~{project}.kicad_pro.lck').write_text('lock', encoding='utf-8')
        p = _Proc(gate=state.get('gate'))
        state['proc_order'].append(('codex', folder.name))
        state.setdefault('codex_procs', []).append((p, kw.get('cwd')))
        return p
    def fake_listdir(p):
        if p == r'\\.\pipe':
            return list(state['sockets'])
        return real_listdir(p)
    def fake_verify(args, **kw):
        sargs = [str(a) for a in args]
        script = Path(sargs[1]).name if len(sargs) > 1 else ''
        folder = Path(sargs[2])
        if script == 'verify.py':
            state['verify_calls'].append(sargs)
            state['proc_order'].append(('verify', folder.name))
            return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
        if script == 'preflight.py':
            mode = str(sargs[4])
            state['preflight_calls'].append(sargs)
            state['preflight_timeouts'].append(kw.get('timeout'))
            state['proc_order'].append(('preflight', folder.name))
            hook = state.get('preflight_hook')
            if hook is not None:
                r = hook(folder, mode, kw)
                if r is not None:
                    return r
                return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
            review = folder.parent / (folder.name + '-review')
            review.mkdir(parents=True, exist_ok=True)
            (review/'preflight.json').write_text(json.dumps({'mode': mode, 'ok': True, 'stage': 'complete'}), encoding='utf-8')
            return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
        raise AssertionError(f'unexpected subprocess.run: {sargs}')
    def fake_preview(cli, folder, review, kind, project='Chase'):
        state['previews'].append((Path(folder).name, kind, project))
        (Path(review) / f'{kind}.png').write_bytes(b'png')
        return True
    def fake_netlist(cli, folder, review, project='Chase'):
        state['netlists'].append((Path(folder).name, project))
        return {'nets': nets}
    def fake_audit(cli, folder, review, s, project='Chase'):
        state['audits'].append((Path(folder).name, project))
        s.update(parts=parts, nets=nets, footprints=parts, erc=0, drc=0, open=0, parity=0,
                 passed=True, audit_status='complete')
    def fake_score_v2(folder, review, s, project='Chase'):
        state['scores'].append((Path(folder).name, project))
        sc = 88 if Path(folder).name == 'A' else 77
        det = [dict(group=g, name='模拟项', got=sc if g == '电路功能' else 0, max=mx, ok=False, note='模拟V2') for g, mx in judge_v2.GROUP_MAX.items()]
        s.update(raw_score=sc, score_caps=[], functional_checks=[], passed_reasons=[], audit_status='complete', passed=True)
        return sc, det
    fake_score = fake_score_v2
    cm = patch.multiple(arena, RUNS=runs_dir, PRICING_FILE=pricing_file, busy=False, run_dir=None, lanes=[],
                        round_ctx=None, start_time=None)
    ctxs = [cm,
            patch.object(arena, 'kill', lambda p: p.kill() if p else None),
            patch.object(arena.subprocess, 'Popen', side_effect=fake_popen),
            patch.object(arena.subprocess, 'run', side_effect=fake_verify),
            patch('os.listdir', side_effect=fake_listdir),
            patch.object(judge_obj, 'preview', side_effect=fake_preview),
            patch.object(judge_obj, 'netlist', side_effect=fake_netlist),
            patch.object(judge_obj, 'audit', side_effect=fake_audit),
            patch.object(judge_obj, 'score', side_effect=fake_score)]
    return state, ctxs


def enter_all(ctxs):
    for c in ctxs:
        c.__enter__()


def exit_all(ctxs):
    for c in reversed(ctxs):
        c.__exit__(None, None, None)


def wait_idle(req, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        st = json.loads(req('GET', '/state')[1])
        if not st['busy']:
            return st
        assert time.monotonic() < deadline, 'race did not finish in time'
        time.sleep(0.03)


# Single code-internal judge registry and strict lane resolution (no fallback for unknown tasks/versions).
expected_keys = set(judge_v2.JUDGES)
assert set(tasks.JUDGES) == expected_keys and not hasattr(arena, 'JUDGE_IMPL')
assert arena.lane_judge({}) is None and arena.lane_judge({'task_id': 'led-chaser'}) is None
assert arena.lane_judge({'task_id': 'led-chaser', 'score_version': 1}) is None
assert arena.lane_judge({'task_id': 'led-chaser', 'score_version': 2}) is judge_v2.JUDGE
for bad_lane in ({'task_id': None}, {'task_id': 'no-such-task'}, {'task_id': 'led-chaser', 'task_version': 1, 'score_version': 99},
                 {'task_id': 'led-chaser', 'task_version': 1, 'score_version': True},
                 {'task_id': 'led-chaser', 'task_version': 99, 'score_version': 2}, {'task_id': 123}):
    assert arena.lane_task(bad_lane) is None and arena.lane_judge(bad_lane) is None, bad_lane
assert arena.lane_project({}) == 'Chase' and arena.lane_project({'project': 'Pulse'}) == 'Pulse'
assert arena.lane_project({'task_id': 'no-such-task'}) is None and arena.lane_project({'task_id': None}) is None
assert arena.lane_project({'project': '../../etc/passwd'}) is None and arena.lane_project({'project': 'bad/name'}) is None

with tempfile.TemporaryDirectory() as td, patch.object(judge_v2.JUDGE, 'score', return_value=(77, [])) as sc_v2_spy:
    td = Path(td)
    assert arena.ensure_score(td, 'A', {'score': None, 'task_id': 'no-such-task', 'score_version': 1}) == (None, [])
    assert arena.ensure_score(td, 'A', {'task_id': 'led-chaser', 'task_version': 1, 'score_version': 99, 'score': None}) == (None, [])
    assert arena.ensure_score(td, 'A', {'score': None}) == (None, [])
    assert not sc_v2_spy.called, 'unrecognized/missing version must never trigger V2 recompute'
    keep = {'score': 86, 'task_id': 'no-such-task', 'score_version': 99, 'score_detail': []}
    assert arena.ensure_score(td, 'A', keep)[0] == 86 and not sc_v2_spy.called
    hl = arena.history_lane(td, 'A', keep, arena.load_pricing())
    assert hl['score'] == 86 and hl['task_id'] == 'no-such-task' and hl['archive_only'] and not hl['score_counted']
    s_ok = {'score': None, 'task_id': 'led-chaser', 'task_version': 1, 'score_version': 2}
    assert arena.ensure_score(td, 'A', s_ok) == (77, []) and sc_v2_spy.call_count == 1

# Outcome must reject cross-task, version and limit mismatches; only legal V2 tasks count.
o = arena.round_outcome([outcome_view(), outcome_view(score=70, passed=False, model='mB')])
assert o['reason'] == 'only_pass' and o['counted'] is True
for kw in (dict(task_id='other-task'), dict(tv=2), dict(sv=1), dict(limit=1800)):
    o = arena.round_outcome([outcome_view(), outcome_view(score=70, passed=False, model='mB', **kw)])
    assert (o['reason'], o['winner'], o['counted']) in (('unverified', None, False), ('unscored', None, False)), (kw, o)
for m_a, m_b in [('standard', 'legacy'), ('full', 'standard'), ('weird', 'legacy')]:
    o = arena.round_outcome([outcome_view(mode=m_a), outcome_view(score=70, passed=False, model='mB', mode=m_b)])
    assert (o['reason'], o['counted']) == ('unverified', False), (m_a, m_b, o)
o = arena.round_outcome([outcome_view(mode='weird'), outcome_view(mode='weird', score=70, passed=False, model='mB')])
assert o['reason'] == 'unverified' and '模式未知' in o['note'] and not o['counted']
assert arena.lane_mode({}) == 'legacy' and arena.lane_mode({'mode': None}) is None

# Project spoofing is rejected; cache keys separate different legal task judges/projects.
with tempfile.TemporaryDirectory() as td:
    folder = Path(td)
    arena.score_cache.clear()
    seen = []
    def sc_chase(f, review, st, project='Chase'):
        seen.append(project)
        return 80, []
    def sc_timer(f, review, st, project='Timer'):
        seen.append(project)
        return 60, []
    s_chase = {'score': None, 'task_id': 'led-chaser', 'task_version': 1, 'project': 'Chase', 'score_version': 2}
    s_spoof = dict(s_chase, project='Pulse')
    s_timer = {'score': None, 'task_id': 'timer-led', 'task_version': 1, 'project': 'Timer', 'score_version': 2}
    with patch.object(judge_v2.JUDGE_CHASER, 'score', side_effect=sc_chase), \
         patch.object(judge_v2.JUDGE_TIMER_LED, 'score', side_effect=sc_timer):
        assert arena.ensure_score(folder, 'A', s_spoof) == (None, [])
        assert arena.ensure_score(folder, 'A', s_chase)[0] == 80
        assert arena.ensure_score(folder, 'A', s_timer)[0] == 60
        assert arena.ensure_score(folder, 'A', s_chase)[0] == 80
    assert sorted(seen) == ['Chase', 'Timer'], seen
    arena.score_cache.clear()

# verify.py honors explicit project and keeps legacy default.
with tempfile.TemporaryDirectory() as td:
    fdir = Path(td).resolve()
    run_verify_script(fdir, ['Pulse'], 'Pulse.kicad_pcb')
    run_verify_script(fdir, [], 'Chase.kicad_pcb')
    for tail, board, ver in [(['Pulse'], 'Chase.kicad_pcb', '11.0.3'), (['Pulse'], 'Pulse.kicad_pcb', '10.0')]:
        try:
            run_verify_script(fdir, tail, board, ver)
        except RuntimeError:
            pass
        else:
            raise AssertionError('verify.py should reject mismatched board or KiCad version')

models = list(arena.OPTIONS)
m0 = models[0]
m1 = models[1] if len(models) > 1 else m0
e0 = arena.OPTIONS[m0]['default']
e1 = arena.OPTIONS[m1]['default']
if m0 == m1 and e0 == e1:
    e1 = arena.OPTIONS[m0]['efforts'][-1]
choices = [dict(model=m0, effort=e0), dict(model=m1, effort=e1)]

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    bank = tmp / 'bank'
    demo_def = make_task_files(bank, 'timer-lab', 'timer-lab', '脉冲计时灯', '非默认题专用题面 PULSE-V3\n第二行',
                              'Pulse', 900, version=3, parts=6, nets=4)
    t_demo = tasks.validate_task(demo_def, bank)
    brief_bytes_orig = (bank/'timer-lab'/'brief.txt').read_bytes()
    brief_text = brief_bytes_orig.decode('utf-8')

    # Build valid on-disk but unregistered task and various broken registry entries.
    make_task_files(bank, 'unregistered-dir', 'disk-only-task', '磁盘题', '磁盘题面', 'DiskP', 600)
    bad_defs = []
    bad_defs.append(('bad-trio-task', dict(t_demo, id='bad-trio-task', source=dict(demo_def, id='bad-trio-task', project='MissingStem'))))
    bad_defs.append(('bad-judge-task', dict(t_demo, id='bad-judge-task', source=dict(demo_def, id='bad-judge-task', judge='../evil.py'))))
    (tmp/'outside-brief.txt').write_text('OUTSIDE', encoding='utf-8')
    bad_defs.append(('bad-path-task', dict(t_demo, id='bad-path-task',
                     source=dict(demo_def, id='bad-path-task', brief='../outside-brief.txt'))))

    # Missing trio file in an otherwise valid registered task.
    broken_dir_def = make_task_files(bank, 'broken-dir', 'broken-dir-task', '缺件题', '缺件题面', 'Brk', 700)
    t_broken = tasks.validate_task(broken_dir_def, bank)
    (bank/'broken-dir'/'Starter'/'Brk.kicad_pcb').unlink()

    extra_reg = {'timer-lab': t_demo, 'broken-dir-task': t_broken}
    extra_reg.update(dict(bad_defs))

    with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
        server.address = '127.0.0.1:' + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def req(method, path, body=None, auth=True):
            conn = HTTPConnection(server.address, timeout=5)
            headers = {}
            if method == 'POST':
                headers['Origin'] = 'http://' + server.address
                if auth:
                    headers['X-Arena'] = '1'
                if body is not None:
                    headers['Content-Type'] = 'application/json; charset=utf-8'
                    if not isinstance(body, bytes):
                        body = body.encode('utf-8') if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode('utf-8')
            conn.request(method, path, body, headers)
            r = conn.getresponse()
            data = r.read()
            code = r.status
            conn.close()
            return code, data

        # Rejection matrix: every failure happens before creating any run directory.
        runs_rej = tmp / 'rej-runs'
        with patch.multiple(arena, RUNS=runs_rej, PRICING_FILE=tmp/'pricing.json', busy=False, run_dir=None, lanes=[]), \
             patch.dict(tasks.REGISTRY, extra_reg, clear=False), patch.object(arena, 'race', lambda: None):
            good_obj = {'task_id': 'timer-lab', 'lanes': choices}
            bad_bodies = [
                None, [], [choices[0]], [choices[0], choices[1], choices[0]], 'string', 123, choices[0],
                {}, {'task_id': 'timer-lab'}, {'lanes': choices},
                {'task_id': 'timer-lab', 'lanes': choices, 'extra': 1},
                {'task_id': 'timer-lab', 'lanes': choices, 'starter': str(bank)},
                {'task_id': 'timer-lab', 'lanes': choices, 'judge': 'evil.py'},
                {'task_id': 'timer-lab', 'lanes': choices, 'project': 'Chase'},
                {'task_id': 'timer-lab', 'lanes': None},
                {'task_id': 'timer-lab', 'lanes': [choices[0]]},
                {'task_id': 'timer-lab', 'lanes': [choices[0], {}]},
                {'task_id': 'timer-lab', 'lanes': [choices[0], {'model': 'unknown-model', 'effort': e0}]},
                {'task_id': 'timer-lab', 'lanes': [choices[0], {'model': m0, 'effort': 'not-an-effort'}]},
                {'task_id': None, 'lanes': choices}, {'task_id': 123, 'lanes': choices}, {'task_id': '', 'lanes': choices},
                {'task_id': 'unknown-task', 'lanes': choices},
                {'task_id': 'disk-only-task', 'lanes': choices},
                {'task_id': '../led-chaser', 'lanes': choices},
                {'task_id': '..\\task', 'lanes': choices},
                {'task_id': '/etc/passwd', 'lanes': choices},
                {'task_id': 'C:\\Windows\\win.ini', 'lanes': choices},
                {'task_id': 'timer-lab/../../led-chaser', 'lanes': choices},
                {'task_id': 'bad-trio-task', 'lanes': choices},
                {'task_id': 'bad-judge-task', 'lanes': choices},
                {'task_id': 'bad-path-task', 'lanes': choices},
                {'task_id': 'broken-dir-task', 'lanes': choices},
            ]
            bad_bodies += ([dict({'task_id': 'timer-lab', 'lanes': choices}, mode=m) for m in (None, 123, '', 'weird', 'STANDARD', True)]
                + [dict({'task_id': 'timer-lab', 'lanes': choices}, rounds=r) for r in (None, 0, 2, 4, 6, -1, True, 1.5, '3')]
                + [{'task_id': tid, 'lanes': choices, 'mode': md} for tid, md in (
                    ('timer-lab', 'engineer'), ('led-chaser', 'engineer'), ('open-led', 'legacy'),
                    ('open-led', 'standard'), ('open-led', 'full'), ('repair-led', 'engineer'))])
            for b in bad_bodies:
                code, data = req('POST', '/start', b)
                assert code == 400, (b, code, data)
                assert not runs_rej.exists(), ('directory created for rejected start', b)
                assert arena.busy is False
            assert req('POST', '/start', good_obj, auth=False)[0] == 403
            assert not runs_rej.exists()
            arena.busy = True
            assert req('POST', '/start', good_obj)[0] == 409
            assert not runs_rej.exists()
            arena.busy = False

        # Simulated non-default task match end-to-end.
        runs_main = tmp / 'runs-main'
        state, ctxs = simulated_env(runs_main, tmp/'pricing-main.json', 'Pulse', 6, 4, judge_obj=t_demo['judge'])
        enter_all(ctxs + [patch.dict(tasks.REGISTRY, {'timer-lab': t_demo}, clear=False)])
        try:
            starter_src = bank/'timer-lab'/'Starter'
            orig_trio = {ext: (starter_src/f'Pulse.kicad_{ext}').read_bytes() for ext in ('pro', 'sch', 'pcb')}
            (starter_src/'extra-unvalidated.txt').write_text('UNVALIDATED EXTRA', encoding='utf-8')
            (starter_src/'Chase.kicad_sch').write_text('DECOY IN STARTER', encoding='utf-8')
            code, _ = req('POST', '/start', {'task_id': 'timer-lab', 'lanes': choices})
            assert code == 200
            # Mutate Starter on disk right after /start: running lanes must use the frozen snapshot taken before threads.
            (starter_src/'Pulse.kicad_sch').write_text('MUTATED AFTER START', encoding='utf-8')
            deadline = time.monotonic() + 10
            while True:
                st = json.loads(req('GET', '/state')[1])
                assert st['task']['id'] == 'timer-lab' and st['task']['title'] == '脉冲计时灯'
                if not st['busy']:
                    break
                assert time.monotonic() < deadline, 'simulated race timed out'
                time.sleep(0.05)
            (starter_src/'Pulse.kicad_sch').write_bytes(orig_trio['sch'])  # restore source bytes for cleanup assertions

            run_dir = arena.run_dir
            assert run_dir and (run_dir/'results.json').is_file()
            res_text = (run_dir/'results.json').read_text('utf-8')
            saved = json.loads(res_text)
            assert isinstance(saved, list) and len(saved) == 2
            assert str(bank) not in res_text and 'judge' not in res_text
            for i, lane in enumerate(saved):
                assert (lane['task_id'], lane['task_version'], lane['score_version'], lane['limit'], lane['project']) == \
                       ('timer-lab', 3, 2, 900, 'Pulse')
                assert (lane['model'], lane['effort']) == (choices[i]['model'], choices[i]['effort'])
                assert lane['status'] == '已交卷' and lane['audit_status'] == 'complete'

            # Only validated trio copied, identical snapshot bytes on both seats; api/verify/judge got Pulse.
            for side in 'AB':
                fdir = run_dir / side
                assert (fdir/'Pulse.kicad_sch').is_file() and (fdir/'Pulse.kicad_pro').is_file() and (fdir/'Pulse.kicad_pcb').is_file()
                for ext, expected_bytes in orig_trio.items():
                    assert (fdir/f'Pulse.kicad_{ext}').read_bytes() == expected_bytes
                assert not (fdir/'extra-unvalidated.txt').exists() and not (fdir/'Chase.kicad_sch').exists()
                assert not (fdir/'~Pulse.kicad_pro.lck').exists()
                assert not (run_dir/f'{side}.catalog.json').exists()
            boards = [Path(args[-1]).name for args, _ in state['popen_args'] if 'api-server' in args]
            assert boards == ['Pulse.kicad_pcb', 'Pulse.kicad_pcb'], boards
            assert len(state['verify_calls']) == 2 and all(v[1:] and v[-1] == 'Pulse' for v in state['verify_calls'])
            assert all(v[1].endswith('verify.py') for v in state['verify_calls'])
            assert len(state['preflight_calls']) == 2 and all(p[-1] == 'standard' for p in state['preflight_calls'])
            assert all(Path(p[1]).name == 'preflight.py' for p in state['preflight_calls'])
            assert all(t is not None and t >= 40 for t in state['preflight_timeouts'])
            for side in 'AB':
                assert state['proc_order'].index(('verify', side)) < state['proc_order'].index(('preflight', side)) < state['proc_order'].index(('codex', side))
            assert all(l['mode'] == 'standard' and l['preflight']['ok'] is True for l in saved)
            assert json.loads((run_dir/'task.json').read_text('utf-8'))['mode'] == 'standard'
            assert state['previews'] and all(p == 'Pulse' for _, _, p in state['previews'])
            assert state['netlists'] and all(p == 'Pulse' for _, p in state['netlists'])
            assert {s for s, p in state['audits']} == {'A', 'B'} and all(p == 'Pulse' for _, p in state['audits'])
            lane_scores = [c for c in state['scores']]
            assert lane_scores and all(p == 'Pulse' for _, p in lane_scores)

            # Model and effort flags passed to codex CLI per lane.
            codex_args = [(args, Path(cwd).name) for args, cwd in state['popen_args'] if 'api-server' not in args]
            assert len(codex_args) == 2
            for args, side in codex_args:
                ch = choices[0 if side == 'A' else 1]
                assert args[args.index('-m') + 1] == ch['model']
                assert args[args.index('--effort') + 1] == ch['effort']
                en = [a for a in args if a.startswith('mcp_servers.kicad-mcp-pro.enabled_tools=')][0].split('=', 1)[1]
                assert json.loads(en) == arena.mode_tools('standard')
            # Both lanes received identical frozen brief text and their own folder path.
            prompts = {Path(cwd).name: p.stdin.getvalue().decode('utf-8') for p, cwd in state['codex_procs']}
            assert set(prompts) == {'A', 'B'}
            for side, pr in prompts.items():
                assert pr.startswith(brief_text + '\n本轮唯一工程目录为 ')
                assert str(run_dir/side) in pr

            # Displayed round drives /state.task, /state.limit and bare /brief; snapshot does not leak paths.
            st = json.loads(req('GET', '/state')[1])
            assert st['task']['id'] == 'timer-lab' and st['task']['limit'] == 900 and st['limit'] == 900
            assert st['task']['version'] == 3 and st['task']['score_version'] == 2
            assert not {'judge', 'brief_path', 'starter_dir', 'root'} & set(st['task'])
            assert req('GET', '/brief')[1].decode('utf-8') == brief_text

            # Frozen snapshot ignores later edits to task files and next-round config changes.
            (bank/'timer-lab'/'brief.txt').write_text('被改写的后续题面', encoding='utf-8')
            (bank/'timer-lab'/'task.json').write_text(json.dumps({'title': '被改写的题名', 'summary': 'x'}), encoding='utf-8')
            assert req('GET', '/brief')[1].decode('utf-8') == brief_text
            assert json.loads(req('GET', '/state')[1])['task']['title'] == '脉冲计时灯'

            # Per-task explicit brief lookup still reads registered task file (now edited); legacy /brief stays frozen.
            code, body = req('GET', '/brief?task_id=timer-lab')
            assert code == 200 and body.decode('utf-8') == '被改写的后续题面'

            # File page title and whitelist bound to this round's project, never arbitrary disk files.
            (run_dir/'A'/'Chase.kicad_sch').write_text('decoy', encoding='utf-8')
            (run_dir/'A'/'Arbitrary.kicad_pro').write_text('decoy', encoding='utf-8')
            url = '/files/' + run_dir.name + '/'
            code, html = req('GET', url)
            assert code == 200 and '脉冲计时灯' in html.decode('utf-8') and 'A/Pulse.kicad_sch' in html.decode('utf-8')
            assert 'A/Chase.kicad_sch' not in html.decode('utf-8') and 'Arbitrary.kicad_pro' not in html.decode('utf-8')
            assert req('GET', url + 'A/Pulse.kicad_sch')[0] == 200
            assert req('GET', url + 'task.json')[0] == 200
            assert req('GET', url + 'A-review/preflight.json')[0] == 200
            assert req('GET', url + 'A-review/preflight-error.txt')[0] == 404
            assert req('GET', url + 'A/Chase.kicad_sch')[0] == 404
            assert req('GET', url + 'A/Arbitrary.kicad_pro')[0] == 404
            assert req('GET', url + '%2e%2e%2ftask.json')[0] == 404
            rep = (run_dir/'自动评审.md').read_text('utf-8')
            assert '脉冲计时灯' in rep and 'timer-lab' in rep and '900' in rep
            assert '运行模式' in rep and 'standard' in rep

            # Simulated restart: latest() restores round; frozen title, brief, limit and snapshot survive.
            arena.score_cache.clear()
            arena.run_dir, arena.lanes, arena.round_ctx = None, [], None
            rec_dir, rec_lanes = arena.latest()
            assert rec_dir == run_dir
            arena.run_dir, arena.lanes = rec_dir, rec_lanes
            st = json.loads(req('GET', '/state')[1])
            assert st['task']['id'] == 'timer-lab' and st['task']['title'] == '脉冲计时灯' and st['task']['limit'] == 900
            assert st['limit'] == 900 and st['lanes'][0]['score'] == 88
            assert req('GET', '/brief')[1].decode('utf-8') == brief_text
            # File page for a non-current round also uses its own snapshot project and title.
            other_dir = run_dir
            arena.run_dir = tmp/'not-current'
            assert '脉冲计时灯' in req('GET', url)[1].decode('utf-8')
            assert req('GET', url + 'A/Pulse.kicad_sch')[0] == 200
            assert req('GET', url + 'A/Chase.kicad_sch')[0] == 404
            arena.run_dir = other_dir
            h = json.loads(req('GET', '/history')[1])
            assert h['rounds'][0]['lanes'][0]['task_id'] == 'timer-lab'
            assert any(s['task_id'] == 'timer-lab' and s['task_version'] == 3 and s['limit'] == 900 for s in h['stats'])
        finally:
            exit_all(ctxs)

        # Real registered timer-led routes to its own V2 judge, never chaser judge.
        runs_tl = tmp / 'runs-timer-led'
        tj = judge_v2.JUDGE_TIMER_LED
        tj_calls = {'audit': [], 'score': [], 'preview': [], 'netlist': 0}
        def tj_preview(cli, folder, review, kind, project=None):
            tj_calls['preview'].append(project)
            return True
        def tj_netlist(cli, folder, review, project=None):
            tj_calls['netlist'] += 1
            return {'nets': 7}
        def tj_audit(cli, folder, review, s, project=None):
            tj_calls['audit'].append(project)
            s.update(parts=9, nets=7, footprints=9, erc=0, drc=0, open=0, parity=0, passed=True, audit_status='complete')
        def tj_score(folder, review, s, project=None):
            tj_calls['score'].append(project)
            s.update(raw_score=91, score_caps=[], functional_checks=[], passed=True, audit_status='complete')
            return 91, [dict(group='电路功能', name='模拟定时', got=4, max=4, ok=True, note='timer judge')]
        socks_tl = []
        def popen_tl_impl(args, **kw):
            sargs = [str(a) for a in args]
            if 'api-server' in sargs:
                socks_tl.append(sargs[sargs.index('--socket') + 1])
                return _Proc(is_api=True)
            return _Proc()
        def listdir_tl(p):
            return list(socks_tl) if p == r'\\.\pipe' else real_listdir(p)
        with patch.multiple(arena, RUNS=runs_tl, PRICING_FILE=tmp/'pricing-tl.json', busy=False, run_dir=None, lanes=[], round_ctx=None), \
             patch.object(arena, 'kill', lambda p: p.kill() if p else None), \
             patch.object(arena.subprocess, 'Popen', side_effect=popen_tl_impl), \
             patch.object(arena.subprocess, 'run', side_effect=pf_ok_run), \
             patch('os.listdir', side_effect=listdir_tl), \
             patch.object(tj, 'preview', side_effect=tj_preview), patch.object(tj, 'netlist', side_effect=tj_netlist), \
             patch.object(tj, 'audit', side_effect=tj_audit), patch.object(tj, 'score', side_effect=tj_score), \
             patch.object(judge_v2.JUDGE_CHASER, 'audit') as v1_audit, patch.object(judge_v2.JUDGE_CHASER, 'score') as v1_score:
            assert req('POST', '/start', {'task_id': 'timer-led', 'lanes': choices})[0] == 200
            deadline = time.monotonic() + 10
            while json.loads(req('GET', '/state')[1])['busy']:
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert not v1_audit.called and not v1_score.called, 'timer-led must not call chaser V1 judge'
            assert tj_calls['audit'] == ['Timer', 'Timer'] and tj_calls['score'] and all(p == 'Timer' for p in tj_calls['score'])
            saved_tl = json.loads((arena.run_dir/'results.json').read_text('utf-8'))
            assert isinstance(saved_tl, list) and len(saved_tl) == 2
            assert all(l['task_id'] == 'timer-led' and l['project'] == 'Timer' and l['limit'] == 1500 and l['score'] == 91 for l in saved_tl)
            st_tl = json.loads(req('GET', '/state')[1])
            assert st_tl['task']['id'] == 'timer-led' and st_tl['limit'] == 1500 and req('GET', '/brief')[1] == tasks.read_brief(tasks.get_task('timer-led'))
            assert judge_v2.JUDGE_LED_INDICATOR.spec['project'] == 'Indicator' and arena.lane_judge({'task_id': 'led-indicator', 'score_version': 2}) is judge_v2.JUDGE_LED_INDICATOR

        # Legacy array start -> default led-chaser; legacy round without task fields restores as led-chaser V1.
        runs_leg = tmp / 'runs-legacy'
        state2, ctxs2 = simulated_env(runs_leg, tmp/'pricing-leg.json', 'Chase', 20, 17)
        enter_all(ctxs2)
        try:
            assert req('POST', '/start', json.dumps(choices, ensure_ascii=False))[0] == 200
            deadline = time.monotonic() + 10
            while json.loads(req('GET', '/state')[1])['busy']:
                assert time.monotonic() < deadline
                time.sleep(0.05)
            saved = json.loads((arena.run_dir/'results.json').read_text('utf-8'))
            assert isinstance(saved, list) and len(saved) == 2
            assert all(l['task_id'] == 'led-chaser' and l['project'] == 'Chase' and l['limit'] == 2700 for l in saved)
            assert all(l['score_version'] == 2 and l['task_version'] == 1 for l in saved)  # new led-chaser rounds default V2
            assert json.loads(req('GET', '/state')[1])['task']['id'] == 'led-chaser'
            assert req('GET', '/brief')[1] == (ROOT/'task'/'brief.txt').read_bytes()

            # Write a pre-V3 legacy results.json (no task_id/project/limit/task.json snapshot) as newest.
            old_folder = runs_leg / '20990101-000000-000000'
            old_folder.mkdir(parents=True)
            def old_lane(model, score, passed):
                return dict(model=model, effort='high', status='已交卷', score=score, passed=passed,
                            calls=2, events=[], seconds=100, sch=1, pcb=1, usage={}, score_detail=[],
                            erc=0, drc=0 if passed else 2, open=0, parity=0, audit_status='complete')
            (old_folder/'results.json').write_text(json.dumps([old_lane(m0, 85, True), old_lane(m1, 70, False)]), encoding='utf-8')
            arena.run_dir, arena.lanes = arena.latest()
            arena.round_ctx = None
            assert arena.run_dir == old_folder
            st = json.loads(req('GET', '/state')[1])
            assert st['task']['id'] == 'led-chaser' and st['task']['task_version'] == 1 and st['task']['score_version'] is None
            assert st['task']['limit'] == 2700 and st['limit'] == 2700
            assert req('GET', '/brief')[1] == (ROOT/'task'/'brief.txt').read_bytes()
            h = json.loads(req('GET', '/history')[1])
            assert all(r['lanes'][0]['task_id'] for r in h['rounds'])
            old_r = next(r for r in h['rounds'] if r['run'] == old_folder.name)
            assert old_r['lanes'][0]['task_id'] == 'led-chaser' and old_r['lanes'][0]['task_version'] is None and old_r['lanes'][0]['archive_only']
            assert all(s['task_id'] is not None for s in h['stats'])
        finally:
            exit_all(ctxs2)

        # History grouping for legal V2 (task/task_version/score_version/limit/model/effort); archives excluded.
        runs_hist = tmp / 'runs-hist'
        def h_lane(model, effort, score=80, passed=True, task_id='led-chaser', tv=1, sv=2, limit=2700, omit_sv=False):
            d = dict(model=model, effort=effort, status='已交卷', score=score, passed=passed,
                     calls=1, events=[], seconds=60, sch=1, pcb=1, usage={}, score_detail=[],
                     erc=0, drc=0, open=0, parity=0, audit_status='complete',
                     task_version=tv, task_id=task_id, limit=limit)
            if not omit_sv:
                d['score_version'] = sv
            return d
        hist_rounds = [
            ('20261201-000000-000001', [h_lane(m0, e0, 90, omit_sv=True), h_lane(m1, e1, 70, False, omit_sv=True)]),  # archive
            ('20261201-000000-000002', [h_lane(m0, e0, 80, task_id='led-chaser'), h_lane(m1, e1, 60, False, task_id='led-chaser')]),
            ('20261201-000000-000003', [h_lane(m0, e0, 70, task_id='led-chaser'), h_lane(m1, e1, 50, False, task_id='led-chaser')]),
            ('20261201-000000-000004', [h_lane(m0, e0, 80, task_id='led-chaser', limit=1800), h_lane(m1, e1, 60, False, task_id='led-chaser', limit=1800)]),
            ('20261201-000000-000005', [h_lane(m0, e0, 90, task_id='timer-lab', tv=3, limit=900), h_lane(m1, e1, 80, task_id='timer-lab', tv=3, limit=900)]),
        ]
        runs_hist.mkdir()
        for rid, ls in hist_rounds:
            d = runs_hist / rid
            d.mkdir()
            (d/'results.json').write_text(json.dumps(ls), encoding='utf-8')
        with patch.multiple(arena, RUNS=runs_hist, PRICING_FILE=tmp/'pricing-h.json'), \
             patch.dict(tasks.REGISTRY, {'timer-lab': t_demo}, clear=False), \
             patch.object(judge_v2.JUDGE, 'score') as sd_mock:
            arena.history_cache['key'] = None
            h = json.loads(req('GET', '/history')[1])
            sd_mock.assert_not_called()
            def bucket(tid, tv, sv, lim, m, e):
                found = [s for s in h['stats'] if (s['task_id'], s['task_version'], s['score_version'], s['limit'], s['model'], s['effort']) == (tid, tv, sv, lim, m, e)]
                assert len(found) == 1, (tid, tv, sv, lim, found)
                return found[0]
            assert bucket('led-chaser', 1, 2, 2700, m0, e0)['rounds'] == 2
            assert bucket('led-chaser', 1, 2, 1800, m0, e0)['rounds'] == 1
            assert bucket('timer-lab', 3, 2, 900, m0, e0)['rounds'] == 1
            assert not any(s['score_version'] != 2 for s in h['stats'])
            rep = (runs_hist/'20261201-000000-000005'/'自动评审.md').read_text('utf-8')
            assert '脉冲计时灯' in rep and 'reason=higher_score' in rep

            d = runs_hist / '20261201-000000-000006'
            d.mkdir()
            (d/'results.json').write_text(json.dumps([
                h_lane(m0, e0, 50, True, task_id='led-chaser', tv=1, limit=2700),
                h_lane(m1, e1, 95, True, task_id='timer-lab', tv=3, limit=900)
            ]), encoding='utf-8')
            arena.history_cache['key'] = None
            h = json.loads(req('GET', '/history')[1])
            cross = next(r for r in h['rounds'] if r['run'] == '20261201-000000-000006')
            assert (cross['reason'], cross['winner'], cross['counted']) == ('unverified', None, False)
            assert sd_mock.call_count == 0
            cross_rep = (runs_hist/'20261201-000000-000006'/'自动评审.md').read_text('utf-8')
            assert 'reason=unverified' in cross_rep and 'A 组胜' not in cross_rep

        # Preflight strict failure matrix: one lane fails -> both abort before any model process, series stops, report kept.
        pf_scenarios = ('missing_file', 'corrupt_json', 'non_object_json', 'mode_mismatch', 'ok_false_details', 'bad_stage_sanitize')
        for sc_name in pf_scenarios:
            runs_pf = tmp / f'runs-pf-{sc_name}'
            state_pf, ctxs_pf = simulated_env(runs_pf, tmp/f'pricing-pf-{sc_name}.json', 'Chase', 20, 17)
            def pf_hook(folder, mode, kw, _sc=sc_name):
                review = folder.parent / (folder.name + '-review')
                review.mkdir(parents=True, exist_ok=True)
                pf_file = review / 'preflight.json'
                if folder.name != 'A':
                    pf_file.write_text(json.dumps({'mode': mode, 'ok': True, 'stage': 'complete'}), encoding='utf-8')
                    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
                if _sc == 'missing_file':
                    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
                if _sc == 'corrupt_json':
                    pf_file.write_text('{broken json', encoding='utf-8')
                    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
                if _sc == 'non_object_json':
                    pf_file.write_text('[1, 2]', encoding='utf-8')
                    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
                if _sc == 'mode_mismatch':
                    pf_file.write_text(json.dumps({'mode': 'legacy', 'ok': True, 'stage': 'complete'}), encoding='utf-8')
                    return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
                if _sc == 'ok_false_details':
                    pf_file.write_text(json.dumps({'mode': mode, 'ok': False, 'stage': 'pcb_delete_items',
                        'missing': ['pcb_begin_commit', 'bad name;rm -rf', 'pcb_get_tracks'],
                        'raw_error': str(tmp/'pf-secret-path')}), encoding='utf-8')
                    return SimpleNamespace(returncode=1, stdout=b'', stderr=b'raw stderr secret')
                pf_file.write_text(json.dumps({'mode': mode, 'ok': False, 'stage': 'C:\\evil\\stage',
                    'missing': ['pcb_drop_commit']}), encoding='utf-8')
                return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
            state_pf['preflight_hook'] = pf_hook
            enter_all(ctxs_pf)
            try:
                assert req('POST', '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'rounds': 3, 'lanes': choices})[0] == 200
                st_pf = wait_idle(req, 20)
                assert len(state_pf['codex_procs']) == 0, (sc_name, 'model process started after preflight failure')
                assert st_pf['series_stop_reason'] == 'preflight_failed', st_pf['series_stop_reason']
                assert st_pf['outcome'] and st_pf['outcome']['reason'] == 'incomplete' and st_pf['outcome']['counted'] is False
                pf_dirs = [p for p in runs_pf.iterdir() if p.is_dir()]
                assert len(pf_dirs) == 1, (sc_name, 'remaining repeat rounds started after preflight failure', pf_dirs)
                run_pf = pf_dirs[0]
                saved_pf = json.loads((run_pf/'results.json').read_text('utf-8'))
                assert all(s['status'] in ('启动或运行失败', '已停止') for s in saved_pf)
                pa = saved_pf[0]['preflight']
                assert pa['ok'] is False and pa.get('mode') in ('standard', 'legacy')
                if sc_name == 'ok_false_details':
                    assert pa['stage'] == 'pcb_delete_items' and pa['missing'] == ['pcb_begin_commit', 'pcb_get_tracks'], pa
                if sc_name == 'bad_stage_sanitize':
                    assert 'stage' not in pa and pa['missing'] == ['pcb_drop_commit'], pa
                res_text = (run_pf/'results.json').read_text('utf-8')
                assert 'Traceback' not in res_text and str(tmp) not in res_text and 'raw stderr secret' not in res_text
                pf_on_disk = run_pf/'A-review'/'preflight.json'
                if sc_name == 'missing_file':
                    assert not pf_on_disk.exists()
                else:
                    assert pf_on_disk.is_file(), 'preflight.json swallowed'
                    assert req('GET', f'/files/{run_pf.name}/A-review/preflight.json')[0] == 200
                    page = req('GET', f'/files/{run_pf.name}/')[1].decode('utf-8')
                    assert 'preflight.json' in page and 'task.json' in page
            finally:
                exit_all(ctxs_pf)

        # 1/3/5 repeat rounds: all rounds preserved in separate folders with snapshots/reports; metadata consistent while switching.
        for r_total in (1, 3, 5):
            runs_rep = tmp / f'runs-rep-{r_total}'
            state_rep, ctxs_rep = simulated_env(runs_rep, tmp/f'pricing-rep-{r_total}.json', 'Chase', 20, 17)
            enter_all(ctxs_rep)
            try:
                assert req('POST', '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'rounds': r_total, 'lanes': choices})[0] == 200
                deadline = time.monotonic() + 40
                polls = 0
                while True:
                    st_live = json.loads(req('GET', '/state')[1])
                    polls += 1
                    assert st_live['task']['id'] == st_live['lanes'][0]['task_id'] == st_live['lanes'][1]['task_id'], st_live['task']
                    assert st_live['mode'] == st_live['lanes'][0]['mode'] == st_live['lanes'][1]['mode'], (st_live['mode'], st_live['lanes'])
                    assert st_live['limit'] == st_live['lanes'][0]['limit'] and st_live['task']['project'] == st_live['lanes'][0]['project']
                    if not st_live['busy']:
                        break
                    assert time.monotonic() < deadline, f'{r_total}-round series timed out'
                    time.sleep(0.02)
                assert st_live['series_stop_reason'] is None
                rep_dirs = sorted(p for p in runs_rep.iterdir() if p.is_dir() and (p/'results.json').is_file())
                assert len(rep_dirs) == r_total, (r_total, rep_dirs)
                idxs, sids = [], set()
                for d in rep_dirs:
                    doc = json.loads((d/'task.json').read_text('utf-8'))
                    assert doc['mode'] == 'standard' and doc['series']['total'] == r_total
                    idxs.append(doc['series']['index']); sids.add(doc['series']['id'])
                    saved_rep = json.loads((d/'results.json').read_text('utf-8'))
                    assert all(l['mode'] == 'standard' and l['status'] == '已交卷' for l in saved_rep)
                    assert (d/'自动评审.md').is_file()
                    rep_txt = (d/'自动评审.md').read_text('utf-8')
                    if r_total > 1:
                        assert f"第 {doc['series']['index']} / {r_total} 轮" in rep_txt
                assert sorted(idxs) == list(range(1, r_total + 1)) and len(sids) == 1
                h_rep = json.loads(req('GET', '/history')[1])
                assert len(h_rep['rounds']) == r_total and all(r['mode'] == 'standard' and r['series']['total'] == r_total for r in h_rep['rounds'])
                arena.run_dir, arena.lanes = arena.latest()
                assert arena.run_dir in rep_dirs and all(l['mode'] == 'standard' for l in arena.lanes)
            finally:
                exit_all(ctxs_rep)

        # User stop mid-series keeps the interrupted round and prevents all remaining rounds.
        runs_stop = tmp / 'runs-rep-stop'
        state_stop, ctxs_stop = simulated_env(runs_stop, tmp/'pricing-rep-stop.json', 'Chase', 20, 17)
        gate = threading.Event()
        state_stop['gate'] = gate
        enter_all(ctxs_stop)
        try:
            assert req('POST', '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'rounds': 5, 'lanes': choices})[0] == 200
            deadline = time.monotonic() + 10
            while len(state_stop['codex_procs']) < 2:
                assert time.monotonic() < deadline, 'round 1 models did not start'
                time.sleep(0.02)
            code_stop, _ = req('POST', '/stop', '')
            assert code_stop == 200
            st_stopped = wait_idle(req, 20)
            assert st_stopped['series_stop_reason'] == 'stopped', st_stopped['series_stop_reason']
            stop_dirs = [p for p in runs_stop.iterdir() if p.is_dir() and (p/'results.json').is_file()]
            assert len(stop_dirs) == 1, ('rounds continued after stop', stop_dirs)
            saved_stop = json.loads((stop_dirs[0]/'results.json').read_text('utf-8'))
            assert all(l['status'] == '已停止' for l in saved_stop), [l['status'] for l in saved_stop]
            assert json.loads((stop_dirs[0]/'task.json').read_text('utf-8'))['series']['total'] == 5
        finally:
            gate.set()
            exit_all(ctxs_stop)

        # Series aborts remaining rounds on startup/interrupt/exception statuses and audit failure.
        for st_bad in ('启动或运行失败', '后台中断', '调用异常'):
            assert arena.series_failure([{'status': st_bad}, {'status': '已交卷', 'audit_status': 'complete'}])
        assert arena.series_failure([{'status': '已交卷', 'audit_status': 'failed'}, {'status': '已交卷', 'audit_status': 'complete'}])
        assert arena.series_failure([{'status': '已交卷', 'audit_status': 'complete'}, {'status': '已超时', 'audit_status': 'complete'}]) is None
        runs_af = tmp / 'runs-audit-abort'
        state_af, ctxs_af = simulated_env(runs_af, tmp/'pricing-af.json', 'Chase', 20, 17)
        enter_all(ctxs_af)
        try:
            with patch.object(judge, 'audit', side_effect=RuntimeError('audit boom')), \
                 patch.object(judge_v2.JUDGE, 'audit', side_effect=RuntimeError('audit boom')):
                assert req('POST', '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'rounds': 3, 'lanes': choices})[0] == 200
                st_af = wait_idle(req, 25)
            af_dirs = [p for p in runs_af.iterdir() if p.is_dir() and (p/'results.json').is_file()]
            assert len(af_dirs) == 1 and '复核失败' in st_af['series_stop_reason'], (af_dirs, st_af['series_stop_reason'])
            saved_af = json.loads((af_dirs[0]/'results.json').read_text('utf-8'))
            assert any(l['audit_status'] == 'failed' for l in saved_af)
        finally:
            exit_all(ctxs_af)

        # open-led runs only in engineer end-to-end (simulated judge/MCP processes).
        t_open = tasks.get_task('open-led')
        assert t_open and arena.lane_judge({'task_id': 'open-led', 'score_version': 2}) is judge_v2.JUDGE_OPEN_LED
        runs_open = tmp / 'runs-open-led'
        state_open, ctxs_open = simulated_env(runs_open, tmp/'pricing-open.json', 'Indicator', t_open['parts'], t_open['nets'],
                                              judge_obj=judge_v2.JUDGE_OPEN_LED)
        enter_all(ctxs_open)
        try:
            assert req('POST', '/start', {'task_id': 'open-led', 'mode': 'engineer', 'rounds': 1, 'lanes': choices})[0] == 200
            st_open = wait_idle(req, 20)
            assert st_open['mode'] == 'engineer' and all(l['mode'] == 'engineer' and l['task_id'] == 'open-led' for l in st_open['lanes'])
            assert all(p[-1] == 'engineer' for p in state_open['preflight_calls']) and len(state_open['preflight_calls']) == 2
            assert {s for s, _ in state_open['audits']} == {'A', 'B'} and all(p == 'Indicator' for _, p in state_open['audits'])
            codex_args = [(args, Path(cwd).name) for args, cwd in state_open['popen_args'] if 'api-server' not in args]
            for args, side in codex_args:
                en = json.loads([a for a in args if a.startswith('mcp_servers.kicad-mcp-pro.enabled_tools=')][0].split('=', 1)[1])
                assert en == arena.mode_tools('engineer') and 'lib_get_datasheet_url' in en and 'sim_run_transient' in en
            prompts = {Path(cwd).name: p.stdin.getvalue().decode('utf-8') for p, cwd in state_open['codex_procs']}
            assert all('open-led 裁判另有 DLL 双工况独立验算' in pr for pr in prompts.values())
            if not arena.dependency_status()['ngspice']['available']:
                assert all('仅可配置仿真模型/指令' in pr for pr in prompts.values())
                assert st_open['dependencies']['ngspice']['available'] is False
                assert 'ngspice' in st_open['modes']['engineer']['sim_hint'] and 'DLL' in st_open['modes']['engineer']['sim_hint']
        finally:
            exit_all(ctxs_open)

        # repair-led accepts legacy/standard/full, rejects engineer; no model invoked for metadata-only starts.
        runs_rm = tmp / 'runs-repair-modes'
        saved_rm = (arena.run_dir, arena.lanes)
        try:
            with patch.multiple(arena, RUNS=runs_rm, PRICING_FILE=tmp/'pricing-rm.json', race=lambda: None,
                                run_dir=None, lanes=[], busy=False, round_ctx=None):
                for md in ('legacy', 'standard', 'full'):
                    assert req('POST', '/start', {'task_id': 'repair-led', 'mode': md, 'lanes': choices})[0] == 200
                    arena.busy = False
                    st_rm = json.loads(req('GET', '/state')[1])
                    assert st_rm['mode'] == md and all(l['mode'] == md and l['task_id'] == 'repair-led' for l in st_rm['lanes'])
                assert req('POST', '/start', {'task_id': 'repair-led', 'mode': 'engineer', 'lanes': choices})[0] == 400
        finally:
            arena.busy = False
            arena.run_dir, arena.lanes = saved_rm

        server.shutdown()

print('PASS')
