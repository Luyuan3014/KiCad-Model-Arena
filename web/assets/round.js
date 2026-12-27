(function(){
 const {$,esc,minsec,fmtTok}=window.Platform;
 const dataEl=$('#roundData');
 let data;
 try{data=JSON.parse(dataEl.textContent);}catch(e){showFatal('历史复盘数据解析失败，请返回排行榜重试。');return;}

 const run=typeof data.run==='string'?data.run:'';
 const task=data.task&&typeof data.task==='object'?data.task:{};
 const lanes=Array.isArray(data.lanes)?data.lanes:[{},{}];
 const models=data.models&&typeof data.models==='object'?data.models:{};
 const mode=data.mode&&typeof data.mode==='object'?data.mode:{};
 const outcome=data.outcome&&typeof data.outcome==='object'?data.outcome:null;
 const views=[null,null];
 let currentKind='sch',previewSeq=0;

 const num=v=>typeof v==='number'&&Number.isFinite(v)?v:null;
 const nonNeg=v=>{const n=num(v);return n!==null&&n>=0?n:null;};
 const fmtNum=v=>v===null?'—':String(v);
 const modelName=l=>{
  const id=typeof l?.model==='string'?l.model:'';
  return (id&&models[id]?.name)?String(models[id].name):(id||'—');
 };
 const modeLabel=()=>mode.label||({legacy:'传统模式',standard:'标准模式',full:'增强模式',engineer:'自主模式'}[mode.id])||'未知模式';
 const gateInfo=l=>{
  if(l?.audit_status==='complete'){
   if(l.passed===true)return {cls:'ok',txt:'硬门槛通过'};
   if(l.passed===false)return {cls:'no',txt:'未过硬门槛'};
   return {cls:'mut',txt:'硬门槛未确认'};
  }
  return {cls:'mut',txt:l?.audit_status==='pending'?'复核未结束':'复核不完整'};
 };

 function showFatal(msg){
  const box=document.getElementById('roundError');
  if(box){box.hidden=false;box.textContent=msg;}
  const main=document.getElementById('mainContent');
  if(main)main.setAttribute('aria-busy','false');
 }

 function renderHero(){
  document.title='历史复盘 · '+(task.title||task.id||'历史轮次')+' · '+run;
  $('#roundTitle').textContent=task.title||task.id||'历史轮次';
  $('#roundSubtitle').textContent=task.summary||'只读历史轮次复盘；不读取当前比赛状态，也不会修改任何比赛文件。';
  const chips=['<span class="round-chip mono">'+esc(run)+'</span>','<span class="round-chip">'+esc(modeLabel())+'</span>'];
  if(data.series&&Number.isInteger(data.series.index)&&Number.isInteger(data.series.total)&&data.series.total>1)
   chips.push('<span class="round-chip">第 '+esc(data.series.index)+' / '+esc(data.series.total)+' 轮</span>');
  if(task.difficulty)chips.push('<span class="round-chip">'+esc(task.difficulty)+(task.level?' · '+esc(task.level):'')+'</span>');
  const tv=nonNeg(task.task_version??task.version);
  if(tv!==null)chips.push('<span class="round-chip">题 v'+esc(tv)+'</span>');
  const limit=nonNeg(task.limit);
  if(limit!==null)chips.push('<span class="round-chip">限时 '+esc(minsec(limit))+'</span>');
  if(data.legacy||!data.snapshot)chips.push('<span class="round-chip legacy">旧版记录</span>');
  chips.push('<span class="round-chip">只读 · 不轮询</span>');
  $('#roundMeta').innerHTML=chips.join('');
  const nav=data.neighbors&&typeof data.neighbors==='object'?data.neighbors:{};
  const navLink=(id,label)=>id
   ?'<a class="tool-link" id="'+id+'" href="/rounds/'+encodeURIComponent(id==='roundPrev'?nav.older:nav.newer)+'" title="轮次 '+esc(id==='roundPrev'?nav.older:nav.newer)+'">'+label+'</a>'
   :'<span class="tool-link nav-disabled" id="'+id+'" aria-disabled="true">'+label+'</span>';
  $('#roundNav').innerHTML=navLink('roundPrev','← 上一轮')+navLink('roundNext','下一轮 →')+
   '<a class="tool-link" id="roundLeaderboard" href="/leaderboard">返回榜单</a>'+
   '<a class="tool-link" id="roundFiles" href="/files/'+encodeURIComponent(run)+'/">本轮文件</a>';
 }

 function renderVerdict(){
  const counted=!!(outcome&&outcome.counted===true&&['A','B','tie'].includes(outcome.winner));
  let cls='mut',txt='暂不判胜';
  if(counted&&outcome.winner==='A'){cls='ok';txt='A 组胜';}
  else if(counted&&outcome.winner==='B'){cls='ok';txt='B 组胜';}
  else if(counted&&outcome.winner==='tie'){cls='warn';txt='双方平局';}
  else if(outcome&&outcome.reason==='both_failed'){cls='mut';txt='双方均未通过';}
  else if(outcome&&outcome.reason==='mirror'){cls='mut';txt='镜像对局';}
  else if(outcome&&outcome.reason&&outcome.reason!=='pending'){cls='mut';txt='不计正式胜负';}
  const box=$('#roundVerdict');
  box.className='round-verdict '+cls;box.hidden=false;
  $('#roundVerdictText').textContent=txt;
  $('#roundVerdictNote').textContent=outcome&&typeof outcome.note==='string'?outcome.note:'';
 }

 function renderLanes(){
  $('#roundLanes').innerHTML=lanes.slice(0,2).map((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{},gate=gateInfo(s);
   const score=num(s.score),t=s.tokens&&typeof s.tokens==='object'?s.tokens:null;
   const tin=t?nonNeg(t.input):null,cached=t?nonNeg(t.cached):null,tout=t?nonNeg(t.output):null,total=t?nonNeg(t.total):null;
   const tokenTitle=t?('输入 '+fmtNum(tin)+' / 缓存 '+fmtNum(cached)+' / 输出 '+fmtNum(tout)):'无 Token 上报';
   const calls=nonNeg(s.calls),sec=nonNeg(s.seconds),fail=nonNeg(s.tool_failures),trunc=nonNeg(s.truncated_evidence);
   const model=modelName(s),mid=typeof s.model==='string'?s.model:'',effort=typeof s.effort==='string'&&s.effort?s.effort:'—';
   const status=typeof s.status==='string'&&s.status?s.status:'—';
   const stat=(label,val,title)=>'<div class="round-stat"'+(title?' title="'+esc(title)+'"':'')+'><small>'+esc(label)+'</small><strong>'+esc(val)+'</strong></div>';
   const metric=(label,v)=>'<span>'+esc(label)+' <b>'+esc(v===null?'—':String(v))+'</b></span>';
   return '<article class="round-lane" data-side="'+side+'">'+
    '<div class="round-lane-head"><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span>'+
    '<div class="round-lane-title"><h3>'+esc(model)+'</h3><div class="round-lane-model"><code title="'+esc(mid)+'">'+esc(mid||'—')+'</code><span class="round-effort">'+esc(effort)+'</span></div></div>'+
    '<div class="round-lane-score">'+esc(score===null?'—':String(score))+'<small> / 100</small></div></div>'+
    '<div class="round-lane-status"><span class="pill mut">'+esc(status)+'</span><span class="gate-tag '+gate.cls+'">'+esc(gate.txt)+'</span></div>'+
    '<div class="round-stats">'+
     stat('用时',sec===null?'—':minsec(sec))+
     stat('工具调用',calls===null?'—':fmtNum(calls))+
     stat('总 Token',total===null?'—':fmtTok(total),tokenTitle)+
     stat('工具失败',fail===null?'—':fmtNum(fail))+
     '<div class="round-stat wide" title="'+esc(tokenTitle)+'"><small>输入 / 缓存 / 输出 Token</small><strong>'+esc(tin===null?'—':fmtTok(tin))+' / '+esc(cached===null?'—':fmtTok(cached))+' / '+esc(tout===null?'—':fmtTok(tout))+'</strong></div>'+
     stat('证据截断',trunc===null?'—':fmtNum(trunc))+
    '</div>'+
    '<div class="round-evidence">'+metric('ERC',nonNeg(s.erc))+metric('DRC',nonNeg(s.drc))+metric('未连接',nonNeg(s.open))+metric('图板差异',nonNeg(s.parity))+'</div>'+
   '</article>';
  }).join('');
 }

 function validMeta(meta){
  if(!meta||typeof meta!=='object')return null;
  const w=num(meta.w),h=num(meta.h),k=num(meta.k),ox=num(meta.ox),oy=num(meta.oy);
  if(!(w>0&&h>0&&k>0&&ox!==null&&oy!==null))return null;
  const f=Array.isArray(meta.focus)&&meta.focus.length===4?meta.focus.map(num):null;
  if(!f||f.some(v=>v===null)||!(f[2]>0&&f[3]>0))return null;
  return {w,h,focus:f};
 }

 function renderPreviews(){
  const host=$('#roundPreviews');
  host.innerHTML='';
  lanes.slice(0,2).forEach((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{};
   const pv=s.previews&&typeof s.previews==='object'?s.previews:null;
   const p=pv&&pv[currentKind]&&typeof pv[currentKind]==='object'?pv[currentKind]:null;
   const available=!!(p&&p.available===true),meta=available?validMeta(p.meta):null;
   const st={seq:++previewSeq,z:1,px:0,py:0,focus:true,loaded:false,meta};
   views[i]=st;
   const kindLabel=currentKind==='sch'?'原理图':'PCB',model=modelName(s),effort=typeof s.effort==='string'&&s.effort?s.effort:'—';
   const card=document.createElement('article');
   card.className='round-viewer';card.dataset.side=side;
   card.innerHTML='<div class="round-viewer-head"><div class="round-viewer-title"><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span><b>'+esc(model)+'</b><span class="round-effort">'+esc(effort)+'</span></div>'+
    '<div class="round-viewer-tools"'+(available?'':' hidden')+'><button type="button" data-act="focus" hidden title="切换板框聚焦/完整画布">完整画布</button><button type="button" data-act="out" title="缩小" aria-label="缩小">−</button><button type="button" data-act="fit" title="适应视图" aria-label="适应视图">适应</button><button type="button" data-act="in" title="放大" aria-label="放大">+</button><span class="round-zoom-val" aria-live="polite">100%</span></div></div>'+
    '<div class="round-viewport" tabindex="0" role="region" aria-label="'+side+' 组'+kindLabel+'预览"></div>';
   const viewport=card.querySelector('.round-viewport'),tools=card.querySelector('.round-viewer-tools'),focusBtn=card.querySelector('[data-act="focus"]');
   if(!available){
    viewport.innerHTML='<div class="round-placeholder">暂无'+kindLabel+'预览</div>';
    host.append(card);return;
   }
   const world=document.createElement('div');world.className='round-world';world.hidden=true;
   const img=document.createElement('img');img.className='round-preview-img';img.alt=side+' 组'+kindLabel+'预览';img.draggable=false;
   const placeholder=document.createElement('div');placeholder.className='round-placeholder';placeholder.textContent='正在加载'+kindLabel+'预览…';
   world.append(img);viewport.append(placeholder,world);
   const hasFocus=!!(meta&&(meta.focus[2]<meta.w-0.5||meta.focus[3]<meta.h-0.5));
   focusBtn.hidden=!hasFocus;if(hasFocus)focusBtn.setAttribute('aria-pressed','true');
   const zoomLabel=tools.querySelector('.round-zoom-val');
   const layout=()=>{
    if(views[i]!==st||!st.loaded||!card.isConnected)return;
    const w=st.meta?.w||img.naturalWidth||1600,h=st.meta?.h||img.naturalHeight||1120;
    const r=st.focus&&st.meta?.focus?st.meta.focus:[0,0,w,h];
    const vw=viewport.clientWidth,vh=viewport.clientHeight;if(!vw||!vh)return;
    const base=Math.min(vw/r[2],vh/r[3])*0.94,S=base*st.z;
    world.style.width=(w*S)+'px';world.style.height=(h*S)+'px';
    world.style.left=((vw-r[2]*S)/2-r[0]*S+st.px)+'px';
    world.style.top=((vh-r[3]*S)/2-r[1]*S+st.py)+'px';
    zoomLabel.textContent=Math.round(st.z*100)+'%';
   };
   const reset=()=>{st.z=1;st.px=0;st.py=0;layout();};
   const zoomBy=f=>{st.z=Math.max(0.5,Math.min(6,st.z*f));layout();};
   st.layout=layout;
   img.addEventListener('load',()=>{if(views[i]!==st)return;st.loaded=true;world.hidden=false;placeholder.hidden=true;layout();});
   img.addEventListener('error',()=>{if(views[i]!==st)return;world.hidden=true;placeholder.hidden=false;placeholder.textContent='预览图加载失败';tools.hidden=true;});
   tools.addEventListener('click',e=>{
    const b=e.target.closest('button[data-act]');if(!b)return;
    const act=b.dataset.act;
    if(act==='in')zoomBy(1.25);
    else if(act==='out')zoomBy(0.8);
    else if(act==='fit')reset();
    else if(act==='focus'&&hasFocus){
     st.focus=!st.focus;focusBtn.setAttribute('aria-pressed',String(st.focus));
     focusBtn.textContent=st.focus?'完整画布':'聚焦板框';reset();
    }
   });
   viewport.addEventListener('wheel',e=>{
    if(!st.loaded)return;e.preventDefault();
    const r=viewport.getBoundingClientRect(),cx=e.clientX-r.left-r.width/2,cy=e.clientY-r.top-r.height/2;
    const z2=Math.max(0.5,Math.min(6,st.z*(e.deltaY<0?1.14:0.88))),k=z2/st.z;
    st.px=cx-(cx-st.px)*k;st.py=cy-(cy-st.py)*k;st.z=z2;layout();
   },{passive:false});
   let drag=null;
   viewport.addEventListener('pointerdown',e=>{
    if(e.button!==0||!st.loaded)return;
    drag={x:e.clientX,y:e.clientY,px:st.px,py:st.py};
    viewport.classList.add('dragging');try{viewport.setPointerCapture(e.pointerId)}catch(_){}
   });
   viewport.addEventListener('pointermove',e=>{
    if(!drag)return;st.px=drag.px+e.clientX-drag.x;st.py=drag.py+e.clientY-drag.y;layout();
   });
   const endDrag=e=>{if(!drag)return;drag=null;viewport.classList.remove('dragging');try{viewport.releasePointerCapture(e.pointerId)}catch(_){}};
   viewport.addEventListener('pointerup',endDrag);viewport.addEventListener('pointercancel',endDrag);
   viewport.addEventListener('dblclick',reset);
   viewport.addEventListener('keydown',e=>{
    if(e.key==='+'||e.key==='='){e.preventDefault();zoomBy(1.25);}
    else if(e.key==='-'){e.preventDefault();zoomBy(0.8);}
    else if(e.key==='0'){e.preventDefault();reset();}
   });
   host.append(card);
   img.src='/rounds/'+encodeURIComponent(run)+'/previews/'+side+'/'+currentKind+'.png';
  });
 }

 function renderScoreDetail(){
  const cards=lanes.slice(0,2).map((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{},model=modelName(s);
   const effort=typeof s.effort==='string'&&s.effort?s.effort:'—';
   const det=Array.isArray(s.score_detail)?s.score_detail:[];
   let body;
   if(!det.length){
    body='<div class="round-score-empty">该轮未保存逐项评分明细；总分保留，分项按缺失显示，不按 0 分参与比较。</div>';
   }else{
    body='<table class="round-score-table"><thead><tr><th>分组</th><th>评分项</th><th>得分</th><th>判定依据</th></tr></thead><tbody>'+det.map(it=>{
     const o=it&&typeof it==='object'?it:{};
     const g=typeof o.group==='string'?o.group:'',n=typeof o.name==='string'?o.name:'';
     const got=num(o.got),mx=num(o.max),note=typeof o.note==='string'?o.note:'';
     const sc=got===null||mx===null?'—':fmtNum(got)+' / '+fmtNum(mx);
     return '<tr><td>'+esc(g||'—')+'</td><td>'+esc(n||'—')+'</td><td class="score">'+esc(sc)+'</td><td class="note">'+esc(note||'—')+'</td></tr>';
    }).join('')+'</tbody></table>';
   }
   return '<article class="round-score-card" data-side="'+side+'"><h3><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span><span>'+esc(model)+'</span><span class="round-effort">'+esc(effort)+'</span></h3>'+body+'</article>';
  }).join('');
  $('#roundScoreDetail').innerHTML='<div class="round-score-grid">'+cards+'</div>';
 }

 function renderBrief(){
  const brief=typeof data.brief==='string'?data.brief:'',sec=$('#roundBriefSection');
  if(!brief){sec.hidden=true;return;}
  sec.hidden=false;$('#roundBrief').textContent=brief;
 }

 function renderCompare(){
  const section=$('#reviewCompare');
  if(!window.ReviewCompare){section.hidden=true;return;}
  try{
   window.ReviewCompare.render(section,{...data,busy:false,run,lanes,models,outcome,
    compareSource:'本轮磁盘结果、题目快照与受限预览文件'});
  }catch(e){section.hidden=true;}
 }

 $('#roundViewSwitch').addEventListener('click',e=>{
  const b=e.target.closest('button[data-kind]');if(!b)return;
  currentKind=b.dataset.kind==='pcb'?'pcb':'sch';
  document.querySelectorAll('#roundViewSwitch button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  renderPreviews();
 });
 window.addEventListener('resize',()=>views.forEach(st=>st?.layout?.()));

 function boot(){
  try{
   renderHero();renderVerdict();renderLanes();renderPreviews();renderCompare();renderScoreDetail();renderBrief();
  }catch(e){
   showFatal('历史复盘渲染失败（'+(e?.message||'未知错误')+'），请返回排行榜重试。');
  }finally{
   $('#mainContent').setAttribute('aria-busy','false');
  }
 }
 boot();
})();
