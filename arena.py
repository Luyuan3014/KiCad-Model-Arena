import os, sys, json, tomllib, subprocess, time, threading, shutil, re, math
from html import escape
from string import Template
from pathlib import Path
HOME = Path(__file__).resolve().parent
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
from judge import audit,preview,netlist,score as score_design,GROUP_MAX
from datetime import datetime
from urllib.parse import urlsplit, unquote

LIMIT=45*60
HIDE=subprocess.CREATE_NO_WINDOW
KIPY=Path(os.environ['APPDATA'])/'uv/tools/kicad-mcp-pro/Scripts/python.exe'
RUNS=HOME/'Runs'
PRICING_FILE=HOME/'pricing.json'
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
        result.append(dict(model=model,effort=effort,status='等待开赛',calls=0,events=[],seconds=0,sch=0,pcb=0,usage={},score=None,score_detail=[]))
    return result

def _valid_num(v):
    if isinstance(v,bool) or not isinstance(v,(int,float)):return False
    try:return math.isfinite(v) and 0<=v<=1e9
    except (OverflowError,ValueError):return False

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

def _clean_num(v):
    v=float(v)
    return int(v) if v.is_integer() else v

def groups_of(items):
    groups={g:[0,m] for g,m in GROUP_MAX.items()}
    for it in items or []:
        g=it.get('group') if isinstance(it,dict) else None
        if g in groups and isinstance(it.get('got'),(int,float)):groups[g][0]+=it['got']
    return {g:[_clean_num(v[0]),v[1]] for g,v in groups.items()}

score_cache={}
def ensure_score(folder,side,s):
    if isinstance(s.get('score'),(int,float)) and isinstance(s.get('score_detail'),list) and s['score_detail']:
        return s['score'],s['score_detail']
    review=folder/(side+'-review')
    sig=[]
    for f in (folder/side/'Chase.kicad_sch',folder/side/'Chase.kicad_pcb',review/'netlist.xml'):
        try:sig.append(f.stat().st_mtime_ns)
        except OSError:sig.append(0)
    sig=tuple(sig+[s.get(k) for k in ('nets','erc','drc','open','parity')])
    key=(str(folder),side)
    hit=score_cache.get(key)
    if hit and hit[0]==sig:return hit[1],hit[2]
    sc,det=score_design(folder/side,review,s)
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
                    try:s['score'],s['score_detail']=ensure_score(f.parent,side,s)
                    except Exception:pass
                return f.parent,saved
        except (OSError,ValueError):continue
    return None,fresh()

