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
