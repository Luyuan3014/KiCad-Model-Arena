(function(){
 const SPRITE="<svg width=\"0\" height=\"0\" style=\"position:absolute;overflow:hidden\" aria-hidden=\"true\" focusable=\"false\"><defs>\n<symbol id=\"i-clock\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l3 2\"/></symbol>\n<symbol id=\"i-cpu\" viewBox=\"0 0 24 24\"><rect x=\"6\" y=\"6\" width=\"12\" height=\"12\" rx=\"2\"/><path d=\"M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3\"/></symbol>\n<symbol id=\"i-net\" viewBox=\"0 0 24 24\"><circle cx=\"5\" cy=\"12\" r=\"2.5\"/><circle cx=\"19\" cy=\"6\" r=\"2.5\"/><circle cx=\"19\" cy=\"18\" r=\"2.5\"/><path d=\"M7.5 12H12l4.6-4.5M12 12l4.6 4.5\"/></symbol>\n<symbol id=\"i-board\" viewBox=\"0 0 24 24\"><rect x=\"3\" y=\"4\" width=\"18\" height=\"16\" rx=\"2\"/><circle cx=\"7\" cy=\"8\" r=\"1\"/><circle cx=\"17\" cy=\"16\" r=\"1\"/><path d=\"M8 8h5l3 3h3\"/></symbol>\n<symbol id=\"i-sch\" viewBox=\"0 0 24 24\"><path d=\"M3 12h4l2-5 4 10 2-5h6\"/><circle cx=\"3\" cy=\"12\" r=\"1\"/></symbol>\n<symbol id=\"i-pcb\" viewBox=\"0 0 24 24\"><rect x=\"3\" y=\"3\" width=\"18\" height=\"18\" rx=\"2\"/><circle cx=\"8\" cy=\"8\" r=\"2\"/><circle cx=\"16\" cy=\"16\" r=\"2\"/><path d=\"M10 8h4l2 2v4\"/></symbol>\n<symbol id=\"i-focus\" viewBox=\"0 0 24 24\"><path d=\"M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5\"/><circle cx=\"12\" cy=\"12\" r=\"2.5\"/></symbol>\n<symbol id=\"i-pin\" viewBox=\"0 0 24 24\"><path d=\"M12 21s7-6.2 7-11a7 7 0 0 0-14 0c0 4.8 7 11 7 11z\"/><circle cx=\"12\" cy=\"10\" r=\"2.5\"/></symbol>\n<symbol id=\"i-file\" viewBox=\"0 0 24 24\"><path d=\"M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z\"/><path d=\"M14 3v6h6\"/></symbol>\n<symbol id=\"i-brief\" viewBox=\"0 0 24 24\"><path d=\"M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z\"/><path d=\"M14 3v6h6M8 13h8m-8 4h5\"/></symbol>\n<symbol id=\"i-shield\" viewBox=\"0 0 24 24\"><path d=\"M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z\"/></symbol>\n<symbol id=\"i-shield-ok\" viewBox=\"0 0 24 24\"><path d=\"M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z\"/><path d=\"m9 12 2 2 4-4\"/></symbol>\n<symbol id=\"i-shield-no\" viewBox=\"0 0 24 24\"><path d=\"M12 3 5 6v6c0 4.6 3 7.6 7 9 4-1.4 7-4.4 7-9V6z\"/><path d=\"m9.5 9.5 5 5m0-5-5 5\"/></symbol>\n<symbol id=\"i-play\" viewBox=\"0 0 24 24\"><path d=\"m8 5 11 7-11 7z\"/></symbol>\n<symbol id=\"i-stop\" viewBox=\"0 0 24 24\"><rect x=\"6\" y=\"6\" width=\"12\" height=\"12\" rx=\"2\"/></symbol>\n<symbol id=\"i-chevron\" viewBox=\"0 0 24 24\"><path d=\"m6 9 6 6 6-6\"/></symbol>\n<symbol id=\"i-right\" viewBox=\"0 0 24 24\"><path d=\"m9 6 6 6-6 6\"/></symbol>\n<symbol id=\"i-info\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 11v5m0-8h.01\"/></symbol>\n<symbol id=\"i-power\" viewBox=\"0 0 24 24\"><path d=\"M12 3v8m6.4-4.6a8 8 0 1 1-12.8 0\"/></symbol>\n<symbol id=\"i-sliders\" viewBox=\"0 0 24 24\"><path d=\"M4 7h16M4 17h16\"/><circle cx=\"9\" cy=\"7\" r=\"2\"/><circle cx=\"15\" cy=\"17\" r=\"2\"/></symbol>\n<symbol id=\"i-search\" viewBox=\"0 0 24 24\"><circle cx=\"11\" cy=\"11\" r=\"7\"/><path d=\"m16 16 4 4\"/></symbol>\n<symbol id=\"i-check\" viewBox=\"0 0 24 24\"><path d=\"m5 12 5 5L20 7\"/></symbol>\n<symbol id=\"i-close\" viewBox=\"0 0 24 24\"><path d=\"m6 6 12 12M18 6 6 18\"/></symbol>\n<symbol id=\"i-bolt\" viewBox=\"0 0 24 24\"><path d=\"M13 2 4 14h7l-1 8 9-12h-7z\"/></symbol>\n<symbol id=\"i-expand\" viewBox=\"0 0 24 24\"><path d=\"M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5\"/></symbol>\n<symbol id=\"i-refresh\" viewBox=\"0 0 24 24\"><path d=\"M20 7v5h-5M4 17v-5h5\"/><path d=\"M6 8a7 7 0 0 1 12-1l2 5M18 16a7 7 0 0 1-12 1l-2-5\"/></symbol>\n<symbol id=\"i-bars\" viewBox=\"0 0 24 24\"><path d=\"M4 20v-6m6 6V5m6 15v-9m4 9H2\"/></symbol>\n</defs></svg>";
 document.body.insertAdjacentHTML('afterbegin',SPRITE);
 if(window.location.hash==='#historyPanel'&&!document.getElementById('historyPanel')){
  window.__platformRedirect=true;
  window.location.replace('/leaderboard');
 }
 const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const icon=(n,st='')=>'<svg class="ico"'+(st?' style="'+st+'"':'')+' aria-hidden="true"><use href="#i-'+n+'"/></svg>';
 const minsec=t=>[Math.floor(Math.max(0,Number(t)||0)/60),Math.floor(Math.max(0,Number(t)||0))%60].map(n=>String(n).padStart(2,'0')).join(':');
 const fmtTok=n=>n===null||n===undefined?'—':n>=1e6?(n/1e6).toFixed(2)+'M':n>=1e4?(n/1e3).toFixed(1)+'k':Number(n).toLocaleString();
 const pct=x=>x===null||x===undefined?'—':(x*100).toFixed(1)+'%';
 const post=(path,body)=>fetch(path,{method:'POST',headers:{'X-Arena':'1',...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body===undefined?undefined:JSON.stringify(body)});
 const costHtml=(c,t,cur)=>c!==null&&c!==undefined?'<span title="按当前单价估算，非账单">'+esc(cur)+Number(c).toFixed(4)+'</span>':(t?'<button type="button" class="linkbtn price-open" title="尚未配置该模型的 Token 单价，点击设置">未设单价</button>':'<span class="muted">—</span>');
 window.Platform=Object.freeze({$,esc,icon,minsec,fmtTok,pct,post,costHtml,openPrice});

 const mount=document.querySelector('[data-platform-header]');
 if(mount){
  const active=mount.dataset.platformHeader||'arena',logo='<svg width="28" height="28" viewBox="0 0 32 32" stroke="#34D399" stroke-width="2" fill="none" aria-hidden="true"><rect x="2" y="2" width="28" height="28" rx="7"/><path d="M2 11h8l7 7h5M30 10h-9l-11 11v9"/><circle cx="23" cy="18" r="2" fill="#0B0F14"/><circle cx="10" cy="11" r="2" fill="#0B0F14"/></svg>';
  const header=document.createElement('header');
  header.className='site-header';
  header.innerHTML='<div class="shell-bar"><a class="brand" href="/" aria-label="KiCad AI 硬件设计评测平台">'+logo+'<b>KiCad 硬件评测</b><span class="env-tag">MODEL ARENA</span></a><nav class="platform-nav" aria-label="主导航"><a href="/" data-nav="arena">竞技场</a><a href="/leaderboard" data-nav="history">战绩 / 排行榜</a><a href="/task-library" data-nav="tasks">赛题库</a></nav><div class="shell-actions"></div></div>';
  const actions=header.querySelector('.shell-actions');
  while(mount.firstChild)actions.append(mount.firstChild);
  if(['arena','history','tasks'].includes(active))header.querySelector('[data-nav="'+active+'"]').setAttribute('aria-current','page');
  mount.replaceWith(header);
  document.body.insertAdjacentHTML('afterbegin','<a class="skip-link" href="#mainContent">跳到主要内容</a>');
 }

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
 document.addEventListener('click',e=>{
  if(e.target.closest('#priceBtn,.price-open')){e.preventDefault();openPrice();}
 });
})();
