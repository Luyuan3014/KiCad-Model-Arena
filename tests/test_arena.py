"""Local HTTP and CLI checks without calling a model or opening KiCad."""
import copy, io, json, shutil, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote
import sys
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
import arena, judge, judge_v2

with tempfile.TemporaryDirectory() as tmp:
    review=Path(tmp)/'A-review'
    review.mkdir()
    lane=arena.fresh()[0]
    diag=b'INFO codex_otel.trace_safe: event.name="codex.sse_event" event.kind=response.completed '
    arena.consume_diagnostics(io.BytesIO(
        b'warning\n'+diag+b'input_token_count=34000 output_token_count=90 cached_token_count=30000\n'
        +diag+b'input_token_count=12000 output_token_count=30\n'
        +diag+b'input_token_count=-3 output_token_count=50\n'
        +b'INFO codex_otel.trace_safe: event.name="codex.user_prompt" prompt_length=456\n'),lane,review)
    assert lane['context_usage']==dict(input=12000,output=30,responses=2) and not lane['usage']
    assert (review/'codex.log').read_bytes()==b'warning\n'
    (review/'events.txt').write_text('private message\n'+'0 run_drc\n'*9,encoding='utf-8')
    lane.update(events=['00:00  run_drc']*6,calls=9)
    arena.restore_tool_events(Path(tmp),'A',lane)
    assert lane['events']==['00:00  run_drc']*9
    for n in range(arena.EVENT_LIMIT):arena.event(lane,str(n))
    assert len(lane['events'])==arena.EVENT_LIMIT and lane['events'][-1]=='00:00  0'

with tempfile.TemporaryDirectory() as tmp:
    sch=Path(tmp)/'Demo.kicad_sch'
    sch.write_text('(kicad_sch\n\t(version 20261130)\n\t(paper "A4")\n\t(lib_symbols)\n)\n',encoding='utf-8')
    assert arena.stamp_title_block(sch,'global:model-a','high')
    text=sch.read_text('utf-8')
    assert '(title_block\n\t\t(comment 4 "Model: global:model-a | Effort: high")\n\t)' in text
    assert text.index('(paper "A4")') < text.index('(title_block') < text.index('(lib_symbols)')
    assert not arena.stamp_title_block(sch,'global:model-a','high') and sch.read_text('utf-8')==text

    original='(kicad_sch\n\t(version 20261130)\n\t(generator "eeschema")\n\t(paper "A4")\n\t(title_block\n\t\t(title "USB-C (5V)")\n\t\t(comment 1 "keep me")\n\t\t(comment 2 "also (keep)")\n\t\t(comment 4 "old note")\n\t)\n\t(lib_symbols)\n)\n'
    sch.write_bytes(original.replace('\n','\r\n').encode('utf-8'))
    assert arena.stamp_title_block(sch,'global:model-a','max')
    raw=sch.read_bytes()
    text=raw.decode('utf-8')
    assert '\r\n' in text and '\n' not in text.replace('\r\n','')
    assert '(title "USB-C (5V)")' in text and '(comment 1 "keep me")' in text and '(comment 2 "also (keep)")' in text
    assert '(comment 4 "Model: global:model-a | Effort: max")' in text and 'old note' not in text
    assert arena.stamp_title_block(sch,'global:model-b','low')
    assert '(comment 4 "Model: global:model-b | Effort: low")' in sch.read_text('utf-8')

for unit, limit, window, expected in [('bytes',10000,128000,32768),('tokens',10000,128000,10000),
                                       ('bytes',64000,200000,64000),('bytes',10000,32000,10000)]:
    config=dict(context_window=window,truncation_policy=dict(mode=unit,limit=limit))
    with patch.dict(arena.MODELS,{'probe':config}):
        for mode in ('full','engineer','legacy','standard'):
            entry=arena.lane_catalog_entry('probe',mode)
            assert entry['truncation_policy']['limit']==(expected if mode in ('full','engineer') else limit)
        assert config['truncation_policy']['limit']==limit

def request(path,body=None,auth=True):
    conn=HTTPConnection(server.address,timeout=5)
    headers={'Origin':'http://'+server.address}
    if auth:headers['X-Arena']='1'
    if isinstance(body,str):body=body.encode('utf-8')
    if body is not None:headers['Content-Type']='application/json; charset=utf-8'
    conn.request('GET' if body is None else 'POST',path,body,headers)
    response=conn.getresponse()
    data=response.read()
    status=response.status
    conn.close()
    return status,data

