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
 let drcCtl=null;
 const DRC_CAT_LABEL=window.DrcDiagnosis.DRC_CAT_LABEL,backendLocateReason=window.DrcDiagnosis.backendLocateReason;

 const num=v=>typeof v==='number'&&Number.isFinite(v)?v:null;
 const nonNeg=v=>{const n=num(v);return n!==null&&n>=0?n:null;};
 const fmtNum=v=>v===null?'—':String(v);
 const modelName=l=>{
  const id=typeof l?.model==='string'?l.model:'';
  return (id&&models[id]?.name)?String(models[id].name):(id||'—');
 };
 const modeLabel=()=>mode.label||({legacy:'传统模式',standard:'标准模式',full:'增强模式',engineer:'自主模式'}[mode.id])||'未知模式';
 const gateInfo=l=>{
  if(l?.archive_only===true||l?.audit_status==='archive')return {cls:'mut',txt:'历史档案（不计分）'};
  if(l?.audit_status==='complete'){
   if(l.passed===true)return {cls:'ok',txt:'硬门槛通过'};
   if(l.passed===false)return {cls:'no',txt:'未过硬门槛'};
   return {cls:'mut',txt:'硬门槛未确认'};
  }
  return {cls:'mut',txt:l?.audit_status==='pending'?'复核未结束':'复核不完整'};
 };
 const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
 const fmtCoord=v=>num(v)===null?'—':String(v);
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
  const layers=Array.isArray(st.meta?.layers)&&st.meta.layers.length?st.meta.layers.join('、'):(item.layer||'未提供');
  st.drcCtx.append(el('p','round-viewer-drc-note','图例：十字环为当前定位点（未连接项为琥珀色）；导出图层：'+layers+'。多层叠图可能遮挡走线（未提供分层导出）。'));
  const acts=el('div','drc-context-acts');
  const btn=(text,key,val)=>{const b=el('button','',text);b.type='button';b.dataset[key]=val;b.dataset.drcSide=st.side;return b;};
  acts.append(btn('上一处','drcStep','-1'),btn('下一处','drcStep','1'),btn('复位视图','drcReset',''),btn('返回问题','drcReturn',''));
  st.drcCtx.append(acts);
 }
 function clearDrcPins(){views.forEach(st=>{if(st){st.drcPoint=null;st.drcItem=null;setViewerDrcContext(st,null);if(st.renderDrcPin)st.renderDrcPin();}});}
 function previewCapability(side){
  const s=lanes['AB'.indexOf(side)]||{},pv=s.previews&&typeof s.previews==='object'?s.previews:null;
  const p=pv&&pv.pcb&&typeof pv.pcb==='object'?pv.pcb:null;
  if(!p||p.available!==true)return {available:false,meta:null,reason:'缺少 PCB 预览图'};
  const meta=validMeta(p.meta,'pcb');
  if(!meta)return {available:true,meta:null,reason:'缺少坐标变换或有效绑定（.view.json）'};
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
   const svChip=lanes[0]&&lanes[0].score_version!==undefined?lanes[0].score_version:task.score_version;
   if(svChip===2)chips.push('<span class="round-chip">评分 v2</span>');
  const limit=nonNeg(task.limit);
  if(limit!==null)chips.push('<span class="round-chip">限时 '+esc(minsec(limit))+'</span>');
  if(data.archive_only||data.legacy||!data.snapshot)chips.push('<span class="round-chip legacy">'+(data.archive_only?'历史档案（不计分）':'历史档案')+'</span>');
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
  else if(outcome&&outcome.reason==='unscored'){cls='mut';txt='历史档案（不计分）';}
  else if(outcome&&outcome.reason&&outcome.reason!=='pending'){cls='mut';txt='不计正式胜负';}
  const box=$('#roundVerdict');
  box.className='round-verdict '+cls;box.hidden=false;
  $('#roundVerdictText').textContent=txt;
  $('#roundVerdictNote').textContent=outcome&&typeof outcome.note==='string'?outcome.note:'';
 }

 function renderLanes(){
  $('#roundLanes').innerHTML=lanes.slice(0,2).map((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{},gate=gateInfo(s);
   const archive=s.archive_only===true||s.audit_status==='archive';
   const score=archive?null:num(s.score),t=s.tokens&&typeof s.tokens==='object'?s.tokens:null;
   const tin=t?nonNeg(t.input):null,cached=t?nonNeg(t.cached):null,tout=t?nonNeg(t.output):null,total=t?nonNeg(t.total):null;
   const tokenTitle=t?('输入 '+fmtNum(tin)+' / 缓存 '+fmtNum(cached)+' / 输出 '+fmtNum(tout)):'无 Token 上报';
   const calls=nonNeg(s.calls),sec=nonNeg(s.seconds),fail=nonNeg(s.tool_failures),trunc=nonNeg(s.truncated_evidence);
   const model=modelName(s),mid=typeof s.model==='string'?s.model:'',effort=typeof s.effort==='string'&&s.effort?s.effort:'—';
   const status=typeof s.status==='string'&&s.status?s.status:'—';
   const drcVal=nonNeg(s.drc),rawV=num(s.raw_score);
   const v2Meta=archive?'<div class="round-v2-lane-meta muted" style="padding:4px 11px 8px;font-size:12px">'+esc(s.archive_reason||'旧版/无版本/非法评分版本，仅作不可计分历史档案')+'</div>'
    :(s.score_version===2?'<div class="round-v2-lane-meta muted" style="padding:4px 11px 8px;font-size:12px">评分 v2 · 原始分（六项合计） '+esc(rawV===null?'—':fmtNum(rawV))+' · 最终分 '+esc(score===null?'—':fmtNum(score))+'</div>':'');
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
     metric('未连接',nonNeg(s.open))+metric('图板差异',nonNeg(s.parity))+'</div>'+v2Meta+
   '</article>';
  }).join('');
 }

 function validMeta(meta,kind){return window.DrcDiagnosis.validPreviewMeta(meta,kind);}

 function renderPreviews(){
  const host=$('#roundPreviews');
  host.innerHTML='';
  lanes.slice(0,2).forEach((l,i)=>{
   const side='AB'[i],s=l&&typeof l==='object'?l:{};
   const pv=s.previews&&typeof s.previews==='object'?s.previews:null;
   const p=pv&&pv[currentKind]&&typeof pv[currentKind]==='object'?pv[currentKind]:null;
   const available=!!(p&&p.available===true),meta=available?validMeta(p.meta,currentKind):null;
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
   const reset=()=>{st.z=1;st.px=0;st.py=0;layout();};st.reset=reset;
   const zoomBy=f=>{st.z=Math.max(0.5,Math.min(6,st.z*f));layout();};
   st.layout=layout;
   img.addEventListener('load',()=>{if(views[i]!==st)return;st.loaded=true;world.hidden=false;placeholder.hidden=true;layout();resolveReady(true);});
   img.addEventListener('error',()=>{if(views[i]!==st)return;world.hidden=true;placeholder.hidden=false;placeholder.textContent='预览图加载失败';tools.hidden=true;resolveReady(false);});
   tools.addEventListener('click',e=>{
    const b=e.target.closest('button[data-act]');if(!b)return;
    const act=b.dataset.act;
    if(act==='drc-return'){drcCtl?.returnToItem(side);return;}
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
   const baseUrl='/rounds/'+encodeURIComponent(run)+'/previews/'+side+'/'+currentKind+'.png';
   img.src=baseUrl+(meta?'?pv='+encodeURIComponent(meta.png_sha256):'');
  });
 }

 function renderV2Extra(s){
  if(s?.archive_only===true||s?.audit_status==='archive')
   return '<div class="round-v2-extra" style="padding:4px 11px 10px;border-bottom:1px solid var(--line);font-size:12px;line-height:1.5"><b>历史档案（不计分）</b><div class="muted" style="margin-top:4px">'+esc(s.archive_reason||'旧版/无版本/非法评分版本，不补算、不计胜负及均分、不写回。')+'</div></div>';
  const stLabel={pass:'通过',fail:'失败',unknown:'无法推断'};
  const ulStyle='margin:4px 0;padding-left:18px',liStyle='margin-bottom:4px;overflow-wrap:anywhere';
  const rawV=num(s.raw_score),scV=num(s.score);
  const caps=Array.isArray(s.score_caps)?s.score_caps.filter(c=>c&&typeof c==='object'):[];
  const capsItems=caps.length?caps.map(c=>{
   const rs=Array.isArray(c.reasons)?c.reasons.join('；'):'';
   const ev=Array.isArray(c.evidence)?c.evidence.slice(0,3).join('；'):'';
   return '<li style="'+liStyle+'">上限 <b>'+esc(c.limit??'—')+'</b> 分（'+(c.effective?'实际生效':'同时触发未生效')+'）：'+esc(rs||'—')+(ev?'<br><small class="muted">证据：'+esc(ev)+'</small>':'')+'</li>';
  }).join(''):'<li style="'+liStyle+'">未触发 49/59/79 分上限。</li>';
  const pr=Array.isArray(s.passed_reasons)?s.passed_reasons.filter(x=>typeof x==='string'):[];
  const prHtml=pr.length?'<ul style="'+ulStyle+'">'+pr.map(x=>'<li style="'+liStyle+'">'+esc(x)+'</li>').join('')+'</ul>'
   :'<p class="muted" style="margin:4px 0">'+(s.passed===true&&s.audit_status==='complete'?'硬门槛通过。':'未保存具体原因。')+'</p>';
  const fc=Array.isArray(s.functional_checks)?s.functional_checks.filter(r=>r&&typeof r==='object'):[];
  const cyc=fc.find(r=>r.rule==='five_step_cycle');
  const cycHtml=cyc?('<p style="margin:4px 0;overflow-wrap:anywhere"><b>五拍循环结论</b>（'+esc(stLabel[cyc.status]||cyc.status||'—')+'）：'+esc(cyc.actual||'')+'</p>'):'';
  const funcTitle=cyc?'五拍循环与引脚功能核对':'功能规则核对';
  const fcItems=fc.map(r=>'<li style="'+liStyle+'"><b>'+esc(r.name||r.rule||'')+'</b>［'+esc(stLabel[r.status]||r.status||'—')+'］<br>期望：'+esc(r.expected||'')+'<br>实际：'+esc(r.actual||'')+'<br><small class="muted">影响：'+esc(r.impact||'')+'</small></li>').join('');
  return '<div class="round-v2-extra" style="padding:4px 11px 10px;border-bottom:1px solid var(--line);font-size:12px;line-height:1.5">'
   +'<div style="margin:4px 0 6px"><b>最终分</b> '+esc(scV===null?'—':fmtNum(scV))+' / 100 · <b>原始分（六项合计）</b> '+esc(rawV===null?'—':fmtNum(rawV))+' · 评分 v2</div>'
   +'<div style="font-weight:600;margin-top:6px">封顶原因与实际上限</div><ul style="'+ulStyle+'">'+capsItems+'</ul>'
   +'<div style="font-weight:600;margin-top:6px">硬门槛与复核结果</div>'+prHtml
   +'<div style="font-weight:600;margin-top:6px">'+funcTitle+'</div>'+cycHtml
   +'<details class="round-func-list"><summary>逐条功能规则（'+fc.length+' 条）</summary><ul style="'+ulStyle+'">'+fcItems+'</ul></details>'
   +'<div class="muted" style="margin-top:4px;font-size:11px">'+esc(s.scope_note||'按统一 V2 规则核验当前源文件、网表与报告')+'</div>'
   +'</div>';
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
   return '<article class="round-score-card" data-side="'+side+'"><h3><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span><span>'+esc(model)+'</span><span class="round-effort">'+esc(effort)+'</span></h3>'+renderV2Extra(s)+body+'</article>';
  }).join('');
  $('#roundScoreDetail').innerHTML='<div class="round-score-grid">'+cards+'</div>';
 }function renderBrief(){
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

 function setPreviewKind(kind,fromLocate=false){
  kind=kind==='pcb'?'pcb':'sch';
  if(kind===currentKind&&!fromLocate)return;
  const wasPending=drcCtl?drcCtl.isPending():false;
  currentKind=kind;
  document.querySelectorAll('#roundViewSwitch button').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.kind===kind)));
  if(!fromLocate){
   if(drcCtl)drcCtl.clearLocate(wasPending?'定位已取消：视图已切换，未绘制标点。':'',wasPending?'warn':'');
   else clearDrcPins();
  }
  renderPreviews();
 }

 async function locateDrcItem(side,item,ctx){
  const cap=previewCapability(side),i='AB'.indexOf(side);
  if(!cap.available||!cap.meta)return {ok:false,message:'缺少可定位的 PCB 预览或坐标变换。',cls:'warn'};
  if(currentKind!=='pcb')setPreviewKind('pcb',true);
  const st=views[i];
  if(!st||!st.available)return {ok:false,message:'缺少 PCB 预览图，无法定位。',cls:'warn'};
  if(!st.meta)return {ok:false,message:'缺少 PCB 坐标变换（.view.json），无法定位。',cls:'warn'};
  if(st.meta.png_sha256!==ctx.previewToken||!ctx.isCurrent())return {ok:false,cancelled:true};
  const ok=await st.ready;
  if(!ctx.isCurrent()||views[i]!==st||currentKind!=='pcb')return {ok:false,cancelled:true};
  if(!ok)return {ok:false,message:'PCB 预览图加载失败，无法定位。',cls:'warn'};
  if(st.img.naturalWidth!==st.meta.w||st.img.naturalHeight!==st.meta.h)
   return {ok:false,message:'PCB 预览图尺寸与坐标变换不一致，已拒绝标点。',cls:'warn'};
  const capNow=previewCapability(side);
  if(!capNow.meta||capNow.meta.png_sha256!==ctx.previewToken||st.meta.png_sha256!==ctx.previewToken)
   return {ok:false,message:'预览版本已变化，已拒绝标点。',cls:'warn'};
  const x=num(item.pos_mm?.x),y=num(item.pos_mm?.y);
  if(x===null||y===null)return {ok:false,message:backendLocateReason(item),cls:'warn'};
  const px=x*st.meta.k+st.meta.ox,py=y*st.meta.k+st.meta.oy;
  if(!Number.isFinite(px)||!Number.isFinite(py)||px<0||py<0||px>st.meta.w||py>st.meta.h)
   return {ok:false,message:'问题坐标超出当前 PCB 预览范围，已拒绝标点。',cls:'warn'};
  st.drcPoint={px,py,category:item.category,itemId:item.id};st.drcItem=item;setViewerDrcContext(st,item);
  st.z=Math.max(st.z,2.4);st.layout();
  const r=st.focus&&st.meta.focus?st.meta.focus:[0,0,st.meta.w,st.meta.h],S=st.S||1;
  st.px=(r[0]+r[2]/2-px)*S;st.py=(r[1]+r[3]/2-py)*S;st.layout();
  st.viewport.scrollIntoView({block:'center',inline:'nearest'});
  st.viewport.focus({preventScroll:true});
  return {ok:true,message:'已定位到 '+side+' 组 PCB：'+item.id+(item.type?' '+item.type:'')+'（'+fmtCoord(x)+', '+fmtCoord(y)+' mm）。',cls:'ok'};
 }

 drcCtl=window.DrcDiagnosis.create({
  run:()=>run,lanes:()=>lanes,
  modelName:side=>modelName(lanes['AB'.indexOf(side)]||{}),
  previewCapability,
  isBusy:()=>false,
  onClear:()=>clearDrcPins(),
  onLocate:(side,item,ctx)=>locateDrcItem(side,item,ctx),
  onResetView:side=>{const st=views['AB'.indexOf(side)];if(st?.reset)st.reset();}
 });

 $('#roundViewSwitch').addEventListener('click',e=>{
  const b=e.target.closest('button[data-kind]');if(!b)return;
  setPreviewKind(b.dataset.kind,false);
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
