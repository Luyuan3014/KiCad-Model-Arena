import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src'))
from judge import check,ET,VALUES
root=ET.fromstring('<export><components/><nets/></export>')
assert not check(root)['wiring']
for ref,v in VALUES.items():
    c=ET.SubElement(root.find('components'),'comp',ref=ref)
    ET.SubElement(c,'value').text=v
    ET.SubElement(c,'footprint').text='test'
groups=['U1.4 U1.8 U2.16 J1.1 C3.1 C4.1 C5.1 R1.1','J1.2 U1.1 U2.8 U2.13 C1.2 C2.2 C3.2 C4.2 C5.2 D1.1 D2.1 D3.1 D4.1 D5.1','R1.2 U1.7 R2.1','R2.2 C1.1 U1.6 U1.2','C2.1 U1.5','U1.3 U2.14','U2.15 U2.1','U2.3 R3.2','U2.2 R4.2','U2.4 R5.2','U2.7 R6.2','U2.10 R7.2','R3.1 D1.2','R4.1 D2.2','R5.1 D3.2','R6.1 D4.2','R7.1 D5.2','U2.5','U2.6','U2.9','U2.11','U2.12']
for group in groups:
    net=ET.SubElement(root.find('nets'),'net')
    for key in group.split():
        ref,pin=key.split('.')
        ET.SubElement(net,'node',ref=ref,pin=pin)
r=check(root)
assert r['wiring'] and r['nets']==17 and r['bom']
for ref in ('C3','R4','D2','C5','J1'):
    for node in root.findall(f".//node[@ref='{ref}']"):
        node.set('pin',str(3-int(node.get('pin'))))
    assert check(root)['wiring']==(ref in ('C3','R4'))
    for node in root.findall(f".//node[@ref='{ref}']"):
        node.set('pin',str(3-int(node.get('pin'))))
root.find(".//node[@ref='U2'][@pin='15']").set("pin","13")
assert not check(root)['wiring'] and check(root)['nets']==16
print('PASS')

# Automatic 100-point score: synthetic schematic/PCB/netlist fixtures in a temp folder.
import tempfile, shutil
from pathlib import Path
from judge import score, REFS20, GROUP_MAX

FP_SAMPLE={
 'U1':'Package_DIP:DIP-8_W7.62mm','U2':'Package_DIP:DIP-16_W7.62mm',
 'J1':'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
 'C1':'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm','C5':'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm'}
def fp_sample(ref):
    return FP_SAMPLE.get(ref,'LED_THT:LED_D3.0mm' if ref.startswith('D') else 'Resistor_SMD:R_0805_2012Metric')

SCH_POS={'U1':(60,60),'U2':(120,60),'J1':(25,140),'R1':(45,100),'R2':(45,120),
         'C1':(35,60),'C2':(35,80),'C3':(90,30),'C4':(135,30),'C5':(55,140)}
for i in range(1,6):SCH_POS[f'R{i+2}']=(165,30+15*(i-1));SCH_POS[f'D{i}']=(195,30+15*(i-1))

