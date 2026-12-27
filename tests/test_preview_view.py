"""Offline preview coordinate transform, crop background and sidecar exposure tests."""
import hashlib, json, math, sys, tempfile, uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge
from PIL import Image, ImageChops


def test_pure_transform():
    crop = judge.fitz.Rect(100, 200, 500, 500)
    scale = 2.0
    m = judge.preview_view('pcb', crop, scale, 200, 400, 800, 600, (120, 110, 150, 130))
    k = judge.PT_PER_MM * scale
    assert judge.VIEW_VERSION == 2 and m['v'] == 2
    assert abs(m['k'] - k) < 1e-5 and m['ox'] == -200 and m['oy'] == -400
    fx, fy, fw, fh = m['focus']
    assert 0 <= fx and 0 <= fy and fx + fw <= m['w'] and fy + fh <= m['h']
    # Focus must center near board center rather than full image center.
    bx = (120 + 150) / 2 * m['k'] + m['ox']
    assert abs((fx + fw / 2) - bx) < 1
    s = judge.preview_view('sch', crop, scale, 200, 400, 800, 600, None)
    assert s['focus'] == [0, 0, 800, 600] and s['board'] is None


def test_page_bg_ignores_single_stray_corner():
    img = Image.new('RGB', (200, 200), (244, 244, 239))
    for y in range(0, 60):
        for x in range(0, 4):
            img.putpixel((x, y), (200, 40, 40))
    assert judge._page_bg(img) == (244, 244, 239)


def test_sidecar_loading_and_state_lane():
    meta = judge.preview_view('pcb', judge.fitz.Rect(0, 0, 400, 300), 2.0, 0, 0, 800, 600, (100, 80, 160, 118))
    with tempfile.TemporaryDirectory() as td:
        rev = Path(td)
        assert arena._load_preview_views(rev) == {}
        s = arena.fresh()[0]
        lane0 = arena.state_lane(s, {'currency': '¥', 'models': {}}, rev)
        assert 'previews' not in lane0 and 'previews' not in s
        assert lane0['drc_report'] == {'available': False, 'sig': None}
        assert lane0['drc_binding'] == {'available': False, 'sig': None}
        Image.new('RGB', (800, 600), (244, 244, 239)).save(rev/'pcb.png')
        png = (rev/'pcb.png').read_bytes()
        meta.update(png_sha256=hashlib.sha256(png).hexdigest(), png_bytes=len(png))
        (rev/'pcb.view.json').write_text(json.dumps(meta), encoding='utf-8')
        views = arena._load_preview_views(rev)
        assert 'pcb' in views and views['pcb']['w'] == 800 and views['pcb']['png_sha256'] == meta['png_sha256']
        lane1 = arena.state_lane(s, {'currency': '¥', 'models': {}}, rev)
        assert lane1['previews']['pcb']['focus'] == meta['focus']
        assert lane1['previews']['pcb']['png_sha256'] == meta['png_sha256']
        (rev/'drc.json').write_text('{}', encoding='utf-8')
        report_state = arena.state_lane(s, {'currency': '¥', 'models': {}}, rev)['drc_report']
        assert report_state['available'] is True and isinstance(report_state['sig'], str) and report_state['sig']
        (rev/'drc.binding.json').write_text('{"ok":true}', encoding='utf-8')
        binding_state = arena.state_lane(s, {'currency': '¥', 'models': {}}, rev)
        assert binding_state['drc_binding']['available'] is True and isinstance(binding_state['drc_binding']['sig'], str)
        assert binding_state['drc_report']['sig'] == report_state['sig']
        # Old v1 sidecars are readable evidence but are not a verified transform.
        (rev/'pcb.view.json').write_text(json.dumps(dict(meta, v=1)), encoding='utf-8')
        assert arena._load_preview_views(rev) == {}
        # Sidecar must match the exact published PNG bytes and dimensions.
        (rev/'pcb.view.json').write_text(json.dumps(meta), encoding='utf-8')
        Image.new('RGB', (800, 600), (10, 20, 30)).save(rev/'pcb.png')
        assert arena._load_preview_views(rev) == {}
        png2 = (rev/'pcb.png').read_bytes()
        (rev/'pcb.view.json').write_text(json.dumps(dict(meta, png_sha256=hashlib.sha256(png2).hexdigest(), png_bytes=len(png2), w=801)), encoding='utf-8')
        assert arena._load_preview_views(rev) == {}
        (rev/'pcb.view.json').write_text(json.dumps(dict(meta, png_sha256=hashlib.sha256(png2).hexdigest(), png_bytes=len(png2))), encoding='utf-8')
        assert 'pcb' in arena._load_preview_views(rev)
        (rev/'pcb.view.json').write_text(json.dumps(dict(meta, k=float('nan'))), encoding='utf-8')
        assert arena._load_preview_views(rev) == {}
        (rev/'sch.view.json').write_text(json.dumps(dict(meta, v=99)), encoding='utf-8')
        assert arena._load_preview_views(rev) == {}


