const {$,esc,icon,minsec}=window.Platform,taskTopology=window.TaskTopology;
let tasksList=[],tasksReady=false,serverState=null,stateKnown=false,stateErr='',libStopped=false,libTimer=null,statePromise=null;
let currentBriefId=null,briefSeq=0,lastBriefTrigger=null,tasksLoading=false;
window.__libStateInFlight=0;
const levelNum=t=>{const m=/^L(\d+)/.exec(t.level||'');return m?Number(m[1]):999;};
const sortedTasks=()=>[...tasksList].sort((a,b)=>levelNum(a)-levelNum(b)||String(a.id).localeCompare(String(b.id)));
const taskById=id=>tasksList.find(t=>t.id===id)||null;
const taskDiffText=t=>String(t?.difficulty||'')+(t?.level?' '+t.level:'');

function selectionBlockReason(){
 if(!tasksReady)return '题库未就绪，暂不可选用。';
 if(!stateKnown)return '正在确认比赛状态，暂不可选用赛题。';
 if(stateErr)return '连接服务端失败，暂不可选用；仍可浏览赛题与题面。';
 if(serverState?.busy)return '比赛正在进行中，可浏览赛题与完整题面；「选用此题」已锁定，赛后自动恢复。';
 return '';
}
function syncSelectionUI(){
 const reason=selectionBlockReason(),blocked=!!reason,banner=$('#libSelectBanner');
 banner.hidden=!(tasksReady&&blocked);
 if(tasksReady)banner.textContent=reason;
 document.querySelectorAll('.task-select-btn').forEach(btn=>{
  btn.disabled=blocked;
  btn.setAttribute('aria-describedby',blocked?'libSelectHint libSelectBanner':'libSelectHint');
  btn.title=blocked?reason:'选用此题并返回竞技场配置（不自动开赛）';
 });
}
function renderDiffOptions(){
 const seen=new Map();
 for(const t of sortedTasks())if(!seen.has(t.difficulty))seen.set(t.difficulty,t.level||'');
 const sel=$('#libDifficultyFilter'),cur=sel.value;
 sel.replaceChildren(new Option('全部难度',''),...[...seen.entries()].map(([d,lv])=>new Option(lv?d+' '+lv:d,d)));
 sel.value=seen.has(cur)?cur:'';
}
function filteredTasks(){
 const q=$('#libSearch').value.trim().toLowerCase(),d=$('#libDifficultyFilter').value;
 return sortedTasks().filter(t=>(!d||t.difficulty===d)&&(!q||String(t.title||'').toLowerCase().includes(q)||String(t.summary||'').toLowerCase().includes(q)));
}
function renderCards(){
 const grid=$('#taskGrid'),list=filteredTasks();
 $('#libCount').textContent='显示 '+list.length+' / '+tasksList.length+' 道赛题';
 if(!list.length){grid.innerHTML='';grid.hidden=true;$('#libEmpty').hidden=false;return;}
 $('#libEmpty').hidden=true;grid.hidden=false;
 grid.innerHTML=list.map(t=>'<article class="task-card" data-task-id="'+esc(t.id)+'">'
  +'<div class="task-card-top"><h2 class="task-card-title">'+esc(t.title)+'</h2><span class="pill ok">'+esc(taskDiffText(t))+'</span></div>'
  +'<div class="topology-thumb" role="img" aria-label="'+esc(t.title)+' 电路拓扑示意图">'+taskTopology(t.id)+'</div>'
  +'<p class="task-card-summary">'+esc(t.summary||'')+'</p>'
  +'<div class="task-specs"><div>'+icon('clock')+'<span>限时</span><b>'+esc(minsec(t.limit))+'</b></div><div>'+icon('cpu')+'<span>器件</span><b>'+esc(t.parts)+'</b></div><div>'+icon('net')+'<span>网络</span><b>'+esc(t.nets)+'</b></div></div>'
  +'<div class="task-card-actions"><button type="button" class="task-brief-card-btn" data-brief-task="'+esc(t.id)+'" aria-label="查看完整题面：'+esc(t.title)+'">'+icon('brief')+'查看题面</button><button type="button" class="task-select-btn" data-select-task="'+esc(t.id)+'" aria-describedby="libSelectHint" aria-label="选用此题：'+esc(t.title)+'">选用此题</button></div>'
  +'</article>').join('');
 syncSelectionUI();
}
function resetFilters(){ $('#libDifficultyFilter').value='';$('#libSearch').value='';renderCards(); }

