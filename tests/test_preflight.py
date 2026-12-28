"""Offline V2-05 environment preflight, safe startup and atomic start checks."""
import copy, json, os, shutil, subprocess, sys, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, tasks
from types import SimpleNamespace


def http_request(server, method, path, body=None, auth=True):
    conn = HTTPConnection(server.address, timeout=10)
    headers = {'Origin': 'http://'+server.address}
    if auth:
        headers['X-Arena'] = '1'
    raw = body
    if isinstance(body, (dict, list)):
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json; charset=utf-8'
    elif isinstance(body, str):
        raw = body.encode('utf-8')
    conn.request(method, path, raw, headers)
    resp = conn.getresponse()
    data = resp.read()
    status = resp.status
    ctype = resp.getheader('Content-Type') or ''
    conn.close()
    return status, data, ctype


def sample_lanes():
    base = dict(status='已交卷', calls=4, seconds=120, events=['完成'], sch=1, pcb=1, usage={},
                score_detail=[], task_id='led-chaser', task_version=1, score_version=1, limit=2700,
                project='Chase', mode='standard', effort='high', audit_status='complete',
                erc=0, drc=0, open=0, parity=0)
    a = dict(base, model='old-model-a', score=88, passed=True)
    b = dict(base, model='old-model-b', score=66, passed=False)
    return [a, b]


def seed_old_round(runs):
    rid = '20261227-010203-000001'
    folder = runs/rid
    folder.mkdir(parents=True, exist_ok=True)
    lanes = sample_lanes()
    (folder/'results.json').write_text(json.dumps(lanes, ensure_ascii=False), encoding='utf-8')
    meta = tasks.public_task(tasks.get_task('led-chaser'))
    meta['score_version'] = 1
    (folder/'task.json').write_text(json.dumps({'task': meta, 'brief': '旧轮题面', 'mode': 'standard'},
                                               ensure_ascii=False), encoding='utf-8')
    (folder/'自动评审.md').write_text('旧轮报告\n', encoding='utf-8')
    return rid, folder, lanes


