const {$,esc,minsec,fmtTok,pct,costHtml,costAtStartHtml,post,rankRate,rankRateTitle}=window.Platform;
let data=null,state=null,tasksList=[];
let boardTab='stats',selectedGroup='';
const IS_RECORDS=location.pathname.replace(/\/+$/,'')==='/history-records';
const levelNum=t=>{const m=/^L(\d+)/.exec(t.level||'');return m?Number(m[1]):999;};
const sortedTasks=()=>[...tasksList].sort((a,b)=>levelNum(a)-levelNum(b)||String(a.id).localeCompare(String(b.id)));
const archiveOnly=s=>!!(s&&(s.archive_only===true||s.audit_status==='archive'));
const hasScore=s=>!archiveOnly(s)&&s.score!==null&&s.score!==undefined;
const auditDone=s=>!archiveOnly(s)&&s.audit_status==='complete';
const gateLabel=s=>archiveOnly(s)?'历史档案（不计分）':(s.audit_status==='pending'?'复核未结束':'复核不完整');
const groupText=g=>Object.entries(g||{}).map(([k,v])=>k+' '+(v[0]===null?'—':v[0])+'/'+v[1]).join('；');
const attemptGroupKey=a=>JSON.stringify([a.task_id??null,a.task_version??null,a.score_version??null,a.limit??null]);
const attemptGroupTitle=g=>(g.task_title||g.task_id||'未知赛题')+' · 题目 v'+(g.task_version??'—')+' · 评分 v'+(g.score_version??'—')+' · 限时 '+(g.limit===null||g.limit===undefined?'—':minsec(g.limit));
const gatePill=(s,passText='硬门槛过')=>{
 if(archiveOnly(s))return '<span class="pill mut">历史档案（不计分）</span>';
 const cls=!auditDone(s)?'mut':(s.passed?'ok':'no');
 const txt=!auditDone(s)?gateLabel(s):(s.passed?passText:'未过硬门槛');
 return '<span class="pill '+cls+'">'+txt+'</span>';
};
const runLabel=id=>typeof id==='string'&&id.length>=15?id.slice(0,4)+'-'+id.slice(4,6)+'-'+id.slice(6,8)+' '+id.slice(9,11)+':'+id.slice(11,13)+':'+id.slice(13,15):String(id??'');
function laneSearchText(v,r,curName){
 const run=v.run||r?.run||'',tid=v.task_id??r?.task_id,title=v.task_title||r?.task_title||'';
 return [run,run?runLabel(run):'',tid,title,v.model,curName||v.name||state?.models?.[v.model]?.name,v.effort,v.status]
  .filter(x=>x!==null&&x!==undefined&&x!=='').map(String).join(' ').toLowerCase();
}
function laneMatchesQuery(v,r,tf,df,needles,curName){
 if(!v)return false;
 if(tf&&String(v.task_id??r?.task_id)!==tf)return false;
 if(df&&String(v.task_difficulty??r?.task_difficulty??'')!==df)return false;
 const hay=laneSearchText(v,r,curName);
 return needles.every(n=>hay.includes(n));
}
function laneMatchesLaneFilter(laneView,roundLike,taskId,diff,needles,curName){
 if(!laneView||archiveOnly(laneView)||(roundLike&&roundLike.archive_only))return false;
 return laneMatchesQuery(laneView,roundLike,taskId,diff,needles,curName);
}

