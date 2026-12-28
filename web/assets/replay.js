(function(){
 const {$,esc}=window.Platform;
 const RUN_RE=/^\d{8}-\d{6}-\d{6}$/;
 let initMeta=null;
 try{initMeta=JSON.parse($('#replayData').textContent);}catch(e){
  const b=$('#roundError')||$('#replayError');
  if(b){b.hidden=false;b.textContent='回放数据解析失败。';}
  return;
 }

 const MS_LABEL={first_drc_call:'首次调用 DRC',first_drc_pass:'首次 DRC 通过（证实）',submit:'交卷',stop:'停止',timeout:'超时'};
 const STATUS_LABEL={started:'开始',completed:'完成',failed:'失败'};
 const KIND_LABEL={sch:'原理图',pcb:'PCB'};
 const state={
  run:typeof initMeta.run==='string'?initMeta.run:'',
  kind:'sch',cursorMs:0,durationMs:1000,speed:1,playing:false,legacyMode:false,
  sides:[null,null],meta:initMeta,loadSeq:0,
 };
 const cards=[];
 const sidePre=[null,null],sideGen=[0,0];
 const activePreloaders=new Set();
 let prefetchImgs=[],prefetchTimer=0,prefetchSig='',indexCtrl=null,rafId=0,lastTick=0;

 function cmpFrame(a,b){return a.t_ms-b.t_ms||a.frame-b.frame;}

 // Pure frame selection: latest (t_ms, frame) with t_ms <= cursor; never pull future frames.
 function selectFrame(list,tMs){
  if(!Array.isArray(list)||!list.length||!Number.isFinite(tMs))return null;
  let best=null;
  for(const f of list){
   if(!f||!Number.isInteger(f.frame)||!Number.isFinite(f.t_ms)||f.t_ms>tMs)continue;
   if(!best||f.t_ms>best.t_ms||(f.t_ms===best.t_ms&&f.frame>best.frame))best=f;
  }
  return best;
 }

 function fmtMs(ms){
  ms=Math.max(0,Math.round(Number(ms)||0));
  const m=Math.floor(ms/60000),s=Math.floor(ms/1000)%60,rem=ms%1000;
  return String(m).padStart(2,'0')+':'+String(s).padStart(2,'0')+'.'+String(rem).padStart(3,'0');
 }
 function setText(node,txt){if(node&&node.textContent!==txt)node.textContent=txt;}

 function buildCards(){
  const host=$('#replayPreviews');
  host.innerHTML='';
  for(let i=0;i<2;i++){
   const side='AB'[i];
   const el=document.createElement('article');
   el.className='round-viewer replay-viewer';
   el.id='replayCard'+side;
   el.dataset.side=side;el.dataset.mode='replay';el.dataset.state='loading';
   el.dataset.frame='';el.dataset.tMs='';el.dataset.kind='sch';el.dataset.loading='false';el.dataset.terminal='false';
   el.innerHTML='<div class="round-viewer-head"><div class="round-viewer-title"><span class="lane-tag '+side.toLowerCase()+'">'+side+'</span><b class="replay-model"></b><span class="round-effort replay-effort"></span></div>'+
    '<span class="pill mut replay-side-status">加载中</span></div>'+
    '<div class="replay-card-sub"><span class="replay-frame-label">加载中…</span><span class="replay-card-kind"></span></div>'+
    '<div class="round-viewport replay-viewport" role="region" aria-label="'+side+' 组同步回放画面">'+
     '<img class="round-preview-img replay-frame-img" alt="'+side+' 组回放图像" hidden>'+
     '<div class="round-placeholder replay-placeholder">正在加载回放…</div></div>';
   host.appendChild(el);
   cards.push({
    el,model:el.querySelector('.replay-model'),effort:el.querySelector('.replay-effort'),
    status:el.querySelector('.replay-side-status'),caption:el.querySelector('.replay-frame-label'),
    kindText:el.querySelector('.replay-card-kind'),img:el.querySelector('.replay-frame-img'),
    ph:el.querySelector('.replay-placeholder'),committedKey:'',pendingKey:'',failedKey:''
   });
  }
 }

 function frameUrl(run,side,frame){return '/rounds/'+encodeURIComponent(run)+'/replay/'+side+'/frames/'+frame+'.png';}

 function cancelSidePre(i){
  sideGen[i]++;
  if(cards[i])cards[i].pendingKey='';
  const pre=sidePre[i];
  if(pre){
   pre.onload=null;pre.onerror=null;
   activePreloaders.delete(pre);
   try{pre.src='';}catch(_){}
   if(sidePre[i]===pre)sidePre[i]=null;
  }
 }

 function clearPrefetch(){
  clearTimeout(prefetchTimer);prefetchTimer=0;
  for(const im of prefetchImgs){try{im.src='';}catch(_){}}
  prefetchImgs=[];
 }

 function setPlaceholder(i,mode,stateName,placeholderText,captionText){
  cancelSidePre(i);
  const c=cards[i],kind=state.kind;
  c.el.dataset.mode=mode;c.el.dataset.state=stateName;c.el.dataset.frame='';c.el.dataset.tMs='';
  c.el.dataset.kind=kind;c.el.dataset.loading='false';c.el.dataset.terminal='false';
  c.committedKey='';c.failedKey='';
  c.img.hidden=true;c.ph.hidden=false;c.ph.textContent=placeholderText;
  setText(c.caption,captionText);setText(c.kindText,KIND_LABEL[kind]||kind);
  if(stateName==='waiting')setText(c.status,'等待出图');
 }

 function updateSideStatusLabel(i){
  const c=cards[i],sm=state.sides[i];
  if(state.legacyMode){setText(c.status,'本轮未采集回放');c.status.className='pill mut replay-side-status';return;}
  let txt='时间轴定位';
  if(sm&&!sm.captured)txt='该席未采集回放';
  else{
   const list=sm.byKind[state.kind]||[];
   const cur=selectFrame(list,state.cursorMs);
   const isLast=list.length>0&&list[list.length-1]===cur;
   const after=sm.submitMs!==null&&state.cursorMs>=sm.submitMs;
   if(after&&isLast)txt='已交卷 · 定格末帧';
   else if(after)txt='已交卷 · 最近帧';
   else if(state.playing)txt='回放中';
   else if(c.el.dataset.state==='waiting')txt='等待出图';
   else txt='已暂停';
  }
  setText(c.status,txt);
  c.status.className='pill '+(state.playing?'ok':'mut')+' replay-side-status';
 }

 function commitReplayFrame(i,sm,cur,key,url){
  const c=cards[i],list=sm.byKind[state.kind]||[];
  const isLast=list.length>0&&list[list.length-1]===cur;
  const after=sm.submitMs!==null&&state.cursorMs>=sm.submitMs;
  const terminal=after&&isLast;
  if(url)c.img.src=url;
  c.img.hidden=false;c.ph.hidden=true;c.committedKey=key;
  c.el.dataset.mode='replay';c.el.dataset.frame=String(cur.frame);c.el.dataset.tMs=String(cur.t_ms);
  c.el.dataset.kind=state.kind;c.el.dataset.state=after?'submitted':'ready';
  c.el.dataset.terminal=terminal?'true':'false';c.el.dataset.loading='false';
  setText(c.caption,'第 '+cur.frame+' 帧 · '+(cur.t_ms/1000).toFixed(3)+' s'+(terminal?' · 定格末帧':''));
  setText(c.kindText,KIND_LABEL[state.kind]||state.kind);
  updateSideStatusLabel(i);
 }

 function startImagePre(i,key,url,mode,expectedFrame){
  const c=cards[i];
  cancelSidePre(i);
  c.pendingKey=key;c.failedKey='';
  const myGen=sideGen[i],mySeq=state.loadSeq,myRun=state.run,myKind=state.kind;
  const pre=new Image();
  sidePre[i]=pre;activePreloaders.add(pre);
  c.el.dataset.loading='true';
  const cleanup=()=>{
   activePreloaders.delete(pre);pre.onload=null;pre.onerror=null;
   if(c.pendingKey===key)c.pendingKey='';
   if(sidePre[i]===pre)sidePre[i]=null;
  };
  pre.onload=()=>{
   cleanup();
   if(mySeq!==state.loadSeq||myGen!==sideGen[i]||myRun!==state.run||myKind!==state.kind)return;
   if(mode!=='legacy'){
    const sm=state.sides[i];
    if(!sm)return;
    // Re-evaluate desired frame at commit time: stale cursor responses never overwrite newer state.
    const cur=selectFrame(sm.byKind[state.kind],state.cursorMs,sm.submitMs);
    if(!cur||cur.frame!==expectedFrame)return;
    commitReplayFrame(i,sm,cur,key,url);
   }else{
    c.img.src=url;c.img.hidden=false;c.ph.hidden=true;
    c.committedKey=key;
    c.el.dataset.mode='legacy';c.el.dataset.frame='';c.el.dataset.tMs='';
    c.el.dataset.kind=state.kind;c.el.dataset.state='legacy';c.el.dataset.loading='false';
    setText(c.caption,'最终预览（本轮未采集回放，非过程帧）');
    setText(c.kindText,'最终预览 · '+(KIND_LABEL[state.kind]||state.kind));
   }
  };
  pre.onerror=()=>{
   cleanup();
   if(mySeq!==state.loadSeq||myGen!==sideGen[i])return;
   c.failedKey=key;c.el.dataset.loading='false';c.el.dataset.state='error';c.el.dataset.kind=state.kind;
   c.ph.hidden=false;c.img.hidden=true;c.ph.textContent='图像加载失败（可能缺失、损坏或链接无效）';
   setText(c.caption,'图像加载失败');
  };
  pre.src=url;
 }

 function updateSide(i){
  const c=cards[i],side='AB'[i],sm=state.sides[i],kind=state.kind;
  if(!sm){
   cancelSidePre(i);
   c.el.dataset.state='loading';c.el.dataset.loading='true';c.committedKey='';
   c.img.hidden=true;c.ph.hidden=false;c.ph.textContent='正在加载回放…';
   return;
  }
  if(state.legacyMode){
   const lm=(state.meta.lanes||[])[i]||{};
   const pv=(lm.previews&&lm.previews[kind])||{};
   c.el.dataset.mode='legacy';
   if(!pv.available){
    setPlaceholder(i,'legacy','legacy','暂无最终'+KIND_LABEL[kind]+'预览','最终预览缺失（本轮未采集回放）');
    updateSideStatusLabel(i);return;
   }
   const url='/rounds/'+encodeURIComponent(state.run)+'/previews/'+side+'/'+kind+'.png'+(pv.sha256?'?pv='+encodeURIComponent(pv.sha256):'');
   const key='legacy|'+state.run+'|'+side+'|'+kind+'|'+url;
   if(c.committedKey===key&&!c.img.hidden){c.el.dataset.state='legacy';updateSideStatusLabel(i);return;}
   if(c.pendingKey===key)return;
   startImagePre(i,key,url,'legacy',null);
   return;
  }
  c.el.dataset.mode='replay';
  if(!sm.captured){
   setPlaceholder(i,'replay','uncaptured','该席未采集回放','该席未采集回放');
   updateSideStatusLabel(i);return;
  }
  const entry=selectFrame(sm.byKind[kind],state.cursorMs,sm.submitMs);
  if(!entry){
   setPlaceholder(i,'replay','waiting','等待出图（该图种首帧尚未产出）','等待出图');
   updateSideStatusLabel(i);return;
  }
  const key='replay|'+kind+'|'+entry.frame+'|'+entry.sha256;
  if(c.committedKey===key&&!c.img.hidden){commitReplayFrame(i,sm,entry,key,null);return;}
  if(c.pendingKey===key){updateSideStatusLabel(i);return;}
  if(c.failedKey===key&&c.el.dataset.state==='error'){updateSideStatusLabel(i);return;}
  startImagePre(i,key,frameUrl(state.run,side,entry.frame),'replay',entry.frame);
 }

 // Prefetch only immediate neighbors of the currently displayed frame in the active kind (debounced, cancelable).
 function schedulePrefetch(){
  const a=state.sides[0]&&selectFrame(state.sides[0].byKind[state.kind]||[],state.cursorMs,state.sides[0].submitMs);
  const b=state.sides[1]&&selectFrame(state.sides[1].byKind[state.kind]||[],state.cursorMs,state.sides[1].submitMs);
  const sig=[state.loadSeq,state.kind,a?a.frame:'',b?b.frame:'',state.legacyMode].join('|');
  if(sig===prefetchSig)return;
  prefetchSig=sig;
  clearPrefetch();
  if(state.legacyMode||!state.sides[0])return;
  const mySeq=state.loadSeq,myKind=state.kind,myRun=state.run;
  prefetchTimer=setTimeout(()=>{
   prefetchTimer=0;
   if(mySeq!==state.loadSeq||myKind!==state.kind||myRun!==state.run||state.legacyMode)return;
   for(let i=0;i<2;i++){
    const sm=state.sides[i];
    if(!sm||!sm.captured)continue;
    const list=sm.byKind[state.kind]||[];
    const cur=selectFrame(list,state.cursorMs,sm.submitMs);
    if(!cur)continue;
    const pos=list.indexOf(cur);
    for(const nb of [list[pos-1],list[pos+1]]){
     if(!nb||nb.frame===cur.frame)continue;
     const im=new Image();
     prefetchImgs.push(im);
     im.src=frameUrl(myRun,'AB'[i],nb.frame);
    }
   }
  },160);
 }

 function refreshSides(){updateSide(0);updateSide(1);schedulePrefetch();}

 function updateTimeUI(){
  const ms=Math.round(state.cursorMs);
  const slider=$('#replaySeek');
  if(slider.value!==String(ms))slider.value=String(ms);
  slider.dataset.ms=String(ms);
  const label=$('#replayTimeLabel');
  label.dataset.ms=String(ms);label.dataset.durationMs=String(Math.round(state.durationMs));
  setText(label,fmtMs(state.cursorMs)+' / '+fmtMs(state.durationMs));
 }

 function pause(){
  if(!state.playing)return;
  state.playing=false;
  if(rafId){cancelAnimationFrame(rafId);rafId=0;}
  const btn=$('#replayPlayBtn');
  btn.setAttribute('aria-pressed','false');btn.textContent='播放';
  cards.forEach((_,i)=>updateSideStatusLabel(i));
 }

 function play(){
  if(state.legacyMode||state.playing)return;
  if(state.cursorMs>=state.durationMs)state.cursorMs=0;
  state.playing=true;
  lastTick=performance.now();
  const btn=$('#replayPlayBtn');
  btn.setAttribute('aria-pressed','true');btn.textContent='暂停';
  cards.forEach((_,i)=>updateSideStatusLabel(i));
  const step=(now)=>{
   if(!state.playing)return;
   const dt=Math.max(0,now-lastTick);lastTick=now;
   state.cursorMs=Math.min(state.durationMs,state.cursorMs+dt*state.speed);
   updateTimeUI();refreshSides();
   if(state.cursorMs>=state.durationMs){pause();return;}
   rafId=requestAnimationFrame(step);
  };
  rafId=requestAnimationFrame(step);
 }

 function seekTo(ms,manual){
  if(manual)cards.forEach(c=>{c.failedKey='';});
  const v=Number(ms);
  if(!Number.isFinite(v))return;
  state.cursorMs=Math.max(0,Math.min(state.durationMs,v));
  updateTimeUI();refreshSides();
 }

 function jumpToMs(ms){pause();seekTo(ms,true);}

 function setKind(kind){
  cards.forEach(c=>{c.failedKey='';});
  kind=kind==='pcb'?'pcb':'sch';
  state.kind=kind;
  document.querySelectorAll('#replayKindSwitch button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===kind)));
  refreshSides();
 }

 function buildSideModel(idx){
  const frames=Array.isArray(idx?.frames)?idx.frames.filter(f=>f&&Number.isInteger(f.frame)&&f.frame>=1&&
   Number.isFinite(f.t_ms)&&f.t_ms>=0&&(f.kind==='sch'||f.kind==='pcb')&&typeof f.sha256==='string'):[];
  const events=Array.isArray(idx?.events)?idx.events.filter(e=>e&&typeof e==='object'&&Number.isFinite(e.t_ms)):[] ;
  return {
   captured:idx?.captured===true,
   byKind:{sch:frames.filter(f=>f.kind==='sch').sort(cmpFrame),pcb:frames.filter(f=>f.kind==='pcb').sort(cmpFrame)},
   events,milestones:events.filter(e=>e.type==='milestone'),
   submitMs:Number.isInteger(idx?.submit_ms)&&idx.submit_ms>=0?idx.submit_ms:null,
   endMs:Number.isFinite(idx?.end_ms)&&idx.end_ms>=0?idx.end_ms:0,
   degraded:idx?.degraded&&typeof idx.degraded==='object'?idx.degraded:{},
   badTail:idx?.bad_tail===true,
  };
 }

 function defaultKind(sides,preferred){
  if(sides.some(s=>s&&(s.byKind[preferred]||[]).length))return preferred;
  if(sides.some(s=>s&&s.byKind.sch.length))return 'sch';
  if(sides.some(s=>s&&s.byKind.pcb.length))return 'pcb';
  return preferred==='pcb'?'pcb':'sch';
 }

 function allMergedEvents(){
  const out=[];
  state.sides.forEach((sm,i)=>{if(sm)for(const e of sm.events)out.push({side:'AB'[i],ev:e});});
  out.sort((a,b)=>a.ev.t_ms-b.ev.t_ms||a.side.localeCompare(b.side));
  return out;
 }

 function milestoneText(m){return MS_LABEL[m]||m;}

 function renderMilestones(){
  const host=$('#replayMilestones');
  host.innerHTML='';
  const items=[];
  state.sides.forEach((sm,i)=>{if(sm)for(const m of sm.milestones)if(MS_LABEL[m.milestone])items.push({side:'AB'[i],m});});
  items.sort((a,b)=>a.m.t_ms-b.m.t_ms||a.side.localeCompare(b.side));
  if(!items.length){
   const span=document.createElement('span');span.className='replay-empty-note';
   span.textContent=state.legacyMode?'本轮未采集回放，无过程里程碑。':'暂无里程碑记录。';
   host.appendChild(span);return;
  }
  for(const it of items){
   const b=document.createElement('button');
   b.type='button';b.className='replay-ms-btn';
   b.dataset.side=it.side;b.dataset.milestone=it.m.milestone;b.dataset.tMs=String(Math.round(it.m.t_ms));
   b.textContent=it.side+' · '+milestoneText(it.m.milestone)+' · '+fmtMs(it.m.t_ms);
   host.appendChild(b);
  }
 }

 function renderEventList(){
  const host=$('#replayEvents');
  host.innerHTML='';
  if(state.legacyMode){
   let any=false;
   (state.meta.lanes||[]).forEach((lm,i)=>{
    const list=Array.isArray(lm.legacy_events)?lm.legacy_events:[];
    for(const txt of list){
     if(typeof txt!=='string')continue;
     any=true;
     const div=document.createElement('div');div.className='replay-legacy-ev';
     div.textContent='AB'[i]+' 组 · '+txt;host.appendChild(div);
    }
   });
   if(!any){const d=document.createElement('div');d.className='replay-empty-note';d.textContent='本轮未采集回放，且无更多已有事件记录。';host.appendChild(d);}
   return;
  }
  const filter=$('#replayEventFilter').value||'all';
  const list=allMergedEvents().filter(x=>{
   if(filter==='milestone')return x.ev.type==='milestone';
   if(filter==='A'||filter==='B')return x.side===filter;
   return true;
  });
  if(!list.length){const d=document.createElement('div');d.className='replay-empty-note';d.textContent='无匹配的回放事件。';host.appendChild(d);return;}
  list.forEach(x=>{
   const e=x.ev,b=document.createElement('button');
   b.type='button';b.className='replay-event';
   b.dataset.side=x.side;b.dataset.tMs=String(Math.round(e.t_ms));
   let desc='';
   if(e.type==='tool'){
    desc=(typeof e.tool==='string'?e.tool:'tool')+' '+(STATUS_LABEL[e.status]||'');
    if(e.status!=='started'&&Number.isInteger(e.duration_ms))desc+='（'+e.duration_ms+' ms）';
   }else desc=milestoneText(e.milestone||'');
   b.textContent=fmtMs(e.t_ms)+'  ·  '+x.side+' 组  ·  '+desc;
   host.appendChild(b);
  });
 }

 function renderNotices(){
  $('#replayLegacyBanner').hidden=!state.legacyMode;
  if(state.legacyMode)$('#replayLegacyBanner').textContent='本轮未采集回放（旧记录或该轮未保存回放快照），仅展示最终图纸和已有事件，不合成设计过程。';
  const notes=[];
  const tags=['A','B'];
  state.sides.forEach((sm,i)=>{
   if(!sm)return;
   if(sm.degraded.stopped)notes.push(tags[i]+' 组：'+(sm.degraded.message||'R1 回放快照采集已停止，仅展示已保存帧'));
   if(sm.degraded.events_stopped)notes.push(tags[i]+' 组回放事件流写入降级（'+(sm.degraded.events_reason==='index_corrupt'?'事件索引损坏':'写入失败')+'），后续事件未追加');
   if(sm.badTail)notes.push(tags[i]+' 组回放索引存在损坏末行，已截断并仅保留此前完整记录');
  });
  const box=$('#replayNotice');
  box.hidden=notes.length===0||state.legacyMode;
  box.textContent=notes.join('；');
 }

 function renderNavLink(id,label,targetRun){
  const old=document.getElementById(id);
  const node=document.createElement(targetRun?'a':'span');
  node.id=id;node.className=targetRun?'tool-link':'tool-link nav-disabled';
  if(targetRun){node.href='/rounds/'+encodeURIComponent(targetRun)+'/replay';node.dataset.targetRun=targetRun;}
  else node.setAttribute('aria-disabled','true');
  node.textContent=label;
  if(old)old.replaceWith(node);
 }

 function renderChrome(){
  const meta=state.meta,task=meta.task||{};
  document.title='同步回放 · '+(task.title||task.id||'历史轮次')+' · '+state.run;
  setText($('#replayTitle'),task.title||task.id||'同步回放');
  setText($('#replaySubtitle'),state.legacyMode?'本轮未采集回放，以下为该轮最终图纸与已有事件。':'共享单调时间轴（毫秒）回放双侧已保存过程帧与受限事件。');
  const chips=[];
  chips.push('<span class="round-chip mono">'+esc(state.run)+'</span>');
  state.sides.forEach((sm,i)=>{
   if(sm&&sm.captured&&sm.submitMs!==null)chips.push('<span class="round-chip">'+('AB'[i])+' 交卷 '+fmtMs(sm.submitMs)+'</span>');
  });
  if(state.legacyMode)chips.push('<span class="round-chip legacy">本轮未采集回放</span>');
  $('#replayMeta').innerHTML=chips.join('');
  const nb=meta.neighbors||{};
  renderNavLink('replayPrevRound','← 上一轮',nb.older);
  renderNavLink('replayNextRound','下一轮 →',nb.newer);
  $('#replayReviewLink').setAttribute('href','/rounds/'+encodeURIComponent(state.run));
  cards.forEach((c,i)=>{
   const lm=(state.meta.lanes||[])[i]||{};
   setText(c.model,typeof lm.model==='string'&&lm.model?lm.model:'未知模型');
   setText(c.effort,typeof lm.effort==='string'&&lm.effort?lm.effort:'—');
  });
  const sel=$('#replayRoundSelect');
  const hasCur=Array.from(sel.options).some(o=>o.value===state.run);
  if(!hasCur){const o=document.createElement('option');o.value=state.run;o.textContent=state.run;sel.appendChild(o);}
  sel.value=state.run;
 }

 function applyRoundData(meta,indices){
  state.meta=meta;
  state.sides=[buildSideModel(indices[0]),buildSideModel(indices[1])];
  state.legacyMode=!state.sides[0].captured&&!state.sides[1].captured;
  state.kind=defaultKind(state.sides,state.kind);
  document.querySelectorAll('#replayKindSwitch button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===state.kind)));
  const l0=state.sides[0].endMs,l1=state.sides[1].endMs;
  const sec0=((state.meta.lanes||[])[0]||{}).seconds||0,sec1=((state.meta.lanes||[])[1]||{}).seconds||0;
  state.durationMs=Math.max(1000,l0,l1,(Number(sec0)||0)*1000,(Number(sec1)||0)*1000);
  state.cursorMs=0;
  const slider=$('#replaySeek');
  slider.max=String(Math.round(state.durationMs));slider.min='0';slider.step='1';
  slider.disabled=state.legacyMode;
  $('#replayPlayBtn').disabled=state.legacyMode;
  $('#replaySpeed').disabled=state.legacyMode;
  $('#replayPrevEvent').disabled=state.legacyMode;
  $('#replayNextEvent').disabled=state.legacyMode;
  $('#replayEventFilter').disabled=state.legacyMode;
  renderChrome();renderNotices();renderMilestones();renderEventList();updateTimeUI();refreshSides();
  $('#mainContent').setAttribute('aria-busy','false');
 }

 function getJson(url,signal){
  return fetch(url,{signal,cache:'no-store'}).then(r=>{
   if(!r.ok)throw new Error('HTTP '+r.status+' · '+url);
   return r.json();
  });
 }

 function abortActiveLoads(){
  pause();
  if(indexCtrl)indexCtrl.abort();
  clearPrefetch();prefetchSig='';
  for(let i=0;i<2;i++){cancelSidePre(i);cards[i].committedKey='';cards[i].img.hidden=true;cards[i].img.removeAttribute('src');}
 }

 async function loadRound(run,push,preloadedMeta){
  if(!RUN_RE.test(run))return;
  abortActiveLoads();
  state.run=run;state.loadSeq++;
  const mySeq=state.loadSeq;
  indexCtrl=new AbortController();
  const signal=indexCtrl.signal;
  state.sides=[null,null];state.cursorMs=0;
  $('#mainContent').setAttribute('aria-busy','true');
  $('#replayError').hidden=true;
  refreshSides();
  if(push){try{history.pushState({run},'','/rounds/'+encodeURIComponent(run)+'/replay');}catch(_){}}
  const base='/rounds/'+encodeURIComponent(run)+'/replay';
  try{
   const [meta,ia,ib]=await Promise.all([
    preloadedMeta?Promise.resolve(preloadedMeta):getJson(base+'/meta',signal),
    getJson(base+'/A/index',signal),getJson(base+'/B/index',signal),
   ]);
   if(mySeq!==state.loadSeq||state.run!==run||signal.aborted)return;
   applyRoundData(meta,[ia,ib]);
  }catch(err){
   if(signal.aborted||mySeq!==state.loadSeq)return;
   const box=$('#replayError');
   box.hidden=false;box.textContent='加载同步回放失败（'+(err?.message||'网络错误')+'），可切换到其他轮次或返回历史战绩。';
   $('#mainContent').setAttribute('aria-busy','false');
  }
 }

 function loadRoundOptions(){
  fetch('/history',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(h=>{
   if(!h||!Array.isArray(h.rounds))return;
   const sel=$('#replayRoundSelect');
   const seen=new Set([state.run]);
   sel.innerHTML='';
   const add=(run,label)=>{const o=document.createElement('option');o.value=run;o.textContent=label;sel.appendChild(o);};
   const curMeta=state.meta.task||{};
   add(state.run,(curMeta.title||state.run)+' · '+state.run);
   for(const r of h.rounds){
    if(!r||typeof r.run!=='string'||!RUN_RE.test(r.run)||seen.has(r.run))continue;
    seen.add(r.run);
    add(r.run,((r.task_title||r.task_id||'轮次')+' · '+r.run));
   }
   sel.value=state.run;
  }).catch(()=>{});
 }

 function wire(){
  $('#replayPlayBtn').addEventListener('click',()=>{if(state.playing)pause();else play();});
  $('#replaySpeed').addEventListener('change',e=>{
   const v=Number(e.target.value);if(v>0&&Number.isFinite(v))state.speed=v;
  });
  const slider=$('#replaySeek');
  slider.addEventListener('input',()=>{pause();seekTo(Number(slider.value),true);});
  slider.addEventListener('change',()=>{pause();seekTo(Number(slider.value),true);});
  $('#replayKindSwitch').addEventListener('click',e=>{
   const b=e.target.closest('button[data-kind]');if(b)setKind(b.dataset.kind);
  });
  $('#replayMilestones').addEventListener('click',e=>{
   const b=e.target.closest('button[data-t-ms]');if(!b)return;
   jumpToMs(Number(b.dataset.tMs));
  });
  $('#replayEvents').addEventListener('click',e=>{
   const b=e.target.closest('button.replay-event[data-t-ms]');if(!b)return;
   jumpToMs(Number(b.dataset.tMs));
  });
  $('#replayEventFilter').addEventListener('change',renderEventList);
  $('#replayPrevEvent').addEventListener('click',()=>{
   const all=allMergedEvents().map(x=>x.ev.t_ms);
   let target=0;
   for(const t of all){if(t<state.cursorMs-0.5)target=t;else break;}
   jumpToMs(target);
  });
  $('#replayNextEvent').addEventListener('click',()=>{
   const all=allMergedEvents().map(x=>x.ev.t_ms);
   let target=state.durationMs;
   for(const t of all){if(t>state.cursorMs+0.5){target=t;break;}}
   jumpToMs(target);
  });
  $('#replayNav').addEventListener('click',e=>{
   const a=e.target.closest('a[data-target-run]');
   if(!a)return;
   e.preventDefault();loadRound(a.dataset.targetRun,true,null);
  });
  $('#replayRoundSelect').addEventListener('change',e=>{
   const v=e.target.value;if(v&&v!==state.run)loadRound(v,true,null);
  });
  window.addEventListener('popstate',()=>{
   const m=location.pathname.match(/^\/rounds\/(\d{8}-\d{6}-\d{6})\/replay\/?$/);
   if(m&&m[1]!==state.run)loadRound(m[1],false,null);
  });
 }

 buildCards();
 wire();
 loadRound(state.run,false,initMeta).then(()=>loadRoundOptions());
 window.ReplayCore=Object.freeze({selectFrame});
 window.ReplayView=Object.freeze({
  seek:ms=>jumpToMs(ms),play,pause,
  setSpeed:x=>{const v=Number(x);if(v>0&&Number.isFinite(v)){state.speed=v;$('#replaySpeed').value=String(v);}},
  setKind,
  switchRound:run=>loadRound(run,true,null),
  getState:()=>({run:state.run,kind:state.kind,cursorMs:state.cursorMs,durationMs:state.durationMs,speed:state.speed,playing:state.playing}),
 });
})();