def write_fake_env(root):
    codex_home = root/'codex-home'
    appdata = root/'appdata'
    codex_home.mkdir(parents=True, exist_ok=True)
    codex_exe = appdata/'npm/node_modules/@openai/codex/bin/codex.exe'
    codex_exe.parent.mkdir(parents=True, exist_ok=True)
    codex_exe.write_bytes(b'MZ-fake-codex')
    cli = root/'kicad/bin/kicad-cli.exe'
    cli.parent.mkdir(parents=True, exist_ok=True)
    cli.write_bytes(b'MZ-fake-kicad')
    kipy = root/'venv/Scripts/python.exe'
    kipy.parent.mkdir(parents=True, exist_ok=True)
    kipy.write_bytes(b'MZ-fake-python')
    kipy_pkg = root/'venv/Lib/site-packages/kipy'
    kipy_pkg.mkdir(parents=True, exist_ok=True)
    (kipy_pkg/'__init__.py').write_text('', encoding='utf-8')
    mcp_exe = root/'mcp/kicad-mcp-pro.exe'
    mcp_exe.parent.mkdir(parents=True, exist_ok=True)
    mcp_exe.write_bytes(b'MZ-fake-mcp')
    catalog_path = codex_home/'catalog.json'
    catalog = {'models': [
        {'slug': 'm-alpha', 'display_name': 'Alpha', 'visibility': 'list', 'supported_in_api': True,
         'default_reasoning_level': 'high', 'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'high'}]},
        {'slug': 'm-beta', 'display_name': 'Beta', 'visibility': 'list', 'supported_in_api': True,
         'default_reasoning_level': 'high', 'supported_reasoning_levels': [{'effort': 'medium'}, {'effort': 'high'}]},
    ]}
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')
    conf_path = codex_home/'config.toml'

    def write_conf(cli_value=None, mcp_command=None):
        cli_s = json.dumps(str(cli_value if cli_value is not None else cli))
        cmd_s = json.dumps(str(mcp_command if mcp_command is not None else mcp_exe))
        cat_s = json.dumps(str(catalog_path))
        text = (f'model_catalog_json = {cat_s}\n'
                f'[mcp_servers.{arena.MCP}]\ncommand = {cmd_s}\nargs = []\n'
                f'[mcp_servers.{arena.MCP}.env]\nKICAD_MCP_KICAD_CLI = {cli_s}\n'
                f'API_KEY = "CANARY_SECRET_8f31c9"\n')
        conf_path.write_text(text, encoding='utf-8')

    write_conf()
    choices = [dict(model='m-alpha', effort='low'), dict(model='m-beta', effort='high')]
    return dict(codex_home=codex_home, appdata=appdata, codex_exe=codex_exe, cli=cli, kipy=kipy,
                kipy_pkg=kipy_pkg, mcp_exe=mcp_exe, catalog_path=catalog_path, conf_path=conf_path,
                write_conf=write_conf, choices=choices, catalog=catalog)


CHILD_SCRIPT = r'''
import json, os, sys, threading
from http.client import HTTPConnection
from pathlib import Path

mode = sys.argv[1]
runs = Path(sys.argv[2])
secret = b'CANARY_SECRET_8f31c9'
import arena
assert isinstance(arena.CONF, dict)
assert isinstance(arena.OPTIONS, dict)
arena.RUNS = runs
arena.PRICING_FILE = runs.parent/'pricing.json'
arena.run_dir, arena.lanes = arena.latest()

if mode in ('missing', 'corrupt'):
    assert arena.OPTIONS == {}, arena.OPTIONS
assert len(arena.fresh()) == 2

server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
server.address = '127.0.0.1:' + str(server.server_port)
threading.Thread(target=server.serve_forever, daemon=True).start()

def req(method, path, body=None):
    c = HTTPConnection(server.address, timeout=10)
    h = {'Host': server.address}
    raw = None
    if body is not None:
        raw = json.dumps(body).encode('utf-8')
        h.update({'Content-Type': 'application/json', 'Origin': 'http://'+server.address, 'X-Arena': '1'})
    c.request(method, path, raw, h)
    r = c.getresponse()
    data = r.read()
    code = r.status
    c.close()
    return code, data

try:
    code, raw = req('GET', '/state')
    assert code == 200, (code, raw)
    st = json.loads(raw)
    if mode in ('missing', 'corrupt'):
        assert st['run'] == '20261227-010203-000001', st['run']
        assert [l['model'] for l in st['lanes']] == ['old-model-a', 'old-model-b'], st['lanes']
    else:
        assert st['models'] == {} and len(st['fresh_lanes']) == 2, st
    code, hist_raw = req('GET', '/history')
    assert code == 200 and any(r['run'] == '20261227-010203-000001' for r in json.loads(hist_raw)['rounds'])
    code, pf_raw = req('GET', '/preflight')
    assert code == 200, (code, pf_raw)
    pf = json.loads(pf_raw)
    assert pf['ready'] is False and isinstance(pf.get('checks'), list) and pf['checks'], pf
    assert all({'name', 'status', 'message'} <= set(x) for x in pf['checks'])
    assert secret not in pf_raw
    if mode == 'empty_models':
        try:
            arena.fresh([{'model': 'x', 'effort': 'high'}, {'model': 'x', 'effort': 'high'}])
            raise AssertionError('explicit choices accepted with empty catalog')
        except ValueError:
            pass
    before_dirs = sorted(p.name for p in runs.iterdir())
    before_run = arena.run_dir
    code, start_raw = req('POST', '/start', [{'model': 'm-alpha', 'effort': 'low'}, {'model': 'm-beta', 'effort': 'high'}])
    assert code >= 400, (code, start_raw)
    assert arena.run_dir == before_run and arena.busy is False
    assert sorted(p.name for p in runs.iterdir()) == before_dirs
finally:
    server.shutdown()
    server.server_close()
print('CHILD OK')
'''


def run_subprocess_cases(base):
    base.mkdir(parents=True, exist_ok=True)
    child = base/'child_preflight.py'
    child.write_text(CHILD_SCRIPT, encoding='utf-8')
    for case in ('missing', 'corrupt', 'empty_models'):
        work = base/case
        codex_home = work/'codex-home'
        appdata = work/'appdata'
        codex_home.mkdir(parents=True, exist_ok=True)
        appdata.mkdir(parents=True, exist_ok=True)
        runs = work/'Runs'
        seed_old_round(runs)
        if case in ('corrupt', 'empty_models'):
            conf_text = ('model_catalog_json = "catalog.json"\n'
                         '[mcp_servers.kicad-mcp-pro]\ncommand = "nonexistent-mcp-cmd"\n'
                         '[mcp_servers.kicad-mcp-pro.env]\n')
            if case == 'corrupt':
                conf_text += 'BROKEN = "CANARY_SECRET_8f31c9"\ninvalid = ['
                (codex_home/'catalog.json').write_text('{"models": [BROKEN', encoding='utf-8')
            else:
                conf_text += 'KICAD_MCP_KICAD_CLI = "x"\n'
                (codex_home/'catalog.json').write_text(json.dumps({'models': []}), encoding='utf-8')
            (codex_home/'config.toml').write_text(conf_text, encoding='utf-8')
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update({'CODEX_HOME': str(codex_home), 'USERPROFILE': str(work/'profile'),
                    'APPDATA': str(appdata), 'PYTHONPATH': str(ROOT/'src'), 'PYTHONIOENCODING': 'utf-8'})
        if case == 'missing':
            env.pop('APPDATA', None)
        cp = subprocess.run([sys.executable, '-B', str(child), case, str(runs)],
                            cwd=str(work), env=env, capture_output=True, text=True, encoding='utf-8', timeout=60)
        assert cp.returncode == 0 and 'CHILD OK' in cp.stdout, (case, cp.returncode, cp.stdout, cp.stderr[-2000:])


def run_http_cases():
    from urllib.parse import urlencode
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        env = write_fake_env(tmp/'env')
        runs = tmp/'runs'
        rid, old_dir, old_lanes = seed_old_round(runs)
        old_results_bytes = (old_dir/'results.json').read_bytes()
        pricing_file = tmp/'pricing.json'
        race_calls = []
        orig_runtime = dict(conf=arena.CONF, catalog=arena.CATALOG, models=arena.MODELS,
                            options=arena.OPTIONS, cli=arena.CLI, codex=arena.CODEX)

        server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
        if True:
            server.address = '127.0.0.1:' + str(server.server_port)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            patches = [
                patch.dict(os.environ, {'CODEX_HOME': str(env['codex_home']), 'APPDATA': str(env['appdata'])}),
                patch.multiple(arena, RUNS=runs, PRICING_FILE=pricing_file, KIPY=env['kipy'],
                               race=lambda: race_calls.append('race'), run_dir=old_dir,
                               lanes=copy.deepcopy(old_lanes), busy=False, round_ctx=None,
                               series_plan=None, series_state=None, series_stop_reason=None),
                patch('subprocess.Popen', side_effect=AssertionError('preflight/start must not spawn Popen')),
                patch('subprocess.run', side_effect=AssertionError('preflight/start must not spawn run')),
            ]
            for p in patches:
                p.start()
            try:
                def reset_old():
                    arena.run_dir = old_dir
                    arena.lanes = copy.deepcopy(old_lanes)
                    arena.round_ctx = None
                    arena.busy = False
                    arena.series_plan = None
                    arena.series_state = None
                    race_calls.clear()

                def dirs_now():
                    return sorted(p.name for p in runs.iterdir()) if runs.exists() else []

                def assert_blocked(label):
                    reset_old()
                    before = dirs_now()
                    code, raw, _ = http_request(server, 'POST', '/start', {
                        'task_id': 'led-chaser', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                    assert code >= 400, (label, code, raw)
                    assert arena.run_dir == old_dir and arena.busy is False, (label, arena.run_dir, arena.busy)
                    assert dirs_now() == before, (label, 'leftover dirs', dirs_now(), before)
                    assert not race_calls, (label, 'race started')
                    assert (old_dir/'results.json').read_bytes() == old_results_bytes
                    code, st_raw, _ = http_request(server, 'GET', '/state')
                    st = json.loads(st_raw)
                    assert code == 200 and st['run'] == rid, (label, 'old round not visible', st)
                    assert [l['model'] for l in st['lanes']] == ['old-model-a', 'old-model-b']
                    return raw.decode('utf-8', errors='replace')

                # 1. Healthy environment: pricing warning is non-blocking.
                code, pf_raw, ctype = http_request(server, 'GET', '/preflight')
                assert code == 200 and ctype.startswith('application/json'), (code, ctype, pf_raw)
                pf = json.loads(pf_raw)
                assert pf['ready'] is True, pf
                assert all({'name', 'status', 'message'} <= set(x) for x in pf['checks'])
                by_name = list(pf['checks'])
                for kw in ('Codex', 'KiCad CLI', 'KiPy', 'MCP', '赛题', '输出目录'):
                    assert any(kw in x['name'] for x in by_name), (kw, pf)
                assert any('模型' in x['name'] and ('档位' in x['name'] or '强度' in x['name']) for x in by_name), pf
                price_items = [x for x in pf['checks'] if '单价' in x['name'] or '价格' in x['name']]
                assert price_items and all(x['status'] == 'warn' for x in price_items), pf
                assert b'CANARY_SECRET_8f31c9' not in pf_raw
                assert dirs_now() == [rid], dirs_now()

                reset_old()
                code, raw, _ = http_request(server, 'POST', '/start', {
                    'task_id': 'led-chaser', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                assert code == 200, (code, raw)
                assert arena.run_dir != old_dir and (arena.run_dir/'task.json').is_file()
                import time as _time
                deadline = _time.monotonic()+2
                while not race_calls and _time.monotonic() < deadline:
                    _time.sleep(0.01)
                assert race_calls == ['race'], race_calls
                assert (old_dir/'results.json').read_bytes() == old_results_bytes
                reset_old()

                # 2. Config deleted / corrupted after page check; recovery via recheck without restart.
                conf_text = env['conf_path'].read_text(encoding='utf-8')
                env['conf_path'].unlink()
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False
                txt = assert_blocked('config deleted after check')
                assert '配置' in txt
                env['conf_path'].write_text('API_KEY = "CANARY_SECRET_8f31c9"\n[broken\n', encoding='utf-8')
                code, pf_bad, _ = http_request(server, 'GET', '/preflight')
                assert code == 200 and json.loads(pf_bad)['ready'] is False
                assert b'CANARY_SECRET_8f31c9' not in pf_bad
                assert_blocked('config malformed')
                env['conf_path'].write_text(conf_text, encoding='utf-8')
                pf_rec = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_rec['ready'] is True, pf_rec

                # 3. KiCad CLI missing after page check.
                missing_cli = env['cli'].parent/'missing-kicad-cli.exe'
                env['write_conf'](cli_value=missing_cli)
                pf_cli = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_cli['ready'] is False
                assert any('KiCad CLI' in x['name'] and x['status'] == 'error' for x in pf_cli['checks'])
                assert_blocked('cli path missing')
                env['cli'].unlink()
                env['write_conf']()
                assert_blocked('cli file deleted')
                env['cli'].write_bytes(b'MZ-fake-kicad')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True

                # 4. Codex executable missing and explicit CODEX override.
                env['codex_exe'].unlink()
                assert_blocked('codex exe missing')
                env['codex_exe'].write_bytes(b'MZ-fake-codex')
                with patch.object(arena, '_find_codex', return_value=None):
                    assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False
                    assert_blocked('discover CODEX missing')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True

                # 5. KiPy interpreter missing, or python present without kipy package.
                with patch.object(arena, 'KIPY', tmp/'no-kipy-python.exe'):
                    pf_k = json.loads(http_request(server, 'GET', '/preflight')[1])
                    assert pf_k['ready'] is False and any('KiPy' in x['name'] and x['status'] == 'error' for x in pf_k['checks'])
                    assert_blocked('kipy interpreter missing')
                shutil.move(str(env['kipy_pkg']), str(env['kipy_pkg'].parent/'kipy_moved'))
                pf_k2 = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_k2['ready'] is False and any('KiPy' in x['name'] and x['status'] == 'error' for x in pf_k2['checks'])
                assert_blocked('kipy package missing')
                shutil.move(str(env['kipy_pkg'].parent/'kipy_moved'), str(env['kipy_pkg']))

                # 6. MCP config invalid / disabled / missing command.
                bad_mcp = (f'model_catalog_json = {json.dumps(str(env["catalog_path"]))}\n'
                           f'[mcp_servers.other]\ncommand = {json.dumps(str(env["mcp_exe"]))}\n'
                           '[mcp_servers.other.env]\nX = "CANARY_SECRET_8f31c9"\n')
                env['conf_path'].write_text(bad_mcp, encoding='utf-8')
                pf_m = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_m['ready'] is False and any('MCP' in x['name'] and x['status'] == 'error' for x in pf_m['checks'])
                assert b'CANARY_SECRET_8f31c9' not in http_request(server, 'GET', '/preflight')[1]
                assert_blocked('mcp missing')
                env['write_conf'](mcp_command=tmp/'no-such-mcp.exe')
                assert_blocked('mcp command missing')
                conf_enabled_false = (f'model_catalog_json = {json.dumps(str(env["catalog_path"]))}\n'
                                      f'[mcp_servers.{arena.MCP}]\ncommand = {json.dumps(str(env["mcp_exe"]))}\n'
                                      'enabled = false\n'
                                      f'[mcp_servers.{arena.MCP}.env]\nKICAD_MCP_KICAD_CLI = {json.dumps(str(env["cli"]))}\n')
                env['conf_path'].write_text(conf_enabled_false, encoding='utf-8')
                assert_blocked('mcp disabled')
                env['write_conf']()
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True

                # 7. Catalog missing, empty, effort removed after page check.
                cat_text = env['catalog_path'].read_text(encoding='utf-8')
                env['catalog_path'].unlink()
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False
                assert_blocked('catalog deleted')
                env['catalog_path'].write_text('{"models": []}', encoding='utf-8')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False
                assert_blocked('empty catalog models')
                assert arena.fresh(options={}, models={}) and len(arena.fresh(options={}, models={})) == 2
                cat2 = copy.deepcopy(env['catalog'])
                cat2['models'][1]['supported_reasoning_levels'] = [{'effort': 'medium'}]
                env['catalog_path'].write_text(json.dumps(cat2), encoding='utf-8')
                q = urlencode({'task_id': 'led-chaser', 'mode': 'standard', 'lanes': json.dumps(env['choices'])})
                pf_eff = json.loads(http_request(server, 'GET', '/preflight?'+q)[1])
                assert pf_eff['ready'] is False and any(
                    ('档位' in x['message'] or '强度' in x['message'] or '思考' in x['message'])
                    for x in pf_eff['checks'] if x['status'] == 'error'), pf_eff
                st_eff = json.loads(http_request(server, 'GET', '/state')[1])
                assert st_eff['models']['m-beta']['efforts'] == ['medium'], st_eff['models']
                assert_blocked('unsupported effort after page check')
                code_bad_eff, _, _ = http_request(server, 'POST', '/start', {
                    'task_id': 'led-chaser', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                assert code_bad_eff == 400, code_bad_eff
                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                pf_back = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_back['ready'] is True, pf_back

                # 7b. Blank slugs/efforts rejected; catalog changes apply atomically after recheck.
                bad_tokens = {'models': [
                    {'slug': '', 'supported_reasoning_levels': [{'effort': 'high'}]},
                    {'slug': '   ', 'supported_reasoning_levels': [{'effort': 'high'}]},
                    {'slug': 'm-blank-eff', 'supported_reasoning_levels': [{'effort': ''}, {'effort': '   '}]},
                    {'slug': 'm-clean', 'supported_reasoning_levels': [{'effort': 'low'}, {'effort': ' '}, {'effort': ''}]},
                ]}
                env['catalog_path'].write_text(json.dumps(bad_tokens), encoding='utf-8')
                pf_clean = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_clean['ready'] is True, pf_clean
                assert list(arena.OPTIONS) == ['m-clean'] and arena.OPTIONS['m-clean']['efforts'] == ['low'], arena.OPTIONS
                reset_old()
                before_bc = dirs_now()
                clean_lane = dict(model='m-clean', effort='low')
                for bad_choice in (dict(model='', effort='high'), dict(model='m-blank-eff', effort=''),
                                   dict(model='m-clean', effort=' '), dict(model='  ', effort='low')):
                    code_bc, _, _ = http_request(server, 'POST', '/start', {
                        'task_id': 'led-chaser', 'lanes': [clean_lane, bad_choice], 'mode': 'standard', 'rounds': 1})
                    assert code_bc == 400, (bad_choice, code_bc)
                    assert arena.run_dir == old_dir and dirs_now() == before_bc and not race_calls
                only_bad = {'models': bad_tokens['models'][:3]}
                env['catalog_path'].write_text(json.dumps(only_bad), encoding='utf-8')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False
                assert_blocked('only blank slugs/efforts')

                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True
                prev_opts_obj = arena.OPTIONS
                prev_opts_copy = copy.deepcopy(prev_opts_obj)
                cat_plus = copy.deepcopy(env['catalog'])
                cat_plus['models'].append({'slug': 'm-gamma', 'display_name': 'Gamma',
                                           'default_reasoning_level': 'medium',
                                           'supported_reasoning_levels': [{'effort': 'medium'}, {'effort': 'high'}]})
                env['catalog_path'].write_text(json.dumps(cat_plus), encoding='utf-8')
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True
                assert arena.OPTIONS is not prev_opts_obj and prev_opts_obj == prev_opts_copy
                st_new = json.loads(http_request(server, 'GET', '/state')[1])
                assert 'm-gamma' in st_new['models'] and 'm-gamma' in arena.OPTIONS
                reset_old()
                code_g, raw_g, _ = http_request(server, 'POST', '/start', {
                    'task_id': 'led-chaser',
                    'lanes': [{'model': 'm-gamma', 'effort': 'medium'}, env['choices'][1]],
                    'mode': 'standard', 'rounds': 1})
                assert code_g == 200, (code_g, raw_g)
                env['catalog_path'].write_text(cat_text, encoding='utf-8')
                reset_old()

                # 8. Task / starter invalid (temp registry task only).
                bank = tmp/'bank'
                tdir = bank/'pf-task'
                (tdir/'Starter').mkdir(parents=True)
                (tdir/'task.json').write_text(json.dumps({'title': '预检测试题', 'summary': '测试'}, ensure_ascii=False), encoding='utf-8')
                (tdir/'brief.txt').write_text('测试题面', encoding='utf-8')
                for ext in ('pro', 'sch', 'pcb'):
                    (tdir/'Starter'/f'Probe.kicad_{ext}').write_text(f'({ext})\n', encoding='utf-8')
                defn = dict(id='pf-broken-task', difficulty='简单', level='L1', limit=900, parts=1, nets=1,
                            version=1, score_version=2, project='Probe', judge='pf_probe_v2',
                            meta='pf-task/task.json', brief='pf-task/brief.txt', starter='pf-task/Starter')
                with patch.dict(tasks.JUDGES, {'pf_probe_v2': SimpleNamespace(task_id='pf-broken-task', task_version=1, score_version=2)}, clear=False):
                    t_ok = tasks.validate_task(defn, task_root=bank)
                  # Rebind registry within judge patch scope below.
                with patch.dict(tasks.JUDGES, {'pf_probe_v2': SimpleNamespace(task_id='pf-broken-task', task_version=1, score_version=2)}, clear=False), \
                     patch.dict(tasks.REGISTRY, {'pf-broken-task': t_ok}, clear=False):
                    assert json.loads(http_request(server, 'GET', '/preflight?task_id=pf-broken-task')[1])['ready'] is True
                    (tdir/'Starter/Probe.kicad_pcb').unlink()
                    pf_t = json.loads(http_request(server, 'GET', '/preflight?task_id=pf-broken-task')[1])
                    assert pf_t['ready'] is False and any('赛题' in x['name'] and x['status'] == 'error' for x in pf_t['checks'])
                    reset_old()
                    before = dirs_now()
                    code, _, _ = http_request(server, 'POST', '/start', {
                        'task_id': 'pf-broken-task', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                    assert code >= 400 and arena.run_dir == old_dir and dirs_now() == before and not race_calls
                with patch.object(tasks, 'DEFAULT_TASK_ID', 'missing-default-task'):
                    assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is False

                # 9. Output directory invalid or unwritable; probes use only temporary dirs.
                dirs_before_probe = dirs_now()
                runs_file = tmp/'runs-is-a-file'
                runs_file.write_text('not a dir', encoding='utf-8')
                with patch.object(arena, 'RUNS', runs_file):
                    pf_o = json.loads(http_request(server, 'GET', '/preflight')[1])
                    assert pf_o['ready'] is False and any('输出目录' in x['name'] and x['status'] == 'error' for x in pf_o['checks'])
                real_write_text = Path.write_text
                def deny_probe_write(self, *a, **kw):
                    if self.name == 'arena-probe.txt':
                        raise PermissionError('simulated read-only output')
                    return real_write_text(self, *a, **kw)
                with patch.object(Path, 'write_text', deny_probe_write):
                    pf_w = json.loads(http_request(server, 'GET', '/preflight')[1])
                    assert pf_w['ready'] is False and any('输出目录' in x['name'] and x['status'] == 'error' for x in pf_w['checks'])
                    assert_blocked('output write denied')
                assert dirs_now() == dirs_before_probe
                real_path_mkdir = Path.mkdir
                def deny_probe_mkdir(self, *a, **kw):
                    if self.name.startswith('.arena-preflight-'):
                        raise PermissionError('simulated ACL deny on mkdir')
                    return real_path_mkdir(self, *a, **kw)
                with patch.object(Path, 'mkdir', deny_probe_mkdir):
                    pf_pm = json.loads(http_request(server, 'GET', '/preflight')[1])
                    assert pf_pm['ready'] is False and any('输出目录' in x['name'] and x['status'] == 'error' for x in pf_pm['checks'])
                assert dirs_now() == dirs_before_probe

                # 10. Creation or task.json write failure preserves old run_dir and cleans staging.
                assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True
                reset_old()
                before = dirs_now()
                def deny_task_json(self, *a, **kw):
                    if self.name == 'task.json' and self.resolve().is_relative_to(runs.resolve()):
                        raise OSError('simulated task.json write failure')
                    return real_write_text(self, *a, **kw)
                with patch.object(Path, 'write_text', deny_task_json):
                    code, raw, _ = http_request(server, 'POST', '/start', {
                        'task_id': 'led-chaser', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                    assert code >= 400, (code, raw)
                assert arena.run_dir == old_dir and arena.busy is False and dirs_now() == before, (arena.run_dir, dirs_now(), before)
                assert not race_calls

                staging_mkdir_calls = []
                def deny_staging_mkdir(self, *a, **kw):
                    if self.parent == runs and self.name.startswith('.staging-'):
                        staging_mkdir_calls.append(self.name)
                        raise PermissionError('simulated mkdir failure')
                    return real_path_mkdir(self, *a, **kw)
                with patch.object(Path, 'mkdir', deny_staging_mkdir):
                    code, raw, _ = http_request(server, 'POST', '/start', {
                        'task_id': 'led-chaser', 'lanes': env['choices'], 'mode': 'standard', 'rounds': 1})
                    assert code >= 400, (code, raw)
                assert arena.run_dir == old_dir and arena.busy is False and dirs_now() == before
                assert not race_calls
                assert len(staging_mkdir_calls) == 1, staging_mkdir_calls

                # 10b. _prepare_next_round failure keeps previous round and leaves no partial directory.
                spec = dict(meta=tasks.public_task(tasks.get_task('led-chaser')), brief_text='题面',
                            trio={'pro': b'p', 'sch': b's', 'pcb': b'b'}, mode='standard', series_id=rid,
                            choices=env['choices'], total=3)
                with patch.object(Path, 'write_text', deny_task_json):
                    try:
                        arena._prepare_next_round(spec, 2)
                        raise AssertionError('expected _prepare_next_round failure')
                    except OSError:
                        pass
                assert arena.run_dir == old_dir and dirs_now() == before, (arena.run_dir, dirs_now())
                with patch.object(arena, 'OPTIONS', {}), patch.object(arena, 'MODELS', {}):
                    code_st, st_raw, _ = http_request(server, 'GET', '/state')
                    st_empty = json.loads(st_raw)
                    assert code_st == 200 and st_empty['run'] == rid and st_empty['models'] == {}
                    assert len(st_empty['fresh_lanes']) == 2

                # 11. dependency_status direct-index resilience and non-blocking default rate.
                with patch.multiple(arena, CONF={}, CLI=None), patch.object(arena, '_DEP_CACHE', None):
                    deps = arena.dependency_status()
                    assert deps['freerouting']['available'] is False and deps['ngspice']['available'] is False
                    assert arena.mode_public_info()
                    assert http_request(server, 'GET', '/state')[0] == 200
                pricing_file.write_text(json.dumps({'currency': '¥', 'default': {'input': 1, 'output': 2}}), encoding='utf-8')
                pf_p = json.loads(http_request(server, 'GET', '/preflight')[1])
                assert pf_p['ready'] is True and all(x['status'] == 'ok' for x in pf_p['checks'] if '单价' in x['name']), pf_p
            finally:
                server.shutdown()
                server.server_close()
                arena._install_runtime(orig_runtime)
                for p in reversed(patches):
                    p.stop()


def run_direct_catalog_post_case():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        env = write_fake_env(tmp/'env')
        runs = tmp/'runs'
        rid, old_dir, old_lanes = seed_old_round(runs)
        server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
        server.address = '127.0.0.1:' + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        orig_runtime = dict(conf=arena.CONF, catalog=arena.CATALOG, models=arena.MODELS,
                            options=arena.OPTIONS, cli=arena.CLI, codex=arena.CODEX)
        real_lock = arena.publish_lock
        class TrackedLock:
            def __init__(self):
                self.depth = 0
            def __enter__(self):
                real_lock.acquire()
                self.depth += 1
                return self
            def __exit__(self, *a):
                self.depth -= 1
                real_lock.release()
        tracker = TrackedLock()
        real_install = arena._install_runtime
        def checked_install(snap):
            assert tracker.depth > 0, '_install_runtime must run under publish_lock'
            return real_install(snap)
        patches = [
            patch.dict(os.environ, {'CODEX_HOME': str(env['codex_home']), 'APPDATA': str(env['appdata'])}),
            patch.multiple(arena, RUNS=runs, PRICING_FILE=tmp/'pricing.json', KIPY=env['kipy'],
                           race=lambda: None, run_dir=old_dir, lanes=copy.deepcopy(old_lanes), busy=False,
                           round_ctx=None, series_plan=None, series_state=None, series_stop_reason=None,
                           publish_lock=tracker, _install_runtime=checked_install),
            patch('subprocess.Popen', side_effect=AssertionError('must not spawn Popen')),
            patch('subprocess.run', side_effect=AssertionError('must not spawn run')),
        ]
        for p in patches:
            p.start()
        try:
            assert json.loads(http_request(server, 'GET', '/preflight')[1])['ready'] is True
            cat = copy.deepcopy(env['catalog'])
            cat['models'][0]['context_window'] = 128000
            cat['models'][0]['truncation_policy'] = {'mode': 'bytes', 'limit': 64000}
            cat['models'].append({'slug': 'probe-new', 'display_name': 'New Probe', 'context_window': 128000,
                                  'truncation_policy': {'mode': 'bytes', 'limit': 10000},
                                  'default_reasoning_level': 'high',
                                  'supported_reasoning_levels': [{'effort': 'high'}, {'effort': 'low'}]})
            env['catalog_path'].write_text(json.dumps(cat), encoding='utf-8')
            # Unit-level fresh with explicit snapshot must not consult stale global MODELS.
            snap = arena._read_disk_runtime()
            direct_fresh = arena.fresh([{'model': 'probe-new', 'effort': 'low'}, {'model': 'm-alpha', 'effort': 'low'}],
                                       mode='full', options=snap['options'], models=snap['models'])
            assert direct_fresh[0]['truncation_policy']['limit'] == 32768, direct_fresh[0]
            assert direct_fresh[1]['truncation_policy']['limit'] == 64000, direct_fresh[1]
            # Restore stale globals to pre-edit state, then POST /start directly WITHOUT a prior GET /preflight.
            real_install(orig_runtime)
            arena.run_dir = old_dir
            arena.lanes = copy.deepcopy(old_lanes)
            arena.busy = False
            choices = [{'model': 'probe-new', 'effort': 'low'}, {'model': 'm-alpha', 'effort': 'high'}]
            code, raw, _ = http_request(server, 'POST', '/start', {
                'task_id': 'led-chaser', 'lanes': choices, 'mode': 'standard', 'rounds': 1})
            assert code == 200, (code, raw)
            assert arena.lanes[0]['model'] == 'probe-new'
            assert arena.lanes[0]['truncation_policy']['limit'] == 10000, arena.lanes[0]
            assert arena.lanes[1]['truncation_policy']['limit'] == 64000, arena.lanes[1]
            assert (old_dir/'results.json').read_bytes() == json.dumps(old_lanes, ensure_ascii=False).encode('utf-8')
        finally:
            for p in reversed(patches):
                p.stop()
            server.shutdown()
            server.server_close()
            real_install(orig_runtime)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pf-all-') as td:
        run_subprocess_cases(Path(td)/'sub')
        run_http_cases()
        run_direct_catalog_post_case()
    print('PASS')
