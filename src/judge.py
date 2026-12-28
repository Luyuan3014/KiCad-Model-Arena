from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib, json, subprocess, re, math
import pymupdf as fitz
from PIL import Image, ImageChops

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

def netlist(cli,folder,review,project='Chase',check_fn=None):
    xml=review/'netlist.xml'
    run(cli,folder,xml,'sch','export','netlist','--format','kicadxml',f'{project}.kicad_sch')
    root=ET.parse(xml).getroot()
    if check_fn is None:
        if project=='Chase':
            import judge_v2
            check_fn=judge_v2._chaser_netlist_check
        else:
            return dict(parts=len(root.findall('components/comp')),nets=len(root.findall('nets/net')))
    return check_fn(root)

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

def audit(cli,folder,review,state,project='Chase',check_fn=None):
    result=netlist(cli,folder,review,project=project,check_fn=check_fn)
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

SEXP_TOKEN=re.compile(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()]+')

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
    wires=_kids(sch,'wire');wlen=0.0;diagonal=0.0
    for w in wires:
        pts=[_xy(xy) for xy in (_kid(w,'pts') or [])[1:]]
        pts=[p for p in pts if p]
        for a,b in zip(pts,pts[1:]):
            length=math.dist(a,b)
            wlen+=length
            if a[0]!=b[0] and a[1]!=b[1]:diagonal+=length
    labels=sum(len(_kids(sch,k)) for k in ('label','global_label','hierarchical_label'))
    return dict(syms=syms,overlaps=overlaps,wires=len(wires),wlen=wlen,diagonal=diagonal,labels=labels,nc=len(_kids(sch,'no_connect')))

def _pcb_info(pcb):
    fps={};widths=[];silk_items=0;silk_texts=[];marks=[];epts=[]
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
            if tag=='gr_text' and len(item)>1 and not _kid(item,'hide'):
                silk_texts.append(str(item[1]))
                at=_xy(_kid(item,'at'))
                if at:marks.append((str(item[1]),at))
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
        def absolute(px,py):
            return fx+px*math.cos(rad)+py*math.sin(rad),fy-px*math.sin(rad)+py*math.cos(rad)
        for p in _kids(f,'pad'):
            pxy=_xy(_kid(p,'at'))
            if not pxy:continue
            px,py=pxy;net=_kid(p,'net')
            nn=(net[1] if len(net)==2 else net[2] if len(net)>2 else '') if net else ''
            pads.append((str(p[1]),*absolute(px,py),str(nn)))
        if ref:fps[ref]=dict(pos=(fx,fy),layer=ly[1] if ly and len(ly)>1 else '',pads=pads,library=str(f[1]))
        silk_items+=sum(1 for n in f if isinstance(n,list) and n[0] in ('fp_line','fp_arc','fp_rect','fp_circle','fp_poly') and on_silk(n))
        for t in _kids(f,'fp_text'):
            if on_silk(t) and not _kid(t,'hide') and len(t)>2:
                silk_items+=1;silk_texts.append(str(t[2]))
                at=_xy(_kid(t,'at'))
                if at:marks.append((str(t[2]),absolute(*at)))
        for pr in _kids(f,'property'):
            if on_silk(pr) and not _kid(pr,'hide') and len(pr)>2 and pr[2]:
                silk_items+=1;silk_texts.append(str(pr[2]))
                at=_xy(_kid(pr,'at'))
                if at and pr[1]!='Reference':marks.append((str(pr[2]),absolute(*at)))
    for s in _kids(pcb,'segment'):
        w=_kid(s,'width');widths.append(_num(w[1]) if w and len(w)>1 else 0.0)
    edge=(min(x for x,y in epts),min(y for x,y in epts),max(x for x,y in epts),max(y for x,y in epts)) if epts else None
    return dict(fps=fps,widths=widths,edge=edge,silk_items=silk_items,silk_texts=silk_texts,marks=marks)

def _num_clean(v):
    v=round(float(v),2)
    return int(v) if v.is_integer() else v
