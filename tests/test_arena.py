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
import arena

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
        assert json.loads(request('/history')[1])['rounds']==[]
        model=next(iter(arena.OPTIONS))
        models=list(arena.OPTIONS)
        mA,mB=(models*2)[:2]
        levels=arena.OPTIONS[model]['efforts']
        choices=[dict(model=model,effort=e) for e in (levels[0],levels[-1])]
        for bad in [[],None,[choices[0]],[{},{}],[choices[0],dict(model=model,effort='unknown')],
                    [choices[0],dict(model='../invalid',effort=levels[0])]]:
            assert request('/start',json.dumps(bad))[0]==400
        assert not runs.exists()
        assert request('/start',json.dumps(choices))[0]==200
        assert request('/start',json.dumps(choices))[0]==409
        arena.busy=False
        state=json.loads(request('/state')[1])
        folder=arena.run_dir
        for side,s,choice in zip('AB',state['lanes'],choices):
            assert s['model']==model and s['effort']==choice['effort']
            assert s['tokens'] is None and s['cost'] is None and set(s['groups'])==set(arena.GROUP_MAX)
            args=arena.command(folder/side,s['model'],s['effort'])
            assert args[args.index('-m')+1]==model and args[args.index('--effort')+1]==choice['effort']
        assert state['pricing']['currency']=='¥'
        url='/files/'+state['run']+'/'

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
            for k in ('effort','score','score_detail','usage'):s.pop(k,None)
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
            d=dict(model=model,effort=effort,status=status,calls=5,events=[],seconds=60,sch=1,pcb=1,
                   nets=16,footprints=20,erc=0,drc=0,open=0,parity=0,passed=passed,usage=usage or dict(u))
            if score is not None:d['score']=score
            return d
        fixtures=[
            ('20261225-100000-000001',[mk(mA,'high',score=80,passed=True),mk(mB,'high',score=95,passed=False)],'A',True),
            ('20261225-100000-000002',[mk(mA,'high',score=70),mk(mB,'high',score=70)],'tie',True),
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

        h=json.loads(request('/history')[1])
        assert len(h['rounds'])==4 and h['rounds'][0]['run']=='20261225-100000-000004'
        by_run={r['run']:r for r in h['rounds']}
        assert by_run['20261225-100000-000001']['winner']=='A' and by_run['20261225-100000-000001']['counted'] is True
        assert by_run['20261225-100000-000002']['winner']=='tie' and by_run['20261225-100000-000002']['counted'] is True
        assert by_run['20261225-100000-000003']['counted'] is False and by_run['20261225-100000-000003']['mirror'] is True
        assert by_run['20261225-100000-000004']['counted'] is False
        assert all('score_detail' not in l and 'events' not in l for r in h['rounds'] for l in r['lanes'])
        assert isinstance(by_run['20261225-100000-000004']['lanes'][0]['score'],(int,float))  # legacy score computed

        stats={(s['model'],s['effort']):s for s in h['stats']}
        a_high=stats[(mA,'high')]
        assert (a_high['wins'],a_high['losses'],a_high['draws'],a_high['games'])==(1,0,1,2)
        assert a_high['rounds']==4 and a_high['passes']==1  # R3 mirror occupies two seats
        b_high=stats[(mB,'high')]
        assert (b_high['wins'],b_high['losses'],b_high['draws'],b_high['games'])==(0,1,1,2)
        assert stats[(mA,'low')]['games']==0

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
print('PASS')
