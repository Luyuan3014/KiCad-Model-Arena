import os, sys, json, tomllib, subprocess, time, threading, shutil, re, math, statistics, hashlib, copy, importlib.machinery, uuid
from html import escape
from fractions import Fraction
from string import Template
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT/'src'
MCP = 'kicad-mcp-pro'
DEFAULTS = ['global:kimi-k3.2-flash','global:deepseek-v4.1-flash']
NAMES = dict(zip(DEFAULTS, ['Kimi K3.2 Flash','DeepSeek V4.1 Flash · 1214']))

def _codex_dir():
    custom=os.environ.get('CODEX_HOME')
    return Path(custom) if custom else Path.home()/'.codex'

def _is_file(p):
    if not p:return False
    try:return Path(p).is_file()
    except (OSError,ValueError,TypeError):return False

def _valid_token(s):
    return isinstance(s,str) and bool(s) and s==s.strip() and not any(c.isspace() or ord(c)<32 for c in s)

def _conf_cli(conf):
    if not isinstance(conf,dict):return None
    servers=conf.get('mcp_servers')
    srv=servers.get(MCP) if isinstance(servers,dict) else None
    env=srv.get('env') if isinstance(srv,dict) else None
    raw=env.get('KICAD_MCP_KICAD_CLI') if isinstance(env,dict) else None
    if not isinstance(raw,str) or not raw.strip():return None
    try:return Path(raw)
    except (OSError,ValueError):return None

def _find_codex():
    appdata=os.environ.get('APPDATA')
    if not appdata:return None
    try:return next((Path(appdata)/'npm/node_modules/@openai/codex').rglob('codex.exe'),None)
    except OSError:return None

def _default_kipy():
    appdata=os.environ.get('APPDATA')
    return Path(appdata)/'uv/tools/kicad-mcp-pro/Scripts/python.exe' if appdata else None

def model_options(models):
    options={}
    for slug,m in (models.items() if isinstance(models,dict) else ()):
        if not _valid_token(slug) or not isinstance(m,dict):continue
        if m.get('visibility','list')!='list' or not m.get('supported_in_api',True):continue
        # The local proxy also lists image and video generators as text models.
        if re.search(r'(^|[/:-])(image|seedream|seedance)(-|$)',slug,re.I):continue
        levels=m.get('supported_reasoning_levels')
        efforts=[item['effort'] for item in levels if isinstance(item,dict) and _valid_token(item.get('effort'))] if isinstance(levels,list) else []
        efforts=list(dict.fromkeys(efforts))
        if not efforts:continue
        default=m.get('default_reasoning_level')
        options[slug]=dict(name=NAMES.get(slug) or m.get('display_name') or slug,
                           efforts=efforts,default=default if default in efforts else efforts[0])
    return options

def _read_disk_runtime():
    conf={};conf_error=None
    try:
        parsed=tomllib.loads((_codex_dir()/'config.toml').read_text('utf-8-sig'))
        if isinstance(parsed,dict):conf=parsed
        else:conf_error='config.toml 顶层格式无效'
    except FileNotFoundError:
        conf_error='未找到 config.toml，请先完成 Codex 配置'
    except (OSError,ValueError):
        conf_error='config.toml 读取失败或 TOML 语法损坏'
    cli=_conf_cli(conf)
    codex=_find_codex()
    catalog={};models={};options={};catalog_error=None
    rel=conf.get('model_catalog_json') if isinstance(conf,dict) else None
    if not isinstance(rel,str) or not rel.strip():
        catalog_error='未在 config.toml 中配置 model_catalog_json'
    else:
        try:
            p=Path(rel)
            cpath=p if p.is_absolute() else _codex_dir()/p
            raw=json.loads(cpath.read_text('utf-8-sig'))
            if not isinstance(raw,dict) or not isinstance(raw.get('models'),list):
                catalog_error='模型目录缺少有效的 models 数组'
            else:
                catalog={k:v for k,v in raw.items() if k!='models'}
                models={m['slug']:m for m in raw['models'] if isinstance(m,dict) and _valid_token(m.get('slug'))}
                options=model_options(models)
        except FileNotFoundError:
            catalog_error='model_catalog_json 指向的模型目录文件不存在'
        except (OSError,ValueError,TypeError):
            catalog_error='模型目录文件无法读取或 JSON 格式损坏'
    return dict(conf=conf,cli=cli,codex=codex,catalog=catalog,models=models,options=options,
                conf_error=conf_error,catalog_error=catalog_error)

CONF={};CATALOG={};MODELS={};OPTIONS={}
CLI=None;CODEX=None

def _install_runtime(env):
    global CONF,CATALOG,MODELS,OPTIONS,CLI,CODEX
    new_models=copy.deepcopy(env['models']) if isinstance(env['models'],dict) else {}
    new_options=copy.deepcopy(env['options']) if isinstance(env['options'],dict) else {}
    for m in new_options:new_models.setdefault(m,{'slug':m})
    CONF=copy.deepcopy(env['conf']) if isinstance(env['conf'],dict) else {}
    CATALOG=copy.deepcopy(env['catalog']) if isinstance(env['catalog'],dict) else {}
    MODELS=new_models
    OPTIONS=new_options
    CLI=env['cli'];CODEX=env['codex']

_install_runtime(_read_disk_runtime())

from arena_tools import TOOLS, mcp_environment
REPEAT_ROUNDS=(1,3,5)
PREFLIGHT_TIMEOUT=60

_DEP_CACHE=None
_DEP_CACHE_KEY=None
_DEP_CACHE_AT=0.0
def dependency_status():
    global _DEP_CACHE,_DEP_CACHE_KEY,_DEP_CACHE_AT
    conf=CONF if isinstance(CONF,dict) else {}
    servers=conf.get('mcp_servers') if isinstance(conf.get('mcp_servers'),dict) else {}
    srv=servers.get(MCP) if isinstance(servers.get(MCP),dict) else {}
    env=srv.get('env') if isinstance(srv.get('env'),dict) else {}
    key=(str(CLI) if CLI else '',tuple(sorted((k,v) for k,v in env.items() if isinstance(k,str) and isinstance(v,str))))
    now=time.monotonic()
    if _DEP_CACHE is not None and _DEP_CACHE_KEY==key and now-_DEP_CACHE_AT<30:return _DEP_CACHE
    fr_jar,fr_java,fr_cli=env.get('KICAD_MCP_FREEROUTING_JAR'),env.get('KICAD_MCP_JAVA_EXECUTABLE'),env.get('KICAD_MCP_FREEROUTING_CLI')
    jar_ok=_is_file(fr_jar)
    java_ok=_is_file(fr_java) if fr_java else bool(shutil.which('java'))
    cli_ok=_is_file(fr_cli)
    fr_ok=bool((jar_ok and java_ok) or cli_ok)
    ng_env=env.get('KICAD_MCP_NGSPICE_CLI')
    ng_cands=[ng_env,shutil.which('ngspice'),str(Path(CLI).parent/'ngspice.exe') if CLI else None,
              r'C:\Program Files\KiCad\11.0\bin\ngspice.exe',r'C:\Program Files\KiCad\10.0\bin\ngspice.exe',
              r'C:\Program Files\KiCad\9.0\bin\ngspice.exe']
    ng_ok=any(_is_file(p) for p in ng_cands)
    _DEP_CACHE={
        'freerouting':{'available':fr_ok,'label':'FreeRouting 自动布线',
            'detail':('本地 JAR 与 Java 已就绪（可设 use_docker=false）' if jar_ok and java_ok else
                      'FreeRouting 可执行文件已配置' if cli_ok else '未检测到 FreeRouting JAR/Java，自动布线工具不可用')},
        'ngspice':{'available':ng_ok,'label':'ngspice 电路仿真',
            'detail':'ngspice 可执行文件可用' if ng_ok else '未检测到 ngspice CLI：仅仿真配置与网表导出可用（open-led 裁判另有 DLL 双工况验算）'},
    }
    _DEP_CACHE_KEY=key
    _DEP_CACHE_AT=now
    return _DEP_CACHE

def lane_catalog_entry(model,models=None):
    mdl=MODELS if models is None else models
    entry=dict(mdl[model],supports_search_tool=False)
    policy=entry.get('truncation_policy')
    # Detailed routing and DRC results often exceed the catalog's 10 KB default.
    if (isinstance(policy,dict) and policy.get('mode')=='bytes'
            and type(policy.get('limit')) is int and 0<policy['limit']<32768
            and type(entry.get('context_window')) is int and entry['context_window']>=128000):
        entry['truncation_policy']=dict(policy,limit=32768)
    return entry

def command(folder,model,effort):
    tools=list(TOOLS)
    args=[CODEX,'exec','--json','--ephemeral','--skip-git-repo-check','--no-read-memories','--no-subagents',
          '--web-search','disabled','-m',model,'--effort',effort,'-s','read-only','--color','never']
    for feat in ['plugins','apps','mcp_connection_sharing','mcp_lazy_stdio_startup','shell_tool']:
        args += ['--disable',feat]
    for other in (CONF.get('mcp_servers',{}) if isinstance(CONF,dict) and isinstance(CONF.get('mcp_servers'),dict) else {}):
        if other!=MCP: args+=['-c',f'mcp_servers.{other}.enabled=false']
    prefix=f'mcp_servers.{MCP}.'
    args+=['-c',prefix+'enabled_tools='+json.dumps(tools)]
    for tool in tools:
        args+=['-c',prefix+'tools.'+tool+'.approval_mode="approve"']
    env=mcp_environment(folder)
    for key,value in env.items():
        args+=['-c',prefix+'env.'+key+'='+json.dumps(value,ensure_ascii=False)]
    catalog=dict(CATALOG,models=[lane_catalog_entry(model)])
    target=folder.parent/(folder.name+'.catalog.json')
    target.write_text(json.dumps(catalog),encoding='utf8')
    args+=['-c','model_catalog_json='+json.dumps(str(target),ensure_ascii=False)]
    return args+['-c',prefix+'required=true','-c',prefix+'cwd='+json.dumps(str(folder),ensure_ascii=False)]


import webbrowser, psutil, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from judge import VIEW_VERSION, parse_drc_report
from datetime import datetime
from urllib.parse import urlsplit, unquote, parse_qs, urlencode
import judge_v2
import tasks

GROUP_MAX=judge_v2.GROUP_MAX
SCORE_VERSION=judge_v2.SCORE_VERSION
DEFAULT_TASK=tasks.get_task(tasks.DEFAULT_TASK_ID)
DEFAULT_LIMIT=DEFAULT_TASK['limit'] if DEFAULT_TASK else 2700
HIDE=subprocess.CREATE_NO_WINDOW
KIPY=_default_kipy()
RUNS=ROOT/'Runs'
PRICING_FILE=ROOT/'pricing.json'
lock=threading.Lock()
publish_lock=threading.RLock()
stop=threading.Event()
round_abort=threading.Event()
series_abort=threading.Event()
USAGE_KEYS=('input_tokens','cached_input_tokens','cache_write_input_tokens','output_tokens','reasoning_output_tokens')
TOOL_FAIL_CATEGORIES=('timeout','permission','unknown_tool','connection','dependency','invalid_args','other')

def _tool_result_text(res,depth=0):
    if res is None or depth>4:return ''
    if isinstance(res,str):return res[:2000]
    if isinstance(res,list):
        parts=[]
        for x in res[:8]:
            t=_tool_result_text(x,depth+1)
            if t:parts.append(t)
        return '\n'.join(parts)[:4000]
    if isinstance(res,dict):
        parts=[]
        for k in ('text','content'):
            if k in res:
                t=_tool_result_text(res[k],depth+1)
                if t:parts.append(t)
        return '\n'.join(parts)[:4000]
    return ''

def _tool_result_failed(i):
    if i.get('error') or i.get('status')=='failed':return True
    res=i.get('result')
    if isinstance(res,dict):
        if res.get('isError') is True or res.get('is_error') is True:return True
        sc=res.get('structuredContent') or res.get('structured_content')
        if isinstance(sc,dict) and (sc.get('isError') is True or sc.get('is_error') is True):return True
        if isinstance(res.get('error'),str) and res['error'].strip():return True
    return _tool_result_text(res).lstrip().lower().startswith(('failed','error'))

def _tool_error_kind(err,item):
    parts=[]
    if isinstance(err,str):parts.append(err)
    elif isinstance(err,dict):
        if isinstance(err.get('message'),str):parts.append(err['message'])
        if err.get('code') is not None:parts.append(str(err['code']))
    res=item.get('result')
    if isinstance(res,dict) and isinstance(res.get('error'),str):parts.append(res['error'])
    rt=_tool_result_text(res)
    if rt:parts.append(rt)
    text=' '.join(parts).lower()
    if re.search(r'timed?\s*out|timeout|超时',text):return 'timeout'
    if re.search(r'approval|denied|forbidden|not allowed|permission|unauthorized|审批|拒绝',text):return 'permission'
    if re.search(r'unknown tool|tool not found|method not found|no such tool|-32601',text):return 'unknown_tool'
    if re.search(r'ngspice|freerouting|docker|java\b|dependency|missing.*executable|not installed',text):return 'dependency'
    if re.search(r'socket|ipc|connection|econn|broken pipe|disconnected|api.server|连接',text):return 'connection'
    if re.search(r'schema|invalid|validation|required|argument|parameter|参数|无效',text):return 'invalid_args'
    return 'other'

_TRUNC_RE=re.compile(r'\[truncated\]|\(truncated\)|response limit omitted|output truncated|response truncated|'
                     r'evidence is incomplete or potentially truncated|truncated due to',re.I)
def _result_truncated(res,depth=0):
    if res is None or depth>6:return False
    if isinstance(res,str):
        sample=res if len(res)<=24000 else res[:20000]+res[-4000:]
        return bool(_TRUNC_RE.search(sample))
    if isinstance(res,list):return any(_result_truncated(x,depth+1) for x in res[:40])
    if isinstance(res,dict):
        for k in ('truncated','isTruncated','items_truncated','full_native_evidence_omitted'):
            if res.get(k) is True:return True
        for k in ('truncated_chars','omitted_items','omitted_observations','omitted'):
            if type(res.get(k)) is int and res[k]>0:return True
        for k in ('content','structuredContent','structured_content','data','_meta','meta','text'):
            if k in res and _result_truncated(res[k],depth+1):return True
    return False

def _int_stat(v):
    return v if type(v) is int and 0<=v<=10**7 else None

def clean_evidence_stats(s):
    raw=s.get('tool_failure_kinds') if isinstance(s,dict) else None
    kinds={k:v for k,v in (raw.items() if isinstance(raw,dict) else ()) if k in TOOL_FAIL_CATEGORIES and type(v) is int and 0<=v<=10**7}
    return dict(tool_failures=_int_stat(s.get('tool_failures') if isinstance(s,dict) else None),
                tool_failure_kinds=kinds,
                truncated_evidence=_int_stat(s.get('truncated_evidence') if isinstance(s,dict) else None))