run_dir,lanes=latest()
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
    while True:
        final=done.is_set()
        for k in ['sch','pcb']:
            try:
                path=folder/('Chase.kicad_'+k)
                stamp=path.stat().st_mtime_ns
                if stamps.get(k)==stamp:continue
                raw=path.read_text('utf-8')
                if k=='sch':
                    s['parts']=len(set(re.findall(r'\(property "Reference" "([UCJDR]\d+)"',raw)))
                else:
                    s['footprints']=len(re.findall(r'(?m)^\s*\(footprint\s+"',raw))
                if preview(CLI,folder,review,k):
                    s[k]=time.time_ns()//1000000
                else:s[k]=0
                if k=='sch' and not final and s.get('parts'):
                    try:s['nets']=netlist(CLI,folder,review)['nets']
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
    proc=api=renderer=None
    done=threading.Event()
    try:
        s['status']='连接独立工程'
        review.mkdir()
        shutil.copytree(HOME/'Starter',folder)
        args=command(folder,s['model'],s['effort'])
        api=subprocess.Popen([CLI,'api-server','--socket',folder/'api.sock',folder/'Chase.kicad_pcb'],
                             cwd=folder,creationflags=HIDE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(80):
            if api.poll() is not None or stop.is_set():raise RuntimeError('KiCad 后台未启动')
            if str(folder/'api.sock') in os.listdir(r'\\.\pipe'):break
            time.sleep(.2)
        subprocess.run([KIPY,HOME/'verify.py',folder],cwd=folder,timeout=15,check=True,capture_output=True,creationflags=HIDE)
        prompt=(HOME/'brief.txt').read_text('utf-8')+'\n本轮唯一工程目录为 '+str(folder)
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
            if stop.is_set() or s['seconds']>=LIMIT or api.poll() is not None:
                status='已停止' if stop.is_set() else '已超时' if s['seconds']>=LIMIT else '后台中断'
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
        try:audit(CLI,folder,review,s)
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
        try:s['score'],s['score_detail']=score_design(folder,review,s)
        except Exception:
            review.mkdir(parents=True,exist_ok=True)
            (review/'score-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            event(s,'自动评分未完成，详见 score-error.txt')
        for file in [folder/'~Chase.kicad_pro.lck',folder.parent/(folder.name+'.catalog.json')]:
            file.unlink(missing_ok=True)

def race():
    global busy
    try:
        barrier=threading.Barrier(2,action=bell)
        workers=[threading.Thread(target=lane,args=(i,barrier)) for i in range(2)]
        for w in workers:w.start()
        for w in workers:w.join()
        (run_dir/'results.json').write_text(json.dumps(lanes,ensure_ascii=False,indent=2),encoding='utf8')
    finally:busy=False

def state_lane(s,pricing):
    t=token_info(s.get('usage'))
    return dict(s,tokens=t,cost=lane_cost(s.get('model'),t,pricing),groups=groups_of(s.get('score_detail')))

FILES=['results.json','赛后评审.md']
for side in 'AB':
    FILES.append(side+'-error.txt')
    FILES.extend(side+'/Chase.kicad_'+ext for ext in ('pro','sch','pcb'))
    FILES.extend(side+'-review/'+name for name in (
        'sch.pdf','pcb.pdf','erc.json','drc.json','netlist.xml','events.txt','codex.log','audit-error.txt'))

def file_page(folder):
    groups={'本轮汇总':[], 'A 组':[], 'B 组':[]}
    for name in FILES:
        if not (folder/name).is_file():continue
        group=name[0]+' 组' if name[0] in 'AB' else '本轮汇总'
        action='download' if '.kicad_' in name else 'target="_blank" rel="noopener"'
        groups[group].append(f'<a href="{name}" {action}>{name}</a>')
    listing=''.join(f'<section><h2>{label}</h2>'+(''.join(links) or '暂无文件')+'</section>'
                    for label,links in groups.items())
    return Template((HOME/'files.html').read_text('utf8')).substitute(
        run=folder.name,folder=escape(str(folder)),listing=listing)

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
        path=urlsplit(self.path).path
        if path=='/':return self.reply((HOME/'index.html').read_bytes(),'text/html')
        if path=='/brief':return self.reply((HOME/'brief.txt').read_bytes())
        if path=='/state':
            pricing=load_pricing()
            return self.reply(json.dumps(dict(busy=busy,lanes=[state_lane(s,pricing) for s in lanes],models=OPTIONS,
                                              pricing=pricing,run=run_dir.name if run_dir else '',limit=LIMIT),ensure_ascii=False),
                              'application/json')
        if path=='/pricing':return self.reply(json.dumps(load_pricing(),ensure_ascii=False),'application/json')
        m=re.fullmatch(r'/files/('+RUN_ID+r')/(.*)',path)
        if m and (folder:=round_folder(m[1])):
            if not m[2]:return self.reply(file_page(folder),'text/html')
            name=unquote(m[2])
            if name in FILES:
                f=folder/name
                if f.is_file() and f.resolve()==folder.resolve()/name:
                    kind={'.pdf':'application/pdf','.json':'application/json'}.get(f.suffix,'text/plain')
                    if f.suffix.startswith('.kicad_'):kind='application/octet-stream'
                    return self.reply(f.read_bytes(),kind)
        m=re.fullmatch(r'/([AB])/(sch|pcb)\.png',path)
        if run_dir and m:
            f=run_dir/(m[1]+'-review')/(m[2]+'.png')
            if f.exists():return self.reply(f.read_bytes(),'image/png')
        self.reply('Not found',code=404)
    def do_POST(self):
        global lanes,busy,run_dir,start_time
        if not self.valid() or self.headers.get('Origin')!='http://'+self.server.address or self.headers.get('X-Arena')!='1':
            return self.reply('Forbidden',code=403)
        with lock:
            if self.path=='/start' and not busy:
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<=size<=4096:raise ValueError
                    choices=json.loads(self.rfile.read(size)) if size else None
                    if size and choices is None:raise ValueError
                except ValueError:return self.reply('参赛设置格式错误',code=400)
                try:next_lanes=fresh(choices)
                except ValueError as e:return self.reply(str(e),code=400)
                run_dir=RUNS/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                run_dir.mkdir(parents=True)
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
