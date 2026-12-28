const {$,esc,minsec,fmtTok,pct,costHtml,costAtStartHtml,post}=window.Platform;
let data=null,state=null,tasksList=[];
const IS_RECORDS=location.pathname.replace(/\/+$/,'')==='/history-records';
const levelNum=t=>{const m=/^L(\d+)/.exec(t.level||'');return m?Number(m[1]):999;};
const sortedTasks=()=>[...tasksList].sort((a,b)=>levelNum(a)-levelNum(b)||String(a.id).localeCompare(String(b.id)));
const archiveOnly=s=>!!(s&&(s.archive_only===true||s.audit_status==='archive'));
const hasScore=s=>!archiveOnly(s)&&s.score!==null&&s.score!==undefined;
const auditDone=s=>!archiveOnly(s)&&s.audit_status==='complete';
const gateLabel=s=>archiveOnly(s)?'历史档案（不计分）':(s.audit_status==='pending'?'复核未结束':'复核不完整');
const groupText=g=>Object.entries(g||{}).map(([k,v])=>k+' '+(v[0]===null?'—':v[0])+'/'+v[1]).join('；');
const gatePill=(s,passText='硬门槛过')=>{
 if(archiveOnly(s))return '<span class="pill mut">历史档案（不计分）</span>';
 const cls=!auditDone(s)?'mut':(s.passed?'ok':'no');
 const txt=!auditDone(s)?gateLabel(s):(s.passed?passText:'未过硬门槛');
 return '<span class="pill '+cls+'">'+txt+'</span>';
};
const runLabel=id=>typeof id==='string'&&id.length>=15?id.slice(0,4)+'-'+id.slice(4,6)+'-'+id.slice(6,8)+' '+id.slice(9,11)+':'+id.slice(11,13)+':'+id.slice(13,15):String(id??'');
function historySearchText(r){
 const models=state?.models||{},parts=[r.run,runLabel(r.run),r.task_title,r.task_id,r.note];
 const addLane=v=>{if(!v||typeof v!=='object')return;parts.push(v.model,models[v.model]?.name,v.effort,v.status);};
 if(Array.isArray(r.lanes))r.lanes.forEach(addLane);
 if(typeof r.model==='string')parts.push(r.model,models[r.model]?.name,r.effort,r.name);
 return parts.filter(v=>typeof v==='string'&&v).join(' ').toLowerCase();
}

function syncHistoryView(){
 document.body.dataset.page=IS_RECORDS?'history-records':'leaderboard';
 document.title=(IS_RECORDS?'历史战绩':'排行榜')+' · KiCad 硬件评测平台';
 $('#historyPageEyebrow').textContent=IS_RECORDS?'ROUND HISTORY · 历史复盘':'LEADERBOARD · 同口径榜单';
 $('#historyPageTitle').textContent=IS_RECORDS?'历史战绩':'排行榜';
 $('#historyPageSubtitle').textContent=IS_RECORDS?'按赛题与难度筛选历史轮次，打开只读复盘、工程文件与评审记录。':'跨轮次对比模型与思考档位的正式胜负、通过率、用时和 Token 成本；榜单按题目版本与评分版本分组。';
 $('#leaderboardPanel').hidden=IS_RECORDS;
 $('#recordsPanel').hidden=!IS_RECORDS;
 $('#histFootLeaderboard').hidden=IS_RECORDS;
 if(IS_RECORDS)$('#viewRecordsLink').setAttribute('aria-current','page');else $('#viewRecordsLink').removeAttribute('aria-current');
 if(IS_RECORDS)$('#viewLeaderboardLink').removeAttribute('aria-current');else $('#viewLeaderboardLink').setAttribute('aria-current','page');
}

