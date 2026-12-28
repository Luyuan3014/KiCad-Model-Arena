"""Offline synthetic tests for V2-03 batch 1: pin-based functional checks and five-step deduction."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

import judge
import judge_v2

ET = judge.ET

FP = {
    'U1': 'Package_DIP:DIP-8_W7.62mm',
    'U2': 'Package_DIP:DIP-16_W7.62mm',
    'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'C1': 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm',
    'C5': 'Capacitor_THT:CP_Radial_D5.0mm_P2.00mm',
}

BASE_GROUPS = [
    'J1.1 U1.4 U1.8 U2.16 R1.1 C3.1 C4.1 C5.1',
    'J1.2 U1.1 U2.8 U2.13 C1.2 C2.1 C3.2 C4.2 C5.2 D1.1 D2.1 D3.1 D4.1 D5.1',
    'R1.2 U1.7 R2.1',
    'R2.2 C1.1 U1.2 U1.6',
    'C2.2 U1.5',
    'U1.3 U2.14',
    'U2.1 U2.15',
    'U2.3 R3.1', 'R3.2 D1.2',
    'U2.2 R4.1', 'R4.2 D2.2',
    'U2.4 R5.1', 'R5.2 D3.2',
    'U2.7 R6.1', 'R6.2 D4.2',
    'U2.10 R7.1', 'R7.2 D5.2',
    'U2.5', 'U2.6', 'U2.9', 'U2.11', 'U2.12',
]


def fp_for(ref):
    if ref in FP:
        return FP[ref]
    if ref.startswith('D'):
        return 'LED_THT:LED_D3.0mm'
    return 'Resistor_SMD:R_0805_2012Metric'


def make_root(groups, namer=None, omit_names=False, omit_pins=(), extra_nodes=None):
    root = ET.Element('export')
    comps = ET.SubElement(root, 'components')
    for ref, val in judge_v2.CHASER_VALUES.items():
        c = ET.SubElement(comps, 'comp', ref=ref)
        ET.SubElement(c, 'value').text = val
        ET.SubElement(c, 'footprint').text = fp_for(ref)
    nets = ET.SubElement(root, 'nets')
    for i, group in enumerate(groups):
        tokens = [t for t in group.split() if t not in omit_pins]
        if extra_nodes and i in extra_nodes:
            tokens += list(extra_nodes[i])
        if not tokens:
            continue
        attrs = {}
        if not omit_names:
            attrs['name'] = namer(i, group) if namer else f'Net-{i}'
        net = ET.SubElement(nets, 'net', **attrs)
        for tok in tokens:
            ref, pin = tok.split('.')
            ET.SubElement(net, 'node', ref=ref, pin=pin)
    return root


def as_lists(groups):
    return [g.split() for g in groups]


def as_strings(lists):
    return [' '.join(g) for g in lists]


def move_pin(groups, pin, dest_idx):
    lists = as_lists(groups)
    for g in lists:
        if pin in g:
            g.remove(pin)
    lists[dest_idx].append(pin)
    return as_strings(lists)


def swap_pins(groups, a, b):
    lists = as_lists(groups)
    ia = ib = None
    for i, g in enumerate(lists):
        if a in g:
            ia = i
        if b in g:
            ib = i
    assert ia is not None and ib is not None and ia != ib
    lists[ia][lists[ia].index(a)] = b
    lists[ib][lists[ib].index(b)] = a
    return as_strings(lists)


def singleton_group(groups, pin):
    lists = [g for g in as_lists(groups) if g]
    for g in lists:
        if pin in g:
            g.remove(pin)
    return as_strings([g for g in lists if g] + [[pin]])


def by_rule(res):
    out = {}
    for r in res['rules']:
        for k in ('rule', 'name', 'expected', 'actual', 'status', 'ok', 'impact'):
            assert k in r and r[k] is not None, (k, r)
        assert r['status'] in ('pass', 'fail', 'unknown') and r['ok'] == (r['status'] == 'pass'), r
        out[r['rule']] = r
    return out


# Baseline synthetic fixture is topology-valid.
base_root = make_root(BASE_GROUPS)
net_base = judge_v2._chaser_netlist_check(base_root)
assert net_base['wiring'] and net_base['nets'] == 17 and net_base['bom']

# 1. Full pin connectivity passes all functional checks and five-step deduction.
res = judge_v2.check_functional(base_root)
assert res['available'] is True and res['matched_nets'] == 17 and res['netlist_check']['wiring'] is True
rules = by_rule(res)
assert len(rules) == 11, list(rules)
assert all(r['status'] == 'pass' for r in rules.values()), {k: (r['status'], r['actual']) for k, r in rules.items()}
assert res['core_status'] == 'pass'
assert res['cycle']['status'] == 'pass' and res['cycle']['ok'] is True
assert res['cycle']['sequence'] == ['D1', 'D2', 'D3', 'D4', 'D5']
assert res['cycle']['sequence'][0] and res['cycle']['scope_note']
assert len(res['pin_net']) == 60 and res['pin_net']['U2.1'] == res['pin_net']['U2.15']

# 2. Nonpolar two-pin parts may swap pins; net names must not affect any result.
nonpolar_flipped = []
for g in as_lists(BASE_GROUPS):
    ng = []
    for t in g:
        ref, pin = t.split('.')
        if ref.startswith('R') or ref in ('C2', 'C3', 'C4'):
            t = f'{ref}.{3 - int(pin)}'
        ng.append(t)
    nonpolar_flipped.append(' '.join(ng))
res_np = judge_v2.check_functional(make_root(nonpolar_flipped))
assert all(r['status'] == 'pass' for r in by_rule(res_np).values()), by_rule(res_np)
assert res_np['cycle']['status'] == 'pass'

misnamed = judge_v2.check_functional(make_root(
    BASE_GROUPS,
    namer=lambda i, g: ('+5V_FAKE' if i == 1 else 'GND_FAKE' if i == 0 else f'RESET_{i}' if i == 5 else f'任意标签{i}'),
))
assert [r['status'] for r in misnamed['rules']] == [r['status'] for r in res['rules']]
assert misnamed['cycle']['sequence'] == res['cycle']['sequence']
no_names = judge_v2.check_functional(make_root(BASE_GROUPS, omit_names=True))
assert no_names['cycle']['status'] == 'pass' and no_names['matched_nets'] == 17

# 3. B-style topology: RESET (U2.15) grounded, Q5 (U2.1) left unconnected, other 4017 branches intact.
b_groups = move_pin(BASE_GROUPS, 'U2.15', 1)
net_b = judge_v2._chaser_netlist_check(make_root(b_groups))
assert not net_b['wiring'] and net_b['nets'] == 15
res_b = judge_v2.check_functional(make_root(b_groups))
rb = by_rule(res_b)
assert rb['enable_ground']['status'] == 'pass'
assert rb['timer_network']['status'] == 'pass' and rb['clock_link']['status'] == 'pass'
assert all(rb[f'output_{i}']['status'] == 'pass' for i in range(1, 6))
assert rb['reset_feedback']['status'] == 'fail' and rb['reset_feedback']['ok'] is False
assert 'U2.1' in rb['reset_feedback']['actual'] and 'U2.15' in rb['reset_feedback']['actual']
assert ('未连通' in rb['reset_feedback']['actual'] or '未接' in rb['reset_feedback']['actual'])
assert res_b['cycle']['status'] == 'fail' and res_b['core_status'] == 'fail'
assert len(res_b['cycle']['sequence']) == 10, res_b['cycle']
assert res_b['cycle']['sequence'][:5] == ['D1', 'D2', 'D3', 'D4', 'D5']
assert set(res_b['cycle']['sequence'][5:]) == {'无灯亮'}, res_b['cycle']
exp_b = res_b['cycle']['explanation']
assert 'ERC' in exp_b and ('10' in exp_b or '十' in exp_b) and ('Q5' in exp_b or 'U2.1' in exp_b), exp_b

# 4. Unknown evidence/topology is separated from proven failures.
none_res = judge_v2.check_functional(None)
assert none_res['available'] is False and none_res['matched_nets'] == 0
assert all(r['status'] == 'unknown' and not r['ok'] for r in none_res['rules'])
assert none_res['cycle']['status'] == 'unknown' and none_res['core_status'] == 'unknown'

floating_en = singleton_group(BASE_GROUPS, 'U2.13')
ren = judge_v2.check_functional(make_root(floating_en))
assert by_rule(ren)['enable_ground']['status'] == 'fail'  # proven not tied to ground net
assert ren['cycle']['status'] == 'unknown' and '无法推断' in ren['cycle']['explanation']

floating_rst = singleton_group(BASE_GROUPS, 'U2.15')
rst_res = judge_v2.check_functional(make_root(floating_rst))
assert by_rule(rst_res)['reset_feedback']['status'] == 'fail'
assert rst_res['cycle']['status'] == 'unknown' and '无法推断' in rst_res['cycle']['explanation']

weird_rst = move_pin(BASE_GROUPS, 'U2.15', 17)  # U2.15 tied to NC pin U2.5 instead of rail or Q5
res_wr = judge_v2.check_functional(make_root(weird_rst))
assert by_rule(res_wr)['reset_feedback']['status'] == 'fail'
assert res_wr['cycle']['status'] == 'unknown' and '无法推断' in res_wr['cycle']['explanation']

dup_root = make_root(BASE_GROUPS)
for net in dup_root.findall('nets/net'):
    pins = [n.get('pin') for n in net.findall('node') if n.get('ref') == 'U2']
    if '1' in pins:
        ET.SubElement(net, 'node', ref='U2', pin='14')  # U2.14 also belongs to another net
        break
res_dup = judge_v2.check_functional(dup_root)
assert by_rule(res_dup)['clock_link']['status'] == 'unknown', by_rule(res_dup)['clock_link']

# 5. Polarity and power faults are proven failures.
res_c1 = judge_v2.check_functional(make_root(swap_pins(BASE_GROUPS, 'C1.1', 'C1.2')))
assert by_rule(res_c1)['timer_network']['status'] == 'fail'
assert by_rule(res_c1)['supply_rails']['status'] == 'fail'

res_d1 = judge_v2.check_functional(make_root(swap_pins(BASE_GROUPS, 'D1.1', 'D1.2')))
r_d1 = by_rule(res_d1)
assert r_d1['output_1']['status'] == 'fail' and r_d1['output_2']['status'] == 'pass'
assert res_d1['cycle']['status'] == 'fail'

res_j1 = judge_v2.check_functional(make_root(swap_pins(BASE_GROUPS, 'J1.1', 'J1.2')))
assert by_rule(res_j1)['supply_rails']['status'] == 'fail'

ps_short_groups = as_lists(BASE_GROUPS)
ps_short_groups[0].remove('J1.1')
ps_short_groups[1].append('J1.1')
res_ps = judge_v2.check_functional(make_root(as_strings(ps_short_groups)))
assert by_rule(res_ps)['supply_rails']['status'] == 'fail'
assert res_ps['pin_net']['J1.1'] == res_ps['pin_net']['J1.2'] is not None

# 6. Timer node short, clock tied to ground, and omitted pin in netlist.
tim_idx = next(i for i, g in enumerate(BASE_GROUPS) if 'U1.2' in g.split())
merged_tim = move_pin(BASE_GROUPS, 'R1.2', tim_idx)
assert by_rule(judge_v2.check_functional(make_root(merged_tim)))['timer_network']['status'] == 'fail'

gnd_idx = 1
clk_gnd = move_pin(BASE_GROUPS, 'U1.3', gnd_idx)
clk_gnd = move_pin(clk_gnd, 'U2.14', gnd_idx)
res_clk = judge_v2.check_functional(make_root(clk_gnd))
assert by_rule(res_clk)['clock_link']['status'] == 'fail'
assert res_clk['cycle']['status'] == 'fail'

res_omit = judge_v2.check_functional(make_root(BASE_GROUPS, omit_pins=('U2.14',)))
r_omit = by_rule(res_omit)['clock_link']
assert r_omit['status'] == 'fail' and 'U2.14' in r_omit['actual']

# 7. Merging valid nets: Q outputs tied to VCC/GND or shorting their series resistor are proven cycle failures.
active_idx = [i for i, g in enumerate(BASE_GROUPS) if len(g.split()) > 1]
assert len(active_idx) == 17
from itertools import combinations
for i, j in combinations(active_idx, 2):
    lists = [g.split() for g in BASE_GROUPS]
    lists[i].extend(lists[j])
    merged_groups = as_strings([g for k, g in enumerate(lists) if k != j and g])
    m_res = judge_v2.check_functional(make_root(merged_groups))
    assert m_res['core_status'] != 'pass' and m_res['cycle']['status'] != 'pass', (i, j, m_res)

vcc_idx, gnd_idx = 0, 1
q_pins = (3, 2, 4, 7, 10)
for ch, q_pin in enumerate(q_pins, 1):
    q_net_idx = next(i for i, g in enumerate(BASE_GROUPS) if f'U2.{q_pin}' in g.split())
    an_pin = f'D{ch}.2'
    an_net_idx = next(i for i, g in enumerate(BASE_GROUPS) if an_pin in g.split())

    r_vcc = judge_v2.check_functional(make_root(move_pin(BASE_GROUPS, f'U2.{q_pin}', vcc_idx)))
    assert by_rule(r_vcc)[f'output_{ch}']['status'] == 'fail'
    assert r_vcc['core_status'] == 'fail' and r_vcc['cycle']['status'] == 'fail'
    assert '电源' in r_vcc['cycle']['explanation'] and f'U2.{q_pin}' in r_vcc['cycle']['explanation']

    r_gnd = judge_v2.check_functional(make_root(move_pin(BASE_GROUPS, f'U2.{q_pin}', gnd_idx)))
    assert by_rule(r_gnd)[f'output_{ch}']['status'] == 'fail'
    assert r_gnd['core_status'] == 'fail' and r_gnd['cycle']['status'] == 'fail'
    assert ('地' in r_gnd['cycle']['explanation'] or 'GND' in r_gnd['cycle']['explanation'])
    assert f'U2.{q_pin}' in r_gnd['cycle']['explanation']

    # Merge the whole Q output net into the LED anode net -> series resistor bypassed.
    lists = [g.split() for g in BASE_GROUPS]
    lists[an_net_idx].extend(lists[q_net_idx])
    short_r_groups = as_strings([g for k, g in enumerate(lists) if k != q_net_idx and g])
    r_short = judge_v2.check_functional(make_root(short_r_groups))
    assert by_rule(r_short)[f'output_{ch}']['status'] == 'fail'
    assert r_short['core_status'] == 'fail' and r_short['cycle']['status'] == 'fail'
    assert f'R{ch + 2}' in r_short['cycle']['explanation'] and '短接' in r_short['cycle']['explanation']

# 8. Self-contradictory pin nodes (duplicate ownership in XML) make evidence unknown, never proven fail.
for conflict_pin in ('R1.1', 'R4.2', 'C1.1', 'U1.6'):
    c_root = make_root(BASE_GROUPS)
    gnd_net = c_root.findall('nets/net')[1]
    ref_name, p_num = conflict_pin.split('.')
    ET.SubElement(gnd_net, 'node', ref=ref_name, pin=p_num)
    c_res = judge_v2.check_functional(c_root)
    assert c_res['core_status'] == 'unknown', (conflict_pin, c_res['core_status'], c_res['rules'])
    assert c_res['cycle']['status'] == 'unknown', (conflict_pin, c_res['cycle'])
    assert '确证' not in c_res['cycle']['explanation'], c_res['cycle']['explanation']
    failed_rules = [r['rule'] for r in c_res['rules'] if r['status'] == 'fail']
    assert not failed_rules, (conflict_pin, failed_rules)

print('PASS')