def _cross_centroid(img, px, py, bg, half=14):
    x0, y0 = max(0, int(round(px))-half), max(0, int(round(py))-half)
    x1, y1 = min(img.width, int(round(px))+half+1), min(img.height, int(round(py))+half+1)
    patch = img.crop((x0, y0, x1, y1))
    mask = ImageChops.difference(patch, Image.new('RGB', patch.size, bg)).convert('L').point(lambda v: 255 if v > 14 else 0)
    xs, ys = [], []
    for yy in range(mask.height):
        for xx in range(mask.width):
            if mask.getpixel((xx, yy)):
                xs.append(x0 + xx); ys.append(y0 + yy)
    assert len(xs) >= 8, f'cross marker not visible near {(px, py)}'
    return sum(xs)/len(xs), sum(ys)/len(ys)


def test_real_kicad_calibration():
    cli = arena.CLI
    if not cli or not Path(cli).is_file():
        print('SKIP real kicad-cli calibration (CLI not found)')
        return
    pts = [(20, 20), (270, 20), (20, 180), (270, 180), (145, 105)]
    max_err = 0.0
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        rev = t/'review'
        rev.mkdir()
        for kind, ext in (('pcb', 'kicad_pcb'), ('sch', 'kicad_sch')):
            src = (ROOT/'task'/'Starter'/f'Chase.{ext}').read_text(encoding='utf-8').rstrip()
            body = src[:-1]
            for x, y in pts:
                for dx1, dy1, dx2, dy2 in ((-4, 0, 4, 0), (0, -4, 0, 4)):
                    u = str(uuid.uuid4())
                    if kind == 'pcb':
                        body += f'\n  (gr_line (start {x+dx1} {y+dy1}) (end {x+dx2} {y+dy2}) (stroke (width 0.2) (type solid)) (layer "Edge.Cuts") (uuid "{u}"))'
                    else:
                        body += f'\n  (polyline (pts (xy {x+dx1} {y+dy1}) (xy {x+dx2} {y+dy2})) (stroke (width 0.2) (type solid)) (uuid "{u}"))'
            body += '\n)\n'
            (t/f'Chase.{ext}').write_text(body, encoding='utf-8')
            assert judge.preview(cli, t, rev, kind, project='Chase') is True
            meta = json.loads((rev/f'{kind}.view.json').read_text('utf-8'))
            raw = (rev/f'{kind}.png').read_bytes()
            assert meta['v'] == 2 and meta['png_sha256'] == hashlib.sha256(raw).hexdigest() and meta['png_bytes'] == len(raw)
            if kind == 'pcb':
                assert meta['board_sha256'] == hashlib.sha256((t/'Chase.kicad_pcb').read_bytes()).hexdigest()
            assert arena._load_preview_views(rev)[kind]['png_sha256'] == meta['png_sha256']
            img = Image.open(rev/f'{kind}.png').convert('RGB')
            assert (img.width, img.height) == (meta['w'], meta['h'])
            bg = judge._page_bg(img)
            for x, y in pts:
                px, py = x*meta['k'] + meta['ox'], y*meta['k'] + meta['oy']
                cx, cy = _cross_centroid(img, px, py, bg)
                err = max(abs(px - cx), abs(py - cy))
                max_err = max(max_err, err)
                assert err <= 3.0, f'{kind} mm {(x, y)} pixel error {err:.2f}px (pred {(px, py)}, actual {(cx, cy)})'
    print(f'real KiCad calibration max pixel error: {max_err:.3f}px (limit 3px)')


def test_preview_rejects_board_change_during_export():
    cli = arena.CLI
    if not cli or not Path(cli).is_file():
        print('SKIP real kicad-cli board-stability check (CLI not found)')
        return
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); rev = t/'review'; rev.mkdir()
        body = (ROOT/'task'/'Starter'/'Chase.kicad_pcb').read_text(encoding='utf-8').rstrip()[:-1]
        body += '\n  (gr_line (start 20 20) (end 30 20) (stroke (width 0.2) (type solid)) (layer "Edge.Cuts") (uuid "00000000-0000-0000-0000-000000000001"))\n)\n'
        (t/'Chase.kicad_pcb').write_text(body, encoding='utf-8')
        original_run = judge.run
        def mutate_after_export(run_cli, folder, out, *args):
            original_run(run_cli, folder, out, *args)
            if args and args[0] == 'pcb':
                board = Path(folder)/'Chase.kicad_pcb'
                board.write_bytes(board.read_bytes() + b'\n')
        with patch.object(judge, 'run', side_effect=mutate_after_export):
            assert judge.preview(cli, t, rev, 'pcb', project='Chase') is False
        assert not (rev/'pcb.png').exists() and not (rev/'pcb.view.json').exists()


if __name__ == '__main__':
    test_pure_transform()
    test_page_bg_ignores_single_stray_corner()
    test_sidecar_loading_and_state_lane()
    test_real_kicad_calibration()
    test_preview_rejects_board_change_during_export()
    print('PASS')
