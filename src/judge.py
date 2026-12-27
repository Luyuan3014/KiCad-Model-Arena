from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib, json, subprocess, re, math
import pymupdf as fitz
from PIL import Image, ImageChops

VALUES = dict(U1="TLC555CP",U2="CD4017BE",J1="POWER",R1="10k",R2="33k",C1="4.7u",C2="10n",C3="100n",C4="100n",C5="10u")
NETS = ["J1.1 U1.4 U1.8 U2.16 R1 C3 C4 C5.1",
        "J1.2 U1.1 U2.8 U2.13 C1.2 C2 C3 C4 C5.2 D1.1 D2.1 D3.1 D4.1 D5.1",
        "U1.7 R1 R2","U1.2 U1.6 R2 C1.1","U1.5 C2","U1.3 U2.14","U2.1 U2.15"]
for i,p in enumerate((3,2,4,7,10),1):
    VALUES[f"R{i+2}"]="2.2k"
    VALUES[f"D{i}"]="RED"
    NETS.extend([f"U2.{p} R{i+2}",f"R{i+2} D{i}.2"])
EXPECTED=Counter(tuple(sorted(group.split())) for group in NETS)
NC={'U2.'+str(i) for i in (5,6,9,11,12)}
PINS=Counter(f"{ref}.{n+1}" for ref in VALUES for n in range({'U1':8,'U2':16}.get(ref,2)) if f"{ref}.{n+1}" not in NC)
assert len(EXPECTED)==17 and len(VALUES)==20 and len(PINS)==55

def check(root):
    parts=root.findall("components/comp")
    bom={c.get("ref"):c.findtext("value") for c in parts}
    values=sum(bom.get(k)==v for k,v in VALUES.items())
    groups=Counter()
    pins=Counter()
    for net in root.findall("nets/net"):
        group=[]
        for node in net.findall("node"):
            ref=node.attrib["ref"]
            if ref.startswith("#"):continue
            pin=ref+"."+node.attrib["pin"]
            if pin not in NC:pins[pin]+=1
            group.append(ref if ref.startswith("R") or ref in ("C2","C3","C4") else pin)
        if not group or len(group)==1 and group[0] in NC:continue
        groups[tuple(sorted(group))]+=1
    return dict(parts=len(parts),values=values,nets=(EXPECTED & groups).total(),
                wiring=(pins==PINS and groups==EXPECTED),bom=(len(parts)==20 and bom==VALUES and all((c.findtext("footprint") or '').strip() for c in parts)),
                missing=[' '.join(g) for g in (EXPECTED-groups).elements()])

def run(cli,folder,out,*args):
    subprocess.run([cli,*args[:-1],'-o',out,args[-1]],cwd=folder,capture_output=True,check=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)

PT_PER_MM=72/25.4
VIEW_VERSION=2

