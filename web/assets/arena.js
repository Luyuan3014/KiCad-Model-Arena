const {$,esc,icon,minsec,fmtTok,pct,post,costHtml,costAtStartHtml}=window.Platform,cards=[],taskTopology=window.TaskTopology;
let mode='sch',state,closed=false,pending=false,focusMode=true,showIssues=true,lastPhase=null,modalReadonly=false,historyData=null,reviewMetaRun=null,forceSetup=false,cleanSetupView=false;
let configuredRun, modelsSig='', tasksList=[], tasksReady=false, connected=false, selectedTaskId=null, modalTaskId=null, taskErr='', connErr='', briefErr='', briefSeq=0, briefForId=null;
let selectedMode='standard', selectedRounds=1;
let preflightData=null, preflightLoading=false, preflightSeq=0, preflightTimer=null, preflightLastReady=null;
const MODE_ORDER=['legacy','standard','full','engineer'];
const MODE_LABELS={legacy:'传统模式',standard:'标准模式',full:'增强模式',engineer:'自主模式'};
const GSHORT={'电路功能':'功能','元件与封装':'元件','原理图可读性':'原理图','PCB 布局':'布局','PCB 布线':'布线','工程验证':'验证'};
const archiveOnly=s=>!!(s&&(s.archive_only===true||s.audit_status==='archive'));
const hasScore=s=>!archiveOnly(s)&&s.score!==null&&s.score!==undefined;
const auditDone=s=>!archiveOnly(s)&&s.audit_status==='complete';
const gateLabel=s=>archiveOnly(s)?'历史档案（不计分）':(s.audit_status==='pending'?'复核未结束':'复核不完整');
const gateText=s=>archiveOnly(s)?'历史档案（不计分）':(!auditDone(s)?'未确认（'+gateLabel(s)+'）':s.passed?'通过':'未通过');
const levelNum=t=>{const m=/^L(\d+)/.exec(t.level||'');return m?Number(m[1]):999;};
const sortedTasks=()=>[...tasksList].sort((a,b)=>levelNum(a)-levelNum(b)||String(a.id).localeCompare(String(b.id)));
const taskById=id=>tasksList.find(t=>t.id===id)||null;
const modeLabel=m=>m==null?'未知模式':(state?.modes?.[m]?.label||MODE_LABELS[m]||String(m));
function taskModesFor(tid){
 if(Array.isArray(state?.task_modes?.[tid]))return state.task_modes[tid];
 return tid==='open-led'?['engineer']:['legacy','standard','full'];
}
function modeAllowed(m,tid){return !!tid&&MODE_ORDER.includes(m)&&taskModesFor(tid).includes(m);}
function ensureModeForTask(){
 if(!selectedTaskId)return;
 const allowed=taskModesFor(selectedTaskId);
 if(!allowed.includes(selectedMode))selectedMode=allowed.includes('standard')?'standard':(allowed[0]||'standard');
}
function setMaxEfforts(){
 if(state?.busy||pending||!state?.models)return false;
 for(const card of cards){
  const m=card.querySelector('.model').value,eff=card.querySelector('.effort');
  const list=state.models[m]?.efforts,max=Array.isArray(list)&&list.length?list[list.length-1]:null;
  if(max&&[...eff.options].some(o=>o.value===max))eff.value=max;
 }
 render();
 return true;
}
function renderModeControls(){
 const ms=$('#runModeSelect'),rs=$('#repeatSelect');
 const activeMode=state?.busy?state.mode:selectedMode;
 const activeTask=state?.busy?state.task?.id:selectedTaskId;
 $('#modeScope').textContent=state?.run&&!state.busy&&!forceSetup?'下轮模式':'本轮模式';
 $('#runConfigBar').hidden=!!state&&!state.modes;
 if(ms.options.length!==MODE_ORDER.length){
  ms.replaceChildren(...MODE_ORDER.map(m=>new Option(modeLabel(m),m)));
  rs.innerHTML='<option value="1">1 轮</option><option value="3">3 轮</option><option value="5">5 轮</option>';
 }
 for(const o of ms.options){o.textContent=modeLabel(o.value);o.disabled=activeTask?!modeAllowed(o.value,activeTask):o.value==='engineer';}
 ms.value=activeMode;rs.value=String(state?.busy?(state.series?.total||1):selectedRounds);
 ms.disabled=!!state?.busy||pending;rs.disabled=!!state?.busy||pending;
 const bi=$('#budgetInput');if(bi)bi.disabled=!!state?.busy||pending;
 const bc=$('#budgetCurrency');if(bc)bc.textContent=(state?.pricing&&state.pricing.currency)||'¥';
 renderBudgetStatus();
 $('#maxEffortBtn').disabled=!!state?.busy||pending||!state?.models;
 const mi=state?.modes?.[activeMode];
 ms.title=mi?(mi.description+(mi.sim_hint?'\n'+mi.sim_hint:'')):'运行模式';
 const depBox=$('#modeDepBadges'),deps=state?.dependencies;
 const showDeps=(activeMode==='full'||activeMode==='engineer')&&!!deps;
 depBox.hidden=!showDeps;
 if(showDeps){
  depBox.innerHTML=['freerouting','ngspice'].filter(k=>deps[k]).map(k=>'<span class="pill '+(deps[k].available?'ok':'mut')+'" title="'+esc(deps[k].detail)+'">'+(k==='ngspice'?'ngspice CLI':'FreeRouting')+'：'+(deps[k].available?'已检测':'未检测')+'</span>').join('');
 }
 const ser=state?.series;
 if(state?.busy&&ser&&ser.total>1)$('#roundsPlan').textContent='第 '+ser.index+' / '+ser.total+' 轮 · 已完成 '+(state.series_completed??Math.max(0,ser.index-1))+' 轮';
 else $('#roundsPlan').textContent=state?.busy?'单轮进行中':'将启动 '+selectedRounds+' 轮';
}
const taskDiffText=t=>t?t.difficulty+(t.level?' '+t.level:''):'—';
const taskTimeText=t=>t?minsec(t.limit):'—';
function budgetSelection(){
 const el=$('#budgetInput');
 if(el&&(el.badInput||(el.validity&&el.validity.badInput)))return {valid:false,value:null,badInput:true};
 const raw=el?el.value.trim():'';
 if(raw==='')return {valid:true,value:null};
 const n=Number(raw),ok=Number.isFinite(n)&&n>=0&&n<=1e9;
 return {valid:ok,value:ok?n:null};
}
function renderBudgetStatus(){
 const out=$('#budgetStatus');if(!out)return;
 const bs=budgetSelection(),b=state&&state.budget,cur=(state?.pricing&&state.pricing.currency)||'¥';
 const bIn=$('#budgetInput');if(bIn)bIn.setAttribute('aria-invalid',String(!bs.valid));
 let txt='';
 if(b&&b.limit!==undefined&&b.limit!==null){
  const bc=b.currency||cur;
  txt=b.paused?('预算暂停：'+(b.reason||b.reason_code||'预算条件触发')):('预算 '+bc+b.limit+' · 已计 '+bc+Number(b.spent||0).toFixed(4)+'（当前轮仍可能超支）');
 }else if(bs.value!==null||!bs.valid){
  txt=bs.valid?('预算 '+cur+bs.value+' · 只限下一轮启动，当前轮仍可能超支'):(bs.badInput?'预算无效：输入的不是有效数字，请重输或清空留空':'预算无效：请输入不小于 0 的数字或留空');
 }
 out.textContent=txt;
}
function canStart(){const bs=budgetSelection();return bs.valid&&connected&&!!state?.modes&&tasksReady&&!pending&&!!selectedTaskId&&!!taskById(selectedTaskId)&&modeAllowed(selectedMode,selectedTaskId)&&[1,3,5].includes(selectedRounds)&&Object.keys(state?.models||{}).length>0;}
function hasRunContext(){return !!state?.run&&!(forceSetup&&!state?.busy);}
function syncErrors(){
 const parts=[connErr,taskErr].filter(Boolean);
 $('#taskErrRow').hidden=!parts.length;
 $('#taskError').textContent=parts.join('；');
 $('#taskRetry').hidden=tasksReady;
}

