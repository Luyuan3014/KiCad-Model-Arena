"""Local task registry, definition validation and public metadata."""
import json, re, sys
from pathlib import Path
import judge_v2

ROOT = Path(__file__).resolve().parent.parent
TASK_ROOT = ROOT/'task'
DEFAULT_TASK_ID = 'led-chaser'
ID_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
LEVEL_RE = re.compile(r'L[1-9]\d*')
PROJECT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
JUDGES = dict(judge_v2.JUDGES)
PUBLIC_FIELDS = ('id','title','summary','difficulty','level','limit','parts','nets','version','task_version','score_version','project')
TRIO_EXTS = ('pro','sch','pcb')

# Paths are relative to TASK_ROOT; judge names a key in JUDGES, never a script or command.
DEFINITIONS = (
    dict(id='led-chaser', difficulty='中等', level='L3', limit=45*60, parts=20, nets=17,
         version=1, score_version=judge_v2.SCORE_VERSION, project='Chase', judge='led_chaser_v2',
         meta='task.json', brief='brief.txt', starter='Starter'),
    dict(id='led-indicator', difficulty='入门', level='L1', limit=900, parts=3, nets=3,
         version=1, score_version=judge_v2.SCORE_VERSION, project='Indicator', judge='led_indicator_v2',
         meta='led-indicator/task.json', brief='led-indicator/brief.txt', starter='led-indicator/Starter'),
    dict(id='timer-led', difficulty='简单', level='L2', limit=1500, parts=9, nets=7,
         version=1, score_version=judge_v2.SCORE_VERSION, project='Timer', judge='timer_led_v2',
         meta='timer-led/task.json', brief='timer-led/brief.txt', starter='timer-led/Starter'),
    dict(id='repair-led', difficulty='简单', level='L2', limit=900, parts=3, nets=3,
         version=1, score_version=judge_v2.SCORE_VERSION, project='Indicator', judge='repair_led_v2',
         meta='repair-led/task.json', brief='repair-led/brief.txt', starter='repair-led/Starter'),
    dict(id='open-led', difficulty='简单', level='L2', limit=1200, parts=3, nets=3,
         version=1, score_version=judge_v2.SCORE_VERSION, project='Indicator', judge='open_led_v2',
         meta='open-led/task.json', brief='open-led/brief.txt', starter='led-indicator/Starter'),
    dict(id='usb-c-sink', difficulty='困难', level='L4', limit=4500, parts=11, nets=9,
         version=1, score_version=judge_v2.SCORE_VERSION, project='UsbSink', judge='usb_c_sink_v2',
         meta='usb-c-sink/task.json', brief='usb-c-sink/brief.txt', starter='usb-c-sink/Starter'),
    dict(id='relay-driver', difficulty='困难', level='L4', limit=4500, parts=11, nets=9,
         version=1, score_version=judge_v2.SCORE_VERSION, project='RelayDriver', judge='relay_driver_v2',
         meta='relay-driver/task.json', brief='relay-driver/brief.txt', starter='relay-driver/Starter'),
)


def _pos_int(v):
    return type(v) is int and v > 0


def _text(v, label):
    if not isinstance(v, str) or not v.strip() or any(ord(c) < 32 for c in v):
        raise ValueError(f'{label} 必须为非空可见文本')
    return v


def _inside(base, rel):
    if not isinstance(rel, str) or not rel.strip() or '\\' in rel or ':' in rel or rel.startswith('/'):
        raise ValueError(f'非法相对路径: {rel!r}')
    p = Path(rel)
    if p.is_absolute() or '..' in p.parts:
        raise ValueError(f'路径越界: {rel!r}')
    target = (base / p).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f'路径超出赛题根目录: {rel!r}')
    return target