async function loadTasks(){
 if(tasksLoading)return false;
 tasksLoading=true;$('#libRetryTasks').disabled=true;$('#libReloadBtn').disabled=true;
 if(!tasksReady)$('#libCount').textContent='正在加载题库…';
 try{
  const r=await fetch('/tasks',{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  const data=await r.json();
  if(!Array.isArray(data)||!data.length)throw Error('题库为空或返回格式无效');
  if(libStopped)return false;
  tasksList=data;tasksReady=true;
  $('#libLoadError').hidden=true;
  renderDiffOptions();renderCards();syncSelectionUI();
  return true;
 }catch(e){
  if(libStopped)return false;
  tasksReady=false;
  $('#libLoadErrorText').textContent='题库加载失败（'+(e?.message||'网络异常')+'），已禁止选用且不会回退默认题。';
  $('#libLoadError').hidden=false;
  const grid=$('#taskGrid');grid.innerHTML='';grid.hidden=true;$('#libEmpty').hidden=true;
  $('#libCount').textContent='题库未加载';
  syncSelectionUI();
  return false;
 }finally{
  tasksLoading=false;$('#libRetryTasks').disabled=false;$('#libReloadBtn').disabled=false;
 }
}

function pollLibraryState(){
 if(libStopped)return statePromise||Promise.resolve();
 if(window.__libStateInFlight)return statePromise||Promise.resolve();
 window.__libStateInFlight=1;
 statePromise=(async()=>{
  try{
   const r=await fetch('/state',{cache:'no-store'});
   if(!r.ok)throw Error('HTTP '+r.status);
   const next=await r.json();
   if(libStopped)return;
   serverState=next;stateKnown=true;stateErr='';
   if(window.Platform?.syncState)window.Platform.syncState(next,true,'');
  }catch(e){
   if(libStopped)return;
   stateKnown=true;stateErr=e?.message||'网络异常';
   if(window.Platform?.syncState)window.Platform.syncState(null,false,stateErr);
  }finally{
   window.__libStateInFlight=0;
   if(!libStopped)syncSelectionUI();
  }
 })();
 return statePromise;
}
function stopLibraryPolling(){ libStopped=true;if(libTimer){clearInterval(libTimer);libTimer=null;} }
window.addEventListener('pagehide',()=>{libStopped=true;if(libTimer)clearInterval(libTimer);});

async function loadBriefFor(t){
 const seq=++briefSeq,tid=t.id;currentBriefId=tid;
 $('#libBriefError').hidden=true;$('#libBriefRetry').disabled=true;
 $('#libBriefStatus').textContent='正在读取题面…';$('#libBriefText').textContent='正在读取题面…';
 try{
  const r=await fetch('/brief?task_id='+encodeURIComponent(tid),{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  const txt=await r.text();
  if(seq!==briefSeq||currentBriefId!==tid||!$('#libBriefModal').open)return;
  $('#libBriefText').textContent=txt;$('#libBriefStatus').textContent='题面已加载';
 }catch(e){
  if(seq!==briefSeq||currentBriefId!==tid||!$('#libBriefModal').open)return;
  $('#libBriefText').textContent='';$('#libBriefStatus').textContent='题面加载失败';
  $('#libBriefErrorText').textContent='题面加载失败（'+(e?.message||'网络异常')+'），请点击「重试题面」，不会改用其他题目。';
  $('#libBriefError').hidden=false;$('#libBriefRetry').disabled=false;
  $('#libBriefRetry').focus({preventScroll:true});
 }
}
function openBrief(id,trigger){
 const t=taskById(id);if(!t)return;
 lastBriefTrigger=trigger||null;
 $('#libBriefTitle').textContent=t.title+' · 完整题面';
 $('#libBriefMeta').textContent=taskDiffText(t)+' · 限时 '+minsec(t.limit)+' · 器件 '+t.parts+' · 网络 '+t.nets;
 $('#libBriefSummary').textContent=t.summary||'';
 $('#libBriefTopo').innerHTML=taskTopology(t.id);
 if(!$('#libBriefModal').open)$('#libBriefModal').showModal();
 loadBriefFor(t);
}

$('#taskGrid').addEventListener('click',e=>{
 const briefBtn=e.target.closest('button[data-brief-task]');
 if(briefBtn){openBrief(briefBtn.dataset.briefTask,briefBtn);return;}
 const btn=e.target.closest('button[data-select-task]');
 if(!btn||btn.disabled)return;
 const t=taskById(btn.dataset.selectTask);
 if(!t||selectionBlockReason()){syncSelectionUI();return;}
 const url='/arena?task_id='+encodeURIComponent(t.id)+'&new=1';
 stopLibraryPolling();btn.disabled=true;
 Promise.resolve(statePromise).catch(()=>{}).then(()=>{window.location.assign(url);});
});
$('#libDifficultyFilter').onchange=renderCards;
$('#libSearch').oninput=renderCards;
$('#libResetFilters').onclick=resetFilters;
$('#libEmptyReset').onclick=resetFilters;
$('#libRetryTasks').onclick=()=>loadTasks();
$('#libReloadBtn').onclick=()=>loadTasks();
$('#libBriefRetry').onclick=()=>{const t=taskById(currentBriefId);if(t)loadBriefFor(t);};
$('#libBriefClose').onclick=()=>$('#libBriefModal').close();
$('#libBriefModal').addEventListener('close',()=>{
 briefSeq++;currentBriefId=null;
 if(lastBriefTrigger&&lastBriefTrigger.isConnected)lastBriefTrigger.focus();else $('#libSearch').focus();
});
$('#libBriefModal').addEventListener('click',e=>{
 if(e.target!==$('#libBriefModal'))return;
 const r=e.target.getBoundingClientRect();
 if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)$('#libBriefModal').close();
});

loadTasks();pollLibraryState();libTimer=setInterval(pollLibraryState,1500);