def _page_bg(img):
    w,h=img.size;pts=[]
    for ox,oy in ((2,2),(w-8,2),(2,h-8),(w-8,h-8)):
        for dx in (0,3):
            for dy in (0,3):pts.append(img.getpixel((min(w-1,ox+dx),min(h-1,oy+dy))))
    return tuple(sorted(p[i] for p in pts)[len(pts)//2] for i in range(3))

def preview_view(kind,crop,scale,pix_x,pix_y,w,h,edge=None):
    k=round(PT_PER_MM*scale,6)
    ox,oy=round(-float(pix_x),3),round(-float(pix_y),3)
    board=None;focus=[0,0,int(w),int(h)]
    if kind=='pcb' and edge and len(edge)==4:
        x0,y0,x1,y1=[float(v) for v in edge]
        board=[round(v,4) for v in (x0,y0,x1,y1)]
        m=6*k;cl=lambda v,hi:max(0.0,min(float(hi),v))
        fx0,fx1=sorted((cl(x0*k+ox-m,w),cl(x1*k+ox+m,w)))
        fy0,fy1=sorted((cl(y0*k+oy-m,h),cl(y1*k+oy+m,h)))
        if fx1-fx0>=10 and fy1-fy0>=10:
            focus=[round(v,2) for v in (fx0,fy0,fx1-fx0,fy1-fy0)]
    return dict(v=VIEW_VERSION,kind=kind,w=int(w),h=int(h),k=k,ox=ox,oy=oy,
                crop=[round(crop.x0,3),round(crop.y0,3),round(crop.x1,3),round(crop.y1,3)],
                focus=focus,board=board,
                layers=['sch'] if kind=='sch' else ['F.Cu','B.Cu','F.Silkscreen','Edge.Cuts'])

def preview(cli,folder,review,kind,project='Chase'):
    pdf=review/(kind+'.pdf')
    board_path=Path(folder)/f'{project}.kicad_pcb'
    board_sha=None
    if kind=='sch':
        run(cli,folder,pdf,'sch','export','pdf','--exclude-drawing-sheet',f'{project}.kicad_sch')
    else:
        try:board_sha=hashlib.sha256(board_path.read_bytes()).hexdigest()
        except OSError:return False
        run(cli,folder,pdf,'pcb','export','pdf','--mode-single','--layers','F.Cu,B.Cu,F.Silkscreen,Edge.Cuts',f'{project}.kicad_pcb')
        try:board_after=hashlib.sha256(board_path.read_bytes()).hexdigest()
        except OSError:return False
        if board_after!=board_sha:return False
    with fitz.open(pdf) as doc:
        page=doc[0]
        if page.rect.width>1500 or page.rect.height>1500:raise ValueError('纸张过大')
        pix=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
        img=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        bg=_page_bg(img)
        box=ImageChops.difference(img,Image.new('RGB',img.size,bg)).convert('L').point(lambda v:255 if v>14 else 0).getbbox()
        if not box:return False
        x,y,r,b=box
        crop=fitz.Rect(max(page.rect.x0,x/2-12),max(page.rect.y0,y/2-12),min(page.rect.x1,r/2+12),min(page.rect.y1,b/2+12))
        scale=min(9,1600/max(crop.width,crop.height))
        out=page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=crop,alpha=False)
        edge=None
        if kind=='pcb':
            try:board_bytes=board_path.read_bytes()
            except OSError:return False
            if hashlib.sha256(board_bytes).hexdigest()!=board_sha:return False
            try:edge=_pcb_info(sexp(board_bytes.decode('utf-8')))['edge']
            except Exception:edge=None
        meta=preview_view(kind,crop,scale,out.x,out.y,out.width,out.height,edge)
        dest=review/(kind+'.png')
        tmp=review/(kind+'.part.png')
        out.save(tmp)
        if kind=='pcb':
            try:
                if hashlib.sha256(board_path.read_bytes()).hexdigest()!=board_sha:
                    tmp.unlink(missing_ok=True)
                    return False
            except OSError:
                tmp.unlink(missing_ok=True)
                return False
        png_bytes=tmp.read_bytes()
        meta.update(png_sha256=hashlib.sha256(png_bytes).hexdigest(),png_bytes=len(png_bytes))
        if kind=='pcb':meta['board_sha256']=board_sha
        tmp.replace(dest)
        mtmp=review/(kind+'.view.json.part')
        mtmp.write_text(json.dumps(meta,ensure_ascii=False),encoding='utf-8')
        mtmp.replace(review/(kind+'.view.json'))
        return True

def netlist(cli,folder,review,project='Chase'):
    xml=review/'netlist.xml'
    run(cli,folder,xml,'sch','export','netlist','--format','kicadxml',f'{project}.kicad_sch')
    return check(ET.parse(xml).getroot())

DRC_UNITS={'mm':1.0,'mil':0.0254,'inch':25.4,'in':25.4}

def _drc_point(v):
    if v is None:return None
    if not isinstance(v,dict):raise ValueError('坐标须为对象')
    x,y=v.get('x'),v.get('y')
    if isinstance(x,bool) or isinstance(y,bool) or not isinstance(x,(int,float)) or not isinstance(y,(int,float)) \
            or not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('坐标须为有限数值')
    return {'x':x,'y':y}

def _drc_str(v,field,default=''):
    if v is None:return default
    if not isinstance(v,str):raise ValueError(f'{field} 须为字符串')
    return v

def _drc_optional_str(v,field):
    if v is None:return None
    if not isinstance(v,str):raise ValueError(f'{field} 须为字符串')
    return v

def _drc_items(raw):
    if raw is None:return []
    if not isinstance(raw,list):raise ValueError('items 须为数组')
    out=[]
    for idx,it in enumerate(raw):
        if not isinstance(it,dict):raise ValueError(f'items[{idx}] 须为对象')
        out.append(dict(index=idx,description=_drc_str(it.get('description'),f'items[{idx}].description'),
                        layer=_drc_optional_str(it.get('layer'),f'items[{idx}].layer'),
                        pos=_drc_point(it.get('pos')),
                        uuid=_drc_optional_str(it.get('uuid'),f'items[{idx}].uuid'),raw=it))
    return out

def parse_drc_report(data):
    if not isinstance(data,dict):raise ValueError('DRC 报告根节点须为对象')
    arrays={}
    for name in ('violations','unconnected_items','schematic_parity'):
        if not isinstance(data.get(name),list):raise ValueError(f'缺少数组 {name}')
        arrays[name]=data[name]
    units_raw=data.get('coordinate_units')
    if units_raw is not None and not isinstance(units_raw,str):raise ValueError('coordinate_units 须为字符串')
    units=(units_raw or '').strip()
    unit_to_mm=DRC_UNITS.get(units.lower())
    units_known=unit_to_mm is not None
    unit_status='known' if units_known else ('missing' if not units else 'unknown')
    counts={'error':0,'warning':0,'unconnected':0,'parity':0,'total':0}
    items=[]
    for source in ('violations','unconnected_items','schematic_parity'):
        for idx,raw in enumerate(arrays[source]):
            if not isinstance(raw,dict):raise ValueError(f'{source}[{idx}] 须为对象')
            if source=='violations':
                if not isinstance(raw.get('severity'),str):raise ValueError(f'{source}[{idx}].severity 须为字符串')
                severity=raw['severity']
            else:
                severity=_drc_optional_str(raw.get('severity'),f'{source}[{idx}].severity')
            category=('warning' if severity=='warning' else 'error') if source=='violations' \
                else ('unconnected' if source=='unconnected_items' else 'parity')
            typ=_drc_str(raw.get('type'),f'{source}[{idx}].type')
            desc=_drc_str(raw.get('description'),f'{source}[{idx}].description')
            layer=_drc_optional_str(raw.get('layer'),f'{source}[{idx}].layer')
            pos=_drc_point(raw.get('pos'))
            pos_mm={'x':pos['x']*unit_to_mm,'y':pos['y']*unit_to_mm} if pos is not None and units_known else None
            reason=None if pos_mm is not None else ('missing_pos' if pos is None else
                                                      ('missing_units' if unit_status=='missing' else 'unknown_units'))
            items.append(dict(id=f'{source}:{idx}',source=source,index=idx,category=category,severity=severity,
                              type=typ,description=desc,layer=layer,pos=pos,pos_mm=pos_mm,
                              locatable=pos_mm is not None,locate_reason=reason,items=_drc_items(raw.get('items')),raw=raw))
            counts[category]+=1;counts['total']+=1
    return dict(coordinate_units=units_raw,units_known=units_known,unit_to_mm=unit_to_mm,unit_status=unit_status,
                counts=counts,zero_issues=counts['total']==0,arrays=arrays,items=items)

def audit(cli,folder,review,state,project='Chase'):
    result=netlist(cli,folder,review,project=project)
    state.update(result)
    erc,drc=review/'erc.json',review/'drc.json'
    run(cli,folder,erc,'sch','erc','--severity-all','--format','json',f'{project}.kicad_sch')
    ev=[v for s in json.loads(erc.read_bytes())['sheets'] for v in s['violations']]
    state['erc']=sum(v['severity']!='warning' for v in ev)
    run(cli,folder,drc,'pcb','drc','--refill-zones','--schematic-parity','--severity-all','--format','json',f'{project}.kicad_pcb')
    d=json.loads(drc.read_bytes())
    board=(folder/f'{project}.kicad_pcb').read_text('utf-8')
    state.update(drc=sum(v['severity']!='warning' for v in d['violations']),
                 warns=sum(v['severity']=='warning' for v in ev+d['violations']),
                 open=len(d['unconnected_items']),parity=len(d['schematic_parity']),
                 footprints=len(re.findall(r'(?m)^\s*\(footprint\s+"',board)))
    state['passed']=bool(result['bom'] and result['wiring'] and state['footprints']==20 and
                         not any(state[k] for k in ['erc','drc','open','parity']))

GROUP_MAX={'电路连接':34,'元件与封装':10,'原理图可读性':20,'PCB':24,'验证':12}
REFS20=['U1','U2','J1']+[f'R{i}' for i in range(1,8)]+[f'C{i}' for i in range(1,6)]+[f'D{i}' for i in range(1,6)]
FP_PATTERNS={'U1':r'DIP-8(?!\d)','U2':r'DIP-16(?!\d)','J1':r'PinHeader.*1x0?2','C1':r'D5(?:\.0)?mm','C5':r'D5(?:\.0)?mm'}
SEXP_TOKEN=re.compile(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()]+')

def footprint_ok(ref,fp):
    fp=fp or ''
    if ref.startswith('R') or ref in ('C2','C3','C4'):return '0805' in fp
    if ref.startswith('D'):return bool(re.search(r'LED.*3(?:\.0)?mm',fp,re.I))
    return bool(re.search(FP_PATTERNS.get(ref,r'$^'),fp,re.I))

def sexp(text):
    root=[];stack=[root]
    for tok in SEXP_TOKEN.findall(text):
        if tok=='(':
            node=[];stack[-1].append(node);stack.append(node)
        elif tok==')':
            if len(stack)==1:raise ValueError('括号不匹配')
            stack.pop()
        else:
            if tok.startswith('"'):tok=tok[1:-1].replace('\\"','"').replace('\\\\','\\')
            stack[-1].append(tok)
    if len(stack)!=1 or not root or not isinstance(root[0],list):raise ValueError('S 表达式不完整')
    return root[0]

def _kids(n,key):return [c for c in n if isinstance(c,list) and c and c[0]==key] if isinstance(n,list) else []
def _kid(n,key):
    k=_kids(n,key)
    return k[0] if k else None
def _prop(n,name):
    for c in _kids(n,'property'):
        if len(c)>2 and c[1]==name:return c
def _xy(n):
    try:return float(n[1]),float(n[2])
    except (TypeError,ValueError,IndexError):return None
def _num(v,default=0.0):
    try:return float(v)
    except (TypeError,ValueError):return default

def _sch_info(sch):
    syms={};boxes=[];uid=0
    for s in _kids(sch,'symbol'):
        if not _kid(s,'lib_id'):continue
        uid+=1
        rp,vp=_prop(s,'Reference'),_prop(s,'Value')
        ref=rp[2] if rp and len(rp)>2 else ''
        pos=_xy(_kid(s,'at'))
        fp_p=_prop(s,'Footprint')
        entry=dict(value=vp[2] if vp and len(vp)>2 else '',fp=(fp_p[2] if fp_p and len(fp_p)>2 else '') or '',
                   pos=pos,ref_vis=bool(rp and len(rp)>2 and rp[2] and not _kid(rp,'hide')),
                   val_vis=bool(vp and len(vp)>2 and vp[2] and not _kid(vp,'hide')))
        if ref and not ref.startswith('#'):syms[ref]=entry
        for p in (rp,vp):
            at=_kid(p,'at') if p else None
            pxy=_xy(at)
            if not p or _kid(p,'hide') or len(p)<3 or not p[2] or not pxy:continue
            ang=_num(at[3]) if len(at)>3 else 0.0
            szn=_kid(_kid(_kid(p,'effects') or [],'font') or [],'size')
            size=_num(szn[1],1.27) if szn and len(szn)>1 else 1.27
            w,h=len(p[2])*size*0.65,size*0.95
            if int(round(ang))%180==90:w,h=h,w
            boxes.append((pxy[0]-w/2,pxy[1]-h/2,pxy[0]+w/2,pxy[1]+h/2,uid))
    overlaps=sum(1 for i,a in enumerate(boxes) for b in boxes[i+1:]
                 if a[4]!=b[4] and min(a[2],b[2])-max(a[0],b[0])>0.2 and min(a[3],b[3])-max(a[1],b[1])>0.2)
    wires=_kids(sch,'wire');wlen=0.0
    for w in wires:
        pts=[_xy(xy) for xy in (_kid(w,'pts') or [])[1:]]
        pts=[p for p in pts if p]
        wlen+=sum(math.hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(pts,pts[1:]))
    labels=sum(len(_kids(sch,k)) for k in ('label','global_label','hierarchical_label'))
    return dict(syms=syms,overlaps=overlaps,wires=len(wires),wlen=wlen,labels=labels,nc=len(_kids(sch,'no_connect')))

def _pcb_info(pcb):
    fps={};widths=[];silk_items=0;silk_texts=[];epts=[]
    def on_silk(n):
        ly=_kid(n,'layer')
        return bool(ly and len(ly)>1 and ly[1] in ('F.SilkS','F.Silkscreen'))
    for item in pcb:
        if not isinstance(item,list) or not item:continue
        tag=item[0];ly=_kid(item,'layer')
        if tag in ('gr_line','gr_rect','gr_arc','gr_circle','gr_poly') and ly and ly[1]=='Edge.Cuts':
            if tag=='gr_circle':
                c=_xy(_kid(item,'center')) or _xy(_kid(item,'start'))
                e=_xy(_kid(item,'end'))
                if c and e:
                    r=math.hypot(e[0]-c[0],e[1]-c[1]);epts.extend([(c[0]-r,c[1]-r),(c[0]+r,c[1]+r)])
            else:
                epts.extend(p for p in [_xy(_kid(item,k)) for k in ('start','end','mid')]+[_xy(x) for x in _kids(item,'xy')] if p)
        if on_silk(item):
            silk_items+=1
            if tag=='gr_text' and len(item)>1:silk_texts.append(str(item[1]))
    for f in _kids(pcb,'footprint'):
        rp=_prop(f,'Reference')
        ref=rp[2] if rp and len(rp)>2 else next((t[2] for t in _kids(f,'fp_text') if len(t)>2 and t[1]=='reference'),'')
        tr=_kid(f,'transform')
        if tr:
            fx,fy=_xy(_kid(tr,'translate')) or (0.0,0.0)
            rot=_kid(tr,'rotate');ang=_num(rot[1]) if rot and len(rot)>1 else 0.0
        else:
            at=_kid(f,'at');fx,fy=_xy(at) or (0.0,0.0)
            ang=_num(at[3]) if at and len(at)>3 else 0.0
        rad=math.radians(ang);pads=[];ly=_kid(f,'layer')
        for p in _kids(f,'pad'):
            pxy=_xy(_kid(p,'at'))
            if not pxy:continue
            px,py=pxy;net=_kid(p,'net')
            nn=(net[1] if len(net)==2 else net[2] if len(net)>2 else '') if net else ''
            pads.append((str(p[1]),fx+px*math.cos(rad)+py*math.sin(rad),fy-px*math.sin(rad)+py*math.cos(rad),str(nn)))
        if ref:fps[ref]=dict(pos=(fx,fy),layer=ly[1] if ly and len(ly)>1 else '',pads=pads)
        silk_items+=sum(1 for n in f if isinstance(n,list) and n[0] in ('fp_line','fp_arc','fp_rect','fp_circle','fp_poly') and on_silk(n))
        for t in _kids(f,'fp_text'):
            if on_silk(t) and not _kid(t,'hide') and len(t)>2:silk_items+=1;silk_texts.append(str(t[2]))
        for pr in _kids(f,'property'):
            if on_silk(pr) and not _kid(pr,'hide') and len(pr)>2 and pr[2]:silk_items+=1;silk_texts.append(str(pr[2]))
    for s in _kids(pcb,'segment'):
        w=_kid(s,'width');widths.append(_num(w[1]) if w and len(w)>1 else 0.0)
    edge=(min(x for x,y in epts),min(y for x,y in epts),max(x for x,y in epts),max(y for x,y in epts)) if epts else None
    return dict(fps=fps,widths=widths,edge=edge,silk_items=silk_items,silk_texts=silk_texts)

def _num_clean(v):
    v=round(float(v),2)
    return int(v) if v.is_integer() else v

def routing_quality(items,review,state):
    """Keep V1 historical scores reproducible. New modes require independent DRC evidence."""
    if state.get('mode','legacy')=='legacy':return
    try:
        violations=json.loads((Path(review)/'drc.json').read_bytes())['violations']
        errors=[v['type'] for v in violations if v['severity']!='warning']
        fatal=sum(t in ('shorting_items','tracks_crossing','copper_edge_clearance','copper_outside_board') for t in errors)
        if not errors:return
        note=f'DRC 错误 {len(errors)} 项，其中短路、交叉或越界 {fatal} 项'
        penalty=4 if fatal else min(4,len(errors))
    except (OSError,ValueError,TypeError,KeyError):
        note='缺少有效 DRC 证据'
        penalty=4
    for item in items:
        if item['group']=='PCB' and item['name'] in ('走线与线宽','全部布通'):
            got=max(0,item['got']-penalty) if item['name']=='走线与线宽' else 0
            item.update(got=got,ok=False,note=item['note']+'，'+note)

def score(folder,review,state,project='Chase'):
    folder,review=Path(folder),Path(review)
    sch=pcb=net_root=None
    try:sch=_sch_info(sexp((folder/f'{project}.kicad_sch').read_text('utf-8')))
    except Exception:pass
    try:pcb=_pcb_info(sexp((folder/f'{project}.kicad_pcb').read_text('utf-8')))
    except Exception:pass
    try:net_root=ET.parse(review/'netlist.xml').getroot()
    except Exception:pass
    items=[]
    def add(group,name,got,limit,note):
        got=_num_clean(max(0,min(limit,got)))
        items.append(dict(group=group,name=name,got=got,max=limit,ok=got>=limit,note=note))

    nets=check(net_root)['nets'] if net_root is not None else state.get('nets')
    nets=nets if isinstance(nets,int) else 0
    add('电路连接','功能网络',min(34,nets*2),34,f'匹配 {nets}/17 个功能网络，每个 2 分')

    bom={}
    if net_root is not None:
        for c in net_root.findall('components/comp'):
            bom[c.get('ref')]=(c.findtext('value') or '',c.findtext('footprint') or '')
    syms=sch['syms'] if sch else {}
    bad=[]
    for ref in REFS20:
        value,fp=bom.get(ref,(syms.get(ref,{}).get('value',''),syms.get(ref,{}).get('fp','')))
        if not (value==VALUES[ref] and footprint_ok(ref,fp)):bad.append(ref)
    add('元件与封装','型号与封装',(len(REFS20)-len(bad))*0.5,10,
        f'型号、值与规格封装正确 {20-len(bad)}/20 件'+(('；不符: '+', '.join(bad[:8])+(' 等' if len(bad)>8 else '')) if bad else ''))

    have_pos=all(r in syms and syms[r]['pos'] for r in REFS20)
    pos=lambda r:syms[r]['pos']
    if have_pos:
        ux,uu=pos('U1')[0],pos('U2')[0];dx=sum(pos(f'D{i}')[0] for i in range(1,6))/5
        flow=ux<uu<dx
        flow_note=f'U1 x={ux:.1f} → U2 x={uu:.1f} → 显示均值 x={dx:.1f}（需递增）'
        xs=[pos(r)[0] for r in REFS20];ys=[pos(r)[1] for r in REFS20]
        span_x,span_y=max(xs)-min(xs),max(ys)-min(ys)
        pts=[pos(r) for r in REFS20]
        dmin=min(math.hypot(a[0]-b[0],a[1]-b[1]) for i,a in enumerate(pts) for b in pts[i+1:])
        part_ok=span_x>=80 and span_y>=35 and dmin>=5
        part_note=f'器件跨度 {span_x:.1f}×{span_y:.1f}mm（需≥80×35），最近原点距 {dmin:.1f}mm（需≥5）'
        ds=[pos(f'D{i}') for i in range(1,6)]
        mono=all(ds[i][0]<ds[i+1][0] for i in range(4)) or all(ds[i][1]<ds[i+1][1] for i in range(4))
        gaps=[math.hypot(ds[i+1][0]-ds[i][0],ds[i+1][1]-ds[i][1]) for i in range(4)]
        disp_ok=mono and min(gaps)>=8
        disp_note=f'D1→D5 按序排列：{"是" if mono else "否"}，相邻最小间距 {min(gaps):.1f}mm（需≥8）'
    else:
        flow=part_ok=disp_ok=False
        flow_note=part_note=disp_note='原理图缺失或 20 个目标器件坐标不全'
    add('原理图可读性','信号流向',4 if flow else 0,4,flow_note)
    add('原理图可读性','功能分区',4 if part_ok else 0,4,part_note)
    add('原理图可读性','五路显示',4 if disp_ok else 0,4,disp_note)

    if sch:
        w_ok=sch['wires']>=30 and sch['wlen']>=400 and sch['wires']>=sch['labels'] and sch['nc']>=5
        w_note=f"导线 {sch['wires']} 段/{sch['wlen']:.0f}mm（需≥30 段且≥400mm），标签 {sch['labels']}，NC {sch['nc']}（需≥5）"
        vis_cnt=sum(int(bool(syms.get(r,{}).get('ref_vis')))+int(bool(syms.get(r,{}).get('val_vis'))) for r in REFS20)
        a_ok=have_pos and vis_cnt==40 and sch['overlaps']==0
        a_note=f"目标位号/值可见 {vis_cnt}/40，跨器件文字估算重叠 {sch['overlaps']} 处（需 0）"
    else:
        w_ok=a_ok=False;w_note=a_note='原理图文件缺失或无法解析';vis_cnt=0
    add('原理图可读性','导线与连接点',4 if w_ok else 0,4,w_note)
    add('原理图可读性','标注清晰',4 if a_ok else 0,4,a_note)

    fps=pcb['fps'] if pcb else {}
    have_pcb=all(r in fps for r in REFS20)
    led_bad=[];devs=[]
    if have_pcb:
        for i in range(1,6):
            pads=fps[f'D{i}']['pads']
            p1=next((p for p in pads if p[0]=='1'),None);p2=next((p for p in pads if p[0]=='2'),None)
            if not p1 or not p2:led_bad.append(f'D{i}(缺焊盘)');continue
            mx,my=(p1[1]+p2[1])/2,(p1[2]+p2[2])/2
            dev=max(abs(mx-(100+10*i)),abs(my-85));devs.append(dev)
            if dev>0.5+1e-6:led_bad.append(f'D{i}({mx:.2f},{my:.2f})')
    led_ok=have_pcb and not led_bad and len(devs)==5
    led_note=('焊盘 1/2 中点均达标（最大偏差 %.2fmm，限 ≤0.5mm）'%max(devs)) if led_ok else (
        ('偏差超限（限 ±0.5mm）: '+', '.join(led_bad[:4])) if led_bad else 'LED 封装或焊盘缺失')
    add('PCB','LED 定位',4 if led_ok else 0,4,led_note)

    edge=pcb['edge'] if pcb else None
    front_cnt=sum(1 for r in REFS20 if fps.get(r,{}).get('layer')=='F.Cu')
    box_ok=j1_ok=False;jnote='板框缺失'
    if edge:
        x0,y0,x1,y1=edge;w,h=x1-x0,y1-y0
        box_ok=abs(w-60)<=0.5 and abs(h-38)<=0.5 and abs(x0-100)<=1 and abs(y0-80)<=1
        if 'J1' in fps and fps['J1']['pads']:
            jx=sum(p[1] for p in fps['J1']['pads'])/len(fps['J1']['pads'])
            jy=sum(p[2] for p in fps['J1']['pads'])/len(fps['J1']['pads'])
            j1_ok=x0<=jx<=x0+15 and y0-1<=jy<=y1+1
            jnote=f'板框 {w:.1f}×{h:.1f} @ ({x0:.1f},{y0:.1f})，J1 距左边 {jx-x0:.1f}mm（需 0~15），正面 {front_cnt}/20'
        else:jnote=f'板框 {w:.1f}×{h:.1f} @ ({x0:.1f},{y0:.1f})，J1 缺失，正面 {front_cnt}/20'
    layout_ok=box_ok and j1_ok and front_cnt==20
    add('PCB','排针靠左与板框',4 if layout_ok else 0,4,jnote)

    def decap(cap,ic,pnum):
        if cap not in fps or ic not in fps:return None
        ip=next((p for p in fps[ic]['pads'] if p[0]==pnum),None)
        if not ip:return None
        same=[p for p in fps[cap]['pads'] if p[3] and p[3]==ip[3] and not p[3].startswith('unconnected-')]
        if not same:return None
        return min(math.hypot(p[1]-ip[1],p[2]-ip[2]) for p in same)
    d3,d4=decap('C3','U1','8'),decap('C4','U2','16')
    dec_ok=d3 is not None and d4 is not None and d3<=5+1e-6 and d4<=5+1e-6
    fmt_d=lambda d:'—' if d is None else f'{d:.2f}mm'
    add('PCB','去耦距离',4 if dec_ok else 0,4,f'C3 电源盘→U1.8: {fmt_d(d3)}，C4 电源盘→U2.16: {fmt_d(d4)}（均需 ≤5.00mm）')

    widths=pcb['widths'] if pcb else []
    min_w=min(widths) if widths else 0
    trk_ok=len(widths)>=20 and min_w>=0.25-1e-6
    add('PCB','走线与线宽',4 if trk_ok else 0,4,f'走线 {len(widths)} 段（需≥20），最小线宽 {min_w:.2f}mm（需 ≥0.25mm）')

    parts_n=len(syms) if sch else (state.get('parts') if isinstance(state.get('parts'),int) else 0)
    fp_n=len(fps) if pcb else (state.get('footprints') if isinstance(state.get('footprints'),int) else None)
    open_n,erc_n,drc_n,par_n=(state.get(k) for k in ('open','erc','drc','parity'))
    route_ok=open_n==0 and fp_n==20 and bool(widths)
    add('PCB','全部布通',4 if route_ok else 0,4,f"未连接 {open_n if open_n is not None else '—'}，PCB 封装 {fp_n if fp_n is not None else '—'}/20")
    silk_items=pcb['silk_items'] if pcb else 0
    has_plus=any('+' in t for t in (pcb['silk_texts'] if pcb else []))
    silk_ok=silk_items>=20 and has_plus
    add('PCB','丝印和极性',4 if silk_ok else 0,4,f"正面丝印对象 {silk_items} 个（需≥20），电源/极性“+”标识 {'有' if has_plus else '无'}")

    add('验证','ERC 无错误',4 if (erc_n==0 and parts_n==20) else 0,4,f"ERC 错误 {erc_n if erc_n is not None else '—'}，原理图器件 {parts_n}/20")
    add('验证','DRC 无错误且布通',4 if (drc_n==0 and open_n==0 and fp_n==20) else 0,4,
        f"DRC 错误 {drc_n if drc_n is not None else '—'}，未连接 {open_n if open_n is not None else '—'}，封装 {fp_n if fp_n is not None else '—'}/20")
    add('验证','图板一致',4 if (par_n==0 and fp_n==20 and parts_n==20) else 0,4,
        f"图板差异 {par_n if par_n is not None else '—'}，原理图/PCB 数量 {parts_n}/{fp_n if fp_n is not None else '—'}")

    routing_quality(items,review,state)
    return _num_clean(sum(i['got'] for i in items)),items