with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1',0),arena.Handler) as server:
    server.address='127.0.0.1:'+str(server.server_port)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    runs=Path(tmp)/'runs'
    with patch.multiple(arena,RUNS=runs,PRICING_FILE=Path(tmp)/'pricing.json',race=lambda:None,run_dir=None,lanes=[],busy=False):
        arena.score_cache.clear()
        arena.run_dir,arena.lanes=arena.latest()
        assert not arena.run_dir
        index_html=(ROOT/'web'/'index.html').read_text('utf-8')
        assert '/assets/platform.css' in index_html and '/assets/arena.js' in index_html and '/assets/review-compare.js' in index_html and 'data-platform-header="arena"' in index_html
        for asset,kind in [('/assets/platform.css','text/css'),('/assets/arena.css','text/css'),('/assets/platform.js','text/javascript'),('/assets/arena.js','text/javascript'),('/assets/history.css','text/css'),('/assets/history.js','text/javascript'),('/assets/task-topology.js','text/javascript'),('/assets/task-library.css','text/css'),('/assets/task-library.js','text/javascript'),('/assets/review-compare.js','text/javascript')]:
            conn=HTTPConnection(server.address,timeout=5)
            conn.request('GET',asset)
            response=conn.getresponse()
            payload=response.read()
            assert response.status==200 and response.getheader('Content-Type').startswith(kind) and payload==(ROOT/'web'/asset.lstrip('/')).read_bytes(), (asset,response.status)
            conn.close()
        for bad_asset in ('/assets/missing.css','/assets/%2e%2e%2farena.py','/assets/sub%2fplatform.css'):
            assert request(bad_asset)[0]==404, bad_asset
        for page_path in ('/leaderboard','/leaderboard/'):
            code,board_html=request(page_path)
            assert code==200 and b'/assets/history.css' in board_html and b'/assets/history.js' in board_html and b'data-platform-header="history"' in board_html
        for page_path in ('/task-library','/task-library/'):
            code,lib_html=request(page_path)
            assert code==200 and b'/assets/task-library.js' in lib_html and b'/assets/task-topology.js' in lib_html and b'data-platform-header="tasks"' in lib_html
        code,tasks_json=request('/tasks')
        assert code==200 and isinstance(json.loads(tasks_json),list) and len(tasks_json)>0
        assert json.loads(request('/state')[1])['outcome'] is None
        assert json.loads(request('/history')[1])['rounds']==[]
        model=next(iter(arena.OPTIONS))
        models=list(arena.OPTIONS)
        mA,mB=(models*2)[:2]
        levels=arena.OPTIONS[model]['efforts']
        choices=[dict(model=model,effort=e) for e in (levels[0],levels[-1])]
        for bad in [[],None,[choices[0]],[{},{}],[choices[0],dict(model=model,effort='unknown')],
                    [choices[0],dict(model='../invalid',effort=levels[0])]]:
            assert request('/start',json.dumps(bad))[0]==400
        for bad_mode in (None,123,'','bogus','STANDARD','standard ',True):
            assert request('/start',json.dumps({'task_id':'led-chaser','lanes':choices,'mode':bad_mode}))[0]==400, bad_mode
        for bad_rounds in (None,0,2,4,6,-1,True,False,1.5,'3'):
            assert request('/start',json.dumps({'task_id':'led-chaser','lanes':choices,'rounds':bad_rounds}))[0]==400, bad_rounds
        for tid,md in [('open-led','legacy'),('open-led','standard'),('open-led','full'),
                       ('led-chaser','engineer'),('repair-led','engineer'),('led-indicator','engineer')]:
            assert request('/start',json.dumps({'task_id':tid,'lanes':choices,'mode':md}))[0]==400,(tid,md)
            assert request('/start',json.dumps({'task_id':tid,'lanes':choices,'mode':md,'extra':1}))[0]==400
        assert not runs.exists()
        assert json.loads(request('/state')[1])['task']==arena.TASK and arena.TASK['title']
        assert not hasattr(arena,'task_display')
        assert arena.TASK['id']=='led-chaser' and (arena.TASK['limit'],arena.TASK['parts'],arena.TASK['nets'])==(2700,20,17)
        assert not {'brief_path','starter_dir','judge','root'} & set(arena.TASK)
        assert json.loads(request('/state')[1])['outcome'] is None
        assert request('/start',json.dumps(choices))[0]==200
        assert request('/start',json.dumps(choices))[0]==409
        assert json.loads(request('/state')[1])['outcome'] is None
        arena.busy=False
        state=json.loads(request('/state')[1])
        assert state['mode']=='standard' and state['default_mode']=='standard' and state['series']['total']==1
        assert all(s['mode']=='standard' for s in state['lanes'])
        assert set(state['modes'])==set(arena.MODE_IDS) and 'ngspice' in state['dependencies']
        assert state['task_modes']['open-led']==['engineer'] and state['task_modes']['repair-led']==['legacy','standard','full']
        folder=arena.run_dir
        for side,s,choice in zip('AB',state['lanes'],choices):
            assert s['model']==model and s['effort']==choice['effort']
            assert s['tokens'] is None and s['cost'] is None and s['score_version']==2 and set(s['groups'])==set(judge_v2.GROUP_MAX)
            args=arena.command(folder/side,s['model'],s['effort'])
            assert args[args.index('-m')+1]==model and args[args.index('--effort')+1]==choice['effort']
        assert set(arena.state_lane(dict(score=50, score_detail=[], score_version=1), arena.load_pricing())['groups'])==set(arena.GROUP_MAX)
        assert state['pricing']['currency']=='¥'
        url='/files/'+state['run']+'/'
        code,file_html=request(url)
        assert code==200 and b'data-platform-header="arena"' in file_html and b'/assets/platform.js' in file_html

        # Token math and cost pricing: cached subset of input, reasoning subset of output.
        t=arena.token_info(dict(input_tokens=1_000_000,cached_input_tokens=400_000,output_tokens=100_000,reasoning_output_tokens=50_000))
        assert t['total']==1_100_000 and t['cache_hit']==0.4
        assert arena.token_info({}) is None and arena.token_info(dict(input_tokens=0,output_tokens=0)) is None
        assert arena.lane_cost('unpriced',t,arena.load_pricing()) is None

        # Pricing validation and CSRF.
        for bad in [
            {'currency':'¥','models':{'m1':{'input':-1,'output':2}}},
            {'currency':'¥','models':{'m1':{'input':'2','output':2}}},
            {'currency':'<b>','models':{}},
            {'currency':'¥','models':{'m1':{'output':2}}},
        ]:
            assert request('/pricing',json.dumps(bad,ensure_ascii=False))[0]==400
        assert request('/pricing','x'*66000)[0]==400
        assert request('/pricing',json.dumps({'currency':'¥','models':{}}),auth=False)[0]==403
        assert not arena.PRICING_FILE.exists()

        pgood={'currency':'¥','models':{mA:{'input':2,'cached':0.5,'output':10},mB:{'input':1,'output':4}}}
        code,data=request('/pricing',json.dumps(pgood,ensure_ascii=False))
        assert code==200,(code,data)
        assert arena.load_pricing()['models'][mB]=={'input':1,'output':4}
        assert arena.lane_cost(mA,t,arena.load_pricing())==2.4
        assert arena.lane_cost(mB,t,arena.load_pricing())==1.4  # cached rate defaults to input rate

        u=dict(input_tokens=1_000_000,cached_input_tokens=400_000,output_tokens=100_000,reasoning_output_tokens=20_000)
        for i,s in enumerate(arena.lanes):
            s.update(model=(mA,mB)[i],status='已交卷',score=90-i*10,score_detail=[dict(group='验证',name='ERC 无错误',got=4,max=4,ok=True,note='测试')],
                     passed=(i==0),nets=17-i,parts=20,footprints=20,erc=0,drc=i*2,open=0,parity=0,seconds=100+i,usage=dict(u))
        (folder/'results.json').write_text(json.dumps(arena.lanes,ensure_ascii=False),encoding='utf8')
        disk_lanes=json.loads((folder/'results.json').read_text('utf-8'))
        assert arena.latest()==(folder,disk_lanes)
        st=json.loads(request('/state')[1])
        assert st['lanes'][0]['cost']==2.4 and st['lanes'][1]['cost']==1.4

        arena.write_report(folder,arena.lanes)
        report=(folder/'自动评审.md').read_text('utf-8')
        assert '自动评分报告' in report and 'Token 与成本口径' in report
        code,data=request(url+quote('自动评审.md'))
        assert code==200 and '自动评分报告' in data.decode('utf-8')
        for name in ('A.catalog.json','%2e%2e%2farena.py','B/Chase.kicad_sch'):
            assert request(url+name)[0]==404
        with patch('os.startfile',side_effect=OSError) as opener:
            assert request('/open/'+state['run'],'')[0]==500
            opener.assert_called_once_with(folder)

        # Legacy records without effort/score/usage still load and get a numeric score.
        legacy=copy.deepcopy(arena.lanes)
        for s in legacy:
            for k in ('effort','score','score_detail','usage','audit_status'):s.pop(k,None)
        (folder/'results.json').write_text(json.dumps(legacy,ensure_ascii=False),encoding='utf8')
        ldir,llanes=arena.latest()
        assert ldir==folder and all(s['effort']=='high' and isinstance(s['score'],(int,float)) for s in llanes)

        # consume accumulates multiple turn.completed events and tolerates non-JSON lines.
        review=Path(tmp)/'review';review.mkdir()
        ev=[dict(type='item.started',item=dict(type='mcp_tool_call',tool='sch_add_wire')),
            dict(type='item.completed',item=dict(type='agent_message',text='已完成')),
            dict(type='turn.completed',usage=dict(input_tokens=100,cached_input_tokens=40,output_tokens=10)),
            dict(type='turn.completed',usage=dict(input_tokens=200,cached_input_tokens=50,output_tokens=20))]
        raw='\n'.join(json.dumps(e) for e in ev)+'\nnot json\n'
        s=arena.fresh(choices)[0]
        arena.consume(SimpleNamespace(stdout=io.StringIO(raw)),s,review)
        assert s['calls']==1 and s['usage']['input_tokens']==300 and s['usage']['output_tokens']==30 and s['message']=='已完成'
        assert arena.token_info(s['usage'])['cached']==90

        # History, winner priority, W-L-D filtering and live cost recalculation.
        shutil.rmtree(runs);runs.mkdir()
        mA_eff='high'
        def mk(model,effort,status='已交卷',score=None,passed=False,usage=None):
            d=dict(model=model,effort=effort,status=status,calls=5,events=[],seconds=60,sch=1,pcb=1,audit_status='complete',
                   nets=16,footprints=20,erc=0,drc=0 if passed else 3,open=0,parity=0,passed=passed,usage=usage or dict(u),
                   task_id='led-chaser',task_version=1,score_version=2,
                   score_detail=[dict(group='工程验证',name='ERC',got=4 if passed else 0,max=4,ok=passed,note='合成测试')])
            if score is not None:d['score']=score
            return d
        fixtures=[
            ('20261225-100000-000001',[mk(mA,'high',score=80,passed=True),mk(mB,'high',score=95,passed=False)],'A',True),
            ('20261225-100000-000002',[mk(mA,'high',score=70),mk(mB,'high',score=70)],None,False),
            ('20261225-100000-000003',[mk(mA,'high',score=60),mk(mA,'high',score=60)],'tie',False),
            ('20261225-100000-000004',[mk(mA,'low',score=88),mk(mB,'high',status='已超时',score=50)],None,False),
        ]
        for rid,ls,_,_ in fixtures:
            d=runs/rid;d.mkdir(parents=True)
            (d/'results.json').write_text(json.dumps(ls,ensure_ascii=False),encoding='utf8')
        (runs/'20261225-100000-000001'/'赛后评审.md').write_text('人工评审勿覆盖',encoding='utf-8')
        (runs/'20261225-100000-000005').mkdir()
        (runs/'20261225-100000-000005'/'results.json').write_text('[{"broken":1}]',encoding='utf8')
        r1_path=runs/'20261225-100000-000001'/'results.json'
        before=r1_path.read_bytes()

        old_auto=(runs/'20261225-100000-000001'/'自动评审.md')
        old_auto.write_bytes('旧口径自动报告原文'.encode('utf-8'))
        old_auto_bytes=old_auto.read_bytes()
        r2_before=(runs/'20261225-100000-000002'/'results.json').read_bytes()

        h=json.loads(request('/history')[1])
        assert len(h['rounds'])==4 and h['rounds'][0]['run']=='20261225-100000-000004'
        by_run={r['run']:r for r in h['rounds']}
        r1=by_run['20261225-100000-000001']
        r2=by_run['20261225-100000-000002']
        assert r1['winner']=='A' and r1['counted'] is True and r1['reason']=='only_pass' and r1['outcome_version']==2
        assert r2['winner'] is None and r2['counted'] is False and r2['reason']=='both_failed'
        assert by_run['20261225-100000-000003']['counted'] is False and by_run['20261225-100000-000003']['mirror'] is True
        assert by_run['20261225-100000-000003']['reason']=='mirror'
        assert by_run['20261225-100000-000004']['counted'] is False and by_run['20261225-100000-000004']['reason']=='incomplete'
        assert all('score_detail' not in l and 'events' not in l for r in h['rounds'] for l in r['lanes'])
        assert isinstance(by_run['20261225-100000-000004']['lanes'][0]['score'],(int,float))
        assert old_auto.read_bytes()==old_auto_bytes  # /history never overwrites an existing auto report
        assert (runs/'20261225-100000-000002'/'results.json').read_bytes()==r2_before
        r2_auto=(runs/'20261225-100000-000002'/'自动评审.md').read_text('utf-8')
        assert r2['note'] in r2_auto and 'outcome_version' in r2_auto

        stats={(s['model'],s['effort']):s for s in h['stats']}
        a_high=stats[(mA,'high')]
        assert (a_high['wins'],a_high['losses'],a_high['draws'],a_high['games'])==(1,0,0,1)
        assert a_high['rounds']==4 and a_high['passes']==1 and a_high['valid_lanes']==4 and a_high['pass_rate']==0.25
        b_high=stats[(mB,'high')]
        assert (b_high['wins'],b_high['losses'],b_high['draws'],b_high['games'])==(0,1,0,1)
        assert b_high['rounds']==3 and b_high['passes']==0 and b_high['valid_lanes']==2 and b_high['pass_rate']==0.0
        assert b_high['timeouts']==1 and b_high['timeout_rate']==round(1/3,4) and b_high['win_rate']==0.0
        assert stats[(mA,'low')]['games']==0 and stats[(mA,'low')]['win_rate'] is None

        # Cost depends on current pricing, never rewrites stored results.json.
        request('/pricing',json.dumps({'currency':'¥','models':{mA:{'input':2,'output':10}}},ensure_ascii=False))
        h2=json.loads(request('/history')[1])
        assert h2['totals']['unpriced_lanes']==3 and h2['totals']['cost_lanes']==5 and h2['totals']['unmetered_lanes']==0 and h2['totals']['cost'] is not None
        assert h2['totals']['input']==8*1_000_000  # token totals include all metered lanes; cost sums priced ones only
        request('/pricing',json.dumps(pgood,ensure_ascii=False))
        h3=json.loads(request('/history')[1])
        assert h3['totals']['unpriced_lanes']==0 and h3['totals']['cost_lanes']==8
        assert h3['totals']['input']==8*1_000_000 and h3['totals']['output']==8*100_000
        assert h3['totals']['cache_hit']==0.4
        assert r1_path.read_bytes()==before
        assert all((runs/rid/'自动评审.md').is_file() for rid,_,_,_ in fixtures)
        assert by_run['20261225-100000-000001']['manual'] is True and by_run['20261225-100000-000002']['manual'] is False
        assert (runs/'20261225-100000-000001'/'赛后评审.md').read_text('utf-8')=='人工评审勿覆盖'
        code,data=request('/files/20261225-100000-000001/'+quote('赛后评审.md'))
        assert code==200 and data.decode('utf-8')=='人工评审勿覆盖'
        assert arena.latest()[0].name=='20261225-100000-000004'
        # After /history, global busy state is untouched and restart restores the newest valid round.
        assert arena.busy is False
    server.shutdown()
