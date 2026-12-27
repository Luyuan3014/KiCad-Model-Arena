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
 const drcState={open:false,activeSide:null,returnFocus:null,locateSeq:0,pendingLocate:false,activeLocate:null,
  sides:{A:{status:'idle',data:null,error:'',reqSeq:0,category:'all',type:''},
         B:{status:'idle',data:null,error:'',reqSeq:0,category:'all',type:''}}};
 const DRC_CATS=[['all','全部'],['error','错误'],['warning','警告'],['unconnected','未连接'],['parity','图板差异']];
 const DRC_CAT_LABEL={error:'错误',warning:'警告',unconnected:'未连接',parity:'图板差异'};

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
 const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
 const fmtCoord=v=>num(v)===null?'—':String(v);
 const drcTypeKey=it=>typeof it?.type==='string'&&it.type?'t:'+it.type:'e:';
 const backendLocateReason=it=>({
  missing_pos:'缺少问题自身坐标，无法定位。',
  missing_units:'DRC 报告未提供坐标单位，无法定位。',
  unknown_units:'DRC 报告坐标单位无法识别，无法定位。',
 }[it?.locate_reason]||'缺少可核验坐标，无法定位。');
 function setLocateMessage(text,cls=''){
  const box=$('#drcLocateStatus');if(!box)return;
  box.hidden=!text;box.className='drc-locate-status'+(cls?' '+cls:'');box.textContent=text||'';
 }
 function setViewerDrcContext(st,item){
  if(!st?.drcCtx)return;
  st.drcCtx.replaceChildren();
  if(!item){st.drcCtx.hidden=true;return;}
  st.drcCtx.hidden=false;
  const head=el('div','round-viewer-drc-head');
  head.append(el('strong','','已定位问题'));
  head.append(el('span','drc-badge '+String(item.category||''),DRC_CAT_LABEL[item.category]||'问题'));
  head.append(el('span','round-viewer-drc-type',item.type||'未指定类型'));
  st.drcCtx.append(head);
  const meta=el('div','round-viewer-drc-meta');
  meta.append(el('span','','图层 '+(item.layer||'未提供')));
  meta.append(el('span','','坐标 '+fmtCoord(item.pos_mm?.x)+', '+fmtCoord(item.pos_mm?.y)+' mm'));
  st.drcCtx.append(meta);
  st.drcCtx.append(el('p','round-viewer-drc-note','多层叠图可能遮挡走线（未提供分层导出）。'));
 }
 function clearDrcPins(){views.forEach(st=>{if(st){st.drcPoint=null;st.drcItem=null;setViewerDrcContext(st,null);if(st.renderDrcPin)st.renderDrcPin();}});}
 function clearDrcSelection(){drcState.locateSeq++;drcState.pendingLocate=false;drcState.activeLocate=null;clearDrcPins();setLocateMessage('');}
 function previewCapability(side){
  const s=lanes['AB'.indexOf(side)]||{},pv=s.previews&&typeof s.previews==='object'?s.previews:null;
  const p=pv&&pv.pcb&&typeof pv.pcb==='object'?pv.pcb:null;
  if(!p||p.available!==true)return {available:false,meta:null,reason:'缺少 PCB 预览图'};
  const meta=validMeta(p.meta);
  if(!meta)return {available:true,meta:null,reason:'缺少坐标变换（.view.json）'};
  return {available:true,meta,reason:''};
 }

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
   '<a class="tool-link" id="roundHistory" href="/history-records">返回历史战绩</a>'+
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
   const drcVal=nonNeg(s.drc);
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
    '<div class="round-evidence">'+metric('ERC',nonNeg(s.erc))+
     '<button type="button" class="round-drc-btn" data-side="'+side+'" aria-controls="roundDrcPanel" aria-expanded="false" title="打开 '+side+' 组 DRC 诊断">DRC <b>'+esc(drcVal===null?'—':String(drcVal))+'</b></button>'+
     metric('未连接',nonNeg(s.open))+metric('图板差异',nonNeg(s.parity))+'</div>'+
   '</article>';
  }).join('');
 }

 function validMeta(meta){
  if(!meta||typeof meta!=='object')return null;
  const w=num(meta.w),h=num(meta.h),k=num(meta.k),ox=num(meta.ox),oy=num(meta.oy);
  if(!(w>0&&h>0&&k>0&&ox!==null&&oy!==null))return null;
  const f=Array.isArray(meta.focus)&&meta.focus.length===4?meta.focus.map(num):null;
  if(!f||f.some(v=>v===null)||!(f[2]>0&&f[3]>0))return null;
  return {w,h,k,ox,oy,focus:f};
 }

 function renderPreviews(){
  const host=$('#roundPreviews');
  host.innerHTML='';
  lanes.slice(0,2).forEach((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{};
   const pv=s.previews&&typeof s.previews==='object'?s.previews:null;
   const p=pv&&pv[currentKind]&&typeof pv[currentKind]==='object'?pv[currentKind]:null;
   const available=!!(p&&p.available===true),meta=available?validMeta(p.meta):null;
   const st={seq:++previewSeq,z:1,px:0,py:0,focus:true,loaded:false,meta,side,index:i,available};
   views[i]=st;
   const kindLabel=currentKind==='sch'?'原理图':'PCB',model=modelName(s),effort=typeof s.effort==='string'&&s.effort?s.effort:'—';
   const card=document.createElement('article');
   card.className='round-viewer';card.dataset.side=side;
   card.innerHTML='<div class="round-viewer-head"><div class="round-viewer-title"><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span><b>'+esc(model)+'</b><span class="round-effort">'+esc(effort)+'</span></div>'+
    '<div class="round-viewer-tools"'+(available?'':' hidden')+'><button type="button" data-act="drc-return" hidden title="返回 DRC 问题（Alt+R）" aria-keyshortcuts="Alt+R">返回问题</button><button type="button" data-act="focus" hidden title="切换板框聚焦/完整画布">完整画布</button><button type="button" data-act="out" title="缩小" aria-label="缩小">−</button><button type="button" data-act="fit" title="适应视图" aria-label="适应视图">适应</button><button type="button" data-act="in" title="放大" aria-label="放大">+</button><span class="round-zoom-val" aria-live="polite">100%</span></div></div>'+
    '<div class="round-viewer-drc-context" hidden></div>'+
    '<div class="round-viewport" tabindex="0" role="region" aria-label="'+side+' 组'+kindLabel+'预览"></div>';
   const viewport=card.querySelector('.round-viewport'),tools=card.querySelector('.round-viewer-tools'),focusBtn=card.querySelector('[data-act="focus"]');
   st.drcCtx=card.querySelector('.round-viewer-drc-context');
   if(!available){
    viewport.innerHTML='<div class="round-placeholder">暂无'+kindLabel+'预览</div>';
    host.append(card);return;
   }
   const world=document.createElement('div');world.className='round-world';world.hidden=true;
   const img=document.createElement('img');img.className='round-preview-img';img.alt=side+' 组'+kindLabel+'预览';img.draggable=false;
   const pinsSvg=document.createElementNS('http://www.w3.org/2000/svg','svg');
   pinsSvg.setAttribute('class','round-drc-pins');pinsSvg.setAttribute('aria-hidden','true');
   const placeholder=document.createElement('div');placeholder.className='round-placeholder';placeholder.textContent='正在加载'+kindLabel+'预览…';
   world.append(img,pinsSvg);viewport.append(placeholder,world);
   let resolveReady;
   st.ready=new Promise(resolve=>{resolveReady=resolve;});
   st.img=img;st.world=world;st.pinsSvg=pinsSvg;st.card=card;st.viewport=viewport;
   const hasFocus=!!(meta&&(meta.focus[2]<meta.w-0.5||meta.focus[3]<meta.h-0.5));
   focusBtn.hidden=!hasFocus;if(hasFocus)focusBtn.setAttribute('aria-pressed','true');
   const zoomLabel=tools.querySelector('.round-zoom-val');
   const renderDrcPin=()=>{
    const retBtn=st.card?.querySelector('button[data-act="drc-return"]');
    if(retBtn)retBtn.hidden=!st.drcPoint;
    pinsSvg.replaceChildren();
    const p=st.drcPoint;if(!p||!st.loaded||views[i]!==st)return;
    const w=st.meta?.w||img.naturalWidth||1600,h=st.meta?.h||img.naturalHeight||1120;
    pinsSvg.setAttribute('viewBox','0 0 '+w+' '+h);
    const S=Math.max(st.S||1,0.05),rad=12/S,ns='http://www.w3.org/2000/svg';
    const g=document.createElementNS(ns,'g');
    g.setAttribute('class','round-drc-pin'+(p.category==='unconnected'?' warn':''));
    g.setAttribute('transform','translate('+p.px.toFixed(2)+' '+p.py.toFixed(2)+')');
    const hit=document.createElementNS(ns,'circle');hit.setAttribute('class','round-drc-pin-hit');hit.setAttribute('r',(rad*1.55).toFixed(2));
    const ring=document.createElementNS(ns,'circle');ring.setAttribute('class','round-drc-pin-ring');ring.setAttribute('r',rad.toFixed(2));
    const cross=document.createElementNS(ns,'path');const arm=(rad*0.55).toFixed(2);
    cross.setAttribute('class','round-drc-pin-cross');cross.setAttribute('d','M -'+arm+' 0 H '+arm+' M 0 -'+arm+' V '+arm);
    g.append(hit,ring,cross);pinsSvg.append(g);
   };
   st.renderDrcPin=renderDrcPin;
   const layout=()=>{
    if(views[i]!==st||!st.loaded||!card.isConnected)return;
    const w=st.meta?.w||img.naturalWidth||1600,h=st.meta?.h||img.naturalHeight||1120;
    const r=st.focus&&st.meta?.focus?st.meta.focus:[0,0,w,h];
    const vw=viewport.clientWidth,vh=viewport.clientHeight;if(!vw||!vh)return;
    const base=Math.min(vw/r[2],vh/r[3])*0.94,S=base*st.z;st.S=S;
    world.style.width=(w*S)+'px';world.style.height=(h*S)+'px';
    world.style.left=((vw-r[2]*S)/2-r[0]*S+st.px)+'px';
    world.style.top=((vh-r[3]*S)/2-r[1]*S+st.py)+'px';
    zoomLabel.textContent=Math.round(st.z*100)+'%';
    renderDrcPin();
   };
   const reset=()=>{st.z=1;st.px=0;st.py=0;layout();};
   const zoomBy=f=>{st.z=Math.max(0.5,Math.min(6,st.z*f));layout();};
   st.layout=layout;
   img.addEventListener('load',()=>{if(views[i]!==st)return;st.loaded=true;world.hidden=false;placeholder.hidden=true;layout();resolveReady(true);});
   img.addEventListener('error',()=>{if(views[i]!==st)return;world.hidden=true;placeholder.hidden=false;placeholder.textContent='预览图加载失败';tools.hidden=true;resolveReady(false);});
   tools.addEventListener('click',e=>{
    const b=e.target.closest('button[data-act]');if(!b)return;
    const act=b.dataset.act;
    if(act==='drc-return'){returnToDrcIssue(side);return;}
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
    else if(e.key==='ArrowLeft'){e.preventDefault();st.px+=40;layout();}
    else if(e.key==='ArrowRight'){e.preventDefault();st.px-=40;layout();}
    else if(e.key==='ArrowUp'){e.preventDefault();st.py+=40;layout();}
    else if(e.key==='ArrowDown'){e.preventDefault();st.py-=40;layout();}
   });
   host.append(card);
   img.src='/rounds/'+encodeURIComponent(run)+'/previews/'+side+'/'+currentKind+'.png';
  });
 }

 function sideDrcSummary(side){
  const st=drcState.sides[side],s=lanes['AB'.indexOf(side)]||{},recorded=nonNeg(s.drc);
  if(st.status==='loading')return '正在读取 DRC 报告…';
  if(st.status==='error')return '报告不可用';
  if(st.status==='ok'){
   const c=st.data.counts;
   if(st.data.zero_issues)return '报告有效：真正零问题（0 条）';
   return '共 '+c.total+' 条（错误 '+c.error+' · 警告 '+c.warning+' · 未连接 '+c.unconnected+' · 图板差异 '+c.parity+'）';
  }
  return '结果记录 DRC '+(recorded===null?'—':recorded)+' · 点击加载报告';
 }

 function renderDrcItem(side,it,reportData){
  const card=el('article','drc-item');card.dataset.itemId=String(it.id||'');card.dataset.category=String(it.category||'');
  const head=el('div','drc-item-head');
  head.append(el('span','drc-badge '+String(it.category||''),DRC_CAT_LABEL[it.category]||'问题'));
  head.append(el('strong','drc-item-type',it.type||'未指定类型'));
  head.append(el('span','drc-item-index',(it.source||'')+'['+(Number.isInteger(it.index)?it.index:0)+']'));
  const btn=el('button','drc-locate-btn','定位到 PCB');btn.type='button';
  const cap=previewCapability(side);
  let locText,canLocate=false;
  if(!it.locatable)locText=backendLocateReason(it);
  else if(!cap.available)locText='仅查看坐标：缺少 PCB 预览图';
  else if(!cap.meta)locText='仅查看坐标：缺少坐标变换（.view.json）';
  else{locText='可定位（'+fmtCoord(it.pos_mm?.x)+', '+fmtCoord(it.pos_mm?.y)+' mm）';canLocate=true;}
  if(canLocate){btn.title='在 '+side+' 组 PCB 上高亮并居中';btn.addEventListener('click',()=>locateDrcItem(side,it));}
  else{btn.disabled=true;btn.title=locText;}
  head.append(btn);card.append(head);
  card.append(el('p','drc-item-desc',it.description||'（无原始说明）'));
  const meta=el('div','drc-item-meta');
  const unit=typeof reportData.coordinate_units==='string'?reportData.coordinate_units:'';
  const layer=el('span');layer.append(document.createTextNode('图层：'));layer.append(el('b','',it.layer||'—'));
  const pos=el('span');pos.append(document.createTextNode('坐标：'));pos.append(el('b','',it.pos?fmtCoord(it.pos.x)+', '+fmtCoord(it.pos.y)+(unit?' '+unit:''):'缺少'));
  const loc=el('span');loc.append(document.createTextNode('定位：'));loc.append(el('b','',locText));
  meta.append(layer,pos,loc);card.append(meta);
  const details=el('details','drc-evidence');details.append(el('summary','','展开原始证据'));
  const body=el('div','drc-evidence-body');
  body.append(el('div','drc-evidence-meta','原数组 '+it.source+'['+it.index+'] · 类别 '+(DRC_CAT_LABEL[it.category]||it.category||'—')+' · 严重度 '+(it.severity||'未提供')));
  const evList=el('div','drc-evidence-items');
  if(Array.isArray(it.items)&&it.items.length){
   it.items.forEach(ev=>{
    const row=el('div','drc-evidence-item');
    row.append(el('code','','items['+ev.index+']'));
    row.append(el('span','',ev.description||'（无说明）'));
    row.append(el('span','',ev.pos?'pos '+fmtCoord(ev.pos.x)+', '+fmtCoord(ev.pos.y):'无 pos'));
    row.append(el('code','',ev.uuid||'无 UUID'));
    evList.append(row);
   });
  }else evList.append(el('span','muted','无关联对象证据'));
  body.append(evList);
  const raw=el('pre','drc-raw');raw.textContent=JSON.stringify(it.raw??{},null,2);body.append(raw);
  details.append(body);card.append(details);
  return card;
 }

 function renderDrcPanel(){
  if(!drcState.open)return;
  const sideCards=$('#drcSideCards');sideCards.replaceChildren();
  ['A','B'].forEach(side=>{
   const s=lanes['AB'.indexOf(side)]||{},st=drcState.sides[side];
   const card=el('button','drc-side-card');card.type='button';card.dataset.side=side;
   card.setAttribute('aria-pressed',String(drcState.activeSide===side));
   const head=el('div','drc-side-head');head.append(el('span','lane-tag '+side.toLowerCase(),side));head.append(el('strong','',modelName(s)));
   card.append(head);card.append(el('span','drc-side-summary',sideDrcSummary(side)));
   card.addEventListener('click',()=>{
    drcState.activeSide=side;drcState.locateSeq++;drcState.pendingLocate=false;drcState.activeLocate=null;
    clearDrcPins();setLocateMessage('');renderDrcPanel();
    if(st.status==='idle')loadDrc(side);
   });
   sideCards.append(card);
  });
  const table=$('#drcCompareTable');table.replaceChildren();
  const thead=document.createElement('thead'),hr=document.createElement('tr');
  ['指标','A 组','B 组'].forEach(t=>hr.append(el('th','',t)));thead.append(hr);table.append(thead);
  const tbody=document.createElement('tbody');
  [...DRC_CATS.filter(x=>x[0]!=='all'),['total','合计']].forEach(([cat,label])=>{
   const tr=document.createElement('tr');tr.dataset.cat=cat;tr.append(el('td','',label));
   ['A','B'].forEach(side=>{
    const st=drcState.sides[side];let txt='未加载';
    if(st.status==='loading')txt='…';
    else if(st.status==='error')txt='不可用';
    else if(st.status==='ok')txt=String(st.data.counts[cat]);
    const td=el('td','',txt);td.dataset.side=side;td.dataset.cat=cat;tr.append(td);
   });
   tbody.append(tr);
  });
  table.append(tbody);
  const side=drcState.activeSide,st=side?drcState.sides[side]:null,toolbar=$('#drcToolbar'),itemsHost=$('#drcItems');
  const catBox=$('#drcCategoryFilters'),typeSel=$('#drcTypeFilter');
  catBox.replaceChildren();typeSel.replaceChildren();itemsHost.replaceChildren();
  if(!st)return;
  if(st.status!=='ok'){
   toolbar.hidden=true;
   if(st.status==='loading')itemsHost.append(el('div','drc-state','正在读取 '+side+' 组 DRC 报告…'));
   else if(st.status==='error'){
    const box=el('div','drc-state drc-error','报告不可用：'+(st.error||'未知错误'));box.setAttribute('role','alert');itemsHost.append(box);
   }else itemsHost.append(el('div','drc-state','点击席位卡片加载 DRC 报告。'));
   return;
  }
  const data=st.data,counts=data.counts,allItems=Array.isArray(data.items)?data.items:[];
  toolbar.hidden=false;
  DRC_CATS.forEach(([cat,label])=>{
   const n=cat==='all'?counts.total:counts[cat];
   const b=el('button','',label+' '+n);b.type='button';b.dataset.category=cat;
   b.setAttribute('aria-pressed',String(st.category===cat));
   b.addEventListener('click',()=>{
    st.category=cat;st.type='';clearDrcSelection();renderDrcPanel();
    const next=document.querySelector('#drcCategoryFilters button[data-category="'+cat+'"]');
    if(next)next.focus({preventScroll:true});
   });
   catBox.append(b);
  });
  const byCat=allItems.filter(it=>st.category==='all'||it.category===st.category);
  const keys=[];byCat.forEach(it=>{const k=drcTypeKey(it);if(!keys.includes(k))keys.push(k);});
  if(st.type&&!keys.includes(st.type))st.type='';
  const allOpt=el('option','','全部类型');allOpt.value='';typeSel.append(allOpt);
  keys.forEach(k=>{const opt=el('option','',k==='e:'?'未指定类型':k.slice(2));opt.value=k;typeSel.append(opt);});
  typeSel.value=st.type;
  typeSel.onchange=()=>{st.type=typeSel.value;clearDrcSelection();renderDrcPanel();const next=$('#drcTypeFilter');if(next)next.focus({preventScroll:true});};
  const filtered=byCat.filter(it=>!st.type||drcTypeKey(it)===st.type);
  if(data.zero_issues&&allItems.length===0){itemsHost.append(el('div','drc-state drc-zero','报告有效，未发现 DRC 问题（真正零问题）。'));return;}
  if(!filtered.length){itemsHost.append(el('div','drc-state','当前筛选条件下没有问题；报告共 '+counts.total+' 条。'));return;}
  filtered.forEach(it=>itemsHost.append(renderDrcItem(side,it,data)));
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

 async function loadDrc(side){
  const st=drcState.sides[side];if(!st||st.status==='loading')return;
  const seq=++st.reqSeq;st.status='loading';st.error='';st.http=null;
  if(drcState.open&&drcState.activeSide===side)renderDrcPanel();
  try{
   const r=await fetch('/rounds/'+encodeURIComponent(run)+'/'+side+'/drc',{cache:'no-store'});
   let payload=null;try{payload=await r.json();}catch(_){}
   if(seq!==st.reqSeq)return;
   if(!r.ok){
    st.status='error';st.http=r.status;
    st.error=payload&&typeof payload.error==='string'&&payload.error?payload.error:('HTTP '+r.status);st.data=null;
   }else if(!payload||typeof payload!=='object'||!payload.counts||!Array.isArray(payload.items)){
    st.status='error';st.error='响应格式错误';st.data=null;
   }else{
    st.status='ok';st.data=payload;st.error='';st.category='all';st.type='';
   }
  }catch(e){
   if(seq!==st.reqSeq)return;
   st.status='error';st.error='网络异常';st.data=null;
  }
  if(drcState.open)renderDrcPanel();
 }

 function openDrc(side,trigger){
  if(side!=='A'&&side!=='B')return;
  drcState.open=true;drcState.activeSide=side;
  if(trigger)drcState.returnFocus=trigger;
  drcState.locateSeq++;drcState.pendingLocate=false;drcState.activeLocate=null;
  clearDrcPins();setLocateMessage('');
  const panel=$('#roundDrcPanel');panel.hidden=false;
  document.querySelectorAll('button.round-drc-btn').forEach(b=>b.setAttribute('aria-expanded','true'));
  renderDrcPanel();
  if(drcState.sides[side].status==='idle')loadDrc(side);
  panel.focus({preventScroll:true});panel.scrollIntoView({block:'start'});
 }

 function closeDrc(){
  if(!drcState.open)return;
  drcState.open=false;drcState.locateSeq++;drcState.pendingLocate=false;drcState.activeLocate=null;
  clearDrcPins();setLocateMessage('');
  $('#roundDrcPanel').hidden=true;
  document.querySelectorAll('button.round-drc-btn').forEach(b=>b.setAttribute('aria-expanded','false'));
  const target=drcState.returnFocus;drcState.returnFocus=null;
  if(target&&target.isConnected)target.focus({preventScroll:true});
 }

 function setPreviewKind(kind,fromLocate=false){
  kind=kind==='pcb'?'pcb':'sch';
  if(kind===currentKind&&!fromLocate)return;
  const wasPending=drcState.pendingLocate;
  currentKind=kind;
  document.querySelectorAll('#roundViewSwitch button').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.kind===kind)));
  if(!fromLocate){
   drcState.locateSeq++;drcState.pendingLocate=false;drcState.activeLocate=null;clearDrcPins();
   if(drcState.open)setLocateMessage(wasPending?'定位已取消：视图已切换，未绘制标点。':'',wasPending?'warn':'');
  }
  renderPreviews();
 }

 async function locateDrcItem(side,item){
  if(!item||item.locatable!==true){setLocateMessage(backendLocateReason(item),'warn');return;}
  const seq=++drcState.locateSeq;
  drcState.pendingLocate=true;drcState.activeLocate={side,itemId:item.id};
  clearDrcPins();setLocateMessage('正在定位 '+side+' 组 '+item.id+'…');
  if(currentKind!=='pcb')setPreviewKind('pcb',true);
  const i='AB'.indexOf(side),st=views[i];
  if(!st||!st.available){drcState.pendingLocate=false;setLocateMessage('缺少 PCB 预览图，无法定位。','warn');return;}
  if(!st.meta){drcState.pendingLocate=false;setLocateMessage('缺少 PCB 坐标变换（.view.json），无法定位。','warn');return;}
  const ok=await st.ready;
  if(seq!==drcState.locateSeq||views[i]!==st||currentKind!=='pcb')return;
  drcState.pendingLocate=false;
  if(!ok){setLocateMessage('PCB 预览图加载失败，无法定位。','warn');return;}
  if(st.img.naturalWidth!==st.meta.w||st.img.naturalHeight!==st.meta.h){
   setLocateMessage('PCB 预览图尺寸与坐标变换不一致，已拒绝标点。','warn');return;
  }
  const x=num(item.pos_mm?.x),y=num(item.pos_mm?.y);
  if(x===null||y===null){setLocateMessage(backendLocateReason(item),'warn');return;}
  const px=x*st.meta.k+st.meta.ox,py=y*st.meta.k+st.meta.oy;
  if(!Number.isFinite(px)||!Number.isFinite(py)||px<0||py<0||px>st.meta.w||py>st.meta.h){
   setLocateMessage('问题坐标超出当前 PCB 预览范围，已拒绝标点。','warn');return;
  }
  st.drcPoint={px,py,category:item.category,itemId:item.id};st.drcItem=item;setViewerDrcContext(st,item);
  st.z=Math.max(st.z,2.4);st.layout();
  const r=st.focus&&st.meta.focus?st.meta.focus:[0,0,st.meta.w,st.meta.h],S=st.S||1;
  st.px=(r[0]+r[2]/2-px)*S;st.py=(r[1]+r[3]/2-py)*S;st.layout();
  st.viewport.scrollIntoView({block:'center',inline:'nearest'});
  st.viewport.focus({preventScroll:true});
  setLocateMessage('已定位到 '+side+' 组 PCB：'+item.id+(item.type?' '+item.type:'')+'（'+fmtCoord(x)+', '+fmtCoord(y)+' mm）。','ok');
 }

 function returnToDrcIssue(side){
  const loc=drcState.activeLocate;if(!loc||loc.side!==side)return;
  drcState.open=true;drcState.activeSide=side;$('#roundDrcPanel').hidden=false;
  document.querySelectorAll('button.round-drc-btn').forEach(b=>b.setAttribute('aria-expanded','true'));
  const st=drcState.sides[side];
  if(st.status==='ok'){
   const item=(st.data.items||[]).find(it=>it.id===loc.itemId);
   if(item){
    if(st.category!=='all'&&st.category!==item.category)st.category='all';
    if(st.type&&drcTypeKey(item)!==st.type)st.type='';
   }
  }
  renderDrcPanel();
  const row=[...document.querySelectorAll('#drcItems .drc-item')].find(x=>x.dataset.itemId===loc.itemId);
  if(row){
   row.scrollIntoView({block:'center'});
   const btn=row.querySelector('.drc-locate-btn');
   if(btn&&!btn.disabled)btn.focus({preventScroll:true});
   else{row.tabIndex=-1;row.focus({preventScroll:true});}
  }else{
   const panel=$('#roundDrcPanel');panel.scrollIntoView({block:'start'});panel.focus({preventScroll:true});
  }
 }

 $('#roundViewSwitch').addEventListener('click',e=>{
  const b=e.target.closest('button[data-kind]');if(!b)return;
  setPreviewKind(b.dataset.kind,false);
 });
 document.addEventListener('click',e=>{
  const b=e.target.closest('button.round-drc-btn');if(b)openDrc(b.dataset.side,b);
 });
 $('#drcClose').addEventListener('click',closeDrc);
 $('#roundDrcPanel').addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();closeDrc();}
 });
 document.addEventListener('keydown',e=>{
  if(e.altKey&&!e.ctrlKey&&!e.metaKey&&e.key.toLowerCase()==='r'&&drcState.open&&drcState.activeLocate){
   e.preventDefault();returnToDrcIssue(drcState.activeLocate.side);
  }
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