const taskCell=(title,tid,tv,diff,lv,sv)=>'<td class="wrap" style="min-width:130px"><b>'+esc(title||tid)+'</b><br><small class="muted">v'+esc(tv??'—')+' · '+esc(diff||'—')+(lv?' '+esc(lv):'')+(sv===3?' · 评分 v3':' · 历史档案')+'</small></td>';
function syncHistoryFilters(){
 const tSel=$('#histTaskFilter'),dSel=$('#histDiffFilter'),tv=tSel.value,dv=dSel.value;
 const seenT=new Map();
 for(const t of sortedTasks())seenT.set(String(t.id),t.title||String(t.id));
 for(const r of data.rounds){const k=String(r.task_id);if(r.task_id!==null&&r.task_id!==undefined&&!seenT.has(k))seenT.set(k,r.task_title||k);}
 tSel.replaceChildren(new Option('全部赛题',''),...[...seenT.entries()].map(([id,title])=>new Option(title,id)));
 tSel.value=seenT.has(tv)?tv:'';
 const seenD=new Set();
 for(const t of sortedTasks())if(t.difficulty)seenD.add(t.difficulty);
 for(const r of data.rounds)if(r.task_difficulty)seenD.add(r.task_difficulty);
 dSel.replaceChildren(new Option('全部难度',''),...[...seenD].map(d=>new Option(d,d)));
 dSel.value=seenD.has(dv)?dv:'';
}
function filteredTotals(rounds){
 const T={input:0,cached:0,output:0,cost:null,cost_lanes:0,unpriced_lanes:0,unmetered_lanes:0,cache_hit:null,cost_start_by_cur:{},cost_start_missing:0,total_lanes:0,cost_partial_lanes:0,cost_start_partial_lanes:0};
 let costSum=0;
 for(const r of rounds)for(const v of r.lanes){
  T.total_lanes++;
  const t=v.tokens;
  if(t){T.input+=t.input;T.cached+=t.cached;T.output+=t.output;if(v.cost!==null&&v.cost!==undefined){costSum+=v.cost;T.cost_lanes++;if(v.cost_complete===false||v.usage_state==='partial')T.cost_partial_lanes++;}else T.unpriced_lanes++}
  else T.unmetered_lanes++;
  if(v.cost_at_start!==null&&v.cost_at_start!==undefined&&v.cost_at_start_currency){const k=v.cost_at_start_currency;T.cost_start_by_cur[k]=(T.cost_start_by_cur[k]||0)+v.cost_at_start;if(v.cost_at_start_complete===false||v.usage_state==='partial')T.cost_start_partial_lanes++;}else T.cost_start_missing++;
 }
 if(T.cost_lanes)T.cost=Math.round(costSum*10000)/10000;
 T.cache_hit=T.input?Math.round(T.cached/T.input*10000)/10000:null;T.rounds=rounds.length;
 T.now_complete=T.total_lanes>0&&T.cost!==null&&T.cost_lanes===T.total_lanes&&T.cost_partial_lanes===0;
 T.start_complete=T.total_lanes>0&&T.cost_start_missing===0&&T.cost_start_partial_lanes===0;
 return T;
}
function miniBar(ratio,color){return '<span class="mini-bar"><i style="width:'+Math.max(0,Math.min(100,ratio*100)).toFixed(1)+'%;'+(color?'background:'+color:'')+'"></i></span>';}
function costPerPassEntry(e){
 if(!e)return '';
 const val=e.per_pass!==null&&e.per_pass!==undefined?esc(e.currency||'')+Number(e.per_pass).toFixed(4):'—';
 return '<span title="'+esc('cost='+e.cost+'，passes='+e.passes+'，attempts='+e.attempts)+'">'+val+'</span>'+(e.reason?'<br><small class="muted cpp-reason" style="display:inline-block;max-width:240px;white-space:normal">'+esc(e.reason)+'</small>':'');
}
function costPerPassCell(s){
 const cpp=s.cost_per_pass;if(!cpp)return '<td>—</td>';
 const start=cpp.at_start&&cpp.at_start.length?cpp.at_start.map(e=>costPerPassEntry(e)).join('<br>'):'<span class="muted">无快照</span>';
 const miss=cpp.missing_snapshot?'<br><small class="muted">'+cpp.missing_snapshot+' 席无快照未计当时口径</small>':'';
 return '<td style="font-size:11.5px;min-width:170px"><div>现价 '+costPerPassEntry(cpp.now)+'</div><div style="margin-top:4px">当时 '+start+'</div>'+miss+'</td>';
}
function costTotalsCardHtml(T,cur){
 const nowReasons=[],startReasons=[];
 if(T.unpriced_lanes)nowReasons.push(T.unpriced_lanes+' 席未设单价');
 if(T.unmetered_lanes)nowReasons.push(T.unmetered_lanes+' 席无用量');
 if(T.cost_partial_lanes)nowReasons.push(T.cost_partial_lanes+' 席部分计量');
 if(T.cost_start_partial_lanes)startReasons.push(T.cost_start_partial_lanes+' 席部分计量');
 if(T.cost_start_missing)startReasons.push(T.cost_start_missing+' 席缺完整当时值');
 const nowTxt=!T.total_lanes?'暂无轮次记录':(T.now_complete?('现价已覆盖全部 '+T.rounds+' 轮记录'):('现价汇总不完整'+(nowReasons.length?'：'+nowReasons.join('、'):'')));
 const startKeys=Object.keys(T.cost_start_by_cur).sort();
 const startVal=startKeys.length?startKeys.map(k=>esc(k)+T.cost_start_by_cur[k].toFixed(4)).join(' · '):'无完整当时金额';
 const startTxt=T.start_complete?'（当时完整覆盖）':('（当时汇总不完整'+(startReasons.length?'：'+startReasons.join('、'):'')+'）');
 return '<div class="cost-summary-card" data-now-complete="'+String(T.now_complete)+'" data-start-complete="'+String(T.start_complete)+'">'
  +'<span class="muted">累计估算成本（'+esc(cur)+'）</span><strong>'+(T.cost===null?((T.unpriced_lanes>0||T.unmetered_lanes===0)?'未设单价':'无用量数据'):esc(cur)+T.cost.toFixed(4))+'</strong>'
  +(!T.now_complete&&T.total_lanes?'<span class="pill warn cost-now-badge" style="margin-left:6px">不完整</span>':'')
  +'<small class="muted cost-now-note">'+esc(nowTxt)+'</small>'
  +'<small class="muted cost-start-note" style="display:block;margin-top:3px">当时估算：'+startVal+'<span class="cost-start-status">'+esc(startTxt)+'</span></small>'
  +'<div class="meter"><i style="width:100%;background:rgba(255,255,255,.14)"></i></div></div>';
}
function renderHistory(){
 if(!data)return;
 syncHistoryFilters();
 const tf=$('#histTaskFilter').value,df=$('#histDiffFilter').value,sq=$('#histSearch').value.trim().toLowerCase();
 const needles=sq?sq.split(/\s+/):[];
 const matches=x=>needles.every(n=>historySearchText(x).includes(n));
 const srows=data.stats.filter(s=>(!tf||String(s.task_id)===tf)&&(!df||String(s.task_difficulty||'')===df)&&matches(s));
 const rrows=data.rounds.filter(r=>(!tf||String(r.task_id)===tf)&&(!df||String(r.task_difficulty||'')===df)&&matches(r));
 const cur=data.pricing?.currency||'¥',T=filteredTotals(rrows);
 const inPct=T.input?T.cached/T.input:0,outPct=(T.input+T.output)?T.output/(T.input+T.output):0;
 $('#histTotals').innerHTML=
  '<div><span class="muted">累计输入 Token</span><strong title="'+T.input.toLocaleString()+'">'+fmtTok(T.input)+'</strong><small class="muted">其中缓存 '+fmtTok(T.cached)+'</small><div class="meter"><i style="width:'+(inPct*100).toFixed(1)+'%"></i></div></div>'+
  '<div><span class="muted">累计输出 Token</span><strong title="'+T.output.toLocaleString()+'">'+fmtTok(T.output)+'</strong><small class="muted">输入+输出 '+fmtTok(T.input+T.output)+'</small><div class="meter"><i style="width:'+(outPct*100).toFixed(1)+'%;background:var(--b)"></i></div></div>'+
  '<div><span class="muted">整体缓存命中率</span><strong>'+pct(T.cache_hit)+'</strong><small class="muted">缓存输入 / 总输入</small><div class="meter"><i style="width:'+((T.cache_hit||0)*100).toFixed(1)+'%;background:var(--a)"></i></div></div>'+
  costTotalsCardHtml(T,cur);
 $('#statsTable').innerHTML='<thead><tr><th>赛题</th><th>模型 / 档位</th><th>胜-负-平</th><th>胜率</th><th>通过率</th><th>通过作品中位分</th><th>用时中位数</th><th>超时 / 异常率</th><th>平均 Token</th><th>累计估算成本</th><th title="分子含同组失败尝试花费，分母为合格工程数；当时按币种分列">每个合格工程成本</th><th title="仅统计有上报的记录">工具失败</th><th>截断证据</th></tr></thead><tbody>'+
  (srows.length?srows.map(s=>{
   const winTitle='出场 '+s.rounds+' 次，正式对局 '+(s.wins+s.losses+s.draws)+' 次';
   const medTitle='仅统计通过作品：n='+s.passes+'，均分 '+s.avg_score+'，最高 '+s.best_score;
   const rateTitle='通过率 = '+s.passes+' / '+s.valid_lanes+'（正常交卷且复核完整的席位，含双失败与镜像）';
   return '<tr data-score-version="'+esc(s.score_version??'')+'">'+taskCell(s.task_title,s.task_id,s.task_version,s.task_difficulty,s.task_level,s.score_version)+
     '<td class="wrap"><b>'+esc(s.name)+'</b> <span class="effort-tag">'+esc(s.effort)+'</span><br><code style="font-size:10.5px">'+esc(s.model)+'</code></td>'+
    '<td title="'+winTitle+'"><b class="mono">'+s.wins+'-'+s.losses+'-'+s.draws+'</b><br><small class="muted">出场 '+s.rounds+' · 有效 '+s.valid_lanes+'</small></td>'+
    '<td title="'+winTitle+'">'+pct(s.win_rate)+'</td>'+
    '<td title="'+rateTitle+'"><b>'+pct(s.pass_rate)+'</b>'+miniBar(s.pass_rate||0)+'<br><small class="muted">'+s.passes+'/'+s.valid_lanes+'</small></td>'+
    '<td title="'+esc(medTitle)+'">'+(s.median_score===null||s.median_score===undefined?'<span class="muted">—</span>':'<b>'+s.median_score+'</b>'+miniBar(s.median_score/100,'var(--b)')+'<br><small class="muted">(n='+s.passes+')</small>')+'</td>'+
    '<td title="仅统计通过作品的用时中位数">'+(s.median_seconds===null||s.median_seconds===undefined?'—':minsec(s.median_seconds)+(s.passes?'<br><small class="muted">(n='+s.passes+')</small>':''))+'</td>'+
    '<td title="超时率 = 已超时席位 / 出场席位；异常率同理">'+pct(s.timeout_rate)+'<br><small class="muted">异常 '+pct(s.error_rate)+'</small></td>'+
    '<td>'+(s.avg_total===null?'—':fmtTok(s.avg_total))+'</td>'+
     '<td>'+(s.total_cost===null?(s.unpriced_lanes?'<button type="button" class="linkbtn price-open">未设单价</button>':'—'):esc(cur)+s.total_cost.toFixed(4))+'</td>'+costPerPassCell(s)+
     '<td class="mono">'+(s.tool_failures??'—')+'</td><td class="mono">'+(s.truncated_evidence??'—')+'</td></tr>';
  }).join(''):'<tr><td colspan="13" class="muted" style="padding:16px">'+(tf||df||needles.length?'当前筛选条件下暂无榜单记录。':'暂无已保存的比赛记录，开赛交卷后自动生成战绩。')+'</td></tr>')+'</tbody>';
 const lcell=(v,side)=>{
  const nm=state?.models?.[v.model]?.name||v.model,g=v.groups||{};
  const archive=archiveOnly(v);
  const bars=archive?'':Object.entries(g).map(([k,p])=>'<span class="'+(p[0]>=p[1]?'f':(p[0]>0?'p':'z'))+'" style="flex:'+p[1]+'" title="'+esc(k)+' '+(p[0]===null?'—':p[0])+'/'+p[1]+'"></span>').join('');
  return '<td class="wrap" style="min-width:170px" title="'+esc(archive?(v.archive_reason||'历史档案（不计分）'):groupText(g))+'"><div class="score-mini"><b>'+(hasScore(v)?v.score:'—')+'</b><span class="muted" style="font-size:11px">/100</span> '+gatePill(v,'硬门槛过')+(v.status!=='已交卷'?' <span class="pill mut">'+esc(v.status)+'</span>':'')+'</div><div class="score-mini-bar">'+bars+'</div><div class="muted" style="font-size:11px;margin-top:3px">'+esc(nm)+' · '+esc(v.effort)+'</div></td>';
 };
 $('#historyTable').innerHTML='<thead><tr><th>轮次</th><th>赛题</th><th>A 组</th><th>B 组</th><th>结果</th><th>总 Token</th><th title="按当前单价重算">估算成本</th><th title="按本轮开赛单价快照估算，缺快照旧轮只给现价">当时估算</th><th>用时</th><th>操作</th></tr></thead><tbody>'+
  (rrows.length?rrows.map(r=>{
   const id=r.run,a=r.lanes[0],b=r.lanes[1];
   const label=runLabel(id);
   const wtxt=r.winner==='A'?'A 胜':r.winner==='B'?'B 胜':r.winner==='tie'?'平局':'—';
   const ttip=t=>t?('输入 '+t.input.toLocaleString()+' / 输出 '+t.output.toLocaleString()):'无 Token 上报';
    return '<tr data-score-version="'+esc(a.score_version??'')+'"><td title="'+esc(id)+'" class="mono" style="font-size:11.5px">'+esc(label)+'<br><small class="muted">'+esc(r.series&&r.series.total>1?'第'+r.series.index+'/'+r.series.total+'轮':'单轮')+'</small></td>'+taskCell(r.task_title,r.task_id,r.task_version,r.task_difficulty,r.task_level,a.score_version)+lcell(a,'A')+lcell(b,'B')+
    '<td style="min-width:130px" title="'+esc(r.note)+'"><b>'+wtxt+'</b> <span class="pill '+(r.counted?'ok':'mut')+'">'+(r.counted?'计入战绩':'不计战绩')+'</span><span class="note-ellipsis">'+esc(r.note)+'</span>'+(r.legacy?'<small class="muted" style="font-size:10px">'+(r.archive_only?'历史档案（不计分）':'历史档案')+'</small>':'')+'</td>'+
    '<td><div title="'+esc(ttip(a.tokens))+'">A <b class="mono">'+fmtTok(a.tokens?.total)+'</b></div><div title="'+esc(ttip(b.tokens))+'">B <b class="mono">'+fmtTok(b.tokens?.total)+'</b></div></td>'+
    '<td><div>A '+costHtml(a.cost,a.tokens,cur)+(a.cost!==null&&a.cost!==undefined&&!a.cost_complete?'<small class="muted" title="'+esc(a.cost_reason||'')+'">(不全)</small>':'')+'</div><div>B '+costHtml(b.cost,b.tokens,cur)+(b.cost!==null&&b.cost!==undefined&&!b.cost_complete?'<small class="muted" title="'+esc(b.cost_reason||'')+'">(不全)</small>':'')+'</div></td>'+
    '<td><div>A '+costAtStartHtml(a)+'</div><div>B '+costAtStartHtml(b)+'</div></td>'+
    '<td class="mono" style="font-size:11.5px">'+minsec(a.seconds)+' / '+minsec(b.seconds)+'</td>'+
    '<td><div class="hist-actions"><a class="tbl-link" title="只读复盘本轮" href="/rounds/'+esc(id)+'">复盘</a><a class="tbl-link" title="双侧同步回放" href="/rounds/'+esc(id)+'/replay">回放</a><a class="tbl-link" href="/files/'+esc(id)+'/" target="_blank" rel="noopener">文件</a><a class="tbl-link" title="自动规则评分报告" href="/files/'+esc(id)+'/'+encodeURIComponent('自动评审.md')+'" target="_blank" rel="noopener">自动</a>'+(r.manual?'<a class="tbl-link" title="人工评审记录" href="/files/'+esc(id)+'/'+encodeURIComponent('赛后评审.md')+'" target="_blank" rel="noopener">人工</a>':'')+'<button type="button" class="tbl-link tbl-danger" data-delete-run="'+esc(id)+'" title="删除该轮全部历史文件，不可恢复">删除</button></div></td></tr>';
  }).join(''):'<tr><td colspan="10" class="muted" style="padding:16px">'+(tf||df||needles.length?'当前筛选条件下暂无历史轮次。':'暂无历史轮次。运行一轮后 results.json 与赛后评审.md 会保存在 Runs 下。')+'</td></tr>')+'</tbody>';
 const filtered=!!(tf||df||needles.length);
 $('#histFoot').textContent=(filtered?('筛选后显示 '+rrows.length+' / '+data.rounds.length+' 轮、榜单 '+srows.length+' / '+data.stats.length+' 组，上方汇总已按同一筛选范围重算。'):('共收录 '+rrows.length+' 轮结果（新→旧）。'))+'「复盘」打开只读历史详情；「自动」查看逐项自动评分，「人工」（如有）查看人工评审记录。';
 $('#histFootLeaderboard').textContent=filtered?('筛选后显示 '+srows.length+' / '+data.stats.length+' 个同口径榜单分组；汇总已按同一筛选范围重算。'):('共收录 '+srows.length+' 个同口径榜单分组；按通过率、通过作品中位分与用时中位数排序，不以总分替代硬门槛。');
}