# ---------------- V2-01 regression tests: unified outcome and stats ----------------

def V(model,effort='high',status='已交卷',score=90,passed=False,audit_status='complete',**kw):
    d=dict(model=model,effort=effort,status=status,score=score,passed=passed,
           erc=0 if passed else 1,drc=0 if passed else 3,open=0,parity=0,audit_status=audit_status,
           score_version=2,task_version=1,task_id='led-chaser')
    d.update(kw)
    return d

# Null when not started or review still running.
assert arena.round_outcome(None) is None
assert arena.round_outcome([]) is None
fresh_pair=arena.fresh([dict(model=mA,effort='high'),dict(model=mB,effort='high')])

# Frontend outcomeText must render backend note only (no local weighted comparison).
import re
html=(ROOT/'web'/'index.html').read_text('utf-8')
arena_js=(ROOT/'web'/'assets'/'arena.js').read_text('utf-8')
m=re.search(r'function outcomeText\([^)]*\)\{([^}]*)\}',arena_js)
assert m and '1e6' not in m.group(1) and '.note' in m.group(1) and 'score' not in m.group(1)

assert arena.round_outcome(fresh_pair) is None
for st in ('等待开赛','连接独立工程','就绪','模型启动中','独立复核中'):
    assert arena.round_outcome([V(mA,status=st),V(mB)]) is None, st
assert arena.round_outcome([V(mA,status='已交卷',audit_status='pending'),V(mB)]) is None

# 7 rule table cases, both_failed symmetry, equal-score both_failed is NOT a draw.
o=arena.round_outcome([V(mA,score=96,passed=False),V(mB,score=88,passed=False)])
assert o==dict(outcome_version=2,reason='both_failed',winner=None,leader='A',counted=False,mirror=False,
               note='双方未通过，A 组分项领先，不计正式胜负'), o
o_swap=arena.round_outcome([V(mB,score=88,passed=False),V(mA,score=96,passed=False)])
assert o_swap['winner'] is None and o_swap['leader']=='B' and o_swap['reason']=='both_failed' and not o_swap['counted']
o_eq=arena.round_outcome([V(mA,score=70,passed=False),V(mB,score=70,passed=False)])
assert o_eq['reason']=='both_failed' and o_eq['winner'] is None and o_eq['counted'] is False

o=arena.round_outcome([V(mA,score=80,passed=True),V(mB,score=95,passed=False)])
assert (o['reason'],o['winner'],o['counted'],o['leader'])==('only_pass','A',True,'A')
o=arena.round_outcome([V(mA,score=95,passed=False),V(mB,score=80,passed=True)])
assert (o['reason'],o['winner'],o['counted'])==('only_pass','B',True)
o=arena.round_outcome([V(mA,score=92,passed=True),V(mB,score=87,passed=True)])
assert (o['reason'],o['winner'],o['counted'])==('higher_score','A',True)
o=arena.round_outcome([V(mA,score=87,passed=True),V(mB,score=92,passed=True)])
assert (o['reason'],o['winner'],o['counted'])==('higher_score','B',True)
o=arena.round_outcome([V(mA,score=91,passed=True),V(mB,score=91,passed=True)])
assert (o['reason'],o['winner'],o['counted'])==('draw','tie',True)
o=arena.round_outcome([V(mA,'high',score=60,passed=False),V(mA,'high',score=60,passed=False)])
assert (o['reason'],o['winner'],o['counted'],o['mirror'])==('mirror',None,False,True)
o=arena.round_outcome([V(mA,'high',score=90,passed=True),V(mA,'low',score=80,passed=True)])  # same model different effort is a normal contest
assert o['mirror'] is False and o['counted'] is True