function preflightUrl(){
 const q=new URLSearchParams();
 if(selectedTaskId)q.set('task_id',selectedTaskId);
 const md=state?.busy?state.mode:selectedMode;
 if(md)q.set('mode',md);
 if(cards.length===2){
  const ls=choices();
  if(ls.every(c=>c.model))q.set('lanes',JSON.stringify(ls));
 }
 return '/preflight?'+q.toString();
}
function renderPreflight(){
 const panel=$('#preflightPanel');if(!panel)return;
 const btn=$('#preflightRetry'),list=$('#preflightList'),badge=$('#preflightBadge'),note=$('#preflightNote'),details=$('#preflightDetails');
 panel.hidden=!!state?.busy;
 btn.disabled=preflightLoading;btn.title=preflightLoading?'正在检查本机环境…':'重新读取配置、依赖、模型目录与输出目录';
 const items=preflightData&&Array.isArray(preflightData.checks)?preflightData.checks:[];
 const warnItems=items.filter(x=>x&&x.status==='warn');
 const readyFlag=preflightData?!!preflightData.ready:null;
 if(readyFlag!==null&&readyFlag!==preflightLastReady){details.open=!readyFlag;preflightLastReady=readyFlag;}
 const toggleLabel=$('#preflightToggleLabel');
 if(toggleLabel)toggleLabel.textContent=details.open?'收起明细':'展开明细';
 panel.dataset.ready=preflightData?(preflightData.ready?'true':'false'):'unknown';
 badge.className='pill '+(preflightData?(preflightData.ready?'ok':'no'):'mut');
 badge.textContent=preflightData?(preflightData.ready?(warnItems.length?'可开赛 · 有提醒':'环境可用'):'环境未就绪'):(preflightLoading?'检查中…':'待检查');
 note.textContent=!preflightData?(preflightLoading?'正在检查本机配置与依赖…':'等待检查'):
  (!preflightData.ready?'存在阻断项，开赛将被拒绝；修复后点「重新检查」，旧轮与历史仍可查看。':
   warnItems.length?'提醒：'+warnItems.map(x=>x.message).join('；'):
   '仅做本机可用性检查，不发送模型请求；不能证明代理额度或上游模型可用。');
 note.title=note.textContent;
 list.replaceChildren(...items.map(it=>{
  const st=it&&it.status,row=document.createElement('li');
  row.className='preflight-item';row.dataset.status=st==='ok'||st==='warn'||st==='error'?st:'error';
  const tag=document.createElement('span');tag.className='pill '+(st==='ok'?'ok':st==='warn'?'warn':'no');
  tag.textContent=st==='ok'?'通过':st==='warn'?'提醒':'阻断';
  const nm=document.createElement('span');nm.className='preflight-item-name';nm.textContent=String(it?.name||'');
  const msg=document.createElement('span');msg.className='preflight-item-msg';msg.textContent=String(it?.message||'');
  row.append(tag,nm,msg);return row;
 }));
}
function schedulePreflight(){
 if(state?.busy||closed)return;
 if(preflightTimer)clearTimeout(preflightTimer);
 preflightTimer=setTimeout(()=>{preflightTimer=null;loadPreflight(false);},200);
}
async function loadPreflight(manual=false){
 if(preflightTimer){clearTimeout(preflightTimer);preflightTimer=null;}
 const seq=++preflightSeq;preflightLoading=true;renderPreflight();
 try{
  const getPf=async()=>{const r=await fetch(preflightUrl(),{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json();};
  let data=await getPf();
  if(seq!==preflightSeq||closed)return null;
  if(manual&&state){
   if(!state.busy)await poll();
   if(seq!==preflightSeq||closed)return null;
   data=await getPf();
  }
  if(seq!==preflightSeq||closed)return null;
  preflightData=data&&typeof data==='object'?data:{ready:false,checks:[]};
  return preflightData;
 }catch(e){
  if(seq!==preflightSeq||closed)return null;
  preflightData={ready:false,checks:[{name:'预检接口',status:'error',message:'无法获取预检结果（'+(e?.message||'网络异常')+'），请检查服务连接后重新检查'}]};
  renderPreflight();
  return preflightData;
 }finally{
  if(seq===preflightSeq){preflightLoading=false;renderPreflight();}
 }
}

function gateBadge(s,compact){
 if(archiveOnly(s))return '<span class="gate-tag mut" title="历史档案（不计分）">'+icon('shield')+'<span>'+(compact?'历史档案':'历史档案（不计分）')+'</span></span>';
 if(!auditDone(s))return '<span class="gate-tag mut" title="'+esc(gateText(s))+'">'+icon('shield')+'<span>'+(compact?'复核中':gateLabel(s))+'</span></span>';
 return s.passed
  ?'<span class="gate-tag ok" title="硬门槛通过"><svg class="ico" style="width:14px;height:14px"><use href="#i-shield-ok"/></svg><span>'+(compact?'硬门槛过':'硬门槛通过')+'</span></span>'
  :'<span class="gate-tag no" title="未过硬门槛"><svg class="ico" style="width:14px;height:14px"><use href="#i-shield-no"/></svg><span>'+(compact?'门槛未过':'未过硬门槛')+'</span></span>';
}

let drcCtl=null;
const laneUi=[0,1].map(()=>({z:1,px:0,py:0,issues:[],issueKey:'',issueSeq:0,sel:-1,skipped:0,loaded:false,
 loadedPreviewKey:'',previewError:'',expectedSrc:'',drcSelected:null,previewWaiters:[]}));

for(let i=0;i<2;i++){
 const card=document.createElement('article');
 card.innerHTML='<div class="top"><div class="badge">'+('AB'[i])+'</div><div class="lane-title"><h2></h2><div class="subline"><code></code><span class="effort-tag"></span></div></div><span class="push status"></span><button type="button" class="issue-btn" title="在图上显示错误位置 / 打开问题列表">'+icon('pin')+'<b></b></button></div>'
    +'<div class="view" tabindex="-1"><div class="stage-world"><img hidden alt="KiCad 图纸预览" tabindex="0" role="button"><svg class="pins-svg" aria-label="错误位置标注"></svg><svg class="drc-selected-svg" aria-hidden="true"></svg></div>'
  +'<div class="placeholder"><div><svg width="220" height="86" viewBox="0 0 245 96" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="15" y="6" width="215" height="82" rx="6"/><g opacity=".7"><path d="M46 26v14l24 24h17M122 26v14l-6 6v14M198 26v16l-17 17h-23"/></g><rect x="87" y="49" width="71" height="23" rx="2" fill="#0D1219"/>'+[46,84,122,160,198].map((x,j)=>'<circle cx="'+x+'" cy="24" r="6" fill="'+(j===0?'#34D399':'#0D1219')+'"/>').join('')+'</svg><span></span></div></div>'
  +'<div class="report"></div><div class="metrics"></div>'
  +'<div class="zoom-tools"><button type="button" data-z="in" title="放大" aria-label="放大">+</button><button type="button" data-z="out" title="缩小" aria-label="缩小">−</button><button type="button" data-z="fit" class="zoom-val" title="复位到当前视图" aria-label="复位视图">适应</button><button type="button" data-z="full" title="全屏放大预览" aria-label="全屏放大">'+icon('expand')+'</button></div>'
  +'<div class="drc-stage-context" hidden></div><div class="issue-pop" hidden></div></div>';
 card.insertAdjacentHTML('beforeend',
  '<div class="scorebar"><div class="score-num"><svg class="score-ring" viewBox="0 0 46 46" aria-hidden="true"><circle class="track" cx="23" cy="23" r="20"/><circle class="val" cx="23" cy="23" r="20"/></svg><div class="score-val-txt"><strong></strong><small>/ 100</small></div></div><div class="groups"></div><div class="gate-slot"></div><button class="score-btn push" type="button">'+icon('bars')+'明细</button></div>'
  +'<div class="tokenbar"></div>'
  +'<details class="log"><summary><span class="log-arrow">'+icon('right')+'</span><span>工具动态</span><span class="log-count"></span><small class="push"></small><span class="last-event"></span></summary><div class="log-body"><pre tabindex="0" role="region" aria-label="工具动态，最新在上"></pre><p class="msg"></p></div></details>');
 const settingsFold='<details class="settings-fold"><summary>'+icon('sliders')+'<span class="settings-summary-label">本轮模型与档位</span><span class="fold-arrow">'+icon('chevron')+'</span></summary><div class="settings"><label><span class="model-label">参赛模型</span><select class="model"></select></label><label><span class="effort-label">思考强度</span><select class="effort"></select></label></div></details>';
 card.querySelector('.view').insertAdjacentHTML('beforebegin',settingsFold);
 $('#cards').append(card);cards.push(card);
 card.querySelector('.score-btn').onclick=()=>showScore(i);
 const model=card.querySelector('.model'), effort=card.querySelector('.effort');
 model.setAttribute('aria-label','AB'[i]+' 组模型');
 effort.setAttribute('aria-label','AB'[i]+' 组思考强度');
 model.onchange=()=>{setEfforts(card);render();schedulePreflight()};
 effort.onchange=()=>{render();schedulePreflight()};
 card.querySelector('.issue-btn').onclick=()=>toggleCardIssues(i);
 card.querySelector('.zoom-tools').addEventListener('click',e=>{
  const b=e.target.closest('button[data-z]');if(!b)return;
  const act=b.dataset.z;
  if(act==='full')openZoom(i);
  else if(act==='fit')resetStage(i);
  else zoomBy(i,act==='in'?1.25:0.8);
 });
 const view=card.querySelector('.view');
 view.addEventListener('wheel',e=>{
  if(card.querySelector('img').hidden)return;
  e.preventDefault();
  const r=view.getBoundingClientRect(),cx=e.clientX-r.left-r.width/2,cy=e.clientY-r.top-r.height/2;
  const st=laneUi[i],z2=Math.max(0.5,Math.min(6,st.z*(e.deltaY<0?1.14:0.88)));
  const k=z2/st.z;st.px=cx-(cx-st.px)*k;st.py=cy-(cy-st.py)*k;st.z=z2;layoutStage(i);
 },{passive:false});
 let drag=null;
 view.addEventListener('pointerdown',e=>{
  if(e.button!==0||e.target.closest('.pin,button,.report,.metrics,.issue-pop,.drc-stage-context'))return;
  if(card.querySelector('img').hidden)return;
  drag={x:e.clientX,y:e.clientY,px:laneUi[i].px,py:laneUi[i].py,moved:false};
  try{view.setPointerCapture(e.pointerId)}catch(_){}
 });
 view.addEventListener('pointermove',e=>{
  if(!drag)return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(Math.hypot(dx,dy)>4)drag.moved=true;
  if(drag.moved){laneUi[i].px=drag.px+dx;laneUi[i].py=drag.py+dy;view.querySelector('.stage-world').classList.add('dragging');layoutStage(i);}
 });
 const endDrag=e=>{
  if(!drag)return;
  const wasMove=drag.moved;drag=null;view.querySelector('.stage-world').classList.remove('dragging');
  try{view.releasePointerCapture(e.pointerId)}catch(_){}
  if(!wasMove&&e.type==='pointerup')openZoom(i);
 };
 view.addEventListener('pointerup',endDrag);
 view.addEventListener('pointercancel',endDrag);
  card.querySelector('img').addEventListener('load',()=>{
   const img=card.querySelector('img');
   if(img.getAttribute('src')!==laneUi[i].expectedSrc){layoutStage(i);return;}
   const meta=currentViewMeta(i),key=previewKeyFor(i,mode);
   if(img.dataset.previewKey!==key){notifyPreviewWaiters(i);layoutStage(i);return;}
   if(meta&&(img.naturalWidth!==meta.w||img.naturalHeight!==meta.h)){
    laneUi[i].previewError='预览图尺寸与坐标变换不一致';laneUi[i].loadedPreviewKey='';clearArenaDrcMarker(i);
   }else{laneUi[i].previewError='';laneUi[i].loadedPreviewKey=key;}
   notifyPreviewWaiters(i);layoutStage(i);
  });
  card.querySelector('img').addEventListener('error',()=>{
   const img=card.querySelector('img');
   if(img.getAttribute('src')!==laneUi[i].expectedSrc)return;
   laneUi[i].previewError='PCB 预览图加载失败';laneUi[i].loadedPreviewKey='';clearArenaDrcMarker(i);notifyPreviewWaiters(i);layoutStage(i);
  });
 card.querySelector('img').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();openZoom(i)}});
  view.addEventListener('keydown',e=>{
   const st=laneUi[i];
   if(e.key==='+'||e.key==='='){e.preventDefault();zoomBy(i,1.25);}
   else if(e.key==='-'){e.preventDefault();zoomBy(i,0.8);}
   else if(e.key==='0'){e.preventDefault();resetStage(i);}
   else if(e.key==='ArrowLeft'){e.preventDefault();st.px+=40;layoutStage(i);}
   else if(e.key==='ArrowRight'){e.preventDefault();st.px-=40;layoutStage(i);}
   else if(e.key==='ArrowUp'){e.preventDefault();st.py+=40;layoutStage(i);}
   else if(e.key==='ArrowDown'){e.preventDefault();st.py-=40;layoutStage(i);}
  });
 card.querySelector('.pins-svg').addEventListener('click',e=>{
  const g=e.target.closest('.pin');if(!g)return;
  e.stopPropagation();const ids=(g.dataset.indices||g.dataset.idx||'').split(',').map(Number).filter(n=>Number.isInteger(n));if(!ids.length)return;const cur=ids.indexOf(laneUi[i].sel);selectIssue(i,ids[(cur+1)%ids.length],false);
 });
 card.querySelector('.issue-pop').addEventListener('click',e=>{
  const b=e.target.closest('button[data-act]');if(!b)return;
  const act=b.dataset.act,idx=laneUi[i].sel;
  if(act==='close'){closeIssuePop(i);return;}
  if(!laneUi[i].issues.length)return;
  if(act==='prev')selectIssue(i,(idx-1+laneUi[i].issues.length)%laneUi[i].issues.length,true);
  if(act==='next')selectIssue(i,(idx+1)%laneUi[i].issues.length,true);
  if(act==='locate')focusIssue(i,idx);
 });
 if(window.ResizeObserver)new ResizeObserver(()=>layoutStage(i)).observe(view);
}

const zv={z:1,x:0,y:0};
function renderZoom(){
 const st=$('#zoomStage'),img=$('#zoomImg');
 if(!st.clientWidth||!st.clientHeight)return;
 const nw=img.naturalWidth||1600,nh=img.naturalHeight||1120;
 const S=Math.min(st.clientWidth/nw,st.clientHeight/nh)*0.96*zv.z;
 img.style.width=nw+'px';img.style.height=nh+'px';
 img.style.transform='translate('+((st.clientWidth-nw*S)/2+zv.x).toFixed(2)+'px,'+((st.clientHeight-nh*S)/2+zv.y).toFixed(2)+'px) scale('+S.toFixed(5)+')';
 $('#zoomPct').textContent=Math.round(zv.z*100)+'%';
}
function zoomModalBy(f,cx,cy){
 const st=$('#zoomStage'),nw=$('#zoomImg').naturalWidth||1600,nh=$('#zoomImg').naturalHeight||1120;
 if(cx===undefined){cx=st.clientWidth/2;cy=st.clientHeight/2;}
 const S0=Math.min(st.clientWidth/nw,st.clientHeight/nh)*0.96,S1=S0*zv.z;
 const u=(cx-(st.clientWidth-nw*S1)/2-zv.x)/S1,v=(cy-(st.clientHeight-nh*S1)/2-zv.y)/S1;
 zv.z=Math.max(0.5,Math.min(12,zv.z*f));
 const S2=S0*zv.z;
 zv.x=cx-(st.clientWidth-nw*S2)/2-u*S2;zv.y=cy-(st.clientHeight-nh*S2)/2-v*S2;
 renderZoom();
}
function resetZoomModal(){zv.z=1;zv.x=0;zv.y=0;renderZoom();}
function openZoom(i){
 const srcImg=cards[i].querySelector('img'),img=$('#zoomImg'),dlg=$('#zoom');
 if(!srcImg||srcImg.hidden||!srcImg.src)return;
 img.src=srcImg.src;resetZoomModal();
 if(!dlg.open)dlg.showModal();dlg.focus({preventScroll:true});
 renderZoom();
}
$('#zoomImg').addEventListener('load',renderZoom);
$('#zoom').addEventListener('wheel',e=>{
 e.preventDefault();
 const r=$('#zoomStage').getBoundingClientRect();
 zoomModalBy(e.deltaY<0?1.15:1/1.15,e.clientX-r.left,e.clientY-r.top);
},{passive:false});
$('#zoomIn').onclick=()=>zoomModalBy(1.25);
$('#zoomOut').onclick=()=>zoomModalBy(0.8);
$('#zoomReset').onclick=resetZoomModal;
$('#zoomStage').addEventListener('dblclick',resetZoomModal);
$('#zoomStage').addEventListener('pointerdown',e=>{
 if(e.button!==0)return;
 const st=$('#zoomStage');st._drag={x:e.clientX,y:e.clientY,px:zv.x,py:zv.y};
 st.classList.add('dragging');try{st.setPointerCapture(e.pointerId)}catch(_){}
});
$('#zoomStage').addEventListener('pointermove',e=>{
 const d=$('#zoomStage')._drag;if(!d)return;
 zv.x=d.px+e.clientX-d.x;zv.y=d.py+e.clientY-d.y;renderZoom();
});
const endZoomDrag=e=>{const st=$('#zoomStage');st._drag=null;st.classList.remove('dragging');try{st.releasePointerCapture(e.pointerId)}catch(_){}};
$('#zoomStage').addEventListener('pointerup',endZoomDrag);
$('#zoomStage').addEventListener('pointercancel',endZoomDrag);
window.addEventListener('resize',()=>{if($('#zoom').open)renderZoom()});