def clean_preflight_info(v):
    if not isinstance(v,dict):return None
    out={'ok':v.get('ok') is True}
    st=v.get('stage')
    if isinstance(st,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',st):out['stage']=st
    raw=v.get('missing')
    if isinstance(raw,list):
        miss=[]
        for name in raw[:100]:
            if isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',name) and name not in miss:miss.append(name)
        out['missing']=miss
    if type(v.get('available')) is int and 0<=v['available']<=10000:out['available']=v['available']
    opt=v.get('optional')
    if isinstance(opt,dict):
        out['optional']={k:val for k,val in opt.items() if isinstance(k,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',k) and type(val) is bool}
    uo=v.get('unavailable_optional')
    if isinstance(uo,list):
        out['unavailable_optional']=[n for n in uo[:200] if isinstance(n,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',n)]
    return out

def fresh(choices=None,options=None,models=None):
    opts=OPTIONS if options is None else options
    mdl=MODELS if models is None else models
    placeholder=False
    if choices is None:
        available=list(opts)
        if not available:
            choices=[dict(model='',effort='') for _ in range(2)]
            placeholder=True
        else:
            choices=[]
            for i,model in enumerate(DEFAULTS):
                if model not in opts:model=available[i%len(available)]
                choices.append(dict(model=model,effort=opts[model]['default']))
    if not isinstance(choices,list) or len(choices)!=2:raise ValueError('请选择两位选手')
    result=[]
    for choice in choices:
        if not isinstance(choice,dict):raise ValueError('参赛设置无效')
        model,effort=choice.get('model'),choice.get('effort')
        if not (placeholder and model=='' and effort==''):
            if not _valid_token(model) or model not in opts:raise ValueError('请选择本机可用的模型')
            if not _valid_token(effort) or effort not in opts[model].get('efforts',[]):raise ValueError('所选模型不支持该思考强度')
        entry=lane_catalog_entry(model,models=mdl) if model in mdl else {}
        window=entry.get('context_window')
        result.append(dict(model=model,effort=effort,status='等待开赛',calls=0,events=[],seconds=0,sch=0,pcb=0,usage={},
                           truncation_policy=entry.get('truncation_policy'),context_window=window if _valid_tok_num(window) and window else None,
                           score=None,score_detail=[],audit_status='pending',tool_failures=0,tool_failure_kinds={},truncated_evidence=0))
    return result

def _command_ok(cmd):
    if not isinstance(cmd,str) or not cmd.strip():return False
    try:return _is_file(cmd) or bool(shutil.which(cmd))
    except (OSError,ValueError):return False

def _has_kipy(kipy):
    if not _is_file(kipy):return False
    try:
        venv=Path(kipy).parent.parent
        candidates=[venv/'Lib/site-packages']
        lib=venv/'lib'
        if lib.is_dir():candidates.extend(lib.glob('python*/site-packages'))
        for sp in candidates:
            if sp.is_dir() and importlib.machinery.PathFinder.find_spec('kipy',[str(sp)]) is not None:
                return True
    except Exception:pass
    return False

def _check_output_dir(runs):
    probe=None
    created=False
    try:
        target=Path(runs)
        if target.exists():
            if not target.is_dir():raise OSError('not a directory')
            probe_base=target
        else:
            if target.is_symlink():raise OSError('dangling symlink')
            probe_base=target.parent
            while not probe_base.exists():
                if probe_base.parent==probe_base:raise OSError('no writable ancestor')
                probe_base=probe_base.parent
            if not probe_base.is_dir():raise OSError('ancestor not a directory')
        probe=probe_base/('.arena-preflight-'+uuid.uuid4().hex)
        probe.mkdir()
        created=True
        f=probe/'arena-probe.txt'
        f.write_text('ok',encoding='utf-8')
        if f.read_text(encoding='utf-8')!='ok':raise OSError('probe verify failed')
        return 'ok','输出目录可创建临时目录并写入测试文件'
    except Exception:
        return 'error','输出目录不可写或无法创建临时测试文件，请检查目录权限与磁盘空间'
    finally:
        if created and probe is not None:
            try:shutil.rmtree(probe,ignore_errors=True)
            except Exception:pass

def _build_preflight(env,choices=None,task_id=None):
    items=[]
    def add(name,fn):
        try:status,message=fn()
        except Exception:status,message='error',name+'检查未完成，请检查本机配置后重新检查'
        items.append(dict(name=name,status=status,message=message))

    def check_conf():
        if env.get('conf_error') or not isinstance(env.get('conf'),dict) or not env['conf']:
            return 'error',env.get('conf_error') or 'config.toml 为空或格式无效，请检查 Codex 配置'
        return 'ok','config.toml 可读取且格式有效'
    add('Codex 配置',check_conf)

    add('Codex',lambda: ('ok','已找到 Codex CLI（codex.exe）') if _is_file(env.get('codex'))
        else ('error','未找到 Codex CLI（codex.exe），请安装 npm 版 @openai/codex 并检查 APPDATA'))

    def check_cli():
        if _is_file(env.get('cli')):return 'ok','kicad-cli 文件存在且路径有效'
        return 'error','KiCad CLI 未配置或文件不存在，请检查 KICAD_MCP_KICAD_CLI'
    add('KiCad CLI',check_cli)

    add('KiPy',lambda: ('ok','KiPy Python 环境与 kipy 包可用') if _has_kipy(KIPY)
        else ('error','KiPy 环境不可用：解释器或 kipy 包缺失，请检查 kicad-mcp-pro 的 uv 工具环境'))

    def check_mcp():
        conf=env.get('conf') if isinstance(env.get('conf'),dict) else {}
        servers=conf.get('mcp_servers') if isinstance(conf.get('mcp_servers'),dict) else {}
        srv=servers.get(MCP) if isinstance(servers.get(MCP),dict) else None
        if srv is None:return 'error',f'未在 config.toml 配置 mcp_servers.{MCP}'
        if srv.get('enabled',True) is False:return 'error',f'MCP {MCP} 已被禁用（enabled=false），请启用后重新检查'
        if not _command_ok(srv.get('command')):return 'error',f'MCP {MCP} 的 command 缺失或不可执行'
        args=srv.get('args',[])
        if not isinstance(args,list) or not all(isinstance(a,str) for a in args):return 'error',f'MCP {MCP} 的 args 格式无效'
        menv=srv.get('env')
        if not isinstance(menv,dict):return 'error',f'MCP {MCP} 缺少 env 环境变量表'
        cli_val=menv.get('KICAD_MCP_KICAD_CLI')
        if not isinstance(cli_val,str) or not cli_val.strip():return 'error',f'MCP {MCP} 未配置 KICAD_MCP_KICAD_CLI'
        return 'ok',f'MCP {MCP} stdio 配置完整，服务命令可解析'
    add('MCP 配置',check_mcp)

    def check_models():
        if env.get('catalog_error'):return 'error',env['catalog_error']
        opts=env.get('options') if isinstance(env.get('options'),dict) else {}
        if not opts:return 'error','本地模型目录中没有可选的参赛模型，或模型均无可用的思考档位'
        for k,v in opts.items():
            if not _valid_token(k) or not isinstance(v,dict) or not isinstance(v.get('efforts'),list) or not v['efforts'] or not all(_valid_token(e) for e in v['efforts']) or v.get('default') not in v['efforts']:
                return 'error','部分模型的思考档位配置无效'
        if choices is not None:
            if not isinstance(choices,list) or len(choices)!=2 or not all(isinstance(c,dict) for c in choices):
                return 'error','两侧参赛模型与思考强度格式无效'
            for side,c in zip('AB',choices):
                m,e=c.get('model'),c.get('effort')
                if not _valid_token(m) or m not in opts:return 'error',f'{side} 组所选模型不在当前可用模型目录中'
                if not _valid_token(e) or e not in opts[m]['efforts']:
                    safe_e=re.sub(r'[^A-Za-z0-9_.-]','?',str(e))[:40]
                    return 'error',f'{side} 组模型不支持所选思考强度/档位（{safe_e}）'
        return 'ok',f'{len(opts)} 个可用模型及思考档位有效'+('，两侧选择与档位匹配' if choices is not None else '')
    add('可用模型及档位',check_models)

    def check_task():
        tid=task_id if isinstance(task_id,str) and task_id else tasks.DEFAULT_TASK_ID
        if not isinstance(tid,str) or not tasks.ID_RE.fullmatch(tid):return 'error','赛题 ID 无效'
        t=tasks.get_task(tid)
        if not t:return 'error',f'赛题未注册或启动时校验未通过（{tid}）；恢复题目文件后若仍未识别请重启服务'
        try:
            rt=tasks.revalidate(t)
            brief=tasks.read_brief(rt)
            if not brief:raise ValueError('empty brief')
            brief.decode('utf-8')
            _read_trio(rt)
        except Exception:
            return 'error','赛题定义、task.json、题面或初始工程三件套缺失/无效，请修复后重新检查'
        return 'ok',f'赛题 {tid} 的定义、题面与初始工程三件套有效'
    add('赛题与初始工程',check_task)

    add('输出目录可写性',lambda: _check_output_dir(RUNS))

    def check_pricing():
        pricing=load_pricing()
        targets=[]
        if isinstance(choices,list):
            targets=[c.get('model') for c in choices if isinstance(c,dict) and isinstance(c.get('model'),str)]
        if not targets:
            targets=list(env.get('options',{}))[:2] if isinstance(env.get('options'),dict) else []
        targets=list(dict.fromkeys(targets))
        models_p=pricing.get('models') if isinstance(pricing,dict) and isinstance(pricing.get('models'),dict) else {}
        default_p=pricing.get('default') if isinstance(pricing,dict) else None
        missing=[m for m in targets if not models_p.get(m) and not default_p]
        if targets and not missing:return 'ok','参赛模型单价已配置（仅作 Token 成本估算，非账单）'
        prefix=f'{len(missing)} 个参赛模型未配置单价' if targets else '未配置模型单价'
        return 'warn',prefix+'，仍可开赛；成本将显示未设单价，可在右上角单价设置中补充'
    add('模型单价',check_pricing)

    return dict(ready=all(x['status']!='error' for x in items),checks=items)

def _valid_num(v):
    if isinstance(v,bool) or not isinstance(v,(int,float)):return False
    try:return math.isfinite(v) and 0<=v<=1e9
    except (OverflowError,ValueError):return False

def _clean_num(v):
    v=float(v)
    return int(v) if v.is_integer() else v

def _clean_rates(r,strict):
    if not isinstance(r,dict) or not _valid_num(r.get('input')) or not _valid_num(r.get('output')):
        if strict:raise ValueError('输入与输出单价须为 0 ~ 1e9 之间的数字')
        return None
    out={'input':_clean_num(r['input']),'output':_clean_num(r['output'])}
    cached=r.get('cached')
    if cached is not None and cached!='':
        if not _valid_num(cached):
            if strict:raise ValueError('缓存单价须为不小于 0 的数字')
            return None
        out['cached']=_clean_num(cached)
    return out

def clean_pricing(data,strict=False):
    if not isinstance(data,dict):
        if strict:raise ValueError('单价配置须为 JSON 对象')
        data={}
    cur=data.get('currency','¥')
    if not isinstance(cur,str) or not 1<=len(cur.strip())<=6 or any(ord(c)<32 for c in cur) or any(c in cur for c in '<>&"\''):
        if strict:raise ValueError('货币符号须为 1~6 个可见字符')
        cur='¥'
    raw=data.get('models') or {}
    if not isinstance(raw,dict) or len(raw)>200:
        if strict:raise ValueError('模型单价表格式错误或超过 200 项')
        raw={}
    models={}
    for key,val in raw.items():
        if not isinstance(key,str) or not 1<=len(key)<=200:
            if strict:raise ValueError('模型标识无效')
            continue
        rates=_clean_rates(val,strict)
        if rates:models[key]=rates
    result={'currency':cur.strip(),'models':models}
    default=_clean_rates(data.get('default'),strict) if data.get('default') is not None else None
    if default:result['default']=default
    return result

def load_pricing():
    try:return clean_pricing(json.loads(PRICING_FILE.read_text('utf-8')),strict=False)
    except (OSError,ValueError):return {'currency':'¥','models':{}}

def save_pricing(data):
    clean=clean_pricing(data,strict=True)
    tmp=PRICING_FILE.with_name(PRICING_FILE.name+'.tmp')
    tmp.write_text(json.dumps(clean,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(PRICING_FILE)
    history_cache['key']=None
    return clean

def _match_rates(model,pricing):
    if not isinstance(model,str) or not isinstance(pricing,dict):return None,None
    models=pricing.get('models')
    mr=models.get(model) if isinstance(models,dict) else None
    if isinstance(mr,dict):return mr,'model'
    d=pricing.get('default')
    if isinstance(d,dict):return d,'default'
    return None,None

MAX_TOKEN_COUNT=10**15

def _tok_val(v):
    if v is None:return 0
    if type(v) is not int or v<0 or v>MAX_TOKEN_COUNT:raise ValueError('invalid token integer')
    return v

def _valid_tok_num(v):
    return type(v) is int and 0<=v<=MAX_TOKEN_COUNT

def _finite_num_range(v,lo,hi):
    try:return not isinstance(v,bool) and isinstance(v,(int,float)) and math.isfinite(v) and lo<=v<=hi
    except (OverflowError,TypeError,ValueError):return False
def token_info(u):
    if not isinstance(u,dict):return None
    try:
        inp=_tok_val(u.get('input_tokens'));out=_tok_val(u.get('output_tokens'))
        cached_raw=_tok_val(u.get('cached_input_tokens'))
        reasoning_raw=_tok_val(u.get('reasoning_output_tokens'))
    except (TypeError,ValueError,OverflowError):return None
    if inp<=0 and out<=0:return None
    cached=min(inp,cached_raw)
    return dict(input=inp,cached=cached,output=out,total=inp+out,
                reasoning=min(out,reasoning_raw),
                cache_hit=round(cached/inp,4) if inp>0 else None)

def lane_cost(model,t,pricing):
    if not t:return None
    rates,_=_match_rates(model,pricing)
    if not rates:return None
    rin,rout=rates['input'],rates['output']
    rc=rates.get('cached',rin)
    return round(((t['input']-t['cached'])*rin+t['cached']*rc+t['output']*rout)/1e6,6)

def clean_usage_meta(v):
    if not isinstance(v,dict):return None
    turns=v.get('turns')
    if type(turns) is not int or turns<0 or turns>10**9:return None
    def cnt(k,default):
        x=v.get(k,default)
        return x if type(x) is int and 0<=x<=10**9 else default
    reported=cnt('reported_turns',0)
    return dict(turns=turns,reported_turns=reported,missing_core=cnt('missing_core',max(0,turns-reported)),
                missing_cached=cnt('missing_cached',0),bad_values=cnt('bad_values',0),
                over_cache=cnt('over_cache',0),over_reason=cnt('over_reason',0),
                failed_turns=cnt('failed_turns',0),open_turns=cnt('open_turns',0))

def _ensure_usage_meta(s):
    um=clean_usage_meta(s.get('usage_meta'))
    if um is None:
        um=dict(turns=0,reported_turns=0,missing_core=0,missing_cached=0,bad_values=0,
                over_cache=0,over_reason=0,failed_turns=0,open_turns=0)
    s['usage_meta']=um
    return um

def _explicit_zero_usage(u):
    if not isinstance(u,dict):return False
    iv,ov=u.get('input_tokens'),u.get('output_tokens')
    if type(iv) is not int or type(ov) is not int or iv!=0 or ov!=0:return False
    for k in ('cached_input_tokens','reasoning_output_tokens','cache_write_input_tokens'):
        if k in u and u[k] is not None and (type(u[k]) is not int or u[k]!=0):return False
    return True

def usage_summary(s):
    um=clean_usage_meta(s.get('usage_meta')) if isinstance(s,dict) else None
    if um:
        t=token_info(s.get('usage'))
        u=s.get('usage') if isinstance(s.get('usage'),dict) else {}
        zero_confirmed=bool(um['reported_turns']>0 and um['bad_values']==0 and um['over_cache']==0 and _explicit_zero_usage(u))
        if t is None and zero_confirmed:
            t=dict(input=0,cached=0,output=0,total=0,reasoning=0,cache_hit=None)
        complete=bool(um['turns']>0 and um['reported_turns']==um['turns'] and um['missing_cached']==0
                      and um['missing_core']==0 and um['bad_values']==0 and um['over_cache']==0
                      and um['over_reason']==0 and um['failed_turns']==0 and um['open_turns']==0 and t is not None)
        if complete:return t,'complete',''
        reasons=[]
        if t is None:reasons.append('用量累计超出有效范围或记录损坏，无法核算（不按 0 计）')
        if um['reported_turns']<um['turns'] or um['missing_core']>0:reasons.append('部分 turn 缺少合规 Token 用量或 input/output 非整数/缺失')
        if um['missing_cached']>0 and um['reported_turns']==um['turns']:reasons.append('部分 turn 缺少有效缓存输入计数')
        if um['bad_values']>0:reasons.append('存在非整数、布尔、负数或超范围 Token 值（未计入累计）')
        if um['over_cache']>0:reasons.append('存在缓存 Token 超过总输入的回合（超出缓存未计入）')
        if um['over_reason']>0:reasons.append('存在推理 Token 超过总输出的回合')
        if um['open_turns']>0:reasons.append('存在 turn.started 后未完成的回合')
        if um['failed_turns']>0:reasons.append('存在失败的 turn（turn.failed）')
        reason='；'.join(reasons) or 'Token 计量不完整'
        if t is not None:return t,'partial',reason
        return t,'missing','未收到完整合规的 Token 用量上报（'+reason+'）'
    t=token_info(s.get('usage')) if isinstance(s,dict) else None
    return (t,'complete','') if t is not None else (None,'missing','未上报 Token 用量（无有效历史用量记录）')
def build_pricing_snapshot(pricing,models,now_iso=None):
    p=clean_pricing(pricing)
    ps=dict(v=1,currency=p['currency'],unit='per_1m_tokens',source='pricing.json',
            time=now_iso or datetime.now().isoformat(timespec='seconds'),models={},matched_from={})
    for m in dict.fromkeys(x for x in models if isinstance(x,str)):
        r,mf=_match_rates(m,p)
        ps['models'][m]=dict(r) if r else None
        ps['matched_from'][m]=mf
    return ps

def clean_round_ps(ps):
    if not isinstance(ps,dict) or ps.get('v')!=1:return None
    cur=ps.get('currency')
    if not isinstance(cur,str) or not 1<=len(cur)<=8:return None
    raw_models=ps.get('models')
    if not isinstance(raw_models,dict):return None
    models={}
    for m,r in raw_models.items():
        if not isinstance(m,str) or len(m)>200:continue
        if r is None:models[m]=None
        else:
            cr=_clean_rates(r,False)
            if cr:models[m]=cr
    mf_raw=ps.get('matched_from')
    mf={m:(mf_raw.get(m) if isinstance(mf_raw,dict) and mf_raw.get(m) in ('model','default') else None) for m in models}
    return dict(v=1,currency=cur,unit='per_1m_tokens',source='pricing.json',
                time=ps.get('time') if isinstance(ps.get('time'),str) else '',models=models,matched_from=mf)

def lane_snapshot_from_round(ps,model):
    ps=clean_round_ps(ps)
    if not ps or not isinstance(model,str):return None
    r=ps['models'].get(model)
    return dict(v=1,currency=ps['currency'],unit='per_1m_tokens',source='pricing.json',time=ps['time'],
                model=model,rates=dict(r) if r else None,matched_from=ps['matched_from'].get(model))

def clean_lane_snapshot(v):
    if not isinstance(v,dict):return None
    cur,model=v.get('currency'),v.get('model')
    if not isinstance(cur,str) or not 1<=len(cur)<=8 or not isinstance(model,str) or len(model)>200:return None
    raw_r=v.get('rates')
    rates=None
    if raw_r is not None:
        rates=_clean_rates(raw_r,False)
        if rates is None:return None
    mf=v.get('matched_from')
    return dict(v=1,currency=cur,unit='per_1m_tokens',source=v.get('source') if isinstance(v.get('source'),str) else 'pricing.json',
                time=v.get('time') if isinstance(v.get('time'),str) else '',model=model,rates=rates,
                matched_from=mf if mf in ('model','default') else None)

def lane_snapshot_for(folder,s):
    ls=clean_lane_snapshot(s.get('pricing_snapshot') if isinstance(s,dict) else None)
    if ls:return ls
    if folder:
        doc=_load_snapshot_doc(folder)
        ps=clean_round_ps(doc.get('pricing')) if doc else None
        if ps:return lane_snapshot_from_round(ps,s.get('model') if isinstance(s,dict) else None)
    return None

def prepare_lane_start_pricing(next_lanes,cur_pricing=None):
    p=cur_pricing if cur_pricing is not None else load_pricing()
    ps=build_pricing_snapshot(p,[s.get('model') for s in next_lanes])
    for s in next_lanes:
        ls=lane_snapshot_from_round(ps,s.get('model'))
        if ls is not None:s['pricing_snapshot']=ls
    return ps

def lane_cost_from_snap(lane_snap,t):
    if not lane_snap or not lane_snap.get('rates'):return None
    return lane_cost(lane_snap['model'],t,{'currency':lane_snap['currency'],'models':{lane_snap['model']:lane_snap['rates']}})

def _cost_fields(s,t,ustate,ureason,pricing,lane_snap):
    model=s.get('model') if isinstance(s,dict) else None
    cost=lane_cost(model,t,pricing)
    cost_cur=pricing.get('currency','¥') if isinstance(pricing,dict) else '¥'
    cost_complete=bool(cost is not None and ustate=='complete')
    cost_reason=''
    if not cost_complete:
        cr=[]
        if ustate!='complete':cr.append(ureason or 'Token 计量不完整')
        if _match_rates(model,pricing)[0] is None:cr.append('当前未配置该模型单价')
        cost_reason='；'.join(cr) or '当前成本不可用'
    sc=lane_cost_from_snap(lane_snap,t)
    sc_cur=lane_snap['currency'] if lane_snap else None
    sc_complete=bool(sc is not None and ustate=='complete')
    sc_reason=''
    if not sc_complete:
        sr=[]
        if lane_snap is None:sr.append('缺少开赛单价快照，不能用现价反推当时账单')
        elif lane_snap['rates'] is None:sr.append('开赛时未配置该模型单价')
        if ustate!='complete':sr.append(ureason or 'Token 计量不完整')
        sc_reason='；'.join(sr) or '当时成本不可用'
    return dict(cost=cost,cost_currency=cost_cur,cost_complete=cost_complete,cost_reason=cost_reason,
                cost_at_start=sc,cost_at_start_currency=sc_cur,cost_at_start_complete=sc_complete,
                cost_at_start_reason=sc_reason,pricing_snapshot=lane_snap)

def groups_of(items,score_version=SCORE_VERSION):
    if score_version!=SCORE_VERSION:
        return {g:[None,m] for g,m in judge_v2.GROUP_MAX.items()}
    groups={g:[0,m] for g,m in judge_v2.GROUP_MAX.items()}
    for it in items or []:
        g=it.get('group') if isinstance(it,dict) else None
        if g in groups and isinstance(it.get('got'),(int,float)) and not isinstance(it.get('got'),bool):
            groups[g][0]+=it['got']
    return {g:[_clean_num(v[0]),v[1]] for g,v in groups.items()}


def _valid_score(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and 0<=v<=100

def _valid_seconds(sec):
    if isinstance(sec,bool) or not isinstance(sec,(int,float)):return None
    try:return sec if math.isfinite(sec) and sec>0 else None
    except OverflowError:return None

score_cache={}
history_cache={'key':None,'data':None}
history_cache_lock=threading.Lock()
def lane_task_id(s):
    if not isinstance(s,dict) or 'task_id' not in s:return tasks.DEFAULT_TASK_ID
    tid=s['task_id']
    return tid if isinstance(tid,(str,int,float,bool,type(None))) else str(tid)

def lane_base_task(s):
    if not isinstance(s,dict):return None
    tid=s.get('task_id',tasks.DEFAULT_TASK_ID)
    return tasks.get_task(tid) if isinstance(tid,str) else None

def lane_task(s):
    if not isinstance(s,dict) or 'task_id' not in s:return None
    t=lane_base_task(s)
    if not t or t.get('score_version')!=SCORE_VERSION:return None
    tv,sv=s.get('task_version'),s.get('score_version')
    if type(tv) is not int or type(sv) is not int or tv!=t['version'] or sv!=SCORE_VERSION:return None
    j=tasks.JUDGES.get(t.get('judge_key'))
    if (not j or getattr(j,'task_id',None)!=t['id'] or getattr(j,'task_version',None)!=t['version']
            or getattr(j,'score_version',None)!=SCORE_VERSION):return None
    return t


def lane_project(s):
    if not isinstance(s,dict):return None
    if 'project' in s:
        p=s['project']
        return p if isinstance(p,str) and tasks.PROJECT_RE.fullmatch(p) else None
    t=lane_base_task(s)
    return t['project'] if t else None

def lane_limit(s):
    v=s.get('limit') if isinstance(s,dict) else None
    if type(v) is int and v>0:return v
    t=lane_base_task(s)
    return t['limit'] if t else DEFAULT_LIMIT

def lane_judge(s):
    t=lane_task(s)
    if not t and isinstance(s,dict) and 'task_version' not in s and 'task_id' in s:
        cand=lane_base_task(s)
        if cand and type(s.get('score_version')) is int and s.get('score_version')==SCORE_VERSION:
            t=cand
    if not t:return None
    j=tasks.JUDGES.get(t['judge_key'])
    if (not j or getattr(j,'task_id',None)!=t['id'] or getattr(j,'task_version',None)!=t['version']
            or getattr(j,'score_version',None)!=SCORE_VERSION):return None
    return j


def _read_trio(t):
    trio={}
    base=t['root']
    for ext in ('pro','sch','pcb'):
        f=t['starter_dir']/f"{t['project']}.kicad_{ext}"
        if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(base):raise ValueError('初始三件套路径无效')
        data=f.read_bytes()
        if not data:raise ValueError('初始三件套为空')
        trio[ext]=data
    return trio

def _meta_of(t):
    if t:return tasks.public_task(t)
    return dict(id=tasks.DEFAULT_TASK_ID,title='未知赛题',summary='',difficulty='',level='L1',limit=DEFAULT_LIMIT,
                parts=0,nets=0,version=1,task_version=1,score_version=SCORE_VERSION,project=None)

TASK=_meta_of(DEFAULT_TASK)

def _load_snapshot_doc(folder):
    if not folder:return None
    f=Path(folder)/'task.json'
    try:
        if not f.is_file() or f.is_symlink():return None
        d=json.loads(f.read_text('utf-8'))
        return d if isinstance(d,dict) else None
    except (OSError,ValueError):pass
    return None

def _snapshot_parts(d):
    if not isinstance(d,dict):return None
    task,brief=d.get('task'),d.get('brief')
    if isinstance(task,dict) and isinstance(task.get('id'),str) and isinstance(task.get('title'),str) and task['title'].strip() \
            and isinstance(brief,str) and brief.strip():
        return task,brief
    return None

def load_round_snapshot(folder):
    return _snapshot_parts(_load_snapshot_doc(folder))

def _round_lanes(folder,lanes_data=None):
    if lanes_data is not None:return lanes_data if isinstance(lanes_data,list) else None
    if folder==run_dir and lanes:return lanes
    if not folder:return None
    try:
        f=Path(folder)/'results.json'
        if not f.is_file() or f.is_symlink():return None
        d=json.loads(f.read_text('utf-8'))
        return d if isinstance(d,list) else None
    except (OSError,ValueError):return None

def round_task(folder,lanes_data=None):
    if folder is None:return _meta_of(DEFAULT_TASK)
    ls=_round_lanes(folder,lanes_data)
    s0=ls[0] if ls and isinstance(ls[0],dict) else None
    snap=load_round_snapshot(folder)
    if snap:
        base=_meta_of(DEFAULT_TASK)
        base.update({k:v for k,v in snap[0].items() if k in tasks.PUBLIC_FIELDS})
        if type(base.get('limit')) is not int or base['limit']<=0:base['limit']=DEFAULT_LIMIT
        sv=snap[0].get('score_version')
        if not (type(sv) is int and sv>0):sv=(_rule_ver(s0,'score_version') if s0 else None)
        base['score_version']=sv if type(sv) is int and sv>0 else None
        return base
    if not s0:return _meta_of(DEFAULT_TASK)
    t=lane_base_task(s0)
    meta=_meta_of(t) if t else dict(_meta_of(None),id=str(lane_task_id(s0)))
    meta['project']=lane_project(s0)
    if type(s0.get('limit')) is int and s0['limit']>0:meta['limit']=s0['limit']
    if type(s0.get('task_version')) is int and s0['task_version']>0:meta['version']=meta['task_version']=s0['task_version']
    sv=s0.get('score_version')
    meta['score_version']=sv if type(sv) is int and sv>0 else None
    return meta


def round_project(folder,lanes_data=None):
    p=round_task(folder,lanes_data).get('project')
    return p if isinstance(p,str) and tasks.PROJECT_RE.fullmatch(p) else None

def _clean_series(v):
    if not isinstance(v,dict):return None
    sid,idx,total=v.get('id'),v.get('index'),v.get('total')
    if not isinstance(sid,str) or not re.fullmatch(r'\d{8}-\d{6}-\d{6}',sid):return None
    if type(idx) is not int or type(total) is not int or total<1 or total>5 or idx<1 or idx>total:return None
    return dict(id=sid,index=idx,total=total)

def round_series(folder):
    d=_load_snapshot_doc(folder)
    return _clean_series(d.get('series')) if d else None

def round_brief_bytes():
    snap=load_round_snapshot(run_dir)
    if snap:return snap[1].encode('utf-8')
    t=lane_base_task(lanes[0]) if lanes else DEFAULT_TASK
    return tasks.read_brief(t) if t else None

def lane_runtime(s):
    ctx=round_ctx if isinstance(round_ctx,dict) and round_ctx.get('dir')==run_dir else None
    t=lane_base_task(s)
    if not t:raise ValueError('赛题未注册，拒绝使用默认工程')
    trio=ctx['trio'] if ctx else _read_trio(t)
    if ctx:brief=ctx['brief']
    else:
        snap=load_round_snapshot(run_dir)
        data=snap[1].encode('utf-8') if snap else tasks.read_brief(t)
        brief=data.decode('utf-8') if data else ''
    return trio,brief

V2_LANE_META_KEYS=('raw_score','score_caps','applied_cap','capped','functional_checks','passed','passed_reasons',
                   'hard_gates','audit_status','rule_status','evidence_complete','evidence_issues','core_status',
                   'scope_note','simulation','functional_summary')

def _apply_v2_backfill_meta(s,meta):
    """Apply recomputed V2 metadata onto original s without upgrading stored failed/aborted review."""
    if not isinstance(s,dict) or not isinstance(meta,dict):return
    orig_audit=s.get('audit_status') if 'audit_status' in s else None
    orig_pass=s.get('passed') if 'passed' in s else None
    orig_status=s.get('status')
    out={k:meta[k] for k in V2_LANE_META_KEYS if k in meta}
    reasons=[x for x in out.get('passed_reasons',[]) if isinstance(x,str)] if isinstance(out.get('passed_reasons'),list) else []
    preserved=False

    if 'audit_status' in s:
        if orig_audit in ('failed','pending'):
            out['audit_status']=orig_audit
            preserved=True
        elif orig_audit!='complete':
            out['audit_status']='failed'
            preserved=True
        else:  # original complete: recompute may only keep complete or downgrade to failed
            out['audit_status']='complete' if meta.get('audit_status')=='complete' else 'failed'
    else:
        out['audit_status']=meta.get('audit_status','failed') if orig_status in (None,'已交卷') else 'failed'

    want_pass=bool(meta.get('passed'))
    if 'passed' in s and orig_pass is not True and want_pass:
        want_pass=False
        preserved=True
    if orig_status is not None and orig_status!='已交卷':
        if want_pass or out['audit_status']=='complete':
            preserved=True
        want_pass=False
        out['audit_status']='failed' if out['audit_status']=='complete' else out['audit_status']
    if out['audit_status']!='complete' and want_pass:
        want_pass=False
    out['passed']=want_pass

    if preserved:
        note=f'补算分数仅作展示：保留原复核状态（原 audit_status={orig_audit}，status={orig_status}），不改判通过或胜场'
        if note not in reasons:reasons.append(note)
        out['passed_reasons']=reasons
    s.update(out)


def _dru_signature(folder):
    try:
        rows=[]
        for p in sorted(Path(folder).glob('*.kicad_dru'),key=lambda x:x.name):
            try:rows.append((p.name,p.stat().st_mtime_ns,p.stat().st_size,_sha256_file(p)))
            except OSError:rows.append((p.name,0,0,None))
        return tuple(rows)
    except OSError:return ()

def ensure_score(folder,side,s):
    if s.get('score') is not None:
        det=s.get('score_detail')
        return (s['score'] if _valid_score(s['score']) else None),det if isinstance(det,list) else []
    if lane_task(s) is None:return None,[]
    j=lane_judge(s)
    project=lane_project(s)
    if not j or not project or getattr(getattr(j,'spec',{}),'get',lambda *_:None)('project')!=project:return None,[]
    review=folder/(side+'-review')
    sig=[]
    files=[folder/side/f'{project}.kicad_sch',folder/side/f'{project}.kicad_pcb',review/'netlist.xml',
           review/'erc.json',review/'drc.json',folder/side/f'{project}.kicad_pro']
    for f in files:
        try:sig.append(f.stat().st_mtime_ns)
        except OSError:sig.append(0)
    starter_dir=getattr(getattr(j,'spec',{}),'get',lambda *_:None)('starter_dir')
    sig=tuple(sig+[_dru_signature(folder/side),_dru_signature(starter_dir) if starter_dir else ()])
    key=(str(folder),side,lane_task_id(s),s.get('task_version'),s.get('score_version'),project,
         str(starter_dir) if starter_dir else '')
    hit=score_cache.get(key)
    if hit and hit[0]==sig:
        _apply_v2_backfill_meta(s,hit[3])
        return hit[1],hit[2]
    # Score on an isolated deep copy so adapter state writes never overwrite stored review state in s.
    work_s=copy.deepcopy(s) if isinstance(s,dict) else s
    sc,det=j.score(folder/side,review,work_s,project=project)
    if isinstance(s,dict) and isinstance(work_s,dict):
        meta={k:work_s[k] for k in V2_LANE_META_KEYS if k in work_s}
        _apply_v2_backfill_meta(s,meta)
    else:
        meta=None
    if len(score_cache)>1000:score_cache.clear()
    score_cache[key]=(sig,sc,det,meta)
    return sc,det


RUN_ID=r'\d{8}-\d{6}-\d{6}'
def round_folder(name):
    if not isinstance(name,str):return None
    try:
        folder=RUNS/name
        if re.fullmatch(RUN_ID,name) and folder.is_dir() and folder.resolve()==RUNS.resolve()/name:
            return folder
    except (OSError,ValueError):pass

def _round_file(folder,rel):
    if not folder:return None
    try:
        base=Path(folder).resolve()
        f=base/rel
        if f.is_symlink() or not f.is_file() or f.resolve()!=base/rel:return None
        return f
    except OSError:return None

def valid_result(s):
    counts=('calls','seconds','sch','pcb','parts','nets','footprints','erc','drc','open','parity','warns')
    return (isinstance(s,dict) and isinstance(s.get('model'),str) and isinstance(s.get('status'),str)
            and isinstance(s.get('events'),list) and {'calls','seconds','sch','pcb'}<=s.keys()
            and all(s.get(k) is None or isinstance(s[k],int) for k in counts)
            and (s.get('score') is None or (isinstance(s.get('score'),(int,float)) and math.isfinite(s['score'])))
            and isinstance(s.get('usage',{}),dict))

EVENT_LIMIT=1000

def restore_tool_events(folder,side,s):
    # Older results kept only six entries. events.txt also contains free-form model messages.
    if len(s['events'])>6 or (s['calls'] or 0)<=6:return
    path=_round_file(folder,f'{side}-review/events.txt')
    try:
        if not path or path.stat().st_size>4*1024*1024:return
        names=set(TOOLS)|{'read_mcp_resource','list_mcp_resources','list_mcp_resource_templates'}
        rows=[f'{int(sec)//60:02}:{int(sec)%60:02}  {tool}' for sec,tool in
              re.findall(r'^(\d{1,6}) (\w{1,100})$',path.read_text(encoding='utf-8'),re.M) if tool in names]
    except (OSError,UnicodeError):return
    if len(rows)!=s['calls']:return
    tail=s['events']
    for line in tail:
        if rows and line==rows[-1]:rows.pop()
    s['events']=(tail+rows[::-1])[:EVENT_LIMIT]

def latest():
    try:files=sorted(RUNS.glob('*/results.json'),key=lambda p:p.parent.name,reverse=True)
    except OSError:files=[]
    for f in files:
        try:
            if not round_folder(f.parent.name) or f.is_symlink():continue
            saved=json.loads(f.read_bytes())
            if isinstance(saved,list) and len(saved)==2 and all(map(valid_result,saved)):
                for side,s in zip('AB',saved):
                    s.setdefault('effort','high')  # Older rounds always used high.
                    s.setdefault('usage',{})
                    restore_tool_events(f.parent,side,s)
                    if lane_judge(s) is not None:
                        try:
                            sc,det=ensure_score(f.parent,side,s)
                            if s.get('score') is None:s['score']=sc
                            s['score_detail']=det
                        except Exception:pass
                return f.parent,saved
        except (OSError,ValueError):continue
    return None,fresh()

run_dir,lanes=latest()
round_ctx=None
busy=False
start_time=None
series_plan=None
series_state=None
budget_state=None
series_stop_reason=None

def event(s,msg):
    s['event_count']=s.get('event_count',len(s['events']))+1
    s['events']=([f"{s['seconds']//60:02}:{s['seconds']%60:02}  {msg}"]+s['events'])[:EVENT_LIMIT]

def kill(p):
    if p and p.poll() is None:
        try:
            kids=psutil.Process(p.pid).children(recursive=True)
            p.kill()
            for k in kids:
                try:k.kill()
                except psutil.NoSuchProcess:pass
        except (psutil.NoSuchProcess,ProcessLookupError):pass
        p.wait(timeout=10)

REPLAY_MAX_BYTES=128*1024*1024
_REPLAY_LOCK=threading.RLock()
_REPLAY_ROUNDS={}
_REPLAY_REASON_TEXT={
    'capacity':'回放快照已达整轮容量上限，已停止追加快照；最终预览与比赛结果不受影响',
    'write_error':'回放快照写入失败，已停止追加快照；最终预览与比赛结果不受影响',
    'index_corrupt':'回放帧索引损坏，已停止追加快照；最终预览与比赛结果不受影响',
}
_REPLAY_EVENTS_REASONS=('','write_error','index_corrupt')

def read_replay_jsonl(path):
    """Read JSONL records up to the first malformed line; returns (records, complete) without raising."""
    records=[]
    try:
        p=Path(path)
        if p.is_symlink() or not p.is_file():return records,True
        raw=p.read_bytes()
    except (OSError,ValueError):
        return records,False
    complete=True
    for line in raw.split(b'\n'):
        if not line.strip():continue
        try:obj=json.loads(line.decode('utf-8'))
        except (UnicodeError,ValueError,RecursionError):
            complete=False
            break
        if not isinstance(obj,dict):
            complete=False
            break
        records.append(obj)
    return records,complete

def _jsonl_tail_ok(path):
    p=Path(path)
    try:
        if p.is_symlink():return False
        if not p.exists():return True
        if not p.is_file():return False
        size=p.stat().st_size
        if size==0:return True
        with p.open('rb') as f:
            start=max(0,size-8192)
            f.seek(start)
            tail=f.read()
        if not tail.endswith(b'\n'):return False
        body=tail[:-1]
        idx=body.rfind(b'\n')
        if idx<0 and start>0:return False
        last=body[idx+1:] if idx>=0 else body
        obj=json.loads(last.decode('utf-8'))
        return isinstance(obj,dict)
    except (OSError,ValueError,UnicodeError,RecursionError):
        return False

def _replay_max_bytes():
    return REPLAY_MAX_BYTES if type(REPLAY_MAX_BYTES) is int and REPLAY_MAX_BYTES>=0 else 128*1024*1024

def _replay_uint(v):
    return v if type(v) is int and v>=0 else 0

def _replay_opt_ms(v):
    return v if type(v) is int and 0<=v<=10**12 else None

def _replay_ms_at(st,mono):
    return max(0,int(round((mono-st['t0'])*1000)))

def _replay_side_public(d):
    evr=d.get('events_reason') if d.get('events_reason') in _REPLAY_EVENTS_REASONS else ''
    return dict(frames=_replay_uint(d.get('frames')),bytes=_replay_uint(d.get('bytes')),
                events=_replay_uint(d.get('events')),
                events_stopped=d.get('events_stopped') is True,
                events_reason=evr if d.get('events_stopped') is True else '',
                first_drc_call_ms=_replay_opt_ms(d.get('first_drc_call_ms')),
                first_drc_pass_ms=_replay_opt_ms(d.get('first_drc_pass_ms')),
                submit_ms=_replay_opt_ms(d.get('submit_ms')),
                stop_ms=_replay_opt_ms(d.get('stop_ms')),
                timeout_ms=_replay_opt_ms(d.get('timeout_ms')))

def _clean_replay_summary(d):
    if not isinstance(d,dict) or d.get('v')!=1 or not isinstance(d.get('sides'),dict):return None
    stopped=d.get('stopped') is True
    reason=d.get('reason') if stopped and d.get('reason') in _REPLAY_REASON_TEXT else ''
    png_bytes=_replay_uint(d.get('png_bytes'))
    mb=d.get('max_bytes')
    max_bytes=mb if type(mb) is int and mb>=0 else _replay_max_bytes()
    sides={k:_replay_side_public(d['sides'][k]) for k in sorted(d['sides'])
           if isinstance(k,str) and 0<len(k)<=64 and isinstance(d['sides'][k],dict)}
    return dict(v=1,max_bytes=max_bytes,png_bytes=png_bytes,
                used_bytes=max(png_bytes,_replay_uint(d.get('used_bytes'))),
                stopped=stopped,reason=reason,
                message=_REPLAY_REASON_TEXT.get(reason,'') if stopped and reason else '',
                t_ms=_replay_uint(d.get('t_ms')),sides=sides)

def _replay_side_key(review):
    n=Path(review).name
    return n[:-7] if n.endswith('-review') and len(n)>7 else n

def _replay_png_sum(rdir):
    total=0
    try:
        for f in Path(rdir).glob('*.png'):
            try:
                if f.is_file() and not f.is_symlink():total+=f.stat().st_size
            except OSError:pass
    except OSError:pass
    return total

def _replay_file_size(path):
    try:
        p=Path(path)
        return p.stat().st_size if p.is_file() and not p.is_symlink() else 0
    except OSError:return 0

_REPLAY_MS_KEYS=dict(first_drc_call='first_drc_call_ms',first_drc_pass='first_drc_pass_ms',
                     submit='submit_ms',stop='stop_ms',timeout='timeout_ms')

def _replay_ms_fields_from_events(events):
    out=dict(first_drc_call_ms=None,first_drc_pass_ms=None,submit_ms=None,stop_ms=None,timeout_ms=None)
    for r in events:
        if r.get('type')!='milestone':continue
        key=_REPLAY_MS_KEYS.get(r.get('milestone'))
        if key and out[key] is None and type(r.get('t_ms')) is int and r['t_ms']>=0:out[key]=r['t_ms']
    return out

def _replay_read_doc(root):
    try:
        p=Path(root)/'replay.json'
        if p.is_symlink() or not p.is_file() or p.stat().st_size>4*1024*1024:return None
        return _clean_replay_summary(json.loads(p.read_text('utf-8')))
    except (OSError,ValueError,UnicodeError,RecursionError):
        return None

def _replay_round_state(review):
    with _REPLAY_LOCK:
        review_p=Path(review)
        try:root=review_p.resolve().parent
        except OSError:root=review_p.absolute().parent
        key=str(root)
        if key in _REPLAY_ROUNDS:return _REPLAY_ROUNDS[key]
        png_bytes=0;jsonl_bytes=0
        if root.is_dir() and not root.is_symlink():
            try:children=sorted(root.iterdir())
            except OSError:children=[]
            for d in children:
                rdir=d/'replay'
                if d.name.endswith('-review') and d.is_dir() and not d.is_symlink() and rdir.is_dir() and not rdir.is_symlink():
                    png_bytes+=_replay_png_sum(rdir)
                    jsonl_bytes+=_replay_file_size(rdir/'frames.jsonl')+_replay_file_size(rdir/'events.jsonl')
        doc=_replay_read_doc(root)
        stopped=bool(doc and doc['stopped'])
        t0=start_time if isinstance(start_time,(int,float)) and not isinstance(start_time,bool) else time.monotonic()
        st=dict(key=key,root=root,t0=t0,png_bytes=png_bytes,jsonl_bytes=jsonl_bytes,
                stopped=stopped,reason=(doc['reason'] if stopped else ''),sides={})
        if len(_REPLAY_ROUNDS)>=32:
            for old_key in list(_REPLAY_ROUNDS):
                if old_key!=key:
                    _REPLAY_ROUNDS.pop(old_key,None)
                    break
        _REPLAY_ROUNDS[key]=st
        return st

def _replay_side_state(st,review):
    review_p=Path(review)
    skey=_replay_side_key(review_p)
    cur=st['sides'].get(skey)
    if cur is not None and cur['review']==review_p:return cur
    rdir=review_p/'replay'
    fr,_=read_replay_jsonl(rdir/'frames.jsonl')
    ev,_=read_replay_jsonl(rdir/'events.jsonl')
    next_frame=max([r['frame'] for r in fr if type(r.get('frame')) is int and r['frame']>0] or [0])+1
    last_sha={}
    for r in fr:
        if r.get('kind') in ('sch','pcb') and isinstance(r.get('sha256'),str):last_sha[r['kind']]=r['sha256']
    ms=_replay_ms_fields_from_events(ev)
    doc=_replay_read_doc(st['root'])
    sdoc=doc['sides'].get(skey) if doc and skey in doc['sides'] else None
    ev_stop=bool(sdoc and sdoc['events_stopped'])
    sst=dict(review=review_p,next_frame=next_frame,last_sha=last_sha,
             frames=len(fr),bytes=_replay_png_sum(rdir),events=len(ev),
             events_stopped=ev_stop,events_reason=(sdoc['events_reason'] if ev_stop and sdoc else ''),
             pending={},anon_pending={},finished=set(),
             ended=any(ms[k] is not None for k in ('submit_ms','stop_ms','timeout_ms')),
             noticed=set(),**ms)
    st['sides'][skey]=sst
    return sst

def _replay_rdir(st,review):
    try:
        review_p=Path(review)
        if review_p.is_symlink() or not review_p.is_dir():return None
        if review_p.resolve().parent!=st['root']:return None
        rdir=review_p/'replay'
        if rdir.is_symlink():return None
        return rdir
    except OSError:return None

def _replay_scan_summary(folder):
    f=Path(folder)
    try:children=sorted(f.iterdir())
    except OSError:return None
    sides={};png_bytes=0;jsonl_bytes=0
    for d in children:
        rdir=d/'replay'
        if not (d.name.endswith('-review') and d.is_dir() and not d.is_symlink()):continue
        if not rdir.is_dir() or rdir.is_symlink():continue
        fr,_=read_replay_jsonl(rdir/'frames.jsonl')
        ev,_=read_replay_jsonl(rdir/'events.jsonl')
        b=_replay_png_sum(rdir)
        png_bytes+=b
        jsonl_bytes+=_replay_file_size(rdir/'frames.jsonl')+_replay_file_size(rdir/'events.jsonl')
        sides[_replay_side_key(d)]=dict(frames=len(fr),bytes=b,events=len(ev),events_stopped=False,events_reason='',
                                        **_replay_ms_fields_from_events(ev))
    if not sides:return None
    return _clean_replay_summary(dict(v=1,max_bytes=_replay_max_bytes(),png_bytes=png_bytes,
                                      used_bytes=png_bytes+jsonl_bytes,stopped=False,reason='',t_ms=0,sides=sides))

def replay_round_status(folder):
    """Read the round replay summary (replay.json, falling back to replay dirs); None for rounds without replay."""
    if folder is None:return None
    try:
        f=Path(folder)
        if f.is_symlink() or not f.is_dir():return None
        doc=_replay_read_doc(f)
        return doc if doc is not None else _replay_scan_summary(f)
    except Exception:return None

def _replay_summary_doc(st):
    sides={k:_replay_side_public(v) for k,v in st['sides'].items()}
    return _clean_replay_summary(dict(v=1,max_bytes=_replay_max_bytes(),png_bytes=st['png_bytes'],
        used_bytes=st['png_bytes']+st['jsonl_bytes'],stopped=st['stopped'],reason=st['reason'],
        t_ms=_replay_ms_at(st,time.monotonic()),sides=sides))

def _replay_write_summary(st):
    try:
        if st['root'].is_symlink() or not st['root'].is_dir():return
        target=st['root']/'replay.json'
        if target.is_symlink():return
        _atomic_json(target,_replay_summary_doc(st))
    except Exception:pass

def _replay_notice(s,msg):
    if not isinstance(s,dict):return
    try:
        if not isinstance(s.get('events'),list):s['events']=[]
        if type(s.get('seconds')) is not int:s['seconds']=0
        event(s,msg)
    except Exception:pass

def _replay_stop_snapshots(st,s,reason):
    if not st['stopped']:
        st['stopped']=True
        st['reason']=reason
        _replay_notice(s,_REPLAY_REASON_TEXT.get(reason,_REPLAY_REASON_TEXT['write_error']))
    _replay_write_summary(st)

def _replay_capture_preview(review,kind,s=None):
    if kind not in ('sch','pcb'):return False
    try:
        with _REPLAY_LOCK:
            st=_replay_round_state(review)
            sst=_replay_side_state(st,review)
            if st['stopped']:return False
            rdir=_replay_rdir(st,review)
            if rdir is None:return False
            raw,meta=_read_preview_view(Path(review),kind)
            if raw is None or meta is None:return False
            sha=meta.get('png_sha256')
            if not isinstance(sha,str) or sha!=hashlib.sha256(raw).hexdigest():return False
            if sst['last_sha'].get(kind)==sha:return False
            if st['png_bytes']+len(raw)>_replay_max_bytes():
                _replay_stop_snapshots(st,s,'capacity')
                return False
            fpath=rdir/'frames.jsonl'
            if not _jsonl_tail_ok(fpath):
                _replay_stop_snapshots(st,s,'index_corrupt')
                return False
            frame=sst['next_frame']
            try:
                rdir.mkdir(parents=True,exist_ok=True)
                if rdir.is_symlink():raise OSError('replay dir is symlink')
                while (rdir/f'{frame:06d}.png').exists():frame+=1
                dest=rdir/f'{frame:06d}.png'
                tmp=rdir/f'{frame:06d}.part.png'
                tmp.write_bytes(raw)
                tmp.replace(dest)
                if dest.stat().st_size!=len(raw):raise OSError('replay PNG size mismatch')
            except Exception:
                try:tmp.unlink(missing_ok=True)
                except Exception:pass
                _replay_stop_snapshots(st,s,'write_error')
                return False
            rec=dict(t_ms=_replay_ms_at(st,time.monotonic()),frame=frame,kind=kind,preview_v=meta['v'],
                     sha256=sha,bytes=len(raw),file=dest.name)
            if kind=='pcb' and isinstance(meta.get('board_sha256'),str):rec['board_sha256']=meta['board_sha256']
            line=json.dumps(rec,ensure_ascii=True,separators=(',',':'))+'\n'
            try:
                with fpath.open('a',encoding='utf-8',newline='\n') as f:
                    f.write(line)
                    f.flush()
            except Exception:
                try:dest.unlink(missing_ok=True)
                except Exception:pass
                _replay_stop_snapshots(st,s,'write_error')
                return False
            sst['next_frame']=frame+1
            sst['last_sha'][kind]=sha
            sst['frames']+=1
            sst['bytes']+=len(raw)
            st['png_bytes']+=len(raw)
            st['jsonl_bytes']+=len(line.encode('utf-8'))
            _replay_write_summary(st)
            return True
    except Exception:
        return False

_REPLAY_TERMINAL_STATUS={'已交卷':('submit','submit_ms'),'已停止':('stop','stop_ms'),'已超时':('timeout','timeout_ms')}

def _replay_drc_payload(res):
    if not isinstance(res,dict):return None
    for key in ('structuredContent','structured_content'):
        v=res.get(key)
        if isinstance(v,dict):return v
    if 'verdict' in res:return res
    content=res.get('content')
    if isinstance(content,list):
        for item in content[:4]:
            if isinstance(item,dict) and item.get('type')=='text' and isinstance(item.get('text'),str):
                txt=item['text'].strip()
                if txt.startswith('{') and len(txt)<=4*1024*1024:
                    try:obj=json.loads(txt)
                    except ValueError:continue
                    if isinstance(obj,dict) and 'verdict' in obj:return obj
    return None

def _has_drc_report_token(args):
    if isinstance(args,dict):return args.get('report_token') is not None
    if isinstance(args,str):return 'report_token' in args
    return False

def _verified_drc_pass(i,paged=False):
    """Require an explicit, complete, clean fresh run_drc report; never accept bare/empty/unknown/paged/truncated evidence."""
    if paged or _has_drc_report_token(i.get('arguments')):return False
    if i.get('status')=='failed' or i.get('error'):return False
    res=i.get('result')
    if not isinstance(res,dict) or _result_truncated(res):return False
    sc=_replay_drc_payload(i.get('result'))
    if not isinstance(sc,dict) or sc.get('verdict')!='PASS':return False
    if sc.get('failure_mode')!='none':return False
    if sc.get('error') or sc.get('isError') is True or sc.get('is_error') is True or sc.get('retryable') is True:return False
    if sc.get('truncated') or sc.get('isTruncated'):return False
    md=sc.get('metadata')
    if not isinstance(md,dict) or not md:return False
    if md.get('available') is not True or md.get('report_status')!='clean':return False
    if md.get('failure_mode') not in (None,'none') or md.get('error'):return False
    if md.get('truncated') or md.get('isTruncated') or md.get('items_truncated') or md.get('omitted_findings'):return False
    if type(md.get('truncated_chars')) is int and md['truncated_chars']>0:return False
    cp=md.get('completeness_problems')
    if not isinstance(cp,list) or cp:return False
    for k in ('actionable_violations','unconnected_items','courtyard_issues'):
        v=md.get(k)
        if type(v) is not int or v!=0:return False
    return True

def _replay_stop_events(st,sst,s,reason,msg):
    if not sst['events_stopped']:
        sst['events_stopped']=True
        sst['events_reason']=reason
        _replay_notice(s,msg)
        _replay_write_summary(st)

def _replay_append_event(st,sst,rec,s):
    if sst['events_stopped']:return False
    rdir=_replay_rdir(st,sst['review'])
    if rdir is None:
        _replay_stop_events(st,sst,s,'write_error','回放事件目录无效，已停止追加回放事件（不影响比赛）')
        return False
    epath=rdir/'events.jsonl'
    if not _jsonl_tail_ok(epath):
        _replay_stop_events(st,sst,s,'index_corrupt','回放事件文件损坏，已停止追加回放事件（不影响比赛统计与结果）')
        return False
    line=json.dumps(rec,ensure_ascii=True,separators=(',',':'))+'\n'
    try:
        rdir.mkdir(parents=True,exist_ok=True)
        if rdir.is_symlink():raise OSError('replay dir is symlink')
        with epath.open('a',encoding='utf-8',newline='\n') as f:
            f.write(line)
            f.flush()
    except Exception:
        _replay_stop_events(st,sst,s,'write_error','回放事件写入失败，已停止追加回放事件（不影响比赛统计与结果）')
        return False
    sst['events']+=1
    st['jsonl_bytes']+=len(line.encode('utf-8'))
    return True

def _replay_tool_event(review,s,t,i):
    try:
        with _REPLAY_LOCK:
            tool=i.get('tool') if isinstance(i.get('tool'),str) else ''
            if tool not in TOOLS:return
            st=_replay_round_state(review)
            sst=_replay_side_state(st,review)
            now_mono=time.monotonic()
            t_ms=_replay_ms_at(st,now_mono)
            iid=i.get('id') if type(i.get('id')) in (str,int) else None
            failed=False;is_dup=False
            call_paged=_has_drc_report_token(i.get('arguments'))
            if t=='item.started':
                if iid is not None:
                    pend=sst['pending']
                    pend[('i',iid)]=(tool,now_mono,call_paged)
                    while len(pend)>4096:pend.pop(next(iter(pend)))
                else:
                    q=sst['anon_pending'].setdefault(tool,[])
                    q.append((now_mono,call_paged))
                    if len(q)>1024:del q[:-1024]
                _replay_append_event(st,sst,dict(t_ms=t_ms,type='tool',tool=tool,status='started'),s)
            elif t in ('item.completed','item.failed'):
                failed=t=='item.failed' or bool(i.get('error')) or i.get('status')=='failed' \
                    or (t=='item.completed' and _tool_result_failed(i))
                key=('i',iid) if iid is not None else None
                is_dup=key is not None and key in sst['finished']
                if key is not None and not is_dup:
                    if len(sst['finished'])>=20000:sst['finished'].clear()
                    sst['finished'].add(key)
                start_mono=None
                if iid is not None:
                    info=sst['pending'].pop(('i',iid),None)
                    if info:
                        start_mono=info[1]
                        call_paged=call_paged or info[2]
                else:
                    q=sst['anon_pending'].get(tool)
                    if q:
                        prev=q.pop(0)
                        start_mono=prev[0]
                        call_paged=call_paged or prev[1]
                dur=max(0,int(round((now_mono-start_mono)*1000))) if start_mono is not None else 0
                if not is_dup:
                    _replay_append_event(st,sst,dict(t_ms=t_ms,type='tool',tool=tool,
                        status=('failed' if failed else 'completed'),duration_ms=dur),s)
            if tool=='run_drc' and sst['first_drc_call_ms'] is None:
                sst['first_drc_call_ms']=t_ms
                _replay_append_event(st,sst,dict(t_ms=t_ms,type='milestone',milestone='first_drc_call',tool='run_drc'),s)
                _replay_notice(s,'首次调用 DRC')
                _replay_write_summary(st)
            if tool=='run_drc' and t=='item.completed' and not failed and not is_dup \
                    and sst['first_drc_pass_ms'] is None and _verified_drc_pass(i,paged=call_paged):
                sst['first_drc_pass_ms']=t_ms
                _replay_append_event(st,sst,dict(t_ms=t_ms,type='milestone',milestone='first_drc_pass',tool='run_drc'),s)
                _replay_notice(s,'DRC 首次通过（工具报告证实）')
                _replay_write_summary(st)
    except Exception:pass

def _replay_lane_end(review,s,status):
    try:
        with _REPLAY_LOCK:
            entry=_REPLAY_TERMINAL_STATUS.get(status)
            if entry is None:return
            milestone,field=entry
            st=_replay_round_state(review)
            sst=_replay_side_state(st,review)
            if sst['ended'] or sst[field] is not None:return
            t_ms=_replay_ms_at(st,time.monotonic())
            sst[field]=t_ms
            sst['ended']=True
            _replay_append_event(st,sst,dict(t_ms=t_ms,type='milestone',milestone=milestone),s)
            _replay_write_summary(st)
    except Exception:pass

SCH_REF_RE = re.compile(r'\(property "Reference" "([A-Za-z][A-Za-z0-9_]*\d[A-Za-z0-9_]*)"')
_TITLE_BLOCK_RE = re.compile(r'\(title_block(?=[\s)])')
_TITLE_COMMENT4_RE = re.compile(r'\(comment\s+4\s+("(?:\\.|[^"\\])*")\)')
_PAPER_LINE_RE = re.compile(r'^[ \t]*\(paper\b[^\r\n]*\)[ \t]*(\r?\n)', re.M)

def _sexpr_quote(value):
    return '"'+value.replace('\\','\\\\').replace('"','\\"')+'"'

def _sexpr_block(text,start):
    depth=0; quoted=False; escaped=False
    for index in range(start,len(text)):
        ch=text[index]
        if quoted:
            if escaped:escaped=False
            elif ch=='\\':escaped=True
            elif ch=='"':quoted=False
        elif ch=='"':quoted=True
        elif ch=='(':depth+=1
        elif ch==')':
            depth-=1
            if depth==0:return text[start:index+1],index+1
    return None

def stamp_title_block(path,model,effort):
    """Write model and reasoning effort into title-block comment 4."""
    if not isinstance(model,str) or not model or not isinstance(effort,str) or not effort:return False
    try:
        text=Path(path).read_bytes().decode('utf-8')
    except (OSError,UnicodeDecodeError):return False
    nl='\r\n' if '\r\n' in text[:4096] else '\n'
    line=f'(comment 4 {_sexpr_quote(f"Model: {model} | Effort: {effort}")})'
    found=_TITLE_BLOCK_RE.search(text)
    if found:
        block=_sexpr_block(text,found.start())
        if not block:return False
        body,end=block
        if _TITLE_COMMENT4_RE.search(body):
            updated=_TITLE_COMMENT4_RE.sub(lambda _:line,body,count=1)
        else:
            at=body.rfind('\n')
            updated=body[:at]+nl+'\t\t'+line+body[at:] if at!=-1 else body[:-1]+' '+line+')'
        new_text=text[:found.start()]+updated+text[end:]
    else:
        block=f'(title_block{nl}\t\t{line}{nl}\t)'
        paper=_PAPER_LINE_RE.search(text)
        if paper:
            new_text=text[:paper.end()]+block+nl+text[paper.end():]
        else:
            root=re.search(r'\(kicad_sch\b[^\r\n]*(\r?\n)',text)
            if not root:return False
            new_text=text[:root.end()]+block+nl+text[root.end():]
    if new_text==text:return False
    try:Path(path).write_bytes(new_text.encode('utf-8'))
    except OSError:return False
    return True

def schematic_part_count(raw):
    return len(set(SCH_REF_RE.findall(raw)))

def render_loop(folder,review,s,done):
    stamps={}
    project=lane_project(s)
    j=lane_judge(s)
    if not project or not j:return
    while True:
        final=done.is_set()
        final_kinds={}
        for k in ['sch','pcb']:
            try:
                path=folder/f'{project}.kicad_{k}'
                stamp=path.stat().st_mtime_ns
                if not final and stamps.get(k)==stamp:continue
                raw=path.read_text('utf-8')
                if k=='sch':
                    s['parts']=schematic_part_count(raw)
                else:
                    s['footprints']=len(re.findall(r'(?m)^\s*\(footprint\s+"',raw))
                ok=bool(j.preview(CLI,folder,review,k,project=project))
                if ok:
                    s[k]=time.time_ns()//1000000
                    _replay_capture_preview(review,k,s)
                else:s[k]=0
                if k=='sch' and not final and s.get('parts'):
                    try:s['nets']=j.netlist(CLI,folder,review,project=project)['nets']
                    except Exception:s['nets']=None
                stamps[k]=stamp
                if final:
                    meta=_load_preview_views(review).get(k) if ok else None
                    final_kinds[k]=dict(ok=True,token=meta.get('png_sha256')) if meta else dict(ok=False,token=None,reason='invalid_preview')
            except Exception as e:
                if final:
                    final_kinds[k]=dict(ok=False,token=None,reason=type(e).__name__)
                    event(s,'预览失败 '+k+' '+type(e).__name__)
        if final:
            try:_write_preview_final(review,final_kinds)
            except Exception:pass
            return
        done.wait(10)

def consume_diagnostics(stream,s,review):
    # Per-response usage is separate from the cumulative turn.completed billing counters.
    try:
        with (review/'codex.log').open('wb') as log:
            for line in stream:
                if b'codex_otel.trace_safe:' not in line:
                    log.write(line)
                    log.flush()
                    continue
                if b'event.kind=response.completed ' not in line:continue
                fields=dict(re.findall(rb'\b(input|output)_token_count=(\d{1,16})(?=\s|$)',line))
                if len(fields)!=2:continue
                inp,out=int(fields[b'input']),int(fields[b'output'])
                if not inp or not _valid_tok_num(inp+out):continue
                s['context_usage']=dict(input=inp,output=out,responses=s.get('context_usage',{}).get('responses',0)+1)
    except OSError:
        # A failed log write must not block the child on a full stderr pipe.
        for _ in stream:pass

def consume(p,s,review):
    failed_ids,trunc_ids=set(),set()
    with (review/'events.txt').open('w',encoding='utf-8') as log:
        for line in p.stdout:
            try:e=json.loads(line)
            except ValueError:continue
            t=e.get('type')
            i=e.get('item',{})
            if i.get('type')=='mcp_tool_call':
                tool=i.get('tool','') if isinstance(i.get('tool'),str) else ''
                if t=='item.started':
                    s['calls']+=1
                    event(s,tool)
                    s['status']=('PCB 设计' if tool.startswith(('pcb_','route_')) else '原理图设计' if tool.startswith('sch_')
                                 else '仿真分析' if tool.startswith(('sim_','si_','pdn_','thermal_')) else '检查中' if tool in ('run_erc','run_drc') else '执行中')
                    print(s['seconds'],tool,file=log,flush=True)
                elif t!='item.started' and (i.get('error') or i.get('status')=='failed' or t=='item.failed' or (t=='item.completed' and _tool_result_failed(i))):
                    iid=i.get('id') if type(i.get('id')) in (str,int) else None
                    key=iid if iid is not None else ('anon',s['calls'],tool)
                    if key not in failed_ids:
                        failed_ids.add(key)
                        s['tool_failures']=_int_stat(s.get('tool_failures')) or 0
                        s['tool_failures']+=1
                        kinds=s.get('tool_failure_kinds')
                        if not isinstance(kinds,dict):kinds=s['tool_failure_kinds']={}
                        kind=_tool_error_kind(i.get('error'),i)
                        kinds[kind]=kinds.get(kind,0)+1
                    event(s,tool+' 失败')
                if t in ('item.completed','item.failed') and _result_truncated(i.get('result')):
                    iid=i.get('id') if type(i.get('id')) in (str,int) else None
                    key=iid if iid is not None else ('anon-trunc',s['calls'],tool)
                    if key not in trunc_ids:
                        trunc_ids.add(key)
                        s['truncated_evidence']=(_int_stat(s.get('truncated_evidence')) or 0)+1
                        event(s,tool+' 证据截断')
                if t in ('item.started','item.completed','item.failed'):
                    _replay_tool_event(review,s,t,i)
            elif t=='item.completed' and i.get('type')=='agent_message':
                msg=i.get('text','')
                s['message']=msg[:450]
                print(msg,file=log,flush=True)
            elif t=='turn.started':
                um=_ensure_usage_meta(s)
                um['open_turns']+=1
            elif t=='turn.completed':
                um=_ensure_usage_meta(s)
                if um['open_turns']>0:um['open_turns']-=1
                um['turns']+=1
                u=e.get('usage') if isinstance(e.get('usage'),dict) else {}
                cur=s.setdefault('usage',{})
                for k in USAGE_KEYS:
                    if k in u and not _valid_tok_num(u[k]):um['bad_values']+=1
                in_ok='input_tokens' in u and _valid_tok_num(u['input_tokens'])
                out_ok='output_tokens' in u and _valid_tok_num(u['output_tokens'])
                cache_val_ok='cached_input_tokens' in u and _valid_tok_num(u['cached_input_tokens'])
                cache_pair_ok=bool(in_ok and cache_val_ok and u['cached_input_tokens']<=u['input_tokens'])
                if in_ok and cache_val_ok and u['cached_input_tokens']>u['input_tokens']:um['over_cache']+=1
                reason_present='reasoning_output_tokens' in u and u['reasoning_output_tokens'] is not None
                reason_val_ok=(not reason_present) or _valid_tok_num(u['reasoning_output_tokens'])
                if reason_present and _valid_tok_num(u['reasoning_output_tokens']) and out_ok and u['reasoning_output_tokens']>u['output_tokens']:
                    um['over_reason']+=1
                reason_pair_ok=bool(reason_val_ok and (not reason_present or (out_ok and u['reasoning_output_tokens']<=u['output_tokens'])))
                if in_ok and out_ok and cache_pair_ok and reason_pair_ok:um['reported_turns']+=1
                if not (in_ok and out_ok):um['missing_core']+=1
                if not cache_val_ok:um['missing_cached']+=1
                if in_ok:cur['input_tokens']=cur.get('input_tokens',0)+u['input_tokens']
                if cache_pair_ok:cur['cached_input_tokens']=cur.get('cached_input_tokens',0)+u['cached_input_tokens']
                if out_ok:cur['output_tokens']=cur.get('output_tokens',0)+u['output_tokens']
                if reason_present and reason_pair_ok:cur['reasoning_output_tokens']=cur.get('reasoning_output_tokens',0)+u['reasoning_output_tokens']
                if 'cache_write_input_tokens' in u and _valid_tok_num(u['cache_write_input_tokens']):
                    cur['cache_write_input_tokens']=cur.get('cache_write_input_tokens',0)+u['cache_write_input_tokens']
            elif t in ('error','turn.failed'):
                if t=='turn.failed':
                    um=_ensure_usage_meta(s)
                    um['failed_turns']+=1
                    if um['open_turns']>0:um['open_turns']-=1
                msg=str(e.get('message') or (e.get('error') or {}).get('message','运行失败'))
                event(s,'请求异常，详见本轮日志')
                print(msg[:1000],file=log,flush=True)
def bell():
    global start_time
    start_time=time.monotonic()

def lane(index,barrier):
    s=lanes[index]
    folder=run_dir/('A' if index==0 else 'B')
    review=run_dir/(folder.name+'-review')
    project=lane_project(s)
    limit=lane_limit(s)
    j=lane_judge(s)
    proc=api=renderer=None
    done=threading.Event()
    audit_ok=False
    try:
        s['status']='连接独立工程'
        if not project or not j:raise ValueError('赛题或评分版本未注册')
        review.mkdir()
        trio,brief=lane_runtime(s)
        folder.mkdir(parents=True,exist_ok=True)
        for ext,data in trio.items():
            (folder/f'{project}.kicad_{ext}').write_bytes(data)
        stamp_title_block(folder/f'{project}.kicad_sch',s['model'],s['effort'])
        args=command(folder,s['model'],s['effort'])
        api=subprocess.Popen([CLI,'api-server','--socket',folder/'api.sock',folder/f'{project}.kicad_pcb'],
                             cwd=folder,creationflags=HIDE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(80):
            if api.poll() is not None or stop.is_set():raise RuntimeError('KiCad 后台未启动')
            if str(folder/'api.sock') in os.listdir(r'\\.\pipe'):break
            time.sleep(.2)
        subprocess.run([KIPY,SRC/'verify.py',folder,project],cwd=folder,timeout=15,check=True,capture_output=True,creationflags=HIDE)
        s['status']='赛前预检'
        pf_path=review/'preflight.json'
        pf_info=None
        try:
            cp=subprocess.run([KIPY,SRC/'preflight.py',folder,project],cwd=folder,timeout=PREFLIGHT_TIMEOUT,
                              check=True,capture_output=True,creationflags=HIDE)
            if not pf_path.is_file() or pf_path.is_symlink():raise ValueError('缺少 preflight.json')
            raw=json.loads(pf_path.read_text('utf-8'))
            if not isinstance(raw,dict):raise ValueError('preflight.json 不是 JSON 对象')
            pf_info=clean_preflight_info(raw)
            s['preflight']=pf_info
            if raw.get('ok') is not True:raise RuntimeError('preflight ok 非 True')
            if getattr(cp,'returncode',0):raise RuntimeError('preflight 退出码非 0')
        except Exception:
            if pf_info is None:
                try:
                    if pf_path.is_file() and not pf_path.is_symlink():
                        raw=json.loads(pf_path.read_text('utf-8'))
                        pf_info=clean_preflight_info(raw) if isinstance(raw,dict) else None
                except (OSError,ValueError):pf_info=None
            info=dict(pf_info or {},ok=False)
            s['preflight']=info
            round_abort.set()
            series_abort.set()
            event(s,'赛前预检失败，双方中止')
            (review/'preflight-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            barrier.abort()
            raise RuntimeError('赛前预检失败') from None
        if stop.is_set() or round_abort.is_set():
            s['status']='已停止' if stop.is_set() else '启动或运行失败'
            barrier.abort()
            return
        prompt=brief+'\n本轮唯一工程目录为 '+str(folder)
        prompt+=f'\n原理图标题栏（title_block）的 Comment 4 已写入本侧模型与思考强度（Model: {s["model"]} | Effort: {s["effort"]}），请保留，不要覆盖。'
        if not dependency_status()['ngspice']['available']:
            prompt+='\n仿真环境：本机未检测到 ngspice CLI，sim_run_* 与 sim_check_stability 不可用；仅可配置仿真模型/指令并用 export_spice_netlist 导出网表。'
        if lane_task_id(s)=='open-led':
            prompt+='\n评分说明：open-led 裁判另有 DLL 双工况独立验算。'
        s['status']='就绪'
        barrier.wait(timeout=45)
        if stop.is_set() or round_abort.is_set():
            s['status']='已停止' if stop.is_set() else '启动或运行失败'
            if round_abort.is_set() and not stop.is_set():event(s,'对方预检失败，本轮不开赛')
            return
        s['status']='模型启动中'
        env=dict(os.environ,RUST_LOG=os.environ.get('RUST_LOG','error')+',codex_otel.trace_safe=info')
        proc=subprocess.Popen(args+['-'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=folder,creationflags=HIDE,env=env)
        diagnostics=threading.Thread(target=consume_diagnostics,args=(getattr(proc,'stderr',()),s,review),daemon=True)
        diagnostics.start()
        proc.stdin.write(prompt.encode('utf-8'))
        proc.stdin.close()
        reader=threading.Thread(target=consume,args=(proc,s,review))
        reader.start()
        renderer=threading.Thread(target=render_loop,args=(folder,review,s,done))
        renderer.start()
        status='已交卷'
        while proc.poll() is None:
            s['seconds']=int(time.monotonic()-start_time)
            if stop.is_set() or s['seconds']>=limit or api.poll() is not None:
                status='已停止' if stop.is_set() else '已超时' if s['seconds']>=limit else '后台中断'
                kill(proc)
                break
            time.sleep(.25)
        reader.join(timeout=8)
        diagnostics.join(timeout=8)
        if status=='已交卷' and (proc.returncode or not s['calls']):
            status='调用异常'
            event(s,'检查本轮 codex.log 与 events.txt')
        _replay_lane_end(review,s,status)
        s['status']='独立复核中'
        sch_path=folder/f'{project}.kicad_sch'
        try:
            before=sch_path.stat()
            if stamp_title_block(sch_path,s['model'],s['effort']):
                os.utime(sch_path,ns=(before.st_atime_ns,before.st_mtime_ns))
        except OSError:
            pass
        done.set()
        renderer.join()
        board_before=_pcb_sha256(run_dir,folder.name,project)
        try:
            j.audit(CLI,folder,review,s,project=project)
            audit_ok=True
        except Exception:
            (review/'audit-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            event(s,'复核未完成，详见 audit-error.txt')
        board_after=_pcb_sha256(run_dir,folder.name,project)
        try:
            _write_drc_binding(folder,review,run_dir.name,folder.name,project,board_before,board_after,audit_ok)
        except Exception:
            event(s,'定位绑定未建立')
        s['status']=status
    except Exception as e:
        barrier.abort()
        s['status']='已停止' if stop.is_set() else '启动或运行失败'
        event(s,type(e).__name__+' · 查看 error.txt')
        (run_dir/(folder.name+'-error.txt')).write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        done.set()
        _replay_lane_end(review,s,s.get('status'))
        kill(proc)
        kill(api)
        s.setdefault('passed',False)
        score_ok=False
        try:
            if not j:raise RuntimeError('无匹配裁判')
            s['score'],s['score_detail']=j.score(folder,review,s,project=project)
            score_ok=True
        except Exception:
            review.mkdir(parents=True,exist_ok=True)
            (review/'score-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            event(s,'自动评分未完成，详见 score-error.txt')
        ok_all=audit_ok and score_ok and s.get('audit_status')=='complete' and s.get('status')=='已交卷'
        s['audit_status']='complete' if ok_all else 'failed'
        s['passed']=bool(s.get('passed')) if ok_all else False
        reasons=[x for x in s.get('passed_reasons',[]) if isinstance(x,str)] if isinstance(s.get('passed_reasons'),list) else []
        if not ok_all:
            note=f"独立复核未完整完成或非正常交卷（audit_ok={audit_ok}，score_ok={score_ok}，status={s.get('status')}），分数不作为通过依据"
            if note not in reasons:reasons.append(note)
        s['passed_reasons']=reasons
        s.setdefault('task_id',lane_task_id(s))
        s.setdefault('task_version',getattr(j,'task_version',1))
        s['score_version']=SCORE_VERSION
        if project:
            for file in [folder/f'~{project}.kicad_pro.lck',folder.parent/(folder.name+'.catalog.json')]:
                file.unlink(missing_ok=True)

def _create_round_dir(meta,brief_text,total,index=1,series_id=None,pricing_snap=None):
    root=Path(RUNS)
    root_existed=root.exists()
    root.mkdir(parents=True,exist_ok=True)
    folder=root/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    while folder.exists():
        time.sleep(.002)
        folder=root/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    sid=series_id or folder.name
    staging=root/('.staging-'+uuid.uuid4().hex)
    created=False
    try:
        staging.mkdir()
        created=True
        doc={'task':meta,'brief':brief_text,'series':dict(id=sid,index=index,total=total)}
        if pricing_snap is not None:doc['pricing']=pricing_snap
        (staging/'task.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(staging,folder)
        created=False
    except BaseException:
        if created:
            try:shutil.rmtree(staging,ignore_errors=True)
            except Exception:pass
        if not root_existed:
            try:root.rmdir()
            except OSError:pass
        raise
    return folder,sid

def _prepare_next_round(spec,index,cur_pricing=None):
    global run_dir,lanes,round_ctx,start_time
    meta=spec['meta']
    next_lanes=fresh(spec['choices'])
    for s in next_lanes:
        s.update(task_id=meta['id'],task_version=meta.get('task_version',meta.get('version',1)),
                 score_version=meta['score_version'],limit=meta['limit'],project=meta['project'])
    ps_round=prepare_lane_start_pricing(next_lanes,cur_pricing)
    folder,_=_create_round_dir(meta,spec['brief_text'],spec['total'],index=index,series_id=spec['series_id'],pricing_snap=ps_round)
    next_ctx={'dir':folder,'task':meta,'brief':spec['brief_text'],'trio':spec['trio']}
    with publish_lock:
        run_dir=folder
        lanes=next_lanes
        round_ctx=next_ctx
        start_time=None
        round_abort.clear()

def clean_budget_state(v):
    if not isinstance(v,dict):return None
    lim=v.get('limit')
    if not _finite_num_range(lim,0,1e12):return None
    cur=v.get('currency')
    if not isinstance(cur,str) or not cur:return None
    def num(k,d=0):
        x=v.get(k,d)
        return x if _finite_num_range(x,0,1e15) else d
    def icnt(k):
        x=v.get(k,0)
        return x if type(x) is int and x>=0 else 0
    st=v.get('status') if v.get('status') in ('active','paused','stopped','completed') else 'active'
    return dict(limit=lim,currency=cur,spent=round(num('spent'),6),rounds_done=icnt('rounds_done'),
                unpriced_lanes=icnt('unpriced_lanes'),incomplete_lanes=icnt('incomplete_lanes'),
                currency_mismatch=v.get('currency_mismatch') is True,paused=v.get('paused') is True,
                status=st,reason_code=v.get('reason_code') if isinstance(v.get('reason_code'),str) else '',
                reason=(v.get('reason') if isinstance(v.get('reason'),str) else '')[:300])

def lane_spend_for_budget(s,cur_pricing):
    t,ustate,_=usage_summary(s)
    lsnap=clean_lane_snapshot(s.get('pricing_snapshot') if isinstance(s,dict) else None)
    if lsnap:
        has_price=lsnap.get('rates') is not None
        c=lane_cost_from_snap(lsnap,t) if has_price else None
        return c,lsnap['currency'],ustate=='complete',has_price
    model=s.get('model') if isinstance(s,dict) else None
    r,_=_match_rates(model,cur_pricing)
    has_price=r is not None
    c=lane_cost(model,t,cur_pricing) if has_price else None
    return c,cur_pricing.get('currency','¥'),ustate=='complete',has_price

def budget_record_round(bstate,lanes_list,cur_pricing=None):
    if not isinstance(bstate,dict) or bstate.get('limit') is None:return
    cp=cur_pricing if isinstance(cur_pricing,dict) else load_pricing()
    for s in lanes_list:
        c,cur,uok,hprice=lane_spend_for_budget(s,cp)
        if not uok:bstate['incomplete_lanes']=bstate.get('incomplete_lanes',0)+1
        if not hprice:bstate['unpriced_lanes']=bstate.get('unpriced_lanes',0)+1
        if cur!=bstate.get('currency'):bstate['currency_mismatch']=True
        elif c is not None and uok:bstate['spent']=round(bstate.get('spent',0.0)+c,6)
    bstate['rounds_done']=bstate.get('rounds_done',0)+1

def budget_next_decision(bstate,pricing_now,next_models):
    if not isinstance(bstate,dict) or bstate.get('limit') is None:return True,'',''
    bcur=bstate.get('currency')
    pcur=pricing_now.get('currency') if isinstance(pricing_now,dict) else None
    if pcur!=bcur or bstate.get('currency_mismatch'):
        return False,'currency_changed',f'当前单价币种 {pcur} 与预算币种 {bcur} 不一致，无法对照预算，已暂停后续轮次等待显式恢复'
    if bstate.get('unpriced_lanes',0)>0:
        return False,'price_missing','已完成轮次存在无法定价的席位用量，无法核算预算，已暂停后续轮次'
    models=[m for m in (next_models or []) if isinstance(m,str)]
    missing=[m for m in dict.fromkeys(models) if _match_rates(m,pricing_now)[0] is None]
    if missing:
        return False,'price_missing',f'模型 {"、".join(missing[:2])} 未配置可用单价，已设金额预算，禁止启动后续收费轮'
    if bstate.get('incomplete_lanes',0)>0:
        return False,'usage_incomplete','已完成轮次存在 Token 用量未上报或计量不完整，无法可靠核算预算，已暂停后续轮次'
    lim=bstate.get('limit');spent=bstate.get('spent',0.0)
    if int(round(spent*1e6))>=int(round(lim*1e6)):
        return False,'budget_reached',f'累计快照估算成本 {bcur}{spent:.6f} 已达到预算上限 {bcur}{lim}，未创建下一轮'
    return True,'',''
SERIES_ABORT_STATUS={'启动或运行失败','后台中断','调用异常'}
def series_failure(lanes_list):
    bad=[]
    for side,s in zip('AB',lanes_list):
        if s.get('status') in SERIES_ABORT_STATUS:bad.append(side+' '+s['status'])
        elif s.get('audit_status')=='failed' and s.get('status')!='已停止':bad.append(side+' 复核失败')
    return '、'.join(bad) if bad else None

def race():
    global busy,series_state,series_stop_reason,budget_state
    spec=series_plan if isinstance(series_plan,dict) else None
    total=spec['total'] if spec else 1
    all_done=False
    try:
        series_stop_reason=None
        for idx in range(1,total+1):
            if stop.is_set() or series_abort.is_set():break
            pricing_now=load_pricing()
            if idx>1:
                bstate=budget_state
                if bstate and bstate.get('limit') is not None:
                    next_models=[c.get('model') for c in (spec or {}).get('choices',[]) if isinstance(c,dict)]
                    allow,code,msg=budget_next_decision(bstate,pricing_now,next_models)
                    if not allow:
                        with publish_lock:
                            bstate['paused']=True;bstate['status']='paused'
                            bstate['reason_code']=code;bstate['reason']=msg
                        series_stop_reason=msg
                        break
                try:_prepare_next_round(spec,idx,cur_pricing=pricing_now)
                except Exception:
                    series_stop_reason='后续轮次目录创建失败'
                    break
            with publish_lock:series_state=dict(index=idx,total=total,completed=idx-1)
            barrier=threading.Barrier(2,action=bell)
            workers=[threading.Thread(target=lane,args=(i,barrier)) for i in range(2)]
            for w in workers:w.start()
            for w in workers:w.join()
            abnormal=series_failure(lanes)
            tmp=run_dir/'results.json.tmp'
            tmp.write_text(json.dumps(lanes,ensure_ascii=False,indent=2),encoding='utf8')
            tmp.replace(run_dir/'results.json')
            history_cache['key']=None
            bstate=budget_state
            if bstate and bstate.get('limit') is not None:
                try:budget_record_round(bstate,lanes,pricing_now)
                except Exception:bstate['incomplete_lanes']=bstate.get('incomplete_lanes',0)+1
            try:write_report(run_dir,lanes)
            except Exception:(run_dir/'report-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            with publish_lock:series_state=dict(index=idx,total=total,completed=idx)
            if stop.is_set():
                series_stop_reason='stopped';break
            if series_abort.is_set() or round_abort.is_set() or abnormal:
                series_stop_reason='preflight_failed' if (series_abort.is_set() or round_abort.is_set()) else abnormal
                break
        else:
            all_done=True
    finally:
        bstate=budget_state
        if bstate and bstate.get('limit') is not None and bstate.get('status')=='active':
            bstate['status']='completed' if all_done else 'stopped'
        with publish_lock:busy=False
TERMINAL_STATUS={'已交卷','已超时','已停止','调用异常','后台中断','启动或运行失败'}
EXCEPTION_STATUS={'调用异常','后台中断','启动或运行失败'}

def _clean_score(v):
    return v if _valid_score(v) else None

def _rule_ver(s,key):
    v=s.get(key) if isinstance(s,dict) else None
    return v if type(v) is int and v>0 else None

def _evidence_valid(s,score):
    return (isinstance(s.get('passed'),bool)
            and all(type(s.get(k)) is int and s[k]>=0 for k in ('erc','drc','open','parity'))
            and _valid_score(score))

def _archive_lane(s):
    if not isinstance(s,dict):return True
    if lane_task(s) is not None:return False
    if 'task_id' not in s and s.get('status') not in TERMINAL_STATUS:return False
    return True

def _audit_status(s,score):
    if _archive_lane(s):return 'archive'
    if 'audit_status' not in s:
        return 'complete' if _evidence_valid(s,score) else 'failed'
    st=s.get('audit_status')
    if st=='pending':return st
    return 'complete' if st=='complete' and _evidence_valid(s,score) else 'failed'

def _sha256_file(path):
    try:
        h=hashlib.sha256()
        with Path(path).open('rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        return h.hexdigest()
    except OSError:return None

def _png_size(data):
    if len(data)<24 or data[:8]!=b'\x89PNG\r\n\x1a\n' or data[12:16]!=b'IHDR':return None
    w,h=int.from_bytes(data[16:20],'big'),int.from_bytes(data[20:24],'big')
    return (w,h) if w>0 and h>0 else None

def _atomic_json(path,data):
    path=Path(path);tmp=path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(path)

def _pcb_sha256(folder,side,project):
    if not isinstance(project,str) or not tasks.PROJECT_RE.fullmatch(project):return None
    f=_round_file(folder,f'{side}/{project}.kicad_pcb')
    return _sha256_file(f) if f else None

def _preview_meta_valid(kind,m,raw):
    fin=lambda v:isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
    if not isinstance(m,dict) or m.get('v')!=VIEW_VERSION or m.get('kind')!=kind:return False
    if not (fin(m.get('k')) and m['k']>0 and fin(m.get('ox')) and fin(m.get('oy'))):return False
    w,h=m.get('w'),m.get('h')
    if not (type(w) is int and w>0 and type(h) is int and h>0):return False
    if m.get('png_sha256')!=hashlib.sha256(raw).hexdigest() or m.get('png_bytes')!=len(raw):return False
    if _png_size(raw)!=(w,h):return False
    f=m.get('focus')
    if not (isinstance(f,list) and len(f)==4 and all(fin(v) for v in f) and f[2]>0 and f[3]>0):return False
    if f[0]<0 or f[1]<0 or f[0]+f[2]>w+0.5 or f[1]+f[3]>h+0.5:return False
    crop=m.get('crop')
    if crop is not None and not (isinstance(crop,list) and len(crop)==4 and all(fin(v) for v in crop)):return False
    layers=m.get('layers')
    if layers is not None and not (isinstance(layers,list) and layers and all(isinstance(v,str) and v for v in layers)):return False
    board=m.get('board')
    if board is not None and not (isinstance(board,list) and len(board)==4 and all(fin(v) for v in board)):return False
    bs=m.get('board_sha256')
    if bs is not None and not (isinstance(bs,str) and re.fullmatch(r'[0-9a-f]{64}',bs)):return False
    return True

def _read_preview_view(review,kind):
    base=Path(review)
    sf=base/f'{kind}.view.json';pf=base/f'{kind}.png'
    if sf.is_symlink() or pf.is_symlink():return None,None
    try:raw=pf.read_bytes()
    except OSError:return None,None
    try:m=json.loads(sf.read_text('utf-8'))
    except (OSError,UnicodeError,ValueError):return raw,None
    return raw,(m if _preview_meta_valid(kind,m,raw) else None)

def _load_preview_views(review):
    out={}
    if not review:return out
    for kind in ('sch','pcb'):
        _,m=_read_preview_view(review,kind)
        if m:out[kind]=m
    return out

def _write_preview_final(review,kinds):
    data=dict(v=1,kinds=kinds)
    _atomic_json(Path(review)/'preview.final.json',data)
    return data

def _write_drc_binding(folder,review,run,side,project,board_before,board_after,audit_ok=True):
    review=Path(review)
    try:
        final=json.loads((review/'preview.final.json').read_text('utf-8'))
    except (OSError,UnicodeError,ValueError):final=None
    kinds=final.get('kinds') if isinstance(final,dict) and final.get('v')==1 and isinstance(final.get('kinds'),dict) else {}
    pcb_final=kinds.get('pcb') if isinstance(kinds.get('pcb'),dict) else None
    meta=_load_preview_views(review).get('pcb')
    drc_path=review/'drc.json'
    drc_sha=None if drc_path.is_symlink() else _sha256_file(drc_path)
    reason=''
    if not audit_ok:reason='audit_failed'
    elif pcb_final is None:reason='preview_missing'
    elif pcb_final.get('ok') is not True:reason='preview_failed'
    elif not meta:reason='preview_invalid'
    elif pcb_final.get('token')!=meta.get('png_sha256'):reason='preview_changed'
    elif not isinstance(board_before,str) or not board_before:reason='board_missing'
    elif meta.get('board_sha256')!=board_before:reason='board_changed_before_audit'
    elif board_after!=board_before:reason='board_changed_during_audit'
    elif not drc_sha:reason='report_missing'
    record=dict(v=1,run=run,side=side,project=project,kind='pcb',preview_v=VIEW_VERSION,
                png_sha256=meta.get('png_sha256') if meta else None,
                board_sha256=board_after if not reason else (board_before or board_after),
                board_sha256_before=board_before,board_sha256_after=board_after,
                drc_sha256=drc_sha,ok=not reason,reason=reason)
    _atomic_json(review/'drc.binding.json',record)
    return record

def _validate_drc_binding(folder,run,side,raw,meta=None):
    if meta is None:meta=_load_preview_views(Path(folder)/(side+'-review')).get('pcb')
    token=meta.get('png_sha256') if meta else None
    bfile=_round_file(folder,f'{side}-review/drc.binding.json')
    if not bfile:return False,'missing_binding',token
    try:b=json.loads(bfile.read_text('utf-8'),parse_constant=_reject_json_constant)
    except (OSError,UnicodeError,ValueError):return False,'binding_invalid',token
    if not isinstance(b,dict) or b.get('v')!=1 or b.get('run')!=run or b.get('side')!=side or b.get('kind')!='pcb':
        return False,'binding_mismatch',token
    if b.get('ok') is not True:
        reason=b.get('reason')
        return False,(reason if isinstance(reason,str) and reason else 'binding_failed'),token
    if b.get('preview_v')!=VIEW_VERSION:return False,'preview_version',token
    if b.get('drc_sha256')!=hashlib.sha256(raw).hexdigest():return False,'report_changed',token
    if not meta:return False,'preview_invalid',token
    if b.get('png_sha256')!=meta.get('png_sha256') or not b.get('board_sha256') or b.get('board_sha256')!=meta.get('board_sha256'):
        return False,'preview_changed',token
    project=b.get('project')
    if not isinstance(project,str) or not tasks.PROJECT_RE.fullmatch(project):return False,'binding_mismatch',token
    if _pcb_sha256(folder,side,project)!=b.get('board_sha256'):return False,'board_changed',token
    return True,'',token

def _drc_report_state(review):
    if not review:return {'available':False,'sig':None}
    f=Path(review)/'drc.json'
    if f.is_symlink() or not f.is_file():return {'available':False,'sig':None}
    sig=_sha256_file(f)
    return {'available':sig is not None,'sig':sig}

def _drc_binding_state(review):
    if not review:return {'available':False,'sig':None}
    f=Path(review)/'drc.binding.json'
    try:
        if f.is_symlink() or not f.is_file():return {'available':False,'sig':None}
        st=f.stat()
        return {'available':True,'sig':f'{st.st_mtime_ns:x}:{st.st_size:x}'}
    except OSError:return {'available':False,'sig':None}

def _preview_token(split):
    vals=parse_qs(split.query,keep_blank_values=True).get('pv')
    if vals is None:return None,True
    return (vals[0] if len(vals)==1 else None),len(vals)==1

def state_lane(s,pricing,review=None):
    t,ustate,ureason=usage_summary(s)
    sv=_rule_ver(s,'score_version')
    archive=_archive_lane(s)
    audit=_audit_status(s,s.get('score'))
    preasons=[] if archive else ([x for x in s.get('passed_reasons',[]) if isinstance(x,str)] if isinstance(s.get('passed_reasons'),list) else [])
    lane_snap=clean_lane_snapshot(s.get('pricing_snapshot')) or (lane_snapshot_for(Path(review).parent,s) if review else None)
    score=_clean_score(s.get('score'))
    out=dict(s,task_id=lane_task_id(s),limit=lane_limit(s),score=score,
             raw_score=None if archive else _clean_score(s.get('raw_score')),audit_status=audit,tokens=t,
             usage_state=ustate,usage_complete=ustate=='complete',usage_reason=ureason,
             preflight=clean_preflight_info(s.get('preflight')),
             score_detail=[] if archive else (s.get('score_detail') if isinstance(s.get('score_detail'),list) else []),
             groups=groups_of(s.get('score_detail'),None if archive else sv),
             score_caps=[] if archive else (s.get('score_caps') if isinstance(s.get('score_caps'),list) else []),
             functional_checks=[] if archive else (s.get('functional_checks') if isinstance(s.get('functional_checks'),list) else []),
             passed_reasons=preasons,
             rule_status=None if archive else (s.get('rule_status') if isinstance(s.get('rule_status'),str) else None),
             score_version=sv,task_version=_rule_ver(s,'task_version'),
             passed=None if archive else s.get('passed'),
             archive_only=archive,score_counted=bool(not archive and audit=='complete' and s.get('status')=='已交卷' and _valid_score(score)),
             archive_reason=('旧版/无版本/非法评分版本，仅作不可计分历史档案' if archive else None),
             **clean_evidence_stats(s))
    out.pop('mode',None)
    out.update(_cost_fields(s,t,ustate,ureason,pricing,lane_snap))
    out.pop('usage_meta',None)
    views=_load_preview_views(review) if review else {}
    if views:out['previews']=views
    if review is not None:
        out['drc_report']=_drc_report_state(review)
        out['drc_binding']=_drc_binding_state(review)
        rep=replay_round_status(Path(review).parent)
        if rep is not None:out['replay']=rep
    return out


def history_lane(folder,side,s,pricing):
    archive=_archive_lane(s)
    if archive:
        sc=s.get('score') if _valid_score(s.get('score')) else None
        det=[]
    else:
        try:sc,det=ensure_score(folder,side,s)
        except Exception:
            sc=s.get('score') if isinstance(s.get('score'),(int,float)) else None
            det=s.get('score_detail') if isinstance(s.get('score_detail'),list) else []
    t,ustate,ureason=usage_summary(s)
    lane_snap=lane_snapshot_for(folder,s)
    sv=_rule_ver(s,'score_version')
    audit=_audit_status(s,sc)
    preasons=[] if archive else ([x for x in s.get('passed_reasons',[]) if isinstance(x,str)] if isinstance(s.get('passed_reasons'),list) else [])
    return dict(model=s.get('model'),effort=s.get('effort','high'),status=s.get('status'),task_id=lane_task_id(s),
                task_version=_rule_ver(s,'task_version'),score_version=sv,limit=lane_limit(s),
                score=_clean_score(sc),raw_score=None if archive else _clean_score(s.get('raw_score')),
                score_caps=[] if archive else (s.get('score_caps') if isinstance(s.get('score_caps'),list) else []),
                functional_checks=[] if archive else (s.get('functional_checks') if isinstance(s.get('functional_checks'),list) else []),
                passed_reasons=preasons,
                rule_status=None if archive else (s.get('rule_status') if isinstance(s.get('rule_status'),str) else None),
                core_status=None if archive else s.get('core_status'),
                scope_note=None if archive else (s.get('scope_note') if isinstance(s.get('scope_note'),str) else None),
                simulation=None if archive or not isinstance(s.get('simulation'),dict) else s.get('simulation'),
                passed=None if archive else (s.get('passed') if isinstance(s.get('passed'),bool) else None),audit_status=audit,
                seconds=s.get('seconds') or 0,calls=s.get('calls') or 0,
                nets=s.get('nets'),erc=s.get('erc'),drc=s.get('drc'),open=s.get('open'),parity=s.get('parity'),
                preflight=clean_preflight_info(s.get('preflight')),
                tokens=t,usage_state=ustate,usage_complete=ustate=='complete',usage_reason=ureason,
                archive_only=archive,score_counted=bool(not archive and audit=='complete' and s.get('status')=='已交卷' and _valid_score(sc)),
                archive_reason=('旧版/无版本/非法评分版本，仅作不可计分历史档案' if archive else None),
                **_cost_fields(s,t,ustate,ureason,pricing,lane_snap),groups=groups_of(det,None if archive else sv),**clean_evidence_stats(s))


OUTCOME_VERSION=2

def round_outcome(views):
    if not views or len(views)!=2:return None
    a,b=views
    mirror=a.get('model')==b.get('model') and a.get('effort')==b.get('effort')
    def make(reason,winner,leader,counted,note):
        return dict(outcome_version=OUTCOME_VERSION,reason=reason,winner=winner,leader=leader,
                    counted=counted,mirror=mirror,note=note)
    if any(v.get('archive_only') for v in views):
        return make('unscored',None,None,False,'存在旧版/无版本/非法评分版本历史档案，不可计分，无法判胜')
    for v in views:
        if v.get('status') not in TERMINAL_STATUS or v.get('audit_status')=='pending':return None
    not_sub=[f"{side} 组{v.get('status')}" for side,v in zip('AB',views) if v.get('status')!='已交卷']
    if not_sub:
        return make('incomplete',None,None,False,'、'.join(not_sub)+'，保留已有分项，不计正式胜负')
    invalid=[side for side,v in zip('AB',views) if v.get('audit_status')!='complete' or not _evidence_valid(v,v.get('score'))]
    task_invalid=lane_task(a) is None or lane_task(b) is None
    id_mismatch=a.get('task_id')!=b.get('task_id') or a.get('task_id') is None
    tv_a,tv_b=_rule_ver(a,'task_version'),_rule_ver(b,'task_version')
    sv_a,sv_b=_rule_ver(a,'score_version'),_rule_ver(b,'score_version')
    tv_mismatch=tv_a is None or tv_b is None or tv_a!=tv_b
    sv_mismatch=sv_a!=SCORE_VERSION or sv_b!=SCORE_VERSION or sv_a!=sv_b
    lim_mismatch=lane_limit(a)!=lane_limit(b)
    if invalid or task_invalid or id_mismatch or tv_mismatch or sv_mismatch or lim_mismatch:
        detail=('赛题未注册或版本/裁判不匹配' if task_invalid else '两侧赛题不一致' if id_mismatch else '两侧赛题版本不一致' if tv_mismatch else
                '两侧评分版本不一致' if sv_mismatch else '两侧时限不一致' if lim_mismatch else
                f"{invalid[0]} 组复核证据缺失或分数无效")
        return make('unverified',None,None,False,f'复核不完整，无法判胜（{detail}），不计正式胜负')
    if mirror:return make('mirror',None,None,False,'镜像测试，仅作对照，不计正式胜负')
    sa,sb=a['score'],b['score']
    if not a['passed'] and not b['passed']:
        if sa>sb:return make('both_failed',None,'A',False,'双方未通过，A 组分项领先，不计正式胜负')
        if sb>sa:return make('both_failed',None,'B',False,'双方未通过，B 组分项领先，不计正式胜负')
        return make('both_failed',None,None,False,f'双方未通过且同分（{_clean_num(sa)} 分），不计正式胜负')
    if a['passed']!=b['passed']:
        w='A' if a['passed'] else 'B'
        return make('only_pass',w,w,True,f'{w} 组通过硬门槛，通过方胜（另一方未通过），计入正式战绩')
    if sa!=sb:
        w='A' if sa>sb else 'B'
        return make('higher_score',w,w,True,f'双方通过，{w} 组质量分更高（{sa} 比 {sb} 分），计入正式战绩')
    return make('draw','tie',None,True,f'双方通过且同分（{_clean_num(sa)} 分），正式平局，计入战绩')

class RoundReviewError(Exception):
    def __init__(self,message,code=404):
        super().__init__(message);self.message=message;self.code=code

def _read_round_results(folder):
    f=folder/'results.json'
    if f.is_symlink():raise RoundReviewError('轮次结果损坏（results.json 不可读取）',422)
    if not f.exists():raise RoundReviewError('轮次结果缺失（results.json 不存在）',404)
    if not f.is_file() or f.resolve()!=folder.resolve()/'results.json':
        raise RoundReviewError('轮次结果损坏（results.json 路径无效）',422)
    try:saved=json.loads(f.read_text('utf-8'))
    except (OSError,UnicodeError,ValueError):raise RoundReviewError('轮次结果损坏（results.json 无法解析）',422)
    if not (isinstance(saved,list) and len(saved)==2 and all(map(valid_result,saved))):
        raise RoundReviewError('轮次结果损坏（需包含 A/B 两条有效记录）',422)
    return saved

def _read_round_snapshot(folder):
    f=folder/'task.json'
    if f.is_symlink():raise RoundReviewError('题目快照损坏（task.json 不可读取）',422)
    if not f.exists():return None
    if not f.is_file() or f.resolve()!=folder.resolve()/'task.json':
        raise RoundReviewError('题目快照损坏（task.json 路径无效）',422)
    try:doc=json.loads(f.read_text('utf-8'))
    except (OSError,UnicodeError,ValueError):raise RoundReviewError('题目快照损坏（task.json 无法解析）',422)
    if _snapshot_parts(doc) is None:
        raise RoundReviewError('题目快照损坏（task.json 缺少有效题目或题面）',422)
    if doc.get('series') is not None and _clean_series(doc.get('series')) is None:
        raise RoundReviewError('题目快照损坏（重复对测信息无效）',422)
    return doc

def _reject_json_constant(v):
    raise ValueError('非有限数值')

def _clean_score_detail(items):
    out=[]
    for it in items[:500] if isinstance(items,list) else []:
        if not isinstance(it,dict):continue
        g,n,got,mx=it.get('group'),it.get('name'),it.get('got'),it.get('max')
        if not isinstance(g,str) or not isinstance(n,str) or not _valid_num(got) or not _valid_num(mx) or mx<=0:continue
        note=it.get('note')
        out.append(dict(group=g,name=n,got=_clean_num(got),max=_clean_num(mx),ok=it.get('ok') is True,
                        note=note if isinstance(note,str) else ''))
    return out

def _round_openable(name):
    folder=round_folder(name)
    if not folder:return False
    try:_read_round_results(folder);_read_round_snapshot(folder);return True
    except RoundReviewError:return False

def _round_neighbors(run):
    try:names=sorted(p.name for p in RUNS.iterdir()
                     if p.is_dir() and re.fullmatch(RUN_ID,p.name) and round_folder(p.name))
    except OSError:names=[]
    if run not in names:return dict(older=None,newer=None)
    idx=names.index(run)
    older=next((n for n in reversed(names[:idx]) if _round_openable(n)),None)
    newer=next((n for n in names[idx+1:] if _round_openable(n)),None)
    return dict(older=older,newer=newer)

def round_review(run):
    if not isinstance(run,str) or not re.fullmatch(RUN_ID,run):raise RoundReviewError('轮次编号或路径无效',404)
    folder=round_folder(run)
    if not folder:raise RoundReviewError('轮次不存在',404)
    saved=_read_round_results(folder)
    snapshot=_read_round_snapshot(folder)
    pricing={'currency':'¥','models':{}}
    views=[]
    for side,s in zip('AB',saved):
        v=history_lane(folder,side,s,pricing)
        if v.get('archive_only'):
            det=[]
        else:
            try:_,det=ensure_score(folder,side,s)
            except Exception:det=s.get('score_detail') if isinstance(s.get('score_detail'),list) else []
        detail=_clean_score_detail(det)
        v['score_detail']=detail
        present={it['group'] for it in detail}
        v['groups']={g:([v['groups'][g][0],v['groups'][g][1]] if g in present else [None,v['groups'][g][1]])
                     for g in v['groups']}
        metas=_load_preview_views(folder/(side+'-review'))
        pv={}
        for kind in ('sch','pcb'):
            image=_round_file(folder,f'{side}-review/{kind}.png')
            pv[kind]=dict(available=bool(image),meta=metas.get(kind) if image else None)
        v['previews']=pv
        views.append(v)
    outcome=round_outcome(views)
    if outcome is None:
        mirror=views[0]['model']==views[1]['model'] and views[0].get('effort')==views[1].get('effort')
        outcome=dict(outcome_version=OUTCOME_VERSION,reason='pending',winner=None,leader=None,counted=False,
                     mirror=mirror,note='复核未结束，暂不判胜')
    tmeta=round_task(folder,saved)
    neighbors=_round_neighbors(run)
    used={v['model'] for v in views if isinstance(v.get('model'),str)}
    models={k:OPTIONS[k] for k in used if k in OPTIONS}
    out=dict(run=run,task=tmeta,brief=snapshot['brief'] if snapshot else None,snapshot=snapshot is not None,
                series=round_series(folder),legacy=any(v.get('archive_only') for v in views),
                archive_only=any(v.get('archive_only') for v in views),
                lanes=views,outcome=outcome,models=models,neighbors=neighbors)
    rep=replay_round_status(folder)
    if rep is not None:out['replay']=rep
    return out

def round_drc_report(run,side):
    if not isinstance(run,str) or not re.fullmatch(RUN_ID,run):raise RoundReviewError('轮次不存在或编号无效',404)
    folder=round_folder(run)
    if not folder:raise RoundReviewError('轮次不存在或编号无效',404)
    if side not in ('A','B'):raise RoundReviewError('席位无效，仅支持 A/B',404)
    rel=f'{side}-review/drc.json'
    target=folder/rel
    if target.is_symlink():raise RoundReviewError('DRC 报告路径无效',422)
    if not target.exists():raise RoundReviewError('DRC 报告不存在',404)
    f=_round_file(folder,rel)
    if not f:raise RoundReviewError('DRC 报告路径无效',422)
    try:
        raw=f.read_bytes()
        data=json.loads(raw.decode('utf-8'),parse_constant=_reject_json_constant)
    except (OSError,UnicodeError,ValueError):raise RoundReviewError('DRC 报告损坏（JSON 无法解析）',422)
    try:parsed=parse_drc_report(data)
    except ValueError as e:raise RoundReviewError(f'DRC 报告格式错误（{e}）',422)
    meta=_load_preview_views(folder/(side+'-review')).get('pcb')
    binding_ok,binding_reason,preview_token=_validate_drc_binding(folder,run,side,raw,meta)
    return dict(run=run,side=side,**parsed,binding=dict(ok=binding_ok,reason=binding_reason),preview_token=preview_token)

REPLAY_MAX_FRAME=999999
_REPLAY_INDEX_MAX_BYTES=32*1024*1024
_REPLAY_TOOL_SET=frozenset(TOOLS)
_REPLAY_MILESTONES=frozenset(('first_drc_call','first_drc_pass','submit','stop','timeout'))

def _replay_round_and_dirs(run,side):
    if not isinstance(run,str) or not re.fullmatch(RUN_ID,run):raise RoundReviewError('轮次不存在或编号无效',404)
    folder=round_folder(run)
    if not folder:raise RoundReviewError('轮次不存在',404)
    if not isinstance(side,str) or side not in ('A','B'):raise RoundReviewError('席位无效，仅支持 A/B',404)
    review=folder/(side+'-review')
    rdir=review/'replay'
    try:
        if _is_link_or_junction(review) or _is_link_or_junction(rdir):raise RoundReviewError('回放目录路径无效',422)
        if review.exists() and (not review.is_dir() or not _path_free_of_reparse(review)):raise RoundReviewError('回放目录路径无效',422)
        if rdir.exists() and (not rdir.is_dir() or not _path_free_of_reparse(rdir)):raise RoundReviewError('回放目录路径无效',422)
        for fn in ('frames.jsonl','events.jsonl'):
            if _is_link_or_junction(rdir/fn):raise RoundReviewError('回放索引路径无效',422)
    except OSError:
        raise RoundReviewError('回放目录路径无效',422)
    return folder,review,rdir

def _is_link_or_junction(p):
    try:
        if Path(p).is_symlink():return True
        isj=getattr(os.path,'isjunction',None)
        return bool(isj and isj(p))
    except OSError:return True

def _path_free_of_reparse(p):
    try:
        p=Path(p)
        if _is_link_or_junction(p):return False
        return os.path.normcase(os.path.realpath(p))==os.path.normcase(os.path.abspath(p))
    except (OSError,ValueError):return False

def _replay_index_read(path,max_bytes,label):
    try:
        p=Path(path)
        if _is_link_or_junction(p):raise RoundReviewError(label+'路径无效',422)
        if not p.exists():return [],True
        if not p.is_file() or not _path_free_of_reparse(p):raise RoundReviewError(label+'路径无效',422)
        if p.stat().st_size>max_bytes:raise RoundReviewError(label+'过大',422)
    except OSError:
        raise RoundReviewError(label+'不可读取',422)
    return read_replay_jsonl(p)

def _replay_validated_frames(folder,side,rdir):
    raw,complete=_replay_index_read(Path(rdir)/'frames.jsonl',_REPLAY_INDEX_MAX_BYTES,'回放帧索引')
    out=[];seen=set()
    for r in raw:
        n=r.get('frame');kind=r.get('kind');t_ms=r.get('t_ms');sha=r.get('sha256');pv=r.get('preview_v')
        if type(n) is not int or n<1 or n>REPLAY_MAX_FRAME or n in seen:continue
        if kind not in ('sch','pcb') or type(t_ms) is not int or t_ms<0 or t_ms>10**12:continue
        if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha):continue
        if type(pv) is not int or pv<=0:continue
        # Only server-derived numbered filename is ever used, never the record's file field.
        pf=_round_file(folder,f'{side}-review/replay/{n:06d}.png')
        if pf is None or not _path_free_of_reparse(pf):continue
        seen.add(n)
        out.append(dict(frame=n,t_ms=t_ms,kind=kind,preview_v=pv,sha256=sha))
    out.sort(key=lambda x:x['frame'])
    return out,complete

def round_replay_index(run,side):
    folder,review,rdir=_replay_round_and_dirs(run,side)
    frames,frames_complete=_replay_validated_frames(folder,side,rdir)
    ev_raw,ev_complete=_replay_index_read(Path(rdir)/'events.jsonl',_REPLAY_INDEX_MAX_BYTES,'回放事件索引')
    ev_clean=[]
    for e in ev_raw:
        t=e.get('t_ms')
        if type(t) is not int or t<0 or t>10**12:continue
        typ=e.get('type')
        if not isinstance(typ,str):continue
        if typ=='tool':
            tool=e.get('tool');st=e.get('status')
            if not isinstance(tool,str) or tool not in _REPLAY_TOOL_SET:continue
            if not isinstance(st,str) or st not in ('started','completed','failed'):continue
            item=dict(t_ms=t,type='tool',tool=tool,status=st)
            if st!='started':
                dur=e.get('duration_ms')
                item['duration_ms']=dur if type(dur) is int and dur>=0 else 0
            ev_clean.append(item)
        elif typ=='milestone':
            ms=e.get('milestone')
            if not isinstance(ms,str) or ms not in _REPLAY_MILESTONES:continue
            item=dict(t_ms=t,type='milestone',milestone=ms)
            if ms.startswith('first_drc_'):item['tool']='run_drc'
            ev_clean.append(item)
    ev_clean.sort(key=lambda x:x['t_ms'])
    ev_clean=ev_clean[:20000]

    summary=replay_round_status(folder)
    side_sum=summary['sides'].get(side) if summary and side in summary['sides'] else None
    try:has_files=(rdir/'frames.jsonl').is_file() or (rdir/'events.jsonl').is_file()
    except OSError:has_files=False
    captured=bool(has_files or side_sum is not None)
    if not captured:frames=[];ev_clean=[]

    def first_ms(name):
        for e in ev_clean:
            if e['type']=='milestone' and e['milestone']==name:return e['t_ms']
        if side_sum is not None and isinstance(side_sum.get(name+'_ms'),int):return side_sum[name+'_ms']
        return None

    submit_ms,stop_ms,timeout_ms=first_ms('submit'),first_ms('stop'),first_ms('timeout')
    saved=None
    try:saved=_read_round_results(folder)
    except RoundReviewError:saved=None
    lane=saved[0 if side=='A' else 1] if saved else {}
    lane_sec=lane.get('seconds') if type(lane.get('seconds')) is int and lane['seconds']>=0 else 0
    legacy_events=[x[:200] for x in lane.get('events',[]) if isinstance(x,str)][:50] if isinstance(lane.get('events'),list) else []
    end_candidates=[f['t_ms'] for f in frames]+[e['t_ms'] for e in ev_clean]+[lane_sec*1000]
    for v in (submit_ms,stop_ms,timeout_ms):
        if type(v) is int:end_candidates.append(v)
    end_ms=max(end_candidates or [0])
    degraded=dict(stopped=bool(summary and summary['stopped']),
                  reason=summary['reason'] if summary else '',
                  message=summary['message'] if summary else '',
                  events_stopped=bool(side_sum and side_sum['events_stopped']),
                  events_reason=side_sum['events_reason'] if side_sum else '')
    return dict(v=1,run=run,side=side,captured=captured,frames=frames,events=ev_clean,
                submit_ms=submit_ms,stop_ms=stop_ms,timeout_ms=timeout_ms,end_ms=end_ms,
                bad_tail=bool(not frames_complete or not ev_complete),degraded=degraded,legacy_events=legacy_events)

def round_replay_frame(run,side,seg):
    folder,review,rdir=_replay_round_and_dirs(run,side)
    if not isinstance(seg,str) or not re.fullmatch(r'\d{1,6}(?:\.png)?',seg):
        raise RoundReviewError('帧号无效',404)
    n=int(seg[:-4] if seg.endswith('.png') else seg)
    if n<1 or n>REPLAY_MAX_FRAME:raise RoundReviewError('帧号无效',404)
    frames,_=_replay_validated_frames(folder,side,rdir)
    entry=next((f for f in frames if f['frame']==n),None)
    if entry is None:raise RoundReviewError('回放帧不存在或未收录',404)
    f=_round_file(folder,f'{side}-review/replay/{n:06d}.png')
    if not f:raise RoundReviewError('回放帧图像不存在',404)
    try:raw=f.read_bytes()
    except OSError:raise RoundReviewError('回放帧图像不可读取',404)
    if _png_size(raw) is None or hashlib.sha256(raw).hexdigest()!=entry['sha256']:
        raise RoundReviewError('回放帧图像损坏或哈希不匹配',422)
    return raw

def round_replay_meta(run):
    if not isinstance(run,str) or not re.fullmatch(RUN_ID,run):raise RoundReviewError('轮次不存在或编号无效',404)
    folder=round_folder(run)
    if not folder:raise RoundReviewError('轮次不存在',404)
    data=round_review(run)
    saved=_read_round_results(folder)
    t={}
    for k in ('id','title','summary','difficulty','level','limit','task_version','version','score_version'):
        v=(data.get('task') or {}).get(k)
        if isinstance(v,(str,int)) and not isinstance(v,bool):t[k]=v
    lanes=[]
    for i,side in enumerate('AB'):
        v=data['lanes'][i]
        pv={}
        for kind in ('sch','pcb'):
            p=v.get('previews',{}).get(kind,{}) if isinstance(v.get('previews'),dict) else {}
            m=p.get('meta') if isinstance(p,dict) else None
            sha=m.get('png_sha256') if isinstance(m,dict) and isinstance(m.get('png_sha256'),str) else None
            pv[kind]=dict(available=bool(isinstance(p,dict) and p.get('available') is True),sha256=sha)
        sev=saved[i].get('events')
        legacy=[x[:200] for x in sev if isinstance(x,str)][:50] if isinstance(sev,list) else []
        lanes.append(dict(side=side,model=v.get('model') if isinstance(v.get('model'),str) else '',
                          effort=v.get('effort') if isinstance(v.get('effort'),str) else '',
                          status=v.get('status') if isinstance(v.get('status'),str) else '',
                          seconds=v.get('seconds') if type(v.get('seconds')) is int else 0,
                          calls=v.get('calls') if type(v.get('calls')) is int else 0,
                          previews=pv,legacy_events=legacy))
    nb=data.get('neighbors') if isinstance(data.get('neighbors'),dict) else {}
    neighbors={k:(nb.get(k) if isinstance(nb.get(k),str) and re.fullmatch(RUN_ID,nb.get(k)) else None) for k in ('older','newer')}
    return dict(v=1,run=run,task=t,legacy=bool(data.get('legacy')),neighbors=neighbors,
                replay=replay_round_status(folder),lanes=lanes)

def _file_sig(path):
    try:
        st=path.stat()
        return (st.st_mtime_ns,st.st_size)
    except OSError:
        return None

REVIEW_DECISIONS=frozenset(('void','model_failure','platform_fault'))

def _ranking_review(folder):
    f=_round_file(folder,'ranking-review.json')
    if not f:return {}
    try:
        with f.open('rb') as fp:raw=fp.read(65537)
        if len(raw)>65536:return {}
        doc=json.loads(raw.decode('utf-8'),parse_constant=_reject_json_constant)
    except (OSError,UnicodeError,ValueError,RecursionError):return {}
    if not isinstance(doc,dict):return {}
    out={}
    for side in ('A','B'):
        item=doc.get(side)
        if not isinstance(item,dict):continue
        dec=item.get('decision');reason=item.get('reason')
        if isinstance(dec,str) and dec in REVIEW_DECISIONS and isinstance(reason,str) and reason.strip():
            out[side]=dec
    return out

def _history_signature():
    items=[str(RUNS.resolve()),str(PRICING_FILE.resolve()),_file_sig(PRICING_FILE)]
    try:files=sorted(RUNS.glob('*/results.json'),key=lambda p:p.parent.name,reverse=True)
    except OSError:files=[]
    for f in files:
        folder=f.parent
        items.append((folder.name,_file_sig(f),_file_sig(folder/'task.json'),_file_sig(folder/'赛后评审.md'),_file_sig(folder/'ranking-review.json'),_file_sig(folder)))
    return tuple(items)

def build_history():
    key=_history_signature()
    with history_cache_lock:
        if history_cache['key']==key and history_cache['data'] is not None:
            return history_cache['data']
        data=_build_history_uncached()
        history_cache['key']=key
        history_cache['data']=data
        return data


def delete_history_round(name):
    if not isinstance(name,str) or not re.fullmatch(RUN_ID,name):
        raise RoundReviewError('轮次编号无效',400)
    folder=round_folder(name)
    if not folder or folder.is_symlink():
        raise RoundReviewError('历史轮次不存在',404)
    target=str(folder.resolve())
    try:
        shutil.rmtree(folder)
    except OSError:
        raise RoundReviewError('删除失败：文件可能正被占用，请稍后重试',500) from None
    with history_cache_lock:
        history_cache['key']=None
        history_cache['data']=None
    score_cache.clear()
    with _REPLAY_LOCK:
        _REPLAY_ROUNDS.pop(target,None)
        _REPLAY_ROUNDS.pop(str(folder),None)
    return target


def summarize_attempt_cost(items,passes,currency):
    items=list(items or [])
    attempts=len(items)
    cost_sum=round(sum(x['cost'] for x in items if isinstance(x.get('cost'),(int,float)) and not isinstance(x.get('cost'),bool)),6)
    bad_u=sum(1 for x in items if not x.get('u_ok'))
    unpriced=sum(1 for x in items if not x.get('has_price'))
    complete=bool(passes>0 and attempts>0 and bad_u==0 and unpriced==0)
    reasons=[]
    if passes<=0:reasons.append('无合格工程（合格工程数为 0，无法计算每个合格工程成本）')
    if bad_u:reasons.append(f'{bad_u} 次尝试 Token 用量未上报或计量不完整，分子不含完整花费')
    if unpriced:reasons.append(f'{unpriced} 次尝试未配置可用单价')
    per_pass=round(cost_sum/passes,6) if complete else None
    return dict(currency=currency,cost=cost_sum,per_pass=per_pass,passes=passes,attempts=attempts,
                complete=complete,reason='' if complete else '；'.join(reasons))
def _build_history_uncached():
    pricing=load_pricing();rounds=[];agg={}
    try:files=sorted(RUNS.glob('*/results.json'),key=lambda p:p.parent.name,reverse=True)
    except OSError:files=[]
    for f in files:
        folder=round_folder(f.parent.name)
        if not folder or f.is_symlink():continue
        try:
            saved=json.loads(f.read_bytes())
            if not (isinstance(saved,list) and len(saved)==2 and all(map(valid_result,saved))):continue
        except (OSError,ValueError):continue
        views=[history_lane(folder,side,s,pricing) for side,s in zip('AB',saved)]
        archive_round=any(v.get('archive_only') for v in views)
        if not archive_round and not (folder/'自动评审.md').is_file():
            try:write_report(folder,saved)
            except Exception:pass
        outcome=round_outcome(views)
        if outcome is None:
            mirror=views[0]['model']==views[1]['model'] and views[0].get('effort')==views[1].get('effort')
            outcome=dict(outcome_version=OUTCOME_VERSION,reason='pending',winner=None,leader=None,counted=False,
                         mirror=mirror,note='复核未结束，暂不判胜')
        snap_doc=_load_snapshot_doc(folder)
        snap=_snapshot_parts(snap_doc)
        if snap:
            tmeta=_meta_of(DEFAULT_TASK)
            tmeta.update({k:v for k,v in snap[0].items() if k in tasks.PUBLIC_FIELDS})
            if type(tmeta.get('limit')) is not int or tmeta['limit']<=0:tmeta['limit']=DEFAULT_LIMIT
        else:
            tmeta=round_task(folder,saved)
        if type(views[0].get('score_version')) is int:tmeta['score_version']=views[0]['score_version']
        rseries=_clean_series(snap_doc.get('series')) if snap_doc else None
        rounds.append(dict(run=folder.name,lanes=views,**outcome,
                           manual=(folder/'赛后评审.md').is_file(),
                           legacy=archive_round,archive_only=archive_round,
                           series=rseries,
                           task_id=views[0]['task_id'],task_version=views[0]['task_version'],
                           score_version=views[0]['score_version'],
                           task_title=tmeta.get('title'),task_difficulty=tmeta.get('difficulty') or '',
                           task_level=tmeta.get('level') or ''))
        review={} if archive_round else _ranking_review(folder)
        for i,v in enumerate(views):
            if archive_round:continue
            key=(v['task_id'],v['task_version'],v['score_version'],v['limit'],v['model'],v['effort'])
            st=agg.setdefault(key,dict(model=v['model'],effort=v['effort'],task_id=v['task_id'],
                task_version=v['task_version'],score_version=v['score_version'],limit=v['limit'],
                task_title=tmeta.get('title'),task_difficulty=tmeta.get('difficulty') or '',task_level=tmeta.get('level') or '',
                rounds=0,valid_lanes=0,passes=0,rank_attempts=0,rank_excluded=0,rank_pending=0,
                stops_pending=0,model_failures=0,wins=0,losses=0,draws=0,timeouts=0,errors=0,
                attr=dict(passed=0,hard_gate_failed=0,timeouts=0,stopped=0,errors=0,audit_incomplete=0,other=0),
                pass_scores=[],pass_seconds=[],
                in_sum=0,cached_sum=0,out_sum=0,metered=0,
                cost_sum=0.0,cost_lanes=0,unpriced_lanes=0,unmetered_lanes=0,tool_fail_sum=0,trunc_sum=0,evid_n=0))
            if 'cpp_now' not in st:st['cpp_now']=[];st['cpp_bands']={};st['miss_snap']=0
            st['rounds']+=1
            if v.get('tool_failures') is not None or v.get('truncated_evidence') is not None:
                st['evid_n']+=1
                st['tool_fail_sum']+=v.get('tool_failures') or 0
                st['trunc_sum']+=v.get('truncated_evidence') or 0
            verified_sub=v['status']=='已交卷' and v.get('audit_status')=='complete'
            if verified_sub:
                st['valid_lanes']+=1
                if v['passed'] is True:
                    st['passes']+=1
                    if _valid_score(v.get('score')):
                        st['pass_scores'].append(v['score'])
                    sec=_valid_seconds(v.get('seconds'))
                    if sec is not None:st['pass_seconds'].append(sec)
            dec=review.get('AB'[i])
            if v['status']=='已停止':
                if dec=='void':st['rank_excluded']+=1
                else:st['rank_attempts']+=1;st['stops_pending']+=1
            elif v['status'] in EXCEPTION_STATUS:
                if dec=='model_failure':st['rank_attempts']+=1;st['model_failures']+=1
                elif dec=='platform_fault' or v['status'] in ('后台中断','启动或运行失败'):st['rank_excluded']+=1
                else:st['rank_pending']+=1
            elif v['status']=='已超时' or verified_sub:st['rank_attempts']+=1
            else:st['rank_pending']+=1
            if verified_sub and v['passed'] is True:st['attr']['passed']+=1
            elif verified_sub:st['attr']['hard_gate_failed']+=1
            elif v['status']=='已超时':st['attr']['timeouts']+=1
            elif v['status']=='已停止':st['attr']['stopped']+=1
            elif v['status'] in EXCEPTION_STATUS:st['attr']['errors']+=1
            elif v.get('audit_status')!='complete':st['attr']['audit_incomplete']+=1
            else:st['attr']['other']+=1
            if v['status']=='已超时':st['timeouts']+=1
            if v['status'] in EXCEPTION_STATUS:st['errors']+=1
            t=v['tokens']
            if t:
                st['in_sum']+=t['input'];st['cached_sum']+=t['cached'];st['out_sum']+=t['output'];st['metered']+=1
                if v['cost'] is not None:st['cost_sum']+=v['cost'];st['cost_lanes']+=1
                else:st['unpriced_lanes']+=1
            else:st['unmetered_lanes']+=1
            u_ok=v.get('usage_state')=='complete'
            st['cpp_now'].append(dict(cost=v.get('cost'),has_price=_match_rates(v['model'],pricing)[0] is not None,u_ok=u_ok))
            lsnap=v.get('pricing_snapshot')
            if isinstance(lsnap,dict) and isinstance(v.get('cost_at_start_currency'),str):
                band=st['cpp_bands'].setdefault(v['cost_at_start_currency'],{'items':[],'passes':0})
                band['items'].append(dict(cost=v.get('cost_at_start'),has_price=lsnap.get('rates') is not None,u_ok=u_ok))
                if verified_sub and v.get('passed') is True:band['passes']+=1
            else:st['miss_snap']+=1
            if outcome['counted']:
                if outcome['winner']==('A' if i==0 else 'B'):st['wins']+=1
                elif outcome['winner']=='tie':st['draws']+=1
                else:st['losses']+=1
    def clean_attempt_num(v):
        if isinstance(v,bool) or not isinstance(v,(int,float)):return None
        try:return v if math.isfinite(v) else None
        except OverflowError:return None
    attempts=[]
    for r in rounds:
        for side,v in zip('AB',r['lanes']):
            if r.get('archive_only') or v.get('archive_only'):continue
            if v.get('score_version')!=SCORE_VERSION or v.get('score_counted') is not True:continue
            model=v.get('model')
            attempts.append(dict(run=r['run'],side=side,model=model,effort=v.get('effort'),
                name=OPTIONS.get(model,{}).get('name') or model,
                task_id=v.get('task_id'),task_version=v.get('task_version'),score_version=v.get('score_version'),limit=v.get('limit'),
                task_title=r.get('task_title'),task_difficulty=r.get('task_difficulty'),task_level=r.get('task_level'),
                score=clean_attempt_num(v.get('score')),passed=v.get('passed') if isinstance(v.get('passed'),bool) else None,
                seconds=_valid_seconds(v.get('seconds')),cost=clean_attempt_num(v.get('cost')),rank=None))
    def group_part(v):
        if v is None:return (True,0,'')
        if isinstance(v,(int,float)) and not isinstance(v,bool):return (False,0,v)
        return (False,1,str(v))
    attempts.sort(key=lambda a:a['side'])
    attempts.sort(key=lambda a:a['run'],reverse=True)
    attempts.sort(key=lambda a:a['seconds'] if a['seconds'] is not None and a['seconds']>0 else float('inf'))
    attempts.sort(key=lambda a:a['score'] if a['score'] is not None else -float('inf'),reverse=True)
    attempts.sort(key=lambda a:a['passed'] is not True)
    attempts.sort(key=lambda a:tuple(group_part(a[k]) for k in ('task_id','task_version','score_version','limit')))
    a_groups={}
    for a in attempts:
        a_groups.setdefault(tuple(a[k] for k in ('task_id','task_version','score_version','limit')),[]).append(a)
    for rows in a_groups.values():
        prev=None;last_rank=0
        for idx,a in enumerate(rows):
            crit=(1 if a['passed'] is True else 0,
                  a['score'] if a['score'] is not None else -float('inf'),
                  a['seconds'] if a['seconds'] is not None and a['seconds']>0 else float('inf'))
            if idx==0 or crit!=prev:last_rank=idx+1
            a['rank']=last_rank;prev=crit
    stats=[]
    for st in agg.values():
        games=st['wins']+st['losses']+st['draws'];m=st['metered'];vl=st['valid_lanes']
        stats.append(dict(model=st['model'],effort=st['effort'],name=OPTIONS.get(st['model'],{}).get('name') or st['model'],
            task_id=st['task_id'],task_version=st['task_version'],score_version=st['score_version'],limit=st['limit'],
            task_title=st['task_title'],task_difficulty=st['task_difficulty'],task_level=st['task_level'],
            rounds=st['rounds'],valid_lanes=vl,sufficient_sample=vl>=3,passes=st['passes'],wins=st['wins'],losses=st['losses'],draws=st['draws'],games=games,
            rank_attempts=st['rank_attempts'],rank_success_rate=st['passes']/st['rank_attempts'] if st['rank_attempts'] else None,
            rank_excluded=st['rank_excluded'],rank_pending=st['rank_pending'],stops_pending=st['stops_pending'],model_failures=st['model_failures'],
            timeouts=st['timeouts'],timeout_rate=round(st['timeouts']/st['rounds'],4) if st['rounds'] else None,
            errors=st['errors'],error_rate=round(st['errors']/st['rounds'],4) if st['rounds'] else None,
            win_rate=round(st['wins']/games,4) if games else None,pass_rate=st['passes']/vl if vl else None,
            success_rate=st['passes']/st['rounds'] if st['rounds'] else None,attribution=dict(st['attr']),
            median_score=_clean_num(statistics.median(st['pass_scores'])) if st['pass_scores'] else None,
            median_seconds=_clean_num(statistics.median(st['pass_seconds'])) if st['pass_seconds'] else None,
            pass_time_n=len(st['pass_seconds']),
            avg_score=round(statistics.fmean(st['pass_scores']),1) if st['pass_scores'] else None,
            best_score=_clean_num(max(st['pass_scores'])) if st['pass_scores'] else None,
            avg_input=round(st['in_sum']/m) if m else None,avg_output=round(st['out_sum']/m) if m else None,
            avg_total=round((st['in_sum']+st['out_sum'])/m) if m else None,
            cache_hit=round(st['cached_sum']/st['in_sum'],4) if st['in_sum'] else None,
            total_cost=round(st['cost_sum'],4) if st['cost_lanes'] else None,
            avg_cost=round(st['cost_sum']/st['cost_lanes'],4) if st['cost_lanes'] else None,
            rank=None,cost_lanes=st['cost_lanes'],unpriced_lanes=st['unpriced_lanes'],unmetered_lanes=st['unmetered_lanes'],
            cost_per_pass=dict(now=summarize_attempt_cost(st['cpp_now'],st['passes'],pricing['currency']),
                               at_start=[summarize_attempt_cost(b['items'],b['passes'],cur) for cur,b in sorted(st['cpp_bands'].items())],
                               missing_snapshot=st['miss_snap']),
            tool_failures=st['tool_fail_sum'] if st['evid_n'] else None,
            truncated_evidence=st['trunc_sum'] if st['evid_n'] else None))
    def rank_crit(s):
        ra=s['rank_attempts']
        return (Fraction(s['passes'],ra) if ra else Fraction(-1,1),
                s['median_score'] if s['median_score'] is not None else -1,
                -s['median_seconds'] if s['median_seconds'] is not None else -float('inf'))
    def sort_key(s):
        return (s['sufficient_sample'],)+rank_crit(s)
    stats.sort(key=sort_key,reverse=True)
    s_groups={}
    for s in stats:
        if s['sufficient_sample']:
            s_groups.setdefault((s['task_id'],s['task_version'],s['score_version'],s['limit']),[]).append(s)
    for rows in s_groups.values():
        prev=None;last_rank=0
        for idx,s in enumerate(rows):
            crit=rank_crit(s)
            if idx==0 or crit!=prev:last_rank=idx+1
            s['rank']=last_rank;prev=crit
    totals=dict(rounds=len(rounds),archive_rounds=sum(1 for r in rounds if r.get('archive_only')),
                input=0,cached=0,output=0,cost=None,cost_lanes=0,unpriced_lanes=0,unmetered_lanes=0)
    cost_sum=0.0
    for r in rounds:
        for v in r['lanes']:
            t=v['tokens']
            if t:
                totals['input']+=t['input'];totals['cached']+=t['cached'];totals['output']+=t['output']
                if v['cost'] is not None:cost_sum+=v['cost'];totals['cost_lanes']+=1
                else:totals['unpriced_lanes']+=1
            else:totals['unmetered_lanes']+=1
    if totals['cost_lanes']:totals['cost']=round(cost_sum,4)
    sc_cur_sums={}
    for r in rounds:
        for v in r['lanes']:
            if isinstance(v.get('cost_at_start'),(int,float)) and isinstance(v.get('cost_at_start_currency'),str):
                cur=v['cost_at_start_currency']
                sc_cur_sums[cur]=sc_cur_sums.get(cur,0.0)+v['cost_at_start']
    totals['cost_at_start_by_currency']={k:round(v,6) for k,v in sorted(sc_cur_sums.items())}
    totals['cache_hit']=round(totals['cached']/totals['input'],4) if totals['input'] else None
    return dict(rounds=rounds,stats=stats,attempts=attempts,totals=totals,pricing=pricing)

def write_report(folder,lanes):
    pricing=load_pricing();cur=pricing['currency']
    meta=round_task(folder,lanes)
    rseries=round_series(folder)
    deps=dependency_status()
    views=[history_lane(folder,side,s,pricing) for side,s in zip('AB',lanes)]
    if any(v.get('archive_only') for v in views):
        return
    outcome=round_outcome(views)
    if outcome is None:
        mirror=views[0]['model']==views[1]['model'] and views[0].get('effort')==views[1].get('effort')
        outcome=dict(outcome_version=OUTCOME_VERSION,reason='pending',winner=None,leader=None,counted=False,
                     mirror=mirror,note='复核未结束，暂不判胜')
    details=[]
    for side,s in zip('AB',lanes):
        try:details.append(ensure_score(folder,side,s)[1])
        except Exception:details.append([])
    md=lambda v:str(v).replace('|','/').replace('\n',' ')
    fmt_cost=lambda c,has_t:(cur+f'{c:.4f}') if c is not None else ('未设单价' if has_t else '无数据')
    wtext={'A':'A 组胜','B':'B 组胜','tie':'平局',None:'无正式胜方'}[outcome['winner']]
    gkeys=list(judge_v2.GROUP_MAX)
    gh=[f"{g}/{judge_v2.GROUP_MAX[g]}" for g in gkeys]
    score_cols=['最终分','原始分']
    hdr=['组','模型','档位','状态','passed']+score_cols+gh+['用时(s)','MCP 调用','输入 Token','缓存 Token','输出 Token','估算成本','工具失败','截断证据']
    note_line='> 本报告按统一 V3 规则生成，保留独立的人工评审记录。六项合计为原始分（raw_score），最终分（score）取原始分与适用上限的最小值；passed 硬门槛独立判定，分数不能替代硬门槛。旧版历史档案不补算、不计分、不覆盖。'
    lines=[f'# 自动评分报告 · {meta["title"]} · {folder.name}','',note_line,'',
           f"- 赛题：{md(meta['title'])}（ID {md(meta['id'])}，题目版本 {meta.get('task_version',meta.get('version',1))}，评分版本 {views[0].get('score_version')}，限时 {meta.get('limit')} 秒）",
           f"- 工具集：完整工具集（白名单 {len(TOOLS)} 项）",
           (f"- 重复对测：第 {rseries['index']} / {rseries['total']} 轮（系列 {rseries['id']}）" if rseries else '- 重复对测：单轮'),'',
           f'- **胜负结论**：{outcome["note"]}',
           f'- **判定标识**：outcome_version={outcome["outcome_version"]}，reason={outcome["reason"]}，正式胜方 {wtext}'+('（计入正式战绩）' if outcome['counted'] else '（不计入正式战绩）'),
           '- **胜负规则**：仅两侧正常交卷且独立复核完整（`audit_status=complete`）才判胜；依次排除未正常交卷、复核证据无效或评分版本不一致、同模型同档位镜像对局；双方均未通过只标分项领先者（`leader`），不产生正式胜方；仅一方通过则通过方胜；双方均通过再比总分，同分为正式平局。',
           '- **战绩口径**：`only_pass`、`higher_score`、`draw` 计入胜-负-平；通过率分母为正常交卷且复核完整的席位（含双失败与镜像），胜率分母为胜-负-平之和。',
           '- **评分边界**：模型文字自报不参与判分。电路与器件核对网表，验证核对 kicad-cli 的 ERC/DRC/图板一致性，可读性与 PCB 布局项按源文件几何与丝印规则自动判定，属可复算代理指标，仍建议人工复核图纸。','',
           '## 总览','', '| '+' | '.join(hdr)+' |', '|'+'|'.join(['---']*len(hdr))+'|']
    for side,v in zip('AB',views):
        g=v['groups'];t=v['tokens']
        passed_text='未确认' if v['audit_status']!='complete' else ('是' if v['passed'] else '否')
        scells=[v['score'],v.get('raw_score') if v.get('raw_score') is not None else '—']
        gcells=[g[k][0] for k in gkeys]
        row=[side,f"`{md(v['model'])}`",v['effort'],v['status'],passed_text]+scells+gcells+[
             v['seconds'],v['calls'],f"{t['input']:,}" if t else '—',f"{t['cached']:,}" if t else '—',f"{t['output']:,}" if t else '—',
             fmt_cost(v['cost'],bool(t)),v['tool_failures'] if v['tool_failures'] is not None else '—',
             v['truncated_evidence'] if v['truncated_evidence'] is not None else '—']
        lines.append('| '+' | '.join(map(str,row))+' |')
    lines+=['','## 赛前预检与脱敏统计','',
            f"- 本机依赖：FreeRouting（{'可用' if deps['freerouting']['available'] else '不可用'}）；ngspice（{'可用' if deps['ngspice']['available'] else '未检测到 CLI，仅仿真配置与网表导出可用（open-led 裁判另有 DLL 双工况验算）'}）。"]
    for side,v in zip('AB',views):
        pf=v.get('preflight')
        policy=lanes[0 if side=='A' else 1].get('truncation_policy')
        if isinstance(policy,dict) and policy.get('mode') in ('bytes','tokens') and type(policy.get('limit')) is int:
            lines.append(f"- {side} 组工具输出截断配置为 {policy['limit']} {policy['mode']}，实际截断以可观察的事件为准。")
        pf_txt=(('通过' if pf.get('ok') else '未通过')+(f"（阶段 {md(pf['stage'])}）" if pf.get('stage') else '')) if pf else '无记录'
        if pf and 'available' in pf:pf_txt+=f"（可用工具 {pf['available']} 项）"
        kinds='、'.join(f'{k} {n}' for k,n in (v.get('tool_failure_kinds') or {}).items()) or '无'
        missing=('，缺失工具：'+md(' '.join(pf.get('missing') or []))) if pf and pf.get('missing') else ''
        lines.append(f"- {side} 组预检：{pf_txt}{missing}；工具失败 {v['tool_failures'] if v['tool_failures'] is not None else '—'}（{kinds}）；证据截断 {v['truncated_evidence'] if v['truncated_evidence'] is not None else '—'}")
    lines+=['- 脱敏口径：工具失败与截断证据仅统计次数、失败类别与预检缺失工具名，不写入原始报错文本、文件路径、参数或工具返回正文。']
    lines+=['','## 分项得分明细','','| 分组 | 评分项 | 满分 | A 得分 | A 判定依据 | B 得分 | B 判定依据 |',
            '|---|---|---:|---:|---|---:|---|']
    da,db=details
    for i in range(max(len(da),len(db))):
        a=da[i] if i<len(da) else {};b=db[i] if i<len(db) else {}
        ref=a or b
        lines.append(f"| {md(ref.get('group',''))} | {md(ref.get('name',''))} | {ref.get('max','')} | {a.get('got','—')} | {md(a.get('note','—'))} | {b.get('got','—')} | {md(b.get('note','—'))} |")
    st_label={'pass':'通过','fail':'失败','unknown':'无法推断'}
    is_chaser=meta.get('id')=='led-chaser'
    lines+=['','## 封顶原因、未通过原因与规则检查','']
    for side,v in zip('AB',views):
        lines.append(f"### {side} 组（评分版本 v{v.get('score_version')}，原始分 {v.get('raw_score')}，最终分 {v.get('score')}）")
        caps=v.get('score_caps') or []
        if caps:
            for c in caps:
                if not isinstance(c,dict):continue
                tag='生效上限' if c.get('effective') else '同时触发但未生效'
                rs='；'.join(md(x) for x in (c.get('reasons') or []))
                ev='；'.join(md(x) for x in (c.get('evidence') or [])[:3])
                lines.append(f"- 上限 {c.get('limit')} 分（{tag}）：{rs}"+(f"；证据：{ev}" if ev else ''))
        else:
            lines.append('- 未触发 49/59/79 分上限。')
        pr=v.get('passed_reasons') or []
        if pr:
            lines.append('- 未通过/未确认原因（passed_reasons）：')
            for reason in pr:lines.append(f'  - {md(reason)}')
        else:
            lines.append('- 硬门槛通过。' if v.get('passed') is True and v.get('audit_status')=='complete' else '- 未保存具体原因。')
        lines.append(f"- 规则检查状态：`{md(v.get('rule_status') or '—')}`，复核状态：`{md(v.get('audit_status'))}`")
    lines+=['',('## 五拍循环与引脚功能核对' if is_chaser else '## 功能规则核对'),'']
    for side,v in zip('AB',views):
        fchecks=v.get('functional_checks') or []
        cyc=next((r for r in fchecks if isinstance(r,dict) and r.get('rule')=='five_step_cycle'),None)
        lines.append(f"### {side} 组"+('五拍推演' if is_chaser else '功能规则'))
        if is_chaser and cyc:
            lines.append(f"- 五拍结论状态：{st_label.get(cyc.get('status'),cyc.get('status'))}；{md(cyc.get('actual',''))}")
        scope=v.get('scope_note') or (judge_v2.SCOPE_NOTE if is_chaser else '按统一 V3 规则核验当前源文件、网表与报告')
        lines.append(f"- 范围说明：{md(scope)}")
        lines+=['','| 规则 | 状态 | 满足 | 期望连接 | 实际连接 | 影响 |','|---|---|---|---|---|---|']
        for r in fchecks:
            if not isinstance(r,dict):continue
            lines.append(f"| {md(r.get('name',''))} | {st_label.get(r.get('status'),r.get('status'))} | {'是' if r.get('ok') else '否'} | {md(r.get('expected',''))} | {md(r.get('actual',''))} | {md(r.get('impact',''))} |")
        lines.append('')
    lines+=['','## Token 与成本口径','',
            '- `turn.completed` 累计上报 `input_tokens`（已含缓存输入）与 `output_tokens`（已含推理输出）；进程在回合结束前被停止时 CLI 不上报用量，显示为无数据而非 0。',
            '- 估算公式：`((输入 - 缓存) × 输入单价 + 缓存 × 缓存单价 + 输出 × 输出单价) / 1,000,000`。缓存单价未填时按输入单价计。',
            '- 成本按生成报告时的 `pricing.json` 单价估算，仅代表 Token 折算参考，不等同于本地代理或订阅账单；页面与 `/history` 会按最新单价重算历史成本。']
    for side,v in zip('AB',views):
        rates=pricing.get('models',{}).get(v['model']) or pricing.get('default')
        lines.append(f"- {side} 组 `{v['model']}` 适用单价："+(f"输入 {rates['input']}、缓存 {rates.get('cached',rates['input'])}、输出 {rates['output']}（{cur}/1M Tokens）" if rates else '未配置'))
    lines.append('- 开赛单价快照（当时估算固定，改价不影响）与现价重算分列；快照记录在 task.json 的 pricing 与各席 results.json 的 pricing_snapshot，缺快照旧轮只按现价重算。')
    for side,v in zip('AB',views):
        scv=v.get('cost_at_start')
        sc_txt=((v.get('cost_at_start_currency') or '')+format(scv,'.4f')) if isinstance(scv,(int,float)) else ('未知（'+str(v.get('cost_at_start_reason') or '无快照')+'）')
        cv=v.get('cost')
        c_txt=(cur+format(cv,'.4f')) if isinstance(cv,(int,float)) else '未知'
        lines.append('- '+side+' 组成本对照：当时估算 '+sc_txt+'；按当前价格重算 '+c_txt+'（用量状态 '+str(v.get('usage_state','未知'))+'）。')
    (folder/'自动评审.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def files_for(project):
    names=['task.json','results.json','赛后评审.md','自动评审.md','report-error.txt','replay.json']
    for side in 'AB':
        names.append(side+'-error.txt')
        if isinstance(project,str) and tasks.PROJECT_RE.fullmatch(project):
            names.extend(f'{side}/{project}.kicad_{ext}' for ext in ('pro','sch','pcb'))
        names.extend(f'{side}-review/{name}' for name in (
            'sch.pdf','pcb.pdf','erc.json','drc.json','netlist.xml','events.txt','codex.log','audit-error.txt','score-error.txt',
            'preflight.json','preflight-error.txt'))
    return names

FILES=files_for(_meta_of(DEFAULT_TASK)['project'])

ASSET_REF=re.compile(r'((?:href|src)=")/assets/([A-Za-z0-9_-]+\.(?:css|js))(?:\?v=[^"]*)?"')
def version_assets(html):
    def repl(m):
        f=ROOT/'web'/'assets'/m[2]
        try:st=f.stat()
        except OSError:return m.group(0)
        return f'{m[1]}/assets/{m[2]}?v={st.st_mtime_ns:x}-{st.st_size:x}"'
    return ASSET_REF.sub(repl,html)

def round_page(data,busy=False):
    title=str((data.get('task') or {}).get('title') or '历史轮次')
    raw=(json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e')
         .replace('&','\\u0026').replace('\u2028','\\u2028').replace('\u2029','\\u2029'))
    return version_assets(Template((ROOT/'web'/'round.html').read_text('utf-8')).substitute(
        task_title=escape(title),run=escape(data['run']),round_data=raw,
        shell_busy='1' if busy else '0'))

def replay_page(data,busy=False):
    title=str((data.get('task') or {}).get('title') or '历史轮次')
    raw=(json.dumps(data,ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
         .replace('&','\\u0026').replace('\u2028','\\u2028').replace('\u2029','\\u2029'))
    return version_assets(Template((ROOT/'web'/'replay.html').read_text('utf-8')).substitute(
        task_title=escape(title),run=escape(data['run']),round_data=raw,
        shell_busy='1' if busy else '0'))

def round_error_page(message,busy=False):
    return version_assets('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>无法打开历史复盘 · KiCad 硬件评测平台</title><link rel="icon" href="data:,">'
            '<style>@view-transition{navigation:auto}</style><link rel="stylesheet" href="/assets/platform.css"><link rel="stylesheet" href="/assets/round.css"></head>'
            f'<body data-page="round-error" data-shell-busy="{1 if busy else 0}"><div data-platform-header="history"></div><script src="/assets/platform.js"></script><div class="platform-main">'
            '<main id="mainContent" class="round-main" tabindex="-1"><section class="round-error-card" role="alert">'
            '<small class="eyebrow">ROUND REVIEW · 历史复盘</small><h1>无法打开历史复盘</h1>'
            '<p id="roundError">'+escape(message)+'</p><div class="round-error-actions"><a id="roundErrorBack" class="tool-link" href="/leaderboard">返回排行榜</a><a id="roundErrorHistory" class="tool-link" href="/history-records">返回历史战绩</a></div>'
            '</section></main></div></body></html>')

def file_page(folder,busy=False):
    groups={'本轮汇总':[], 'A 组':[], 'B 组':[]}
    for name in files_for(round_project(folder)):
        if not (folder/name).is_file():continue
        group=name[0]+' 组' if name[0] in 'AB' else '本轮汇总'
        action='download' if '.kicad_' in name else 'target="_blank" rel="noopener"'
        groups[group].append(f'<a href="{name}" {action}>{name}</a>')
    listing=''.join(f'<section><h2>{label}</h2>'+(''.join(links) or '暂无文件')+'</section>'
                    for label,links in groups.items())
    return version_assets(Template((ROOT/'web'/'files.html').read_text('utf8')).substitute(
        run=folder.name,folder=escape(str(folder)),listing=listing,task_title=escape(str(round_task(folder).get('title') or '当前赛题')),
        shell_busy='1' if busy else '0'))

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,data,kind='text/plain',code=200,cache='no-store',etag=None):
        if isinstance(data,str):data=data.encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type',kind+('; charset=utf-8' if kind.startswith('text') else ''))
        self.send_header('Cache-Control',cache)
        if etag:self.send_header('ETag',etag)
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):pass
    def reply_asset(self,path,versioned=False):
        try:st=path.stat()
        except OSError:return self.reply('Not found',code=404)
        etag=f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        cache='public, max-age=31536000, immutable' if versioned else 'no-cache'
        if self.headers.get('If-None-Match')==etag:
            self.send_response(304)
            self.send_header('Cache-Control',cache)
            self.send_header('ETag',etag)
            self.send_header('X-Frame-Options','DENY')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.send_header('Content-Length','0')
            self.end_headers()
            return
        kind='text/css' if path.suffix=='.css' else 'text/javascript'
        return self.reply(path.read_bytes(),kind,cache=cache,etag=etag)
    def reply_html(self,path):
        return self.reply(version_assets(path.read_text('utf-8')),'text/html')
    def redirect(self,location):
        self.send_response(302)
        self.send_header('Location',location)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Content-Length','0')
        self.end_headers()
    def valid(self):
        return self.headers.get('Host')==self.server.address
    def do_GET(self):
        if not self.valid():return self.reply('Forbidden',code=403)
        split=urlsplit(self.path)
        path=split.path
        if path=='/':
            params=parse_qs(split.query,keep_blank_values=True)
            if 'task_id' in params or 'taskPicker' in params:
                kept=[(k,v) for k in ('task_id','taskPicker') for v in params.get(k,[])]
                kept.append(('new','1'))
                return self.redirect('/arena?'+urlencode(kept))
            return self.reply_html(ROOT/'web'/'home.html')
        if path in ('/arena','/arena/'):return self.reply_html(ROOT/'web'/'index.html')
        if path in ('/leaderboard','/leaderboard/','/history-records','/history-records/'):
            return self.reply_html(ROOT/'web'/'history.html')
        if path in ('/task-library','/task-library/'):return self.reply_html(ROOT/'web'/'task-library.html')
        m=re.fullmatch(r'/assets/([A-Za-z0-9_-]+\.(?:css|js))',path)
        if m:
            f=ROOT/'web'/'assets'/m[1]
            if f.is_file():return self.reply_asset(f,bool(split.query))
            return self.reply('Not found',code=404)
        m=re.fullmatch(r'/rounds/([^/]+)/([^/]+)/drc',path)
        if m:
            try:return self.reply(json.dumps(round_drc_report(m[1],m[2]),ensure_ascii=False),'application/json')
            except RoundReviewError as e:
                return self.reply(json.dumps({'error':e.message},ensure_ascii=False),'application/json',code=e.code)
        m=re.fullmatch(r'/rounds/([^/]+)/replay/?',path)
        if m:
            try:return self.reply(replay_page(round_replay_meta(m[1]),bool(busy)),'text/html')
            except RoundReviewError as e:return self.reply(round_error_page(e.message,bool(busy)),'text/html',code=e.code)
        m=re.fullmatch(r'/rounds/([^/]+)/replay/meta',path)
        if m:
            try:return self.reply(json.dumps(round_replay_meta(m[1]),ensure_ascii=False),'application/json')
            except RoundReviewError as e:
                return self.reply(json.dumps({'error':e.message},ensure_ascii=False),'application/json',code=e.code)
        m=re.fullmatch(r'/rounds/([^/]+)/replay/([^/]+)/index',path)
        if m:
            try:return self.reply(json.dumps(round_replay_index(m[1],m[2]),ensure_ascii=False),'application/json')
            except RoundReviewError as e:
                return self.reply(json.dumps({'error':e.message},ensure_ascii=False),'application/json',code=e.code)
        m=re.fullmatch(r'/rounds/([^/]+)/replay/([^/]+)/frames/([^/]+)',path)
        if m:
            try:return self.reply(round_replay_frame(m[1],m[2],m[3]),'image/png',cache='private, max-age=3600')
            except RoundReviewError as e:
                return self.reply(json.dumps({'error':e.message},ensure_ascii=False),'application/json',code=e.code)
        if path.startswith('/rounds/') and '/replay' in path:
            return self.reply('回放接口路径无效',code=404)
        m=re.fullmatch(r'/rounds/('+RUN_ID+r')/previews/([AB])/(sch|pcb)\.png',path)
        if m:
            folder=round_folder(m[1])
            f=_round_file(folder,f'{m[2]}-review/{m[3]}.png') if folder else None
            if not f:return self.reply('预览文件不存在',code=404)
            raw,meta=_read_preview_view(folder/(m[2]+'-review'),m[3])
            if raw is None:return self.reply('预览文件不存在',code=404)
            pv,ok=_preview_token(split)
            if not ok:return self.reply('预览版本不匹配',code=409)
            if pv is not None and (not meta or meta.get('png_sha256')!=pv):return self.reply('预览版本不匹配',code=409)
            return self.reply(raw,'image/png')
        if path.startswith('/rounds/') and '/previews/' in path:
            return self.reply('预览文件不存在',code=404)
        m=re.fullmatch(r'/rounds/('+RUN_ID+r')/?',path)
        if m:
            try:return self.reply(round_page(round_review(m[1]),bool(busy)),'text/html')
            except RoundReviewError as e:return self.reply(round_error_page(e.message,bool(busy)),'text/html',code=e.code)
        if path.startswith('/rounds/'):
            return self.reply(round_error_page('轮次编号或路径无效',bool(busy)),'text/html',code=404)
        if path=='/tasks':
            return self.reply(json.dumps([tasks.public_task(t) for t in tasks.REGISTRY.values()],ensure_ascii=False),'application/json')
        if path=='/preflight':
            qs=parse_qs(split.query,keep_blank_values=True)
            tids=qs.get('task_id',[])
            tid=tids[0] if len(tids)==1 else None
            choices=None
            if 'lanes' in qs:
                vals=qs['lanes']
                try:choices=json.loads(vals[0]) if len(vals)==1 else None
                except (ValueError,TypeError):choices=None
                if choices is None:choices=[{},{}]
            env_rt=_read_disk_runtime()
            report=_build_preflight(env_rt,choices=choices,task_id=tid)
            if not env_rt.get('conf_error') and not env_rt.get('catalog_error'):
                with publish_lock:
                    if not busy:_install_runtime(env_rt)
            return self.reply(json.dumps(report,ensure_ascii=False),'application/json')
        if path=='/brief':
            ids=parse_qs(split.query,keep_blank_values=True).get('task_id')
            if ids is None:data=round_brief_bytes()
            else:
                t=tasks.get_task(ids[0]) if len(ids)==1 else None
                data=tasks.read_brief(t) if t else None
            if data is None:return self.reply('Not found',code=404)
            return self.reply(data)
        if path=='/state':
            pricing=load_pricing()
            with publish_lock:
                cur_dir,cur_lanes,cur_busy=run_dir,[dict(s) for s in lanes],busy
                cur_models=OPTIONS
                cur_series_running=bool(cur_busy and series_state and series_state.get('total',1)>1)
                cur_series_completed=series_state.get('completed') if (cur_busy and series_state) else None
                meta=round_task(cur_dir,cur_lanes)
                rseries=round_series(cur_dir) if cur_dir else None
                fresh_lanes=[dict(model=s['model'],effort=s['effort']) for s in fresh(options=cur_models)]
            views=[state_lane(s,pricing,(cur_dir/(side+'-review')) if cur_dir else None) for side,s in zip('AB',cur_lanes)]
            return self.reply(json.dumps(dict(busy=cur_busy,lanes=views,outcome=round_outcome(views) if cur_dir and not cur_busy else None,models=cur_models,
                                              pricing=pricing,run=cur_dir.name if cur_dir else '',limit=meta.get('limit',DEFAULT_LIMIT),task=meta,
                                              default_task=tasks.DEFAULT_TASK_ID,
                                              fresh_lanes=fresh_lanes,
                                              dependencies=dependency_status(),series=rseries,
                                              series_running=cur_series_running,series_completed=cur_series_completed,
                                              series_stop_reason=series_stop_reason,budget=clean_budget_state(budget_state)),
                                               ensure_ascii=False),
                              'application/json')
        if path=='/history':return self.reply(json.dumps(build_history(),ensure_ascii=False),'application/json')
        if path=='/pricing':return self.reply(json.dumps(load_pricing(),ensure_ascii=False),'application/json')
        m=re.fullmatch(r'/files/('+RUN_ID+r')/(.*)',path)
        if m and (folder:=round_folder(m[1])):
            if not m[2]:return self.reply(file_page(folder,bool(busy)),'text/html')
            name=unquote(m[2])
            if name in files_for(round_project(folder)):
                f=folder/name
                if f.is_file() and not f.is_symlink() and f.resolve()==folder.resolve()/name:
                    kind={'.pdf':'application/pdf','.json':'application/json'}.get(f.suffix,'text/plain')
                    if f.suffix.startswith('.kicad_'):kind='application/octet-stream'
                    return self.reply(f.read_bytes(),kind)
        m=re.fullmatch(r'/([AB])/(sch|pcb)\.png',path)
        if run_dir and m:
            f=_round_file(run_dir,f'{m[1]}-review/{m[2]}.png')
            if f:
                raw,meta=_read_preview_view(run_dir/(m[1]+'-review'),m[2])
                if raw is None:return self.reply('预览文件不存在',code=404)
                pv,ok=_preview_token(split)
                if not ok:return self.reply('预览版本不匹配',code=409)
                if pv is not None and (not meta or meta.get('png_sha256')!=pv):return self.reply('预览版本不匹配',code=409)
                return self.reply(raw,'image/png')
        self.reply('Not found',code=404)
    def do_POST(self):
        global lanes,busy,run_dir,start_time,round_ctx,series_plan,series_state,series_stop_reason,budget_state
        if not self.valid() or self.headers.get('Origin')!='http://'+self.server.address or self.headers.get('X-Arena')!='1':
            return self.reply('Forbidden',code=403)
        with lock:
            if self.path=='/start' and not busy:
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<=size<=4096:raise ValueError
                    body=json.loads(self.rfile.read(size)) if size else None
                    if body is None:raise ValueError
                except (ValueError,TypeError):return self.reply('参赛设置格式错误',code=400)
                if isinstance(body,list):
                    task_id,choices,rounds=tasks.DEFAULT_TASK_ID,body,1
                elif isinstance(body,dict):
                    if not {'task_id','lanes'}<=set(body)<={'task_id','lanes','rounds','budget'} or not isinstance(body['task_id'],str) \
                            or not isinstance(body['lanes'],list) or len(body['lanes'])!=2:
                        return self.reply('赛题或参赛设置无效',code=400)
                    task_id,choices=body['task_id'],body['lanes']
                    rounds=body.get('rounds',1)
                    if type(rounds) is not int or rounds not in REPEAT_ROUNDS:return self.reply('重复对测轮数须为 1、3 或 5',code=400)
                else:return self.reply('参赛设置格式错误',code=400)
                raw_budget=(body.get('budget') if isinstance(body,dict) else None)
                budget_limit=None
                if raw_budget is not None:
                    if not _finite_num_range(raw_budget,0,1e9):
                        return self.reply('金额预算须为 0 ~ 1e9 之间的数字（省略则不设预算）',code=400)
                    budget_limit=_clean_num(raw_budget)
                t=tasks.get_task(task_id)
                if not t:return self.reply('未知或未注册的赛题 ID',code=400)
                try:
                    t=tasks.revalidate(t)
                    brief_bytes=tasks.read_brief(t)
                    if not brief_bytes:raise ValueError('题面为空')
                    brief_text=brief_bytes.decode('utf-8')
                    trio=_read_trio(t)
                except (ValueError,OSError,KeyError):return self.reply('赛题定义、题面或初始工程无效',code=400)
                env_rt=_read_disk_runtime()
                next_lanes=None;choice_err=None
                try:next_lanes=fresh(choices,options=env_rt['options'],models=env_rt['models'])
                except ValueError as e:choice_err=str(e)
                pf=_build_preflight(env_rt,task_id=task_id)
                if not pf['ready']:
                    bad=[x for x in pf['checks'] if x['status']=='error']
                    detail='；'.join(f"{x['name']}：{x['message']}" for x in bad[:4])
                    return self.reply('环境预检未通过，未创建轮次：'+detail,code=409)
                if choice_err:return self.reply(choice_err,code=400)
                cur_pricing=load_pricing()
                if budget_limit is not None:
                    bad_price=[s['model'] for s in next_lanes if _match_rates(s.get('model'),cur_pricing)[0] is None]
                    if bad_price:
                        return self.reply('已设置金额预算，但参赛模型未配置可用单价（'+ '、'.join(bad_price[:2]) +'）；预算有限且价格缺失时不发起收费轮，请先配置单价或取消预算',code=409)
                    if budget_limit == 0:
                        paid_models=[]
                        for s in next_lanes:
                            r,_=_match_rates(s.get('model'),cur_pricing)
                            if isinstance(r,dict) and any((r.get(k) or 0)>0 for k in ('input','output','cached')):paid_models.append(s['model'])
                        if paid_models:
                            return self.reply('预算为 0 但参赛模型配置了非零单价（'+'、'.join(paid_models[:2])+'）：在创建目录前拒绝可能收费的首轮；请提高预算、使用零单价或不设预算',code=409)
                meta=tasks.public_task(t)
                for s in next_lanes:
                    s.update(task_id=t['id'],task_version=t['version'],score_version=t['score_version'],limit=t['limit'],project=t['project'])
                prev=(run_dir,lanes,round_ctx,series_plan,series_state,series_stop_reason,busy,budget_state)
                try:
                    ps_round=prepare_lane_start_pricing(next_lanes,cur_pricing)
                    new_dir,series_id=_create_round_dir(meta,brief_text,rounds,index=1,pricing_snap=ps_round)
                    next_ctx={'dir':new_dir,'task':meta,'brief':brief_text,'trio':trio}
                    next_plan={'total':rounds,'meta':meta,'brief_text':brief_text,'trio':trio,
                               'choices':[{'model':s['model'],'effort':s['effort']} for s in next_lanes],'series_id':series_id}
                    next_state={'index':1,'total':rounds,'completed':0}
                    next_budget=None
                    if budget_limit is not None:
                        next_budget=dict(limit=budget_limit,currency=cur_pricing['currency'],spent=0.0,rounds_done=0,
                                         unpriced_lanes=0,incomplete_lanes=0,currency_mismatch=False,paused=False,
                                         status='active',reason_code='',reason='')
                except Exception:
                    return self.reply('创建轮次目录或写入 task.json 失败，已保留原轮次',code=500)
                with publish_lock:
                    _install_runtime(env_rt)
                    run_dir=new_dir
                    round_ctx=next_ctx
                    series_plan=next_plan
                    series_state=next_state
                    series_stop_reason=None
                    lanes=next_lanes
                    start_time=None
                    budget_state=next_budget
                    busy=True
                stop.clear()
                round_abort.clear()
                series_abort.clear()
                try:
                    threading.Thread(target=race).start()
                except Exception:
                    with publish_lock:
                        run_dir,lanes,round_ctx,series_plan,series_state,series_stop_reason,busy,budget_state=prev
                    shutil.rmtree(new_dir,ignore_errors=True)
                    return self.reply('启动赛程线程失败，已保留原轮次',code=500)
                return self.reply('OK')
            elif self.path=='/pricing':
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=65536:raise ValueError('单价配置大小无效')
                    saved_pricing=save_pricing(json.loads(self.rfile.read(size)))
                except (ValueError,TypeError) as e:return self.reply('单价设置无效：'+str(e),code=400)
                except OSError:return self.reply('保存单价文件失败',code=500)
                return self.reply(json.dumps(saved_pricing,ensure_ascii=False),'application/json')
            elif self.path=='/history/delete':
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=256:raise ValueError
                    body=json.loads(self.rfile.read(size))
                    if not isinstance(body,dict) or set(body)!={'run'} or not isinstance(body.get('run'),str):raise ValueError
                except (ValueError,TypeError):return self.reply('删除参数无效',code=400)
                name=body['run']
                try:
                    if not re.fullmatch(RUN_ID,name):return self.reply('轮次编号无效',code=400)
                    folder=round_folder(name)
                    if not folder or folder.is_symlink():return self.reply('历史轮次不存在',code=404)
                    target=str(folder.resolve())
                    with publish_lock:
                        if busy and run_dir is not None:
                            try:same=run_dir.resolve()==Path(target)
                            except OSError:same=False
                            if same:return self.reply('比赛进行中，不能删除当前轮次',code=409)
                        delete_history_round(name)
                        if run_dir is not None:
                            try:same=run_dir.resolve()==Path(target)
                            except OSError:same=False
                            if same:
                                run_dir=None;lanes=[];round_ctx=None;series_plan=None;series_state=None
                                series_stop_reason=None;start_time=None;budget_state=None
                except RoundReviewError as e:return self.reply(e.message,code=e.code)
                except OSError:return self.reply('删除失败，请稍后重试',code=500)
                return self.reply('OK')
            elif self.path=='/stop' and busy:stop.set()
            elif self.path=='/open' or self.path.startswith('/open/'):
                folder=run_dir if self.path=='/open' else round_folder(self.path[6:])
                if not folder or not folder.is_dir():return self.reply('本轮目录不存在',code=404)
                try:os.startfile(folder)
                except OSError:return self.reply('无法打开资源管理器，请复制目录路径。',code=500)
            elif self.path=='/close' and not busy:threading.Thread(target=self.server.shutdown).start()
            else:return self.reply('当前状态无法执行',code=409)
        self.reply('OK')

def _warm_history_cache():
    try:
        if all((f.parent/'自动评审.md').is_file() for f in RUNS.glob('*/results.json')):build_history()
    except Exception:pass

if __name__=='__main__':
    address=('127.0.0.1',17851)
    url='http://127.0.0.1:17851/'
    try:server=ThreadingHTTPServer(address,Handler)
    except OSError:
        if '--silent' not in sys.argv:webbrowser.open(url)
        sys.exit(0)
    server.address=urlsplit(url).netloc
    try:dependency_status()
    except Exception:pass
    threading.Thread(target=_warm_history_cache,daemon=True).start()
    if '--silent' not in sys.argv:webbrowser.open(url)
    print(url,flush=True)
    try:server.serve_forever()
    finally:
        stop.set()
        server.server_close()