let refreshSeq=0;
async function refresh(){
 const seq=++refreshSeq,btn=$('#histRefresh'),main=$('#mainContent');
 btn.disabled=true;main.setAttribute('aria-busy','true');
 try{
  const statePromise=window.Platform?.refreshState?window.Platform.refreshState():fetch('/state',{cache:'no-store'}).then(async r=>r.ok?{ok:true,state:await r.json(),error:''}:{ok:false,state:null,error:'HTTP '+r.status}).catch(e=>({ok:false,state:null,error:e?.message||'网络异常'}));
  const [hr,tr,sr]=await Promise.all([fetch('/history',{cache:'no-store'}),fetch('/tasks',{cache:'no-store'}),statePromise]);
  if(!hr.ok)throw Error('HTTP '+hr.status);
  const nextData=await hr.json(),nextTasks=tr.ok?await tr.json():null,nextState=sr?.ok?sr.state:null;
  if(seq!==refreshSeq)return;
  data=nextData;
  if(Array.isArray(nextTasks)&&nextTasks.length)tasksList=nextTasks;
  if(nextState)state=nextState;
  if(nextState&&window.Platform?.syncState)window.Platform.syncState(nextState,true,'');
  $('#historyError').hidden=true;
  renderHistory();
  $('#emptyHistory').hidden=data.rounds.length>0;
 }catch(e){
  if(seq!==refreshSeq)return;
  $('#historyError').hidden=false;
  $('#historyError').textContent='战绩加载失败（'+(e?.message||'网络异常')+'），请点击「刷新战绩」重试。';
 }finally{
  if(seq===refreshSeq){btn.disabled=false;main.setAttribute('aria-busy','false');}
 }
}
async function deleteRound(id,btn){
 if(!confirm('确认删除历史轮次 '+runLabel(id)+'？\n将同时删除该轮工程、回放、评审报告等全部文件，且不可恢复。'))return;
 if(btn)btn.disabled=true;
 try{
  const r=await post('/history/delete',{run:id});
  if(!r.ok)throw Error((await r.text())||('HTTP '+r.status));
  $('#historyError').hidden=true;
  await refresh();
 }catch(e){
  $('#historyError').hidden=false;
  $('#historyError').textContent='删除失败：'+(e?.message||'网络异常');
  if(btn&&btn.isConnected)btn.disabled=false;
 }
}
$('#histRefresh').onclick=refresh;
$('#histTaskFilter').onchange=renderHistory;
$('#histDiffFilter').onchange=renderHistory;
$('#histSearch').addEventListener('input',renderHistory);
$('#histResetFilter').onclick=()=>{$('#histSearch').value='';$('#histTaskFilter').value='';$('#histDiffFilter').value='';renderHistory();};
$('#historyTable').addEventListener('click',e=>{const btn=e.target.closest('button[data-delete-run]');if(btn)deleteRound(btn.dataset.deleteRun,btn);});
window.addEventListener('platform:pricing-saved',refresh);
syncHistoryView();
refresh();
