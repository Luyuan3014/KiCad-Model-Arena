(function(){
 const DRC_CATS=[['all','全部'],['error','错误'],['warning','警告'],['unconnected','未连接'],['parity','图板差异']];
 const DRC_CAT_LABEL={error:'错误',warning:'警告',unconnected:'未连接',parity:'图板差异'};
 const num=v=>typeof v==='number'&&Number.isFinite(v)?v:null;
 const nonNeg=v=>{const n=num(v);return n!==null&&n>=0?n:null;};
 const fmtCoord=v=>num(v)===null?'—':String(v);
 const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
 const drcTypeKey=it=>typeof it?.type==='string'&&it.type?'t:'+it.type:'e:';
 const backendLocateReason=it=>({
  missing_pos:'缺少问题自身坐标，无法定位。',
  missing_units:'DRC 报告未提供坐标单位，无法定位。',
  unknown_units:'DRC 报告坐标单位无法识别，无法定位。',
 }[it?.locate_reason]||'缺少可核验坐标，无法定位。');
 const BIND_REASONS={
  missing_binding:'缺少预览、板文件与报告的绑定记录',
  binding_invalid:'绑定记录无法解析',
  binding_mismatch:'绑定记录与当前轮次/席位不一致',
  binding_failed:'绑定校验未通过',
  board_missing:'板文件缺失',
  board_changed:'板文件已变化，与报告版本不一致',
  board_changed_before_audit:'预览后板文件已变化，与报告版本不一致',
  board_changed_during_audit:'复核期间板文件发生变化，报告与预览版本不一致',
  preview_failed:'最终预览导出失败，无法核验预览版本',
  preview_missing:'缺少最终预览导出记录',
  preview_invalid:'预览图或坐标变换未通过校验',
  preview_changed:'预览版本已变化，与绑定记录不一致',
  preview_version:'预览版本不受支持',
  report_missing:'DRC 报告缺失',
  report_changed:'DRC 报告已变化，与绑定记录不一致',
  audit_failed:'独立复核未完成，未建立定位绑定',
 };
 const bindingReason=code=>BIND_REASONS[code]||'预览、板文件与报告的绑定校验未通过';

 function validPreviewMeta(meta,kind){
  if(!meta||typeof meta!=='object')return null;
  if(meta.v!==2||(kind&&meta.kind!==kind))return null;
  const w=num(meta.w),h=num(meta.h),k=num(meta.k),ox=num(meta.ox),oy=num(meta.oy);
  const token=typeof meta.png_sha256==='string'&&/^[0-9a-f]{64}$/.test(meta.png_sha256)?meta.png_sha256:null;
  if(!(w>0&&h>0&&k>0&&ox!==null&&oy!==null&&token))return null;
  const f=Array.isArray(meta.focus)&&meta.focus.length===4?meta.focus.map(num):null;
  if(!f||f.some(v=>v===null)||!(f[2]>0&&f[3]>0)||f[0]<0||f[1]<0||f[0]+f[2]>w+0.5||f[1]+f[3]>h+0.5)return null;
  const layers=Array.isArray(meta.layers)?meta.layers.filter(x=>typeof x==='string').slice(0,20):[];
  return {v:meta.v,kind:meta.kind,w,h,k,ox,oy,focus:f,png_sha256:token,layers};
 }

 function locateBlockReason(item,reportData,cap){
  if(!item||item.locatable!==true)return backendLocateReason(item);
  if(!cap||cap.available!==true)return '仅查看坐标：缺少 PCB 预览图';
  if(!cap.meta)return '仅查看坐标：缺少坐标变换或有效绑定（.view.json 缺失、版本不受支持或未通过校验）';
  if(!reportData||!reportData.binding||reportData.binding.ok!==true)
   return '仅查看坐标：'+bindingReason(reportData?.binding?.reason)+'，已禁用定位。';
  const token=typeof reportData.preview_token==='string'?reportData.preview_token:'';
  if(!token||token!==cap.meta.png_sha256)return '仅查看坐标：预览与报告版本不一致，已禁用定位。';
  return '';
 }

 function blankSide(){return {status:'idle',data:null,error:'',http:null,reqSeq:0,key:'',sig:undefined,category:'all',type:'',promise:null};}

 function create(options){
  const opts=options||{},doc=opts.document||document,byId=id=>doc.getElementById(id),panel=byId('roundDrcPanel');
  if(!panel)throw new Error('缺少 DRC 面板容器');
  const nav=byId('drcStepNav')||doc.createElement('div');
  if(!nav.id){
   nav.id='drcStepNav';nav.className='drc-step-nav';nav.setAttribute('role','group');nav.setAttribute('aria-label','逐处定位导航');nav.hidden=true;
   nav.innerHTML='<button type="button" data-drc-step="-1">上一处</button><button type="button" data-drc-step="1">下一处</button><span class="drc-step-count" aria-live="polite"></span><button type="button" data-drc-reset>复位视图</button><button type="button" data-drc-return>返回问题</button>';
   byId('drcLocateStatus').insertAdjacentElement('afterend',nav);
  }
  const state={open:false,activeSide:null,returnFocus:null,locateSeq:0,activeLocate:null,activeItemId:null,pendingLocate:false,lastRun:undefined,renderKey:'',
   sides:{A:blankSide(),B:blankSide()}};
  const run=()=>String((opts.run?opts.run():'')||'');
  const laneFor=side=>{const ls=opts.lanes?opts.lanes():[];return (Array.isArray(ls)?ls:[])['AB'.indexOf(side)]||{};};
  const labelFor=side=>opts.modelName?opts.modelName(side):(laneFor(side).model||side);
  const sigOf=side=>{try{return opts.reportSignature?(opts.reportSignature(side)??null):null;}catch(_){return null;}};
  const availOf=side=>{try{return opts.reportAvailable?opts.reportAvailable(side):undefined;}catch(_){return undefined;}};
  const keyOf=side=>run()+'|'+side+'|'+(sigOf(side)||'');
 const missingAsNone=()=>opts.missingMode==='missing';
 const setMissing=(st,msg)=>{st.status=missingAsNone()?'missing':'error';st.http=404;st.data=null;st.error=msg||'尚无复核报告';};
  const setStatus=(text,cls='')=>{const box=byId('drcLocateStatus');if(!box)return;box.hidden=!text;box.className='drc-locate-status'+(cls?' '+cls:'');box.textContent=text||'';};
  const setTriggerExpanded=v=>doc.querySelectorAll('button.round-drc-btn').forEach(b=>b.setAttribute('aria-expanded',String(v)));
  const notify=side=>{if(opts.onUpdate)opts.onUpdate(side);};
  const filteredItems=side=>{
   const st=state.sides[side];if(!st||st.status!=='ok'||!st.data)return [];
   const all=Array.isArray(st.data.items)?st.data.items:[];
   return all.filter(it=>(st.category==='all'||it.category===st.category)&&(!st.type||drcTypeKey(it)===st.type));
  };

  function ensure(side,force=false){
   if(side!=='A'&&side!=='B')return Promise.resolve(null);
   const st=state.sides[side],r=run(),key=keyOf(side),sig=sigOf(side);
   if(!r){
    setMissing(st,'尚未产生本轮，无法读取 DRC 报告');st.key=key;st.sig=sig;
    if(state.open)renderPanel();notify(side);return Promise.resolve(st);
   }
   if(availOf(side)===false){
    if(st.key===key&&(st.status==='missing'||st.status==='error')&&st.http===404)return Promise.resolve(st);
    st.reqSeq++;setMissing(st,'尚无复核报告');st.key=key;st.sig=sig;st.promise=null;
    if(state.open)renderPanel();notify(side);return Promise.resolve(st);
   }
   if(!force){
    if(st.status==='loading'&&st.key===key)return st.promise||Promise.resolve(st);
    if(st.key===key&&(st.status==='ok'||st.status==='error'||st.status==='missing'))return Promise.resolve(st);
   }
   const seq=++st.reqSeq;st.status='loading';st.error='';st.http=null;st.data=null;st.key=key;st.sig=sig;
   st.promise=(async()=>{
    try{
     const resp=await fetch('/rounds/'+encodeURIComponent(r)+'/'+side+'/drc',{cache:'no-store'});
     let payload=null;try{payload=await resp.json();}catch(_){}
     if(seq!==st.reqSeq||run()!==r||st.key!==key)return st;
     if(!resp.ok){
      st.http=resp.status;st.data=null;
      if(resp.status===404){st.status=missingAsNone()?'missing':'error';st.error=payload&&typeof payload.error==='string'?payload.error:'报告不存在';}
      else{st.status='error';st.error=payload&&typeof payload.error==='string'&&payload.error?payload.error:('HTTP '+resp.status);}
     }else if(!payload||typeof payload!=='object'||payload.run!==r||payload.side!==side||!payload.counts||!Array.isArray(payload.items)){
      st.status='error';st.error='响应格式错误';st.data=null;st.http=200;
     }else{
      if(!payload.binding||typeof payload.binding!=='object')payload=Object.assign({},payload,{binding:{ok:false,reason:'missing_binding'}});
      st.status='ok';st.data=payload;st.error='';st.http=200;st.category='all';st.type='';
     }
    }catch(_){
     if(seq!==st.reqSeq||run()!==r||st.key!==key)return st;
     st.status='error';st.error='网络异常';st.data=null;st.http=null;
    }finally{
     if(seq===st.reqSeq&&st.key===key){
      st.promise=null;if(state.open)renderPanel();notify(side);
     }
    }
    return st;
   })();
   if(state.open)renderPanel();notify(side);return st.promise;
  }

  function sideSummary(side){
   const st=state.sides[side],s=laneFor(side),recorded=nonNeg(s.drc);
   if(!run())return '尚未开赛，无本轮报告';
   if(availOf(side)===false&&st.status!=='ok')return '尚无复核报告';
   if(st.status==='loading')return '正在读取 DRC 报告…';
   if(st.status==='missing')return '尚无复核报告';
   if(st.status==='error')return '报告不可用';
   if(st.status==='ok'){
    const c=st.data.counts;if(st.data.zero_issues)return '报告有效：真正零问题（0 条）';
    return '共 '+c.total+' 条（错误 '+c.error+' · 警告 '+c.warning+' · 未连接 '+c.unconnected+' · 图板差异 '+c.parity+'）';
   }
   return '结果记录 DRC '+(recorded===null?'—':recorded)+' · 点击加载报告';
  }

  function renderDrcItem(side,it,reportData){
   const card=el('article','drc-item');card.dataset.itemId=String(it.id||'');card.dataset.category=String(it.category||'');
   if(state.activeItemId!==null&&String(it.id)===String(state.activeItemId)){card.dataset.active='true';card.classList.add('is-active');}
   const head=el('div','drc-item-head');
   head.append(el('span','drc-badge '+String(it.category||''),DRC_CAT_LABEL[it.category]||'问题'));
   head.append(el('strong','drc-item-type',it.type||'未指定类型'));
   head.append(el('span','drc-item-index',(it.source||'')+'['+(Number.isInteger(it.index)?it.index:0)+']'));
   const btn=el('button','drc-locate-btn','定位到 PCB');btn.type='button';
   const cap=opts.previewCapability(side),block=locateBlockReason(it,reportData,cap);
   const locText=block||('可定位（'+fmtCoord(it.pos_mm?.x)+', '+fmtCoord(it.pos_mm?.y)+' mm）');
   if(!block){btn.title='在 '+side+' 组 PCB 上高亮并居中';btn.addEventListener('click',()=>{requestLocate(side,it);});}
   else{btn.disabled=true;btn.title=locText;}
   head.append(btn);card.append(head);
   card.append(el('p','drc-item-desc',it.description||'（无原始说明）'));
   const meta=el('div','drc-item-meta'),unit=typeof reportData.coordinate_units==='string'?reportData.coordinate_units:'';
   const layer=el('span');layer.append(document.createTextNode('图层：'));layer.append(el('b','',it.layer||'—'));
   const pos=el('span');pos.append(document.createTextNode('坐标：'));pos.append(el('b','',it.pos?fmtCoord(it.pos.x)+', '+fmtCoord(it.pos.y)+(unit?' '+unit:''):'缺少'));
   const loc=el('span');loc.append(document.createTextNode('定位：'));loc.append(el('b','',locText));
   meta.append(layer,pos,loc);card.append(meta);
   const details=el('details','drc-evidence');details.append(el('summary','','展开原始证据'));
   const body=el('div','drc-evidence-body');
   body.append(el('div','drc-evidence-meta','原数组 '+it.source+'['+it.index+'] · 类别 '+(DRC_CAT_LABEL[it.category]||it.category||'—')+' · 严重度 '+(it.severity||'未提供')));
   const evList=el('div','drc-evidence-items');
   if(Array.isArray(it.items)&&it.items.length){
    it.items.forEach(ev=>{
     const row=el('div','drc-evidence-item');
     row.append(el('code','','items['+ev.index+']'));
     row.append(el('span','',ev.description||'（无说明）'));
     row.append(el('span','',ev.pos?'pos '+fmtCoord(ev.pos.x)+', '+fmtCoord(ev.pos.y):'无 pos'));
     row.append(el('code','',ev.uuid||'无 UUID'));evList.append(row);
    });
   }else evList.append(el('span','muted','无关联对象证据'));
   body.append(evList);
   const raw=el('pre','drc-raw');raw.textContent=JSON.stringify(it.raw??{},null,2);body.append(raw);details.append(body);card.append(details);
   return card;
  }

  function renderStepNav(st){
   const list=st&&st.status==='ok'?filteredItems(state.activeSide):[];
   nav.hidden=!st||st.status!=='ok'||!list.length||!run();
   if(nav.hidden)return;
   const idx=list.findIndex(it=>String(it.id)===String(state.activeItemId));
   nav.querySelector('.drc-step-count').textContent=idx>=0?('第 '+(idx+1)+' / '+list.length+' 处'):('共 '+list.length+' 处，可逐处定位');
   const canReturn=!!(state.activeLocate&&state.activeLocate.side===state.activeSide);
   nav.querySelector('[data-drc-reset]').disabled=!canReturn;
   nav.querySelector('[data-drc-return]').disabled=!canReturn;
  }

  function panelSignature(){
   const side=state.activeSide,st=side?state.sides[side]:null,cap=side?opts.previewCapability(side):null;
   return JSON.stringify([state.open,side,state.activeItemId,state.activeLocate?[state.activeLocate.side,state.activeLocate.itemId]:null,
    cap?[cap.available,cap.meta?.png_sha256||null]:null,
    st?[st.status,st.key,st.error,st.http,st.category,st.type,st.data?.preview_token||'',st.data?.binding?.ok===true]:null,
    ['A','B'].map(s=>{const x=state.sides[s];return [x.status,x.key,x.data?.counts?.total??null];})]);
  }

  function renderPanel(){
   if(!state.open){state.renderKey='';return;}
   const signature=panelSignature();if(signature===state.renderKey)return;state.renderKey=signature;
   const sideCards=byId('drcSideCards');sideCards.replaceChildren();
   ['A','B'].forEach(side=>{
    const st=state.sides[side],card=el('button','drc-side-card');card.type='button';card.dataset.side=side;
    card.setAttribute('aria-pressed',String(state.activeSide===side));
    const head=el('div','drc-side-head');head.append(el('span','lane-tag '+side.toLowerCase(),side));head.append(el('strong','',labelFor(side)));
    card.append(head);card.append(el('span','drc-side-summary',sideSummary(side)));
    card.addEventListener('click',()=>{
     const changed=state.activeSide!==side;state.activeSide=side;
     if(changed)clearLocate('','');else renderPanel();
     ensure(side);
    });
    sideCards.append(card);
   });
   const table=byId('drcCompareTable');table.replaceChildren();
   const thead=document.createElement('thead'),hr=document.createElement('tr');
   ['指标','A 组','B 组'].forEach(t=>hr.append(el('th','',t)));thead.append(hr);table.append(thead);
   const tbody=document.createElement('tbody');
   [...DRC_CATS.filter(x=>x[0]!=='all'),['total','合计']].forEach(([cat,label])=>{
    const tr=document.createElement('tr');tr.dataset.cat=cat;tr.append(el('td','',label));
    ['A','B'].forEach(side=>{
     const st=state.sides[side];let txt='未加载';
     if(st.status==='loading')txt='…';
     else if(st.status==='error')txt='不可用';
     else if(st.status==='missing')txt='尚无报告';
     else if(st.status==='ok')txt=String(st.data.counts[cat]);
     const td=el('td','',txt);td.dataset.side=side;td.dataset.cat=cat;tr.append(td);
    });
    tbody.append(tr);
   });
   table.append(tbody);
   const side=state.activeSide,st=side?state.sides[side]:null,toolbar=byId('drcToolbar'),itemsHost=byId('drcItems');
   const catBox=byId('drcCategoryFilters'),typeSel=byId('drcTypeFilter');
   catBox.replaceChildren();typeSel.replaceChildren();itemsHost.replaceChildren();
   if(!st){toolbar.hidden=true;nav.hidden=true;itemsHost.append(el('div','drc-state','点击席位卡片加载 DRC 报告。'));return;}
   if(st.status!=='ok'){
    toolbar.hidden=true;nav.hidden=true;
    if(st.status==='loading')itemsHost.append(el('div','drc-state','正在读取 '+side+' 组 DRC 报告…'));
    else if(st.status==='error'){
     const box=el('div','drc-state drc-error','报告不可用：'+(st.error||'未知错误'));box.setAttribute('role','alert');itemsHost.append(box);
    }else if(st.status==='missing'){
     itemsHost.append(el('div','drc-state drc-missing','尚无复核报告：独立复核尚未完成或该侧尚无报告。'));
    }else itemsHost.append(el('div','drc-state',run()?'点击席位卡片加载 DRC 报告。':'尚未产生本轮比赛，暂无 DRC 报告。'));
    return;
   }
   const data=st.data,counts=data.counts,allItems=Array.isArray(data.items)?data.items:[];toolbar.hidden=false;
   DRC_CATS.forEach(([cat,label])=>{
    const n=cat==='all'?counts.total:counts[cat],b=el('button','',label+' '+n);b.type='button';b.dataset.category=cat;
    b.setAttribute('aria-pressed',String(st.category===cat));
    b.addEventListener('click',()=>{
     st.category=cat;st.type='';clearLocate('','');
     const next=doc.querySelector('#drcCategoryFilters button[data-category="'+cat+'"]');if(next)next.focus({preventScroll:true});
    });
    catBox.append(b);
   });
   const byCat=allItems.filter(it=>st.category==='all'||it.category===st.category),keys=[];
   byCat.forEach(it=>{const k=drcTypeKey(it);if(!keys.includes(k))keys.push(k);});
   if(st.type&&!keys.includes(st.type))st.type='';
   const allOpt=el('option','','全部类型');allOpt.value='';typeSel.append(allOpt);
   keys.forEach(k=>{const opt=el('option','',k==='e:'?'未指定类型':k.slice(2));opt.value=k;typeSel.append(opt);});
   typeSel.value=st.type;
   typeSel.onchange=()=>{st.type=typeSel.value;clearLocate('','');const next=byId('drcTypeFilter');if(next)next.focus({preventScroll:true});};
   const filtered=filteredItems(side);
   if(data.zero_issues&&allItems.length===0)itemsHost.append(el('div','drc-state drc-zero','报告有效，未发现 DRC 问题（真正零问题）。'));
   else if(!filtered.length)itemsHost.append(el('div','drc-state','当前筛选条件下没有问题；报告共 '+counts.total+' 条。'));
   else filtered.forEach(it=>itemsHost.append(renderDrcItem(side,it,data)));
   renderStepNav(st);
  }

  function clearLocate(message='',cls=''){
   state.locateSeq++;state.pendingLocate=false;state.activeLocate=null;state.activeItemId=null;
   if(opts.onClear)opts.onClear();setStatus(message,cls);if(state.open)renderPanel();
  }

  async function requestLocate(side,item){
   if(side!=='A'&&side!=='B')return false;
   state.activeSide=side;state.activeItemId=item?item.id:null;
   const st=state.sides[side];
   if(!st||st.status!=='ok'||!st.data){
    setStatus(st?.status==='missing'?'尚无复核报告，无法定位。':'报告尚未可用，无法定位。','warn');renderPanel();return false;
   }
   const report=st.data,reason=locateBlockReason(item,report,opts.previewCapability(side));
   if(reason){
    state.locateSeq++;state.pendingLocate=false;state.activeLocate=null;
    if(opts.onClear)opts.onClear();setStatus(reason,'warn');renderPanel();return false;
   }
   const seq=++state.locateSeq,expectedKey=st.key,reqRun=run(),token=report.preview_token;state.pendingLocate=true;state.activeLocate=null;
   if(opts.onClear)opts.onClear();setStatus('正在定位 '+side+' 组 '+item.id+'…');renderPanel();
   const ctx={seq,previewToken:token,isCurrent:()=>{
    const cap=opts.previewCapability(side);
    return seq===state.locateSeq&&state.activeSide===side&&run()===reqRun&&st.key===expectedKey&&st.data===report&&
     report.preview_token===token&&!!cap?.meta&&cap.meta.png_sha256===token;
   },setStatus:(t,c)=>{if(ctx.isCurrent())setStatus(t,c);}};
   let result=null;
   try{result=await opts.onLocate(side,item,ctx);}
   catch(e){result={ok:false,message:'定位失败，未能完成预览校验。',cls:'warn'};}
   if(seq!==state.locateSeq)return false;
   if(!ctx.isCurrent()){
    state.pendingLocate=false;state.activeLocate=null;if(opts.onClear)opts.onClear();
    setStatus('预览或报告已变化，已取消定位。','warn');renderPanel();return false;
   }
   state.pendingLocate=false;
   if(result&&result.ok){
    state.activeLocate={side,itemId:item.id};state.activeItemId=item.id;
    setStatus(result.message||('已定位到 '+side+' 组 '+item.id),result.cls||'ok');
   }else{
    state.activeLocate=null;
    if(!result?.cancelled)setStatus(result?.message||'无法定位。',result?.cls||'warn');
   }
   renderPanel();return !!(result&&result.ok);
  }

  function step(side,delta){
   side=side||state.activeSide;if(!side)return;
   state.activeSide=side;const list=filteredItems(side);if(!list.length){renderPanel();return;}
   const idx=list.findIndex(it=>String(it.id)===String(state.activeItemId));
   const next=idx<0?(delta>=0?0:list.length-1):(idx+delta+list.length)%list.length;
   requestLocate(side,list[next]);
  }
  const resetView=side=>{if(opts.onResetView)opts.onResetView(side||state.activeSide);};

  function returnToItem(side,itemId){
   side=side||state.activeLocate?.side||state.activeSide||'A';
   itemId=itemId??(state.activeLocate&&state.activeLocate.side===side?state.activeLocate.itemId:state.activeItemId);
   state.open=true;state.activeSide=side;panel.hidden=false;setTriggerExpanded(true);
   const st=state.sides[side];
   if(st.status==='ok'&&itemId!==null&&itemId!==undefined){
    const item=(st.data.items||[]).find(it=>String(it.id)===String(itemId));
    if(item){
     if(st.category!=='all'&&st.category!==item.category)st.category='all';
     if(st.type&&drcTypeKey(item)!==st.type)st.type='';
    }
   }
   renderPanel();if(st.status==='idle')ensure(side);
   const row=[...doc.querySelectorAll('#drcItems .drc-item')].find(x=>x.dataset.itemId===String(itemId));
   if(row){
    row.scrollIntoView({block:'center'});
    const btn=row.querySelector('.drc-locate-btn');
    if(btn&&!btn.disabled)btn.focus({preventScroll:true});else{row.tabIndex=-1;row.focus({preventScroll:true});}
   }else{panel.scrollIntoView({block:'start'});panel.focus({preventScroll:true});}
  }

  function open(side,trigger){
   if(side!=='A'&&side!=='B')return;
   const changed=state.activeSide&&state.activeSide!==side;
   if(changed)clearLocate('','');
   state.open=true;state.activeSide=side;if(trigger)state.returnFocus=trigger;
   panel.hidden=false;setTriggerExpanded(true);renderPanel();ensure(side);
   panel.focus({preventScroll:true});panel.scrollIntoView({block:'start'});
  }

  function close(){
   if(!state.open)return;
   state.open=false;state.locateSeq++;state.pendingLocate=false;state.activeLocate=null;state.activeItemId=null;
   if(opts.onClear)opts.onClear();panel.hidden=true;setTriggerExpanded(false);setStatus('');
   const target=state.returnFocus;state.returnFocus=null;if(target&&target.isConnected)target.focus({preventScroll:true});
   if(opts.onClose)opts.onClose();
  }

  function sync(){
   const r=run();
   if(state.lastRun!==r){
    Object.keys(state.sides).forEach(s=>{state.sides[s].reqSeq++;state.sides[s]=blankSide();});
    const had=state.lastRun!==undefined;state.lastRun=r;clearLocate('','');
    if(!r&&state.open){close();return;}
    if(had&&state.open){renderPanel();ensure(state.activeSide||'A');}
    notify(null);return;
   }
   if(!r){if(state.open)close();return;}
   ['A','B'].forEach(side=>{
    const st=state.sides[side],sig=sigOf(side);
    if(st.sig!==undefined&&st.sig!==sig){
     st.reqSeq++;const cat=st.category,typ=st.type;state.sides[side]=blankSide();
     state.sides[side].category=cat;state.sides[side].type=typ;state.sides[side].sig=sig;
     if(state.activeSide===side||state.activeLocate?.side===side)clearLocate('报告或定位绑定已更新，请重新定位。','warn');
     if(state.open&&state.activeSide===side)ensure(side);
     notify(side);
    }
   });
   if(state.activeLocate){
    const s=state.activeLocate.side,st=state.sides[s],cap=opts.previewCapability(s);
    if(st?.status!=='ok'||st.data?.binding?.ok!==true||!cap?.meta||cap.meta.png_sha256!==st.data?.preview_token)
     clearLocate('预览或报告已变化，已清除定位。','warn');
    else if(opts.validateLocate&&!opts.validateLocate(s,state.activeLocate.itemId))
     clearLocate('视图已更新，请重新定位。','warn');
   }
   if(state.open)renderPanel();
  }

  doc.addEventListener('click',e=>{
   const trigger=e.target.closest('button.round-drc-btn');
   if(trigger){if(!trigger.disabled&&trigger.dataset.side)open(trigger.dataset.side,trigger);return;}
   const b=e.target.closest('button[data-drc-step],button[data-drc-return],button[data-drc-reset],#drcClose');
   if(!b)return;
   e.preventDefault();
   if(b.id==='drcClose'){close();return;}
   const side=b.dataset.drcSide||(state.activeLocate&&state.activeLocate.side)||state.activeSide;
   if(b.dataset.drcStep!==undefined)step(side,Number(b.dataset.drcStep));
   else if(b.hasAttribute('data-drc-return'))returnToItem(side);
   else if(b.hasAttribute('data-drc-reset'))resetView(side);
  });
  doc.addEventListener('keydown',e=>{
   if(e.key==='Escape'&&state.open&&!doc.querySelector('dialog[open]')){e.preventDefault();close();return;}
   if(e.altKey&&!e.ctrlKey&&!e.metaKey&&e.key.toLowerCase()==='r'&&(state.open||state.activeLocate)){
    e.preventDefault();returnToItem();
   }
  });

  return {
   open,close,ensure,sync,step,resetView,returnToItem,clearLocate,requestLocate,render:renderPanel,
   getSide:side=>state.sides[side],isOpen:()=>state.open,isPending:()=>state.pendingLocate,
   activeSide:()=>state.activeSide,activeLocate:()=>state.activeLocate,
  };
 }

 window.DrcDiagnosis={create,DRC_CATS,DRC_CAT_LABEL,validPreviewMeta,locateBlockReason,backendLocateReason,bindingReason};
})();
