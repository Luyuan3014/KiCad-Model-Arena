"""Local HTTP and CLI checks without calling a model or opening KiCad."""
import copy, io, json, shutil, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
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
    with patch.multiple(arena,RUNS=runs,PRICING_FILE=Path(tmp)/'pricing.json',race=lambda:None,run_dir=None,lanes=arena.fresh(),busy=False):
        arena.score_cache.clear()
        state=json.loads(request('/state')[1])
        assert len(state['lanes'])==2
        for s in state['lanes']:
            assert s['score'] is None and s['score_detail']==[] and set(s['groups'])==set(arena.GROUP_MAX)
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
            args=arena.command(folder/side,s['model'],s['effort'])
            assert args[args.index('-m')+1]==model and args[args.index('--effort')+1]==choice['effort']
        url='/files/'+state['run']+'/'
        code,page=request(url)
        assert code==200 and state['run'].encode() in page
        (folder/'results.json').write_text('{"ok":1}',encoding='utf8')
        assert request(url+'results.json')==(200,b'{"ok":1}')
        assert request(url+'../index.html')[0]==404
        assert request('/files/00000000-000000-000000/')[0]==404
        assert request('/open/00000000-000000-000000','')[0]==404
        sc,det=arena.ensure_score(Path(tmp)/'round','A',{'nets':0})
        assert isinstance(sc,(int,float)) and isinstance(det,list) and det
        assert arena.ensure_score(Path(tmp)/'round','A',{'nets':0})==(sc,det)
        assert arena.groups_of(det)['电路连接'][1]==arena.GROUP_MAX['电路连接']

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

        # Restart restores the newest valid round; older records default effort and get scores.
        shutil.rmtree(runs);runs.mkdir()
        d=runs/'20261225-100000-000001';d.mkdir()
        saved=[dict(model=model,effort='high',status='已交卷',calls=5,events=[],seconds=60,sch=1,pcb=1),
               dict(model=model,effort='high',status='已交卷',calls=5,events=[],seconds=60,sch=1,pcb=1)]
        (d/'results.json').write_text(json.dumps(saved,ensure_ascii=False),encoding='utf8')
        folder,restored=arena.latest()
        assert folder==d and len(restored)==2
        legacy=[{k:v for k,v in s.items() if k not in ('effort','score','score_detail')} for s in saved]
        (d/'results.json').write_text(json.dumps(legacy,ensure_ascii=False),encoding='utf8')
        folder,restored=arena.latest()
        assert folder==d and all(s['effort']=='high' and 'score' in s for s in restored)
        bad=runs/'20261225-100000-000002';bad.mkdir()
        (bad/'results.json').write_text('[{"broken":1}]',encoding='utf8')
        assert arena.latest()[0]==d
    server.shutdown()
print('PASS')