function setEfforts(card,previous){
 const option=state?.models?.[card.querySelector('.model').value], select=card.querySelector('.effort');
 if(!option){select.replaceChildren();return;}
 select.replaceChildren(...option.efforts.map(level=>new Option(level,level)));
 select.value=option.efforts.includes(previous)?previous:option.default;
}
function choices(){return cards.map(card=>({model:card.querySelector('.model').value,effort:card.querySelector('.effort').value}));}
function previewMetaFor(i,kind){return cleanSetupView?null:window.DrcDiagnosis.validPreviewMeta(state?.lanes?.[i]?.previews?.[kind],kind);}
function currentViewMeta(i){return previewMetaFor(i,mode);}
function previewKeyFor(i,kind=mode){
 const s=state?.lanes?.[i],meta=previewMetaFor(i,kind);
 return (state?.run||'')+'|'+'AB'[i]+'|'+kind+'|'+(meta?.png_sha256||'')+'|'+(s?.[kind]||0);
}
function imageSrcFor(i,kind,s){
 const meta=previewMetaFor(i,kind),pv=meta?.png_sha256;
 return '/'+('AB'[i])+'/'+kind+'.png?v='+encodeURIComponent(s?.[kind]||'')+(pv?'&pv='+encodeURIComponent(pv):'');
}
function stageGeom(i){
 const meta=currentViewMeta(i),img=cards[i].querySelector('img');
 const w=meta?.w||img.naturalWidth||1600,h=meta?.h||img.naturalHeight||1120;
 let r=[0,0,w,h];
 if(focusMode&&meta&&Array.isArray(meta.focus)&&meta.focus.length===4){
  const [fx,fy,fw,fh]=meta.focus;
  if(Number.isFinite(fx)&&Number.isFinite(fy)&&fw>10&&fh>10)r=[fx,fy,fw,fh];
 }
 return {w,h,r};
}
function layoutStage(i){
 const card=cards[i],view=card.querySelector('.view'),world=card.querySelector('.stage-world'),img=card.querySelector('img');
 if(img.hidden||!img.getAttribute('src')){renderPins(i);return;}
 if(view.scrollLeft||view.scrollTop){view.scrollLeft=0;view.scrollTop=0;}
 const {w,h,r}=stageGeom(i),vw=view.clientWidth,vh=view.clientHeight;
 if(!vw||!vh)return;
 const st=laneUi[i],base=Math.min(vw/r[2],vh/r[3])*0.94,S=base*st.z;
 world.style.width=(w*S)+'px';world.style.height=(h*S)+'px';
 world.style.left=((vw-r[2]*S)/2-r[0]*S+st.px)+'px';
 world.style.top=((vh-r[3]*S)/2-r[1]*S+st.py)+'px';
 card.querySelector('.zoom-val').textContent=Math.round(st.z*100)+'%';
 renderPins(i);
}
function resetStage(i){const st=laneUi[i];st.z=1;st.px=0;st.py=0;layoutStage(i);}
function zoomBy(i,f){const st=laneUi[i];st.z=Math.max(0.5,Math.min(6,st.z*f));layoutStage(i);}

const posOf=o=>{
 if(!o||typeof o!=='object')return null;
 const cands=[o.pos,...((o.items||[]).map(it=>it?.pos))];
 for(const p of cands)if(p&&Number.isFinite(p.x)&&Number.isFinite(p.y))return {x:p.x,y:p.y};
 return null;
};
function renderReportChips(card,i,s){
 const host=card.querySelector('.report');
 if(!host._chips){
  host.replaceChildren();const chips={};
  [['erc','ERC','ERC 错误'],['drc','DRC','DRC 错误'],['open','未连','未连接'],['parity','差异','图板差异'],['warns','警告','警告']].forEach(([k,label,full])=>{
   const node=document.createElement(k==='drc'?'button':'span'),b=document.createElement('b');
   if(k==='drc'){
    node.type='button';node.className='round-drc-btn';node.dataset.side='AB'[i];node.setAttribute('aria-controls','roundDrcPanel');node.setAttribute('aria-expanded',String(!!drcCtl?.isOpen()));
   }
   node.append(document.createTextNode(label),b);host.append(node);chips[k]={el:node,b,full};
  });
  host._chips=chips;
 }
 Object.entries(host._chips).forEach(([k,entry])=>{
  const v=s[k],has=!!v;entry.el.classList.toggle('bad-chip',has);entry.b.classList.toggle('bad',has);
  entry.b.textContent=v??'—';entry.el.title=entry.full+(k==='drc'?'（点击打开 DRC 诊断清单）':'');
  if(k==='drc')entry.el.setAttribute('aria-expanded',String(!!drcCtl?.isOpen()));
 });
}

function applyArenaDrcPins(i){
 if(!drcCtl)return;
 const side='AB'[i],meta=previewMetaFor(i,'pcb'),st=drcCtl.getSide(side),report=st?.status==='ok'?st.data:null;
 const list=[];let skipped=0;
 if(meta&&report&&report.binding?.ok===true&&report.preview_token===meta.png_sha256){
  for(const it of (report.items||[])){
   if(it.category!=='error'&&it.category!=='unconnected')continue;
   if(!it.locatable||!it.pos_mm)continue;
   const px=it.pos_mm.x*meta.k+meta.ox,py=it.pos_mm.y*meta.k+meta.oy;
   if(!Number.isFinite(px)||!Number.isFinite(py)||px<0||py<0||px>meta.w||py>meta.h){skipped++;continue;}
   const un=it.category==='unconnected';
   const desc=it.description||(Array.isArray(it.items)?it.items.map(x=>x?.description).filter(Boolean).join(' ↔ '):'');
   list.push({id:it.id,kind:un?'open':'drc',tag:un?'未连接':'DRC',type:it.type||(un?'未连接 (ratsnest)':'DRC'),desc,
    layer:it.layer||'',pos:{x:it.pos_mm.x,y:it.pos_mm.y},extra:un?'':(it.items||[]).map(x=>x?.description).filter(Boolean).slice(0,2).join('；'),px,py});
   if(list.length>=300)break;
  }
 }
 laneUi[i].issues=list;laneUi[i].skipped=skipped;laneUi[i].loaded=!!meta&&!!st&&st.status!=='loading'&&st.status!=='idle';
 if(laneUi[i].sel>=list.length)laneUi[i].sel=-1;
}

function parseErcIssues(data,meta){
 if(!meta||!meta.k)return {list:[],skipped:0};
 const raw=[];
 for(const s of (data.sheets||[]))for(const v of (s.violations||[]))if(v&&v.severity!=='warning')
  raw.push({kind:'erc',tag:'ERC',type:v.type||'ERC',desc:v.description||'',layer:'原理图',pos:posOf(v),extra:''});
 const list=[];let skipped=0;
 for(const it of raw){
  if(!it.pos)continue;
  const px=it.pos.x*meta.k+meta.ox,py=it.pos.y*meta.k+meta.oy;
  if(px<0||py<0||px>meta.w||py>meta.h){skipped++;continue;}
  list.push({...it,px,py});if(list.length>=300)break;
 }
 return {list,skipped};
}

async function syncIssues(i,force=false){
 if(cleanSetupView||!state?.run){
  laneUi[i].issueKey='';laneUi[i].issues=[];laneUi[i].sel=-1;laneUi[i].skipped=0;laneUi[i].loaded=false;
  updateIssueUI(i);renderPins(i);renderIssuePop(i);return;
 }
 const s=state.lanes[i];
 if(mode==='pcb'){
  const meta=previewMetaFor(i,'pcb'),sig=(s.drc_report?.sig||'')+':'+(s.drc_binding?.sig||'');
  const key=meta?`${state.run}|${i}|pcb|${meta.png_sha256}|${sig}`:'';
  if(force||laneUi[i].issueKey!==key){
   laneUi[i].issueKey=key;laneUi[i].issueSeq++;laneUi[i].sel=-1;laneUi[i].skipped=0;laneUi[i].loaded=false;laneUi[i].issues=[];
  }
  if(meta&&drcCtl){drcCtl.ensure('AB'[i]);applyArenaDrcPins(i);}
  else{laneUi[i].issues=[];laneUi[i].skipped=0;laneUi[i].loaded=true;}
  updateIssueUI(i);renderPins(i);renderIssuePop(i);return;
 }
 const meta=currentViewMeta(i);
 const key=s&&meta?`${state.run}|${i}|sch|${meta.png_sha256}|${s.sch||0}|${s.erc??''}`:'';
 if(!force&&laneUi[i].issueKey===key)return;
 laneUi[i].issueKey=key;
 const seq=++laneUi[i].issueSeq;
 if(!key){
  laneUi[i].issues=[];laneUi[i].sel=-1;laneUi[i].skipped=0;laneUi[i].loaded=true;
  updateIssueUI(i);renderPins(i);renderIssuePop(i);return;
 }
 const url='/files/'+encodeURIComponent(state.run)+'/'+('AB'[i])+'-review/erc.json';
 try{
  const r=await fetch(url,{cache:'no-store'}),data=r.ok?await r.json():{};
  if(seq!==laneUi[i].issueSeq||laneUi[i].issueKey!==key)return;
  const parsed=parseErcIssues(data,meta);
  laneUi[i].issues=parsed.list;laneUi[i].skipped=parsed.skipped;laneUi[i].loaded=true;
  if(laneUi[i].sel>=laneUi[i].issues.length)laneUi[i].sel=-1;
 }catch(_){
  if(seq!==laneUi[i].issueSeq)return;
  laneUi[i].issues=[];laneUi[i].skipped=0;laneUi[i].loaded=true;laneUi[i].sel=-1;
 }
 updateIssueUI(i);renderPins(i);renderIssuePop(i);
}
function updateIssueUI(i){
 const s=state?.lanes?.[i],btn=cards[i].querySelector('.issue-btn'),count=laneUi[i].issues.length;
 const hasErr=s&&(mode==='pcb'?(s.drc>0||s.open>0):(s.erc>0));
 btn.hidden=!!(s&&s[mode]&&!hasErr&&laneUi[i].loaded&&!count);
 btn.classList.toggle('has-issues',count>0||!!hasErr);
 btn.querySelector('b').textContent=count?String(count):(hasErr?'!':'0');
 btn.title=count?('图上有 '+count+' 处可定位问题，点击查看列表与前后定位'):(hasErr?'当前问题缺少可映射坐标或变换':'打开错误标注');
}