for st in ('已超时','已停止','调用异常','后台中断','启动或运行失败'):
    o1=arena.round_outcome([V(mA,status=st,score=99),V(mB,score=10,passed=False)])
    o2=arena.round_outcome([V(mB,score=10,passed=False),V(mA,status=st,score=99)])
    for o in (o1,o2):
        assert o['reason']=='incomplete' and o['winner'] is None and o['counted'] is False and st in o['note'], o

# Unverified cases: audit failure, bad score types/ranges, missing/bad evidence, score_version mismatch.
for kw in [dict(audit_status='failed'),dict(score=float('nan')),dict(score=float('inf')),dict(score=True),
           dict(score=-1),dict(score=101),dict(score=None),dict(passed=None),dict(passed=1),
           dict(erc=None),dict(erc=-1),dict(erc=0.5),dict(erc=True),dict(drc=None),dict(open=None),dict(parity=None)]:
    v=V(mA,score=96,passed=False);v.update(kw)
    o=arena.round_outcome([v,V(mB,score=88,passed=False)])
    assert o['reason']=='unverified' and o['winner'] is None and o['counted'] is False, (kw,o)

# Legacy dicts without audit_status: inferred from evidence.
legacy_a=V(mA,score=96,passed=False);legacy_a.pop('audit_status');legacy_a.pop('score_version');legacy_a.pop('task_version')
legacy_b=V(mB,score=88,passed=False);legacy_b.pop('audit_status')
o=arena.round_outcome([legacy_a,legacy_b])
assert o['reason']=='unverified' and o['winner'] is None and not o['counted'] and o['outcome_version']==2
assert arena.round_outcome([dict(legacy_a,erc=None),legacy_b])['reason']=='unverified'
assert arena.round_outcome([V(mA,score=96,passed=True,score_version=2),V(mB,score=90,passed=True,score_version=1)])['reason']=='unverified'

# Precedence: incomplete > unverified > mirror > both_failed.
o=arena.round_outcome([V(mA,status='已超时'),V(mA,score=95,passed=True)])
assert o['reason']=='incomplete' and o['mirror'] is True
o=arena.round_outcome([V(mA,audit_status='failed'),V(mA)])
assert o['reason']=='unverified' and o['mirror'] is True
o=arena.round_outcome([V(mA,passed=False),V(mA,passed=False)])
assert o['reason']=='mirror' and o['winner'] is None

# lane() records audit_status: audit error on submitted lane must become failed (not a verified failure).
class _FakePipe:
    def __init__(self,poll_val):self._poll=poll_val;self.returncode=0;self.stdin=io.BytesIO();self.stdout=io.StringIO('')
    def poll(self):return self._poll
    def kill(self):pass

def run_lane_case(audit_ok,score_ok=True):
    with tempfile.TemporaryDirectory() as td:
        base=Path(td)
        s=dict(model=mA,effort='high',status='就绪',calls=0,events=[],seconds=10,sch=1,pcb=1,usage={},score=None,score_detail=[],audit_status='pending',task_id='led-chaser',task_version=1,score_version=2,project='Chase')
        b=dict(model=mB,effort='high',status='已交卷',passed=False,score=70,erc=0,drc=2,open=0,parity=0,audit_status='complete')
        made=[]
        def fake_popen(*a,**k):
            # First Popen in lane() is KiCad api-server, second is codex CLI.
            p=_FakePipe(None if not made else 0);made.append(p);return p
        def _audit(cli,folder,review,state,project='Chase'):
            if not audit_ok:raise RuntimeError('audit interrupted')
            state.update(passed=True,erc=0,drc=0,open=0,parity=0,bom=True,wiring=True,audit_status='complete')
        def _score(*a,**kw):
            if not score_ok:raise RuntimeError('score broken')
            return 96,[dict(group='验证',name='ERC',got=4,max=4,ok=True,note='ok')]
        def fake_run_pf(args,**kw):
            sargs=[str(x) for x in args]
            if sargs[1].endswith('preflight.py'):
                fdir=Path(sargs[2]);review=fdir.parent/(fdir.name+'-review');review.mkdir(parents=True,exist_ok=True)
                (review/'preflight.json').write_text(json.dumps({'mode':sargs[4],'ok':True,'stage':'complete'}),encoding='utf-8')
            return SimpleNamespace(returncode=0,stdout=b'',stderr=b'')
        with patch.multiple(arena,run_dir=base,lanes=[s,b]), patch('shutil.copytree'), patch.object(arena.subprocess,'run',side_effect=fake_run_pf), \
             patch('os.listdir',side_effect=lambda d:[str(base/'A'/'api.sock')]), patch.object(arena.subprocess,'Popen',side_effect=fake_popen), \
             patch.object(arena,'render_loop',lambda *a:None), patch.object(arena,'consume',lambda p,st,r:st.update(calls=3)), \
             patch.object(judge_v2.JUDGE,'audit',_audit), patch.object(judge_v2.JUDGE,'score',_score), patch.object(arena,'kill',lambda p:None):
            arena.lane(0,SimpleNamespace(wait=lambda timeout=None:0,abort=lambda:None))
        return s

s=run_lane_case(False)
assert s['status']=='已交卷' and s['audit_status']=='failed', s
assert arena.round_outcome([s,V(mB,score=88,passed=False)])['reason']=='unverified'
assert run_lane_case(True,False)['audit_status']=='failed'
s=run_lane_case(True,True)
assert s['status']=='已交卷' and s['audit_status']=='complete' and s['passed'] is True

