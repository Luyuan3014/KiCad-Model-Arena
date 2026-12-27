"""Offline preview coordinate transform, crop background and sidecar exposure tests."""
import json, math, sys, tempfile, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge
from PIL import Image, ImageChops


def test_pure_transform():
    crop = judge.fitz.Rect(100, 200, 500, 500)
    scale = 2.0
    m = judge.preview_view('pcb', crop, scale, 200, 400, 800, 600, (120, 110, 150, 130))
    k = judge.PT_PER_MM * scale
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
        (rev/'pcb.view.json').write_text(json.dumps(meta), encoding='utf-8')
        views = arena._load_preview_views(rev)
        assert 'pcb' in views and views['pcb']['w'] == 800
        lane1 = arena.state_lane(s, {'currency': '¥', 'models': {}}, rev)
        assert lane1['previews']['pcb']['focus'] == meta['focus']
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


if __name__ == '__main__':
    test_pure_transform()
    test_page_bg_ignores_single_stray_corner()
    test_sidecar_loading_and_state_lane()
    test_real_kicad_calibration()
    print('PASS')
