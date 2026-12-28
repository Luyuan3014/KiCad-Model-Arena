"""V2-06 local dual-KiCad race regression with simulated contestants (no real model calls)."""
import json, re, shutil, subprocess, sys, tempfile, threading, time
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent

# Simulated contestant entry: consume prompt, emit one MCP event and completion usage, or fault/sleep for stop.
if sys.argv[1:2] == ['fixture']:
    sys.stdin.buffer.read()
    print(json.dumps({'type': 'item.started', 'item': {'type': 'mcp_tool_call', 'tool': 'pcb_list_footprints'}}), flush=True)
    case = sys.argv[2]
    if case == 'stop':
        time.sleep(30)
    if case == 'fault' and Path.cwd().name == 'B':
        sys.exit(1)
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 42, 'output_tokens': 5}}), flush=True)
    sys.exit(0)


def main():
    with tempfile.TemporaryDirectory(prefix='arena-v206-race-') as tmp:
        root = Path(tmp).resolve()
        for sub in ('src', 'web', 'task'):
            shutil.copytree(REPO/sub, root/sub, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        sys.path.insert(0, str(root/'src'))
        import arena  # Imported from the disposable copy so RUNS, task root and helpers all live under root.

        assert arena.ROOT.resolve() == root
        assert arena.RUNS.resolve() == (root/'Runs').resolve() and arena.RUNS.resolve() != (REPO/'Runs').resolve()
        assert arena.PRICING_FILE.resolve().is_relative_to(root)
        assert Path(arena.tasks.__file__).resolve().is_relative_to(root)
        assert arena.CLI and arena.KIPY and Path(arena.CLI).is_file() and Path(arena.KIPY).is_file()

        current = {'case': 'submit'}
        fixture_launches = []
        real_popen = subprocess.Popen
        allowed_exes = {Path(p).resolve() for p in (arena.CLI, arena.KIPY, sys.executable)}

        def fake_command(folder, model, effort, mode=arena.DEFAULT_MODE):
            return [sys.executable, '-B', str(Path(__file__).resolve()), 'fixture', current['case']]

        def guarded_popen(popen_args, *a, **kw):
            sargs = [str(x) for x in popen_args] if isinstance(popen_args, (list, tuple)) else [str(popen_args)]
            exe = Path(sargs[0]).resolve() if sargs else None
            assert exe in allowed_exes, f'Unexpected child process (real model forbidden): {sargs[:3]}'
            if exe == Path(sys.executable).resolve():
                assert str(Path(__file__).resolve()) in sargs and 'fixture' in sargs, f'Unexpected python child: {sargs}'
                fixture_launches.append(sargs[sargs.index('fixture') + 1])
            return real_popen(popen_args, *a, **kw)

        server = arena.ThreadingHTTPServer(('127.0.0.1', 0), arena.Handler)
        server.address = f'127.0.0.1:{server.server_port}'
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def request(method, path, body=None):
            conn = HTTPConnection(server.address, timeout=60)
            headers = {'Origin': 'http://'+server.address, 'X-Arena': '1'}
            raw = json.dumps(body).encode('utf-8') if body is not None else None
            if raw is not None:
                headers['Content-Type'] = 'application/json'
            conn.request(method, path, raw, headers)
            resp = conn.getresponse()
            data = resp.read()
            status = resp.status
            conn.close()
            assert status == 200, (method, path, status, data[:200])
            return json.loads(data) if data and path in ('/state', '/history') else data

        try:
            with patch.object(arena, 'command', fake_command), patch('subprocess.Popen', side_effect=guarded_popen):
                expected = {
                    'submit': (['已交卷', '已交卷'], None),
                    'stop': (['已停止', '已停止'], 'incomplete'),
                    'fault': (['已交卷', '调用异常'], 'incomplete'),
                }
                for idx, case in enumerate(('submit', 'stop', 'fault'), start=1):
                    current['case'] = case
                    pair = [{'model': s['model'], 'effort': s['effort']} for s in arena.fresh()]
                    request('POST', '/start', {'task_id': 'led-chaser', 'mode': 'standard', 'lanes': pair})
                    folder = arena.run_dir
                    assert folder is not None and folder.parent.resolve() == (root/'Runs').resolve()
                    assert folder.resolve().is_relative_to((root/'Runs').resolve()) and (folder/'task.json').is_file()

                    deadline = time.monotonic() + 180
                    while arena.busy:
                        if case == 'stop' and all(s.get('calls') for s in arena.lanes) and not arena.stop.is_set():
                            request('POST', '/stop', {})
                        if time.monotonic() > deadline:
                            raise TimeoutError(f'{case} did not finish within 180s')
                        time.sleep(0.15)

                    result = json.loads((folder/'results.json').read_text('utf-8'))
                    assert len(result) == 2
                    states = [s['status'] for s in result]
                    audits = [s['audit_status'] for s in result]
                    want_states, want_reason = expected[case]
                    assert states == want_states, (case, states, audits)
                    assert all(s['calls'] == 1 and s['preflight']['ok'] is True for s in result), (case, result)

                    outcome = arena.round_review(folder.name)['outcome']
                    if case == 'submit':
                        assert audits == ['complete', 'complete'], audits
                        assert outcome['reason'] in ('both_failed', 'mirror'), outcome
                    else:
                        assert outcome['reason'] == want_reason, outcome
                    assert outcome['counted'] is False and outcome['winner'] is None, outcome
                    assert (folder/'自动评审.md').is_file()
                    assert arena.latest()[0] == folder  # Restart recovery finds the saved round from temp Runs.

                    st = request('GET', '/state')
                    assert st['run'] == folder.name and st['busy'] is False
                    assert st['outcome']['counted'] is False and st['outcome']['reason'] == outcome['reason']

                    hist = request('GET', '/history')
                    hround = next(r for r in hist['rounds'] if r['run'] == folder.name)
                    assert hround['counted'] is False and hround['winner'] is None and hround['reason'] == outcome['reason']
                    assert hist['totals']['rounds'] == idx, hist['totals']
                    assert hist['stats'] and all(
                        s['wins'] == 0 and s['draws'] == 0 and s['losses'] == 0 and s['games'] == 0 for s in hist['stats']), hist['stats']

                    children = list((root/'Runs').iterdir())
                    assert len(children) == idx and all(re.fullmatch(arena.RUN_ID, p.name) and p.is_dir() for p in children), children
                    assert fixture_launches.count(case) == 2, fixture_launches
                    print(f'{case}: status={states} audit={audits} outcome={outcome["reason"]}/counted={outcome["counted"]} (temp Runs)', flush=True)
        finally:
            arena.stop.set()
            arena.round_abort.set()
            arena.series_abort.set()
            deadline = time.monotonic() + 20
            while arena.busy and time.monotonic() < deadline:
                time.sleep(0.2)
            server.shutdown()
            server.server_close()

    print('PASS')


if __name__ == '__main__':
    main()