function roundSearchText(r){
 const models=state?.models||{},parts=[r.run,runLabel(r.run),r.task_title,r.task_id,r.note];
 for(const v of (r.lanes||[])){if(!v||typeof v!=='object')continue;parts.push(v.model,models[v.model]?.name,v.effort,v.status);}
 return parts.filter(v=>typeof v==='string'&&v).join(' ').toLowerCase();
}
function syncHistoryView(){
 document.body.dataset.page=IS_RECORDS?'history-records':'leaderboard';
 document.title=(IS_RECORDS?'历史战绩':'排行榜')+' · KiCad 硬件评测平台';
 $('#historyPageEyebrow').textContent=IS_RECORDS?'ROUND HISTORY · 历史复盘':'LEADERBOARD · 同口径榜单';
 $('#historyPageTitle').textContent=IS_RECORDS?'历史战绩':'排行榜';
 $('#historyPageSubtitle').textContent=IS_RECORDS?'按赛题与难度筛选历史轮次，打开只读复盘、工程文件与评审记录。':'单题实力榜按同口径比较模型的排名成功率（合格 / 应计）与中位表现，单次成绩榜在同题、同评分规则与时限下比较单次工程成绩。';
 $('#leaderboardPanel').hidden=IS_RECORDS;
 $('#recordsPanel').hidden=!IS_RECORDS;
 $('#histFootLeaderboard').hidden=IS_RECORDS;
 if($('#totalsCaption'))$('#totalsCaption').textContent=IS_RECORDS?'Token 与成本汇总：按当前显示轮次的全部席位累加（含历史档案）':'Token 与成本汇总不含历史档案：只累加当前选中分组内筛选命中的非归档席位（含超时等全部实际消耗，只计命中席位、不含未命中对手席位）；无匹配分组时不统计';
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
function filteredTotals(matchedLanes){
 const T={input:0,cached:0,output:0,cost:null,cost_lanes:0,unpriced_lanes:0,unmetered_lanes:0,cache_hit:null,cost_start_by_cur:{},cost_start_missing:0,total_lanes:0,cost_partial_lanes:0,cost_start_partial_lanes:0};
 let costSum=0;
 for(const v of matchedLanes){
  T.total_lanes++;
  const t=v.tokens;
  if(t){T.input+=t.input;T.cached+=t.cached;T.output+=t.output;if(v.cost!==null&&v.cost!==undefined){costSum+=v.cost;T.cost_lanes++;if(v.cost_complete===false||v.usage_state==='partial')T.cost_partial_lanes++;}else T.unpriced_lanes++}
  else T.unmetered_lanes++;
  if(v.cost_at_start!==null&&v.cost_at_start!==undefined&&v.cost_at_start_currency){const k=v.cost_at_start_currency;T.cost_start_by_cur[k]=(T.cost_start_by_cur[k]||0)+v.cost_at_start;if(v.cost_at_start_complete===false||v.usage_state==='partial')T.cost_start_partial_lanes++;}else T.cost_start_missing++;
 }
 if(T.cost_lanes)T.cost=Math.round(costSum*10000)/10000;
 T.cache_hit=T.input?Math.round(T.cached/T.input*10000)/10000:null;
 T.now_complete=T.total_lanes>0&&T.cost!==null&&T.cost_lanes===T.total_lanes&&T.cost_partial_lanes===0;
 T.start_complete=T.total_lanes>0&&T.cost_start_missing===0&&T.cost_start_partial_lanes===0;
 return T;
}
function miniBar(ratio,color){return '<span class="mini-bar"><i style="width:'+Math.max(0,Math.min(100,ratio*100)).toFixed(1)+'%;'+(color?'background:'+color:'')+'"></i></span>';}
function costPerPassEntry(e){
 if(!e)return '';
 const val=e.per_pass!==null&&e.per_pass!==undefined?esc(e.currency||'')+Number(e.per_pass).toFixed(4):'—';
 return '<span title="'+esc('总成本 '+e.cost+'，合格工程 '+e.passes+' 个，计入尝试 '+e.attempts+' 次')+'">'+val+'</span>'+(e.reason?'<br><small class="muted cpp-reason" style="display:inline-block;max-width:240px;white-space:normal">'+esc(e.reason)+'</small>':'');
}
function costPerPassHtml(s){
 const cpp=s.cost_per_pass;if(!cpp)return '<span class="muted">—</span>';
 const start=cpp.at_start&&cpp.at_start.length?cpp.at_start.map(e=>costPerPassEntry(e)).join('<br>'):'<span class="muted">无快照</span>';
 const miss=cpp.missing_snapshot?'<br><small class="muted">'+cpp.missing_snapshot+' 席无快照未计当时口径</small>':'';
 return '<div>现价 '+costPerPassEntry(cpp.now)+'</div><div style="margin-top:4px">当时 '+start+'</div>'+miss;
}
function costPerPassCell(s){return '<td style="font-size:11.5px;min-width:170px">'+costPerPassHtml(s)+'</td>';}
let detailHtmlMap=new Map();
const STAT_HEAD='<thead><tr><th>名次</th><th>模型 / 档位</th><th title="排名成功率 = 合格工程占应计次数的比例">排名成功率</th><th title="通过作品得分中位数">中位分</th><th title="通过作品最高分">最佳分</th><th title="通过作品用时中位数（仅计有效用时）">用时</th><th title="均次成本（现价估算）">均次成本</th><th>详情</th></tr></thead>';
function avgCostHtml(s,cur){
 if(s.avg_cost!==null&&s.avg_cost!==undefined)return '<span title="现价估算（非账单）">'+esc(cur)+Number(s.avg_cost).toFixed(4)+'</span><br><small class="muted">现价估算</small>';
 return s.unpriced_lanes?'<button type="button" class="linkbtn price-open" title="尚未配置该模型的 Token 单价，点击设置">未设单价</button>':'<span class="muted">—</span>';
}
function totalCostHtml(s,cur){
 if(s.total_cost!==null&&s.total_cost!==undefined)return '<span title="按当前单价估算（现价估算），非账单">'+esc(cur)+Number(s.total_cost).toFixed(4)+'</span>';
 return s.unpriced_lanes?'<button type="button" class="linkbtn price-open" title="尚未配置该模型的 Token 单价，点击设置">未设单价</button>':'<span class="muted">—</span>';
}
function statRowHtml(s,cur,isObs,dkey){
 const medTitle='通过作品得分中位数（仅计硬门槛通过的工程）；均分 '+(s.avg_score===null||s.avg_score===undefined?'—':s.avg_score)+'，最高 '+(s.best_score===null||s.best_score===undefined?'—':s.best_score);
 const passTimeN=s.pass_time_n===null||s.pass_time_n===undefined?s.passes:s.pass_time_n;
 const rr=rankRate(s),raTxt=rr.attempts===null||rr.attempts===undefined?'—':rr.attempts;
 return '<tr data-score-version="'+esc(s.score_version)+'" data-group-key="'+esc(attemptGroupKey(s))+'" data-model="'+esc(s.model)+'" data-row-key="'+esc(dkey)+'">'+
  '<td>'+(isObs?'<span class="muted">–</span>':'<b class="mono">'+esc(s.rank)+'</b>')+'</td>'+
  '<td class="wrap"><b>'+esc(s.name||s.model)+'</b><br><small class="muted">'+esc(s.effort||'—')+' · '+esc(s.model)+'</small></td>'+
  '<td title="'+esc(rankRateTitle(s))+'"><b>'+pct(rr.value)+'</b><br><small class="muted">合格 '+esc(s.passes??0)+' / 应计 '+esc(raTxt)+'</small></td>'+
  '<td title="'+esc(medTitle)+'">'+(s.median_score===null||s.median_score===undefined?'<span class="muted">—</span>':'<b>'+esc(s.median_score)+'</b>')+'<br><small class="muted">(n='+esc(s.passes??0)+')</small></td>'+
  '<td title="通过作品最高分（仅计硬门槛通过的工程）">'+(s.best_score===null||s.best_score===undefined?'<span class="muted">—</span>':'<b>'+esc(s.best_score)+'</b>')+'</td>'+
  '<td class="mono" title="通过作品用时中位数（仅计有效用时）">'+(s.median_seconds===null||s.median_seconds===undefined?'<span class="muted">—</span>':minsec(s.median_seconds))+'<br><small class="muted">(n='+esc(passTimeN??0)+')</small></td>'+
  '<td title="均次成本（现价估算，币种 '+esc(cur)+'）= 累计估算成本 / 有成本席位数">'+avgCostHtml(s,cur)+'</td>'+
  '<td><button type="button" class="mini" data-detail-key="'+esc(dkey)+'" aria-expanded="false">展开</button></td></tr>';
}
function statDetailHtml(s,cur){
 const attr=s.attribution&&typeof s.attribution==='object'?s.attribution:{};
 const av=k=>{const v=attr[k];return typeof v==='number'&&Number.isFinite(v)?v:0;};
 const cnt=v=>(typeof v==='number'&&Number.isFinite(v))?esc(v):'—';
 const attrDefs=[['passed','硬门槛通过'],['hard_gate_failed','未过硬门槛'],['timeouts','超时'],['stopped','主动停止'],['errors','调用/运行异常'],['audit_incomplete','复核不完整'],['other','其他']];
 const attrSum=attrDefs.reduce((sum,item)=>sum+av(item[0]),0);
 const sampleTxt=s.sufficient_sample?'样本充足':'样本不足（'+(s.valid_lanes??0)+'/3）';
 const tok=(v,label)=>v===null||v===undefined?'<span class="muted">—</span>':'<span title="'+label+'：'+esc(v)+'（'+Number(v).toLocaleString()+'）">'+fmtTok(v)+'</span>';
 const dash=v=>v===null||v===undefined?'—':esc(v);
 const rr=rankRate(s),raTxt=rr.attempts===null||rr.attempts===undefined?'—':rr.attempts;
 return '<div class="stats-detail" data-detail-model="'+esc(s.model)+'"><div class="stats-detail-grid">'+
  '<div class="stats-detail-card" data-section="scope"><h4>口径与样本</h4><dl>'+
   '<dt>赛题全名</dt><dd title="'+esc(s.task_id||'')+'">'+esc(s.task_title||s.task_id||'—')+'</dd>'+
   '<dt>版本 / 时限</dt><dd>题目 v'+esc(s.task_version??'—')+' · 评分 v'+esc(s.score_version??'—')+' · '+esc(s.limit??'—')+'s</dd>'+
    '<dt title="全部非归档出场次数">测试次数</dt><dd><b>'+esc(s.rounds??0)+'</b> 次 <small class="muted">（全部出场）</small></dd>'+
    '<dt title="正常交卷且复核完整的次数">有效交卷</dt><dd><b>'+esc(s.valid_lanes??0)+'</b> 次 <small class="muted">（正常交卷且复核完整）</small></dd>'+
    '<dt title="计入排名的出场次数">应计次数</dt><dd><b>'+esc(raTxt)+'</b> 次 <small class="muted">（计入排名）</small></dd>'+
   '<dt>有效样本状态</dt><dd><span class="pill '+(s.sufficient_sample?'ok':'warn')+'">'+esc(sampleTxt)+'</span></dd>'+
  '</dl></div>'+
  '<div class="stats-detail-card" data-section="ref"><h4>参考指标</h4><dl>'+
    '<dt title="合格工程占应计次数的比例">排名成功率</dt><dd><b>'+pct(rr.value)+'</b>（'+esc(s.passes??0)+' / '+esc(raTxt)+'）</dd>'+
    '<dt title="合格工程占全部出场次数的比例">实际成功率</dt><dd><b>'+pct(s.success_rate)+'</b>（'+esc(s.passes??0)+' / '+esc(s.rounds??0)+'）</dd>'+
    '<dt title="合格工程占有效交卷次数的比例">交卷通过率</dt><dd><b>'+pct(s.pass_rate)+'</b>（'+esc(s.passes??0)+' / '+esc(s.valid_lanes??0)+'）</dd>'+
    '<dt title="仅统计通过硬门槛作品的平均得分">通过作品均分</dt><dd>'+dash(s.avg_score)+' <small class="muted">（仅通过作品）</small></dd>'+
    '<dt title="正式对局的胜、负、平局次数与胜率">胜-负-平</dt><dd><b class="mono">'+esc(s.wins??0)+'-'+esc(s.losses??0)+'-'+esc(s.draws??0)+'</b> · 胜率 '+pct(s.win_rate)+'</dd>'+
    '<dt title="全部出场中超时与异常所占的比例">超时 / 异常率</dt><dd>'+pct(s.timeout_rate)+' / '+pct(s.error_rate)+'</dd>'+
  '</dl></div>'+
  '<div class="stats-detail-card" data-section="attr"><h4>异常归因</h4>'+
   '<div class="attr-tags">'+attrDefs.map(item=>'<span data-attr="'+item[0]+'">'+item[1]+' <b>'+av(item[0])+'</b></span>').join('')+'</div>'+
    '<small class="muted" style="display:block;margin-top:6px">七类出场归因互不重叠，归因合计 <b>'+attrSum+'</b> 次 = 全部出场 <b>'+esc(s.rounds??0)+'</b> 次。</small>'+
    '<dl style="margin-top:8px">'+
     '<dt>应计次数</dt><dd data-rank-field="rank_attempts">'+cnt(s.rank_attempts)+'</dd>'+
     '<dt>排除次数</dt><dd data-rank-field="rank_excluded">'+cnt(s.rank_excluded)+'</dd>'+
     '<dt>暂缓次数</dt><dd data-rank-field="rank_pending">'+cnt(s.rank_pending)+'</dd>'+
     '<dt>其中待审停止</dt><dd data-rank-field="stops_pending">'+cnt(s.stops_pending)+'</dd>'+
     '<dt>确认模型失败</dt><dd data-rank-field="model_failures">'+cnt(s.model_failures)+'</dd>'+
    '</dl>'+
    '<small class="muted" style="display:block;margin-top:6px">排名成功率 = 合格工程 ÷ 应计次数。完整交卷（不论是否通过硬门槛）、超时、确认模型失败和待审停止均计入应计；平台故障与作废停止（排除次数）以及复核未完成或归因待确认的出场（暂缓次数）不计入应计。待审停止已包含在应计中，确认模型失败不含超时与硬门槛未过。应计次数为 0 时显示 —，不代表通过率为零。</small>'+
  '</div>'+
  '<div class="stats-detail-card" data-section="cost"><h4>成本明细</h4>'+
   '<div><b>每个合格工程成本</b> <small class="muted">（现价 / 当时）</small></div>'+
   '<div class="cpp-detail" style="font-size:11.5px;margin-top:4px">'+costPerPassHtml(s)+'</div>'+
   '<div style="margin-top:6px" title="total_cost（现价估算）">累计成本：'+totalCostHtml(s,cur)+'</div>'+
  '</div>'+
  '<div class="stats-detail-card" data-section="usage"><h4>用量与工具证据</h4><dl>'+
   '<dt title="avg_input">平均输入 Token</dt><dd>'+tok(s.avg_input,'平均输入 Token')+'</dd>'+
   '<dt title="avg_output">平均输出 Token</dt><dd>'+tok(s.avg_output,'平均输出 Token')+'</dd>'+
   '<dt title="avg_total">平均总 Token</dt><dd>'+tok(s.avg_total,'平均总 Token')+'</dd>'+
   '<dt title="cache_hit">缓存命中率</dt><dd>'+pct(s.cache_hit)+'</dd>'+
   '<dt title="total_cost">累计成本</dt><dd>'+totalCostHtml(s,cur)+'</dd>'+
   '<dt title="tool_failures">工具失败</dt><dd class="mono">'+dash(s.tool_failures)+'</dd>'+
   '<dt title="truncated_evidence">截断证据</dt><dd class="mono">'+dash(s.truncated_evidence)+'</dd>'+
  '</dl></div>'+
 '</div></div>';
}
function renderBoardSummary(statRows,attemptRows){
 const isStats=boardTab==='stats',rows=isStats?statRows:attemptRows;
 const models=new Set(rows.map(r=>r.model)).size;
 const n=isStats?rows.reduce((sum,s)=>sum+(Number(s.rounds)||0),0):rows.length;
 const passes=isStats?rows.reduce((sum,s)=>sum+(Number(s.passes)||0),0):rows.filter(a=>a.passed===true).length;
 const rate=n?passes/n:null;
 $('#boardSummary').innerHTML=
  '<div data-summary="models"><span class="muted">参赛模型</span><strong>'+models+'</strong><small class="muted">当前分组与筛选内去重模型数</small></div>'+
  '<div data-summary="tests"><span class="muted">'+(isStats?'测试次数':'有效交卷数')+'</span><strong>'+n+'</strong><small class="muted">'+(isStats?'可见模型全部出场次数之和':'可见的正常交卷且复核完整成绩条数')+'</small></div>'+
  '<div data-summary="passes"><span class="muted">合格工程</span><strong>'+passes+'</strong><small class="muted">'+(isStats?'可见模型通过硬门槛的工程数':'通过硬门槛的成绩条数')+'</small></div>'+
  (isStats
   ?'<div data-summary="rate" title="实际成功率 = 合格工程占全部出场次数的比例（非排名成功率）"><span class="muted">实际成功率</span><strong>'+(rate===null?'—':pct(rate))+'</strong><small class="muted">合格/全部出场：'+passes+' / '+n+'</small></div>'
   :'<div data-summary="rate" title="交卷通过率 = 合格工程占有效交卷次数的比例（非排名成功率）"><span class="muted">交卷通过率</span><strong>'+(rate===null?'—':pct(rate))+'</strong><small class="muted">合格/有效交卷：'+passes+' / '+n+'</small></div>');
}
function toggleStatDetail(btn){
 const key=btn.dataset.detailKey,tr=btn.closest('tr');
 if(!tr)return;
 const next=tr.nextElementSibling;
 if(next&&next.classList.contains('stats-detail-row')&&next.dataset.detailFor===key){
  next.remove();btn.setAttribute('aria-expanded','false');btn.dataset.expanded='false';btn.textContent='展开';return;
 }
 const html=detailHtmlMap.get(key);
 if(html===undefined)return;
 tr.insertAdjacentHTML('afterend','<tr class="stats-detail-row" data-detail-for="'+esc(key)+'"><td colspan="8">'+html+'</td></tr>');
 btn.setAttribute('aria-expanded','true');btn.dataset.expanded='true';btn.textContent='收起';
}
function costTotalsCardHtml(T,cur){
 const nowReasons=[],startReasons=[];
 if(T.unpriced_lanes)nowReasons.push(T.unpriced_lanes+' 席未设单价');
 if(T.unmetered_lanes)nowReasons.push(T.unmetered_lanes+' 席无用量');
 if(T.cost_partial_lanes)nowReasons.push(T.cost_partial_lanes+' 席部分计量');
 if(T.cost_start_partial_lanes)startReasons.push(T.cost_start_partial_lanes+' 席部分计量');
 if(T.cost_start_missing)startReasons.push(T.cost_start_missing+' 席缺完整当时值');
 const nowTxt=!T.total_lanes?'暂无匹配席位记录':(T.now_complete?('现价已覆盖全部 '+T.total_lanes+' 个匹配席位'):('现价汇总不完整'+(nowReasons.length?'：'+nowReasons.join('、'):'')));
 const startKeys=Object.keys(T.cost_start_by_cur).sort();
 const startVal=startKeys.length?startKeys.map(k=>esc(k)+T.cost_start_by_cur[k].toFixed(4)).join(' · '):'无完整当时金额';
 const startTxt=T.start_complete?'（当时完整覆盖）':('（当时汇总不完整'+(startReasons.length?'：'+startReasons.join('、'):'')+'）');
 return '<div class="cost-summary-card" data-now-complete="'+String(T.now_complete)+'" data-start-complete="'+String(T.start_complete)+'">'
  +'<span class="muted">累计估算成本（'+esc(cur)+'）</span><strong>'+(T.total_lanes===0?'—':(T.cost===null?((T.unpriced_lanes>0||T.unmetered_lanes===0)?'未设单价':'无用量数据'):esc(cur)+T.cost.toFixed(4)))+'</strong>'
  +(!T.now_complete&&T.total_lanes?'<span class="pill warn cost-now-badge" style="margin-left:6px">不完整</span>':'')
  +'<small class="muted cost-now-note">'+esc(nowTxt)+'</small>'
  +'<small class="muted cost-start-note" style="display:block;margin-top:3px">当时估算：'+startVal+'<span class="cost-start-status">'+esc(startTxt)+'</span></small>'
  +'<div class="meter"><i style="width:100%;background:rgba(255,255,255,.14)"></i></div></div>';
}
function syncBoardTabs(){
 const isStats=boardTab==='stats';
 $('#boardTabStats').setAttribute('aria-pressed',String(isStats));
 $('#boardTabAttempts').setAttribute('aria-pressed',String(!isStats));
 $('#statsBoardPanel').hidden=!isStats;
 $('#attemptsPanel').hidden=isStats;
 $('#leaderboardHeading').textContent=isStats?'单题实力榜':'单次成绩榜';
 $('#boardHeadNote').textContent=isStats
  ?'主排名指标为排名成功率（合格 / 应计）；有效交卷满 3 次（样本充足）进入正式排名，不足 3 次进入观察区；按精确比例、中位分与用时排定，并列同名次，筛选不改变原始名次。'
  :'仅显示所选「赛题 + 题目版本 + 评分版本 + 时限」分组；按硬门槛通过、得分降序、用时升序排名，指标相同并列同名次，关键词筛选不改变原始名次。';
}
function boardGroupPart(v){
 if(v===null||v===undefined)return [1,0,''];
 if(typeof v==='number')return [0,0,v];
 return [0,1,String(v)];
}
function compareBoardGroup(a,b){
 for(let i=0;i<4;i++){
  const x=boardGroupPart(a[i]),y=boardGroupPart(b[i]);
  for(let j=0;j<3;j++){
   if(x[j]<y[j])return -1;
   if(x[j]>y[j])return 1;
  }
 }
 return 0;
}
function buildBoardGroups(){
 const byKey=new Map();
 const add=(x,field)=>{
  const key=attemptGroupKey(x);
  let g=byKey.get(key);
  if(!g){
   g={key,task_id:x.task_id??null,task_version:x.task_version??null,score_version:x.score_version??null,limit:x.limit??null,
      tuple:[x.task_id??null,x.task_version??null,x.score_version??null,x.limit??null],
      task_title:x.task_title,task_difficulty:x.task_difficulty,statsItems:[],attemptItems:[],parts:[]};
   byKey.set(key,g);
  }
  if(!g.task_title&&x.task_title)g.task_title=x.task_title;
  if(!g.task_difficulty&&x.task_difficulty)g.task_difficulty=x.task_difficulty;
   g[field].push(x);g.parts.push(laneSearchText(x,x,x.name||state?.models?.[x.model]?.name));
 };
 for(const s of (Array.isArray(data.stats)?data.stats:[]))add(s,'statsItems');
 for(const a of (Array.isArray(data.attempts)?data.attempts:[]))add(a,'attemptItems');
 const groups=[...byKey.values()].sort((a,b)=>compareBoardGroup(a.tuple,b.tuple));
 for(const g of groups)g.hay=[g.task_title,g.task_id,...g.parts].filter(v=>typeof v==='string'&&v).join(' ').toLowerCase();
 return groups;
}
function syncBoardGroupPicker(tf,df,needles,allGroups){
 const groups=allGroups.filter(g=>(!tf||String(g.task_id)===tf)&&(!df||String(g.task_difficulty||'')===df)&&(!needles.length||needles.every(n=>g.hay.includes(n))));
 const sel=$('#boardGroupSelect');
 let active=null;
 if(groups.length){
  active=groups.find(g=>g.key===selectedGroup)||groups[0];
  selectedGroup=active.key;
  sel.replaceChildren(...groups.map(g=>new Option(attemptGroupTitle(g)+'（'+(boardTab==='stats'?g.statsItems.length:g.attemptItems.length)+' 条）',g.key)));
  sel.disabled=false;sel.value=active.key;
 }else{
  sel.replaceChildren(new Option('无匹配的同口径分组',''));
  sel.disabled=true;sel.value='';
 }
 return active;
}
function renderAttempts(tf,df,needles,cur,active){
 const rows=active?active.attemptItems.filter(a=>laneMatchesLaneFilter(a,a,tf,df,needles,a.name||state?.models?.[a.model]?.name)):[];
 const scopeEmpty='暂无符合收录口径的单次成绩（仅收录评分 v3、非历史档案且复核完整的已交卷工程）。';
 const emptyText=!active?((tf||df||needles.length||data.attempts.length)?'当前筛选条件下暂无匹配的同口径分组。':scopeEmpty):(active.attemptItems.length?'当前分组筛选后暂无匹配的单次成绩。':scopeEmpty);
 $('#attemptsTable').innerHTML='<thead><tr><th>名次</th><th>模型 / 档位</th><th>得分</th><th>硬门槛</th><th>用时</th><th>成本</th><th>轮次</th></tr></thead><tbody>'+
  (rows.length?rows.map(a=>'<tr data-run="'+esc(a.run)+'" data-side="'+esc(a.side)+'" data-group-key="'+esc(attemptGroupKey(a))+'">'+
    '<td>'+(a.rank===null||a.rank===undefined?'<span class="muted">–</span>':'<b class="mono">'+esc(a.rank)+'</b>')+'</td>'+
    '<td class="wrap"><b>'+esc(a.name||a.model)+'</b><br><small class="muted">'+esc(a.effort||'—')+' · '+esc(a.model)+'</small></td>'+
    '<td>'+(a.score===null||a.score===undefined?'<span class="muted">—</span>':'<b class="mono">'+esc(a.score)+'</b>')+'</td>'+
    '<td><span class="pill '+(a.passed===true?'ok':'no')+'">'+(a.passed===true?'硬门槛过':'未过硬门槛')+'</span></td>'+
    '<td class="mono">'+(a.seconds===null||a.seconds===undefined?'—':minsec(a.seconds))+'</td>'+
    '<td>'+costHtml(a.cost,null,cur)+'</td>'+
    '<td><a class="tbl-link" title="只读复盘本轮 '+esc(a.run)+'" href="/rounds/'+esc(a.run)+'">'+esc(runLabel(a.run))+'</a></td></tr>').join('')
   :'<tr><td colspan="7" class="muted" style="padding:16px">'+esc(emptyText)+'</td></tr>')+'</tbody>';
 return rows;
}
function renderHistory(){
 if(!data)return;
 syncHistoryFilters();
 const tf=$('#histTaskFilter').value,df=$('#histDiffFilter').value,sq=$('#histSearch').value.trim().toLowerCase();
 const needles=sq?sq.split(/\s+/):[];
 const statsMatches=s=>laneMatchesLaneFilter(s,s,tf,df,needles,s.name||state?.models?.[s.model]?.name);
 const srows=data.stats.filter(statsMatches);
 const allGroups=buildBoardGroups(),activeGroup=syncBoardGroupPicker(tf,df,needles,allGroups);
 const statRows=activeGroup?activeGroup.statsItems.filter(statsMatches):[];
 const laneCurName=v=>v.name||state?.models?.[v.model]?.name;
 const rrows=IS_RECORDS
  ?data.rounds.filter(r=>(!tf||String(r.task_id)===tf)&&(!df||String(r.task_difficulty||'')===df)&&needles.every(n=>roundSearchText(r).includes(n)))
  :data.rounds.filter(r=>(r.lanes||[]).some(v=>laneMatchesQuery(v,r,tf,df,needles,laneCurName(v))));
 const matchedLanes=[];
 if(IS_RECORDS){for(const r of rrows)for(const v of (r.lanes||[]))matchedLanes.push(v);}
 else if(activeGroup){for(const r of data.rounds)for(const v of (r.lanes||[]))if(attemptGroupKey(v)===activeGroup.key&&laneMatchesLaneFilter(v,r,tf,df,needles,laneCurName(v)))matchedLanes.push(v);}
 const cur=data.pricing?.currency||'¥',T=filteredTotals(matchedLanes);
 const inPct=T.input?T.cached/T.input:0,outPct=(T.input+T.output)?T.output/(T.input+T.output):0;
 $('#histTotals').innerHTML=
  '<div><span class="muted">累计输入 Token</span><strong title="'+T.input.toLocaleString()+'">'+fmtTok(T.input)+'</strong><small class="muted">其中缓存 '+fmtTok(T.cached)+'</small><div class="meter"><i style="width:'+(inPct*100).toFixed(1)+'%"></i></div></div>'+
  '<div><span class="muted">累计输出 Token</span><strong title="'+T.output.toLocaleString()+'">'+fmtTok(T.output)+'</strong><small class="muted">输入+输出 '+fmtTok(T.input+T.output)+'</small><div class="meter"><i style="width:'+(outPct*100).toFixed(1)+'%;background:var(--b)"></i></div></div>'+
  '<div><span class="muted">整体缓存命中率</span><strong>'+pct(T.cache_hit)+'</strong><small class="muted">缓存输入 / 总输入</small><div class="meter"><i style="width:'+((T.cache_hit||0)*100).toFixed(1)+'%;background:var(--a)"></i></div></div>'+
  costTotalsCardHtml(T,cur);
 detailHtmlMap=new Map();
 const isOfficialRow=s=>s.rank!==null&&s.rank!==undefined&&s.sufficient_sample!==false;
 const officialRows=activeGroup?statRows.filter(isOfficialRow):[],observeRows=activeGroup?statRows.filter(s=>!isOfficialRow(s)):[];
 const noGroupEmpty=tf||df||needles.length?'当前筛选条件下暂无榜单记录。':'暂无已保存的比赛记录，开赛交卷后自动生成战绩。';
 const offEmpty=!activeGroup?noGroupEmpty:('暂无达到排名门槛（有效交卷 ≥ 3 次）的模型'+(observeRows.length?'，样本不足模型见下方观察区。':'。'));
 $('#statsTable').innerHTML=STAT_HEAD+'<tbody>'+
  (officialRows.length?officialRows.map((s,i)=>{const dk='st-'+i;detailHtmlMap.set(dk,statDetailHtml(s,cur));return statRowHtml(s,cur,false,dk);}).join('')
   :'<tr class="board-empty-row"><td colspan="8" class="muted" style="padding:16px">'+esc(offEmpty)+'</td></tr>')+'</tbody>';
 $('#observeTable').innerHTML=STAT_HEAD+'<tbody>'+
  (observeRows.length?observeRows.map((s,i)=>{const dk='ob-'+i;detailHtmlMap.set(dk,statDetailHtml(s,cur));return statRowHtml(s,cur,true,dk);}).join('')
   :'<tr class="board-empty-row"><td colspan="8" class="muted" style="padding:16px">当前分组可见模型均已达到排名门槛，观察区暂无记录。</td></tr>')+'</tbody>';
 $('#observeBoard').hidden=observeRows.length===0;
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
 const attemptRows=renderAttempts(tf,df,needles,cur,activeGroup);
 renderBoardSummary(statRows,attemptRows);
 syncBoardTabs();
 if(boardTab==='stats'){
  const rule='主排名指标为排名成功率（合格 / 应计），有效交卷满 3 次进入正式排名（并列同名次并跳号），其余进入观察区不占名次；筛选不改变原始名次。';
  $('#histFootLeaderboard').textContent=activeGroup
   ?'当前分组：'+attemptGroupTitle(activeGroup)+'；显示 '+statRows.length+' / '+activeGroup.statsItems.length+' 个模型档位。'+rule
   :'当前无匹配的同口径分组，显示 0 条。'+rule;
 }else{
  const rule='仅统计评分 v3 且复核完整的已交卷工程；按硬门槛通过、得分降序、用时升序预先排名，指标相同并列同名次（如 1、1、3），关键词筛选不改变原始名次。';
  $('#histFootLeaderboard').textContent=activeGroup
   ?'当前分组：'+attemptGroupTitle(activeGroup)+'；显示 '+attemptRows.length+' / '+activeGroup.attemptItems.length+' 条（收录单次成绩共 '+data.attempts.length+' 条）。'+rule
   :'当前无匹配的同口径分组，显示 0 条（收录单次成绩共 '+data.attempts.length+' 条）。'+rule;
 }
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
$('#boardTabStats').onclick=()=>{boardTab='stats';renderHistory();};
$('#boardTabAttempts').onclick=()=>{boardTab='attempts';renderHistory();};
$('#boardGroupSelect').onchange=e=>{selectedGroup=e.target.value;renderHistory();};
$('#historyTable').addEventListener('click',e=>{const btn=e.target.closest('button[data-delete-run]');if(btn)deleteRound(btn.dataset.deleteRun,btn);});
$('#statsBoardPanel').addEventListener('click',e=>{const btn=e.target.closest('button[data-detail-key]');if(btn)toggleStatDetail(btn);});
window.addEventListener('platform:pricing-saved',refresh);
syncHistoryView();
refresh();
