from collections import Counter
from xml.etree import ElementTree as ET
import json, subprocess, re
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

def preview(cli,folder,review,kind):
    pdf=review/(kind+'.pdf')
    if kind=='sch':
        run(cli,folder,pdf,'sch','export','pdf','--exclude-drawing-sheet','Chase.kicad_sch')
    else:
        run(cli,folder,pdf,'pcb','export','pdf','--mode-single','--layers','F.Cu,B.Cu,F.Silkscreen,Edge.Cuts','Chase.kicad_pcb')
    with fitz.open(pdf) as doc:
        page=doc[0]
        if page.rect.width>1500 or page.rect.height>1500:raise ValueError('纸张过大')
        pix=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
        img=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        box=ImageChops.difference(img,Image.new('RGB',img.size,'white')).getbbox()
        if not box:return False
        x,y,r,b=box
        crop=fitz.Rect(max(0,x-24)/2,max(0,y-24)/2,(r+24)/2,(b+24)/2)
        scale=min(9,1600/max(crop.width,crop.height))
        dest=review/(kind+'.png')
        tmp=review/(kind+'.part.png')
        page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=crop,alpha=False).save(tmp)
        tmp.replace(dest)
        return True

def netlist(cli,folder,review):
    xml=review/'netlist.xml'
    run(cli,folder,xml,'sch','export','netlist','--format','kicadxml','Chase.kicad_sch')
    return check(ET.parse(xml).getroot())

def audit(cli,folder,review,state):
    result=netlist(cli,folder,review)
    state.update(result)
    erc,drc=review/'erc.json',review/'drc.json'
    run(cli,folder,erc,'sch','erc','--severity-all','--format','json','Chase.kicad_sch')
    ev=[v for s in json.loads(erc.read_bytes())['sheets'] for v in s['violations']]
    state['erc']=sum(v['severity']!='warning' for v in ev)
    run(cli,folder,drc,'pcb','drc','--refill-zones','--schematic-parity','--severity-all','--format','json','Chase.kicad_pcb')
    d=json.loads(drc.read_bytes())
    board=(folder/'Chase.kicad_pcb').read_text('utf-8')
    state.update(drc=sum(v['severity']!='warning' for v in d['violations']),
                 warns=sum(v['severity']=='warning' for v in ev+d['violations']),
                 open=len(d['unconnected_items']),parity=len(d['schematic_parity']),
                 footprints=len(re.findall(r'(?m)^\s*\(footprint\s+"',board)))
    state['passed']=bool(result['bom'] and result['wiring'] and state['footprints']==20 and
                         not any(state[k] for k in ['erc','drc','open','parity']))
