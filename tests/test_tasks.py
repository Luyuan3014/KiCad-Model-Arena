"""Offline checks for local task registry, validation and task HTTP endpoints."""
import copy, io, json, os, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, tasks
from types import SimpleNamespace


def build_fixture(base):
    base.mkdir(parents=True, exist_ok=True)
    (base/'task.json').write_text(json.dumps(dict(title='子目录题', summary='子目录摘要', private='internal'),
                                            ensure_ascii=False), encoding='utf-8')
    (base/'brief.txt').write_text('子目录题面第一行\n第二行\n', encoding='utf-8')
    st = base/'Starter'
    st.mkdir(exist_ok=True)
    for ext in ('pro', 'sch', 'pcb'):
        (st/f'Demo.kicad_{ext}').write_text(f'({ext} content)\n', encoding='utf-8')
    return dict(id='demo-task', difficulty='简单', level='L2', limit=1800, parts=10, nets=8, version=2,
                score_version=2, project='Demo', judge='demo_v2',
                meta='task.json', brief='brief.txt', starter='Starter')


def expect_invalid(defn, task_root):
    try:
        tasks.validate_task(defn, task_root)
    except ValueError:
        pass
    else:
        raise AssertionError(f'should reject definition: {defn}')
    with patch('sys.stderr', io.StringIO()):
        assert tasks.load_registry(task_root, [defn]) == {}, defn


def assert_public(meta):
    assert set(meta) == set(tasks.PUBLIC_FIELDS), meta
    blob = json.dumps(meta, ensure_ascii=False)
    for secret in (str(ROOT), 'task/', 'task\\', 'Starter', 'judge', 'brief_path', 'starter_dir', '.py'):
        assert secret not in blob, (secret, blob)


# Default registration reuses task/ files and unified V2 scoring in place.
default = tasks.get_task(tasks.DEFAULT_TASK_ID)
assert default and default['id'] == 'led-chaser' and tasks.DEFAULT_TASK_ID == 'led-chaser'
assert default['brief_path'] == (ROOT/'task'/'brief.txt').resolve()
assert default['starter_dir'] == (ROOT/'task'/'Starter').resolve()
assert default['judge'] is tasks.JUDGES['led_chaser_v2'] and default['judge_key'] == 'led_chaser_v2'
assert default['score_version'] == 2 and default['version'] == 1 and default['task_version'] == 1
assert 'led_chaser_v1' not in tasks.JUDGES and arena.lane_judge({'task_id': 'led-chaser', 'score_version': 1}) is None
assert arena.lane_judge({'task_id': 'led-chaser', 'score_version': 2}) is tasks.JUDGES['led_chaser_v2']
pub = tasks.public_task(default)
assert_public(pub)
meta_on_disk = json.loads((ROOT/'task'/'task.json').read_text('utf-8'))
assert pub['title'] == meta_on_disk['title'] and pub['summary'] == meta_on_disk['summary']
assert (pub['difficulty'], pub['level'], pub['limit'], pub['parts'], pub['nets']) == ('中等', 'L3', 2700, 20, 17)
pub['title'] = 'mutated'
assert tasks.get_task('led-chaser')['title'] == meta_on_disk['title']  # whitelist copy, registry not mutated

for bad_id in ('unknown', '../led-chaser', 'LED-CHASER', '', None, 123, 'a/b', 'a\\b', '.led-chaser'):
    assert tasks.get_task(bad_id) is None, bad_id