def write_design(base,hide_ref=None,overlap_text=False,moves=None,width=0.3,c3_fp=None):
    folder=base/'work';review=base/'review'
    folder.mkdir(parents=True,exist_ok=True);review.mkdir(parents=True,exist_ok=True)
    moves=moves or {}
    exp=ET.Element('export');comps=ET.SubElement(exp,'components');nets_el=ET.SubElement(exp,'nets')
    for ref in REFS20:
        c=ET.SubElement(comps,'comp',ref=ref)
        ET.SubElement(c,'value').text=VALUES[ref]
        ET.SubElement(c,'footprint').text=c3_fp if (ref=='C3' and c3_fp) else fp_sample(ref)
    for group in groups:
        net=ET.SubElement(nets_el,'net')
        for key in group.split():
            ref,pin=key.split('.')
            ET.SubElement(net,'node',ref=ref,pin=pin)
    (review/'netlist.xml').write_bytes(ET.tostring(exp,encoding='utf-8'))

    sch=['(kicad_sch (version 20261130) (paper "A4")']
    for ref in REFS20:
        x,y=moves.get(ref,SCH_POS[ref])
        hide=' (hide yes)' if ref==hide_ref else ''
        vy=58.3 if (overlap_text and ref=='R1') else y+2
        vx=60.5 if (overlap_text and ref=='R1') else x
        sch.append(f'''(symbol (lib_id "Device:T") (at {x} {y} 0)
 (property "Reference" "{ref}" (at {x} {y-2} 0){hide})
 (property "Value" "{VALUES[ref]}" (at {vx} {vy} 0))
 (property "Footprint" "{c3_fp if (ref=='C3' and c3_fp) else fp_sample(ref)}" (at {x} {y+4} 0)))''')
    for i in range(35):sch.append(f'(wire (pts (xy 10 {10+i}) (xy 30 {10+i})))')
    for i in range(5):sch.append(f'(no_connect (at {210+i} 150))')
    (folder/'Chase.kicad_sch').write_text(' '.join(sch)+')',encoding='utf-8')

    pcb=['(kicad_pcb (version 20261217) (gr_rect (start 100 80) (end 160 118) (layer "Edge.Cuts")) (gr_text "+5V" (at 102 82) (layer "F.SilkS"))']
    # D midpoints land on (110..150, 85) via pad 1/2 midpoint; J1 near left edge.
    pos={'U1':(110,100,0),'U2':(140,100,0),'J1':(103.5,90,0),
         'C3':(122,100,0),'C4':(152,100,0)}
    for i in range(1,6):pos[f'D{i}']=(100+10*i-1.27,85,0)
    others=[r for r in REFS20 if r not in pos]
    for j,ref in enumerate(others):pos[ref]=(105+(j%6)*8,112+(j//6)*4,0)
    for ref in REFS20:
        fx,fy,ang=pos[ref]
        use_legacy=(REFS20.index(ref)%2==1)
        at=f'(at {fx} {fy} {ang})' if use_legacy else f'(transform (translate {fx} {fy}) (rotate {ang}) (scale 1 1))'
        pads=[]
        if ref=='U1':pads=[('8',7.62,0,'+5V')]
        elif ref=='U2':pads=[('16',7.62,0,'+5V')]
        elif ref in ('C3','C4'):pads=[('1',0,0,'+5V'),('2',1.9,0,'GND')]
        elif ref.startswith('D'):pads=[('1',0,0,'GND'),('2',2.54,0,'SIG')]
        elif ref=='J1':pads=[('1',0,0,'+5V'),('2',0,2.54,'GND')]
        else:pads=[('1',0,0,'SIG')]
        pad_s=' '.join(f'(pad "{num}" thru_hole circle (at {px} {py}) (size 1.5 1.5) (net "{net}"))' for num,px,py,net in pads)
        pcb.append(f'''(footprint "lib:{ref}" (layer "F.Cu") {at}
 (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS"))
 (property "Value" "{VALUES[ref]}" (at 0 2 0) (layer "F.Fab")) {pad_s})''')
    for i in range(25):pcb.append(f'(segment (start 101 {81+i*0.2}) (end 105 {81+i*0.2}) (width {width}) (layer "F.Cu"))')
    (folder/'Chase.kicad_pcb').write_text(' '.join(pcb)+')',encoding='utf-8')
    st=dict(parts=20,footprints=20,nets=17,erc=0,drc=0,open=0,parity=0,bom=True,wiring=True,passed=True)
    return folder,review,st

with tempfile.TemporaryDirectory() as td:
    base=Path(td)
    folder,review,st=write_design(base)
    total,detail=score(folder,review,st)
    assert total==100 and len(detail)==16 and all(i['got']==i['max'] for i in detail),(total,detail)
    assert sum(i['max'] for i in detail)==100 and set(GROUP_MAX)=={i['group'] for i in detail}
    (review/'drc.json').write_text('{"violations":[{"type":"tracks_crossing","severity":"error"}]}',encoding='utf-8')
    assert score(folder,review,dict(st,drc=1,mode='standard'))[0]==88
    assert score(folder,review,dict(st,drc=1))[0]==96

    for kw,item_name,expected_total in [
        (dict(width=0.2),'走线与线宽',96),
        (dict(hide_ref='D1'),'标注清晰',96),
        (dict(overlap_text=True),'标注清晰',96),
        (dict(c3_fp='Capacitor_SMD:C_0603_1608Metric'),'型号与封装',99.5),
    ]:
        folder,review,st=write_design(base/'case',**kw)
        sc,det=score(folder,review,st)
        got=next(i['got'] for i in det if i['name']==item_name)
        assert got==(9.5 if item_name=='型号与封装' else 0) and sc==expected_total,(kw,sc,item_name,got)
        shutil.rmtree(base/'case')

    folder,review,st=write_design(base/'led',moves=None)
    # Shift D3 body by 1 mm in y: pad midpoint moves off 85 mm.
    txt=(folder/'Chase.kicad_pcb').read_text('utf-8')
    di=txt.index('(footprint "lib:D3"');dj=txt.index('(footprint',di+10)
    txt=txt[:di]+txt[di:dj].replace(' 85 ',' 86 ')+txt[dj:]
    (folder/'Chase.kicad_pcb').write_text(txt,encoding='utf-8')
    sc,det=score(folder,review,st)
    assert sc==96 and next(i['got'] for i in det if i['name']=='LED 定位')==0

    folder,review,st=write_design(base/'flow',moves={'U1':(125,75)})
    sc,det=score(folder,review,st)
    assert next(i['got'] for i in det if i['name']=='信号流向')==0 and sc==96,(sc,det)

    # Rotation sign check: C3 rotated +90 deg, pad at local (0,-5) must land at x=117 (not x=127).
    folder,review,st=write_design(base/'rot')
    ptxt=(folder/'Chase.kicad_pcb').read_text('utf-8')
    # Rebuild just C3 block explicitly with angle 90 and pad 1 local (0,-5) net +5V.
    start=ptxt.index('(footprint "lib:C3"')
    end=ptxt.index('(footprint',start+10)
    block='''(footprint "lib:C3" (layer "F.Cu") (at 122 100 90)
 (property "Reference" "C3" (at 0 -2 0) (layer "F.SilkS"))
 (pad "1" thru_hole circle (at 0 -5) (size 1.5 1.5) (net "+5V")))'''
    ptxt=ptxt[:start]+block+ptxt[end:]
    (folder/'Chase.kicad_pcb').write_text(ptxt,encoding='utf-8')
    sc,det=score(folder,review,st)
    assert next(i['got'] for i in det if i['name']=='去耦距离')==4,(sc,det)

    folder,review,st=write_design(base/'partial',width=0.3)
    st.update(drc=None,open=None,parity=None,erc=None)
    sc,det=score(folder,review,st)
    assert isinstance(sc,(int,float)) and sum(1 for i in det if i['group']=='验证' and i['got']==0)==3
    shutil.rmtree(folder)
    sc,det=score(folder,review,st)
    assert 0<=sc<=100 and len(det)==16

blank_sc,blank_items=score(ROOT/'task'/'Starter',Path('.nonexistent-review'),{})
assert blank_sc==0 and all(i['got']==0 for i in blank_items)
print('SCORE PASS')
