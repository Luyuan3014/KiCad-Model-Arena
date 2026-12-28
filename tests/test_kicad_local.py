"""Local KiCad/MCP integration. No model calls or existing Runs writes."""
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena
import tasks


def probe(root, mode):
    folder, review = root/mode, root/(mode+'-review')
    review.mkdir()
    task = tasks.get_task('repair-led')
    shutil.copytree(task['starter_dir'], folder)
    initial = {f.name:f.read_bytes() for f in folder.iterdir()}
    cmd = [arena.KIPY, ROOT/'src/preflight.py', folder, task['project'], mode]
    run = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=60)
    assert run.returncode == 0, run.stderr[-1600:]
    report = json.loads((review/'preflight.json').read_bytes())
    assert report['ok'] and report['mode'] == mode and not report['missing'], report
    assert {f.name:f.read_bytes() for f in folder.iterdir()} == initial
    print(report)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda mode: probe(root, mode), ['standard','full','legacy','engineer']))
    folder, review = root/'standard', root/'standard-review'
    judge = tasks.get_task('led-indicator')['judge']
    initial = judge.netlist(arena.CLI, folder, review)
    assert not initial['wiring'] and not initial['bom'] and initial['parts'] == 3
    sch = folder/'Indicator.kicad_sch'
    sch.write_text(sch.read_text(encoding='utf-8').replace('"10k"', '"1k"').replace(
        '(at 127 76.2 0)', '(at 127 76.2 180)', 1), encoding='utf-8')
    fixed = judge.netlist(arena.CLI, folder, review)
    assert fixed['wiring'] and fixed['bom'], fixed
    state = {'mode':'engineer'}
    open_judge = tasks.get_task('open-led')['judge']
    open_judge.audit(arena.CLI, folder, review, state)
    assert not state['passed'] and state['wiring'] and state['bom']  # still no PCB
    if arena.CLI.with_name('ngspice.dll').is_file():
        assert [round(v, 3) for v in state['simulation']['currents_mA']] == [2.525, 3.485]
        assert state['simulation']['status'] == 'pass'
    print(state['simulation']['note'])
print('PASS')