# Synthetic fixture validation and rejection matrix.
with patch.dict(tasks.JUDGES, {'demo_v2': SimpleNamespace(task_id='demo-task', task_version=2, score_version=2),
                              'unreg_v2': SimpleNamespace(task_id='unregistered', task_version=2, score_version=2)},
                clear=False), tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    bank = tmp/'bank'
    sub = bank
    good_def = build_fixture(sub)
    outside = tmp/'outside.txt'
    outside.write_text('OUTSIDE SECRET BRIEF', encoding='utf-8')
    outside_starter = tmp/'outside-starter'
    outside_starter.mkdir()
    for ext in ('pro', 'sch', 'pcb'):
        (outside_starter/f'Demo.kicad_{ext}').write_text('outside', encoding='utf-8')

    t = tasks.validate_task(good_def, bank)
    assert t['title'] == '子目录题' and t['summary'] == '子目录摘要' and t['version'] == 2
    assert_public(tasks.public_task(t))
    assert tasks.read_brief(t) == (sub/'brief.txt').read_bytes()

    # Nested task directories inside task root are allowed for later batches.
    nested_dir = bank/'nested'
    nested_def = build_fixture(nested_dir)
    nested_def.update(meta='nested/task.json', brief='nested/brief.txt', starter='nested/Starter')
    assert tasks.validate_task(nested_def, bank)['brief_path'] == (nested_dir/'brief.txt').resolve()

    # Unregistered directory on disk is not discoverable by ID.
    unreg = bank/'unregistered'
    unreg_def = build_fixture(unreg)
    unreg_def.update(id='unregistered', judge='unreg_v2')
    assert tasks.validate_task(unreg_def, unreg)['id'] == 'unregistered'
    assert tasks.get_task('unregistered') is None

    cases = []
    for bad in ('../x', 'a/b', 'a\\b', 'a b', '.x', 'UPPER', '', 'x'*65, None, 5):
        cases.append(dict(good_def, id=bad))
    for key in ('brief', 'meta', 'starter'):
        for rel in ('../outside.txt', str(outside), '..\\outside.txt', '..', '/etc/passwd', 'C:/Windows/win.ini',
                    f'sub/..\\outside.txt', ''):
            cases.append(dict(good_def, **{key: rel}))
    cases.append(dict(good_def, brief=str(bank/'brief.txt')))
    for bad in ('../Demo', 'a/b', 'Demo.kicad_sch', 'a.b', '', None):
        cases.append(dict(good_def, project=bad))
    for bad in ('missing', '../judge.py', 'judge.py', '', None):
        cases.append(dict(good_def, judge=bad))
    for key in ('limit', 'parts', 'nets', 'version', 'score_version'):
        for val in (0, -1, True, '1', 1.5, None):
            cases.append(dict(good_def, **{key: val}))
    for bad in ('', 'L0', 'l3', '3', None):
        cases.append(dict(good_def, level=bad))
    for bad in ('', '  ', '中\n等', None):
        cases.append(dict(good_def, difficulty=bad))
    for c in cases:
        expect_invalid(c, bank)

    # Missing or empty brief / trio parts are rejected.
    brief_file = sub/'brief.txt'
    orig_brief = brief_file.read_bytes()
    brief_file.unlink()
    expect_invalid(good_def, bank)
    for bad_bytes in (b'   \n', b'\xff\xfe\x80'):
        brief_file.write_bytes(bad_bytes)
        expect_invalid(good_def, bank)
    brief_file.write_bytes(orig_brief)

    for ext in ('pro', 'sch', 'pcb'):
        f = sub/'Starter'/f'Demo.kicad_{ext}'
        saved = f.read_bytes()
        f.unlink()
        expect_invalid(good_def, bank)
        f.write_bytes(b'')
        expect_invalid(good_def, bank)
        f.write_bytes(saved)

    meta_file = sub/'task.json'
    orig_meta = meta_file.read_bytes()
    for bad_meta in (b'{}', b'{"title": "x"}', b'not json', b'[]'):
        meta_file.write_bytes(bad_meta)
        expect_invalid(good_def, bank)
    meta_file.write_bytes(orig_meta)

    # Symlink escaping task root is rejected (when OS permits creating symlinks).
    link = sub/'link.txt'
    try:
        os.symlink(outside, link)
    except OSError:
        link = None
    if link is not None:
        expect_invalid(dict(good_def, brief='link.txt'), bank)
        link.unlink()

    # load_registry skips invalid/duplicate definitions and keeps valid ones.
    bad_one = dict(good_def, id='bad-task', brief='../outside.txt')
    with patch('sys.stderr', io.StringIO()) as err:
        reg = tasks.load_registry(bank, [bad_one, good_def, good_def])
        assert list(reg) == ['demo-task'] and err.getvalue()

    # HTTP endpoints with isolated RUNS/pricing; no model or KiCad calls.
    with arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler) as server:
        server.address = '127.0.0.1:' + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with patch.multiple(arena, RUNS=tmp/'runs', PRICING_FILE=tmp/'pricing.json', run_dir=None, lanes=[], busy=False):
            def req(path, host=None):
                conn = HTTPConnection(server.address, timeout=5)
                headers = {'Host': host} if host else {}
                conn.request('GET', path, headers=headers)
                r = conn.getresponse()
                data = r.read()
                code, ctype = r.status, r.getheader('Content-Type')
                conn.close()
                return code, data, ctype or ''

            code, body, ctype = req('/tasks')
            assert code == 200 and ctype.startswith('application/json')
            items = json.loads(body)
            assert isinstance(items, list) and len(items) == len(tasks.REGISTRY)
            by_id = {i['id']: i for i in items}
            assert by_id['led-chaser'] == arena.TASK and {'led-chaser', 'led-indicator', 'timer-led'} <= set(by_id)
            for item in items:
                assert_public(item)

            code, body, _ = req('/state')
            st = json.loads(body)
            assert code == 200 and st['task'] == arena.TASK and st['limit'] == 2700
            assert st['task']['id'] == 'led-chaser' and st['task']['title']
            assert_public(st['task'])

            orig_bytes = (ROOT/'task'/'brief.txt').read_bytes()
            for p in ('/brief', '/brief?task_id=led-chaser'):
                code, body, ctype = req(p)
                assert code == 200 and ctype.startswith('text/plain') and body == orig_bytes, (p, code)

            bad_queries = [
                'task_id=unknown', 'task_id=', 'task_id=..%2Fbrief.txt', 'task_id=..%2F..%2FREADME.md',
                'task_id=%2e%2e%2f%2e%2e%2ftask%2Fbrief.txt', 'task_id=..%5Ctask%5Cbrief.txt',
                'task_id=%2Fetc%2Fpasswd', 'task_id=C%3A%5CWindows%5Cwin.ini',
                'task_id=led-chaser&task_id=led-chaser', 'task_id=led%20chaser', 'task_id=LED-CHASER',
                'task_id=unregistered',
            ]
            for q in bad_queries:
                code, body, _ = req('/brief?' + q)
                assert code == 404, (q, code, body)
                assert str(ROOT).encode() not in body and b'brief.txt' not in body, (q, body)
            assert req('/tasks', host='evil.example')[0] == 403

            # Registering a second valid task exposes its brief and public metadata only via registry lookup.
            with patch.dict(tasks.REGISTRY, {'demo-task': t}, clear=False):
                items = json.loads(req('/tasks')[1])
                assert {'led-chaser', 'demo-task'} <= {i['id'] for i in items}
                demo_item = next(i for i in items if i['id'] == 'demo-task')
                assert (demo_item['title'], demo_item['version'], demo_item['limit']) == ('子目录题', 2, 1800)
                assert_public(demo_item)
                code, body, _ = req('/brief?task_id=demo-task')
                assert code == 200 and body == orig_brief and '子目录题面' in body.decode('utf-8')
                assert req('/brief')[1] == orig_bytes  # legacy /brief stays on default task

                # Brief deleted after load, or internal path escaping root -> 404 without leaking paths.
                brief_file.unlink()
                assert req('/brief?task_id=demo-task')[0] == 404
                brief_file.write_bytes(orig_brief)
            with patch.dict(tasks.REGISTRY, {'escape-task': dict(t, id='escape-task', brief_path=outside)}, clear=False):
                code, body, _ = req('/brief?task_id=escape-task')
                assert code == 404 and b'OUTSIDE' not in body and str(tmp).encode() not in body

            # Invalid definitions never enter an HTTP-served registry.
            with patch('sys.stderr', io.StringIO()):
                reg = tasks.load_registry(bank, [bad_one, good_def])
            with patch.object(tasks, 'REGISTRY', reg):
                assert [i['id'] for i in json.loads(req('/tasks')[1])] == ['demo-task']
                assert req('/brief?task_id=bad-task')[0] == 404

        server.shutdown()

print('PASS')