function renderPins(i){
 const card=cards[i],svg=card.querySelector('.pins-svg'),meta=currentViewMeta(i),view=card.querySelector('.view');
 const ready=laneUi[i].loadedPreviewKey===previewKeyFor(i,mode)&&!laneUi[i].previewError;
 if(!meta||card.querySelector('img').hidden||!ready){svg.innerHTML='';renderArenaDrcSelected(i);return;}
 const {w,h,r}=stageGeom(i),vw=view.clientWidth||1,vh=view.clientHeight||1;
 const S=(Math.min(vw/r[2],vh/r[3])*0.94)*laneUi[i].z,ms=Math.max(S,0.05);
 const clusters=[];
 laneUi[i].issues.forEach((it,idx)=>{
  let c=clusters.find(c=>Math.hypot(c.sx/c.idxs.length-it.px,c.sy/c.idxs.length-it.py)*S<16);
  if(!c){c={sx:0,sy:0,idxs:[]};clusters.push(c);}
  c.sx+=it.px;c.sy+=it.py;c.idxs.push(idx);
 });
 const rad=7.5/ms,hit=13/ms,badgeR=8.5/ms;
 svg.setAttribute('viewBox','0 0 '+w+' '+h);
 let out='';
 for(const c of clusters){
  const px=c.sx/c.idxs.length,py=c.sy/c.idxs.length,sel=c.idxs.includes(laneUi[i].sel);
  const it=laneUi[i].issues[c.idxs[0]],col=it.kind==='open'?'#FBBF24':'#F87171';
  const many=c.idxs.length>1,tip=esc(many?(c.idxs.length+' 处相近问题（点击切换）：'):'')+esc(it.tag+'：'+it.type+(it.desc?' — '+it.desc:''));
  out+='<g class="pin'+(sel?' sel':'')+'" data-idx="'+c.idxs[0]+'" data-indices="'+c.idxs.join(',')+'" transform="translate('+px.toFixed(2)+' '+py.toFixed(2)+')">'
   +'<title>'+tip+'</title><circle r="'+hit.toFixed(2)+'" fill="transparent"/>';
  if(many){
   const r=10.5/ms,fs=10.5/ms;
   out+='<circle r="'+(r*1.45).toFixed(2)+'" fill="transparent"/>'
    +(sel?'<circle r="'+(r+3.5/ms).toFixed(2)+'" fill="none" stroke="#FFFFFF" stroke-width="1.5" vector-effect="non-scaling-stroke"/>':'')
    +'<circle r="'+r.toFixed(2)+'" fill="'+(it.kind==='open'?'#D97706':'#E5484D')+'" stroke="rgba(255,255,255,.85)" stroke-width="1.2" vector-effect="non-scaling-stroke"/>'
    +'<text y="'+(fs*0.35).toFixed(2)+'" text-anchor="middle" fill="#FFFFFF" font-family="Consolas,monospace" font-weight="700" font-size="'+fs.toFixed(2)+'">'+c.idxs.length+'</text>';
  }else{
   out+=(sel?'<circle r="'+(rad*1.9).toFixed(2)+'" fill="none" stroke="#FFFFFF" stroke-width="1.5" opacity=".85" vector-effect="non-scaling-stroke"/>':'')
    +'<circle r="'+rad.toFixed(2)+'" fill="'+(it.kind==='open'?'rgba(251,191,36,.2)':'rgba(248,113,113,.22)')+'" stroke="'+col+'" stroke-width="'+(sel?2.2:1.5)+'" vector-effect="non-scaling-stroke"/>'
    +(it.kind==='open'
      ?'<circle r="'+(rad*0.4).toFixed(2)+'" fill="'+col+'"/>'
      :'<path d="M '+(-rad*0.45).toFixed(2)+' 0 L '+(rad*0.45).toFixed(2)+' 0 M 0 '+(-rad*0.45).toFixed(2)+' L 0 '+(rad*0.45).toFixed(2)+'" stroke="'+col+'" stroke-width="1.4" vector-effect="non-scaling-stroke"/>');
  }
  out+='</g>';
 }
 svg.innerHTML=out;
 renderArenaDrcSelected(i);
}

function renderArenaDrcSelected(i){
 const card=cards[i],svg=card.querySelector('.drc-selected-svg'),sel=laneUi[i].drcSelected,meta=currentViewMeta(i),img=card.querySelector('img');
 if(!sel||!meta||mode!=='pcb'||sel.side!=='AB'[i]||sel.key!==previewKeyFor(i,'pcb')||laneUi[i].loadedPreviewKey!==sel.key||laneUi[i].previewError||img.hidden){svg.innerHTML='';return;}
 const {w,h}=stageGeom(i),view=card.querySelector('.view'),vw=view.clientWidth||1,vh=view.clientHeight||1;
 const S=(Math.min(vw/stageGeom(i).r[2],vh/stageGeom(i).r[3])*0.94)*laneUi[i].z,ms=Math.max(S,0.05),rad=11/ms;
 svg.setAttribute('viewBox','0 0 '+w+' '+h);
 svg.innerHTML='<g class="drc-selected-pin" data-item-id="'+esc(sel.item.id)+'" transform="translate('+sel.px.toFixed(2)+' '+sel.py.toFixed(2)+')">'
  +'<circle class="drc-selected-pin-hit" r="'+(rad*1.6).toFixed(2)+'"/>'
  +'<circle class="drc-selected-pin-ring" r="'+rad.toFixed(2)+'"/>'
  +'<path class="drc-selected-pin-cross" d="M '+(-rad*0.6).toFixed(2)+' 0 H '+(rad*0.6).toFixed(2)+' M 0 '+(-rad*0.6).toFixed(2)+' V '+(rad*0.6).toFixed(2)+'"/></g>';
}

function renderArenaDrcContext(i){
 const box=cards[i].querySelector('.drc-stage-context'),sel=laneUi[i].drcSelected,meta=currentViewMeta(i);
 box.replaceChildren();
 if(!sel||!meta){box.hidden=true;return;}
 box.hidden=false;
 const mk=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
 const head=mk('div','ctx-head'),item=sel.item;
 head.append(mk('span','','已定位 DRC · '+(item.type||'未指定类型')));box.append(head);
 box.append(mk('div','ctx-meta','图层 '+(item.layer||'未提供')+' · 坐标 '+item.pos_mm.x+', '+item.pos_mm.y+' mm'));
 box.append(mk('div','ctx-legend','图例：十字环为当前定位点；导出图层 '+((meta.layers||[]).join('、')||item.layer||'未提供')+'。多层叠图可能遮挡走线。'));
 const acts=mk('div','drc-context-acts'),btn=(text,key,val)=>{const b=mk('button','',text);b.type='button';b.dataset[key]=val;b.dataset.drcSide=sel.side;return b;};
 acts.append(btn('上一处','drcStep','-1'),btn('下一处','drcStep','1'),btn('复位视图','drcReset',''),btn('返回问题','drcReturn',''));
 box.append(acts);
}

function clearArenaDrcMarker(i){
 laneUi[i].drcSelected=null;
 const svg=cards[i].querySelector('.drc-selected-svg'),box=cards[i].querySelector('.drc-stage-context');
 svg.innerHTML='';box.hidden=true;box.replaceChildren();
}

function notifyPreviewWaiters(i){
 const st=laneUi[i],ws=st.previewWaiters.splice(0);
 ws.forEach(w=>{clearTimeout(w.timer);w.resolve(st.loadedPreviewKey===w.key&&!st.previewError);});
}
function rejectPreviewWaiters(i){
 const ws=laneUi[i].previewWaiters.splice(0);
 ws.forEach(w=>{clearTimeout(w.timer);w.resolve(false);});
}
function waitArenaPreview(i,key){
 const st=laneUi[i];
 if(st.loadedPreviewKey===key&&!st.previewError)return Promise.resolve(true);
 if(st.previewError)return Promise.resolve(false);
 return new Promise(resolve=>{
  const rec={key,resolve,timer:null};
  rec.timer=setTimeout(()=>{st.previewWaiters=st.previewWaiters.filter(x=>x!==rec);resolve(false);},10000);
  st.previewWaiters.push(rec);
 });
}

function setArenaMode(k,fromLocate=false){
 k=k==='pcb'?'pcb':'sch';mode=k;
 document.querySelectorAll('#mode button').forEach(x=>{const on=x.dataset.k===k;x.classList.toggle('on',on);x.setAttribute('aria-pressed',String(on));});
 laneUi.forEach((_,i)=>{closeIssuePop(i);resetStage(i);rejectPreviewWaiters(i);});
 if(!fromLocate){laneUi.forEach((_,i)=>clearArenaDrcMarker(i));drcCtl?.clearLocate('','');}
 render();
}

function arenaPreviewCapability(side){
 const i='AB'.indexOf(side),s=state?.lanes?.[i],meta=previewMetaFor(i,'pcb');
 const available=!!(state?.run&&!cleanSetupView&&(meta||s?.pcb));
 return {available,meta,reason:available?(meta?'':'缺少坐标变换或有效绑定（.view.json）'):'缺少 PCB 预览图'};
}

async function locateArenaDrc(side,item,ctx){
 const i='AB'.indexOf(side);
 if(!state?.run||cleanSetupView)return {ok:false,message:'当前没有可定位的轮次。',cls:'warn'};
 const metaBefore=previewMetaFor(i,'pcb');
 if(!metaBefore||metaBefore.png_sha256!==ctx.previewToken||!ctx.isCurrent())return {ok:false,message:'预览版本或绑定已变化，无法定位。',cls:'warn'};
 if(mode!=='pcb')setArenaMode('pcb',true);
 const expectedKey=previewKeyFor(i,'pcb');
 const loaded=await waitArenaPreview(i,expectedKey);
 if(!ctx.isCurrent())return {ok:false,cancelled:true};
 if(!loaded)return {ok:false,message:laneUi[i].previewError||'PCB 预览图加载失败，无法定位。',cls:'warn'};
 const meta=previewMetaFor(i,'pcb'),img=cards[i].querySelector('img');
 if(!meta||meta.png_sha256!==ctx.previewToken||previewKeyFor(i,'pcb')!==expectedKey||laneUi[i].loadedPreviewKey!==expectedKey)
  return {ok:false,message:'预览版本已变化，已拒绝定位。',cls:'warn'};
 if(img.naturalWidth!==meta.w||img.naturalHeight!==meta.h)
  return {ok:false,message:'PCB 预览图尺寸与坐标变换不一致，已拒绝标点。',cls:'warn'};
 const x=item.pos_mm?.x,y=item.pos_mm?.y;
 if(!Number.isFinite(x)||!Number.isFinite(y))return {ok:false,message:'缺少问题自身坐标，无法定位。',cls:'warn'};
 const px=x*meta.k+meta.ox,py=y*meta.k+meta.oy;
 if(!Number.isFinite(px)||!Number.isFinite(py)||px<0||py<0||px>meta.w||py>meta.h)
  return {ok:false,message:'问题坐标超出当前 PCB 预览范围，已拒绝标点。',cls:'warn'};
 const st=laneUi[i];st.drcSelected={item,px,py,key:expectedKey,side};
 st.z=Math.max(st.z,2.4);layoutStage(i);
 const view=cards[i].querySelector('.view'),{r}=stageGeom(i),base=Math.min(view.clientWidth/r[2],view.clientHeight/r[3])*0.94,S=base*st.z;
 st.px=(r[0]+r[2]/2-px)*S;st.py=(r[1]+r[3]/2-py)*S;layoutStage(i);renderArenaDrcContext(i);
 view.scrollIntoView({block:'center',inline:'nearest'});view.focus({preventScroll:true});
 return {ok:true,message:'已定位到 '+side+' 组 PCB：'+item.id+(item.type?' '+item.type:'')+'（'+x+', '+y+' mm）。',cls:'ok'};
}

function renderIssuePop(i){
 const pop=cards[i].querySelector('.issue-pop'),st=laneUi[i],it=st.issues[st.sel];
 if(!it||st.sel<0){pop.hidden=true;return;}
 pop.innerHTML='<div class="issue-pop-head"><b>'+esc(it.tag)+' · '+(st.sel+1)+' / '+st.issues.length+'</b><button type="button" class="icon-btn" data-act="close" title="关闭" aria-label="关闭问题详情">'+icon('close')+'</button></div>'
  +'<div class="issue-pop-title">'+esc(it.type)+'</div>'
  +'<div class="issue-pop-desc">'+esc(it.desc)+(it.extra?'<br>'+esc(it.extra):'')+'</div>'
  +'<div class="issue-pop-meta">'+esc(it.layer||'')+(it.layer?' · ':'')+'('+it.pos.x.toFixed(2)+', '+it.pos.y.toFixed(2)+') mm</div>'
  +(st.skipped?'<div class="muted" style="font-size:11px;margin-top:4px">另有 '+st.skipped+' 处超出当前预览范围，未标点</div>':'')
  +'<div class="issue-pop-acts"><button type="button" data-act="prev">上一处</button><button type="button" data-act="locate" class="tool-btn">定位放大</button><button type="button" data-act="next">下一处</button></div>';
 pop.hidden=false;
}
function selectIssue(i,idx,zoom){
 if(idx<0||idx>=laneUi[i].issues.length)return;
 laneUi[i].sel=idx;renderPins(i);renderIssuePop(i);
 if(zoom)focusIssue(i,idx);
}
function focusIssue(i,idx){
 const it=laneUi[i].issues[idx],{r}=stageGeom(i),view=cards[i].querySelector('.view');
 if(!it)return;
 const st=laneUi[i];st.z=Math.max(st.z,2.4);
 layoutStage(i);
 const meta=currentViewMeta(i),w=meta?.w||1600,h=meta?.h||1120,base=Math.min(view.clientWidth/r[2],view.clientHeight/r[3])*0.94,S=base*st.z;
 st.px=(r[0]+r[2]/2-it.px)*S;st.py=(r[1]+r[3]/2-it.py)*S;
 layoutStage(i);
}
function closeIssuePop(i){laneUi[i].sel=-1;renderPins(i);renderIssuePop(i);}
async function toggleCardIssues(i){
 if(laneUi[i].sel>=0&&!cards[i].querySelector('.issue-pop').hidden){closeIssuePop(i);return;}
 await syncIssues(i,laneUi[i].issueKey==='');
 if(laneUi[i].issues.length){selectIssue(i,0,false);return;}
 laneUi[i].sel=-1;
 const pop=cards[i].querySelector('.issue-pop');
  pop.innerHTML='<div class="issue-pop-head"><b>图上错误标注</b><button type="button" class="icon-btn" data-act="close" title="关闭">'+icon('close')+'</button></div><div class="issue-pop-desc">暂无可定位的坐标标注。缺少可验证的预览变换或报告绑定时不会猜测标点，可点击 DRC 数字查看原始证据。</div>';
 pop.hidden=false;
}
document.addEventListener('keydown',e=>{if(e.key==='Escape')cards.forEach((_,i)=>closeIssuePop(i));});
function outcomeText(o){return o?o.note:'本轮尚未完成或复核未结束，暂不判胜。';}