def validate_task(defn, task_root=None):
    if not isinstance(defn, dict):
        raise ValueError('赛题定义须为对象')
    tid = defn.get('id')
    if not isinstance(tid, str) or not ID_RE.fullmatch(tid):
        raise ValueError(f'非法赛题 ID: {tid!r}')
    project = defn.get('project')
    if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
        raise ValueError(f'非法工程名: {project!r}')
    level = defn.get('level')
    if not isinstance(level, str) or not LEVEL_RE.fullmatch(level):
        raise ValueError(f'非法难度等级: {level!r}')
    difficulty = _text(defn.get('difficulty'), '难度')
    for key in ('limit', 'parts', 'nets', 'version'):
        if not _pos_int(defn.get(key)):
            raise ValueError(f'{key} 须为正整数')
    if type(defn.get('score_version')) is not int or defn['score_version'] != judge_v2.SCORE_VERSION:
        raise ValueError(f'仅支持 score_version={judge_v2.SCORE_VERSION}')
    judge_key = defn.get('judge')
    if not isinstance(judge_key, str) or judge_key not in JUDGES:
        raise ValueError(f'未注册的裁判标识: {judge_key!r}')
    judge_obj = JUDGES[judge_key]
    if (getattr(judge_obj, 'task_id', None) != tid or getattr(judge_obj, 'task_version', None) != defn['version']
            or getattr(judge_obj, 'score_version', None) != judge_v2.SCORE_VERSION):
        raise ValueError(f'裁判 {judge_key!r} 与赛题 {tid!r} 不匹配')

    base = Path(TASK_ROOT if task_root is None else task_root).resolve()
    if not base.is_dir():
        raise ValueError(f'赛题根目录不存在: {base}')
    meta_file = _inside(base, defn.get('meta'))
    brief_file = _inside(base, defn.get('brief'))
    starter_dir = _inside(base, defn.get('starter'))
    if not meta_file.is_file():
        raise ValueError('缺少 task.json')
    meta = json.loads(meta_file.read_text('utf-8'))
    if not isinstance(meta, dict) or not isinstance(meta.get('title'), str) or not meta['title'].strip() \
            or not isinstance(meta.get('summary'), str):
        raise ValueError('task.json 缺少有效 title/summary')
    if not brief_file.is_file() or not brief_file.read_text('utf-8').strip():
        raise ValueError('题面 brief 缺失或为空')
    if not starter_dir.is_dir():
        raise ValueError('缺少初始工程目录 Starter')
    for ext in TRIO_EXTS:
        f = starter_dir/f'{project}.kicad_{ext}'
        if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(base) or f.stat().st_size == 0:
            raise ValueError(f'初始工程三件套缺失或无效: {f.name}')

    return dict(id=tid, title=meta['title'], summary=meta['summary'], difficulty=difficulty, level=level,
                limit=defn['limit'], parts=defn['parts'], nets=defn['nets'], version=defn['version'],
                task_version=defn['version'],
                score_version=defn['score_version'], project=project, judge=JUDGES[judge_key], judge_key=judge_key,
                source=dict(defn),
                root=base, brief_path=brief_file, starter_dir=starter_dir)


def revalidate(task):
    return validate_task(task['source'], task['root'])


def load_registry(task_root=None, definitions=None):
    defs = DEFINITIONS if definitions is None else definitions
    reg = {}
    for d in defs:
        label = d.get('id') if isinstance(d, dict) else repr(d)
        try:
            t = validate_task(d, task_root)
        except (ValueError, OSError) as e:
            print(f'跳过无效赛题定义 {label}: {e}', file=sys.stderr)
            continue
        if t['id'] in reg:
            print(f'跳过重复赛题 ID: {t["id"]}', file=sys.stderr)
            continue
        reg[t['id']] = t
    return reg


def get_task(task_id, registry=None):
    if not isinstance(task_id, str) or not ID_RE.fullmatch(task_id):
        return None
    return (REGISTRY if registry is None else registry).get(task_id)


def public_task(task):
    return {k: task[k] for k in PUBLIC_FIELDS}


def read_brief(task):
    if not task:
        return None
    root = Path(task['root']).resolve()
    brief = Path(task['brief_path']).resolve()
    if not brief.is_relative_to(root) or not brief.is_file():
        return None
    try:
        return brief.read_bytes()
    except OSError:
        return None


REGISTRY = load_registry()
