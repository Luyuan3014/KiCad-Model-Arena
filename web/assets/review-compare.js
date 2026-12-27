(function(){
 const {esc,icon,minsec,fmtTok}=window.Platform;
 const GROUPS=['电路连接','元件与封装','原理图可读性','PCB','验证'];
 const GROUPS_V2=['电路功能','元件与封装','原理图可读性','PCB 布局','PCB 布线','工程验证'];
 function isV2Lanes(la,lb){
  return !!(la&&la.score_version===2)||!!(lb&&lb.score_version===2)
   ||!!(la&&!la.score_version&&la.groups&&'电路功能' in la.groups)
   ||!!(lb&&!lb.score_version&&lb.groups&&'电路功能' in lb.groups);
 }
 function groupNamesFor(la,lb){
  const base=(isV2Lanes(la,lb)?GROUPS_V2:GROUPS).slice(),extra=[];
  for(const l of [la,lb]){
   const g=l&&l.groups&&typeof l.groups==='object'?l.groups:{};
   for(const k of Object.keys(g))if(!base.includes(k)&&!extra.includes(k))extra.push(k);
  }
  return base.concat(extra);
 }
 const cache=new WeakMap();

 function num(v){return typeof v==='number'&&Number.isFinite(v)?v:null;}
 function nonNeg(v){const n=num(v);return n!==null&&n>=0?n:null;}
 function pos(v){const n=num(v);return n!==null&&n>0?n:null;}
 function scoreNum(v){const n=num(v);return n!==null&&n>=0&&n<=100?n:null;}
 function cleanNum(n){if(n===null||n===undefined)return null;const r=Math.round(n*100)/100;return r===0?0:r;}
 function plain(n){const c=cleanNum(n);if(c===null)return '—';return Number.isInteger(c)?String(c):c.toFixed(2).replace(/0+$/,'').replace(/\.$/,'');}
 function signed(n){const c=cleanNum(n);if(c===null)return '—';return (c>0?'+':'')+plain(c);}
 function tuple(v){return {got:nonNeg(Array.isArray(v)?v[0]:null),max:pos(Array.isArray(v)?v[1]:null)};}

 const METRICS=[
  {key:'erc',label:'ERC 错误',get:l=>nonNeg(l?.erc),fmt:v=>plain(v),dfmt:v=>signed(v)},
  {key:'drc',label:'DRC 错误',get:l=>nonNeg(l?.drc),fmt:v=>plain(v),dfmt:v=>signed(v)},
  {key:'open',label:'未连接',get:l=>nonNeg(l?.open),fmt:v=>plain(v),dfmt:v=>signed(v)},
  {key:'parity',label:'图板差异',get:l=>nonNeg(l?.parity),fmt:v=>plain(v),dfmt:v=>signed(v)},
  {key:'seconds',label:'交卷用时',get:l=>nonNeg(l?.seconds),fmt:v=>minsec(v),dfmt:v=>v===null?'—':signed(v)+' 秒'},
  {key:'tokens',label:'总 Token',get:l=>nonNeg(l?.tokens?.total),fmt:v=>fmtTok(v),dfmt:v=>v===null?'—':(v===0?'0':(v>0?'+':'-')+fmtTok(Math.abs(v)))},
 ];

 function laneMeta(l,side,models){
  l=l&&typeof l==='object'?l:{};
  const id=typeof l.model==='string'?l.model:'';
  const modelText=(id&&models[id]?.name)?String(models[id].name):(id||'—');
  let gateCls='mut',gateText='复核未结束',gateIcon='shield';
  if(l.audit_status==='complete'){
   if(l.passed===true){gateCls='ok';gateText='硬门槛通过';gateIcon='shield-ok';}
   else if(l.passed===false){gateCls='no';gateText='未过硬门槛';gateIcon='shield-no';}
   else gateText='硬门槛未确认';
  }else if(l.audit_status&&l.audit_status!=='pending'){gateText='复核不完整';}
  const score=scoreNum(l.score);
  return {side,modelText,effort:typeof l.effort==='string'&&l.effort?l.effort:'—',status:typeof l.status==='string'&&l.status?l.status:'—',gateCls,gateText,gateIcon,score,auditComplete:l.audit_status==='complete'&&gateCls!=='mut'};
 }

 function buildModel(state){
  const lanes=Array.isArray(state?.lanes)?state.lanes:[],models=state?.models||{};
  const la=lanes[0],lb=lanes[1],ma=laneMeta(la,'A',models),mb=laneMeta(lb,'B',models);
  const sa=scoreNum(la?.score),sb=scoreNum(lb?.score),scoreDiff=sa!==null&&sb!==null?cleanNum(sa-sb):null;
  const o=state?.outcome&&typeof state.outcome==='object'?state.outcome:null;
  const officialCounted=!!(o&&o.counted===true&&(o.winner==='A'||o.winner==='B'||o.winner==='tie'));
  let formalText='正式判定：暂不判胜（复核未结束或证据未完整）',formalCls='pill mut';
  if(officialCounted&&o.winner==='A'){formalText='正式判定：A 组胜';formalCls='pill ok';}
  else if(officialCounted&&o.winner==='B'){formalText='正式判定：B 组胜';formalCls='pill ok';}
  else if(officialCounted&&o.winner==='tie'){formalText='正式判定：双方平局';formalCls='pill warn';}
  else if(o&&o.reason==='pending'){formalText='正式判定：暂不判胜';formalCls='pill mut';}
  else if(o){formalText='正式判定：不计正式胜负';formalCls='pill mut';}
  const scoreLead=scoreDiff===null?'总分差：一方或双方分数缺失':scoreDiff===0?'双方总分相同':'分数较高：'+(scoreDiff>0?'A 组':'B 组')+(officialCounted?'':'（非正式胜方）');

  const isV2=isV2Lanes(la,lb),names=groupNamesFor(la,lb);
  const rows=names.map(name=>{
   const ta=tuple(la?.groups?.[name]),tb=tuple(lb?.groups?.[name]);
   const a=la?.audit_status==='complete'?ta:{got:null,max:ta.max},b=lb?.audit_status==='complete'?tb:{got:null,max:tb.max};
   const diff=a.got!==null&&b.got!==null?cleanNum(a.got-b.got):null;
   return {name,ag:a.got,am:a.max,bg:b.got,bm:b.max,diff};
  });
  let maxIdx=-1,maxAbs=-1;
  rows.forEach((r,i)=>{if(r.diff!==null&&Math.abs(r.diff)>maxAbs){maxAbs=Math.abs(r.diff);maxIdx=i;}});
  let maxLabel='暂无成对分项数据',maxNote='缺少双方成对的分项数值',highlightIdx=-1;
  if(maxIdx>=0&&maxAbs>0){
   highlightIdx=maxIdx;maxLabel=rows[maxIdx].name+'（'+signed(rows[maxIdx].diff)+' 分）';
   maxNote='按已有成对分项的 |A−B| 比较，差值方向见行内数值，不代表根因。';
  }else if(maxIdx>=0){maxLabel='各项差值均为 0';maxNote=(isV2?'六项':'五类')+'分项的成对差值绝对值均为 0。';}

  const mrows=METRICS.map(m=>{
   const av=m.get(la),bv=m.get(lb),dv=av!==null&&bv!==null?cleanNum(av-bv):null;
   return {key:m.key,label:m.label,aVal:av,bVal:bv,aText:av===null?'—':m.fmt(av),bText:bv===null?'—':m.fmt(bv),diffText:dv===null?'—':m.dfmt(dv),aTitle:av!==null?plain(av)+(m.key==='tokens'?' Token':''):'',bTitle:bv!==null?plain(bv)+(m.key==='tokens'?' Token':''):''};
  });

  const coreComplete=ma.status==='已交卷'&&mb.status==='已交卷'&&ma.auditComplete&&mb.auditComplete&&sa!==null&&sb!==null&&rows.every(r=>r.ag!==null&&r.am!==null&&r.bg!==null&&r.bm!==null);
  const metricsComplete=mrows.every(r=>r.aVal!==null&&r.bVal!==null);
  const source=typeof state?.compareSource==='string'&&state.compareSource?state.compareSource:'本轮 /state 已返回字段';
  let level='complete',badgeText='数据完整',badgeCls='pill ok',scopeNote='数据来自'+source+'；差值均为 A−B，仅用于解释评分构成，不代表因果。';
  if(!coreComplete){level='incomplete';badgeText='数据不完整';badgeCls='pill warn';scopeNote='数据不完整，仅供定位差异：分数、门槛或分项尚未确认/缺失；缺失值以「—」标注，不产生新的胜负结论。';}
  else if(!metricsComplete){level='partial-metrics';badgeText='部分指标缺失';badgeCls='pill mut';scopeNote='评分与门槛字段完整；部分工程指标缺失并以「—」显示。对比仅供定位差异，不代表根因。';}
  const outcomeNote=o&&typeof o.note==='string'&&o.note?o.note:(coreComplete?'本轮未返回后端 outcome 说明。':'后端胜负结论未完成：当前差值仅供定位差异，不产生正式胜方。');
  return {run:String(state?.run||''),level,badgeText,badgeCls,scopeNote,outcomeNote,officialCounted,formalText,formalCls,scoreDiff,scoreDiffText:signed(scoreDiff),scoreLead,maxLabel,maxNote,highlightIdx,lanes:[ma,mb],rows,mrows};
 }

 function scoreCell(got,max){
  if(got===null)return '<b>—</b>';
  return '<b>'+esc(plain(got))+'</b><small>'+(max!==null?' / '+esc(plain(max)):' / —')+'</small>';
 }
 function barTrack(cls,w){
  return '<span class="pair-track"><i class="'+cls+'" style="width:'+w.toFixed(1)+'%"></i></span>';
 }
 function barHtml(r){
  const scale=Math.max(r.am||0,r.bm||0,1);
  const aw=r.ag===null?null:Math.max(0,Math.min(100,r.ag/scale*100)),bw=r.bg===null?null:Math.max(0,Math.min(100,r.bg/scale*100));
  const label=r.name+'：A 组 '+(r.ag===null?'缺数据':plain(r.ag)+(r.am!==null?' / '+plain(r.am):''))+'，B 组 '+(r.bg===null?'缺数据':plain(r.bg)+(r.bm!==null?' / '+plain(r.bm):''))+'，差值 '+signed(r.diff);
  const aBar=r.ag===null?'<span class="pair-track"></span>':barTrack('bar-a',aw),bBar=r.bg===null?'<span class="pair-track"></span>':barTrack('bar-b',bw);
  return '<div class="pair-bars" role="img" aria-label="'+esc(label)+'"><div class="pair-bar-row"><span class="pair-tag">A</span>'+aBar+'</div><div class="pair-bar-row"><span class="pair-tag">B</span>'+bBar+'</div></div>';
 }

 function render(section,state){
  if(!section)return;
  if(!state||state.busy||!state.run){section.hidden=true;return;}
  section.hidden=false;
  const m=buildModel(state),key=JSON.stringify(m);
  if(cache.get(section)===key)return;
  cache.set(section,key);
  const q=s=>section.querySelector(s),la=m.lanes[0],lb=m.lanes[1];
  const badge=q('#compareDataBadge');badge.textContent=m.badgeText;badge.className=m.badgeCls;
  q('#compareScopeNote').textContent=m.scopeNote;
  q('#compareLaneLegend').innerHTML='<span class="legend-item"><b class="lane-tag a">A</b><span>'+esc(la.modelText)+'</span><small>'+esc(la.effort)+'</small></span><span class="legend-item"><b class="lane-tag b">B</b><span>'+esc(lb.modelText)+'</span><small>'+esc(lb.effort)+'</small></span>';
  q('#compareScoreDiff').textContent=m.scoreDiffText;
  const isV2=isV2Lanes(state.lanes?.[0],state.lanes?.[1]),ra=scoreNum(state.lanes?.[0]?.raw_score),rb=scoreNum(state.lanes?.[1]?.raw_score);
  q('#compareScoreLead').textContent=isV2?(m.scoreLead+' · 原始分 A '+plain(ra)+' / B '+plain(rb)):m.scoreLead;
  const gt=q('#compareGroupsTable'),gtCard=gt&&gt.closest('.compare-table-card');
  if(gtCard){
   const h3=gtCard.querySelector('h3'),cap=gt.querySelector('caption');
   if(h3)h3.textContent=isV2?'六项评分子项':'五类评分子项';
   if(cap)cap.textContent=(isV2?'六项':'五类')+'评分子项双方得分与差值（A−B）';
   gt.setAttribute('aria-label',(isV2?'六项':'五类')+'评分对比表，可横向滚动');
  }
  const fv=q('#compareFormalVerdict');fv.textContent=m.formalText;fv.className=m.formalCls;
  q('#compareGateSummary').innerHTML=[la,lb].map(l=>'<div class="compare-gate-item"><div class="cg-top"><b class="lane-tag '+l.side.toLowerCase()+'">'+l.side+'</b><span class="gate-tag '+l.gateCls+'">'+icon(l.gateIcon,'width:13px;height:13px')+'<span>'+esc(l.gateText)+'</span></span></div><small>'+esc(l.status)+' · '+esc(l.modelText)+'</small></div>').join('');
  q('#compareMaxGroup').textContent=m.maxLabel;
  q('#compareMaxNote').textContent=m.maxNote;
  q('#compareGroupsTable tbody').innerHTML=m.rows.map((r,i)=>'<tr'+(i===m.highlightIdx?' class="compare-row-max"':'')+'><td class="group-label-cell"><span>'+esc(r.name)+'</span>'+(i===m.highlightIdx?'<small class="max-tag">最大差值</small>':'')+'</td><td class="num-cell">'+scoreCell(r.ag,r.am)+'</td><td class="num-cell">'+scoreCell(r.bg,r.bm)+'</td><td class="diff-cell"><b>'+esc(signed(r.diff))+'</b></td><td>'+barHtml(r)+'</td></tr>').join('');
  q('#compareMetricsTable tbody').innerHTML=m.mrows.map(r=>'<tr><td class="group-label-cell">'+esc(r.label)+'</td><td class="num-cell" title="'+esc(r.aTitle)+'"><b>'+esc(r.aText)+'</b></td><td class="num-cell" title="'+esc(r.bTitle)+'"><b>'+esc(r.bText)+'</b></td><td class="diff-cell"><b>'+esc(r.diffText)+'</b></td></tr>').join('');
  q('#compareOutcomeNote').textContent=m.outcomeNote;
 }

 window.ReviewCompare=Object.freeze({buildModel,render});
})();