function renderVerdict(busy,run,lanes){
 const bar=$('#verdictBar');
 if(!run||busy){bar.hidden=true;$('#reviewCompare').hidden=true;return;}
 const o=state.outcome,a=lanes[0],b=lanes[1];
 bar.hidden=false;
 const reasons={both_failed:'双方均未过硬门槛',mirror:'镜像测试对照',incomplete:'未全部正常交卷',unverified:'复核证据未完整',pending:'等待复核结果'};
 let cls='warn',ic='info',title='',sub='';
 if(o&&o.winner==='A'){cls='ok';ic='shield-ok';title='A 组获胜';sub='质量与硬门槛综合判定';}
 else if(o&&o.winner==='B'){cls='ok';ic='shield-ok';title='B 组获胜';sub='质量与硬门槛综合判定';}
 else if(o&&o.winner==='tie'){cls='warn';ic='info';title='双方平局';sub='双方通过且同分';}
 else{
  title=(o&&o.reason==='pending')?'暂不判胜':'未分胜负';
  sub=(o?(reasons[o.reason]||'不计正式胜负'):'复核进行中')+(o&&o.leader?' · '+o.leader+' 组分项领先':'');
  if(o&&o.reason==='both_failed'){cls='bad';ic='shield-no';}
 }
 bar.className='verdict-bar '+cls;
 $('#verdictIcon').innerHTML='<svg class="ico"><use href="#i-'+ic+'"/></svg>';
 $('#verdictTitle').textContent=title;
 $('#verdictSub').textContent=sub+(hasScore(a)&&hasScore(b)?'　（'+a.score+' : '+b.score+'）':'');
 $('#verdictNote').textContent=(o?o.note+'　':'')+'轮次 '+run;
 $('#verdictGates').innerHTML=lanes.map((s,i)=>'<div class="gate-summary-item"><b>'+('AB'[i])+'</b>'+gateBadge(s,false)+'</div>').join('');
 renderReviewLinks(run);
 window.ReviewCompare.render($('#reviewCompare'),state);
}

function renderReviewLinks(run){
 const item=run&&historyData?.rounds?.find(r=>r.run===run),base='/files/'+encodeURIComponent(run||'')+'/';
 const replay=$('#roundReplay');
 if(replay){replay.hidden=!run;if(run)replay.href='/rounds/'+encodeURIComponent(run);else replay.removeAttribute('href');}
 const auto=$('#autoReport'),manual=$('#manualReport');
 auto.hidden=!item;manual.hidden=!(item&&item.manual);
 if(item)auto.href=base+encodeURIComponent('自动评审.md');else auto.removeAttribute('href');
 if(item&&item.manual)manual.href=base+encodeURIComponent('赛后评审.md');else manual.removeAttribute('href');
}

function applyPhaseLayout(phase,run){
 const setup=phase==='setup',review=phase==='review',changed=phase!==lastPhase;
 document.body.dataset.phase=phase;$('#workState').dataset.phase=phase;$('#phaseBadge').dataset.phase=phase;
 const badgeText={setup:'赛前配置',live:'赛中观赛',review:'赛后复盘'}[phase];
 if($('#phaseBadge').textContent!==badgeText)$('#phaseBadge').textContent=badgeText;
 const lanes=state?.lanes||[],complete=lanes.length===2&&lanes.every(s=>s.status==='已交卷'&&auditDone(s));
 const summary=setup?'配置本轮赛题、双方模型与赛制；确认「同时开赛」后才会调用模型。':phase==='live'?'模型正在独立工程中设计与验证 · 关闭标签页不会停止比赛。':(complete?'本轮已完成并生成结果 · 查看判定、硬门槛、最终图纸与评分明细。':'本轮已结束或中止 · 已有结果与工程证据保留在下方供复盘。');
 if($('#phaseSummary').textContent!==summary)$('#phaseSummary').textContent=summary;
 const ser=state?.series;
 $('#roundScope').textContent=run?('本轮 '+run+' · '+modeLabel(state.mode===undefined?'standard':state.mode)+(ser&&ser.total>1?' · 第 '+ser.index+' / '+ser.total+' 轮':'')):'待开赛配置 · 尚未产生本轮成绩';
 if(changed){
  const place=(id,parent)=>{const el=document.getElementById(id),target=document.getElementById(parent);if(el.parentElement!==target)target.appendChild(el);};
  place('taskPickBtn',review?'nextTaskPickSlot':'taskPickSlot');
  place('runConfigBar',review?'nextRunConfigSlot':'setupRunConfigSlot');
  place('go',review?'nextGoSlot':'topGoSlot');
  place('brief',setup?'setupBriefSlot':'briefToolbarSlot');
  $('#setupPanel').hidden=!setup;$('#nextConfig').hidden=!review;$('#clockWrap').hidden=review;
  $('#reviewCompare').hidden=!review;
  $('#taskPickSlot').hidden=!setup;
  cards.forEach(card=>{card.querySelector('.settings-fold').open=setup;});
  lastPhase=phase;
 }
}

function contextHtml(s,busy){
 const c=s.context_usage,limit=s.context_window;
 const hasLimit=Number.isSafeInteger(limit)&&limit>0;
 const used=Number.isSafeInteger(c?.input)&&c.input>0&&Number.isSafeInteger(c.output)&&c.output>=0?c.input+c.output:null;
 const detail=used?'最近一次响应，输入 '+c.input.toLocaleString()+'（含缓存）+ 输出 '+c.output.toLocaleString()+' Token':'暂无单次响应数据';
 const count=used?used.toLocaleString():busy?'待上报':'未记录';
 const size=hasLimit?' / '+limit.toLocaleString():'';
 const ratio=used&&hasLimit?' · '+pct(used/limit):'';
 const responses=Number.isSafeInteger(c?.responses)?'<span title="已上报 Token 的模型响应次数，与 MCP 工具调用分别统计">模型响应 <b>'+c.responses+'</b></span>':'';
 return '<span class="context-tokens" title="'+detail+'。分母为模型目录标称窗口，非累计用量">上下文 <b>'+count+size+'</b>'+(used||hasLimit?' Token':'')+ratio+'</span>'+responses;
}

function renderToolLog(log,s,run){
 const count=s.event_count??s.events.length;
 const sameRound=log.dataset.run===run;
 if(sameRound&&Number(log.dataset.count)===count)return;
 const top=log.scrollTop,added=count-Number(log.dataset.count);
 log.textContent=s.events.length?s.events.join('\n'):'暂无工具调用';
 log.scrollTop=sameRound&&top>0&&added>0?top+added*parseFloat(getComputedStyle(log).lineHeight):0;
 log.dataset.run=run;log.dataset.count=count;
}

