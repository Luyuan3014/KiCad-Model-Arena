"""Local HTTP and CLI checks without calling a model or opening KiCad."""
import json, shutil, tempfile, threading
from http.client import HTTPConnection
from pathlib import Path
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
    with patch.multiple(arena,RUNS=runs,race=lambda:None,run_dir=None,lanes=arena.fresh(),busy=False):
        arena.score_cache.clear()
        state=json.loads(request('/state')[1])
        assert len(state['lanes'])==2
        for s in state['lanes']:
            assert s['score'] is None and s['score_detail']==[] and set(s['groups'])==set(arena.GROUP_MAX)
        model=next(iter(arena.OPTIONS))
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
