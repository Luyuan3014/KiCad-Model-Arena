(function(){
 if(window.__platformRedirect)return;
 const {$,esc,icon,minsec,fmtTok,pct,rankRate,rankRateTitle}=window.Platform;
 const taskTopology=window.TaskTopology;
 let homeState=null,homeStateOk=false,stateLoading=true;
 let historyData=null,historyOk=false,historyLoading=true;
 let tasksList=[],tasksOk=false,tasksLoading=true;
 let loadSeq=0,loading=false,selectedGroupKey='',lastRecKey='';
 let stateSignature='',lastStateOk=false,knownBusy=false,knownRun='';
 let historyRefreshPromise=null,pendingHistoryRefresh=false;

 const archiveOnly=s=>!!(s&&(s.archive_only===true||s.audit_status==='archive'));
 const hasScore=s=>!archiveOnly(s)&&s&&s.score!==null&&s.score!==undefined;
 const fetchJson=async path=>{
  const r=await fetch(path,{cache:'no-store'});
  if(!r.ok)throw Error('HTTP '+r.status);
  return r.json();
 };
 const normalizeHistory=d=>{
  if(!d||typeof d!=='object'||(!Array.isArray(d.rounds)&&!Array.isArray(d.stats)))throw Error('历史数据格式无效');
  return {...d,rounds:Array.isArray(d.rounds)?d.rounds:[],stats:Array.isArray(d.stats)?d.stats:[],pricing:d.pricing&&typeof d.pricing==='object'?d.pricing:{},totals:d.totals&&typeof d.totals==='object'?d.totals:{}};
 };
 const shellState=async()=>{
  if(window.Platform?.refreshState)return window.Platform.refreshState();
  try{return {ok:true,state:await fetchJson('/state'),error:''};}
  catch(e){return {ok:false,state:null,error:e?.message||'网络异常'};}
 };

 function applyHomeState(ok,st){
  const nextOk=!!ok,busy=nextOk&&!!st?.busy,run=nextOk?String(st?.run||''):'';
  const sig=(nextOk?'1':'0')+'|'+(busy?'1':'0')+'|'+run;
  if(sig===stateSignature){homeStateOk=nextOk;homeState=nextOk?st:null;stateLoading=false;return {changed:false,refreshHistory:false};}
  const had=!!stateSignature,prevOk=lastStateOk,prevBusy=knownBusy,prevRun=knownRun;
  homeStateOk=nextOk;homeState=nextOk?st:null;stateLoading=false;stateSignature=sig;lastStateOk=nextOk;
  if(nextOk){knownBusy=busy;knownRun=run;}
  return {changed:true,refreshHistory:!!(nextOk&&had&&prevOk&&((prevBusy&&!busy)||prevRun!==run))};
 }

 function tokenSums(rounds){
  let input=0,output=0;
  for(const r of rounds||[])for(const lane of r.lanes||[]){
   const t=lane?.tokens;if(!t)continue;
   input+=Number(t.input)||0;output+=Number(t.output)||0;
  }
  return {input,output,total:input+output};
 }

 function refreshNotice(){
  const errs=[];
  if(!stateLoading&&!homeStateOk)errs.push('本机状态读取失败');
  if(!historyLoading&&!historyOk)errs.push('历史战绩读取失败');
  if(!tasksLoading&&!tasksOk)errs.push('赛题库读取失败');
  const box=$('#homeNotice');
  box.hidden=!errs.length;
  box.classList.toggle('is-error',!!errs.length);
  if(errs.length)$('#homeNoticeText').textContent=errs.join('；')+'。可点击重试；首页不会启动比赛或覆盖进行中的轮次。';
 }

 function renderStats(){
  const rounds=historyOk&&historyData?historyData.rounds:[];
  const models=new Set();
  for(const r of rounds)for(const lane of r.lanes||[])if(lane&&typeof lane.model==='string'&&lane.model)models.add(lane.model);
  const sums=tokenSums(rounds);
  const scoredRounds=rounds.filter(r=>!r.archive_only).length;
  $('#statRounds').textContent=historyOk?String(scoredRounds):'—';
  $('#statRoundsNote').textContent=historyOk?(scoredRounds?'已保存的完整对局'+(rounds.length>scoredRounds?' · 另有 '+ (rounds.length-scoredRounds) +' 轮历史档案':''):'完成首轮后自动累计'):'历史数据不可用';
  $('#statModels').textContent=historyOk?String(models.size):'—';
  $('#statModelsNote').textContent=historyOk?(models.size?'不同模型同台竞技':'尚无参赛模型'):'历史数据不可用';
  $('#statTasks').textContent=tasksOk?String(tasksList.length):'—';
  $('#statTasksNote').textContent=tasksOk?(tasksList.length?'当前可选题库规模':'当前没有可用赛题'):'赛题库不可用';
  $('#statTokens').textContent=historyOk?fmtTok(sums.total):'—';
  $('#statTokensNote').textContent=historyOk?('含输入 '+fmtTok(sums.input)+' · 输出 '+fmtTok(sums.output)):'历史数据不可用';
 }

 function renderHero(){
  const busy=homeStateOk&&!!homeState?.busy;
  const rounds=historyOk&&historyData?historyData.rounds:[];
  const hasRounds=rounds.length>0,lastRun=hasRounds?rounds[0].run:'';
  const primary=$('#homePrimaryCta'),secondary=$('#homeSecondaryCta'),dot=$('#homePhaseDot'),label=$('#homePhaseLabel');
  dot.classList.toggle('is-busy',busy);
  dot.classList.toggle('is-offline',!stateLoading&&!homeStateOk);
  if(!stateLoading&&!homeStateOk)label.textContent='SERVICE OFFLINE · 连接待恢复';
  else if(busy)label.textContent='MATCH IN PROGRESS · 比赛进行中';
  else if(hasRounds)label.textContent='READY FOR NEXT ROUND · 随时开新局';
  else label.textContent='HARDWARE DESIGN ARENA · 真实工程基准';
  if(!homeStateOk&&!stateLoading){
   primary.href='/arena';primary.innerHTML='进入竞技场 '+icon('right');
   secondary.href='/task-library';secondary.innerHTML='浏览赛题库 '+icon('library');
  }else if(busy){
   primary.href='/arena';primary.innerHTML='进入实时观赛 '+icon('right');
   secondary.href='/history-records';secondary.innerHTML='查看历史战绩 '+icon('history');
  }else if(hasRounds){
   primary.href='/arena?new=1';primary.innerHTML='创建新比赛 '+icon('right');
   secondary.href='/rounds/'+encodeURIComponent(lastRun);secondary.innerHTML='复盘上轮比赛 '+icon('history');
  }else{
   primary.href='/arena';primary.innerHTML='创建比赛 '+icon('right');
   secondary.href='/task-library';secondary.innerHTML='浏览赛题库 '+icon('library');
  }
 }

 function verdictInfo(r){
  let title='未计正式胜负';
  if(r?.counted&&(r.winner==='A'||r.winner==='B'))title=r.winner+' 组胜';
  else if(r?.counted&&r.winner==='tie')title='平局';
  else if(r?.reason==='both_failed')title='未分胜负';
  else if(r?.reason==='mirror')title='镜像对照';
  else if(r?.reason==='unscored')title='历史档案（不计分）';
  else if(r?.reason==='pending')title='复核未结束';
  else if(r?.reason==='incomplete')title='未完赛';
  else if(r?.reason==='unverified')title='复核不完整';
  return {title,counted:!!r?.counted};
 }

 function modelName(lane){
  const id=lane?.model||'';
  return homeState?.models?.[id]?.name||id||'未知模型';
 }

 function renderRecent(){
  const box=$('#homeRecentList');
  if(!historyOk||!historyData){
   box.innerHTML='<div class="home-error" role="alert">最近战绩加载失败。'+'<br><button type="button" class="mini" data-home-retry>重试读取</button></div>';
   return;
  }
  const rounds=historyData.rounds.slice(0,5);
  if(!rounds.length){
   const href=homeStateOk&&homeState?.busy?'/arena':'/arena?new=1';
   const text=homeStateOk&&homeState?.busy?'观看进行中的比赛':'去创建第一场比赛';
   box.innerHTML='<div class="home-empty"><strong>还没有已保存的比赛</strong><span>完成一轮后，这里会展示双方得分与硬门槛判定。</span><br><a href="'+href+'">'+text+'</a></div>';
   return;
  }
  box.innerHTML=rounds.map(r=>{
   const a=r.lanes?.[0]||{},b=r.lanes?.[1]||{},v=verdictInfo(r);
   const note=r.note||(r.reason==='both_failed'&&r.leader?'双方未通过，'+r.leader+' 组分项领先，不计正式胜负':v.title);
   const taskTitle=r.task_title||r.task_id||'未知赛题';
   const meta=[r.task_difficulty,r.task_level,r.archive_only?'历史档案（不计分）':''].filter(Boolean).join(' · ');
   return '<article class="home-recent-row" role="listitem" data-run="'+esc(r.run)+'" data-counted="'+String(!!r.counted)+'" data-reason="'+esc(r.reason||'')+'" data-winner="'+esc(r.winner??'')+'">'
    +'<div class="home-match-title"><b title="'+esc(taskTitle)+'">'+esc(taskTitle)+'</b><small>'+esc(meta)+(r.task_version!==undefined?' · v'+esc(r.task_version):'')+'</small></div>'
    +'<div class="home-matchup" aria-label="双方阵容"><span class="home-side side-a"><b>A</b><span title="'+esc(modelName(a)+' · '+(a.effort||'—'))+'">'+esc(modelName(a))+'</span></span><span class="home-vs">VS</span><span class="home-side side-b"><b>B</b><span title="'+esc(modelName(b)+' · '+(b.effort||'—'))+'">'+esc(modelName(b))+'</span></span></div>'
    +'<div class="home-score" aria-label="A '+esc(a.score??'—')+' 分，B '+esc(b.score??'—')+' 分"><b class="score-a">'+esc(hasScore(a)?a.score:'—')+'</b><span>:</span><b class="score-b">'+esc(hasScore(b)?b.score:'—')+'</b></div>'
    +'<div class="home-verdict" title="'+esc(note)+'"><div class="home-verdict-line"><b>'+esc(v.title)+'</b><span class="pill '+(v.counted?'ok':'mut')+'">'+(v.counted?'计入战绩':'不计战绩')+'</span></div><span class="home-verdict-note">'+esc(note)+'</span></div>'
    +'<a class="home-replay" href="/rounds/'+encodeURIComponent(r.run)+'" aria-label="复盘 '+esc(taskTitle)+'">复盘</a></article>';
  }).join('');
 }

 function scopeKey(s){return JSON.stringify([s.task_id??null,s.task_version??null,s.score_version??null,s.limit??null]);}
 function scopeLabel(s){
  return (s.task_title||s.task_id||'未知赛题')+' · 题目 v'+(s.task_version??'—')+' · 评分 v'+(s.score_version??'—')+' · 限时 '+(s.limit===null||s.limit===undefined?'—':minsec(s.limit));
 }
 function groupedBoards(stats){
  const map=new Map();
  for(const s of stats||[]){
   const key=scopeKey(s);
   if(!map.has(key))map.set(key,{key,meta:s,items:[]});
   map.get(key).items.push(s);
  }
  return [...map.values()];
 }
 function renderLeaderboard(){
  const list=$('#homeLeaderboard'),sel=$('#homeBoardGroup'),scope=$('#homeBoardScope');
  if(!historyOk||!historyData){
   $('#homeBoardPicker').hidden=true;scope.textContent='排行榜暂不可用';list.innerHTML='<div class="home-error" role="alert">排行榜加载失败。<br><button type="button" class="mini" data-home-retry>重试读取</button></div>';return;
  }
  const groups=groupedBoards(historyData.stats);
  if(!groups.length){
   $('#homeBoardPicker').hidden=true;scope.textContent='暂无排行榜记录';list.innerHTML='<div class="home-empty"><strong>排行榜暂无记录</strong><span>完成一轮正式对局后，会按题目与评分版本分别展示。</span></div>';return;
  }
  if(!groups.some(g=>g.key===selectedGroupKey))selectedGroupKey=groups[0].key;
  const active=groups.find(g=>g.key===selectedGroupKey)||groups[0];
  if(groups.length>1){
   $('#homeBoardPicker').hidden=false;sel.hidden=false;
   sel.innerHTML=groups.map(g=>'<option value="'+esc(g.key)+'">'+esc(scopeLabel(g.meta))+'</option>').join('');
   sel.value=active.key;
  }else{$('#homeBoardPicker').hidden=true;sel.hidden=true;}
  scope.textContent='当前范围：'+scopeLabel(active.meta)+'。按排名成功率（合格 / 应计）排名，仅展示达到门槛的正式 Top 5。';
  const hasRank=s=>s.rank!==null&&s.rank!==undefined;
  const isRanked=s=>hasRank(s)?s.sufficient_sample!==false:s.sufficient_sample===true;
  const ranked=active.items.filter(isRanked),unranked=active.items.filter(s=>!isRanked(s));
  if(!ranked.length){
   list.innerHTML='<div class="home-empty"><strong>该分组暂无达到排名门槛（有效交卷 ≥ 3）的模型</strong><small class="muted" style="display:block;margin-top:4px">有 '+unranked.length+' 个模型样本不足（在观察区），可在排行榜页查看。</small></div>';
   return;
  }
  const crit=s=>[rankRate(s).value??-1,s.median_score??-1,s.median_seconds??Infinity];
  const byMetric=[...ranked].sort((a,b)=>{const x=crit(a),y=crit(b);return (y[0]-x[0])||(y[1]-x[1])||(x[2]-y[2]);});
  const fallbackRank=new Map();let prevKey='',lastFb=0;
  byMetric.forEach((s,i)=>{const k=crit(s).map(v=>Number.isFinite(v)?v:'inf').join('|');if(i===0||k!==prevKey){lastFb=i+1;prevKey=k;}fallbackRank.set(s,lastFb);});
  list.innerHTML=ranked.slice(0,5).map(s=>{
   const name=s.name||homeState?.models?.[s.model]?.name||s.model||'未知模型';
   const games=s.games??((s.wins||0)+(s.losses||0)+(s.draws||0));
   const rr=rankRate(s),rk=hasRank(s)?s.rank:fallbackRank.get(s),sr=rr.value;
   return '<div class="home-board-row'+(rk===1?' is-top':'')+'" role="listitem" data-rank="'+esc(rk)+'" data-group-key="'+esc(active.key)+'" data-model="'+esc(s.model)+'" data-task-id="'+esc(s.task_id??'')+'" data-task-version="'+esc(s.task_version??'')+'" data-score-version="'+esc(s.score_version??'')+'" data-limit="'+esc(s.limit??'')+'">'
    +'<span class="board-rank">'+esc(rk)+'</span>'
    +'<div class="board-model"><b title="'+esc(name)+'">'+esc(name)+'</b><small>'+esc(s.effort||'—')+' · '+esc(s.model||'')+'</small></div>'
    +'<div class="board-rate" title="'+esc(rankRateTitle(s))+'"><b>'+pct(sr)+'</b><small>合格 '+esc(s.passes??0)+' / 应计 '+esc(rr.attempts===null||rr.attempts===undefined?'—':rr.attempts)+'</small></div>'
    +'<div class="board-med"><b>'+(s.median_score===null||s.median_score===undefined?'—':esc(s.median_score))+'</b><small>通过中位分</small></div>'
    +'<div class="board-record"><b>'+esc(s.wins??0)+'-'+esc(s.losses??0)+'-'+esc(s.draws??0)+'</b><small>'+esc(s.rounds??games)+' 场</small></div></div>';
  }).join('')+(unranked.length?'<div class="home-board-more-note muted" style="padding:8px 2px 2px;font-size:11px;text-align:center">另有 '+unranked.length+' 组样本不足，未列入正式 Top 5</div>':'');
 }

 function sortedByLevel(items){
  const levelNum=t=>{const m=/^L(\d+)/.exec(t.level||'');return m?Number(m[1]):999;};
  return [...items].sort((a,b)=>levelNum(a)-levelNum(b)||String(a.id).localeCompare(String(b.id)));
 }
 function recommendedTasks(){
  const preferred=['led-chaser','timer-led','led-indicator'],out=[];
  for(const id of preferred){const t=tasksList.find(x=>x.id===id);if(t)out.push(t);}
  for(const t of sortedByLevel(tasksList))if(out.length<3&&!out.some(x=>x.id===t.id))out.push(t);
  return out.slice(0,3);
 }
 function renderRecommendations(){
  const box=$('#homeRecommended');
  if((tasksLoading||stateLoading)&&!tasksList.length){
   lastRecKey='';box.innerHTML='<p class="home-loading">正在读取推荐赛题…</p>';return;
  }
  const recKey=[tasksOk,homeStateOk,homeState?.busy?1:0,tasksList.map(t=>t.id).join(',')].join('|');
  if(recKey===lastRecKey)return;
  lastRecKey=recKey;
  if(!tasksOk){
   box.innerHTML='<div class="home-error" role="alert">推荐赛题加载失败。<br><button type="button" class="mini" data-home-retry>重试读取</button></div>';return;
  }
  const recs=recommendedTasks();
  if(!recs.length){box.innerHTML='<div class="home-empty"><strong>题库中暂无可推荐赛题</strong><span>请稍后刷新题库。</span></div>';return;}
  const busy=homeStateOk&&!!homeState?.busy,canSelect=homeStateOk&&!busy;
  const reason=busy?'比赛进行中，赛后可选':(!homeStateOk?'连接状态确认后可选题':'');
  box.innerHTML=recs.map(t=>{
   const diff=[t.difficulty,t.level].filter(Boolean).join(' ')||'—';
   const topo=taskTopology?taskTopology(t.id):'';
   const cta=canSelect
    ?'<a class="home-rec-select" data-rec-task="'+esc(t.id)+'" href="/arena?task_id='+encodeURIComponent(t.id)+'&amp;new=1">选用此题</a>'
    :'<button type="button" class="home-rec-select is-disabled" data-rec-task="'+esc(t.id)+'" disabled title="'+esc(reason)+'">选用此题</button>';
   return '<article class="home-rec-card" data-task-id="'+esc(t.id)+'"><div class="home-rec-topo" role="img" aria-label="'+esc(t.title)+' 电路拓扑示意图">'+topo+'</div><div class="home-rec-head"><h3>'+esc(t.title)+'</h3><span class="pill ok">'+esc(diff)+'</span></div><p class="home-rec-summary">'+esc(t.summary||'')+'</p><div class="home-rec-specs"><span title="限时">'+esc(minsec(t.limit))+'</span><span title="器件">'+esc(t.parts)+' 器件</span><span title="网络">'+esc(t.nets)+' 网络</span></div><div class="home-rec-actions"><small>'+(canSelect?'仅进入配置 · 不自动开赛':esc(reason))+'</small>'+cta+'</div></article>';
  }).join('');
 }

 function renderAll(){
  renderStats();renderHero();renderRecent();renderLeaderboard();renderRecommendations();refreshNotice();
 }

 async function refreshHistoryOnce(){
  if(loading){pendingHistoryRefresh=true;return;}
  if(historyRefreshPromise){pendingHistoryRefresh=true;return historyRefreshPromise;}
  historyRefreshPromise=(async()=>{
   try{
    historyData=normalizeHistory(await fetchJson('/history'));historyOk=true;
   }catch(e){historyOk=false;}
   finally{historyLoading=false;historyRefreshPromise=null;}
   renderStats();renderHero();renderRecent();renderLeaderboard();refreshNotice();
   if(pendingHistoryRefresh){pendingHistoryRefresh=false;if(!loading)return refreshHistoryOnce();}
  })();
  return historyRefreshPromise;
 }

 async function loadHome(){
  if(loading)return;
  loading=true;const seq=++loadSeq;
  stateLoading=historyLoading=tasksLoading=true;
  $('#mainContent').setAttribute('aria-busy','true');
  $('#homeRefresh').disabled=true;$('#homeRefresh').classList.add('is-spinning');
  refreshNotice();
  const stateTask=shellState().catch(e=>({ok:false,state:null,error:e?.message||'网络异常'}));
  let stateChange={refreshHistory:false};
  const stateResultTask=stateTask.then(result=>{
   if(seq===loadSeq){
    stateChange=applyHomeState(result.ok,result.state);stateLoading=false;
    renderHero();if(historyOk&&historyData){renderRecent();renderLeaderboard();}renderRecommendations();refreshNotice();
   }
   return result;
  });
  const historyTask=fetchJson('/history').then(normalizeHistory).then(data=>{
   if(seq===loadSeq){
    historyData=data;historyOk=true;historyLoading=false;
    renderStats();renderHero();renderRecent();renderLeaderboard();refreshNotice();
   }
   return data;
  });
  const tasksTask=fetchJson('/tasks').then(d=>{if(!Array.isArray(d))throw Error('题库数据格式无效');return d;}).then(data=>{
   if(seq===loadSeq){
    tasksList=data;tasksOk=true;tasksLoading=false;
    renderStats();renderRecommendations();refreshNotice();
   }
   return data;
  });
  const [sr,hr,tr]=await Promise.allSettled([stateResultTask,historyTask,tasksTask]);
  if(seq!==loadSeq)return;
  if(sr.status!=='fulfilled'){
   stateChange=applyHomeState(false,null);stateLoading=false;
   renderHero();renderRecommendations();refreshNotice();
  }
  if(hr.status!=='fulfilled'){
   historyOk=false;historyLoading=false;
   renderStats();renderHero();renderRecent();renderLeaderboard();refreshNotice();
  }
  if(tr.status!=='fulfilled'){
   tasksOk=false;tasksLoading=false;
   renderStats();renderRecommendations();refreshNotice();
  }
  loading=false;
  $('#mainContent').setAttribute('aria-busy','false');
  $('#homeRefresh').disabled=false;$('#homeRefresh').classList.remove('is-spinning');
  renderAll();
  if(pendingHistoryRefresh||stateChange.refreshHistory){pendingHistoryRefresh=false;refreshHistoryOnce();}
 }

 window.addEventListener('platform:state',e=>{
  const d=e.detail||{};
  const change=applyHomeState(d.ok,d.state);
  if(!change.changed)return;
  renderHero();renderRecommendations();refreshNotice();
  if(change.refreshHistory)refreshHistoryOnce();
 });
 $('#homeBoardGroup').addEventListener('change',e=>{selectedGroupKey=e.target.value;renderLeaderboard();});
 $('#homeRefresh').onclick=loadHome;
 $('#homeNoticeRetry').onclick=loadHome;
 document.addEventListener('click',e=>{if(e.target.closest('[data-home-retry]'))loadHome();});
 loadHome();
})();