function render(){
 if(closed)return;
 if(!state){applyPhaseLayout('setup','');renderModeControls();$('#go').disabled=!canStart();renderPickerBar(taskById(selectedTaskId),null,false,false);$('#taskBar').hidden=true;return;}
 const {busy,lanes,run}=state,models=state.models||{};
 const cleanSetup=!!forceSetup&&!busy;
 const useRun=!!run&&!cleanSetup;
 const showReview=useRun&&!busy;
 cleanSetupView=!useRun;
 if(drcCtl)drcCtl.sync();
 const phase=busy?'live':(showReview?'review':'setup');
 const selTask=taskById(selectedTaskId),curTask=state.task||null;
 const viewTask=useRun?(curTask||selTask):selTask;
 const limit=useRun?state.limit:(viewTask?.limit??(run?2700:state.limit));
 applyPhaseLayout(phase,useRun?run:'');
 renderPickerBar(selTask,curTask,useRun?run:'',busy);
 renderModeControls();
 $('#taskBar').hidden=phase!=='review'||!selTask;
 $('#taskLabel').hidden=!viewTask?.title;
 $('#taskLabel').textContent=useRun?'本轮赛题':'本轮拟用题';
 $('#taskTitle').textContent=viewTask?.title||'当前赛题';
 $('#taskSummary').textContent=viewTask?.summary||'点击「换题」选择赛题并查看完整题面';
 $('#setupSummary').textContent=viewTask?.summary||'';
  $('#taskMeta').innerHTML=viewTask
   ?('<span class="sr-only">难度 </span><b>'+esc(viewTask.difficulty)+(viewTask.level?' '+esc(viewTask.level):'')+'</b><span class="meta-sep">·</span><span class="mi">'+icon('clock')+'</span><span class="sr-only">限时 </span><span class="mi">'+minsec(viewTask.limit)+'</span><span class="meta-sep">·</span><span class="mi" title="器件数">'+icon('cpu')+esc(viewTask.parts)+'</span><span class="meta-sep">·</span><span class="mi" title="网络数">'+icon('net')+esc(viewTask.nets)+'</span>'+(useRun?'<span class="meta-sep">·</span><span class="pill mut" title="本轮运行模式">'+esc(modeLabel(state.mode===undefined?'standard':state.mode))+'</span>':'')):'';
 $('#clockLabel').textContent=useRun?'剩余时间':'本轮时限';
 $('#modal h2').textContent=(useRun?curTask:viewTask)?.title||'赛题详情';
 const elapsed=useRun?Math.max(...lanes.map(s=>s.seconds||0)):0;
 const rem=Math.max(0,limit-elapsed);
 $('#clock').textContent=minsec(rem);
 const ratio=limit>0?Math.max(0,Math.min(1,rem/limit)):1,cRing=$('#clockRing');
 cRing.classList.toggle('warn',ratio<0.2&&ratio>=0.05);
 cRing.classList.toggle('danger',ratio<0.05&&busy);
 $('#clockRingVal').style.strokeDashoffset=(100.53*(1-ratio)).toFixed(2);
  const configKey=useRun?'run:'+run:'setup';
  const allIds=Object.keys(models),msig=JSON.stringify(allIds.map(id=>[id,models[id]?.efforts||[]]));
  if(configuredRun!==configKey||modelsSig!==msig){
   const sameContext=configuredRun===configKey;
  cards.forEach((card,i)=>{
    const model=card.querySelector('.model'), lane=lanes[i]||{}, ids=allIds;
    const prevModel=model.value,prevEffort=card.querySelector('.effort').value;
   model.replaceChildren(...ids.map(id=>new Option(id,id)));
    if(!ids.length){
     model.value='';setEfforts(card,null);
    }else if(sameContext){
     if(Object.hasOwn(models,prevModel)){model.value=prevModel;setEfforts(card,prevEffort);}
     else{
      if(prevModel)model.append(new Option(prevModel+'（已不在当前目录）',prevModel));
      model.value=prevModel||ids[0];setEfforts(card,prevEffort);
     }
    }else if(useRun||!run){
    if(Object.hasOwn(models,lane.model))model.value=lane.model;
    setEfforts(card,model.value===lane.model?lane.effort:null);
   }else{
    const preset=(Array.isArray(state.fresh_lanes)?state.fresh_lanes[i]:null)||{};
    const defaultId=Object.hasOwn(models,preset.model)?preset.model:ids[i%ids.length];
    model.value=defaultId;setEfforts(card,defaultId===preset.model?preset.effort:null);
   }
   laneUi[i].z=1;laneUi[i].px=0;laneUi[i].py=0;laneUi[i].issueKey='';
   card.querySelector('.settings-fold').open=!useRun;
  });
   configuredRun=configKey;modelsSig=msig;
 }
 if(useRun)$('#files').setAttribute('href','/files/'+run+'/');
 else $('#files').removeAttribute('href');
 $('#files').setAttribute('aria-disabled',String(!useRun));
 $('#briefLabel').textContent=useRun?'本轮题面':'赛题题面';
 $('#close').disabled=busy;
 $('#go').disabled=busy?pending:!canStart();
  const multi=!!(state.series&&state.series.total>1);
  $('#go').innerHTML=icon(busy?'stop':'play')+'<span>'+(busy?(multi?'停止对测':'停止本轮'):(selectedRounds>1?'连续对测 '+selectedRounds+' 轮':(showReview?'再赛一轮':'同时开赛')))+'</span>';
  $('#go').title=busy?(multi?'停止当前轮次与后续轮次':'停止本轮'):('将启动 '+selectedRounds+' 轮对测');
 $('#go').classList.toggle('stop',busy);
 $('#note').textContent=useRun?'本轮 '+run+(busy?'　·　关闭标签页不会停止比赛。请勿在比赛中用编辑器打开本轮工程。':'　·　结果已保留。再次开赛将创建新目录。'):'开赛将调用所选模型，使用本机配置的模型额度。';
 renderVerdict(busy,useRun?run:'',lanes);
 const displayLanes=useRun?lanes:[0,1].map((_,i)=>{
  const card=cards[i];
  return {model:card.querySelector('.model').value,effort:card.querySelector('.effort').value,status:'等待开赛',calls:0,events:[],seconds:0,score:null,score_detail:[],groups:{},audit_status:'pending',passed:undefined,tokens:null,cost:null,tool_failures:undefined,truncated_evidence:undefined,message:'',erc:null,drc:null,open:null,parity:null,warns:null,parts:null,nets:null,footprints:0};
 });
 displayLanes.forEach((s,i)=>{
  const card=cards[i],q=sel=>card.querySelector(sel),st=laneUi[i];
  q('.settings').hidden=busy;q('.model').disabled=busy;q('.effort').disabled=busy;
  q('.model-label').textContent=useRun?'下轮模型':'参赛模型';
  q('.effort-label').textContent=useRun?'下轮档位':'思考强度';
  q('.settings-summary-label').textContent=useRun?'下轮模型与档位':'本轮模型与档位';
  const model=useRun?s.model:q('.model').value, effort=useRun?s.effort:q('.effort').value;
  q('h2').textContent=models[model]?.name||model||'无可用模型';
  q('h2').title=models[model]?.name||model;
  q('code').textContent=model||'—';
  q('code').title=model+' · '+effort;
  q('.effort-tag').textContent=effort;
  q('.status').textContent=s.status;q('.status').title=s.status;
  const img=q('img'),src=imageSrcFor(i,mode,s);
  if(!useRun||!s[mode]){
   img.hidden=true;if(img.getAttribute('src')){img.removeAttribute('src');rejectPreviewWaiters(i);}
   st.expectedSrc='';st.loadedPreviewKey='';st.previewError='';clearArenaDrcMarker(i);q('.pins-svg').innerHTML='';
  }else if(img.getAttribute('src')!==src){
   clearArenaDrcMarker(i);rejectPreviewWaiters(i);st.z=1;st.px=0;st.py=0;st.loadedPreviewKey='';st.previewError='';
   st.expectedSrc=src;img.dataset.previewKey=previewKeyFor(i,mode);img.src=src;
  }
  img.hidden=useRun?!s[mode]:true;q('.placeholder').hidden=useRun?!!s[mode]:false;
  q('.metrics').hidden=!s[mode];q('.report').hidden=!useRun;q('.zoom-tools').hidden=!s[mode];
  q('.placeholder span').textContent=!useRun?'赛题示意 · 等待开赛':busy?'等待保存图纸':'暂无可显示的图纸';
  q('.metrics').innerHTML=[['原理图器件',s.parts??0,viewTask?.parts],['匹配网络',s.nets??'—',viewTask?.nets],['PCB 封装',s.footprints??0,viewTask?.parts],['MCP 调用',s.calls]].map(([label,num,total])=>'<div><small>'+label+'</small><strong>'+esc(num)+(Number.isFinite(total)?'<small> / '+total+'</small>':'')+'</strong></div>').join('');
  renderReportChips(card,i,s);
  const has=hasScore(s);
  q('.score-num strong').textContent=has?s.score:(s.status==='独立复核中'?'…':'—');
  const ringVal=q('.score-ring .val');
  ringVal.style.strokeDashoffset=(125.66*(1-(has?Math.max(0,Math.min(1,s.score/100)):0))).toFixed(2);
  ringVal.style.stroke=!has?'#55657A':(auditDone(s)?(s.passed?'#34D399':'#F87171'):'#8B95A4');
  q('.score-num strong').style.color=(useRun&&state.outcome?.counted&&state.outcome.winner==='AB'[i])?(i===0?'var(--a)':'var(--b)'):'';
  if(has){
   q('.groups').innerHTML='<div class="segbar">'+Object.entries(s.groups||{}).map(([k,v])=>{
    const r=v[1]>0?Math.max(0,Math.min(1,v[0]/v[1])):0,col=v[0]>=v[1]?'#34D399':(v[0]>0?'#FBBF24':'#F87171');
    return '<span class="seg'+(v[0]===0?' zero':'')+'" style="flex:'+v[1]+' 0 0" title="'+esc(k)+' '+v[0]+'/'+v[1]+'"><i style="width:'+(r*100).toFixed(1)+'%;background:'+col+'"></i></span>';
   }).join('')+'</div><div class="seg-lbl">'+Object.entries(s.groups||{}).map(([k,v])=>'<span style="flex:'+v[1]+' 0 0" title="'+esc(k)+' '+v[0]+'/'+v[1]+'">'+esc(GSHORT[k]||k)+'</span>').join('')+'</div>';
  }else q('.groups').innerHTML='<span class="muted" style="font-size:11.5px">'+(archiveOnly(s)?'历史档案（不计分）':(s.audit_status==='failed'?gateText(s):(useRun&&s.status==='独立复核中'?'正在独立复核与评分…':'赛后自动出分（满分 100）')))+'</span>';
  q('.gate-slot').innerHTML=useRun?gateBadge(s,true):'';
  q('.score-btn').disabled=!s.score_detail||!s.score_detail.length;
  const t=s.tokens,cur=(state.pricing&&state.pricing.currency)||'¥';
   const tokMain=t?'<span class="tok-uncached" title="未缓存输入 = 输入总计 '+t.input.toLocaleString()+' - 缓存 '+t.cached.toLocaleString()+'">未缓存输入 <b>'+fmtTok(t.input-t.cached)+'</b></span><span title="输出总计（已含推理，不重复计费）">输出 <b>'+fmtTok(t.output)+'</b></span><span class="tok-reasoning" title="其中推理 Token（已含在输出内，不额外计费）">推理(含) <b>'+fmtTok(t.reasoning)+'</b></span><span title="缓存命中率 = 缓存输入 / 总输入">缓存 <b>'+pct(t.cache_hit)+'</b></span>':'';
   const uHtml=s.usage_state==='partial'?'<span class="pill warn tok-usage-state" title="'+esc(s.usage_reason||'Token 计量不完整')+'">用量不完整</span>':(s.usage_state==='missing'?'<span class="muted tok-usage-state" title="'+esc(s.usage_reason||'')+'">用量未上报</span>':'');
   const cInc=(s.cost!==null&&s.cost!==undefined&&!s.cost_complete)?'<small class="muted cost-inc-note" title="'+esc(s.cost_reason||'')+'">（不全）</small>':'';
   q('.tokenbar').innerHTML=contextHtml(s,busy)+(busy&&!t?'<span>累计用量待结算</span>':tokMain+uHtml)+'<span title="工具调用失败次数（仅统计，不存原始报错）">失败 <b>'+(s.tool_failures??'—')+'</b></span><span title="工具返回证据被截断次数">截断 <b>'+(s.truncated_evidence??'—')+'</b></span>'+'<span class="cost-push">现价 '+costHtml(s.cost,t,cur)+cInc+' · 当时 '+costAtStartHtml(s)+'</span>';
  q('.log small').textContent='用时 '+minsec(s.seconds);
  q('.log-count').textContent=s.calls?String(s.calls):'';
  q('.last-event').textContent=s.events[0]||'';
  renderToolLog(q('.log pre'),s,useRun?run:'');
  const msg=(useRun&&!auditDone(s)?gateLabel(s)+'，硬门槛结论未确认。\n':'')+(s.passed===undefined?'':s.passed?'自动项通过，请复核图纸。\n':'自动项未通过。\n')+(s.message||'');
  q('.log p').innerHTML=esc(msg).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')||'<span class="muted">暂无模型总结</span>';
  if(s[mode])layoutStage(i);else renderPins(i);
  updateIssueUI(i);
  syncIssues(i);
 });
 renderPreflight();
}

