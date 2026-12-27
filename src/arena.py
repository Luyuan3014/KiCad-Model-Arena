import os, sys, json, tomllib, subprocess, time, threading, shutil, re, math, statistics
from html import escape
from string import Template
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT/'src'
CONF = tomllib.loads((Path.home()/'.codex/config.toml').read_text('utf-8-sig'))
MCP = 'kicad-mcp-pro'
CLI = Path(CONF['mcp_servers'][MCP]['env']['KICAD_MCP_KICAD_CLI'])
CODEX = next((Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex').rglob('codex.exe'))
DEFAULTS = ['global:kimi-k3.2-flash','global:deepseek-v4.1-flash']
NAMES = dict(zip(DEFAULTS, ['Kimi K3.2 Flash','DeepSeek V4.1 Flash · 1214']))
CATALOG = json.loads((Path.home()/'.codex'/CONF['model_catalog_json']).read_text('utf-8-sig'))
MODELS = {m['slug']:m for m in CATALOG.pop('models')}

def model_options(models):
    options={}
    for slug,m in models.items():
        if m.get('visibility','list')!='list' or not m.get('supported_in_api',True):continue
        # The local proxy also lists image and video generators as text models.
        if re.search(r'(^|[/:-])(image|seedream|seedance)(-|$)',slug,re.I):continue
        efforts=[item['effort'] for item in m.get('supported_reasoning_levels') or []]
        if not efforts:continue
        default=m.get('default_reasoning_level')
        options[slug]=dict(name=NAMES.get(slug) or m.get('display_name') or slug,
                           efforts=efforts,default=default if default in efforts else efforts[0])
    return options

OPTIONS=model_options(MODELS)
if not OPTIONS:raise RuntimeError('本地模型目录中没有可选的参赛模型')
TOOLS="""kicad_get_version kicad_get_project_info project_get_next_action lib_get_symbol_info lib_get_footprint_info
lib_search_symbols lib_search_footprints sch_add_symbol sch_add_component sch_add_wire sch_add_power_symbol
sch_add_no_connect sch_add_label sch_add_labels sch_add_missing_junctions sch_apply_plan sch_preview_plan
sch_build_circuit sch_verify_plan sch_get_symbols sch_get_wires sch_get_pin_positions sch_get_bounding_boxes
sch_get_connectivity_graph sch_get_circuit_ir sch_get_net_names sch_get_labels sch_trace_net sch_get_sheet_info
sch_delete_wire sch_delete_symbol sch_delete_no_connect sch_delete_label sch_move_symbol sch_move_label
sch_modify_property sch_update_properties sch_modify_label sch_route_wire_between_pins sch_render_png
sch_visual_qa sch_autoplace_fields sch_fix_readability sch_set_title_block_info sch_check_power_flags
sch_analyze_net_compilation schematic_connectivity_gate lib_assign_footprint run_erc run_drc export_sch_pdf
export_netlist export_pcb_pdf pcb_sync_from_schematic pcb_get_board_summary pcb_get_footprints pcb_get_nets
pcb_get_tracks pcb_get_ratsnest pcb_get_design_rules pcb_auto_place_by_schematic pcb_auto_place_force_directed
pcb_place_decoupling_caps pcb_align_footprints pcb_visual_qa pcb_get_live_edit_state get_unconnected_nets
route_plan_between_pads route_apply_candidate route_plan_one_through_via route_apply_one_through_via_candidate
pcb_transfer_quality_gate validate_footprints_vs_schematic pcb_save pcb_move_footprint pcb_add_track pcb_add_track_segment pcb_route_trace pcb_add_tracks_bulk pcb_add_text pcb_add_via pcb_add_zone pcb_refill_zones pcb_get_zones pcb_get_vias""".split()
def command(folder,model,effort):
    args=[CODEX,'exec','--json','--ephemeral','--skip-git-repo-check','--no-read-memories','--no-subagents',
          '--web-search','disabled','-m',model,'--effort',effort,'-s','read-only','--color','never']
    for feat in ['plugins','apps','mcp_connection_sharing','mcp_lazy_stdio_startup','shell_tool']:
        args += ['--disable',feat]
    for other in CONF['mcp_servers']:
        if other!=MCP: args+=['-c',f'mcp_servers.{other}.enabled=false']
    prefix=f'mcp_servers.{MCP}.'
    args+=['-c',prefix+'enabled_tools='+json.dumps(TOOLS)]
    for tool in TOOLS:
        args+=['-c',prefix+'tools.'+tool+'.approval_mode="approve"']
    sock='ipc://'+str(folder/'api.sock')
    env={'KICAD_MCP_PROJECT_DIR':str(folder),'KICAD_MCP_WORKSPACE_ROOT':str(folder),
         'KICAD_MCP_OUTPUT_DIR':str(folder/'output'),'KICAD_API_SOCKET':sock,'KICAD_MCP_KICAD_SOCKET_PATH':sock}
    for key,value in env.items():
        args+=['-c',prefix+'env.'+key+'='+json.dumps(value,ensure_ascii=False)]
    catalog=dict(CATALOG,models=[dict(MODELS[model],supports_search_tool=False)])
    target=folder.parent/(folder.name+'.catalog.json')
    target.write_text(json.dumps(catalog),encoding='utf8')
    args+=['-c','model_catalog_json='+json.dumps(str(target),ensure_ascii=False)]
    return args+['-c',prefix+'required=true','-c',prefix+'cwd='+json.dumps(str(folder),ensure_ascii=False)]


import webbrowser, psutil, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from judge import GROUP_MAX
from datetime import datetime
from urllib.parse import urlsplit, unquote, parse_qs
import tasks

DEFAULT_TASK=tasks.get_task(tasks.DEFAULT_TASK_ID)
DEFAULT_LIMIT=DEFAULT_TASK['limit'] if DEFAULT_TASK else 2700
HIDE=subprocess.CREATE_NO_WINDOW
KIPY=Path(os.environ['APPDATA'])/'uv/tools/kicad-mcp-pro/Scripts/python.exe'
RUNS=ROOT/'Runs'
PRICING_FILE=ROOT/'pricing.json'
lock=threading.Lock()
stop=threading.Event()
USAGE_KEYS=('input_tokens','cached_input_tokens','cache_write_input_tokens','output_tokens','reasoning_output_tokens')
def fresh(choices=None):
    if choices is None:
        available=list(OPTIONS)
        choices=[]
        for i,model in enumerate(DEFAULTS):
            if model not in OPTIONS:model=available[i%len(available)]
            choices.append(dict(model=model,effort=OPTIONS[model]['default']))
    if not isinstance(choices,list) or len(choices)!=2:raise ValueError('请选择两位选手')
    result=[]
    for choice in choices:
        if not isinstance(choice,dict):raise ValueError('参赛设置无效')
        model,effort=choice.get('model'),choice.get('effort')
        if not isinstance(model,str) or model not in OPTIONS:raise ValueError('请选择本机可用的模型')
        if effort not in OPTIONS[model]['efforts']:raise ValueError('所选模型不支持该思考强度')
        result.append(dict(model=model,effort=effort,status='等待开赛',calls=0,events=[],seconds=0,sch=0,pcb=0,usage={},score=None,score_detail=[],audit_status='pending'))
    return result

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
    return clean

def token_info(u):
    if not isinstance(u,dict):return None
    try:
        inp,out=int(u.get('input_tokens') or 0),int(u.get('output_tokens') or 0)
        cached_raw=int(u.get('cached_input_tokens') or 0)
        reasoning_raw=int(u.get('reasoning_output_tokens') or 0)
    except (TypeError,ValueError,OverflowError):return None
    if inp<=0 and out<=0:return None
    cached=min(inp,max(0,cached_raw))
    return dict(input=inp,cached=cached,output=max(0,out),total=inp+max(0,out),
                reasoning=max(0,reasoning_raw),
                cache_hit=round(cached/inp,4) if inp>0 else None)

def lane_cost(model,t,pricing):
    if not t:return None
    rates=pricing.get('models',{}).get(model) or pricing.get('default')
    if not rates:return None
    rin,rout=rates['input'],rates['output']
    rc=rates.get('cached',rin)
    return round(((t['input']-t['cached'])*rin+t['cached']*rc+t['output']*rout)/1e6,6)

def groups_of(items):
    groups={g:[0,m] for g,m in GROUP_MAX.items()}
    for it in items or []:
        g=it.get('group') if isinstance(it,dict) else None
        if g in groups and isinstance(it.get('got'),(int,float)):groups[g][0]+=it['got']
    return {g:[_clean_num(v[0]),v[1]] for g,v in groups.items()}

def _valid_score(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and 0<=v<=100

score_cache={}
def lane_task_id(s):
    if not isinstance(s,dict) or 'task_id' not in s:return tasks.DEFAULT_TASK_ID
    tid=s['task_id']
    return tid if isinstance(tid,(str,int,float,bool,type(None))) else str(tid)

def lane_base_task(s):
    if not isinstance(s,dict):return None
    tid=s['task_id'] if 'task_id' in s else tasks.DEFAULT_TASK_ID
    return tasks.get_task(tid) if isinstance(tid,str) else None

def lane_task(s):
    t=lane_base_task(s)
    if not t:return None
    tv=s['task_version'] if 'task_version' in s else t['version']
    sv=s['score_version'] if 'score_version' in s else t['score_version']
    return t if type(tv) is int and type(sv) is int and tv==t['version'] and sv==t['score_version'] else None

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
    return tasks.JUDGES.get(t['judge_key']) if t else None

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
                parts=0,nets=0,version=1,task_version=1,score_version=1,project=None)

TASK=_meta_of(DEFAULT_TASK)

def load_round_snapshot(folder):
    if not folder:return None
    f=Path(folder)/'task.json'
    try:
        if not f.is_file() or f.is_symlink():return None
        d=json.loads(f.read_text('utf-8'))
        task=d.get('task') if isinstance(d,dict) else None
        brief=d.get('brief') if isinstance(d,dict) else None
        if isinstance(task,dict) and isinstance(task.get('id'),str) and isinstance(task.get('title'),str) and task['title'].strip() \
                and isinstance(brief,str) and brief.strip():
            return task,brief
    except (OSError,ValueError):pass
    return None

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
    snap=load_round_snapshot(folder)
    if snap:
        base=_meta_of(DEFAULT_TASK)
        base.update({k:v for k,v in snap[0].items() if k in tasks.PUBLIC_FIELDS})
        if type(base.get('limit')) is not int or base['limit']<=0:base['limit']=DEFAULT_LIMIT
        return base
    if folder is None and not lanes:return _meta_of(DEFAULT_TASK)
    ls=_round_lanes(folder,lanes_data)
    s0=ls[0] if ls and isinstance(ls[0],dict) else None
    if not s0:return _meta_of(DEFAULT_TASK)
    t=lane_base_task(s0)
    meta=_meta_of(t) if t else dict(_meta_of(None),id=str(lane_task_id(s0)))
    if s0:
        meta['project']=lane_project(s0)
        if type(s0.get('limit')) is int and s0['limit']>0:meta['limit']=s0['limit']
        if type(s0.get('task_version')) is int and s0['task_version']>0:meta['version']=meta['task_version']=s0['task_version']
        if type(s0.get('score_version')) is int and s0['score_version']>0:meta['score_version']=s0['score_version']
    return meta

def round_project(folder,lanes_data=None):
    p=round_task(folder,lanes_data).get('project')
    return p if isinstance(p,str) and tasks.PROJECT_RE.fullmatch(p) else None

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

def ensure_score(folder,side,s):
    if s.get('score') is not None:
        det=s.get('score_detail')
        return (s['score'] if _valid_score(s['score']) else None),det if isinstance(det,list) else []
    j=lane_judge(s)
    project=lane_project(s)
    if not j or not project:return None,[]  # Unknown task/score version: never borrow another judge to recompute.
    review=folder/(side+'-review')
    sig=[]
    for f in (folder/side/f'{project}.kicad_sch',folder/side/f'{project}.kicad_pcb',review/'netlist.xml',
              review/'erc.json',review/'drc.json'):
        try:sig.append(f.stat().st_mtime_ns)
        except OSError:sig.append(0)
    sig=tuple(sig+[s.get(k) for k in ('nets','erc','drc','open','parity')])
    key=(str(folder),side,lane_task_id(s),s.get('task_version',1),s.get('score_version',1),project)
    hit=score_cache.get(key)
    if hit and hit[0]==sig:return hit[1],hit[2]
    sc,det=j.score(folder/side,review,s,project=project)
    if len(score_cache)>1000:score_cache.clear()
    score_cache[key]=(sig,sc,det)
    return sc,det

RUN_ID=r'\d{8}-\d{6}-\d{6}'
def round_folder(name):
    folder=RUNS/name
    if re.fullmatch(RUN_ID,name) and folder.is_dir() and folder.resolve()==RUNS.resolve()/name:
        return folder

def valid_result(s):
    counts=('calls','seconds','sch','pcb','parts','nets','footprints','erc','drc','open','parity','warns')
    return (isinstance(s,dict) and isinstance(s.get('model'),str) and isinstance(s.get('status'),str)
            and isinstance(s.get('events'),list) and {'calls','seconds','sch','pcb'}<=s.keys()
            and all(s.get(k) is None or isinstance(s[k],int) for k in counts)
            and (s.get('score') is None or (isinstance(s.get('score'),(int,float)) and math.isfinite(s['score'])))
            and isinstance(s.get('usage',{}),dict))

def latest():
    for f in sorted(RUNS.glob('*/results.json'),key=lambda p:p.parent.name,reverse=True):
        try:
            if not round_folder(f.parent.name) or f.is_symlink():continue
            saved=json.loads(f.read_bytes())
            if isinstance(saved,list) and len(saved)==2 and all(map(valid_result,saved)):
                for side,s in zip('AB',saved):
                    s.setdefault('effort','high')  # Older rounds always used high.
                    s.setdefault('usage',{})
                    try:
                        sc,det=ensure_score(f.parent,side,s)
                        if s.get('score') is None:s['score']=sc  # Keep invalid explicit scores non-null so later ensure_score never recomputes them.
                        s['score_detail']=det
                    except Exception:pass
                return f.parent,saved
        except (OSError,ValueError):continue
    return None,fresh()

run_dir,lanes=latest()
round_ctx=None
busy=False
start_time=None

def event(s,msg):
    s['events']=([f"{s['seconds']//60:02}:{s['seconds']%60:02}  {msg}"]+s['events'])[:6]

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

def render_loop(folder,review,s,done):
    stamps={}
    project=lane_project(s)
    j=lane_judge(s)
    if not project or not j:return
    while True:
        final=done.is_set()
        for k in ['sch','pcb']:
            try:
                path=folder/f'{project}.kicad_{k}'
                stamp=path.stat().st_mtime_ns
                if stamps.get(k)==stamp:continue
                raw=path.read_text('utf-8')
                if k=='sch':
                    s['parts']=len(set(re.findall(r'\(property "Reference" "([UCJDR]\d+)"',raw)))
                else:
                    s['footprints']=len(re.findall(r'(?m)^\s*\(footprint\s+"',raw))
                if j.preview(CLI,folder,review,k,project=project):
                    s[k]=time.time_ns()//1000000
                else:s[k]=0
                if k=='sch' and not final and s.get('parts'):
                    try:s['nets']=j.netlist(CLI,folder,review,project=project)['nets']
                    except Exception:s['nets']=None
                stamps[k]=stamp
            except Exception as e:
                if final:event(s,'预览失败 '+k+' '+type(e).__name__)
        if final:return
        done.wait(10)

def consume(p,s,review):
    with (review/'events.txt').open('w',encoding='utf-8') as log:
        for line in p.stdout:
            try:e=json.loads(line)
            except ValueError:continue
            t=e.get('type')
            i=e.get('item',{})
            if i.get('type')=='mcp_tool_call':
                tool=i.get('tool','')
                if t=='item.started':
                    s['calls']+=1
                    event(s,tool)
                    s['status']='PCB 设计' if tool.startswith(('pcb_','route_')) else '原理图设计' if tool.startswith('sch_') else '检查中' if tool in ('run_erc','run_drc') else '执行中'
                    print(s['seconds'],tool,file=log,flush=True)
                elif i.get('error') or i.get('status')=='failed':
                    event(s,tool+' 失败')
            elif t=='item.completed' and i.get('type')=='agent_message':
                msg=i.get('text','')
                s['message']=msg[:450]
                print(msg,file=log,flush=True)
            elif t=='turn.completed':
                u=e.get('usage') or {}
                if isinstance(u,dict):
                    cur=s.setdefault('usage',{})
                    for k in USAGE_KEYS:
                        v=u.get(k) or 0
                        if isinstance(v,(int,float)):cur[k]=cur.get(k,0)+int(v)
            elif t in ('error','turn.failed'):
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
        args=command(folder,s['model'],s['effort'])
        api=subprocess.Popen([CLI,'api-server','--socket',folder/'api.sock',folder/f'{project}.kicad_pcb'],
                             cwd=folder,creationflags=HIDE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(80):
            if api.poll() is not None or stop.is_set():raise RuntimeError('KiCad 后台未启动')
            if str(folder/'api.sock') in os.listdir(r'\\.\pipe'):break
            time.sleep(.2)
        subprocess.run([KIPY,SRC/'verify.py',folder,project],cwd=folder,timeout=15,check=True,capture_output=True,creationflags=HIDE)
        prompt=brief+'\n本轮唯一工程目录为 '+str(folder)
        s['status']='就绪'
        barrier.wait(timeout=45)
        if stop.is_set():
            s['status']='已停止'
            return
        s['status']='模型启动中'
        with (review/'codex.log').open('wb') as log:
            proc=subprocess.Popen(args+['-'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,cwd=folder,creationflags=HIDE)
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
        if status=='已交卷' and (proc.returncode or not s['calls']):
            status='调用异常'
            event(s,'检查本轮 codex.log 与 events.txt')
        s['status']='独立复核中'
        done.set()
        renderer.join()
        try:
            j.audit(CLI,folder,review,s,project=project)
            audit_ok=True
        except Exception:
            (review/'audit-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            event(s,'复核未完成，详见 audit-error.txt')
        s['status']=status
    except Exception as e:
        barrier.abort()
        s['status']='已停止' if stop.is_set() else '启动或运行失败'
        event(s,type(e).__name__+' · 查看 error.txt')
        (run_dir/(folder.name+'-error.txt')).write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        done.set()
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
        s['audit_status']='complete' if audit_ok and score_ok else 'failed'
        if project:
            for file in [folder/f'~{project}.kicad_pro.lck',folder.parent/(folder.name+'.catalog.json')]:
                file.unlink(missing_ok=True)

def race():
    global busy
    try:
        barrier=threading.Barrier(2,action=bell)
        workers=[threading.Thread(target=lane,args=(i,barrier)) for i in range(2)]
        for w in workers:w.start()
        for w in workers:w.join()
        tmp=run_dir/'results.json.tmp'
        tmp.write_text(json.dumps(lanes,ensure_ascii=False,indent=2),encoding='utf8')
        tmp.replace(run_dir/'results.json')
        try:write_report(run_dir,lanes)
        except Exception:(run_dir/'report-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
    finally:busy=False

TERMINAL_STATUS={'已交卷','已超时','已停止','调用异常','后台中断','启动或运行失败'}
EXCEPTION_STATUS={'调用异常','后台中断','启动或运行失败'}

def _clean_score(v):
    return v if _valid_score(v) else None

def _rule_ver(s,key):
    v=s.get(key,1) if isinstance(s,dict) else 1
    return v if type(v) is int and v>0 else None

def _evidence_valid(s,score):
    return (isinstance(s.get('passed'),bool)
            and all(type(s.get(k)) is int and s[k]>=0 for k in ('erc','drc','open','parity'))
            and _valid_score(score))

def _audit_status(s,score):
    if 'audit_status' not in s:
        return 'complete' if _evidence_valid(s,score) else 'failed'
    st=s.get('audit_status')
    if st=='pending':return st
    return 'complete' if st=='complete' and _evidence_valid(s,score) else 'failed'

def _load_preview_views(review):
    out={}
    if not review:return out
    fin=lambda v:isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
    for kind in ('sch','pcb'):
        try:m=json.loads((Path(review)/f'{kind}.view.json').read_text('utf-8'))
        except (OSError,ValueError):continue
        if not isinstance(m,dict) or m.get('v')!=1 or m.get('kind')!=kind:continue
        if not (fin(m.get('k')) and m['k']>0 and fin(m.get('ox')) and fin(m.get('oy'))):continue
        if not (isinstance(m.get('w'),(int,float)) and m['w']>0 and isinstance(m.get('h'),(int,float)) and m['h']>0):continue
        f=m.get('focus')
        if isinstance(f,list) and len(f)==4 and all(fin(v) for v in f) and f[2]>0 and f[3]>0:out[kind]=m
    return out

def state_lane(s,pricing,review=None):
    t=token_info(s.get('usage'))
    out=dict(s,task_id=lane_task_id(s),limit=lane_limit(s),score=_clean_score(s.get('score')),audit_status=_audit_status(s,s.get('score')),tokens=t,
             cost=lane_cost(s.get('model'),t,pricing),groups=groups_of(s.get('score_detail')),
             score_version=_rule_ver(s,'score_version'),task_version=_rule_ver(s,'task_version'))
    views=_load_preview_views(review) if review else {}
    if views:out['previews']=views
    return out

def history_lane(folder,side,s,pricing):
    try:sc,det=ensure_score(folder,side,s)
    except Exception:
        sc=s.get('score') if isinstance(s.get('score'),(int,float)) else None
        det=s.get('score_detail') if isinstance(s.get('score_detail'),list) else []
    t=token_info(s.get('usage'))
    return dict(model=s.get('model'),effort=s.get('effort','high'),status=s.get('status'),task_id=lane_task_id(s),
                task_version=_rule_ver(s,'task_version'),score_version=_rule_ver(s,'score_version'),limit=lane_limit(s),
                score=_clean_score(sc),passed=s.get('passed'),audit_status=_audit_status(s,sc),
                seconds=s.get('seconds') or 0,calls=s.get('calls') or 0,
                nets=s.get('nets'),erc=s.get('erc'),drc=s.get('drc'),open=s.get('open'),parity=s.get('parity'),
                tokens=t,cost=lane_cost(s.get('model'),t,pricing),groups=groups_of(det))

OUTCOME_VERSION=2

def round_outcome(views):
    if not views or len(views)!=2:return None
    a,b=views
    mirror=a.get('model')==b.get('model') and a.get('effort')==b.get('effort')
    def make(reason,winner,leader,counted,note):
        return dict(outcome_version=OUTCOME_VERSION,reason=reason,winner=winner,leader=leader,
                    counted=counted,mirror=mirror,note=note)
    for v in views:
        if v.get('status') not in TERMINAL_STATUS or v.get('audit_status')=='pending':return None
    not_sub=[f"{side} 组{v.get('status')}" for side,v in zip('AB',views) if v.get('status')!='已交卷']
    if not_sub:
        return make('incomplete',None,None,False,'、'.join(not_sub)+'，保留已有分项，不计正式胜负')
    invalid=[side for side,v in zip('AB',views) if _audit_status(v,v.get('score'))!='complete']
    id_mismatch=(a.get('task_id') or tasks.DEFAULT_TASK_ID)!=(b.get('task_id') or tasks.DEFAULT_TASK_ID)
    tv_a,tv_b=_rule_ver(a,'task_version'),_rule_ver(b,'task_version')
    sv_a,sv_b=_rule_ver(a,'score_version'),_rule_ver(b,'score_version')
    tv_mismatch=tv_a is None or tv_b is None or tv_a!=tv_b
    sv_mismatch=sv_a is None or sv_b is None or sv_a!=sv_b
    lim_mismatch=lane_limit(a)!=lane_limit(b)
    if invalid or id_mismatch or tv_mismatch or sv_mismatch or lim_mismatch:
        detail=('两侧赛题不一致' if id_mismatch else '两侧赛题版本不一致' if tv_mismatch else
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

def build_history():
    pricing=load_pricing();rounds=[];agg={}
    for f in sorted(RUNS.glob('*/results.json'),key=lambda p:p.parent.name,reverse=True):
        folder=round_folder(f.parent.name)
        if not folder or f.is_symlink():continue
        try:
            saved=json.loads(f.read_bytes())
            if not (isinstance(saved,list) and len(saved)==2 and all(map(valid_result,saved))):continue
        except (OSError,ValueError):continue
        views=[history_lane(folder,side,s,pricing) for side,s in zip('AB',saved)]
        if not (folder/'自动评审.md').is_file():
            try:write_report(folder,saved)
            except Exception:pass
        outcome=round_outcome(views)
        if outcome is None:
            mirror=views[0]['model']==views[1]['model'] and views[0].get('effort')==views[1].get('effort')
            outcome=dict(outcome_version=OUTCOME_VERSION,reason='pending',winner=None,leader=None,counted=False,
                         mirror=mirror,note='复核未结束，暂不判胜')
        tmeta=round_task(folder,saved)
        rounds.append(dict(run=folder.name,lanes=views,**outcome,
                           manual=(folder/'赛后评审.md').is_file(),
                           legacy=any('audit_status' not in s for s in saved),
                           task_id=views[0]['task_id'],task_version=views[0]['task_version'],
                           task_title=tmeta.get('title'),task_difficulty=tmeta.get('difficulty') or '',
                           task_level=tmeta.get('level') or ''))
        for i,v in enumerate(views):
            key=(v['task_id'],v['task_version'],v['score_version'],v['limit'],v['model'],v['effort'])
            st=agg.setdefault(key,dict(model=v['model'],effort=v['effort'],task_id=v['task_id'],
                task_version=v['task_version'],score_version=v['score_version'],limit=v['limit'],
                task_title=tmeta.get('title'),task_difficulty=tmeta.get('difficulty') or '',task_level=tmeta.get('level') or '',
                rounds=0,valid_lanes=0,passes=0,wins=0,losses=0,draws=0,timeouts=0,errors=0,
                pass_scores=[],pass_seconds=[],score_sum=0.0,score_n=0,best_score=None,
                in_sum=0,cached_sum=0,out_sum=0,metered=0,
                cost_sum=0.0,cost_lanes=0,unpriced_lanes=0,unmetered_lanes=0))
            st['rounds']+=1
            verified_sub=v['status']=='已交卷' and v.get('audit_status')=='complete'
            if verified_sub:
                st['valid_lanes']+=1
                if v['passed'] is True:
                    st['passes']+=1
                    st['pass_scores'].append(v['score'])
                    st['pass_seconds'].append(v.get('seconds') or 0)
            if v['status']=='已超时':st['timeouts']+=1
            if v['status'] in EXCEPTION_STATUS:st['errors']+=1
            if isinstance(v['score'],(int,float)):
                st['score_sum']+=v['score'];st['score_n']+=1
                st['best_score']=v['score'] if st['best_score'] is None else max(st['best_score'],v['score'])
            t=v['tokens']
            if t:
                st['in_sum']+=t['input'];st['cached_sum']+=t['cached'];st['out_sum']+=t['output'];st['metered']+=1
                if v['cost'] is not None:st['cost_sum']+=v['cost'];st['cost_lanes']+=1
                else:st['unpriced_lanes']+=1
            else:st['unmetered_lanes']+=1
            if outcome['counted']:
                if outcome['winner']==('A' if i==0 else 'B'):st['wins']+=1
                elif outcome['winner']=='tie':st['draws']+=1
                else:st['losses']+=1
    stats=[]
    for st in agg.values():
        games=st['wins']+st['losses']+st['draws'];m=st['metered'];vl=st['valid_lanes']
        stats.append(dict(model=st['model'],effort=st['effort'],name=OPTIONS.get(st['model'],{}).get('name') or st['model'],
            task_id=st['task_id'],task_version=st['task_version'],score_version=st['score_version'],limit=st['limit'],
            task_title=st['task_title'],task_difficulty=st['task_difficulty'],task_level=st['task_level'],
            rounds=st['rounds'],valid_lanes=vl,passes=st['passes'],wins=st['wins'],losses=st['losses'],draws=st['draws'],games=games,
            timeouts=st['timeouts'],timeout_rate=round(st['timeouts']/st['rounds'],4) if st['rounds'] else None,
            errors=st['errors'],error_rate=round(st['errors']/st['rounds'],4) if st['rounds'] else None,
            win_rate=round(st['wins']/games,4) if games else None,pass_rate=round(st['passes']/vl,4) if vl else None,
            median_score=_clean_num(statistics.median(st['pass_scores'])) if st['pass_scores'] else None,
            median_seconds=_clean_num(statistics.median(st['pass_seconds'])) if st['pass_seconds'] else None,
            avg_score=round(st['score_sum']/st['score_n'],1) if st['score_n'] else None,
            best_score=_clean_num(st['best_score']) if st['best_score'] is not None else None,
            avg_input=round(st['in_sum']/m) if m else None,avg_output=round(st['out_sum']/m) if m else None,
            avg_total=round((st['in_sum']+st['out_sum'])/m) if m else None,
            cache_hit=round(st['cached_sum']/st['in_sum'],4) if st['in_sum'] else None,
            total_cost=round(st['cost_sum'],4) if st['cost_lanes'] else None,
            avg_cost=round(st['cost_sum']/st['cost_lanes'],4) if st['cost_lanes'] else None,
            cost_lanes=st['cost_lanes'],unpriced_lanes=st['unpriced_lanes'],unmetered_lanes=st['unmetered_lanes']))
    def sort_key(s):
        pr=s['pass_rate'] if s['pass_rate'] is not None else -1
        ms=s['median_score'] if s['median_score'] is not None else -1
        mt=-s['median_seconds'] if s['median_seconds'] is not None else -float('inf')
        return (pr,ms,mt)
    stats.sort(key=sort_key,reverse=True)
    totals=dict(rounds=len(rounds),input=0,cached=0,output=0,cost=None,cost_lanes=0,unpriced_lanes=0,unmetered_lanes=0)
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
    totals['cache_hit']=round(totals['cached']/totals['input'],4) if totals['input'] else None
    return dict(rounds=rounds,stats=stats,totals=totals,pricing=pricing)

def write_report(folder,lanes):
    pricing=load_pricing();cur=pricing['currency']
    meta=round_task(folder,lanes)
    views=[history_lane(folder,side,s,pricing) for side,s in zip('AB',lanes)]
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
    lines=[f'# 自动评分报告 · {meta["title"]} · {folder.name}','',
           '> 本报告由固定规则自动生成；同目录的 `赛后评审.md`（如存在）为人工评审记录，不会被自动覆盖或改写。自动可读性/布局子项按阈值 4/0 计分，人工评审可给中间分，两套分数不同属正常。','',
           f"- 赛题：{md(meta['title'])}（ID {md(meta['id'])}，题目版本 {meta.get('task_version',meta.get('version',1))}，评分版本 {meta.get('score_version',1)}，限时 {meta.get('limit')} 秒）",'',
           f'- **胜负结论**：{outcome["note"]}',
           f'- **判定标识**：outcome_version={outcome["outcome_version"]}，reason={outcome["reason"]}，正式胜方 {wtext}'+('（计入正式战绩）' if outcome['counted'] else '（不计入正式战绩）'),
           '- **胜负规则**：仅两侧正常交卷且独立复核完整（`audit_status=complete`）才判胜；依次排除未正常交卷、复核证据无效或评分版本不一致、同模型同档位镜像对局；双方均未通过只标分项领先者（`leader`），不产生正式胜方；仅一方通过则通过方胜；双方均通过再比总分，同分为正式平局。',
           '- **战绩口径**：`only_pass`、`higher_score`、`draw` 计入胜-负-平；通过率分母为正常交卷且复核完整的席位（含双失败与镜像），胜率分母为胜-负-平之和。',
           '- **评分边界**：模型文字自报不参与判分。电路与器件核对网表，验证核对 kicad-cli 的 ERC/DRC/图板一致性，可读性与 PCB 布局项按源文件几何与丝印规则自动判定，属可复算代理指标，仍建议人工复核图纸。','',
           '## 总览','',
           '| 组 | 模型 | 档位 | 状态 | passed | 总分 | 电路/34 | 元件/10 | 原理图/20 | PCB/24 | 验证/12 | 用时(s) | MCP 调用 | 输入 Token | 缓存 Token | 输出 Token | 估算成本 |',
           '|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for side,v in zip('AB',views):
        g=v['groups'];t=v['tokens']
        passed_text='未确认' if v['audit_status']!='complete' else ('是' if v['passed'] else '否')
        row=[side,f"`{md(v['model'])}`",v['effort'],v['status'],passed_text,v['score'],
             g['电路连接'][0],g['元件与封装'][0],g['原理图可读性'][0],g['PCB'][0],g['验证'][0],
             v['seconds'],v['calls'],f"{t['input']:,}" if t else '—',f"{t['cached']:,}" if t else '—',f"{t['output']:,}" if t else '—',
             fmt_cost(v['cost'],bool(t))]
        lines.append('| '+' | '.join(map(str,row))+' |')
    lines+=['','## 分项得分明细','','| 分组 | 评分项 | 满分 | A 得分 | A 判定依据 | B 得分 | B 判定依据 |',
            '|---|---|---:|---:|---|---:|---|']
    da,db=details
    for i in range(max(len(da),len(db))):
        a=da[i] if i<len(da) else {};b=db[i] if i<len(db) else {}
        ref=a or b
        lines.append(f"| {md(ref.get('group',''))} | {md(ref.get('name',''))} | {ref.get('max','')} | {a.get('got','—')} | {md(a.get('note','—'))} | {b.get('got','—')} | {md(b.get('note','—'))} |")
    lines+=['','## Token 与成本口径','',
            '- `turn.completed` 累计上报 `input_tokens`（已含缓存输入）与 `output_tokens`（已含推理输出）；进程在回合结束前被停止时 CLI 不上报用量，显示为无数据而非 0。',
            '- 估算公式：`((输入 - 缓存) × 输入单价 + 缓存 × 缓存单价 + 输出 × 输出单价) / 1,000,000`。缓存单价未填时按输入单价计。',
            '- 成本按生成报告时的 `pricing.json` 单价估算，仅代表 Token 折算参考，不等同于本地代理或订阅账单；页面与 `/history` 会按最新单价重算历史成本。']
    for side,v in zip('AB',views):
        rates=pricing.get('models',{}).get(v['model']) or pricing.get('default')
        lines.append(f"- {side} 组 `{v['model']}` 适用单价："+(f"输入 {rates['input']}、缓存 {rates.get('cached',rates['input'])}、输出 {rates['output']}（{cur}/1M Tokens）" if rates else '未配置'))
    (folder/'自动评审.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

def files_for(project):
    names=['results.json','赛后评审.md','自动评审.md','report-error.txt']
    for side in 'AB':
        names.append(side+'-error.txt')
        if isinstance(project,str) and tasks.PROJECT_RE.fullmatch(project):
            names.extend(f'{side}/{project}.kicad_{ext}' for ext in ('pro','sch','pcb'))
        names.extend(f'{side}-review/{name}' for name in (
            'sch.pdf','pcb.pdf','erc.json','drc.json','netlist.xml','events.txt','codex.log','audit-error.txt','score-error.txt'))
    return names

FILES=files_for(_meta_of(DEFAULT_TASK)['project'])

def file_page(folder):
    groups={'本轮汇总':[], 'A 组':[], 'B 组':[]}
    for name in files_for(round_project(folder)):
        if not (folder/name).is_file():continue
        group=name[0]+' 组' if name[0] in 'AB' else '本轮汇总'
        action='download' if '.kicad_' in name else 'target="_blank" rel="noopener"'
        groups[group].append(f'<a href="{name}" {action}>{name}</a>')
    listing=''.join(f'<section><h2>{label}</h2>'+(''.join(links) or '暂无文件')+'</section>'
                    for label,links in groups.items())
    return Template((ROOT/'web'/'files.html').read_text('utf8')).substitute(
        run=folder.name,folder=escape(str(folder)),listing=listing,task_title=escape(str(round_task(folder).get('title') or '当前赛题')))

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,data,kind='text/plain',code=200):
        if isinstance(data,str):data=data.encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type',kind+('; charset=utf-8' if kind.startswith('text') else ''))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def valid(self):
        return self.headers.get('Host')==self.server.address
    def do_GET(self):
        if not self.valid():return self.reply('Forbidden',code=403)
        split=urlsplit(self.path)
        path=split.path
        if path=='/':return self.reply((ROOT/'web'/'index.html').read_bytes(),'text/html')
        if path=='/tasks':
            return self.reply(json.dumps([tasks.public_task(t) for t in tasks.REGISTRY.values()],ensure_ascii=False),'application/json')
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
            views=[state_lane(s,pricing,(run_dir/(side+'-review')) if run_dir else None) for side,s in zip('AB',lanes)]
            meta=round_task(run_dir,lanes)
            return self.reply(json.dumps(dict(busy=busy,lanes=views,outcome=round_outcome(views) if run_dir and not busy else None,models=OPTIONS,
                                              pricing=pricing,run=run_dir.name if run_dir else '',limit=meta.get('limit',DEFAULT_LIMIT),task=meta,
                                              default_task=tasks.DEFAULT_TASK_ID),ensure_ascii=False),
                              'application/json')
        if path=='/history':return self.reply(json.dumps(build_history(),ensure_ascii=False),'application/json')
        if path=='/pricing':return self.reply(json.dumps(load_pricing(),ensure_ascii=False),'application/json')
        m=re.fullmatch(r'/files/('+RUN_ID+r')/(.*)',path)
        if m and (folder:=round_folder(m[1])):
            if not m[2]:return self.reply(file_page(folder),'text/html')
            name=unquote(m[2])
            if name in files_for(round_project(folder)):
                f=folder/name
                if f.is_file() and not f.is_symlink() and f.resolve()==folder.resolve()/name:
                    kind={'.pdf':'application/pdf','.json':'application/json'}.get(f.suffix,'text/plain')
                    if f.suffix.startswith('.kicad_'):kind='application/octet-stream'
                    return self.reply(f.read_bytes(),kind)
        m=re.fullmatch(r'/([AB])/(sch|pcb)\.png',path)
        if run_dir and m:
            f=run_dir/(m[1]+'-review')/(m[2]+'.png')
            if f.exists():return self.reply(f.read_bytes(),'image/png')
        self.reply('Not found',code=404)
    def do_POST(self):
        global lanes,busy,run_dir,start_time,round_ctx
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
                    task_id,choices=tasks.DEFAULT_TASK_ID,body
                elif isinstance(body,dict):
                    if set(body)!={'task_id','lanes'} or not isinstance(body['task_id'],str) \
                            or not isinstance(body['lanes'],list) or len(body['lanes'])!=2:
                        return self.reply('赛题或参赛设置无效',code=400)
                    task_id,choices=body['task_id'],body['lanes']
                else:return self.reply('参赛设置格式错误',code=400)
                t=tasks.get_task(task_id)
                if not t:return self.reply('未知或未注册的赛题 ID',code=400)
                try:
                    t=tasks.revalidate(t)
                    brief_bytes=tasks.read_brief(t)
                    if not brief_bytes:raise ValueError('题面为空')
                    brief_text=brief_bytes.decode('utf-8')
                    trio=_read_trio(t)
                except (ValueError,OSError,KeyError):return self.reply('赛题定义、题面或初始工程无效',code=400)
                try:next_lanes=fresh(choices)
                except ValueError as e:return self.reply(str(e),code=400)
                meta=tasks.public_task(t)
                for s in next_lanes:
                    s.update(task_id=t['id'],task_version=t['version'],score_version=t['score_version'],limit=t['limit'],project=t['project'])
                run_dir=RUNS/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                run_dir.mkdir(parents=True)
                (run_dir/'task.json').write_text(json.dumps({'task':meta,'brief':brief_text},ensure_ascii=False,indent=2),encoding='utf-8')
                round_ctx={'dir':run_dir,'task':meta,'brief':brief_text,'trio':trio}
                lanes=next_lanes
                start_time=None
                stop.clear()
                busy=True
                threading.Thread(target=race).start()
            elif self.path=='/pricing':
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=65536:raise ValueError('单价配置大小无效')
                    saved_pricing=save_pricing(json.loads(self.rfile.read(size)))
                except (ValueError,TypeError) as e:return self.reply('单价设置无效：'+str(e),code=400)
                except OSError:return self.reply('保存单价文件失败',code=500)
                return self.reply(json.dumps(saved_pricing,ensure_ascii=False),'application/json')
            elif self.path=='/stop' and busy:stop.set()
            elif self.path=='/open' or self.path.startswith('/open/'):
                folder=run_dir if self.path=='/open' else round_folder(self.path[6:])
                if not folder or not folder.is_dir():return self.reply('本轮目录不存在',code=404)
                try:os.startfile(folder)
                except OSError:return self.reply('无法打开资源管理器，请复制目录路径。',code=500)
            elif self.path=='/close' and not busy:threading.Thread(target=self.server.shutdown).start()
            else:return self.reply('当前状态无法执行',code=409)
        self.reply('OK')

if __name__=='__main__':
    address=('127.0.0.1',17851)
    url='http://127.0.0.1:17851/'
    try:server=ThreadingHTTPServer(address,Handler)
    except OSError:
        if '--silent' not in sys.argv:webbrowser.open(url)
        sys.exit(0)
    server.address=urlsplit(url).netloc
    if '--silent' not in sys.argv:webbrowser.open(url)
    print(url,flush=True)
    try:server.serve_forever()
    finally:
        stop.set()
        server.server_close()