# End-to-end history / state / report / restart on a dedicated temp RUNS directory.
with tempfile.TemporaryDirectory() as tmp, arena.ThreadingHTTPServer(('127.0.0.1',0),arena.Handler) as server:
    server.address='127.0.0.1:'+str(server.server_port)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    runs2=Path(tmp)/'runs'
    with patch.multiple(arena,RUNS=runs2,PRICING_FILE=Path(tmp)/'pricing.json',race=lambda:None,run_dir=None,lanes=[],busy=False):
        u2=dict(u)
        def lane_rec(model,score,passed=False,effort='high',**kw):
            d=dict(model=model,effort=effort,status='已交卷',calls=5,events=[],seconds=120,sch=1,pcb=1,
                   nets=17 if passed else 16,footprints=20,erc=0,drc=0 if passed else 3,open=0,parity=0,passed=passed,
                   score=score,score_detail=[dict(group='验证',name='ERC',got=4,max=4,ok=True,note='ok')],
                   usage=dict(u2),audit_status='complete',task_id='led-chaser',task_version=1,score_version=2)
            d.update(kw)
            return d
        def put_round(rid,ls,manual=None,auto=None):
            d=runs2/rid;d.mkdir(parents=True,exist_ok=True)
            (d/'results.json').write_text(json.dumps(ls,ensure_ascii=False),encoding='utf8')
            if manual is not None:(d/'赛后评审.md').write_text(manual,encoding='utf-8')
            if auto is not None:(d/'自动评审.md').write_text(auto,encoding='utf-8')
            return d

        # One both_failed 96/88 round: 0-0-0, win_rate None, pass 0/1, leader A; files byte-identical.
        rid='20261225-120000-000001'
        folder=put_round(rid,[lane_rec(mA,96,False),lane_rec(mB,88,False)],manual='人工报告不动',auto='旧报告原文不动')
        results_bytes=(folder/'results.json').read_bytes()
        h=json.loads(request('/history')[1])
        r=h['rounds'][0]
        assert (r['winner'],r['counted'],r['reason'],r['leader'],r['outcome_version'])==(None,False,'both_failed','A',2)
        assert r['note']=='双方未通过，A 组分项领先，不计正式胜负'
        stats={(s['model'],s['effort']):s for s in h['stats']}
        for m in (mA,mB):
            st=stats[(m,'high')]
            assert (st['wins'],st['losses'],st['draws'],st['games'])==(0,0,0,0) and st['win_rate'] is None
            assert st['passes']==0 and st['valid_lanes']==1 and st['pass_rate']==0.0  # 0/1
            assert st['median_score'] is None and st['median_seconds'] is None
        assert h['totals']['input']==2*u2['input_tokens'] and h['totals']['rounds']==1
        for _ in range(2):
            request('/history');arena.latest()
        assert (folder/'results.json').read_bytes()==results_bytes
        assert (folder/'赛后评审.md').read_bytes()=='人工报告不动'.encode('utf-8')
        assert (folder/'自动评审.md').read_bytes()=='旧报告原文不动'.encode('utf-8')

        # Explicit report write uses the same note and leaves results/manual untouched.
        saved=json.loads((folder/'results.json').read_text('utf-8'))
        arena.write_report(folder,saved)
        rep=(folder/'自动评审.md').read_text('utf-8')
        assert r['note'] in rep and 'outcome_version' in rep and 'reason' in rep
        assert (folder/'赛后评审.md').read_text('utf-8')=='人工报告不动' and (folder/'results.json').read_bytes()==results_bytes

        # Restart restores the latest saved round and /state.outcome matches history.
        arena.run_dir,arena.lanes=arena.latest()
        assert arena.run_dir==folder
        st=json.loads(request('/state')[1])
        assert st['outcome']['reason']=='both_failed' and st['outcome']['leader']=='A' and st['outcome']['note']==r['note']
        orig_lanes=arena.lanes
        arena.lanes=[dict(orig_lanes[0],status='独立复核中',audit_status='pending'),orig_lanes[1]]
        assert json.loads(request('/state')[1])['outcome'] is None  # panel refresh during review: no early verdict
        arena.lanes=orig_lanes

        # Grouping by score_version, version mismatch -> unverified, mirror in pass denominator not W-L-D.
        put_round('20261225-120000-000002',[lane_rec(mA,90,True,score_version=2),lane_rec(mB,80,False,score_version=1)])
        put_round('20261225-120000-000003',[lane_rec(mA,80,True,score_version=1),lane_rec(mA,70,True,score_version=2)])
        put_round('20261225-120000-000004',[lane_rec(mA,88,True),lane_rec(mA,88,True)])
        h=json.loads(request('/history')[1])
        rmap={x['run']:x for x in h['rounds']}
        assert rmap['20261225-120000-000002']['reason']=='unscored' and not rmap['20261225-120000-000002']['counted']
        assert rmap['20261225-120000-000003']['reason']=='unscored'
        assert rmap['20261225-120000-000004']['reason']=='mirror'
        groups=[(s['model'],s['effort'],s['score_version'],s['task_version']) for s in h['stats']]
        assert (mA,'high',2,1) in groups and (mA,'high',1,1) not in groups

        # Sorting by pass_rate, then median passed score, then median passed seconds; None medians.
        shutil.rmtree(runs2);runs2.mkdir()
        put_round('20261225-130000-000001',[lane_rec('mA1',90,True,seconds=100),lane_rec('op1',10,False)])
        put_round('20261225-130000-000002',[lane_rec('mA1',50,False),lane_rec('op2',10,False)])
        put_round('20261225-130000-000003',[lane_rec('mB1',80,True,seconds=50),lane_rec('op3',10,False)])
        put_round('20261225-130000-000004',[lane_rec('mB1',60,False),lane_rec('op4',10,False)])
        put_round('20261225-130000-000005',[lane_rec('mC1',90,True,seconds=80),lane_rec('op5',10,False)])
        put_round('20261225-130000-000006',[lane_rec('mC1',50,False),lane_rec('op6',10,False)])
        put_round('20261225-130000-000007',[lane_rec('mD0',10,False),lane_rec('op7',10,False)])
        h=json.loads(request('/history')[1])
        chosen=[s for s in h['stats'] if s['model'] in ('mA1','mB1','mC1','mD0')]
        assert [s['model'] for s in chosen]==['mC1','mA1','mB1','mD0'], [(s['model'],s['pass_rate'],s['median_score'],s['median_seconds']) for s in chosen]
        assert all(s['pass_rate']==0.5 for s in chosen[:3])
        assert chosen[0]['median_score']==90 and chosen[0]['median_seconds']==80
        mz=next(s for s in h['stats'] if s['model']=='mD0')
        assert mz['median_score'] is None and mz['median_seconds'] is None and mz['win_rate'] is None and mz['pass_rate']==0.0

        # Legacy records without audit_status: valid fields keep score, missing evidence unverified.
        legacy_ok=[lane_rec(mA,96,False),lane_rec(mB,88,False)]
        for s in legacy_ok:
            s.pop('audit_status',None);s.pop('score_version',None);s.pop('task_version',None)
        put_round('20261225-130000-000008',legacy_ok)
        legacy_bad=[lane_rec(mA,96,False),lane_rec(mB,88,False,erc=None)]
        for s in legacy_bad:s.pop('audit_status')
        put_round('20261225-130000-000009',legacy_bad)
        legacy_bool=[lane_rec(mA,True,False),lane_rec(mB,88,False)]
        put_round('20261225-130000-000010',legacy_bool)
        h=json.loads(request('/history')[1])
        rmap={x['run']:x for x in h['rounds']}
        assert rmap['20261225-130000-000008']['reason']=='unscored' and rmap['20261225-130000-000008']['winner'] is None and not rmap['20261225-130000-000008']['counted']
        assert rmap['20261225-130000-000009']['reason']=='unverified'
        assert rmap['20261225-130000-000010']['reason']=='unverified'

        # R1: explicit invalid scores are never replaced by recompute on the disk-load path.
        def isolated_outcome(rid, pair):
            shutil.rmtree(runs2);runs2.mkdir()
            arena.score_cache.clear()
            folder=put_round(rid,pair)
            raw=(folder/'results.json').read_bytes()
            arena.run_dir,arena.lanes=arena.latest()
            st=json.loads(request('/state')[1])
            h=json.loads(request('/history')[1])
            r=next(x for x in h['rounds'] if x['run']==rid)
            arena.write_report(folder,pair)
            rep=(folder/'自动评审.md').read_text('utf-8')
            assert (folder/'results.json').read_bytes()==raw
            return st,h,r,rep

        rid_n=0
        def next_rid():
            global rid_n
            rid_n+=1
            return f'20261225-140000-{rid_n:06d}'

        st,h,r,_=isolated_outcome(next_rid(),[lane_rec(mA,80,True),lane_rec(mB,70,False)])
        assert st['outcome']['reason']=='only_pass' and st['outcome']['winner']=='A' and st['outcome']['counted'] is True
        assert r['reason']=='only_pass' and r['winner']=='A' and r['counted'] is True
        ctrl_stats={(s['model'],s['effort']):s for s in h['stats']}
        assert ctrl_stats[(mA,'high')]['valid_lanes']==1 and ctrl_stats[(mB,'high')]['valid_lanes']==1

        fake_detail=[dict(group='工程验证',name='ERC',got=4,max=4,ok=True,note='补算')]
        for bad in (True,101,-1):
            calls=[]
            def fake_score(folder,review,st=None,*a,**kw):
                calls.append(st)
                if isinstance(st,dict):st.update(passed=True,raw_score=99,audit_status='complete',passed_reasons=[],rule_status='ok',score_caps=[],functional_checks=[])
                return 99,fake_detail
            pair=[lane_rec(mA,80,True,score_detail=[]),lane_rec(mB,70,False)]
            pair[0]['score']=bad
            with patch.object(judge_v2.JUDGE,'score',side_effect=fake_score):
                st,h,r,rep=isolated_outcome(next_rid(),pair)
            assert not calls, (bad,'invalid explicit score was recomputed',len(calls))
            for o in (st['outcome'],r):
                assert (o['reason'],o['winner'],o['counted'])==('unverified',None,False),(bad,o)
            assert st['lanes'][0]['score'] is None and r['lanes'][0]['score'] is None
            stats={(s['model'],s['effort']):s for s in h['stats']}
            sa,sb=stats[(mA,'high')],stats[(mB,'high')]
            assert (sa['wins'],sa['losses'],sa['draws'],sa['games'])==(0,0,0,0) and sa['win_rate'] is None
            assert sa['valid_lanes']==0 and sa['passes']==0 and sa['pass_rate'] is None and sa['median_score'] is None
            assert sb['valid_lanes']==1 and sb['wins']==0 and sb['games']==0
            assert r['note'] in rep and 'reason=unverified' in rep and 'A 组胜' not in rep

        # A valid legacy score without detail keeps its original score.
        calls=[]
        pair=[lane_rec(mA,80,True,score_detail=[]),lane_rec(mB,70,False)]
        with patch.object(judge_v2.JUDGE,'score',side_effect=fake_score):
            st,h,r,_=isolated_outcome(next_rid(),pair)
        assert not calls and arena.lanes[0]['score']==80 and arena.lanes[0]['score_detail']==[]
        assert st['lanes'][0]['score']==80 and r['lanes'][0]['score']==80
        assert st['outcome']['reason']=='only_pass' and r['winner']=='A' and r['counted'] is True
        stats={(s['model'],s['effort']):s for s in h['stats']}
        assert stats[(mA,'high')]['valid_lanes']==1 and stats[(mA,'high')]['passes']==1

        # Truly missing legacy score still falls back to score_design.
        missing=lane_rec(mA,0,True)
        calls=[]
        for k in ('score','score_detail','audit_status'):missing.pop(k)
        with patch.object(judge_v2.JUDGE,'score',side_effect=fake_score):
            st,h,r,_=isolated_outcome(next_rid(),[missing,lane_rec(mB,70,False)])
        assert calls and arena.lanes[0]['score']==99 and st['lanes'][0]['score']==99 and r['lanes'][0]['score']==99
        assert st['outcome']['reason']=='only_pass' and st['outcome']['winner']=='A'

        # R1 recovery regression: pass the pair restored by latest() into report and history_lane.
        for bad in (True,101,-1):
            bad_a=lane_rec(mA,80,True,score_detail=[])
            bad_a.update(status='已交卷',passed=True,audit_status='complete',score=bad)
            shutil.rmtree(runs2);runs2.mkdir()
            arena.score_cache.clear()
            folder=put_round(next_rid(),[bad_a,lane_rec(mB,70,False)])
            raw=(folder/'results.json').read_bytes()
            calls=[]
            with patch.object(judge_v2.JUDGE,'score',side_effect=fake_score):
                rec_dir,rec_pair=arena.latest()
                assert rec_dir==folder and not calls
                saved_dir,saved_lanes=arena.run_dir,arena.lanes
                arena.run_dir,arena.lanes=rec_dir,rec_pair
                try:
                    st=json.loads(request('/state')[1])
                    hl=arena.history_lane(rec_dir,'A',rec_pair[0],arena.load_pricing())
                    arena.write_report(rec_dir,rec_pair)
                    h=json.loads(request('/history')[1])
                finally:
                    arena.run_dir,arena.lanes=saved_dir,saved_lanes
            assert not calls, (bad,'recovered invalid explicit score was recomputed',len(calls))
            assert hl['score'] is None and hl['audit_status']!='complete'
            assert st['lanes'][0]['score'] is None and st['lanes'][0]['audit_status']!='complete'
            assert (st['outcome']['reason'],st['outcome']['winner'],st['outcome']['counted'])==('unverified',None,False)
            rep=(folder/'自动评审.md').read_text('utf-8')
            assert 'reason=unverified' in rep and 'A 组胜' not in rep and st['outcome']['note'] in rep
            a_row=next(line for line in rep.splitlines() if line.startswith('| A |'))
            assert '| 未确认 |' in a_row and f'| {bad} |' not in a_row
            r=next(x for x in h['rounds'] if x['run']==folder.name)
            assert (r['reason'],r['winner'],r['counted'])==('unverified',None,False) and r['lanes'][0]['score'] is None
            stats={(s['model'],s['effort']):s for s in h['stats']}
            for key in ((mA,'high'),(mB,'high')):
                sa=stats[key]
                assert (sa['wins'],sa['losses'],sa['draws'],sa['games'])==(0,0,0,0) and sa['win_rate'] is None
            assert stats[(mA,'high')]['valid_lanes']==0 and stats[(mA,'high')]['passes']==0 and stats[(mA,'high')]['pass_rate'] is None
            assert (folder/'results.json').read_bytes()==raw

        # Legal V2 lanes truly missing score (or null) keep one V2 backfill without file writeback.
        for mode in ('missing',None):
            legacy_a=lane_rec(mA,0,True)
            legacy_a.pop('audit_status')
            legacy_a.pop('score_detail',None)
            if mode=='missing':legacy_a.pop('score',None)
            else:legacy_a['score']=None
            shutil.rmtree(runs2);runs2.mkdir()
            arena.score_cache.clear()
            folder=put_round(next_rid(),[legacy_a,lane_rec(mB,70,False)])
            raw=(folder/'results.json').read_bytes()
            calls=[]
            with patch.object(judge_v2.JUDGE,'score',side_effect=fake_score):
                rec_dir,rec_pair=arena.latest()
                assert rec_pair[0]['score']==99 and len(calls)==1
                hl=arena.history_lane(rec_dir,'A',rec_pair[0],arena.load_pricing())
                arena.write_report(rec_dir,rec_pair)
            assert len(calls)==1 and hl['score']==99 and hl['audit_status']=='complete'
            rep=(folder/'自动评审.md').read_text('utf-8')
            assert 'reason=only_pass' in rep and 'A 组胜' in rep
            assert (folder/'results.json').read_bytes()==raw

        # R2: only a missing audit_status field may be inferred from legacy evidence.
        for bad_st in ('interrupted',None,123):
            assert arena.round_outcome([V(mA,score=80,passed=True,audit_status=bad_st),V(mB,score=70,passed=False)])['reason']=='unverified'
        for unknown in ('interrupted','unknown_state',None,123):
            pair=[lane_rec(mA,80,True,audit_status=unknown),lane_rec(mB,70,False)]
            st,h,r,rep=isolated_outcome(next_rid(),pair)
            assert st['lanes'][0]['audit_status']!='complete' and r['lanes'][0]['audit_status']!='complete'
            assert r['legacy'] is False
            for o in (st['outcome'],r):
                assert (o['reason'],o['winner'],o['counted'])==('unverified',None,False),(unknown,o)
            stats={(s['model'],s['effort']):s for s in h['stats']}
            sa,sb=stats[(mA,'high')],stats[(mB,'high')]
            for s in (sa,sb):
                assert (s['wins'],s['losses'],s['draws'],s['games'])==(0,0,0,0) and s['win_rate'] is None
            assert sa['valid_lanes']==0 and sa['passes']==0 and sa['pass_rate'] is None and sa['median_score'] is None
            assert sb['valid_lanes']==1 and sb['passes']==0 and sb['pass_rate']==0.0
            assert r['note'] in rep and 'reason=unverified' in rep and 'A 组胜' not in rep
            a_row=next(line for line in rep.splitlines() if line.startswith('| A |'))
            assert '| 未确认 |' in a_row, a_row

        # Present 'complete' still requires valid evidence; missing field on a legacy record is inferred.
        st,h,r,_=isolated_outcome(next_rid(),[lane_rec(mA,80,True,audit_status='complete',erc=None),lane_rec(mB,70,False)])
        assert st['lanes'][0]['audit_status']!='complete' and st['outcome']['reason']=='unverified' and r['reason']=='unverified'
        assert all(s['valid_lanes']!=1 or s['model']!=mA for s in h['stats'])
        legacy_pair=[lane_rec(mA,80,True),lane_rec(mB,70,False)]
        for s in legacy_pair:s.pop('audit_status')
        st,h,r,_=isolated_outcome(next_rid(),legacy_pair)
        assert r['legacy'] is False and st['outcome']['reason']=='only_pass' and st['outcome']['winner']=='A' and st['outcome']['counted'] is True

        # R3: in-progress rounds return null on /state.outcome without enumerating stage labels.
        live_dir=Path(tmp)/'live-round'
        saved_live=(arena.run_dir,arena.lanes,arena.busy)
        try:
            arena.run_dir=live_dir
            for active_st in ('原理图设计','PCB 设计','执行中','检查中','自定义未列举阶段'):
                arena.busy=True
                arena.lanes=[lane_rec(mA,None,False,status=active_st,audit_status='pending'),lane_rec(mB,70,False)]
                s=json.loads(request('/state')[1])
                assert s['busy'] is True and s['outcome'] is None, (active_st,s['outcome'])
                assert arena.round_outcome(arena.lanes) is None, active_st
            # While busy, even two momentarily complete-looking lanes must not publish a verdict early.
            arena.lanes=[lane_rec(mA,80,True),lane_rec(mB,70,False)]
            assert json.loads(request('/state')[1])['outcome'] is None

            arena.busy=False
            s=json.loads(request('/state')[1])
            assert s['outcome']['reason']=='only_pass' and s['outcome']['winner']=='A' and s['outcome']['counted'] is True
            for end_st in ('已超时','已停止','调用异常','后台中断','启动或运行失败'):
                arena.lanes=[lane_rec(mA,80,True,status=end_st,audit_status='failed'),lane_rec(mB,70,False)]
                o=json.loads(request('/state')[1])['outcome']
                assert o['reason']=='incomplete' and o['winner'] is None and o['counted'] is False and end_st in o['note'], (end_st,o)
            arena.lanes=[lane_rec(mA,80,True,status='已交卷',audit_status='failed'),lane_rec(mB,70,False)]
            o=json.loads(request('/state')[1])['outcome']
            assert o['reason']=='unverified' and o['winner'] is None and o['counted'] is False
        finally:
            arena.run_dir,arena.lanes,arena.busy=saved_live

        # A restored unfinished record is pending (never reported as a finished non-submission).
        prog=lane_rec(mA,None,False,status='自定义未列举阶段',audit_status='pending')
        with patch.object(judge_v2.JUDGE,'score',return_value=(99,fake_detail)):
            st,h,r,rep=isolated_outcome(next_rid(),[prog,lane_rec(mB,70,False)])
        assert st['outcome'] is None
        assert r['reason']=='pending' and r['winner'] is None and r['counted'] is False
        assert 'reason=pending' in rep and '复核未结束，暂不判胜' in rep

        # Mode whitelists, safety boundaries and command wiring.
        assert arena.MODE_IDS==('legacy','standard','full','engineer') and arena.DEFAULT_MODE=='standard'
        assert arena.mode_tools('legacy')==arena.LEGACY_TOOLS==arena.TOOLS and 'pcb_delete_items' not in arena.mode_tools('legacy')
        for extra in ('pcb_delete_items','pcb_delete_object','pcb_begin_commit','pcb_drop_commit','pcb_push_commit','pcb_revert','sch_rollback_plan'):
            assert extra in arena.mode_tools('standard') and extra not in arena.mode_tools('legacy')
        for m in ('full','engineer'):
            assert set(arena.mode_tools('standard'))<set(arena.mode_tools(m)) and 'lib_get_datasheet_url' in arena.mode_tools(m)
        assert 'lib_get_datasheet_url' not in arena.mode_tools('standard')
        forbidden_exact={'erc_set_rule_severity','erc_reset_rules','pcb_set_design_rules','sim_add_spice_library',
                         'kicad_scan_directory','project_embed_file','project_extract_embedded_file','project_import_design_spec','pcb_import_board'}
        for m,tools in arena.MODE_TOOLS.items():
            assert len(tools)==len(set(tools))
            assert not (forbidden_exact & set(tools))
            assert not any(t.startswith(('drc_rule_','vcs_','mfg_')) for t in tools), m
        cmd_dir=Path(tmp)/'cmd-probe';cmd_dir.mkdir()
        for m in arena.MODE_IDS:
            args=arena.command(cmd_dir,mA,'high',m)
            cvals=[a for a in args if isinstance(a,str) and a.startswith('mcp_servers.kicad-mcp-pro.')]
            en=[c.split('=',1)[1] for c in cvals if c.startswith('mcp_servers.kicad-mcp-pro.enabled_tools=')]
            assert len(en)==1 and json.loads(en[0])==arena.mode_tools(m)
            approvals=[c.split('=',1)[0] for c in cvals if '.approval_mode=' in c]
            assert {a[len('mcp_servers.kicad-mcp-pro.tools.'):-len('.approval_mode')] for a in approvals}==set(arena.mode_tools(m))
            op=[c.split('=',1)[1] for c in cvals if c.startswith('mcp_servers.kicad-mcp-pro.env.KICAD_MCP_OPERATING_MODE=')][0]
            assert json.loads(op)==('write' if m in ('legacy','standard') else 'experimental')
        try:arena.command(cmd_dir,mA,'high','bogus');raise AssertionError('invalid mode accepted')
        except ValueError:pass

        # Cross-mode lanes never produce a winner; missing mode stays compatible with explicit legacy.
        cross_mode=[lane_rec(mA,90,True,mode='standard'),lane_rec(mB,80,True,mode='legacy')]
        o=arena.round_outcome(cross_mode)
        assert (o['reason'],o['counted'])==('unverified',False) and '模式' in o['note']
        assert arena.round_outcome([lane_rec(mA,90,True),lane_rec(mB,80,True,mode='legacy')])['counted'] is True

        # consume redacted failure/truncation stats: counts & categories only, never raw errors or paths.
        rev_c=Path(tmp)/'review-consume';rev_c.mkdir()
        secret='SECRET_TOKEN_9f8e7d'
        ev=[
            dict(type='item.started',item=dict(id='t1',type='mcp_tool_call',tool='pcb_delete_items')),
            dict(type='item.completed',item=dict(id='t1',type='mcp_tool_call',tool='pcb_delete_items',status='failed',error={'message':f'timeout at C:\\Users\\secret\\{secret}'})),
            dict(type='item.completed',item=dict(id='t1',type='mcp_tool_call',tool='pcb_delete_items',status='failed',error={'message':f'timeout {secret}'})),
            dict(type='item.started',item=dict(id='t2',type='mcp_tool_call',tool='sch_get_symbols')),
            dict(type='item.completed',item=dict(id='t2',type='mcp_tool_call',tool='sch_get_symbols',status='completed',result={'content':[{'type':'text','text':'payload '+secret+' ... [truncated]'}]})),
            dict(type='item.started',item=dict(id='t3',type='mcp_tool_call',tool='sim_run_transient')),
            dict(type='item.failed',item=dict(id='t3',type='mcp_tool_call',tool='sim_run_transient',status='failed',error={'message':f'permission denied approval {secret}'})),
        ]
        sc_lane=arena.fresh([dict(model=mA,effort='high'),dict(model=mB,effort='high')])[0]
        arena.consume(SimpleNamespace(stdout=io.StringIO('\n'.join(json.dumps(x) for x in ev)+'\n')),sc_lane,rev_c)
        assert sc_lane['calls']==3 and sc_lane['tool_failures']==2 and sc_lane['truncated_evidence']==1, sc_lane
        assert sc_lane['tool_failure_kinds']=={'timeout':1,'permission':1}, sc_lane['tool_failure_kinds']
        sc_lane['tool_failure_kinds']['injected_bad_key']=99  # tampered extra key is stripped by API projection
        pub_json=json.dumps(arena.state_lane(sc_lane,arena.load_pricing()),ensure_ascii=False)
        assert secret not in pub_json and 'C:\\\\Users' not in pub_json and 'payload' not in pub_json and 'injected_bad_key' not in pub_json
        sc_lane['tool_failures']='not-an-int'
        assert arena.state_lane(sc_lane,arena.load_pricing())['tool_failures'] is None

        # Mode-specific /start snapshots, history boards and reports; legacy records default to legacy mode.
        assert request('/start',json.dumps({'task_id':'open-led','mode':'standard','lanes':[dict(model=mA,effort='high'),dict(model=mB,effort='high')]}))[0]==400
        assert request('/start',json.dumps({'task_id':'open-led','mode':'engineer','lanes':[dict(model=mA,effort='high'),dict(model=mB,effort='high')]}))[0]==200
        arena.busy=False
        assert json.loads((arena.run_dir/'task.json').read_text('utf-8'))['mode']=='engineer'
        assert json.loads(request('/state')[1])['mode']=='engineer'
        assert request('/start',json.dumps({'task_id':'led-chaser','mode':'standard','lanes':[dict(model=mA,effort='high'),dict(model=mB,effort='high')]}))[0]==200
        arena.busy=False
        snap_dir=arena.run_dir
        snap=json.loads((snap_dir/'task.json').read_text('utf-8'))
        assert snap['mode']=='standard' and json.loads(request('/state')[1])['mode']=='standard'
        assert all(l['mode']=='standard' for l in arena.lanes)
        # Seed three same pairing rounds differing only in mode (plus legacy no-mode record).
        m_mode=mA+'-mode-sep'
        def m_lane(mode,score=88,extra=None):
            d=lane_rec(m_mode,score,True,mode=mode) if mode is not None else lane_rec(m_mode,score,True)
            if mode is not None:d['mode']=mode
            d['tool_failures']=2;d['truncated_evidence']=1;d['tool_failure_kinds']={'timeout':2}
            if extra:d.update(extra)
            return d
        seeded=[('20261226-150000-000001',None),('20261226-150000-000002','standard'),('20261226-150000-000003','full')]
        for rid,md in seeded:
            d=runs2/rid;d.mkdir(parents=True,exist_ok=True)
            la=m_lane(md);lb=m_lane(md,70)
            lb['model']=mB
            if md is None:
                la.pop('mode',None);lb.pop('mode',None)
            la['preflight']={'ok':False,'mode':md or 'legacy','stage':'pcb_delete_items','missing':['pcb_begin_commit'],'raw_error':'SECRET_PF_ERR'}
            (d/'results.json').write_text(json.dumps([la,lb],ensure_ascii=False),encoding='utf-8')
            if md=='standard':
                (d/'A-review').mkdir()
                (d/'A-review'/'preflight.json').write_text(json.dumps(la['preflight']),encoding='utf-8')
        h=json.loads(request('/history')[1])
        mrows=[s for s in h['stats'] if s['model']==m_mode]
        assert {s['mode'] for s in mrows}=={'legacy','standard','full'} and len(mrows)==3, [(s['mode'],s['rounds']) for s in mrows]
        for s in mrows:
            assert s['rounds']==1 and s['tool_failures']==2 and s['truncated_evidence']==1
            assert len(h['boards'][s['mode']])>=1 and all(x['mode']==s['mode'] for x in h['boards'][s['mode']])
        rstd=next(r for r in h['rounds'] if r['run']=='20261226-150000-000002')
        rleg=next(r for r in h['rounds'] if r['run']=='20261226-150000-000001')
        assert rstd['mode']=='standard' and rleg['mode']=='legacy' and rstd['lanes'][0]['mode']=='standard'
        rep_std=(runs2/'20261226-150000-000002'/'自动评审.md').read_text('utf-8')
        assert 'standard' in rep_std and '运行模式' in rep_std and 'pcb_begin_commit' in rep_std and '工具失败' in rep_std
        assert 'SECRET_PF_ERR' not in rep_std
        assert request('/files/20261226-150000-000002/A-review/preflight.json')[0]==200
        assert request('/files/20261226-150000-000002/'+quote('task.json'))[0]==404  # no task.json snapshot in hand-seeded round
        assert request('/files/'+snap_dir.name+'/'+quote('task.json'))[0]==200

        # isError/is_error and explicit MCP error text on item.completed count as tool failures (redacted).
        rev_c2=Path(tmp)/'review-consume2';rev_c2.mkdir()
        ev2=[
            dict(type='item.started',item=dict(id='a',type='mcp_tool_call',tool='pcb_delete_items')),
            dict(type='item.completed',item=dict(id='a',type='mcp_tool_call',tool='pcb_delete_items',status='completed',result={'isError':True,'content':[{'type':'text','text':'MCP rejected '+secret}]})),
            dict(type='item.started',item=dict(id='b',type='mcp_tool_call',tool='pcb_begin_commit')),
            dict(type='item.completed',item=dict(id='b',type='mcp_tool_call',tool='pcb_begin_commit',result={'is_error':True,'content':[{'type':'text','text':'ngspice missing '+secret}]})),
            dict(type='item.started',item=dict(id='c',type='mcp_tool_call',tool='pcb_drop_commit')),
            dict(type='item.completed',item=dict(id='c',type='mcp_tool_call',tool='pcb_drop_commit',status='completed',result={'content':[{'type':'text','text':'Failed to delete items: C:\\Users\\'+secret+' timed out'}]})),
            dict(type='item.completed',item=dict(id='c',type='mcp_tool_call',tool='pcb_drop_commit',status='completed',result={'content':[{'type':'text','text':'Error: duplicate event'}]})),
        ]
        s_err=arena.fresh([dict(model=mA,effort='high'),dict(model=mB,effort='high')])[0]
        arena.consume(SimpleNamespace(stdout=io.StringIO('\n'.join(json.dumps(x) for x in ev2))),s_err,rev_c2)
        assert s_err['calls']==3 and s_err['tool_failures']==3, (s_err['calls'],s_err['tool_failures'])
        assert s_err['tool_failure_kinds']=={'other':1,'dependency':1,'timeout':1}, s_err['tool_failure_kinds']
        dump_all=json.dumps(s_err,ensure_ascii=False)
        assert secret not in dump_all and 'Failed to delete items' not in dump_all and 'MCP rejected' not in dump_all
        # Non-error JSON result mentioning failed keys is NOT treated as text error.
        ev3=[dict(type='item.completed',item=dict(id='ok1',type='mcp_tool_call',tool='pcb_get_board_summary',status='completed',result={'content':[{'type':'text','text':'{"failed_items": 0, "errors": []}'}]}))]
        arena.consume(SimpleNamespace(stdout=io.StringIO(json.dumps(ev3[0])+'\n')),s_err,rev_c2)
        assert s_err['tool_failures']==3

        # ensure_score cache keys include mode (missing mode shares legacy, unknown mode separate).
        arena.score_cache.clear()
        calls_mode=[]
        def sc_by_mode(f,review,st,project='Chase'):
            m=st.get('mode','legacy')
            calls_mode.append(m)
            return ({'legacy':71,'standard':82,'full':93}.get(m,55)),[]
        with patch.object(judge_v2.JUDGE,'score',side_effect=sc_by_mode):
            base_s={'score':None,'task_id':'led-chaser','task_version':1,'score_version':2}
            r1=arena.ensure_score(folder,'A',dict(base_s))
            r2=arena.ensure_score(folder,'A',dict(base_s,mode='legacy'))
            r3=arena.ensure_score(folder,'A',dict(base_s,mode='standard'))
            r4=arena.ensure_score(folder,'A',dict(base_s,mode='standard'))
            r5=arena.ensure_score(folder,'A',dict(base_s,mode='bogus'))
        assert (r1[0],r2[0],r3[0],r4[0],r5[0])==(71,71,82,82,55) and calls_mode==['legacy','standard','bogus'], calls_mode
        arena.score_cache.clear()

        # Unknown explicit mode is never mapped to legacy or admitted to formal stats buckets.
        assert arena.lane_mode({})=='legacy' and arena.lane_mode({'mode':None}) is None and arena.lane_mode({'mode':'weird'}) is None
        assert arena.round_mode(runs2/'20261226-150000-000002')=='standard'
        unk_dir=runs2/'20261226-160000-000099';unk_dir.mkdir()
        unk_ls=[lane_rec('m_unknown_x',99,True,mode='weird'),lane_rec('m_unknown_y',60,False,mode='weird')]
        (unk_dir/'results.json').write_text(json.dumps(unk_ls),encoding='utf-8')
        h_unk=json.loads(request('/history')[1])
        u_row=next(r for r in h_unk['rounds'] if r['run']=='20261226-160000-000099')
        assert u_row['reason']=='unverified' and u_row['counted'] is False and '模式未知' in u_row['note']
        assert u_row['mode'] is None
        assert all(s['mode'] in arena.MODE_IDS and s['model'] not in ('m_unknown_x','m_unknown_y') for s in h_unk['stats'])
    server.shutdown()

print('PASS')