async function poll(){
 if(closed)return;
 const prevBusy=state?.busy,prevRun=state?.run;
 try{
  const r=await fetch('/state',{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  state=await r.json();connected=true;connErr=state.modes?'':'服务仍在运行旧版。请在空闲时点右上角「关闭服务」，再双击 Start.cmd 启用新赛制。';
   if(state.busy&&forceSetup){forceSetup=false;clearCleanSetupParam();}
   if(!selectedTaskId&&tasksReady){selectedTaskId=taskById(state.default_task)?state.default_task:tasksList[0].id;ensureModeForTask();}
   syncErrors();render();$('#link').textContent='本机已连接';
   if(window.Platform?.syncState)window.Platform.syncState(state,true,'');
  if(state.run&&!state.busy&&!forceSetup&&(reviewMetaRun!==state.run||(prevBusy&&!state.busy)))loadReviewMeta();
  if(prevBusy&&!state.busy)schedulePreflight();
 }catch{
  connected=false;connErr='连接服务端失败，无法获取比赛状态，已暂停开赛（网络恢复后自动重连）。';
   syncErrors();$('#link').textContent='服务未连接';if(window.Platform?.syncState)window.Platform.syncState(null,false,connErr);if(state)render();else $('#go').disabled=true;
 }
}

function clearCleanSetupParam(){
 const u=new URL(location.href);
 const hasState=!!(window.history.state&&window.history.state.cleanSetup);
 if(u.searchParams.has('new')||u.searchParams.has('setup')||hasState){
  u.searchParams.delete('new');u.searchParams.delete('setup');
  window.history.replaceState(null,'',u.pathname+(u.search||''));
 }
}

function syncCleanSetupState(){
 if(!forceSetup||state?.busy||!selectedTaskId||!taskById(selectedTaskId))return;
 const path=location.pathname.replace(/\/+$/,'')||'/arena';
 window.history.replaceState({cleanSetup:true,taskId:selectedTaskId},'',path+'?new=1');
}

async function action(path){
 if(path==='start'&&!budgetSelection().valid){taskErr='金额预算无效：请输入 0 ~ 1e9 的有效数字或清空留空（无法识别的输入不会当作未设预算）。';syncErrors();return;}
 if(path==='start'&&!canStart()){taskErr='题库未就绪、模型为空或连接已断开，已阻止开赛（不会回退为默认题）。';syncErrors();return;}
 pending=true;$('#go').disabled=true;
 try{
  const bs=budgetSelection();
  const body=path==='start'?{task_id:selectedTaskId,mode:selectedMode,rounds:selectedRounds,lanes:choices(),...(bs.value!==null?{budget:bs.value}:{})}:undefined;
  const r=await post('/'+path,body);
  if(!r.ok){const msg=await r.text();taskErr=(path==='start'?'开赛被拒绝：':'操作失败：')+(msg||('HTTP '+r.status));syncErrors();if(path==='start')loadPreflight();return;}
  taskErr='';syncErrors();
   if(path==='start'){forceSetup=false;clearCleanSetupParam();}
  if(path==='close'){closed=true;$('#link').textContent='服务已关闭';$('#note').textContent='服务已关闭，可关闭此页。';$('#close').disabled=true}
 }catch{taskErr='网络请求失败，操作未完成，请检查本地服务。';syncErrors();}
 finally{pending=false;render();await poll()}
}

async function loadTasks(){
 try{
  const r=await fetch('/tasks',{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  const data=await r.json();
  if(!Array.isArray(data)||!data.length)throw Error('题库为空或返回格式无效');
  tasksList=data;tasksReady=true;
  if(!selectedTaskId){const defId=state?.default_task;selectedTaskId=taskById(defId)?defId:tasksList[0].id;}
  else if(!taskById(selectedTaskId))selectedTaskId=tasksList[0].id;
  ensureModeForTask();taskErr='';syncErrors();render();if($('#taskModal').open)renderModalList();return true;
 }catch(e){
  tasksReady=false;taskErr='题库加载失败（'+(e?.message||'网络异常')+'），已禁止开赛且不会改用默认题。';
  syncErrors();render();$('#go').disabled=true;if($('#taskModal').open)renderModalList();return false;
 }
}

function renderPickerBar(selTask,curTask,run,busy){
 $('#taskPickBtn').disabled=!!busy;
 if(busy&&$('#taskModal').open&&!modalReadonly)$('#taskModal').close();
 if(!run){
  $('#pickRole').textContent='待开赛题目';
  $('#pickInfo').textContent=selTask?'已选当前赛题，开赛后作为本轮赛题':'题库未就绪，暂不可开赛';
  return;
 }
 $('#pickRole').textContent='下轮设置';
 if(!selTask){$('#pickInfo').textContent='题库未就绪';return;}
 $('#pickInfo').textContent=(curTask&&selTask.id===curTask.id)
  ?('与本轮相同 · 时限 '+minsec(selTask.limit)+'，可改选')
  :(selTask.title+' · '+taskDiffText(selTask)+' · 时限 '+minsec(selTask.limit));
}

function openTaskModal(forceView=false){
 if(state?.busy&&!forceView)return;
 modalReadonly=!!state?.busy;
 $('#taskModalTitle').textContent=modalReadonly?'赛题库（观赛只读）':'题库选题';
 $('#taskModal .dlg-sub').textContent=modalReadonly?'比赛进行中，仅可浏览赛题与完整题面，选用与确认已锁定。':'点卡片选题，点「题面」只预览。确认选题不会启动比赛。';
 modalTaskId=selectedTaskId||sortedTasks()[0]?.id||null;
 briefErr='';briefForId=null;$('#taskSearch').value='';renderDiffOptions();
 $('#taskDiffFilter').value='';
 if(!$('#taskModal').open)$('#taskModal').showModal();
 renderModalList();
 $('#taskList .sel')?.scrollIntoView({block:'nearest'});
 if(!tasksReady)loadTasks();
}
function renderDiffOptions(){
 const seen=new Map();
 for(const t of sortedTasks())if(!seen.has(t.difficulty))seen.set(t.difficulty,t.level||'');
 const sel=$('#taskDiffFilter'),cur=sel.value;
 sel.replaceChildren(new Option('全部难度',''),...[...seen.entries()].map(([d,lv])=>new Option(lv?d+' '+lv:d,d)));
 sel.value=seen.has(cur)?cur:'';
}
function modalFiltered(){
 const q=$('#taskSearch').value.trim().toLowerCase(),d=$('#taskDiffFilter').value;
 return sortedTasks().filter(t=>(!d||t.difficulty===d)&&(!q||t.title.toLowerCase().includes(q)||String(t.summary||'').toLowerCase().includes(q)));
}
function updateModalError(){
 const msg=briefErr||(!tasksReady?(taskErr||'题库未加载成功，请稍后重试'):'');
 $('#taskModalError').hidden=!msg;$('#taskModalError').textContent=msg;
}
function syncModalConfirmUI(){
 const list=modalFiltered(),chosen=taskById(modalTaskId);
 const ok=tasksReady&&!state?.busy&&!!chosen&&list.some(t=>t.id===modalTaskId);
 $('#taskConfirm').disabled=!ok;
 const hint=$('#taskChosenHint');
 if(!tasksReady)hint.textContent='题库未就绪，暂不可确认';
 else if(!list.length)hint.textContent='当前筛选无题目，请调整筛选后选用';
 else if(!ok)hint.textContent='当前选中的题不在筛选结果中，请点可见题目的「选用」';
 else hint.textContent='已选中：'+chosen.title+'（'+taskDiffText(chosen)+'）';
 $('#taskPickCount').textContent='显示 '+list.length+' / '+tasksList.length+' 道';
}
function renderTaskDetail(t){
 const hero=$('#taskDetailHero');
 if(!t){hero.innerHTML='<p class="muted" style="font-size:12px;padding:18px 0;text-align:center">没有符合筛选条件的赛题</p>';return;}
 hero.innerHTML='<div class="detail-hero-top"><h3>'+esc(t.title)+'</h3><span class="pill ok">'+esc(taskDiffText(t))+'</span></div>'
  +'<div class="detail-topo">'+taskTopology(t.id)+'</div>'
  +'<div class="detail-specs">'
  +'<div title="限时">'+icon('clock')+esc(minsec(t.limit))+'</div>'
  +'<div title="器件数量">'+icon('cpu')+esc(t.parts)+'</div>'
  +'<div title="网络数量">'+icon('net')+esc(t.nets)+'</div>'
  +'<div title="难度等级">'+icon('board')+esc(t.level||t.difficulty)+'</div></div>'
   +'<p class="detail-summary">'+esc(t.summary||'')+'</p>'
   +'<div class="muted" style="font-size:11px;margin-top:5px">适用模式：'+esc(taskModesFor(t.id).map(modeLabel).join(' / '))+'</div>';
}
function renderModalList(){
 const list=modalFiltered();
 syncModalConfirmUI();
 showTaskBrief(list.find(t=>t.id===modalTaskId)||list[0]);
 if(!list.length){$('#taskList').innerHTML='<p class="muted" style="padding:14px 4px;font-size:12.5px">没有符合筛选或搜索条件的题目。</p>';return;}
 $('#taskList').innerHTML=list.map(t=>{
  const on=t.id===modalTaskId;
  return '<div class="task-opt'+(on?' sel':'')+'" data-task-id="'+esc(t.id)+'" tabindex="0">'
   +'<input type="radio" class="task-radio" name="taskPickRadio" aria-label="选择 '+esc(t.title)+'"'+(on?' checked':'')+'>'
   +'<span class="sel-mark">'+icon('check')+'</span>'
   +'<div class="task-thumb">'+taskTopology(t.id)+'</div>'
   +'<div class="task-copy"><div class="task-headline"><b>'+esc(t.title)+'</b><span class="pill ok">'+esc(taskDiffText(t))+'</span></div>'
    +'<div class="task-meta"><span title="限时">'+icon('clock')+esc(taskTimeText(t))+'</span><span title="器件">'+icon('cpu')+esc(t.parts)+'</span><span title="网络">'+icon('net')+esc(t.nets)+'</span>'+(t.id==='open-led'?'<span class="pill mut" title="仅限 engineer 自主模式">engineer</span>':'')+'</div></div>'
   +'<div class="acts"><button type="button" class="task-brief-btn" aria-label="查看完整题面：'+esc(t.title)+'">题面</button><button type="button" class="task-use-btn"'+(state?.busy?' disabled':'')+'>选用</button></div></div>';
 }).join('');
}
function syncModalSelection(){
 $('#taskList').querySelectorAll('.task-opt').forEach(row=>{
  const on=row.dataset.taskId===modalTaskId;
  row.classList.toggle('sel',on);row.querySelector('.task-radio').checked=on;
 });
 showTaskBrief(taskById(modalTaskId));
 syncModalConfirmUI();
}
function setBriefExpanded(expanded){
 $('#taskModal').classList.toggle('brief-open',expanded);
 $('#taskReadToggle').textContent=expanded?'返回概览':'展开阅读';
 $('#taskModal .task-detail-pane').scrollTop=0;
 $('#taskModal .task-modal-body').scrollTop=0;
}
$('#taskReadToggle').onclick=()=>setBriefExpanded(!$('#taskModal').classList.contains('brief-open'));
async function showTaskBrief(t,expanded=false){
 setBriefExpanded(expanded);
 if(t&&t.id===briefForId&&!briefErr)return;
 const seq=++briefSeq;briefForId=t?.id;briefErr='';updateModalError();renderTaskDetail(t);
 const box=$('#taskModal .brief-box'),pre=$('#taskBriefPre');
 box.hidden=!t;
 if(!t){pre.textContent='';return;}
 $('#taskBriefTitle').textContent=t.title+' · 完整题面';
 pre.textContent='正在读取题面…';
 try{
  const r=await fetch('/brief?task_id='+encodeURIComponent(t.id),{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  const txt=await r.text();
  if(seq!==briefSeq)return;
  pre.textContent=txt;
 }catch(e){
  if(seq!==briefSeq)return;
  briefErr='题面加载失败（'+(e?.message||'网络异常')+'），请点击「题面」重试。';
  setBriefExpanded(false);updateModalError();pre.textContent=briefErr;
 }
}
$('#taskList').addEventListener('click',e=>{
 const row=e.target.closest('.task-opt');if(!row)return;
 const t=taskById(row.dataset.taskId);if(!t)return;
 if(e.target.closest('.task-brief-btn')){showTaskBrief(t,true);$('#taskReadToggle').focus({preventScroll:true});return;}
 if(e.target.closest('.task-use-btn')||e.target.closest('.task-radio')||!e.target.closest('button')){modalTaskId=t.id;syncModalSelection();}
});
$('#taskList').addEventListener('change',e=>{
 if(e.target.classList.contains('task-radio')&&e.target.checked){modalTaskId=e.target.closest('.task-opt').dataset.taskId;syncModalSelection();}
});
$('#taskList').addEventListener('keydown',e=>{
 const row=e.target.closest('.task-opt');
 if(row&&e.target===row&&(e.key==='Enter'||e.key===' ')){e.preventDefault();modalTaskId=row.dataset.taskId;syncModalSelection();}
});
$('#taskDiffFilter').onchange=renderModalList;
$('#taskSearch').oninput=renderModalList;
 $('#taskConfirm').onclick=()=>{
 const list=modalFiltered(),chosen=taskById(modalTaskId);
 if(state?.busy||!tasksReady||!chosen||!list.some(t=>t.id===modalTaskId)){
  syncModalConfirmUI();
  briefErr=!list.length?'当前筛选没有可确认的题目，请先调整筛选或搜索条件。':'所选题目不在当前筛选结果中，请点击当前可见题目的「选用」后再确认。';
  updateModalError();return;
 }
 selectedTaskId=modalTaskId;ensureModeForTask();taskErr='';syncErrors();syncCleanSetupState();$('#taskModal').close();render();loadPreflight();
};
$('#taskCancel').onclick=$('#taskClose').onclick=()=>$('#taskModal').close();
$('#taskModal').addEventListener('close',()=>{const readonly=modalReadonly;modalReadonly=false;const back=readonly?document.querySelector('.platform-nav a[data-nav="tasks"]'):$('#taskPickBtn');if(back)back.focus();});
$('#taskModal').addEventListener('click',e=>{
 if(e.target!==$('#taskModal'))return;
 const r=e.target.getBoundingClientRect();
 if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)$('#taskModal').close();
});
$('#taskPickBtn').onclick=()=>openTaskModal();
$('#taskRetry').onclick=()=>loadTasks();
 $('#preflightRetry').onclick=()=>loadPreflight(true);
 $('#preflightDetails').addEventListener('toggle',()=>{
  const d=$('#preflightDetails'),l=$('#preflightToggleLabel');
  if(l)l.textContent=d.open?'收起明细':'展开明细';
 });
$('#go').onclick=()=>{if(state?.busy){if(confirm(state.series?.total>1?'停止本次重复对测？已完成的轮次与当前进度会保留，后续轮次不再启动。':'停止本轮所有任务并保留已保存的工程？'))action('stop')}else action('start')};
 $('#runModeSelect').onchange=e=>{selectedMode=e.target.value;render();schedulePreflight();};
$('#repeatSelect').onchange=e=>{const n=Number(e.target.value);selectedRounds=[1,3,5].includes(n)?n:1;render();};
$('#budgetInput').oninput=()=>{render();};
$('#maxEffortBtn').onclick=()=>setMaxEfforts();
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented||closed||state?.busy||pending||!e.shiftKey||e.ctrlKey||e.metaKey||e.altKey||e.key.toLowerCase()!=='h')return;
 const t=e.target;
 if(t&&(t.closest('input,textarea,select')||t.isContentEditable)||document.querySelector('dialog[open]'))return;
 if(setMaxEfforts())e.preventDefault();
});
$('#close').onclick=()=>action('close');
$('#taskInfoBtn').onclick=e=>{
 e.stopPropagation();
 const pop=$('#taskPop');pop.hidden=!pop.hidden;
 $('#taskInfoBtn').setAttribute('aria-expanded',String(!pop.hidden));
};
document.addEventListener('click',e=>{
 if(!e.target.closest('#taskPop')&&!e.target.closest('#taskInfoBtn')){$('#taskPop').hidden=true;$('#taskInfoBtn').setAttribute('aria-expanded','false');}
});
$('#brief').onclick=async()=>{
 $('#modal pre').textContent='正在读取题面…';$('#modal').showModal();
 try{
  const useRun=hasRunContext(),tid=selectedTaskId||state?.task?.id;
  if(!useRun&&!tid)throw Error('题库未就绪');
  $('#modal h2').textContent=((useRun?state.task:taskById(tid))?.title)||'赛题详情';
  const r=await fetch(useRun?'/brief':'/brief?task_id='+encodeURIComponent(tid),{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  $('#modal pre').textContent=await r.text();
 }catch(e){$('#modal pre').textContent='题面加载失败：'+(e?.message||'网络异常');}
};
document.querySelectorAll('#mode button').forEach(b=>{
 b.innerHTML=icon(b.dataset.k==='sch'?'sch':'pcb')+'<span>'+(b.dataset.k==='sch'?'原理图':'PCB')+'</span>';
 b.onclick=()=>setArenaMode(b.dataset.k,false);
});
$('#focusBtn').onclick=()=>{
 focusMode=!focusMode;
 $('#focusBtn').classList.toggle('on',focusMode);
 $('#focusBtn').setAttribute('aria-pressed',String(focusMode));
 $('#focusBtn span').textContent=focusMode?'板框聚焦':'完整画布';
 cards.forEach((_,i)=>resetStage(i));
};

async function loadReviewMeta(){
 if(closed||!state?.run||state.busy)return;
 const run=state.run;reviewMetaRun=run;
 try{
  const r=await fetch('/history',{cache:'no-store'});
  if(!r.ok)throw Error();
  const data=await r.json();
  if(state?.run===run){historyData=data;renderReviewLinks(run);}
 }catch{if(state?.run===run){historyData=null;renderReviewLinks(run);}}
}

function showScore(i){
 const s=state?.lanes?.[i];if(!s)return;
 if(archiveOnly(s)){
  $('#scoreTitle').textContent=('AB'[i])+' 组历史档案（不计分）';
  $('#scoreBody').innerHTML='<div class="score-hero"><span class="big">—</span><div style="flex:1;min-width:200px"><div style="font-weight:600">'+esc(state.models?.[s.model]?.name||s.model)+' <span class="effort-tag">'+esc(s.effort)+'</span></div><div class="muted" style="font-size:12px;margin-top:4px">'+esc(s.archive_reason||'旧版/无版本/非法评分版本，仅作不可计分历史档案')+'</div></div></div>';
  if(!$('#scoreModal').open)$('#scoreModal').showModal();
  return;
 }
 const rawV=s.raw_score;
 $('#scoreTitle').textContent=('AB'[i])+' 组自动评分明细 · 最终分 '+(s.score??'—')+' / 原始分 '+(rawV??'—');
 const det=s.score_detail||[];
 const order=Object.keys(s.groups||{}).length?Object.keys(s.groups):[...new Set(det.map(it=>it.group))];
 const groupHtml=order.map(g=>{
  const items=det.filter(it=>it.group===g);
  if(!items.length)return '';
  const maxSum=items.reduce((a,it)=>a+(it.max||0),0),gotSum=items.reduce((a,it)=>a+(it.got||0),0);
  const miss=items.filter(it=>it.got<it.max),full=items.filter(it=>it.got>=it.max);
  const cells=items.map(it=>{
   const r=it.max>0?Math.max(0,Math.min(1,it.got/it.max)):0,col=it.got>=it.max?'#34D399':(it.got>0?'#FBBF24':'#F87171');
   return '<div class="cell" style="flex:'+it.max+' 0 0" title="'+esc(it.name)+' '+it.got+'/'+it.max+'"><i style="width:'+(r*100).toFixed(1)+'%;background:'+col+'"></i></div>';
  }).join('');
  const missHtml=miss.map(it=>{
   const r=it.max>0?Math.max(0,Math.min(1,it.got/it.max)):0,col=it.got>=it.max?'#34D399':(it.got>0?'#FBBF24':'#F87171');
   return '<div class="miss-row"><span>'+esc(it.name)+'</span><div class="miss-bar"><i style="width:'+(r*100).toFixed(1)+'%;background:'+col+'"></i></div><span class="miss-score" style="color:'+col+'">'+it.got+'/'+it.max+'</span><div class="miss-note">'+esc(it.note||'')+'</div></div>';
  }).join('');
  const fullHtml=full.length?'<details class="full-items"><summary>'+(miss.length?'其余 '+full.length+' 项全部满分':'全部 '+full.length+' 项全部满分')+'</summary><div class="chips">'+full.map(it=>'<span>'+esc(it.name)+' '+it.got+'/'+it.max+'</span>').join('')+'</div></details>':'';
  return '<div class="score-group"><div class="score-group-head"><b>'+esc(g)+'</b><span>'+gotSum+' / '+maxSum+'</span></div><div class="stacked-bar">'+cells+'</div>'+missHtml+fullHtml+'</div>';
 }).join('');
 let v2Boxes='';
 {
  const ulStyle='margin:6px 0 2px;padding-left:18px',liStyle='margin-bottom:5px;overflow-wrap:anywhere';
  const caps=Array.isArray(s.score_caps)?s.score_caps.filter(c=>c&&typeof c==='object'):[];
  const capsHtml=caps.length?caps.map(c=>{
   const rs=Array.isArray(c.reasons)?c.reasons.join('；'):'';
   const ev=Array.isArray(c.evidence)?c.evidence.slice(0,2).join('；'):'';
   return '<li style="'+liStyle+'">上限 <b>'+esc(c.limit??'—')+'</b> 分（'+(c.effective?'实际生效上限':'同时触发未生效')+'）：'+esc(rs)+(ev?'<br><small class="muted">证据：'+esc(ev)+'</small>':'')+'</li>';
  }).join(''):'<li style="'+liStyle+'">未触发 49/59/79 分上限（上限分取原始分与各触发上限的最小值，不累加处罚）。</li>';
  const pr=Array.isArray(s.passed_reasons)?s.passed_reasons.filter(x=>typeof x==='string'):[];
  const prHtml=pr.length?'<ul style="'+ulStyle+'">'+pr.map(x=>'<li style="'+liStyle+'">'+esc(x)+'</li>').join('')+'</ul>'
   :'<p class="muted" style="margin:4px 0">'+(s.passed===true&&s.audit_status==='complete'?'硬门槛通过。':'未保存具体原因。')+'</p>';
  const fc=Array.isArray(s.functional_checks)?s.functional_checks.filter(r=>r&&typeof r==='object'):[];
  const cyc=fc.find(r=>r.rule==='five_step_cycle'),stLabel={pass:'通过',fail:'失败',unknown:'无法推断'};
  const cycHtml=cyc?'<p style="margin:4px 0;overflow-wrap:anywhere"><b>五拍循环结论</b>（'+esc(stLabel[cyc.status]||cyc.status||'—')+'）：'+esc(cyc.actual||'')+'</p>':'';
  const funcTitle=cyc?'五拍循环与引脚功能核对说明':'功能规则核对说明';
  const fcItems=fc.map(r=>'<li style="'+liStyle+'"><b>'+esc(r.name||r.rule||'')+'</b>［'+esc(stLabel[r.status]||r.status||'—')+'］：'+esc(r.expected||'')+'；实际：'+esc(r.actual||'')+'</li>').join('');
  v2Boxes='<div class="rules v2-caps-box"><div style="font-weight:600">封顶原因与限制</div><ul style="'+ulStyle+'">'+capsHtml+'</ul></div>'
   +'<div class="rules v2-reasons-box"><div style="font-weight:600">硬门槛与复核结果</div>'+prHtml+'</div>'
   +'<div class="rules v2-func-box"><div style="font-weight:600">'+funcTitle+'</div>'+cycHtml+'<details><summary>功能规则明细（'+fc.length+' 条）</summary><ul style="'+ulStyle+'">'+fcItems+'</ul></details><p class="muted" style="font-size:11px">'+esc(s.scope_note||'按统一 V2 规则核验当前源文件、网表与报告')+'</p></div>';
 }
 const heroInfo='<div style="flex:1;min-width:200px"><div style="font-weight:600">'+esc(state.models?.[s.model]?.name||s.model)+' <span class="effort-tag">'+esc(s.effort)+'</span></div><div class="muted" style="font-size:12px;margin-top:4px">'+esc(s.status)+' · 自动规则评分 · 评分 v2</div><div class="v2-score-meta" style="margin-top:4px;font-size:12px"><b>最终分</b> '+esc(s.score??'—')+' · <b>原始分（六项合计）</b> '+esc(rawV??'—')+'</div></div>';
 const rulesBox='<details class="rules"><summary>判分口径说明（统一 V2）</summary><p class="hist-note">六项合计为原始分，最终分取原始分与所有适用上限中的最低值。通过判定另有硬门槛（含 BOM/网表、核心功能、规格封装、题面几何约束与规则防降级），分数不能替代硬门槛。可读性/布局为源文件几何与标注包围盒估算指标，存在近似局限。</p></details>';
 $('#scoreBody').innerHTML='<div class="score-hero"><span class="big">'+esc(s.score??'—')+'</span>'+heroInfo+gateBadge(s,false)+'</div>'
  +(groupHtml||'<p class="muted">尚未生成分项明细。</p>')
  +v2Boxes
  +rulesBox;
 if(!$('#scoreModal').open)$('#scoreModal').showModal();
}

function applyTaskParam(id){
 if(state?.busy){taskErr='比赛进行中，链接未更改下轮选题；赛题仅可只读浏览。';syncErrors();return false;}
 if(!state||!connected||!tasksReady||!id||!taskById(id)){taskErr='链接指定的赛题无效或题库未就绪，已保持原选题且不会自动开赛。';syncErrors();return false;}
 selectedTaskId=id;ensureModeForTask();taskErr='';syncErrors();syncCleanSetupState();render();return true;
}

drcCtl=window.DrcDiagnosis.create({
 run:()=>cleanSetupView?'':(state?.run||''),
 lanes:()=>state?.lanes||[],
 modelName:side=>{const s=state?.lanes?.['AB'.indexOf(side)]||{},m=s.model;return state?.models?.[m]?.name||m||side;},
 previewCapability:arenaPreviewCapability,
 reportSignature:side=>{
  const l=state?.lanes?.['AB'.indexOf(side)]||{};
  return (l.drc_report?.sig||'')+':'+(l.drc_binding?.sig||'');
 },
 reportAvailable:side=>state?.lanes?.['AB'.indexOf(side)]?.drc_report?.available,
 isBusy:()=>!!state?.busy,
 missingMode:'missing',
 onClear:()=>laneUi.forEach((_,i)=>clearArenaDrcMarker(i)),
 onLocate:(side,item,ctx)=>locateArenaDrc(side,item,ctx),
 onResetView:side=>{const i='AB'.indexOf(side);if(i>=0)resetStage(i);},
 onUpdate:side=>{
  if(mode==='pcb'){
   const idxs=side==='A'?[0]:side==='B'?[1]:[0,1];
   idxs.forEach(i=>{applyArenaDrcPins(i);updateIssueUI(i);renderPins(i);renderIssuePop(i);});
  }
 },
 validateLocate:(side,itemId)=>{
  const i='AB'.indexOf(side),sel=laneUi[i].drcSelected;
  return !!(sel&&String(sel.item.id)===String(itemId)&&mode==='pcb'&&sel.key===previewKeyFor(i,'pcb')&&laneUi[i].loadedPreviewKey===sel.key);
 }
});

window.addEventListener('platform:pricing-saved',()=>{if(state)poll();});
if(!window.__platformRedirect){
 const bootTasks=loadTasks(),bootState=poll(),params=new URLSearchParams(location.search);
 const taskParams=params.getAll('task_id'),hasTaskParam=taskParams.length>0,taskParam=taskParams.length===1?taskParams[0]:null;
 const pickerParam=params.get('taskPicker');
 const cleanParam=params.get('new')==='1'||params.get('setup')==='1';
 const storedCleanTask=cleanParam&&window.history.state?.cleanSetup&&typeof window.history.state.taskId==='string'?window.history.state.taskId:null;
 forceSetup=cleanParam;
 if(cleanParam){
  const path=location.pathname.replace(/\/+$/,'')||'/arena';
  window.history.replaceState(storedCleanTask?{cleanSetup:true,taskId:storedCleanTask}:null,'',path+'?new=1');
 }
 else if(hasTaskParam||pickerParam==='1')window.history.replaceState(null,'',location.pathname);
 setInterval(poll,1500);
 Promise.all([bootTasks,bootState]).then(()=>{
  if(hasTaskParam)applyTaskParam(taskParam);
  else if(storedCleanTask&&forceSetup&&!state?.busy)applyTaskParam(storedCleanTask);
  if(pickerParam==='1')openTaskModal(true);
  syncCleanSetupState();
  if(!state?.busy)loadPreflight(false);
 });
}
