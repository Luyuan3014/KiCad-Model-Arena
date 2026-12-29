(function(){
 const SPRITE=`<svg width="0" height="0" style="position:absolute;overflow:hidden" aria-hidden="true" focusable="false"><defs>
<symbol id="i-clock" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></symbol>
<symbol id="i-cpu" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/></symbol>
<symbol id="i-net" viewBox="0 0 24 24"><circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="M7.5 12H12l4.6-4.5M12 12l4.6 4.5"/></symbol>
<symbol id="i-board" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="7" cy="8" r="1"/><circle cx="17" cy="16" r="1"/><path d="M8 8h5l3 3h3"/></symbol>
<symbol id="i-sch" viewBox="0 0 24 24"><path d="M3 12h4l2-5 4 10 2-5h6"/><circle cx="3" cy="12" r="1"/></symbol>
<symbol id="i-pcb" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="2"/><circle cx="16" cy="16" r="2"/><path d="M10 8h4l2 2v4"/></symbol>
<symbol id="i-focus" viewBox="0 0 24 24"><path d="M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5"/><circle cx="12" cy="12" r="2.5"/></symbol>
<symbol id="i-pin" viewBox="0 0 24 24"><path d="M12 21s7-6.2 7-11a7 7 0 0 0-14 0c0 4.8 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/></symbol>
<symbol id="i-file" viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/></symbol>
<symbol id="i-brief" viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8m-8 4h5"/></symbol>
<symbol id="i-shield" viewBox="0 0 24 24"><path d="M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z"/></symbol>
<symbol id="i-shield-ok" viewBox="0 0 24 24"><path d="M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z"/><path d="m9 12 2 2 4-4"/></symbol>
<symbol id="i-shield-no" viewBox="0 0 24 24"><path d="M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z"/><path d="m9.5 9.5 5 5m0-5-5 5"/></symbol>
<symbol id="i-play" viewBox="0 0 24 24"><path d="m8 5 11 7-11 7z"/></symbol>
<symbol id="i-stop" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></symbol>
<symbol id="i-chevron" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></symbol>
<symbol id="i-right" viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></symbol>
<symbol id="i-info" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></symbol>
<symbol id="i-power" viewBox="0 0 24 24"><path d="M12 3v8m6.4-4.6a8 8 0 1 1-12.8 0"/></symbol>
<symbol id="i-sliders" viewBox="0 0 24 24"><path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="17" r="2"/></symbol>
<symbol id="i-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></symbol>
<symbol id="i-check" viewBox="0 0 24 24"><path d="m5 12 5 5L20 7"/></symbol>
<symbol id="i-close" viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></symbol>
<symbol id="i-bolt" viewBox="0 0 24 24"><path d="M13 2 4 14h7l-1 8 9-12h-7z"/></symbol>
<symbol id="i-expand" viewBox="0 0 24 24"><path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/></symbol>
<symbol id="i-refresh" viewBox="0 0 24 24"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 8a7 7 0 0 1 12-1l2 5M18 16a7 7 0 0 1-12 1l-2-5"/></symbol>
<symbol id="i-bars" viewBox="0 0 24 24"><path d="M4 20v-6m6 6V5m6 15v-9m4 9H2"/></symbol>
<symbol id="i-home" viewBox="0 0 24 24"><path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10M9 20v-6h6v6"/></symbol>
<symbol id="i-arena" viewBox="0 0 24 24"><path d="M5 4h14v4a7 7 0 0 1-14 0z"/><path d="M8 20h8m-4-5v5M4 6H2v2a3 3 0 0 0 3 3m15-5h2v2a3 3 0 0 1-3 3"/></symbol>
<symbol id="i-library" viewBox="0 0 24 24"><path d="M4 5h6v14H4zM10 5h5v14h-5z"/><path d="m15 6 4-1 3 13-4 1z"/></symbol>
<symbol id="i-trophy" viewBox="0 0 24 24"><path d="M7 4h10v4a5 5 0 0 1-10 0z"/><path d="M7 6H4v1a3 3 0 0 0 3 3m10-4h3v1a3 3 0 0 1-3 3M12 13v5m-4 2h8m-6-2h4"/></symbol>
<symbol id="i-history" viewBox="0 0 24 24"><path d="M4 5v5h5"/><path d="M5.6 10A8 8 0 1 1 7 17.7"/><path d="M12 8v5l3 2"/></symbol>
<symbol id="i-panel-left" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16m6-11-3 3 3 3"/></symbol>
<symbol id="i-activity" viewBox="0 0 24 24"><path d="M3 12h4l2.5-7 5 14 2.5-7h4"/></symbol>
<symbol id="i-menu" viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></symbol>
<symbol id="i-token" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M9 9h6M9 12h6M9 15h6M12 7v10"/></symbol>
</defs></svg>`;
 document.body.insertAdjacentHTML('afterbegin',SPRITE);
 if(window.location.hash==='#historyPanel'&&!document.getElementById('historyPanel')){
  window.__platformRedirect=true;
  window.location.replace('/history-records');
 }
 const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const icon=(n,st='')=>'<svg class="ico"'+(st?' style="'+st+'"':'')+' aria-hidden="true"><use href="#i-'+n+'"/></svg>';
 const minsec=t=>[Math.floor(Math.max(0,Number(t)||0)/60),Math.floor(Math.max(0,Number(t)||0))%60].map(n=>String(n).padStart(2,'0')).join(':');
 const fmtTok=n=>n===null||n===undefined?'—':n>=1e6?(n/1e6).toFixed(2)+'M':n>=1e4?(n/1e3).toFixed(1)+'k':Number(n).toLocaleString();
 const pct=x=>x===null||x===undefined?'—':(x*100).toFixed(1)+'%';
 const rankRate=s=>{
  const attempts=s.rank_attempts===undefined?s.rounds:s.rank_attempts;
  const raw=s.rank_success_rate!==undefined?s.rank_success_rate:(typeof attempts==='number'&&attempts>0?(Number(s.passes)||0)/attempts:null);
  return {attempts,value:typeof raw==='number'&&Number.isFinite(raw)?raw:null};
 };
 const rankRateTitle=s=>{
  const r=rankRate(s);
  return r.value===null||!(typeof r.attempts==='number'&&r.attempts>0)
   ?'排名成功率：—（应计次数为 0，暂无比例）'
   :'排名成功率：'+(r.value*100).toFixed(6)+'%（'+(s.passes??0)+'/'+r.attempts+'）';
 };
 const post=(path,body)=>fetch(path,{method:'POST',headers:{'X-Arena':'1',...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});
 const costHtml=(c,t,cur)=>c!==null&&c!==undefined?'<span title="按当前单价估算，非账单">'+esc(cur)+Number(c).toFixed(4)+'</span>':(t?'<button type="button" class="linkbtn price-open" title="尚未配置该模型的 Token 单价，点击设置">未设单价</button>':'<span class="muted">—</span>');
 const costAtStartHtml=v=>{
  const reason=(v&&v.cost_at_start_reason)?String(v.cost_at_start_reason):'';
  if(v&&v.cost_at_start!==null&&v.cost_at_start!==undefined){
   const cur=v.cost_at_start_currency||'',inc=v.cost_at_start_complete===false;
   const t=((v.pricing_snapshot&&v.pricing_snapshot.time)||'时间未记录');
   return '<span class="cost-at-start" title="'+esc('按本轮开赛时单价快照估算（'+t+'），非账单'+(reason?'；'+reason:''))+'">'+esc(cur)+Number(v.cost_at_start).toFixed(4)+'</span>'+(inc?'<small class="muted cost-inc-note">（不完整）</small>':'');
  }
  const label=!v||!v.pricing_snapshot?'无快照':(v.pricing_snapshot.rates==null?'未设单价':'—');
  const tTitle=reason||(v&&(v.usage_state==='missing'||v.usage_state==='partial')?'用量未上报或计量不完整，当时成本未知（不按 0 显示）':'当时成本未知（不按 0 显示）');
  return '<span class="cost-at-start muted cost-at-start-none" title="'+esc(tTitle)+'">'+esc(label)+'</span>';
 };

 let priceIds=[],priceLoading=false,pricePricing=null;
 function ensurePriceDialog(){
  if($('#priceModal'))return;
  document.body.insertAdjacentHTML('beforeend','<dialog id="priceModal" class="dlg price-dialog" aria-labelledby="priceModalTitle"><div class="dlg-head"><h2 id="priceModalTitle">Token 单价设置</h2><button type="button" class="icon-btn" onclick="this.closest(\'dialog\').close()" aria-label="关闭" title="关闭"><svg class="ico"><use href="#i-close"/></svg></button></div><div class="body"><p class="price-note">单位：货币 / 1M Tokens。三格全空表示未配置单价（显示「未设单价」而非 0 成本）。</p><details class="rules"><summary>缓存单价与折算口径</summary><p class="hist-note">填写时输入与输出单价必填，缓存单价留空则按输入单价计。保存后全部历史记录立即按新单价实时重算（非代理账单），不改写历史 results.json。</p></details><div class="price-currency"><label>货币符号 <input id="curInput" class="cur-input" maxlength="6" value="¥"></label><span class="muted">例如 ¥ 或 $</span></div><div class="table-wrap price-grid" style="max-height:50vh"><table class="data" id="priceTable"></table></div></div><div class="dlg-foot"><span></span><button id="priceSave" type="button" class="primary-btn">保存并重算</button></div></dialog>');
  $('#priceSave').onclick=savePrice;
 }
 async function openPrice(){
  ensurePriceDialog();
  if($('#priceModal').open||priceLoading)return;
  priceLoading=true;
  try{
   const [pr,sr]=await Promise.all([fetch('/pricing',{cache:'no-store'}),fetch('/state',{cache:'no-store'})]);
   if(!pr.ok||!sr.ok)throw Error('HTTP');
   pricePricing=await pr.json();const st=await sr.json(),models=st.models||{};
   $('#curInput').value=pricePricing.currency||'¥';
   priceIds=[...new Set([...Object.keys(models),...Object.keys(pricePricing.models||{})])];
   $('#priceTable').innerHTML='<thead><tr><th>模型</th><th>输入单价</th><th>缓存单价（可空）</th><th>输出单价</th></tr></thead><tbody>'+priceIds.map((id,i)=>{
    const nm=models[id]?.name||id;
    return '<tr><td class="wrap" style="min-width:200px"><b>'+esc(nm)+'</b><br><code style="font-size:11px">'+esc(id)+'</code></td><td><input data-k="input" type="number" min="0" step="any" placeholder="如 2" aria-label="'+esc(nm)+' 输入单价"></td><td><input data-k="cached" type="number" min="0" step="any" placeholder="默认=输入" aria-label="'+esc(nm)+' 缓存单价"></td><td><input data-k="output" type="number" min="0" step="any" placeholder="如 8" aria-label="'+esc(nm)+' 输出单价"></td></tr>';
   }).join('')+'</tbody>';
   $('#priceTable').querySelectorAll('tbody tr').forEach((tr,i)=>{
    const r=(pricePricing.models||{})[priceIds[i]]||{};
    tr.querySelectorAll('input').forEach(inp=>{inp.value=r[inp.dataset.k]===undefined?'':r[inp.dataset.k];});
   });
   $('#priceModal').showModal();
  }catch{alert('单价或模型目录加载失败，请检查本地服务。');}finally{priceLoading=false;}
 }
 async function savePrice(){
  const cur=$('#curInput').value.trim()||'¥',models={};
  const trs=[...$('#priceTable').querySelectorAll('tbody tr')];
  for(let i=0;i<trs.length;i++){
   const vals={};
   trs[i].querySelectorAll('input').forEach(inp=>vals[inp.dataset.k]=inp.value.trim());
   if(!vals.input&&!vals.cached&&!vals.output)continue;
   const num=v=>v!==''&&Number.isFinite(Number(v))&&Number(v)>=0;
   if(!num(vals.input)||!num(vals.output)){alert('请为「'+priceIds[i]+'」完整填写不小于 0 的输入与输出单价，或三格全部留空。');return;}
   const r={input:Number(vals.input),output:Number(vals.output)};
   if(vals.cached!==''){if(!num(vals.cached)){alert('缓存单价须为不小于 0 的数字，或留空。');return;}r.cached=Number(vals.cached);}
   models[priceIds[i]]=r;
  }
  const body={currency:cur,models};
  if(pricePricing?.default)body.default=pricePricing.default;
  const btn=$('#priceSave');btn.disabled=true;
  try{
   const r=await post('/pricing',body);
   if(!r.ok){alert(await r.text());return;}
   $('#priceModal').close();
   window.dispatchEvent(new CustomEvent('platform:pricing-saved'));
  }catch{alert('保存单价失败，请确认本地服务正在运行。');}finally{btn.disabled=false;}
 }

 const bodyPage=(document.body.dataset.page||'').toLowerCase();
 const snapshotPage=['round','round-error','files'].includes(bodyPage);
 const routeNav=()=>{
  const p=location.pathname.replace(/\/+$/,'')||'/';
  if(p==='/')return 'home';
  if(p==='/arena')return 'arena';
  if(p==='/task-library')return 'tasks';
  if(p==='/leaderboard')return 'leaderboard';
  if(p==='/history-records'||p.startsWith('/rounds/')||p.startsWith('/files/'))return 'history';
  return 'home';
 };
 const titles={home:'数据概览',arena:'竞技场',tasks:'赛题库',leaderboard:'排行榜',history:'历史战绩','round-error':'历史复盘'};
 let activeNav=routeNav();
 let shellState=null,shellStateOk=null,shellStateError='',shellStatePromise=null;
 let shellBusy=document.body.dataset.shellBusy==='1';
 let serviceClosed=false,stateTimer=null;
 let statusLoading=false;

 function updateLink(ok,text,pending=false){
  const link=$('#link');if(!link)return;
  link.textContent=text||(ok?'本机已连接':'服务未连接');
  link.classList.toggle('is-online',!!ok&&!pending);
  link.classList.toggle('is-offline',!ok&&!pending);
  link.classList.toggle('is-pending',!!pending);
  link.dataset.online=String(!!ok);
  const dot=$('#sidebarStatusDot');
  if(dot){dot.classList.toggle('is-online',!!ok&&!pending);dot.classList.toggle('is-offline',!ok&&!pending);}
 }
 function updateArenaIndicator(){
  const link=$('.platform-nav a[data-nav="arena"]');if(!link)return;
  const badge=$('#arenaLiveBadge');
  if(badge)badge.hidden=!shellBusy;
  link.classList.toggle('is-live',shellBusy);
  link.title=shellBusy?'竞技场 · 比赛进行中':'竞技场';
  link.setAttribute('aria-label',shellBusy?'竞技场，比赛进行中':'竞技场');
 }
 function syncState(state,ok=true,error=''){
  if(serviceClosed)return {ok:false,state:null,error:'服务已关闭'};
  shellStateOk=!!ok;shellStateError=ok?'':String(error||'');
  if(ok)shellState=state||null;
  shellBusy=!!ok&&!!state?.busy;
  if(snapshotPage&&ok===true&&!state)shellBusy=document.body.dataset.shellBusy==='1';
  updateLink(!!ok,ok?(shellBusy?'本机已连接 · 比赛中':'本机已连接'):'服务未连接');
  updateArenaIndicator();
  const closeBtn=$('#close');if(closeBtn)closeBtn.disabled=!!shellBusy||serviceClosed;
  const detail={ok:!!ok,state:ok?(state||null):shellState,error:shellStateError};
  window.dispatchEvent(new CustomEvent('platform:state',{detail}));
  return detail;
 }
 async function refreshState(){
  if(serviceClosed)return {ok:false,state:null,error:'服务已关闭'};
  if(shellStatePromise)return shellStatePromise;
  shellStatePromise=(async()=>{
   try{
    const r=await fetch('/state',{cache:'no-store'});
    if(!r.ok)throw Error('HTTP '+r.status);
    const st=await r.json();
    return syncState(st,true,'');
   }catch(e){return syncState(null,false,e?.message||'网络异常');}
   finally{shellStatePromise=null;}
  })();
  return shellStatePromise;
 }

 const mount=document.querySelector('[data-platform-header]');
 if(mount){
  activeNav=routeNav();
  if(!['home','arena','tasks','leaderboard','history'].includes(activeNav))activeNav=mount.dataset.platformHeader||'home';
  if(activeNav==='records')activeNav='history';
  let pageTitle=titles[activeNav]||titles[bodyPage]||'KiCad 硬件评测';
  if(bodyPage==='files')pageTitle='本轮文件';
  else if(bodyPage==='round'||bodyPage==='round-error')pageTitle='历史复盘';
  const logo='<svg class="brand-mark" width="30" height="30" viewBox="0 0 32 32" fill="none" aria-hidden="true"><rect x="2" y="2" width="28" height="28" rx="8" stroke="currentColor" stroke-width="2"/><path d="M2 11h8l7 7h5M30 10h-9l-11 11v9" stroke="currentColor" stroke-width="1.8"/><circle cx="23" cy="18" r="2" fill="#0B0F14" stroke="currentColor" stroke-width="1.5"/><circle cx="10" cy="11" r="2" fill="#0B0F14" stroke="currentColor" stroke-width="1.5"/></svg>';
  const navItems=[
   ['home','/','首页','home'],
   ['arena','/arena','竞技场','arena'],
   ['tasks','/task-library','赛题库','library'],
   ['leaderboard','/leaderboard','排行榜','trophy'],
   ['history','/history-records','历史战绩','history']
  ];
  const navHtml=navItems.map(([id,href,label,ic])=>{
   const current=activeNav===id?' aria-current="page"':'';
   const live=id==='arena'?'<span class="nav-live" id="arenaLiveBadge" hidden><i aria-hidden="true"></i><span class="nav-live-text">进行中</span></span>':'';
   return '<a class="nav-item" href="'+href+'" data-nav="'+id+'" aria-label="'+label+'" title="'+label+'"'+current+'><span class="nav-ico">'+icon(ic)+'</span><span class="nav-label">'+label+'</span>'+live+'</a>';
  }).join('');
  const sidebarHtml='<aside class="platform-sidebar" id="platformSidebar" aria-label="主导航"><div class="sidebar-head"><a class="brand" href="/" aria-label="KiCad 硬件评测 · 数据概览" title="KiCad 硬件评测">'+logo+'<span class="brand-copy"><b>KiCad 硬件评测</b><small>MODEL ARENA</small></span></a></div><nav class="platform-nav" aria-label="平台导航">'+navHtml+'</nav><div class="sidebar-foot"><button type="button" class="side-item price-open" id="sidebarPriceBtn" title="单价设置" aria-label="单价设置">'+icon('sliders')+'<span class="side-label">单价设置</span></button><button type="button" class="side-item" id="platformStatusBtn" title="系统状态" aria-label="系统状态">'+icon('activity')+'<span class="side-label">系统状态</span><span class="side-dot" id="sidebarStatusDot" aria-hidden="true"></span></button><button type="button" class="side-item sidebar-toggle" id="sidebarToggle" title="收起侧边栏" aria-label="收起侧边栏" aria-expanded="true" aria-controls="platformSidebar">'+icon('panel-left')+'<span class="side-label">收起侧边栏</span></button></div></aside><div class="sidebar-scrim" id="sidebarScrim" hidden></div>';
  const header=document.createElement('header');header.className='site-header';
  header.innerHTML='<div class="shell-bar"><button id="sidebarMenuBtn" class="icon-btn sidebar-menu-btn" type="button" aria-label="打开导航" aria-controls="platformSidebar" aria-expanded="false">'+icon('menu')+'</button><span class="page-top-title" id="pageTopTitle">'+esc(pageTitle)+'</span><div class="shell-actions"></div></div>';
  const actions=header.querySelector('.shell-actions');
  while(mount.firstChild)actions.append(mount.firstChild);
  if(!actions.querySelector('#link'))actions.insertAdjacentHTML('afterbegin','<span id="link" role="status">连接中…</span>');
  mount.insertAdjacentHTML('beforebegin',sidebarHtml);
  mount.replaceWith(header);
  if(!actions.querySelector('#priceBtn'))actions.insertAdjacentHTML('beforeend','<button id="priceBtn" class="icon-btn" type="button" title="Token 单价设置" aria-label="Token 单价设置">'+icon('sliders')+'</button>');
  if(!actions.querySelector('#close'))actions.insertAdjacentHTML('beforeend','<button id="close" class="icon-btn danger-hover" type="button" title="关闭服务" aria-label="关闭服务">'+icon('power')+'</button>');
  const closeBtn=$('#close');
  async function closeService(){
   if(!closeBtn||closeBtn.disabled||serviceClosed)return;
   closeBtn.disabled=true;
   try{
    const r=await post('/close');
    if(!r.ok)throw Error((await r.text())||('HTTP '+r.status));
    serviceClosed=true;
    if(stateTimer){clearInterval(stateTimer);stateTimer=null;}
    updateLink(false,'服务已关闭');
    closeBtn.title='服务已关闭';closeBtn.setAttribute('aria-label','服务已关闭');
    window.dispatchEvent(new CustomEvent('platform:closed'));
   }catch(e){
    closeBtn.disabled=!!shellBusy;
    alert('关闭服务失败：'+(e?.message||'网络异常'));
   }
  }
  closeBtn.addEventListener('click',closeService);
  document.body.insertAdjacentHTML('afterbegin','<a class="skip-link" href="#mainContent">跳到主要内容</a>');
  document.body.classList.add('platform-ready');

  const sidebar=$('#platformSidebar'),toggle=$('#sidebarToggle'),menuBtn=$('#sidebarMenuBtn'),scrim=$('#sidebarScrim');
  const isArena=activeNav==='arena';
  const prefKey='kicad-model-arena.sidebar.collapsed';
  const legacyKeys=['kicad-model-arena.sidebar.'+(isArena?'arena':'main'),'kicad-model-arena.sidebar.'+(isArena?'main':'arena')];
  let collapsed=isArena;
  try{
   let saved=localStorage.getItem(prefKey);
   if(saved!=='1'&&saved!=='0'){
    for(const key of legacyKeys){const value=localStorage.getItem(key);if(value==='1'||value==='0'){saved=value;break;}}
   }
   if(saved==='1'||saved==='0')collapsed=saved==='1';
  }catch{}
  const persistSidebar=()=>{try{localStorage.setItem(prefKey,collapsed?'1':'0');}catch{}};
  function applyCollapsed(){
   document.body.classList.toggle('sidebar-collapsed',collapsed);
   toggle.setAttribute('aria-expanded',String(!collapsed));
   toggle.title=collapsed?'展开侧边栏':'收起侧边栏';
   toggle.setAttribute('aria-label',toggle.title);
   toggle.innerHTML=icon('panel-left')+'<span class="side-label">'+(collapsed?'展开侧边栏':'收起侧边栏')+'</span>';
  }
  applyCollapsed();
  toggle.onclick=()=>{collapsed=!collapsed;persistSidebar();applyCollapsed();};

  let mobileOpen=false,lastMobileFocus=null;
  const isMobile=()=>window.matchMedia('(max-width:860px)').matches;
  window.addEventListener('pagehide',()=>{if(!isMobile())persistSidebar();});
  window.addEventListener('pageshow',e=>{
   if(!e.persisted)return;
   try{const saved=localStorage.getItem(prefKey);if(saved==='1'||saved==='0'){collapsed=saved==='1';applyCollapsed();}}catch{}
  });
  window.addEventListener('storage',e=>{
   if(e.key!==prefKey||(e.newValue!=='1'&&e.newValue!=='0'))return;
   collapsed=e.newValue==='1';applyCollapsed();
  });
  const focusables=root=>[...root.querySelectorAll('a[href],button:not([disabled]),[tabindex]:not([tabindex="-1"])')].filter(el=>el.offsetParent!==null);
  function syncSidebarA11y(){
   const hidden=isMobile()&&!mobileOpen;
   if(hidden){sidebar.setAttribute('inert','');sidebar.setAttribute('aria-hidden','true');}
   else{sidebar.removeAttribute('inert');sidebar.removeAttribute('aria-hidden');}
  }
  function setDrawer(open,restore=true){
   if(open&&!isMobile())return;
   mobileOpen=open;document.body.classList.toggle('sidebar-open',open);
   scrim.hidden=!open;menuBtn.setAttribute('aria-expanded',String(open));
   sidebar.classList.toggle('drawer-open',open);
   syncSidebarA11y();
   if(open){
    lastMobileFocus=document.activeElement;
    const first=sidebar.querySelector('.nav-item[aria-current="page"]')||sidebar.querySelector('a.nav-item');
    if(first)first.focus();
   }else if(restore&&lastMobileFocus&&lastMobileFocus.isConnected){lastMobileFocus.focus();}
  }
  syncSidebarA11y();
  menuBtn.onclick=()=>setDrawer(!mobileOpen);
  scrim.onclick=()=>setDrawer(false);
  sidebar.addEventListener('click',e=>{if(isMobile()&&e.target.closest('a.nav-item'))setDrawer(false,false);});
  document.addEventListener('keydown',e=>{
   if(!mobileOpen)return;
   if(e.key==='Escape'){e.preventDefault();setDrawer(false);return;}
   if(e.key==='Tab'){
    const f=focusables(sidebar);if(!f.length)return;
    const first=f[0],last=f[f.length-1];
    if(e.shiftKey&&(document.activeElement===first||!sidebar.contains(document.activeElement))){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&(document.activeElement===last||!sidebar.contains(document.activeElement))){e.preventDefault();first.focus();}
   }
  });
  window.addEventListener('resize',()=>{if(!isMobile()&&mobileOpen)setDrawer(false,false);syncSidebarA11y();});

  function ensureStatusDialog(){
   if($('#statusModal'))return;
   document.body.insertAdjacentHTML('beforeend','<dialog id="statusModal" class="dlg status-dialog" aria-labelledby="statusModalTitle"><div class="dlg-head"><div><h2 id="statusModalTitle">系统状态</h2><p class="dlg-sub">本机连接、运行依赖与模型目录</p></div><button type="button" class="icon-btn" id="statusClose" aria-label="关闭系统状态" title="关闭">'+icon('close')+'</button></div><div class="body" id="statusBody"><p class="hist-note" id="statusLoading">正在读取系统状态…</p><section class="status-section" id="statusConnectionSection" hidden><h3>本机连接</h3><p id="statusConnection"></p></section><section class="status-section" id="statusDepsSection" hidden><h3>运行依赖</h3><div class="status-list" id="statusDeps"></div></section><section class="status-section" id="statusModelsSection" hidden><h3>可用模型</h3><p class="hist-note" id="statusModelSummary"></p><div class="status-list" id="statusModels"></div></section></div></dialog>');
   $('#statusClose').onclick=()=>$('#statusModal').close();
   $('#statusModal').addEventListener('click',e=>{
    if(e.target!==$('#statusModal'))return;
    const r=e.target.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)$('#statusModal').close();
   });
   $('#statusModal').addEventListener('close',()=>{const b=$('#platformStatusBtn');if(b&&!mobileOpen)b.focus();});
  }
  function renderStatus(ok,st,err){
   $('#statusLoading').hidden=true;
   $('#statusConnectionSection').hidden=false;
   const conn=$('#statusConnection');
   conn.textContent=ok?'本机服务已连接'+(st?.busy?' · 比赛进行中':st?.run?' · 最近轮次 '+st.run:' · 当前空闲'):'本机服务未连接：'+(err||'请求失败');
   conn.className=ok?'status-ok':'status-bad';
   $('#statusDepsSection').hidden=false;$('#statusModelsSection').hidden=!ok;
   if(!ok){$('#statusDeps').innerHTML='<p class="hist-note">连接服务后可查看依赖状态。</p>';return;}
   const deps=Object.entries(st?.dependencies||{});
   $('#statusDeps').innerHTML=deps.length?deps.map(([id,d])=>'<div class="status-row"><div><b>'+esc(d?.label||id)+'</b><small>'+esc(d?.detail||'')+'</small></div><span class="pill '+(d?.available?'ok':'no')+'">'+(d?.available?'可用':'未检测')+'</span></div>').join(''):'<p class="hist-note">未返回依赖信息。</p>';
   const models=Object.entries(st?.models||{});
   $('#statusModelSummary').textContent='共 '+models.length+' 个可选模型；A/B 可在竞技场分别选择模型与思考档位。';
   $('#statusModels').innerHTML=models.length?models.map(([id,m])=>'<div class="status-row"><div><b>'+esc(m?.name||id)+'</b><small><code>'+esc(id)+'</code> · 档位 '+esc((m?.efforts||[]).join(' / ')||'—')+'</small></div><span class="pill mut">默认 '+esc(m?.default||'—')+'</span></div>').join(''):'<p class="hist-note">未返回模型目录。</p>';
  }
  async function openStatus(){
   ensureStatusDialog();const dlg=$('#statusModal');if(dlg.open||statusLoading)return;
   statusLoading=true;$('#statusLoading').hidden=false;$('#statusConnectionSection').hidden=true;$('#statusDepsSection').hidden=true;$('#statusModelsSection').hidden=true;
   dlg.showModal();
   try{
    const r=await fetch('/state',{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);
    const st=await r.json();renderStatus(true,st,'');
    if(!snapshotPage)syncState(st,true,'');
   }catch(e){renderStatus(false,null,e?.message||'网络异常');if(!snapshotPage)syncState(null,false,e?.message||'网络异常');}
   finally{statusLoading=false;}
  }
  $('#platformStatusBtn').onclick=openStatus;

  updateArenaIndicator();
  if(snapshotPage){updateLink(true,'本机已连接');}
  else if(activeNav==='arena'||activeNav==='tasks'){updateLink(true,'本机已连接');}
  else{
   updateLink(false,'连接中…',true);
   refreshState();
   stateTimer=setInterval(()=>{if(!document.hidden)refreshState();},2000);
   window.addEventListener('pagehide',()=>{if(stateTimer){clearInterval(stateTimer);stateTimer=null;}});
  }
 }

 window.Platform=Object.freeze({$,esc,icon,minsec,fmtTok,pct,rankRate,rankRateTitle,post,costHtml,costAtStartHtml,openPrice,openStatus:()=>{const b=$('#platformStatusBtn');if(b)b.click();},refreshState,syncState,getState:()=>shellState});
 document.addEventListener('click',e=>{if(e.target.closest('#priceBtn,.price-open')){e.preventDefault();openPrice();}});
})();
