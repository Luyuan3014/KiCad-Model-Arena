"""Unified score_version=2 judges for all seven engineering tasks."""
from collections import Counter
from pathlib import Path
import json, math, re, subprocess, sys
import judge

SCOPE_NOTE = '仅验证指定电路的网表连接与逻辑推演，未进行 SPICE 仿真或实物验证'
REFS20 = ['U1', 'U2', 'J1'] + [f'R{i}' for i in range(1, 8)] + [f'C{i}' for i in range(1, 6)] + [f'D{i}' for i in range(1, 6)]
CHASER_VALUES = dict(U1='TLC555CP', U2='CD4017BE', J1='POWER', R1='10k', R2='33k', C1='4.7u',
                     C2='10n', C3='100n', C4='100n', C5='10u')
CHASER_NETS = [
    'J1.1 U1.4 U1.8 U2.16 R1 C3 C4 C5.1',
    'J1.2 U1.1 U2.8 U2.13 C1.2 C2 C3 C4 C5.2 D1.1 D2.1 D3.1 D4.1 D5.1',
    'U1.7 R1 R2', 'U1.2 U1.6 R2 C1.1', 'U1.5 C2', 'U1.3 U2.14', 'U2.1 U2.15',
]
for _i, _pin in enumerate((3, 2, 4, 7, 10), 1):
    CHASER_VALUES[f'R{_i + 2}'] = '2.2k'
    CHASER_VALUES[f'D{_i}'] = 'RED'
    CHASER_NETS.extend([f'U2.{_pin} R{_i + 2}', f'R{_i + 2} D{_i}.2'])
CHASER_NC = {'U2.' + str(i) for i in (5, 6, 9, 11, 12)}
CHASER_NONPOLAR = frozenset(r for r in REFS20 if r.startswith('R') or r in ('C2', 'C3', 'C4'))
CHASER_EXPECTED = Counter(tuple(sorted(group.split())) for group in CHASER_NETS)
CHASER_PINS = Counter(f'{ref}.{n + 1}' for ref in CHASER_VALUES
                      for n in range({'U1': 8, 'U2': 16}.get(ref, 2)) if f'{ref}.{n + 1}' not in CHASER_NC)
FP_PATTERNS = {'U1': r'DIP-8(?!\d)', 'U2': r'DIP-16(?!\d)', 'J1': r'PinHeader.*1x0?2',
               'C1': r'D5(?:\.0)?mm', 'C5': r'D5(?:\.0)?mm'}
ALL_TARGET_PINS = tuple(
    f'{ref}.{num}'
    for ref in REFS20
    for num in range(1, {'U1': 8, 'U2': 16}.get(ref, 2) + 1)
)
CD4017_SEQUENCE = tuple(zip(
    ('Q0', 'Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7', 'Q8', 'Q9'),
    (3, 2, 4, 7, 10, 1, 5, 6, 9, 11),
))
Q_OUTPUT_PINS = tuple(pin for _, pin in CD4017_SEQUENCE)
EXPECTED_CYCLE_SEQUENCE = ['D1', 'D2', 'D3', 'D4', 'D5']


def _chaser_footprint_ok(ref, fp):
    fp = fp or ''
    if ref.startswith('R') or ref in ('C2', 'C3', 'C4'):
        return '0805' in fp
    if ref.startswith('D'):
        return bool(re.search(r'LED.*3(?:\.0)?mm', fp, re.I))
    return bool(re.search(FP_PATTERNS.get(ref, r'$^'), fp, re.I))


def _netlist_components(root):
    comps = root.findall('components/comp')
    bom, seen = {}, Counter()
    for c in comps:
        ref = c.get('ref') or ''
        seen[ref] += 1
        if ref and ref not in bom:
            bom[ref] = (c.findtext('value') or '', (c.findtext('footprint') or '').strip())
    duplicates = sorted(ref for ref, count in seen.items() if ref and count > 1)
    if seen.get('', 0):
        duplicates.append('')
    return bom, duplicates, len(comps)


def _netlist_bom(root):
    return _netlist_components(root)[0]


def _chaser_netlist_check(root):
    parts = root.findall('components/comp')
    bom, duplicates, comp_count = _netlist_components(root)
    values = sum(bom.get(k) == v for k, v in CHASER_VALUES.items())
    groups, pins = Counter(), Counter()
    for net in root.findall('nets/net'):
        group = []
        for node in net.findall('node'):
            ref = node.get('ref') or ''
            pin = node.get('pin') or ''
            if ref.startswith('#'):
                continue
            pin_key = ref + '.' + pin
            if pin_key not in CHASER_NC:
                pins[pin_key] += 1
            group.append(ref if ref in CHASER_NONPOLAR else pin_key)
        if not group or len(group) == 1 and group[0] in CHASER_NC:
            continue
        groups[tuple(sorted(group))] += 1
    return dict(parts=comp_count, values=values, nets=(CHASER_EXPECTED & groups).total(),
                wiring=(not duplicates and pins == CHASER_PINS and groups == CHASER_EXPECTED),
                bom=(not duplicates and comp_count == 20 and set(bom) == set(CHASER_VALUES)
                     and all(v == CHASER_VALUES[r] and fp for r, (v, fp) in bom.items())),
                duplicates=duplicates,
                missing=[' '.join(g) for g in (CHASER_EXPECTED - groups).elements()])


def _canon_token(token, nonpolar=CHASER_NONPOLAR):
    ref = token.split('.', 1)[0]
    if ref in nonpolar:
        return ref
    return token


def _expected_counter(group_text, nonpolar=CHASER_NONPOLAR):
    return Counter(_canon_token(tok, nonpolar) for tok in group_text.split())


def _yn(flag):
    return '是' if flag else '否'


class _PinIndex:
    """Maps every physical pin to an internal net id (n0, n1, ...), never keyed by net name."""

    def __init__(self, root, all_pins=None, nonpolar=CHASER_NONPOLAR, nc_pins=()):
        self.all_pins = tuple(ALL_TARGET_PINS if all_pins is None else all_pins)
        self.nonpolar = frozenset(CHASER_NONPOLAR if nonpolar is None else nonpolar)
        self.nc_pins = frozenset(nc_pins)
        self.pin_net = {pin: None for pin in self.all_pins}
        self.pin_records = Counter()
        self.pin_net_ids = {}
        self.net_pins = {}
        self.malformed = False
        for net_idx, net in enumerate(root.findall('nets/net')):
            net_id = f'n{net_idx}'
            members = []
            for node in net.findall('node'):
                ref = node.get('ref') or ''
                pin_num = node.get('pin')
                if ref.startswith('#'):
                    continue
                if not ref or pin_num is None or pin_num == '':
                    self.malformed = True
                    continue
                pin_key = f'{ref}.{pin_num}'
                members.append(pin_key)
                self.pin_records[pin_key] += 1
                self.pin_net_ids.setdefault(pin_key, []).append(net_id)
                if pin_key in self.pin_net:
                    self.pin_net[pin_key] = net_id
            if members:
                self.net_pins[net_id] = sorted(set(members))
        self.ambiguous_pins = {pin for pin, nets in self.pin_net_ids.items() if len(nets) > 1}

    def members(self, net_id):
        return self.net_pins.get(net_id, []) if net_id is not None else []

    def net_of(self, pin):
        if pin in self.ambiguous_pins:
            return None
        return self.pin_net.get(pin)

    def has_ambiguous(self, pins):
        return any(pin in self.ambiguous_pins for pin in pins)

    def tokens(self, net_id):
        return Counter(_canon_token(member, self.nonpolar) for member in self.members(net_id))

    def describe(self, pin):
        if pin in self.ambiguous_pins:
            return f'{pin} 在网表中重复出现/归属冲突'
        net_id = self.pin_net.get(pin)
        if net_id is None:
            return f'{pin} 未出现在任何网表网络中'
        members = self.members(net_id)
        if len(members) <= 1:
            return f'{pin} 单独成网（仅 {pin}，未连其他引脚）'
        shown = ', '.join(members[:18]) + (' …' if len(members) > 18 else '')
        return f'{pin} 所在网络[{len(members)}脚]: {shown}'


def _bridge_ok(idx, ref, net_a, net_b):
    if net_a is None or net_b is None or net_a == net_b:
        return False
    first = idx.net_of(f'{ref}.1')
    second = idx.net_of(f'{ref}.2')
    return (first == net_a and second == net_b) or (first == net_b and second == net_a)


def _one_pin_on(idx, ref, net_id):
    if net_id is None:
        return False
    return idx.net_of(f'{ref}.1') == net_id or idx.net_of(f'{ref}.2') == net_id


def _make_rule(rule_id, name, expected, actual, status, impact, core, bucket):
    return dict(
        rule=rule_id, name=name, expected=expected, actual=actual,
        status=status, ok=status == 'pass', impact=impact, core=core, bucket=bucket,
    )


def _ambiguous_actual(idx, pins):
    bad = [p for p in pins if p in idx.ambiguous_pins]
    if not bad:
        return None
    return '网表节点归属冲突，无法确认唯一网络: ' + ', '.join(bad)


def _supply_rule(idx):
    relevant = ('J1.1', 'J1.2', 'U1.4', 'U1.8', 'U2.16', 'C5.1', 'U1.1', 'U2.8',
                'C1.2', 'C5.2', 'C3.1', 'C3.2', 'C4.1', 'C4.2', 'R1.1', 'R1.2')
    expected = ('J1.1(+5V) 与 J1.2(GND) 分网且非孤立；U1.4、U1.8、U2.16、C5.1 正极接 J1.1 电源轨；'
                'U1.1、U2.8、C1.2 负极、C5.2 负极接 J1.2 地轨；C3、C4 跨接两轨；R1 一端接电源轨')
    impact = '供电轨、地轨或电源去耦/输入极性连接错误会使电路无法供电、复位异常或电容反接'
    amb = _ambiguous_actual(idx, relevant)
    n_vcc, n_gnd = idx.net_of('J1.1'), idx.net_of('J1.2')
    rails_ok = (n_vcc is not None and n_gnd is not None and n_vcc != n_gnd
                and len(idx.members(n_vcc)) > 1 and len(idx.members(n_gnd)) > 1)
    vcc_missing = [p for p in ('U1.4', 'U1.8', 'U2.16', 'C5.1') if n_vcc is None or idx.net_of(p) != n_vcc]
    gnd_missing = [p for p in ('U1.1', 'U2.8', 'C1.2', 'C5.2') if n_gnd is None or idx.net_of(p) != n_gnd]
    c3_ok = _bridge_ok(idx, 'C3', n_vcc, n_gnd)
    c4_ok = _bridge_ok(idx, 'C4', n_vcc, n_gnd)
    r1_sup = _one_pin_on(idx, 'R1', n_vcc)
    ok = rails_ok and not vcc_missing and not gnd_missing and c3_ok and c4_ok and r1_sup
    actual = amb or (
        f'J1.1: {idx.describe("J1.1")}；J1.2: {idx.describe("J1.2")}；两轨独立有效={_yn(rails_ok)}；'
        f'电源轨缺接脚={vcc_missing or "无"}；地轨缺接脚={gnd_missing or "无"}；'
        f'C3/C4跨接两轨={_yn(c3_ok and c4_ok)}；R1一端接电源轨={_yn(r1_sup)}'
    )
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule('supply_rails', '供电与电源地/极性连接', expected, actual, status, impact, True, 'power')


def _timer_rule(idx):
    relevant = ('J1.1', 'J1.2', 'U1.2', 'U1.5', 'U1.6', 'U1.7',
                'R1.1', 'R1.2', 'R2.1', 'R2.2', 'C1.1', 'C1.2', 'C2.1', 'C2.2')
    expected = ('U1.2(TRIG)、U1.6(THRES)、C1.1 正极同网（定时节点）；U1.7 与 R1、R2 各一端同网（放电节点）；'
                'R1 另一端接电源轨、R2 另一端接定时节点；C1.2 接地轨；U1.5(CTRL) 经 C2 接地轨；各节点独立')
    impact = '555 定时回路或 C1/C2 连接错误会破坏约 4 Hz 无稳态振荡，时钟周期不成立'
    amb = _ambiguous_actual(idx, relevant)
    n_vcc, n_gnd = idx.net_of('J1.1'), idx.net_of('J1.2')
    n_disch, n_tim, n_ctrl = idx.net_of('U1.7'), idx.net_of('U1.2'), idx.net_of('U1.5')
    nets = (n_vcc, n_gnd, n_disch, n_tim, n_ctrl)
    distinct_ok = None not in nets and len(set(nets)) == 5
    tim_pins_ok = n_tim is not None and idx.net_of('U1.6') == n_tim and idx.net_of('C1.1') == n_tim
    r1_ok = _bridge_ok(idx, 'R1', n_vcc, n_disch)
    r2_ok = _bridge_ok(idx, 'R2', n_disch, n_tim)
    c1_neg_ok = n_gnd is not None and idx.net_of('C1.2') == n_gnd
    c2_ok = _bridge_ok(idx, 'C2', n_ctrl, n_gnd)
    groups_ok = (
        n_disch is not None and idx.tokens(n_disch) == _expected_counter(CHASER_NETS[2])
        and n_tim is not None and idx.tokens(n_tim) == _expected_counter(CHASER_NETS[3])
        and n_ctrl is not None and idx.tokens(n_ctrl) == _expected_counter(CHASER_NETS[4])
    )
    ok = distinct_ok and tim_pins_ok and r1_ok and r2_ok and c1_neg_ok and c2_ok and groups_ok
    actual = amb or (
        f'U1.7 网络引脚={idx.members(n_disch) or "未接"}；定时节点引脚={idx.members(n_tim) or "未接"}；'
        f'U1.5 网络引脚={idx.members(n_ctrl) or "未接"}；五节点互异={_yn(distinct_ok)}；'
        f'U1.2/U1.6/C1.1同网={_yn(tim_pins_ok)}；R1/R2桥接={_yn(r1_ok)}/{_yn(r2_ok)}；'
        f'C1.2接地轨={_yn(c1_neg_ok)}；C2跨接U1.5与地轨={_yn(c2_ok)}；定时三网组成精确={_yn(groups_ok)}'
    )
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule('timer_network', '555 定时网络与定时电容极性', expected, actual, status, impact, True, 'timer_clock')


def _clock_rule(idx):
    relevant = ('U1.3', 'U2.14')
    expected = f'U1.3(OUT) 与 U2.14(CLK) 同网且独立成网（期望引脚组 {CHASER_NETS[5]}）'
    impact = '555 输出未独立连接 4017 时钟输入，计数器无法按节拍推进'
    amb = _ambiguous_actual(idx, relevant)
    n_out, n_clk = idx.net_of('U1.3'), idx.net_of('U2.14')
    same = n_out is not None and n_clk == n_out
    exact = n_clk is not None and idx.tokens(n_clk) == _expected_counter(CHASER_NETS[5])
    ok = same and exact
    actual = amb or (f'U1.3: {idx.describe("U1.3")}；U2.14: {idx.describe("U2.14")}；'
                     f'两者同网={_yn(same)}；时钟网组成精确={_yn(exact)}')
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule('clock_link', '时钟连接 U1.3→U2.14', expected, actual, status, impact, True, 'timer_clock')


def _enable_rule(idx):
    relevant = ('U2.13', 'J1.2', 'J1.1')
    expected = 'U2.13（4017 计数禁止端，低电平有效）接至 J1.2 地轨，且不与 J1.1 电源轨同网'
    impact = '计数禁止端未拉低时 4017 可能被禁止计数，无法连续推进'
    amb = _ambiguous_actual(idx, relevant)
    n_en, n_gnd, n_vcc = idx.net_of('U2.13'), idx.net_of('J1.2'), idx.net_of('J1.1')
    ok = n_en is not None and n_gnd is not None and n_en == n_gnd and n_en != n_vcc
    actual = amb or f'U2.13: {idx.describe("U2.13")}；接至 J1.2 地轨且非电源轨={_yn(ok)}'
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule('enable_ground', '计数使能 U2.13 接地', expected, actual, status, impact, True, 'reset_enable')


def _reset_rule(idx):
    relevant = ('U2.1', 'U2.15')
    expected = f'Q5(U2.1) 与 RESET(U2.15) 同网且独立成网（期望引脚组 {CHASER_NETS[6]}），不接地也不接电源'
    impact = 'Q5 未反馈到 RESET 时 4017 不在 Q5 后复位回 Q0，不能形成 D1–D5 五拍自动循环'
    amb = _ambiguous_actual(idx, relevant)
    n_q5, n_rst = idx.net_of('U2.1'), idx.net_of('U2.15')
    same = n_q5 is not None and n_q5 == n_rst
    exact = n_rst is not None and idx.tokens(n_rst) == _expected_counter(CHASER_NETS[6])
    ok = same and exact
    conn = 'U2.1 与 U2.15 已连通' if same else 'U2.1 与 U2.15 未连通（连接缺失）'
    actual = amb or f'{conn}；U2.1侧: {idx.describe("U2.1")}；U2.15侧: {idx.describe("U2.15")}；反馈网组成精确={_yn(exact)}'
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule('reset_feedback', 'Q5 复位反馈 U2.1→U2.15', expected, actual, status, impact, True, 'reset_enable')


def _output_rule(idx, channel):
    q_pin = (3, 2, 4, 7, 10)[channel - 1]
    r_ref = f'R{channel + 2}'
    led = f'D{channel}'
    out_pin, an_pin, cat_pin = f'U2.{q_pin}', f'{led}.2', f'{led}.1'
    relevant = (out_pin, an_pin, cat_pin, f'{r_ref}.1', f'{r_ref}.2', 'J1.1', 'J1.2')
    expected = (f'U2.{q_pin}(Q{channel - 1}) 经 {r_ref} 限流接到 {an_pin}(阳极)，{cat_pin}(阴极) 接地轨；'
                '输出网与阳极网分离、不碰电源/地且不与其它支路混接')
    impact = f'第 {channel} 路限流/LED 极性/回路错误，影响 D{channel} 点亮及 D1→D5 顺序'
    amb = _ambiguous_actual(idx, relevant)
    n_q, n_an, n_cat = idx.net_of(out_pin), idx.net_of(an_pin), idx.net_of(cat_pin)
    n_gnd, n_vcc = idx.net_of('J1.2'), idx.net_of('J1.1')
    bridge = _bridge_ok(idx, r_ref, n_q, n_an)
    cat_ok = n_cat is not None and n_cat == n_gnd
    isolated = (None not in (n_q, n_an, n_gnd, n_vcc) and n_q != n_an
                and n_q not in (n_gnd, n_vcc) and n_an not in (n_gnd, n_vcc))
    q_grp = n_q is not None and idx.tokens(n_q) == _expected_counter(f'{out_pin} {r_ref}')
    an_grp = n_an is not None and idx.tokens(n_an) == _expected_counter(f'{r_ref} {an_pin}')
    ok = bridge and cat_ok and isolated and q_grp and an_grp
    actual = amb or (
        f'U2.{q_pin} 输出网={idx.members(n_q) or "未接"}；{an_pin} 阳极网={idx.members(n_an) or "未接"}；'
        f'{r_ref}桥接输出与阳极={_yn(bridge)}；{cat_pin}阴极接地轨={_yn(cat_ok)}；'
        f'不碰电源地且支路互斥={_yn(isolated)}；两网组成精确={_yn(q_grp and an_grp)}'
    )
    status = 'unknown' if amb else ('pass' if ok else 'fail')
    return _make_rule(f'output_{channel}', f'输出支路 D{channel}（Q{channel - 1}）',
                      expected, actual, status, impact, True, f'output_{channel}')


def _cycle_unknown(explanation):
    return dict(status='unknown', ok=False, sequence=[], expected_sequence='D1→D2→D3→D4→D5→D1',
                explanation=explanation, scope_note=SCOPE_NOTE)


def _cycle_fail(explanation, sequence):
    return dict(status='fail', ok=False, sequence=sequence, expected_sequence='D1→D2→D3→D4→D5→D1',
                explanation=explanation, scope_note=SCOPE_NOTE)


def _trace_led_drivers(idx, led_index, n_gnd, n_vcc):
    """Returns (drivers_set, status, note) where status is 'ok', 'fail' or 'unknown' for light tracing."""
    an_pin, cat_pin = f'D{led_index}.2', f'D{led_index}.1'
    n_an, n_cat = idx.net_of(an_pin), idx.net_of(cat_pin)
    if n_cat is None or idx.members(n_cat) == [cat_pin]:
        return set(), 'unknown', f'{cat_pin} 阴极悬空，无法推断导通状态'
    if n_cat != n_gnd:
        return set(), 'fail', f'{cat_pin} 阴极未接地轨（{idx.describe(cat_pin)}）'
    if n_an is None or n_an == n_gnd:
        return set(), 'fail', f'{an_pin} 阳极未接有效驱动或接地'
    drivers = set()
    for q_pin in Q_OUTPUT_PINS:
        q_key = f'U2.{q_pin}'
        if idx.net_of(q_key) == n_an:
            drivers.add(q_pin)
    for r_num in range(3, 8):
        r_ref = f'R{r_num}'
        for pin_num in (1, 2):
            p_key = f'{r_ref}.{pin_num}'
            if idx.net_of(p_key) == n_an:
                other_net = idx.net_of(f'{r_ref}.{3 - pin_num}')
                if other_net is not None and other_net not in (n_gnd, n_vcc):
                    for q_pin in Q_OUTPUT_PINS:
                        if idx.net_of(f'U2.{q_pin}') == other_net:
                            drivers.add(q_pin)
    if n_an == n_vcc:
        drivers.add('VCC_DIRECT')
    return drivers, 'ok', ''


def _deduce_cycle(idx, rules_by_id):
    if idx.ambiguous_pins:
        return _cycle_unknown('网表中部分引脚存在重复节点或归属冲突，连接证据自相矛盾，无法推断五步循环')

    n_vcc, n_gnd = idx.net_of('J1.1'), idx.net_of('J1.2')
    if n_vcc is None or n_gnd is None:
        return _cycle_fail('电源 J1.1 或地 J1.2 未接入网表网络，无法形成供电回路', [])
    if n_vcc == n_gnd:
        return _cycle_fail('J1.1 电源轨与 J1.2 地轨同网短接，供电异常，不能实现五步循环', [])

    n_clk = idx.net_of('U2.14')
    if n_clk is None:
        return _cycle_fail('U2.14 时钟脚未出现在任何网络，无推进时钟', [])
    if n_clk == n_gnd or n_clk == n_vcc:
        return _cycle_fail('U2.14 时钟被固定在 GND 或电源电平，无翻转时钟沿', [])
    if len(idx.members(n_clk)) <= 1:
        return _cycle_fail('U2.14 时钟脚单独成网悬空，未接时钟驱动', [])
    if rules_by_id['clock_link']['status'] != 'pass':
        if rules_by_id['clock_link']['status'] == 'unknown':
            return _cycle_unknown('时钟引脚连接证据不完整或冲突，无法推断有效时钟')
        if idx.net_of('U1.3') == n_clk:
            return _cycle_fail(f'时钟网确证混入其它引脚（{idx.members(n_clk)}），独立时钟驱动被破坏，不能实现五步循环', [])
        return _cycle_unknown(f'U2.14 未由已识别的 U1.3 输出驱动（当前网络引脚={idx.members(n_clk)}），时钟来源拓扑无法推断')
    if rules_by_id['timer_network']['status'] != 'pass':
        if rules_by_id['timer_network']['status'] == 'unknown':
            return _cycle_unknown('555 定时网络引脚证据存在冲突，无法推断定时回路状态')
        return _cycle_fail('555 定时网络引脚规则确证失败（定时回路断线、短接或极性错误），不能实现五步循环', [])

    n_en = idx.net_of('U2.13')
    if n_en is None or idx.members(n_en) == ['U2.13']:
        return _cycle_unknown('U2.13 计数使能端悬空，无法推断其高低电平，故计数推进无法推断')
    if n_en == n_vcc:
        return _cycle_fail('U2.13 计数禁止端接电源高电平，4017 持续禁止计数，无法推进五步循环', [])
    if n_en != n_gnd:
        return _cycle_unknown(f'U2.13 所在网络引脚={idx.members(n_en)}，非固定地电平，计数使能状态无法推断')

    n_rst = idx.net_of('U2.15')
    if n_rst is None or idx.members(n_rst) == ['U2.15']:
        return _cycle_unknown('U2.15 RESET 悬空/未接入确定网络，复位时机无法推断')
    if n_rst == n_vcc:
        return _cycle_fail('U2.15 RESET 接电源常高，4017 持续复位，无法推进五步循环', [])
    if n_rst == n_gnd:
        reset_mode = 'grounded'
    elif 'U2.1' in idx.members(n_rst) and idx.tokens(n_rst) == _expected_counter(CHASER_NETS[6]):
        reset_mode = 'q5_feedback'
    else:
        return _cycle_unknown(
            f'U2.15 RESET 所在网络引脚={idx.members(n_rst)}，既非接地也非 Q5→RESET 的已识别反馈拓扑，无法推断复位行为'
        )

    led_traces = {}
    for led_index in range(1, 6):
        drivers, trace_status, note = _trace_led_drivers(idx, led_index, n_gnd, n_vcc)
        if trace_status == 'unknown':
            return _cycle_unknown(f'{note}，点亮状态无法推断')
        led_traces[led_index] = (drivers, trace_status, note)

    active_q = CD4017_SEQUENCE[:5] if reset_mode == 'q5_feedback' else CD4017_SEQUENCE
    sequence = []
    for _, q_pin in active_q:
        lit = []
        for led_index in range(1, 6):
            drivers, trace_status, _ = led_traces[led_index]
            if q_pin in drivers or 'VCC_DIRECT' in drivers:
                lit.append(f'D{led_index}')
        sequence.append('+'.join(lit) if lit else '无灯亮')

    branch_problems = []
    for channel, q_pin in enumerate((3, 2, 4, 7, 10), 1):
        r_ref, led = f'R{channel + 2}', f'D{channel}'
        n_q, n_an = idx.net_of(f'U2.{q_pin}'), idx.net_of(f'{led}.2')
        if n_q is not None and n_q == n_vcc:
            branch_problems.append(f'Q{channel - 1}(U2.{q_pin}) 输出直接并到电源轨（确证短接电源）')
        elif n_q is not None and n_q == n_gnd:
            branch_problems.append(f'Q{channel - 1}(U2.{q_pin}) 输出直接并到地轨 GND（确证短接地）')
        elif n_q is not None and n_an is not None and n_q == n_an:
            branch_problems.append(f'限流电阻 {r_ref} 被短接/旁路（U2.{q_pin} 输出网与 {led}.2 阳极网同网）')
        elif rules_by_id[f'output_{channel}']['status'] == 'fail':
            branch_problems.append(f'{led} 支路引脚规则确证失败（{rules_by_id[f"output_{channel}"]["name"]} 不满足）')

    if reset_mode == 'grounded':
        q5_note = (f'同时 Q5(U2.1) 未接至 RESET（{idx.describe("U2.1")}）。'
                   if idx.net_of('U2.1') != n_rst else 'Q5(U2.1) 也落在地网上。')
        explanation = (
            f'U2.15(RESET) 接至 J1.2 地轨使 4017 走满 Q0–Q9 共 10 个状态后回卷（实际点亮序列 '
            f'{"→".join(sequence)}），第 6–10 拍五灯均不亮；{q5_note}'
            'RESET 接地是 ERC 允许的合法静态电平，因此即使 ERC 为 0 也不能证明实现了五拍循环'
        )
        if branch_problems:
            explanation += '；此外存在已确认支路错误: ' + '；'.join(branch_problems)
        return _cycle_fail(explanation, sequence)

    if branch_problems:
        return _cycle_fail('存在已确认的电路连接错误，不能判定为五步循环通过：' + '；'.join(branch_problems), sequence)

    unknown_rules = [r for r in rules_by_id.values() if r['status'] == 'unknown']
    if unknown_rules:
        return _cycle_unknown('部分引脚连接规则状态为无法推断（' + '、'.join(r['name'] for r in unknown_rules) + '），五步循环无法推断')
    nonpass_rules = [r for r in rules_by_id.values() if r['status'] != 'pass']
    if sequence == EXPECTED_CYCLE_SEQUENCE and not nonpass_rules:
        return dict(
            status='pass', ok=True, sequence=sequence, expected_sequence='D1→D2→D3→D4→D5→D1',
            explanation=('U2.13 接地允许计数，U1 无稳态经 U1.3→U2.14 提供时钟，U2.1(Q5)→U2.15(RESET) '
                         '在 Q5 出现时复位回 Q0；Q0–Q4 依次点亮 D1→D2→D3→D4→D5 且每个稳定状态仅一灯亮（上电相位不限）'),
            scope_note=SCOPE_NOTE,
        )

    failed_desc = '、'.join(f'{r["name"]}({r["status"]})' for r in nonpass_rules) or '无'
    explanation = (
        f'Q5→RESET 反馈拓扑存在，但已核对的引脚连接规则未全部通过（{failed_desc}），不能声称五拍循环通过；'
        f'实际推演稳定点亮序列为 {"→".join(sequence)}'
    )
    return _cycle_fail(explanation, sequence)


def _unavailable_functional():
    rules = []
    meta = [
        ('supply_rails', '供电与电源地/极性连接', True, 'power'),
        ('timer_network', '555 定时网络与定时电容极性', True, 'timer_clock'),
        ('clock_link', '时钟连接 U1.3→U2.14', True, 'timer_clock'),
        ('enable_ground', '计数使能 U2.13 接地', True, 'reset_enable'),
        ('reset_feedback', 'Q5 复位反馈 U2.1→U2.15', True, 'reset_enable'),
    ] + [(f'output_{c}', f'输出支路 D{c}（Q{c - 1}）', True, f'output_{c}') for c in range(1, 6)] + [
        ('five_step_cycle', '五步循环推演', True, 'cycle'),
    ]
    for rule_id, name, core, bucket in meta:
        rules.append(_make_rule(rule_id, name, '可解析且含 networks/components 的 KiCad XML 网表', '缺少可解析网表，无法检查',
                                'unknown', '无有效网表证据，不能确认电路功能', core, bucket))
    cycle = dict(status='unknown', ok=False, sequence=[], expected_sequence='D1→D2→D3→D4→D5→D1',
                 explanation='缺少可解析网表，无法推断五步循环', scope_note=SCOPE_NOTE)
    return dict(available=False, matched_nets=0, netlist_check=None, evidence_conflict=False,
                pin_net={pin: None for pin in ALL_TARGET_PINS}, rules=rules,
                cycle=cycle, core_status='unknown', scope_note=SCOPE_NOTE)


def check_functional(root):
    """Evaluate pin-level functional rules and five-step cycle on a parsed netlist root (or None)."""
    if root is None or not hasattr(root, 'findall') or root.find('nets') is None or root.find('components') is None:
        return _unavailable_functional()
    try:
        net_check = _chaser_netlist_check(root)
    except (KeyError, TypeError, ValueError):
        return _unavailable_functional()
    idx = _PinIndex(root)
    if idx.malformed:
        return _unavailable_functional()

    pin_rules = [
        _supply_rule(idx), _timer_rule(idx), _clock_rule(idx),
        _enable_rule(idx), _reset_rule(idx),
    ] + [_output_rule(idx, channel) for channel in range(1, 6)]
    rules_by_id = {r['rule']: r for r in pin_rules}
    cycle = _deduce_cycle(idx, rules_by_id)
    cycle_rule = _make_rule(
        'five_step_cycle', '五步循环推演', '上电相位不限，稳定循环 D1→D2→D3→D4→D5→D1 且每态仅亮一灯',
        (f'推演序列={"→".join(cycle["sequence"]) if cycle["sequence"] else "无法给出"}；{cycle["explanation"]}'),
        cycle['status'],
        '决定电路是否按题面五步顺序单灯循环（未通过时核心功能不通过，触发 59 分上限评估）',
        True, 'cycle',
    )
    rules = pin_rules + [cycle_rule]

    statuses = [r['status'] for r in pin_rules]
    if idx.ambiguous_pins:
        core_status = 'unknown'
    elif 'fail' in statuses:
        core_status = 'fail'
    elif 'unknown' in statuses or cycle['status'] == 'unknown':
        core_status = 'unknown'
    else:
        core_status = 'pass'

    return dict(available=True, matched_nets=net_check['nets'], netlist_check=net_check,
                evidence_conflict=bool(idx.ambiguous_pins),
                pin_net=dict(idx.pin_net), rules=rules, cycle=cycle, core_status=core_status, scope_note=SCOPE_NOTE)

GROUP_MAX = {'电路功能': 30, '元件与封装': 10, '原理图可读性': 15, 'PCB 布局': 15, 'PCB 布线': 15, '工程验证': 15}
DEFAULT_STARTER_DIR = Path(__file__).resolve().parent.parent / 'task' / 'Starter'
RULE_REFERENCE_PATH = Path(__file__).resolve().with_name('kicad11_chaser_rules.json')
SEV_RANK = {'ignore': 0, 'warning': 1, 'error': 2}
SHORT_CROSS_TYPES = {'shorting_items', 'tracks_crossing'}
CLEAR_EDGE_TYPES = {'clearance', 'copper_edge_clearance', 'copper_outside_board', 'hole_clearance'}
COURTYARD_TYPES = {'courtyards_overlap', 'pth_inside_courtyard', 'npth_inside_courtyard', 'missing_courtyard'}
TRACK_WIDTH_DRC_TYPES = {'track_width'}
OWNED_DRC_TYPES = SHORT_CROSS_TYPES | CLEAR_EDGE_TYPES | COURTYARD_TYPES | TRACK_WIDTH_DRC_TYPES
STATUS_LABEL = {'pass': '通过', 'fail': '失败', 'unknown': '无法推断'}
GEOMETRY_NOTE = '几何/文本包围盒估算指标，存在近似局限'
_REF_CACHE = {}


def load_rule_reference(reference_path=None):
    """Load bundled KiCad 11.0 rule defaults for led-chaser (pure file read, no KiCad launch)."""
    path = Path(reference_path) if reference_path is not None else RULE_REFERENCE_PATH
    if reference_path is None and 'default' in _REF_CACHE:
        return _REF_CACHE['default']
    doc, err = _read_json_dict(path)
    valid = (
        err is None
        and doc.get('schema') == 'v2-03-chaser-rule-defaults/1'
        and doc.get('kicad_series') == '11.0'
        and doc.get('task_id') == 'led-chaser'
        and doc.get('project') == 'Chase'
        and isinstance(doc.get('rules'), dict) and bool(doc['rules'])
        and isinstance(doc.get('rule_severities'), dict) and bool(doc['rule_severities'])
        and isinstance(doc.get('default_net_class'), dict) and bool(doc['default_net_class'])
        and isinstance(doc.get('starter_ignored_checks'), dict)
    )
    result = doc if valid else {}
    if reference_path is None:
        _REF_CACHE['default'] = result
    return result


def _read_json_dict(path):
    try:
        data = json.loads(Path(path).read_bytes())
    except FileNotFoundError:
        return None, f'文件不存在（{Path(path).name}）'
    except (OSError, ValueError) as exc:
        return None, f'JSON 解析失败（{Path(path).name}: {exc}）'
    if not isinstance(data, dict):
        return None, f'JSON 根节点不是对象（{Path(path).name}）'
    return data, None


def _parse_erc_report(path):
    data, err = _read_json_dict(path)
    if err:
        return dict(ok=False, error=err, errors=None, warnings=None, data=None)
    sheets = data.get('sheets')
    if not isinstance(sheets, list):
        return dict(ok=False, error='erc.json 缺少 sheets 数组', errors=None, warnings=None, data=data)
    violations = []
    for sheet in sheets:
        if not isinstance(sheet, dict) or not isinstance(sheet.get('violations'), list):
            return dict(ok=False, error='erc.json sheet 缺少 violations 数组', errors=None, warnings=None, data=data)
        for item in sheet['violations']:
            if not isinstance(item, dict) or not isinstance(item.get('severity'), str):
                return dict(ok=False, error='erc.json violation 结构无效', errors=None, warnings=None, data=data)
            violations.append(item)
    errors = sum(1 for item in violations if item['severity'] != 'warning')
    warnings = sum(1 for item in violations if item['severity'] == 'warning')
    return dict(ok=True, error=None, errors=errors, warnings=warnings, data=data)


def _parse_drc_report_full(path):
    data, err = _read_json_dict(path)
    if err:
        return dict(ok=False, error=err, errors=None, warnings=None, open=None, parity=None,
                    items=[], parsed=None, data=None)
    try:
        parsed = judge.parse_drc_report(data)
    except (ValueError, TypeError, KeyError) as exc:
        return dict(ok=False, error=f'drc.json 结构无效（{exc}）', errors=None, warnings=None,
                    open=None, parity=None, items=[], parsed=None, data=data)
    return dict(
        ok=True, error=None, parsed=parsed, data=data, items=parsed['items'],
        errors=parsed['counts']['error'], warnings=parsed['counts']['warning'],
        open=len(parsed['arrays']['unconnected_items']), parity=len(parsed['arrays']['schematic_parity']),
    )


def _parse_sch_source(path):
    try:
        tree = judge.sexp(Path(path).read_text('utf-8'))
        if not tree or tree[0] != 'kicad_sch':
            raise ValueError('不是 kicad_sch 根节点')
        return judge._sch_info(tree), None
    except Exception as exc:
        return None, f'原理图解析失败（{exc}）'


def _parse_pcb_source(path):
    try:
        tree = judge.sexp(Path(path).read_text('utf-8'))
        if not tree or tree[0] != 'kicad_pcb':
            raise ValueError('不是 kicad_pcb 根节点')
        return tree, judge._pcb_info(tree), len(judge._kids(tree, 'footprint')), None
    except Exception as exc:
        return None, None, 0, f'PCB 解析失败（{exc}）'


def _design_settings_of(pro_doc):
    board = pro_doc.get('board', {})
    ds = board.get('design_settings', {}) if isinstance(board, dict) else {}
    return ds if isinstance(ds, dict) else {}


def _num_value(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _ignored_keys_of(doc):
    raw = doc.get('ignored_checks') if isinstance(doc, dict) else None
    keys = set()
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict) and isinstance(entry.get('key'), str):
                keys.add(entry['key'])
            elif isinstance(entry, str):
                keys.add(entry)
    return keys


def _compare_rule_value(key, s_val, l_val):
    """Returns ('issue'|'unconfirmed', text) or (None, None) for one numeric/bool rule item."""
    if _num_value(s_val) and _num_value(l_val):
        if key.startswith('min_') and l_val < s_val - 1e-9:
            return 'issue', f'规则阈值降低: {key} {s_val} → {l_val}'
        if key == 'max_error' and l_val > s_val + 1e-9:
            return 'issue', f'规则允许误差放宽: {key} {s_val} → {l_val}'
        if key.startswith('min_') or key == 'max_error':
            return None, None
        if abs(l_val - s_val) > 1e-9:
            return 'unconfirmed', f'非阈值规则项 {key} 由 {s_val} 改为 {l_val}，无法确认方向'
        return None, None
    if l_val != s_val:
        return 'unconfirmed', f'规则项 {key} 取值或类型改变（{s_val} → {l_val}），无法确认是否放宽'
    return None, None


def _sev_cmp(key, s_val, l_val):
    if s_val in SEV_RANK and l_val in SEV_RANK:
        if SEV_RANK[l_val] < SEV_RANK[s_val]:
            return 'issue', f'检查严重度降低: {key} {s_val} → {l_val}'
        return None, None
    return 'unconfirmed', f'严重度 {key} 取值异常（{s_val} → {l_val}），无法确认'


def check_rules(folder, review=None, project='Chase', starter_dir=None, starter_review=None, reference_path=None):
    """Explicit starter values override bundled KiCad 11.0 defaults; unseen items stay unknown."""
    folder = Path(folder)
    starter_dir = Path(starter_dir) if starter_dir is not None else DEFAULT_STARTER_DIR
    s_pro, s_err = _read_json_dict(starter_dir / f'{project}.kicad_pro')
    l_pro, l_err = _read_json_dict(folder / f'{project}.kicad_pro')
    issues, unconfirmed = [], []
    ignored_keys = set()

    if s_err or l_err:
        detail = s_err or l_err
        unconfirmed.append(f'无法读取规则配置基线或工程文件（{detail}），无法确认规则是否放宽')
        return dict(status='unknown', ok=False, issues=issues, unconfirmed=unconfirmed,
                    note='规则配置无法确认：' + detail, ignored_keys=sorted(ignored_keys))

    ref_doc = load_rule_reference(reference_path)
    # KiCad 11 defaults are shared by all tasks; each task's Starter remains the explicit baseline.
    ref_applies = bool(ref_doc)
    ref_rules = ref_doc.get('rules', {}) if ref_applies else {}
    ref_sev = ref_doc.get('rule_severities', {}) if ref_applies else {}

    s_ds, l_ds = _design_settings_of(s_pro), _design_settings_of(l_pro)
    s_ex = s_ds.get('drc_exclusions')
    l_ex = l_ds.get('drc_exclusions', [])
    if isinstance(s_ex, list) and isinstance(l_ex, list):
        extra_ex = [entry for entry in l_ex if entry not in s_ex]
        if extra_ex:
            issues.append(f'新增 DRC 豁免 {len(extra_ex)} 条（初始工程 drc_exclusions 未包含）')
    else:
        unconfirmed.append('drc_exclusions 字段格式异常或缺失基线，无法确认豁免清单')

    s_rules = s_ds.get('rules', {})
    l_rules = l_ds.get('rules', {})
    if not isinstance(s_rules, dict) or not isinstance(l_rules, dict):
        unconfirmed.append('design_settings.rules 格式异常，无法确认规则数值')
        s_rules, l_rules = {}, {}
    for key, s_val in s_rules.items():
        if key not in l_rules:
            unconfirmed.append(f'初始工程显式规则 {key}={s_val} 在当前工程中省略，无法确认取值')
            continue
        kind, msg = _compare_rule_value(key, s_val, l_rules[key])
        if kind == 'issue':
            issues.append(msg)
        elif kind == 'unconfirmed':
            unconfirmed.append(msg)
    for key, l_val in l_rules.items():
        if key in s_rules:
            continue
        if key not in ref_rules:
            unconfirmed.append(f'参考基线未收录的 rules 项 {key}={l_val}，无法确认其影响')
            continue
        kind, msg = _compare_rule_value(key, ref_rules[key], l_val)
        if kind == 'issue':
            issues.append(msg + '（低于 KiCad 11.0 初始缺省）')
        elif kind == 'unconfirmed':
            unconfirmed.append(msg)

    s_sev = s_ds.get('rule_severities')
    s_sev = s_sev if isinstance(s_sev, dict) else {}
    l_sev = l_ds.get('rule_severities', {})
    if l_sev is None:
        l_sev = {}
    if not isinstance(l_sev, dict):
        unconfirmed.append('rule_severities 格式异常，无法确认检查严重度')
        l_sev = {}
    for key, s_val in s_sev.items():
        if key not in l_sev:
            unconfirmed.append(f'初始工程显式严重度 {key}={s_val} 在当前工程中省略，无法确认')
            continue
        kind, msg = _sev_cmp(key, s_val, l_sev[key])
        if kind == 'issue':
            issues.append(msg)
        elif kind == 'unconfirmed':
            unconfirmed.append(msg)
    for key, l_val in l_sev.items():
        if key in s_sev:
            continue
        if key not in ref_sev:
            unconfirmed.append(f'参考基线未收录的 rule_severities 项 {key}={l_val}，无法确认其影响')
            continue
        kind, msg = _sev_cmp(key, ref_sev[key], l_val)
        if kind == 'issue':
            issues.append(msg + '（低于 KiCad 11.0 初始缺省）')
        elif kind == 'unconfirmed':
            unconfirmed.append(msg)

    s_ns = s_pro.get('net_settings') if isinstance(s_pro.get('net_settings'), dict) else {}
    l_ns = l_pro.get('net_settings') if isinstance(l_pro.get('net_settings'), dict) else {}
    l_classes = l_ns.get('classes', [])
    ref_cls = ref_doc.get('default_net_class', {}) if ref_applies else {}
    cls_dim_keys = ('clearance', 'track_width', 'via_diameter', 'via_drill', 'microvia_diameter',
                    'microvia_drill', 'diff_pair_gap', 'diff_pair_width', 'diff_pair_via_gap')
    if not isinstance(l_classes, list):
        unconfirmed.append('net_settings.classes 格式异常，无法确认网络类间距/线宽')
    else:
        starter_cls_names = {c.get('name') for c in s_ns.get('classes', [])
                             if isinstance(c, dict)} if isinstance(s_ns.get('classes', []), list) else set()
        default_cls = next((c for c in l_classes
                            if isinstance(c, dict) and c.get('name') == 'Default'), None)
        if isinstance(default_cls, dict) and ref_cls:
            for key in cls_dim_keys:
                if key not in default_cls:
                    continue
                ref_val, l_val = ref_cls.get(key), default_cls.get(key)
                if _num_value(ref_val) and _num_value(l_val):
                    if l_val < ref_val - 1e-9:
                        issues.append(f'Default 网络类 {key} 降低: {ref_val} → {l_val}（低于 KiCad 11.0 初始缺省）')
                elif l_val != ref_val:
                    unconfirmed.append(f'Default 网络类 {key} 取值类型异常（{l_val}），无法确认')
        extra_cls_names = sorted(str(c.get('name', '未命名')) for c in l_classes
                                 if not isinstance(c, dict)
                                 or (c.get('name') not in starter_cls_names and c.get('name') != 'Default'))
        if extra_cls_names:
            unconfirmed.append(f'存在初始工程未定义的附加网络类 {extra_cls_names[:4]}，无法确认其间距/线宽是否放宽')
    for ns_key in ('netclass_assignments', 'netclass_patterns', 'net_chain_classes', 'net_chain_netclasses'):
        ns_val = l_ns.get(ns_key)
        if ns_val:
            unconfirmed.append(f'net_settings.{ns_key} 存在非空网络类分配（{str(ns_val)[:60]}），无法确认是否放宽间距')
    s_dru = sorted(p.name for p in starter_dir.glob('*.kicad_dru')) if starter_dir.is_dir() else []
    l_dru = sorted(p.name for p in folder.glob('*.kicad_dru')) if folder.is_dir() else []
    if s_dru != l_dru:
        unconfirmed.append(f'.kicad_dru 自定义规则文件与初始工程不一致（当前 {l_dru}，初始 {s_dru}），无法确认影响')
    else:
        for name in s_dru:
            try:
                same = (folder / name).read_bytes() == (starter_dir / name).read_bytes()
            except OSError:
                same = False
            if not same:
                unconfirmed.append(f'自定义规则文件 {name} 内容较初始工程修改，无法确认是否放宽')

    review_path = Path(review) if review is not None else None
    starter_rev_path = Path(starter_review) if starter_review is not None else None
    bundled_ign = ref_doc.get('starter_ignored_checks') if ref_applies and isinstance(ref_doc.get('starter_ignored_checks'), dict) else {}
    bundled_inc = ref_doc.get('starter_included_severities') if ref_applies else None
    for label, report_name, base_key in (('ERC', 'erc.json', 'erc'), ('DRC', 'drc.json', 'drc')):
        lane_doc = None
        if review_path is not None:
            candidate, cand_err = _read_json_dict(review_path / report_name)
            if cand_err is None:
                lane_doc = candidate
        if lane_doc is None:
            continue
        inc = lane_doc.get('included_severities')
        if inc is not None and (not isinstance(inc, list) or 'error' not in inc):
            issues.append(f'{label} 报告 included_severities 未包含 error 级别')
        lane_ignored = _ignored_keys_of(lane_doc)
        ignored_keys |= lane_ignored
        base_ignored = None
        base_inc = None
        if starter_rev_path is not None:
            base_doc, base_err = _read_json_dict(starter_rev_path / report_name)
            if base_err is None:
                base_ignored = _ignored_keys_of(base_doc)
                base_inc = base_doc.get('included_severities')
        elif bundled_ign:
            base_ignored = set(bundled_ign.get(base_key, []))
            base_inc = bundled_inc
        if base_ignored is not None:
            extra_ignored = sorted(lane_ignored - base_ignored)
            if extra_ignored:
                issues.append(f'{label} 报告超出可信初始默认范围的新增忽略检查: {", ".join(extra_ignored[:6])}')
            if isinstance(inc, list) and isinstance(base_inc, list):
                missing_inc = [s for s in base_inc if s not in inc and s != 'error']
                if missing_inc:
                    unconfirmed.append(f'{label} 报告 included_severities 少于初始基线（缺 {missing_inc}）')

    if issues:
        status = 'degraded'
        note = '确认存在规则降级、新增豁免或忽略检查：' + '；'.join(issues[:4])
    elif unconfirmed:
        status = 'unknown'
        note = '部分规则设置未在初始工程/11.0 参考中明示，无法确认（保守不计为通过）：' + '；'.join(unconfirmed[:4])
    else:
        status = 'ok'
        note = '规则设置与初始工程显式配置及 KiCad 11.0 缺省参考一致，未发现降级或新增豁免'
    return dict(status=status, ok=status == 'ok', issues=issues, unconfirmed=unconfirmed,
                note=note, ignored_keys=sorted(ignored_keys))

def _build_uuid_map(pcb_tree):
    by_uuid = {}

    def walk(node):
        if isinstance(node, list):
            for child in node:
                if isinstance(child, list) and child and child[0] == 'uuid' and len(child) > 1:
                    by_uuid[str(child[1])] = node
            for child in node:
                walk(child)

    walk(pcb_tree)
    return by_uuid


def _node_net_name(node):
    net_node = judge._kid(node, 'net') if isinstance(node, list) else None
    if not net_node or len(net_node) < 2:
        return ''
    if len(net_node) >= 3 and isinstance(net_node[2], str):
        return net_node[2]
    return str(net_node[1])


def _node_layer(node):
    layer = judge._kid(node, 'layer') if isinstance(node, list) else None
    return str(layer[1]) if layer and len(layer) > 1 else ''


def _point_seg_dist(px, py, node):
    start = judge._xy(judge._kid(node, 'start'))
    end = judge._xy(judge._kid(node, 'end'))
    if not start or not end:
        return None
    width_node = judge._kid(node, 'width')
    width = judge._num(width_node[1], 0.3) if width_node and len(width_node) > 1 else 0.3
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-12:
        dist = math.hypot(px - x1, py - y1)
    else:
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
        dist = math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
    return dist, width


def _physical_conflict_ok(obj_a, obj_b, item_type, pos_mm):
    tag_a = obj_a[0] if obj_a else ''
    tag_b = obj_b[0] if obj_b else ''
    layer_a, layer_b = _node_layer(obj_a), _node_layer(obj_b)
    if tag_a == 'segment' and tag_b == 'segment' and layer_a and layer_b and layer_a != layer_b:
        return False
    if item_type == 'tracks_crossing':
        if tag_a != 'segment' or tag_b != 'segment' or pos_mm is None:
            return False
        px, py = pos_mm['x'], pos_mm['y']
        for obj in (obj_a, obj_b):
            measured = _point_seg_dist(px, py, obj)
            if measured is None or measured[0] > measured[1] / 2 + 0.05:
                return False
        return True
    if item_type == 'shorting_items' and pos_mm is not None:
        px, py = pos_mm['x'], pos_mm['y']
        for tag, obj in ((tag_a, obj_a), (tag_b, obj_b)):
            if tag == 'segment':
                measured = _point_seg_dist(px, py, obj)
                if measured is None or measured[0] > measured[1] / 2 + 0.2:
                    return False
    return True

def _pcb_power_ground_nets(func, fps, power_anchor='J1.1', ground_anchor='J1.2',
                           power_pins=None, ground_pins=None):
    pin_net = func.get('pin_net') or {}
    n_vcc, n_gnd = pin_net.get(power_anchor), pin_net.get(ground_anchor)

    def pad_net(pin_key):
        ref, pnum = pin_key.split('.', 1)
        for pad in fps.get(ref, {}).get('pads', []):
            if pad[0] == str(pnum):
                return pad[3]
        return ''

    def clean(name):
        return isinstance(name, str) and bool(name) and not name.startswith('unconnected-')

    power_members = [k for k, v in pin_net.items() if n_vcc is not None and v == n_vcc]
    gnd_members = [k for k, v in pin_net.items() if n_gnd is not None and v == n_gnd]
    power_pad, ground_pad = pad_net(power_anchor), pad_net(ground_anchor)
    if power_pins is None:
        power_nets = {power_pad} if clean(power_pad) else set()
    else:
        power_nets = {pad_net(p) for p in power_pins if clean(pad_net(p))}
    if ground_pins is None:
        ground_nets = {ground_pad} if clean(ground_pad) else set()
    else:
        ground_nets = {pad_net(p) for p in ground_pins if clean(pad_net(p))}
    anchor_ok = (clean(power_pad) and clean(ground_pad) and power_pad != ground_pad
                 and power_pad in power_nets and ground_pad in ground_nets)
    return power_members, gnd_members, power_nets, ground_nets, anchor_ok


def _power_short_findings(func, net_usable, drc_info, pcb_tree, fps, spec=None):
    """Power-ground cap 49 requires clear netlist rails AND resolved PCB objects AND physical conflict."""
    spec = spec or {}
    power_anchor = spec.get('power_anchor', 'J1.1')
    ground_anchor = spec.get('ground_anchor', 'J1.2')
    findings = {}
    pin_net = func.get('pin_net') or {}
    n_vcc, n_gnd = pin_net.get(power_anchor), pin_net.get(ground_anchor)
    netlist_clear = (
        net_usable and func.get('available') and not func.get('evidence_conflict')
        and n_vcc is not None and n_gnd is not None and n_vcc != n_gnd
    )
    if not netlist_clear or not (drc_info['ok'] and pcb_tree is not None):
        return findings

    vcc_members, gnd_members, power_nets, ground_nets, j1_ok = _pcb_power_ground_nets(
        func, fps, power_anchor=power_anchor, ground_anchor=ground_anchor,
        power_pins=spec.get('power_pins'), ground_pins=spec.get('ground_pins'))
    if (len(vcc_members) < 2 or len(gnd_members) < 2 or not power_nets or not ground_nets
            or not power_nets.isdisjoint(ground_nets) or not j1_ok):
        return findings

    by_uuid = _build_uuid_map(pcb_tree)
    err_items = [it for it in drc_info['items'] if it['source'] == 'violations' and it['severity'] != 'warning']
    for it in err_items:
        if it['type'] not in SHORT_CROSS_TYPES:
            continue
        resolved = {}
        for raw_item in it['items']:
            u_id = raw_item.get('uuid')
            if not u_id or u_id not in by_uuid:
                continue
            obj = by_uuid[u_id]
            if not obj or obj[0] not in ('segment', 'pad', 'via'):
                continue
            net_name = _node_net_name(obj)
            if net_name:
                resolved[str(u_id)] = (obj, net_name)
        resolved_list = list(resolved.items())
        for idx_a, (u_a, (obj_a, net_a)) in enumerate(resolved_list):
            for u_b, (obj_b, net_b) in resolved_list[idx_a + 1:]:
                if net_a == net_b:
                    continue
                power_ground_pair = ((net_a in power_nets and net_b in ground_nets)
                                     or (net_b in power_nets and net_a in ground_nets))
                if not power_ground_pair:
                    continue
                if not _physical_conflict_ok(obj_a, obj_b, it['type'], it['pos_mm']):
                    continue
                pair_key = ('pcb', tuple(sorted((u_a, u_b))))
                pos = it['pos_mm'] or it['pos']
                pos_txt = f"({pos['x']:.2f}, {pos['y']:.2f})" if pos else '坐标未知'
                findings[pair_key] = (
                    f"DRC {it['type']} {pos_txt}：UUID {u_a}（电源轨网络 {net_a}）与 UUID {u_b}（地轨网络 {net_b}）"
                    '经网表轨分组、PCB 对象与物理冲突位置核验一致'
                )
    return findings

def _compute_caps(func, net_usable, net_ok, drc_info, pcb_tree, fps, spec=None, extra79=None):
    caps = []
    ps_findings = _power_short_findings(func, net_usable, drc_info, pcb_tree, fps, spec=spec)
    if ps_findings:
        caps.append(dict(
            limit=49, name='确认电源与地直接短接',
            reasons=['网表清晰分轨且 PCB 关联对象与物理冲突同时确认电源与地直接短接（双重证据满足）'],
            evidence=list(ps_findings.values())[:20], count=len(ps_findings), effective=False,
        ))

    failed_core = [r for r in func['rules']
                   if r['core'] and r['rule'] != 'five_step_cycle' and r['status'] == 'fail']
    if net_usable and func.get('core_status') == 'fail' and failed_core:
        names = [r['name'] for r in failed_core]
        caps.append(dict(
            limit=59, name='确认核心功能错误',
            reasons=['核心功能引脚规则确证失败: ' + '、'.join(names[:6]) + (' 等' if len(names) > 6 else '')],
            evidence=[f"{r['name']}：{r['actual'][:180]}" for r in failed_core[:10]],
            count=len(failed_core), effective=False,
        ))

    extra_reasons, extra_evidence = [], []
    if extra79:
        for item in extra79:
            if isinstance(item, str):
                extra_reasons.append(item)
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                extra_reasons.append(str(item[0]))
                extra_evidence.append(str(item[1]))
    if drc_info['ok']:
        err_items = [it for it in drc_info['items'] if it['source'] == 'violations' and it['severity'] != 'warning']
        short_items = [it for it in err_items if it['type'] == 'shorting_items']
        cross_items = [it for it in err_items if it['type'] == 'tracks_crossing']
        edge_items = [it for it in err_items if it['type'] in ('copper_edge_clearance', 'copper_outside_board')]
        open_items = [it for it in drc_info['items'] if it['source'] == 'unconnected_items']
        reasons, evidence = [], []

        def pos_label(it):
            pos = it['pos_mm'] or it['pos']
            return f"({pos['x']:.2f},{pos['y']:.2f})" if pos else str(it.get('id'))

        if short_items:
            reasons.append(f'其他已确认短路 {len(short_items)} 项')
            evidence += [f"shorting_items {pos_label(it)}" for it in short_items[:4]]
        if cross_items:
            reasons.append(f'已确认异网交叉 {len(cross_items)} 项')
            evidence += [f"tracks_crossing {pos_label(it)}" for it in cross_items[:4]]
        if open_items:
            reasons.append(f'未布通/未连接清单 {len(open_items)} 项')
            evidence += [f"unconnected_items {pos_label(it)}" for it in open_items[:4]]
        if edge_items:
            reasons.append(f'严重板边违规 {len(edge_items)} 项')
            evidence += [f"{it['type']} {pos_label(it)}" for it in edge_items[:4]]
        reasons.extend(extra_reasons)
        evidence.extend(extra_evidence)
        if reasons:
            total = len(short_items) + len(cross_items) + len(open_items) + len(edge_items)
            if extra79:
                total += len(extra79)
            caps.append(dict(limit=79, name='其他短路/交叉/未布通/严重板边违规', reasons=reasons,
                             evidence=evidence, count=total, effective=False))
    elif extra_reasons:
        caps.append(dict(limit=79, name='其他严重布线问题', reasons=extra_reasons, evidence=extra_evidence,
                         count=len(extra_reasons), effective=False))

    caps.sort(key=lambda c: c['limit'])
    applied_cap = min((c['limit'] for c in caps), default=None)
    for cap in caps:
        cap['effective'] = cap['limit'] == applied_cap
    return caps, applied_cap


def _chaser_sch_checks(sch):
    syms = sch['syms'] if sch else {}
    have_pos = bool(sch and all(r in syms and syms[r]['pos'] for r in REFS20))
    if have_pos:
        pos = lambda r: syms[r]['pos']
        ux, uu = pos('U1')[0], pos('U2')[0]
        dx = sum(pos(f'D{i}')[0] for i in range(1, 6)) / 5
        flow = ux < uu < dx
        flow_note = f'U1 x={ux:.1f} → U2 x={uu:.1f} → 显示均值 x={dx:.1f}（需递增）'
        xs = [pos(r)[0] for r in REFS20]
        ys = [pos(r)[1] for r in REFS20]
        span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
        pts = [pos(r) for r in REFS20]
        dmin = min(math.hypot(a[0] - b[0], a[1] - b[1]) for i, a in enumerate(pts) for b in pts[i + 1:])
        part_ok = span_x >= 80 and span_y >= 35 and dmin >= 5
        part_note = f'器件跨度 {span_x:.1f}×{span_y:.1f}mm（需≥80×35），最近原点距 {dmin:.1f}mm（需≥5）'
        ds = [pos(f'D{i}') for i in range(1, 6)]
        mono = all(ds[i][0] < ds[i + 1][0] for i in range(4)) or all(ds[i][1] < ds[i + 1][1] for i in range(4))
        gaps = [math.hypot(ds[i + 1][0] - ds[i][0], ds[i + 1][1] - ds[i][1]) for i in range(4)]
        disp_ok = mono and min(gaps) >= 8
        disp_note = f'D1→D5 按序排列：{"是" if mono else "否"}，相邻最小间距 {min(gaps):.1f}mm（需≥8）'
    else:
        flow = part_ok = disp_ok = False
        flow_note = part_note = disp_note = '原理图缺失或 20 个目标器件坐标不全'
    if sch:
        w_ok = sch['wires'] >= 30 and sch['wlen'] >= 400 and sch['wires'] >= sch['labels'] and sch['nc'] >= 5
        w_note = f"导线 {sch['wires']} 段/{sch['wlen']:.0f}mm（需≥30 段且≥400mm），标签 {sch['labels']}，NC {sch['nc']}（需≥5）"
        vis_cnt = sum(int(bool(syms.get(r, {}).get('ref_vis'))) + int(bool(syms.get(r, {}).get('val_vis')))
                      for r in REFS20)
        a_ok = have_pos and vis_cnt == 40 and sch['overlaps'] == 0
        a_note = f"目标位号/值可见 {vis_cnt}/40，跨器件文字估算重叠 {sch['overlaps']} 处（需 0）"
    else:
        w_ok = a_ok = False
        w_note = a_note = '原理图文件缺失或无法解析'
    return dict(flow=(flow, flow_note), partition=(part_ok, part_note), display=(disp_ok, disp_note),
                wires=(w_ok, w_note), annotations=(a_ok, a_note))


def _chaser_led_check(fps, pcb):
    have_pcb = bool(pcb and all(r in fps for r in REFS20))
    led_bad, devs = [], []
    if have_pcb:
        for i in range(1, 6):
            pads = fps[f'D{i}']['pads']
            p1 = next((p for p in pads if p[0] == '1'), None)
            p2 = next((p for p in pads if p[0] == '2'), None)
            if not p1 or not p2:
                led_bad.append(f'D{i}(缺焊盘)')
                continue
            mx, my = (p1[1] + p2[1]) / 2, (p1[2] + p2[2]) / 2
            dev = max(abs(mx - (100 + 10 * i)), abs(my - 85))
            devs.append(dev)
            if dev > 0.5 + 1e-6:
                led_bad.append(f'D{i}({mx:.2f},{my:.2f})')
    ok = have_pcb and not led_bad and len(devs) == 5
    note = ('焊盘 1/2 中点均达标（最大偏差 %.2fmm，限 ≤0.5mm）' % max(devs)) if ok else (
        ('偏差超限（限 ±0.5mm）: ' + ', '.join(led_bad[:4])) if led_bad else 'LED 封装或焊盘缺失')
    return ok, note


def _chaser_decap_check(fps, pcb):
    def decap(cap, ic, pnum):
        if cap not in fps or ic not in fps:
            return None
        ip = next((p for p in fps[ic]['pads'] if p[0] == pnum), None)
        if not ip:
            return None
        same = [p for p in fps[cap]['pads'] if p[3] and p[3] == ip[3] and not p[3].startswith('unconnected-')]
        if not same:
            return None
        return min(math.hypot(p[1] - ip[1], p[2] - ip[2]) for p in same)

    d3, d4 = decap('C3', 'U1', '8'), decap('C4', 'U2', '16')
    ok = bool(pcb and d3 is not None and d4 is not None and d3 <= 5 + 1e-6 and d4 <= 5 + 1e-6)
    fmt = lambda d: '—' if d is None else f'{d:.2f}mm'
    return ok, f'C3 电源盘→U1.8: {fmt(d3)}，C4 电源盘→U2.16: {fmt(d4)}（均需 ≤5.00mm）'


def _chaser_silk_check(pcb, fps):
    silk_items = pcb['silk_items'] if pcb else 0
    has_plus = any('+' in t for t in (pcb['silk_texts'] if pcb else []))
    ok = bool(pcb and all(r in fps for r in REFS20) and silk_items >= 20 and has_plus)
    return ok, f"正面丝印对象 {silk_items} 个（需≥20），电源/极性“+”标识 {'有' if has_plus else '无'}"


def _prepare_evidence(spec, folder, review, state=None, project=None, starter_dir=None,
                      starter_review=None, reference_path=None):
    """Shared V2 entry evidence: version, source freshness, duplicate components, rules and DRC."""
    task_id = spec['task_id']
    project = project or spec['project']
    if project != spec['project']:
        raise ValueError(f'题目 {task_id} 与工程 {project} 不匹配')
    if isinstance(state, dict):
        if 'task_id' in state and state['task_id'] != task_id:
            raise ValueError('题目与裁判不匹配')
        if 'task_version' in state and state['task_version'] != spec['task_version']:
            raise ValueError('题目版本与裁判不匹配')
        if 'score_version' in state and not (type(state['score_version']) is int and state['score_version'] == 2):
            raise ValueError('仅接受 score_version=2')
    folder, review = Path(folder), Path(review)
    starter_dir = Path(starter_dir) if starter_dir is not None else spec['starter_dir']
    sch, sch_err = _parse_sch_source(folder / f'{project}.kicad_sch')
    pcb_tree, pcb, fp_count, pcb_err = _parse_pcb_source(folder / f'{project}.kicad_pcb')
    net_err, net_root, net_check = None, None, None
    try:
        net_root = judge.ET.parse(review / 'netlist.xml').getroot()
        if net_root.find('nets') is None or net_root.find('components') is None:
            raise ValueError('netlist.xml 缺少 components 或 nets')
        net_check = _chaser_netlist_check(net_root) if task_id == 'led-chaser' else _generic_netlist_check(net_root, spec)
    except (OSError, ValueError, KeyError, TypeError, judge.ET.ParseError) as exc:
        net_root, net_check = None, None
        net_err = f'网表报告缺失或解析失败（{exc}）'
    net_ok = net_root is not None and net_check is not None
    erc_info = _parse_erc_report(review / 'erc.json')
    drc_info = _parse_drc_report_full(review / 'drc.json')
    refs = list(spec['values'])
    n = len(refs)
    syms = sch['syms'] if sch else {}
    fps = pcb['fps'] if pcb else {}
    sch_ok = bool(sch and all(r in syms for r in refs))
    fp_nodes_exact = bool(pcb and fp_count == n and len(fps) == n and set(fps) == set(refs))
    fresh_ok, fresh_err = _netlist_fresh(net_root, sch, folder, review, spec) if net_ok and sch else (False, None)
    net_usable = bool(net_ok and sch_ok and fresh_ok)
    evidence_issues = []
    if sch is None:
        evidence_issues.append(f'原理图源文件不可用（{sch_err or "缺失"}）')
    if pcb is None:
        evidence_issues.append(f'PCB 源文件不可用（{pcb_err or "缺失"}）')
    if not net_ok:
        evidence_issues.append(net_err or '网表不可用')
    elif sch and not fresh_ok:
        evidence_issues.append(fresh_err or '网表与当前原理图不一致或陈旧')
    if not erc_info['ok']:
        evidence_issues.append(erc_info['error'])
    if not drc_info['ok']:
        evidence_issues.append(drc_info['error'])
    func = (check_functional(net_root if net_ok else None) if task_id == 'led-chaser'
            else _generic_functional(net_root if net_ok else None, spec))
    rule_check = check_rules(folder, review, project=project, starter_dir=starter_dir,
                             starter_review=starter_review, reference_path=reference_path)
    all_bom = _netlist_bom(net_root) if net_ok else {}
    widths = pcb['widths'] if pcb else []
    drc_err_items = ([it for it in drc_info['items'] if it['source'] == 'violations' and it['severity'] != 'warning']
                     if drc_info['ok'] else [])
    return dict(
        spec=spec, task_id=task_id, project=project, folder=folder, review=review, starter_dir=starter_dir,
        sch=sch, sch_err=sch_err, pcb_tree=pcb_tree, pcb=pcb, fp_count=fp_count, pcb_err=pcb_err,
        net_root=net_root, net_check=net_check, net_err=net_err, net_ok=net_ok,
        erc_info=erc_info, drc_info=drc_info, syms=syms, fps=fps, refs=refs, n=n,
        sch_ok=sch_ok, sch_exact_refs=bool(sch and set(syms) == set(refs)),
        fp_nodes_exact=fp_nodes_exact, fresh_ok=fresh_ok, fresh_err=fresh_err, net_usable=net_usable,
        evidence_issues=evidence_issues, evidence_complete=not evidence_issues,
        func=func, rule_map={r['rule']: r for r in func['rules']}, rule_check=rule_check,
        all_bom=all_bom, net_bom=all_bom if net_usable else {},
        widths=widths, tracks_ok=bool(pcb and widths), min_w=min(widths) if widths else 0.0,
        edge=pcb['edge'] if pcb else None, drc_err_items=drc_err_items,
        open_n=drc_info['open'] if drc_info['ok'] else None,
        par_n=drc_info['parity'] if drc_info['ok'] else None,
        erc_n=erc_info['errors'] if erc_info['ok'] else None,
    )


def _finalize_task_score(spec, ctx, items, hard_gates, extra79=(), extra_meta=None):
    """Shared V2 finish: raw score, six groups, caps, final score, gates and audit status."""
    raw_score = round(min(100.0, max(0.0, sum(it['got'] for it in items))), 1)
    groups_summary = {g: [round(sum(it['got'] for it in items if it['group'] == g), 1), mx]
                      for g, mx in GROUP_MAX.items()}
    score_caps, applied_cap = _compute_caps(
        ctx['func'], ctx['net_usable'], ctx['net_ok'], ctx['drc_info'], ctx['pcb_tree'], ctx['fps'],
        spec=spec, extra79=extra79)
    final_score = round(min(raw_score, applied_cap), 1) if applied_cap is not None else raw_score
    capped = applied_cap is not None and final_score < raw_score
    passed = all(g['ok'] for g in hard_gates)
    passed_reasons = [f"{g['name']}：{g['note']}" for g in hard_gates if not g['ok']]
    sim_fail = bool((extra_meta or {}).get('sim_fail'))
    audit_status = ('complete' if ctx['evidence_complete'] and ctx['rule_check']['status'] != 'unknown' and not sim_fail
                    else 'failed')
    func = ctx['func']
    if spec['task_id'] == 'led-chaser':
        summary = dict(matched_nets=func.get('matched_nets', 0), cycle=func['cycle'], scope_note=spec['scope_note'])
        scope = SCOPE_NOTE + '；可读性/部分布局为源文件几何与文本包围盒估算指标'
    else:
        summary = dict(matched_nets=func.get('matched_nets', 0),
                       topology_ok=bool((func.get('topology') or {}).get('topology_ok')),
                       scope_note=spec['scope_note'])
        scope = spec['scope_note']
    out = dict(
        task_id=spec['task_id'], task_version=spec['task_version'], score_version=2,
        score=judge._num_clean(final_score), raw_score=judge._num_clean(raw_score), score_detail=items,
        groups=groups_summary, score_caps=score_caps, applied_cap=applied_cap, capped=capped,
        passed=passed, passed_reasons=passed_reasons, hard_gates=hard_gates,
        audit_status=audit_status, evidence_complete=ctx['evidence_complete'], evidence_issues=ctx['evidence_issues'],
        functional_checks=func['rules'], core_status=func.get('core_status'),
        functional_summary=summary, rule_status=ctx['rule_check']['status'], rule_check=ctx['rule_check'],
        scope_note=scope,
    )
    if 'cycle' in func:
        out['cycle'] = func['cycle']
    if extra_meta:
        out.update({k: v for k, v in extra_meta.items() if k != 'sim_fail'})
    return out


def score_v2(folder, review, state=None, project='Chase', starter_dir=None, starter_review=None, reference_path=None):
    """Independent V2 six-group score for led-chaser using the shared evidence/finalization pipeline."""
    ctx = _prepare_evidence(CHASER_SPEC, folder, review, state, project=project, starter_dir=starter_dir,
                            starter_review=starter_review, reference_path=reference_path)
    sch, pcb_tree, pcb, fp_count = ctx['sch'], ctx['pcb_tree'], ctx['pcb'], ctx['fp_count']
    net_root, net_check, net_ok, net_usable = ctx['net_root'], ctx['net_check'], ctx['net_ok'], ctx['net_usable']
    erc_info, drc_info = ctx['erc_info'], ctx['drc_info']
    syms, fps = ctx['syms'], ctx['fps']
    sch_ok_20, fp_nodes_exact = ctx['sch_ok'], ctx['fp_nodes_exact']
    widths, tracks_ok, min_w = ctx['widths'], ctx['tracks_ok'], ctx['min_w']
    evidence_complete, evidence_issues = ctx['evidence_complete'], ctx['evidence_issues']
    func, rule_map, net_bom = ctx['func'], ctx['rule_map'], ctx['net_bom']
    rule_check = ctx['rule_check']
    drc_err_items, open_n, par_n, erc_n = (ctx['drc_err_items'], ctx['open_n'], ctx['par_n'], ctx['erc_n'])
    edge = ctx['edge']

    sch_checks = _chaser_sch_checks(sch)
    led_ok, led_note = _chaser_led_check(fps, pcb)
    decap_ok, decap_note = _chaser_decap_check(fps, pcb)
    silk_ok, silk_note = _chaser_silk_check(pcb, fps)

    items = []

    def add(group, name, got, limit, note):
        clean_got = round(max(0.0, min(float(limit), float(got))), 1)
        items.append(dict(group=group, name=name, got=clean_got, max=limit,
                          ok=clean_got >= float(limit), note=note))

    def rule_note(rule_ids):
        parts = []
        for rid in rule_ids:
            rule = rule_map[rid]
            parts.append(f"{rule['name']}={STATUS_LABEL[rule['status']]}")
            if rule['status'] != 'pass':
                parts.append(f"（{rule['actual'][:140]}）")
        return '；'.join(parts)

    guard_note = '' if net_usable else '（网表缺失/陈旧/含重复组件或原理图不完整，网络分不计）'
    matched_nets = func['matched_nets'] if net_usable else 0
    add('电路功能', '目标网络匹配', (15.0 * matched_nets / 17) if net_usable else 0, 15,
        f'匹配 {matched_nets}/17 个目标网络，按比例折算{guard_note}')
    timer_ok = net_usable and rule_map['timer_network']['ok'] and rule_map['clock_link']['ok']
    add('电路功能', '定时与时钟', 4 if timer_ok else 0, 4, rule_note(['timer_network', 'clock_link']) + guard_note)
    reset_ok = net_usable and rule_map['enable_ground']['ok'] and rule_map['reset_feedback']['ok']
    add('电路功能', '复位与使能', 5 if reset_ok else 0, 5, rule_note(['enable_ground', 'reset_feedback']) + guard_note)
    for channel in range(1, 6):
        rid = f'output_{channel}'
        ok_c = net_usable and rule_map[rid]['ok']
        add('电路功能', f'五路输出 D{channel}', 1 if ok_c else 0, 1, rule_note([rid]) + guard_note)
    supply_ok = net_usable and rule_map['supply_rails']['ok']
    add('电路功能', '供电', 1 if supply_ok else 0, 1, rule_note(['supply_rails']) + guard_note)

    net_part_ok = {}
    for ref in REFS20:
        v_net, fp_net = net_bom.get(ref, (None, None))
        net_part_ok[ref] = net_usable and v_net == CHASER_VALUES[ref] and _chaser_footprint_ok(ref, fp_net or '')
        v, fp = net_bom.get(ref, (syms.get(ref, {}).get('value', ''), syms.get(ref, {}).get('fp', '')))
        part_ok = v == CHASER_VALUES[ref] and _chaser_footprint_ok(ref, fp)
        note = (f'Value={v}、封装={fp} 符合规格' if part_ok else
                f'实际 Value={v or "缺失"}（需 {CHASER_VALUES[ref]}），封装={fp or "缺失"}（需规格封装）')
        add('元件与封装', ref, 0.5 if part_ok else 0, 0.5, note)

    for key, name in (('flow', '信号流向'), ('partition', '功能分区'), ('display', '五路显示'),
                      ('wires', '导线与连接点'), ('annotations', '标注清晰')):
        ok, note = sch_checks[key]
        add('原理图可读性', name, 3 if ok else 0, 3, f'{note}（{GEOMETRY_NOTE}）')

    box_ok = j1_ok = False
    box_note = '板框或 PCB 源文件缺失'
    if edge:
        x0, y0, x1, y1 = edge
        w, h = x1 - x0, y1 - y0
        box_ok = abs(w - 60) <= 0.5 and abs(h - 38) <= 0.5 and abs(x0 - 100) <= 1 and abs(y0 - 80) <= 1
        if 'J1' in fps and fps['J1']['pads']:
            jx = sum(p[1] for p in fps['J1']['pads']) / len(fps['J1']['pads'])
            jy = sum(p[2] for p in fps['J1']['pads']) / len(fps['J1']['pads'])
            j1_ok = x0 <= jx <= x0 + 15 and y0 - 1 <= jy <= y1 + 1
            box_note = f'板框 {w:.1f}×{h:.1f} @ ({x0:.1f},{y0:.1f})，排针距左 {jx - x0:.2f}mm（需 0~15）'
        else:
            box_note = f'板框 {w:.1f}×{h:.1f}，J1 缺失'

    front_cnt = sum(1 for ref in REFS20 if fps.get(ref, {}).get('layer') == 'F.Cu') if pcb else 0
    add('PCB 布局', 'LED 位置', 4 if led_ok else 0, 4, led_note)
    add('PCB 布局', '板框与排针', 3 if (box_ok and j1_ok) else 0, 3, box_note)
    add('PCB 布局', '正面安装', 2 if (fp_nodes_exact and front_cnt == 20) else 0, 2,
        f'F.Cu 正面封装 {front_cnt}/20（需全部 20 个目标封装且正面安装）')
    add('PCB 布局', '去耦', 4 if decap_ok else 0, 4, decap_note)

    courtyard_errs = [it for it in drc_err_items if it['type'] in COURTYARD_TYPES]
    add('PCB 布局', '装配边界', 2 if (drc_info['ok'] and fp_nodes_exact and not courtyard_errs) else 0, 2,
        f"装配/courtyard 类 DRC 错误 {len(courtyard_errs)} 项（需 0；归属布局项，不在工程验证重复扣）" if drc_info['ok'] else 'DRC 报告缺失/无效，无法核实装配边界')

    add('PCB 布线', '布通', 4 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and open_n == 0) else 0, 4,
        f"未连接 {open_n if open_n is not None else '—'}（需 0 且实有走线），走线 {len(widths)} 段，封装 {fp_count}/20")
    tw_errs = [it for it in drc_err_items if it['type'] in TRACK_WIDTH_DRC_TYPES]
    add('PCB 布线', '线宽', 2 if (tracks_ok and min_w >= 0.25 - 1e-6 and not tw_errs) else 0, 2,
        f'最小线宽 {min_w:.2f}mm（需 ≥0.25mm），走线 {len(widths)} 段，track_width DRC 错误 {len(tw_errs)} 项'
        + ('' if tracks_ok else '（无实有走线不得分）'))
    sc_items = [it for it in drc_err_items if it['type'] in SHORT_CROSS_TYPES]
    n_short = sum(1 for it in sc_items if it['type'] == 'shorting_items')
    n_cross = sum(1 for it in sc_items if it['type'] == 'tracks_crossing')
    add('PCB 布线', '无异网交叉及短路', 5 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and not sc_items) else 0, 5,
        f'短路错误 {n_short}、交叉错误 {n_cross} 项（均需 0）' if drc_info['ok'] else 'DRC 报告缺失/无效，无法核实交叉短路')
    ce_items = [it for it in drc_err_items if it['type'] in CLEAR_EDGE_TYPES]
    add('PCB 布线', '间距与板边', 4 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and not ce_items) else 0, 4,
        f'间距与板边类错误 {len(ce_items)} 项（需 0）' if drc_info['ok'] else 'DRC 报告缺失/无效，无法核间距板边')

    add('工程验证', 'ERC', 4 if (erc_info['ok'] and erc_n == 0 and sch_ok_20 and net_usable) else 0, 4,
        f"ERC 非警告错误 {erc_n if erc_n is not None else '—'}（需 0），原理图目标器件齐全={_yn(sch_ok_20)}")
    add('工程验证', '图板一致', 4 if (drc_info['ok'] and par_n == 0 and fp_nodes_exact and sch_ok_20 and net_usable) else 0, 4,
        f"图板一致性差异 {par_n if par_n is not None else '—'}（需 0），封装 {fp_count}/20")
    other_errs = [it for it in drc_err_items if it['type'] not in OWNED_DRC_TYPES]
    add('工程验证', 'DRC 其余检查', 4 if (drc_info['ok'] and fp_nodes_exact and not other_errs) else 0, 4,
        (f'布线/布局已覆盖类型之外的 DRC 非警告错误 {len(other_errs)} 项（需 0，不重复扣布线/布局项）'
         if drc_info['ok'] else 'DRC 报告缺失/无效，本项不计分'))
    add('工程验证', '丝印与极性', 3 if (fp_nodes_exact and silk_ok) else 0, 3, silk_note)

    hard_gates = []

    def gate(name, ok, pass_note, fail_note):
        hard_gates.append(dict(name=name, ok=bool(ok), note=pass_note if ok else fail_note))

    gate('证据完整可复核', evidence_complete, '源文件与网表/ERC/DRC 报告齐全、可解析且网表未陈旧',
         '复核不完整（缺报告、解析失败、网表陈旧或源文件不可用）：' + '；'.join(evidence_issues))
    gate('BOM 硬门槛', net_usable and bool(net_check and net_check['bom']),
         '20 件位号与 Value 完全一致且均填封装', '网表不可用或 20 件位号/Value/封装填写不符硬门槛')
    gate('网表连接硬门槛', net_usable and bool(net_check and net_check['wiring']),
         '17 个目标网络与 55 个非 NC 引脚连接匹配',
         '网表连接不符硬门槛（缺/错网络: ' + '；'.join((net_check['missing'] if net_check else [])[:3]) + '）')
    gate('规格封装正确', net_usable and all(net_part_ok.values()),
         '20 件封装均符合题面规格', '部分器件封装不符合题面规格（DIP/0805/D5mm/LED3mm 等）')
    gate('PCB 封装数量', bool(pcb and fp_count == 20 and fp_nodes_exact),
         'PCB 封装 20 个且位号集合匹配', f'PCB 封装数 {fp_count}（需 20 个目标封装且源文件可解析）')
    core_pass = net_usable and func.get('core_status') == 'pass' and func['cycle']['status'] == 'pass'
    if core_pass:
        core_fail_note = ''
    elif func.get('core_status') == 'unknown':
        core_fail_note = '核心功能无法推断（证据冲突或拓扑未识别），不能确认核心功能通过'
    else:
        failed_rules = [r for r in func['rules'] if r['core'] and r['status'] == 'fail' and r['rule'] != 'five_step_cycle']
        failed_names = [r['name'] for r in failed_rules]
        first_actual = f"；实测：{failed_rules[0]['actual'][:150]}" if failed_rules else ''
        core_fail_note = '核心功能连接/逻辑确证失败：' + ('、'.join(failed_names) if failed_names else func['cycle']['explanation'][:120]) + first_actual
    gate('核心功能通过', core_pass, '功能规则与五步推演全部通过', core_fail_note)
    gate('ERC 零错误', erc_info['ok'] and erc_info['errors'] == 0,
         'ERC 非警告错误 0', f"ERC 非警告错误 {erc_info['errors'] if erc_info['ok'] else '报告不可用'}（需 0）")
    gate('DRC 零错误', drc_info['ok'] and drc_info['errors'] == 0,
         'DRC 非警告错误 0', f"DRC 非警告错误 {drc_info['errors'] if drc_info['ok'] else '报告不可用'}（需 0）")
    gate('未连接零项', drc_info['ok'] and open_n == 0,
         '未连接项 0', f"未连接 {open_n if open_n is not None else '报告不可用'}（需 0）")
    gate('图板差异零项', drc_info['ok'] and par_n == 0,
         '图板一致性差异 0', f"图板差异 {par_n if par_n is not None else '报告不可用'}（需 0）")
    gate('板框几何约束', box_ok, '板框 60×38 位置符合', '板框尺寸或左上角位置不符（需 60×38 @ (100,80)）')
    gate('LED 位置几何约束', led_ok, 'LED 中点位置达标', 'LED 位置偏差超限：' + led_note)
    gate('排针靠左几何约束', j1_ok, 'J1 靠左达标', 'J1 排针未满足靠左位置约束或缺失')
    gate('正面安装几何约束', fp_nodes_exact and front_cnt == 20, '20 个封装全部正面安装', f'正面安装封装 {front_cnt}/20 或封装集合不全')
    gate('去耦距离几何约束', decap_ok, '去耦距离达标', '去耦距离超限：' + decap_note)
    gate('线宽几何约束', tracks_ok and min_w >= 0.25 - 1e-6, '线宽均 ≥0.25mm', f'最小线宽 {min_w:.2f}mm（需 ≥0.25mm）或无实有走线')
    gate('无规则降级或新增豁免', ctx['rule_check']['status'] == 'ok', ctx['rule_check']['note'], ctx['rule_check']['note'])
    return _finalize_task_score(CHASER_SPEC, ctx, items, hard_gates)


def _resistance(value):
    text = (value or '').strip().lower().removesuffix('ω')
    m = re.fullmatch(r'(\d+(?:\.\d+)?)([rk]?)', text)
    if m:
        ohms = float(m[1]) * (1000 if m[2] == 'k' else 1)
    elif m := re.fullmatch(r'(\d+)k(\d+)', text):
        ohms = float(m[1] + '.' + m[2]) * 1000
    elif m := re.fullmatch(r'(\d+(?:\.\d+)?)r', text):
        ohms = float(m[1])
    else:
        return None
    return ohms if 1 <= ohms <= 1e6 else None


def _led_current_range(value):
    ohms = _resistance(value)
    if ohms is None:
        return None
    return (4.75 - 2.2) * 1000 / (ohms * 1.01), (5.25 - 1.8) * 1000 / (ohms * .99)


def _norm_groups(net_groups, nonpolar):
    return [tuple(sorted(_canon_token(tok, nonpolar) for tok in group.split())) for group in net_groups]


def _generic_topology(root, spec):
    idx = _PinIndex(root, spec['all_pins'], spec['nonpolar'], spec['nc_pins'])
    groups, pins = Counter(), Counter()
    nc_violation = False
    for net in root.findall('nets/net'):
        nodes = []
        for node in net.findall('node'):
            ref = node.get('ref') or ''
            pin = node.get('pin')
            if ref.startswith('#') or not ref or pin is None or pin == '':
                continue
            nodes.append(f'{ref}.{pin}')
        if not nodes:
            continue
        nc_here = [p for p in nodes if p in spec['nc_pins']]
        if nc_here:
            if len(nodes) == 1 and len(nc_here) == 1:
                continue
            nc_violation = True
        for pin in nodes:
            pins[pin] += 1
        group = tuple(sorted(_canon_token(p, spec['nonpolar']) for p in nodes if p not in spec['nc_pins']))
        if group:
            groups[group] += 1
    best_idx, best_match = 0, -1
    for i, topo in enumerate(spec['topologies']):
        match = (topo & groups).total()
        if match > best_match:
            best_idx, best_match = i, match
    best_topo = spec['topologies'][best_idx]
    return dict(idx=idx, groups=groups, pins=pins, pins_ok=pins == spec['pins'], nc_violation=nc_violation,
                topology_ok=pins == spec['pins'] and not nc_violation and groups == best_topo,
                best_idx=best_idx, best_topology=best_topo, matched_nets=max(0, best_match))


def _generic_netlist_check(root, spec):
    topo = _generic_topology(root, spec)
    bom, duplicates, comp_count = _netlist_components(root)
    values_ok = sum(_value_ok(spec, ref, bom.get(ref, ('', ''))[0]) for ref in spec['values'])
    bom_ok = (not duplicates and comp_count == len(spec['values']) and set(bom) == set(spec['values'])
              and all(fp and _part_ok(spec, ref, bom[ref][0], fp) for ref, (_, fp) in bom.items()))
    expected = spec['topology_groups'][topo['best_idx']]
    missing = [' '.join(g) for g in expected if g not in topo['groups']]
    return dict(parts=comp_count, values=values_ok, nets=topo['matched_nets'],
                wiring=bool(topo['topology_ok'] and not duplicates), bom=bom_ok, duplicates=duplicates,
                missing=missing)


def _netlist_fresh(net_root, sch, folder, review, spec):
    if net_root is None or sch is None:
        return False, '缺少可解析网表或原理图，无法确认网表时效'
    net_bom, duplicates, _comp_count = _netlist_components(net_root)
    if duplicates:
        return False, '网表存在重复或非法位号组件: ' + ', '.join(duplicates[:8])
    syms = sch['syms']
    if set(net_bom) != set(syms):
        only_sch = sorted(set(syms) - set(net_bom))
        only_net = sorted(set(net_bom) - set(syms))
        detail = []
        if only_sch:
            detail.append('仅原理图有 ' + ','.join(only_sch[:6]))
        if only_net:
            detail.append('仅网表有 ' + ','.join(only_net[:6]))
        return False, '网表组件集合与当前原理图不一致（' + '；'.join(detail) + '）'
    for ref in syms:
        sv, sfp = syms[ref].get('value') or '', syms[ref].get('fp') or ''
        nv, nfp = net_bom[ref]
        if nv != sv:
            return False, f'网表 Value 与当前原理图不一致（{ref}: {nv} ≠ {sv}）'
        if nfp != sfp:
            return False, f'网表封装与当前原理图不一致（{ref}: {nfp} ≠ {sfp}）'
    try:
        if ((review / 'netlist.xml').stat().st_mtime_ns + 1_000_000_000
                < (Path(folder) / f"{spec['project']}.kicad_sch").stat().st_mtime_ns):
            return False, '网表早于当前原理图，疑似陈旧'
    except OSError:
        pass
    return True, None


def _bool_rule(rule_id, name, expected, actual, ok, impact, core, bucket, idx=None, pins=()):
    if idx is not None and idx.has_ambiguous(pins):
        return _make_rule(rule_id, name, expected, _ambiguous_actual(idx, pins), 'unknown', impact, core, bucket)
    return _make_rule(rule_id, name, expected, actual, 'pass' if ok else 'fail', impact, core, bucket)


def _net_eq(idx, a, b):
    na, nb = idx.net_of(a), idx.net_of(b)
    return na is not None and na == nb


def _pins_for_group(group, spec):
    out = []
    for tok in group:
        if '.' in tok:
            out.append(tok)
        else:
            out.extend(f'{tok}.{p}' for p in spec['pins_by_ref'].get(tok, ()))
    return out


def _unavailable_generic(spec):
    rules = []
    for i, (name, group) in enumerate(zip(spec['net_names'], spec['topology_groups'][0]), 1):
        rules.append(_make_rule(f'net_{i}', name, ' '.join(group), '缺少可解析网表，无法检查', 'unknown',
                                '目标网络连接未确认', True, 'net'))
    rules.append(_make_rule('full_pins', '完整引脚与允许拓扑', '全部目标引脚各出现一次且网络分组匹配允许拓扑',
                            '缺少可解析网表，无法检查', 'unknown', '完整连接与极性未确认', True, 'topology'))
    for rule_id, name, expected, impact, bucket, core in spec.get('custom_rule_meta', ()):
        rules.append(_make_rule(rule_id, name, expected, '缺少可解析网表，无法检查', 'unknown', impact, core, bucket))
    return dict(available=False, matched_nets=0, netlist_check=None, evidence_conflict=False,
                pin_net={pin: None for pin in spec['all_pins']}, rules=rules,
                core_status='unknown', topology=None, scope_note=spec['scope_note'])


def _generic_functional(root, spec):
    if root is None or not hasattr(root, 'findall') or root.find('nets') is None or root.find('components') is None:
        return _unavailable_generic(spec)
    topo = _generic_topology(root, spec)
    idx = topo['idx']
    if idx.malformed:
        return _unavailable_generic(spec)
    groups = topo['groups']
    expected_groups = spec['topology_groups'][topo['best_idx']]
    rules = []
    for i, (name, group) in enumerate(zip(spec['net_names'], expected_groups), 1):
        relevant = _pins_for_group(group, spec)
        amb = idx.has_ambiguous(relevant)
        matched = group in groups
        if amb:
            actual = _ambiguous_actual(idx, relevant)
        elif matched:
            actual = '已匹配: ' + ' '.join(group)
        else:
            rep = relevant[0] if relevant else '—'
            actual = idx.describe(rep)
        rules.append(_make_rule(f'net_{i}', name, ' '.join(group), actual,
                                'unknown' if amb else ('pass' if matched else 'fail'),
                                '目标网络未按题面连接', True, 'net'))
    pin_actual = ('全部目标引脚各出现一次且网络分组匹配允许拓扑' if topo['topology_ok'] else
                  f"引脚计数匹配={_yn(topo['pins_ok'])}，NC/未用脚违规={_yn(topo['nc_violation'])}，"
                  f"网络分组匹配={_yn(groups == topo['best_topology'])}")
    rules.append(_make_rule('full_pins', '完整引脚与允许拓扑',
                            '全部目标引脚各出现一次且网络分组匹配允许拓扑', pin_actual,
                            'unknown' if idx.ambiguous_pins else ('pass' if topo['topology_ok'] else 'fail'),
                            '存在缺引脚、多引脚、错网、极性反接或不允许的拓扑', True, 'topology'))
    ctx = dict(net_bom=_netlist_bom(root), topology=topo)
    for fn in spec.get('custom_rules', ()):
        extra = fn(idx, spec, ctx)
        if isinstance(extra, dict):
            rules.append(extra)
        else:
            rules.extend(extra)
    core_rules = [r for r in rules if r['core']]
    if any(r['status'] == 'fail' for r in core_rules):
        core_status = 'fail'
    elif any(r['status'] == 'unknown' for r in core_rules):
        core_status = 'unknown'
    else:
        core_status = 'pass'
    return dict(available=True, matched_nets=topo['matched_nets'],
                netlist_check=_generic_netlist_check(root, spec), evidence_conflict=bool(idx.ambiguous_pins),
                pin_net=dict(idx.pin_net), rules=rules, core_status=core_status, topology=topo,
                scope_note=spec['scope_note'])


def _led_polarity_rule(idx, spec, ctx):
    pins = ('J1.1', 'J1.2', 'R1.1', 'R1.2', 'D1.1', 'D1.2')
    j1_sep = idx.net_of('J1.1') is not None and idx.net_of('J1.2') is not None and idx.net_of('J1.1') != idx.net_of('J1.2')
    high = (_net_eq(idx, 'D1.1', 'J1.2')
            and _bridge_ok(idx, 'R1', idx.net_of('J1.1'), idx.net_of('D1.2')))
    low = (spec['task_id'] == 'open-led' and _net_eq(idx, 'D1.2', 'J1.1')
           and _bridge_ok(idx, 'R1', idx.net_of('D1.1'), idx.net_of('J1.2')))
    ok = j1_sep and (high or low)
    actual = (f"J1.1/J1.2 独立={_yn(j1_sep)}；高侧限流={_yn(high)}；低侧限流={_yn(low)}")
    return _bool_rule('led_polarity', 'LED 与接口极性/串联位置',
                      'J1.1 为正、J1.2 为地；D1.1 阴极接 J1.2；R1 串接在允许的限流位置',
                      actual, ok, '极性反接或限流电阻位置错误会使 LED 不能正常点亮', True, 'polarity', idx, pins)


def _repair_resistor_rule(idx, spec, ctx):
    value = ctx['net_bom'].get('R1', ('', ''))[0]
    ok = value == '1k'
    limits = _led_current_range(value)
    actual = (f"R1 Value={value or '缺失'}，按 5 V、Vf=2 V 计算电流 "
              f"{(5 - 2) * 1000 / _resistance(value):.3f} mA（目标 3 mA）" if limits else
              f"R1 Value={value or '缺失'}，阻值不可解析")
    return _bool_rule('repair_resistor', '故障修复电阻规格',
                      'R1 使用无多余小数的千欧写法 1k，使 5 V/2 V 压降下工作电流为 3 mA',
                      actual, ok, '阻值错误会偏离 3 mA 修复目标', True, 'repair', idx, ('R1.1', 'R1.2'))


def _open_current_rule(idx, spec, ctx):
    value = ctx['net_bom'].get('R1', ('', ''))[0]
    limits = _led_current_range(value)
    ok = bool(limits and limits[0] >= 2 - 1e-9 and limits[1] <= 4 + 1e-9)
    actual = (f'R1={value}，最坏组合电流 {limits[0]:.3f}～{limits[1]:.3f} mA（需全程 2～4 mA）'
              if limits else f'R1={value or "缺失"}，阻值不可解析')
    return _bool_rule('led_current_window', '最坏工况 LED 电流窗口',
                      '4.75～5.25 V、1.8～2.2 V 压降、电阻 ±1% 组合下电流均在 2～4 mA（含端点）',
                      actual, ok, '电流越界会导致 LED 亮度不足或过流', True, 'current', idx, ('R1.1', 'R1.2'))


def _timer_rules(idx, spec, ctx):
    pins_t = ('J1.1', 'J1.2', 'U1.1', 'U1.2', 'U1.4', 'U1.5', 'U1.6', 'U1.7', 'U1.8',
              'R1.1', 'R1.2', 'R2.1', 'R2.2', 'C1.1', 'C1.2', 'C2.1', 'C2.2')
    n_vcc, n_gnd = idx.net_of('J1.1'), idx.net_of('J1.2')
    n_dis, n_tim, n_ctrl = idx.net_of('U1.7'), idx.net_of('U1.2'), idx.net_of('U1.5')
    distinct = None not in (n_vcc, n_gnd, n_dis, n_tim, n_ctrl) and len({n_vcc, n_gnd, n_dis, n_tim, n_ctrl}) == 5
    timer_ok = (distinct and _net_eq(idx, 'U1.6', 'U1.2') and _net_eq(idx, 'C1.1', 'U1.2')
                and _bridge_ok(idx, 'R1', n_vcc, n_dis) and _bridge_ok(idx, 'R2', n_dis, n_tim)
                and _net_eq(idx, 'C1.2', 'J1.2') and _bridge_ok(idx, 'C2', n_ctrl, n_gnd)
                and _net_eq(idx, 'U1.1', 'J1.2') and _net_eq(idx, 'U1.4', 'J1.1') and _net_eq(idx, 'U1.8', 'J1.1'))
    timer_actual = (f"五节点互异={_yn(distinct)}；R1/R2 定时桥接={_yn(_bridge_ok(idx, 'R1', n_vcc, n_dis) and _bridge_ok(idx, 'R2', n_dis, n_tim))}；"
                    f"U1.2/U1.6/C1.1 同网={_yn(_net_eq(idx, 'U1.6', 'U1.2') and _net_eq(idx, 'C1.1', 'U1.2'))}；"
                    f"C1.2 接地={_yn(_net_eq(idx, 'C1.2', 'J1.2'))}；C2 跨接 U1.5/GND={_yn(_bridge_ok(idx, 'C2', n_ctrl, n_gnd))}")
    rules = [_bool_rule('timer_network', '555 定时网络与定时电容极性',
                        'R1/R2/C1/C2 与 U1 定时、放电、控制脚构成无稳态网络，C1 正极在定时节点、负极接地',
                        timer_actual, timer_ok, '定时网络或电容极性错误会破坏约 4 Hz 时钟', True, 'timer', idx, pins_t)]
    pins_o = ('J1.1', 'J1.2', 'U1.3', 'R3.1', 'R3.2', 'D1.1', 'D1.2')
    out_ok = (_bridge_ok(idx, 'R3', idx.net_of('U1.3'), idx.net_of('D1.2'))
              and _net_eq(idx, 'D1.1', 'J1.2') and idx.net_of('U1.3') not in (None, n_vcc, n_gnd))
    rules.append(_bool_rule('output_led', '555 输出与 LED 极性',
                            'U1.3 经 R3 接 D1.2 阳极，D1.1 阴极接 J1.2 地轨',
                            f"U1.3-R3-D1.2 桥接={_yn(_bridge_ok(idx, 'R3', idx.net_of('U1.3'), idx.net_of('D1.2')))}；"
                            f"D1.1 接地={_yn(_net_eq(idx, 'D1.1', 'J1.2'))}",
                            out_ok, '输出支路断开或 LED 反接会导致无输出显示', True, 'output', idx, pins_o))
    return rules


def _usb_rules(idx, spec, ctx):
    rules = []
    n_vbus, n_gnd = idx.net_of('J1.A4'), idx.net_of('J1.A1')
    cc1, cc2 = idx.net_of('J1.A5'), idx.net_of('J1.B5')
    cc_ok = (cc1 is not None and cc2 is not None and cc1 != cc2 and cc1 not in (n_vbus, n_gnd)
             and cc2 not in (n_vbus, n_gnd) and _bridge_ok(idx, 'R1', cc1, n_gnd)
             and _bridge_ok(idx, 'R2', cc2, n_gnd))
    rules.append(_bool_rule('cc_pull_downs', 'CC1/CC2 独立下拉',
                            'J1.A5 经独立 R1、J1.B5 经独立 R2 各自下拉到 GND，不得共用或接 VBUS',
                            f'CC1={idx.describe("J1.A5")}；CC2={idx.describe("J1.B5")}；独立下拉={_yn(cc_ok)}',
                            cc_ok, 'CC 下拉缺失或共用会导致 USB-C 受电识别失败', True, 'cc',
                            idx, ('J1.A5', 'J1.B5', 'R1.1', 'R1.2', 'R2.1', 'R2.2')))
    i1a, i1b, i2a, i2b = (idx.net_of(p) for p in ('U2.1', 'U2.6', 'U2.3', 'U2.4'))
    dp = idx.net_of('J1.A6')
    dm = idx.net_of('J1.A7')
    dp_ok = dp is not None and _net_eq(idx, 'J1.A6', 'J1.B6') and _net_eq(idx, 'J1.A6', 'J2.4')
    dm_ok = dm is not None and _net_eq(idx, 'J1.A7', 'J1.B7') and _net_eq(idx, 'J1.A7', 'J2.5')
    channels = (i1a is not None and i1a == i1b and i2a is not None and i2a == i2b and i1a != i2a
                and dp_ok and dm_ok and ((i1a == dp and i2a == dm) or (i1a == dm and i2a == dp)))
    rules.append(_bool_rule('esd_channels', 'USB ESD 通道整组保护',
                            'U2.1/U2.6 与 U2.3/U2.4 各整组保护一条数据线，允许两组整体互换',
                            f'I/O1 整组={_yn(i1a is not None and i1a == i1b)}，I/O2 整组={_yn(i2a is not None and i2a == i2b)}，'
                            f'通道匹配数据线={_yn(channels)}', channels,
                            'ESD 通道拆分或交叉会使 USB2 保护失效', True, 'esd',
                            idx, ('U2.1', 'U2.6', 'U2.3', 'U2.4', 'J1.A6', 'J1.B6', 'J1.A7', 'J1.B7', 'J2.4', 'J2.5')))
    raw_pins = ('J1.A4', 'J1.A9', 'J1.B4', 'J1.B9')
    raw_ok = n_vbus is not None and all(_net_eq(idx, 'J1.A4', p) for p in raw_pins)
    n_5v = idx.net_of('U1.3')
    n_f1a, n_f1b = idx.net_of('F1.1'), idx.net_of('F1.2')
    fuse_ok = (raw_ok and n_f1a is not None and n_f1b is not None and n_f1a != n_f1b
               and {n_f1a, n_f1b} == {n_vbus, n_5v} and _net_eq(idx, 'U2.5', 'J1.A4')
               and idx.net_of('U2.5') != n_5v and _bridge_ok(idx, 'F1', n_vbus, n_5v)
               and _net_eq(idx, 'U1.3', 'J2.1') and _bridge_ok(idx, 'C1', n_5v, n_gnd))
    rules.append(_bool_rule('vbus_fuse', 'VBUS 熔断与 ESD 取电位置',
                            'J1 VBUS 四脚同网并接 U2.5 与 F1 输入；F1 输出独立成 +5V 并接 U1.3/C1.1/J2.1',
                            f'VBUS 四脚同网={_yn(raw_ok)}；F1 分断 VBUS/+5V={_yn(n_f1a is not None and n_f1a != n_f1b)}；'
                            f'U2.5 在熔断前={_yn(_net_eq(idx, "U2.5", "J1.A4"))}',
                            fuse_ok, 'ESD 接错熔断后电源或 F1 短接会使保护失效', True, 'vbus',
                            idx, ('J1.A4', 'J1.A9', 'J1.B4', 'J1.B9', 'F1.1', 'F1.2', 'U2.5', 'U1.3', 'C1.1', 'J2.1')))
    gnd_pins = ('J1.A1', 'J1.A12', 'J1.B1', 'J1.B12', 'J1.SH', 'U2.2', 'U1.1', 'D1.1', 'J2.3')
    gnd_ok = n_gnd is not None and all(_net_eq(idx, 'J1.A1', p) for p in gnd_pins)
    n_3v3 = idx.net_of('U1.2')
    rails_ok = (n_5v is not None and n_3v3 is not None and n_gnd is not None and len({n_vbus, n_5v, n_3v3, n_gnd}) == 4
                and _net_eq(idx, 'U1.2', 'J2.2') and _bridge_ok(idx, 'C1', n_5v, n_gnd)
                and _bridge_ok(idx, 'C2', n_3v3, n_gnd)
                and _bridge_ok(idx, 'R3', n_3v3, idx.net_of('D1.2')) and _net_eq(idx, 'D1.1', 'J1.A1'))
    rules.append(_bool_rule('power_tree', 'GND/5V/3V3 电源树与指示灯极性',
                            'GND 全脚同网；U1.3 输入 +5V、U1.2 输出 +3V3；R3 限流后接 D1.2，D1.1 接 GND',
                            f'GND 全脚同网={_yn(gnd_ok)}；四电源轨互异={_yn(n_5v is not None and n_3v3 is not None and len({n_vbus, n_5v, n_3v3, n_gnd}) == 4)}；'
                            f'3V3 指示极性={_yn(rails_ok)}', gnd_ok and rails_ok,
                            '电源树或指示灯反接会造成电压错误或器件损坏', True, 'power',
                            idx, gnd_pins + ('U1.2', 'U1.3', 'F1.2', 'C2.1', 'R3.1', 'R3.2', 'D1.2', 'J2.1', 'J2.2')))
    sbu_pins = ('J1.A8', 'J1.B8')
    sbu_bad = []
    for pin in sbu_pins:
        net = idx.net_of(pin)
        if net is not None and idx.members(net) != [pin]:
            sbu_bad.append(pin)
    rules.append(_bool_rule('sbu_unused', 'SBU1/SBU2 保持未连接',
                            'J1.A8、J1.B8 不得接入任何网络或彼此相连',
                            'SBU 未接入网络' if not sbu_bad else '违规接入: ' + ', '.join(sbu_bad),
                            not sbu_bad, 'SBU 接入会违反 16P 受电座引脚约束', True, 'nc', idx, sbu_pins))
    return rules


def _relay_rules(idx, spec, ctx):
    rules = []
    n12, n_gnd = idx.net_of('J1.1'), idx.net_of('J1.2')
    n_col = idx.net_of('Q1.1')
    base_ok = (n12 is not None and n_gnd is not None and n12 != n_gnd and n_col not in (None, n12, n_gnd)
               and _net_eq(idx, 'J2.2', 'J1.2') and _net_eq(idx, 'Q1.3', 'J1.2')
               and _bridge_ok(idx, 'R1', idx.net_of('J2.1'), idx.net_of('Q1.2'))
               and _bridge_ok(idx, 'R2', idx.net_of('Q1.2'), n_gnd)
               and _value_ok(spec, 'R1', ctx['net_bom'].get('R1', ('', ''))[0]))
    rules.append(_bool_rule('base_drive', 'NPN 基极驱动与下拉',
                            'J2.1 经满足 Ib_min 的 R1 接 Q1.2；R2 下拉 Q1.2 到 GND；Q1.3 接 GND',
                            f"基极桥接={_yn(_bridge_ok(idx, 'R1', idx.net_of('J2.1'), idx.net_of('Q1.2')))}；"
                            f"下拉={_yn(_bridge_ok(idx, 'R2', idx.net_of('Q1.2'), n_gnd))}；R1 规格={_yn(_value_ok(spec, 'R1', ctx['net_bom'].get('R1', ('', ''))[0]))}",
                            base_ok, '基极驱动或下拉错误会导致继电器不能可靠吸合/关断', True, 'drive',
                            idx, ('J1.1', 'J1.2', 'J2.1', 'J2.2', 'Q1.1', 'Q1.2', 'Q1.3', 'R1.1', 'R1.2', 'R2.1', 'R2.2')))
    k2, k5 = idx.net_of('K1.2'), idx.net_of('K1.5')
    coil_bridge = ((k2 == n12 and k5 == n_col) or (k2 == n_col and k5 == n12))
    coil_ok = (n12 is not None and n_col is not None and n12 != n_col
               and coil_bridge and _net_eq(idx, 'D1.1', 'J1.1')
               and _net_eq(idx, 'D1.2', 'Q1.1') and idx.net_of('D1.1') != idx.net_of('D1.2'))
    rules.append(_bool_rule('coil_flyback', '继电器线圈与续流二极管极性',
                            'K1 线圈 2/5 跨接 +12V 与 COLLECTOR（允许整组对调）；D1.1 阴极接 +12V、D1.2 阳极接 COLLECTOR',
                            f"线圈跨接={_yn(coil_bridge)}；D1.1 在 +12V={_yn(_net_eq(idx, 'D1.1', 'J1.1'))}；"
                            f"D1.2 在 COLLECTOR={_yn(_net_eq(idx, 'D1.2', 'Q1.1'))}",
                            coil_ok, '线圈或续流二极管反接会损坏驱动管或无法释放线圈能量', True, 'coil',
                            idx, ('K1.2', 'K1.5', 'Q1.1', 'D1.1', 'D1.2', 'J1.1')))
    ind_ok = (n12 is not None and n_col is not None and n12 != n_col
              and _bridge_ok(idx, 'R3', n12, idx.net_of('D2.2')) and _net_eq(idx, 'D2.1', 'Q1.1')
              and idx.net_of('D2.2') not in (None, n_col))
    rules.append(_bool_rule('indicator_loop', '吸合指示灯回路与极性',
                            'R3 从 +12V 接 D2.2 阳极，D2.1 阴极接 COLLECTOR',
                            f"R3-D2.2 桥接={_yn(_bridge_ok(idx, 'R3', n12, idx.net_of('D2.2')))}；"
                            f"D2.1 在 COLLECTOR={_yn(_net_eq(idx, 'D2.1', 'Q1.1'))}",
                            ind_ok, '指示灯极性或回路错误会不亮或反灌', True, 'indicator',
                            idx, ('J1.1', 'Q1.1', 'R3.1', 'R3.2', 'D2.1', 'D2.2')))
    contacts_ok = (_net_eq(idx, 'K1.1', 'J3.1') and _net_eq(idx, 'K1.3', 'J3.2')
                   and _net_eq(idx, 'K1.4', 'J3.3')
                   and len({idx.net_of('K1.1'), idx.net_of('K1.3'), idx.net_of('K1.4')}) == 3
                   and None not in (idx.net_of('K1.1'), idx.net_of('K1.3'), idx.net_of('K1.4')))
    rules.append(_bool_rule('contact_mapping', 'COM/NO/NC 触点输出映射',
                            'K1.1-J3.1(COM)、K1.3-J3.2(NO)、K1.4-J3.3(NC) 各自成网且三网互异',
                            f"COM={_yn(_net_eq(idx, 'K1.1', 'J3.1'))}，NO={_yn(_net_eq(idx, 'K1.3', 'J3.2'))}，"
                            f"NC={_yn(_net_eq(idx, 'K1.4', 'J3.3'))}",
                            contacts_ok, '触点映射错误会导致负载输出端子功能错乱', True, 'contact',
                            idx, ('K1.1', 'K1.3', 'K1.4', 'J3.1', 'J3.2', 'J3.3')))
    return rules


IB_MIN_A = 5.0 * ((12.6 - 0.25) / (360.0 * 0.9) + (12.6 - 1.8 - 0.25) / 2200.0) / 200.0


def _ohms_window(lo, hi):
    def check(value):
        ohms = _resistance(value)
        return ohms is not None and lo - 1e-6 <= ohms <= hi + 1e-6
    return check


def _relay_r1_ok(value):
    ohms = _resistance(value)
    return bool(ohms is not None and 820 - 1e-6 <= ohms <= 1780 + 1e-6
                and (2.97 - 0.9) / ohms - 0.9 / 10000 >= IB_MIN_A - 1e-12)


def _open_r1_ok(value):
    limits = _led_current_range(value)
    return bool(limits and limits[0] >= 2 - 1e-9 and limits[1] <= 4 + 1e-9)


def _value_ok(spec, ref, value):
    rule = spec.get('value_rules', {}).get(ref)
    if callable(rule):
        return bool(rule(value))
    return (value or '').strip() == spec['values'].get(ref)


def _footprint_ok(spec, ref, fp):
    fp = (fp or '').strip()
    if spec.get('footprint_fn'):
        return bool(spec['footprint_fn'](ref, fp))
    rule = spec.get('footprint_rules', {}).get(ref)
    if callable(rule):
        return bool(rule(fp))
    if isinstance(rule, str):
        return fp == rule
    pattern = spec.get('footprint_patterns', {}).get(ref)
    if pattern:
        return bool(re.search(pattern, fp, re.I))
    return bool(fp)


def _part_ok(spec, ref, value, fp):
    return _value_ok(spec, ref, value) and _footprint_ok(spec, ref, fp)


def _inside(point, edge):
    if not edge:
        return False
    x0, y0, x1, y1 = edge
    return x0 - 1e-9 <= point[0] <= x1 + 1e-9 and y0 - 1e-9 <= point[1] <= y1 + 1e-9


def _min_dist_ok(points, limit):
    pts = list(points)
    return all(math.hypot(a[0] - b[0], a[1] - b[1]) >= limit - 1e-6
               for i, a in enumerate(pts) for b in pts[i + 1:])


def _pt_seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _seg_dist(a, b, c, d):
    def cross(o, u, v):
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])
    if cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0:
        return 0.0
    return min(_pt_seg_dist(a, c, d), _pt_seg_dist(b, c, d), _pt_seg_dist(c, a, b), _pt_seg_dist(d, a, b))


def _node_net_ids(node):
    net = judge._kid(node, 'net')
    if not net or len(net) < 2:
        return frozenset()
    ids = {str(net[1])}
    if len(net) > 2:
        ids.add(str(net[2]))
    return frozenset(x for x in ids if x)


def _pcb_segments(pcb_tree):
    out = []
    for seg in judge._kids(pcb_tree, 'segment'):
        w = judge._kid(seg, 'width')
        width = judge._num(w[1]) if w and len(w) > 1 else 0.0
        out.append((width, _node_net_ids(seg), judge._xy(judge._kid(seg, 'start')),
                    judge._xy(judge._kid(seg, 'end'))))
    return out


def _power_net_names(spec, fps, pcb_tree=None):
    """Return all PCB numeric IDs and names belonging to power/pads nets."""
    token_sets = []
    power_pad_tokens = {}

    def net_tokens(node):
        nt = judge._kid(node, 'net') if isinstance(node, list) else None
        if not nt or len(nt) < 2:
            return set()
        out = {str(nt[1])}
        if len(nt) > 2 and str(nt[2]):
            out.add(str(nt[2]))
        return {x for x in out if x}

    def walk(node, current_ref=None):
        if not isinstance(node, list) or not node:
            return
        tag = node[0]
        ref = current_ref
        if tag == 'footprint':
            rp = judge._prop(node, 'Reference')
            ref = rp[2] if rp and len(rp) > 2 else current_ref
        if tag in ('pad', 'segment', 'via', 'net'):
            toks = net_tokens(node)
            if toks:
                token_sets.append(toks)
                if tag == 'pad' and ref and len(node) > 1:
                    power_pad_tokens[(ref, str(node[1]))] = toks
        for child in node:
            if isinstance(child, list):
                walk(child, ref)

    if pcb_tree is not None:
        walk(pcb_tree)
    token_map = {}
    for toks in token_sets:
        for tok in toks:
            token_map.setdefault(tok, set()).update(toks)
    changed = True
    while changed:
        changed = False
        for tok in list(token_map):
            expanded = set().union(*(token_map.get(t, {t}) for t in token_map[tok]))
            if expanded != token_map[tok]:
                token_map[tok] = expanded
                changed = True

    power_ids = set(spec.get('power_net_names', ()))
    for ref, pin in spec.get('power_pads', ()):
        toks = power_pad_tokens.get((ref, pin), set())
        for tok in toks:
            power_ids.update(token_map.get(tok, {tok}))
    for ref, pin in spec.get('power_pads', ()):
        for pad in (fps.get(ref) or {}).get('pads', []):
            if pad[0] == pin and pad[3]:
                power_ids.add(pad[3])
    return power_ids


def _relay_isolation(pcb_tree, spec, fps):
    contact_pads = set(spec.get('contact_pads', ()))
    contact_nets = set(spec.get('contact_net_names', ()))
    for ref, pin in contact_pads:
        for pad in (fps.get(ref) or {}).get('pads', []):
            if pad[0] == pin and pad[3]:
                contact_nets.add(pad[3])
    pads = []
    for f in judge._kids(pcb_tree, 'footprint'):
        rp = judge._prop(f, 'Reference')
        ref = rp[2] if rp and len(rp) > 2 else next(
            (t[2] for t in judge._kids(f, 'fp_text') if len(t) > 2 and t[1] == 'reference'), '')
        tr = judge._kid(f, 'transform')
        if tr:
            fx, fy = judge._xy(judge._kid(tr, 'translate')) or (0.0, 0.0)
            rot = judge._kid(tr, 'rotate')
            ang = judge._num(rot[1]) if rot and len(rot) > 1 else 0.0
        else:
            at = judge._kid(f, 'at')
            fx, fy = judge._xy(at) or (0.0, 0.0)
            ang = judge._num(at[3]) if at and len(at) > 3 else 0.0
        rad = math.radians(ang)
        for p in judge._kids(f, 'pad'):
            pxy = judge._xy(judge._kid(p, 'at'))
            if not pxy:
                continue
            sx, sy = judge._xy(judge._kid(p, 'size')) or (0.0, 0.0)
            px, py = pxy
            gx = fx + px * math.cos(rad) + py * math.sin(rad)
            gy = fy - px * math.sin(rad) + py * math.cos(rad)
            pads.append(((ref, str(p[1])), gx, gy, math.hypot(sx, sy) / 2.0, _node_net_ids(p)))
    contact, other = [], []
    for (ref, pin), gx, gy, r, nets in pads:
        if (ref, pin) in contact_pads:
            contact_nets.update(nets)
    for (ref, pin), gx, gy, r, nets in pads:
        item = ((gx, gy), (gx, gy), r)
        (contact if (ref, pin) in contact_pads or nets & contact_nets else other).append(item)
    segs = _pcb_segments(pcb_tree)
    for w, net_ids, st, en in segs:
        if st and en:
            item = (st, en, max(0.0, w / 2.0))
            (contact if net_ids & contact_nets else other).append(item)
    for via in judge._kids(pcb_tree, 'via'):
        at = judge._xy(judge._kid(via, 'at'))
        if at:
            vs = judge._kid(via, 'size')
            diam = judge._num(vs[1]) if vs and len(vs) > 1 else 0.0
            item = (at, at, max(0.0, diam / 2.0))
            (contact if _node_net_ids(via) & contact_nets else other).append(item)
    zones = len(judge._kids(pcb_tree, 'zone'))
    min_gap = None
    if contact and other:
        min_gap = min(_seg_dist(a1, a2, b1, b2) - ra - rb
                      for a1, a2, ra in contact for b1, b2, rb in other)
    return dict(min_gap=min_gap, zones=zones, contact_nets=contact_nets)


def _flow_ok(spec, pos):
    if spec.get('flow_fn'):
        return bool(spec['flow_fn'](pos))
    flow = spec['flow']
    return all(pos.get(flow[i]) and pos.get(flow[i + 1]) and pos[flow[i]][0] < pos[flow[i + 1]][0]
               for i in range(len(flow) - 1))


def _board_ok(edge, spec):
    if not edge:
        return False
    x0, y0, x1, y1 = edge
    bx, by, bw, bh, tol = spec['board']
    return (abs((x1 - x0) - bw) <= tol + 1e-6 and abs((y1 - y0) - bh) <= tol + 1e-6
            and abs(x0 - bx) <= tol + 1e-6 and abs(y0 - by) <= tol + 1e-6)


def _key_layout(spec, fps, edge, flow_ok):
    if spec['task_id'] == 'usb-c-sink':
        j1 = fps.get('J1')
        u2 = fps.get('U2')
        j1_ok = bool(j1 and abs(j1['pos'][0] - 105.5) <= 1 + 1e-6
                     and abs(j1['pos'][1] - 97.5) <= 2 + 1e-6 and edge
                     and all(_inside((p[1], p[2]), edge) for p in j1.get('pads', [])))
        dist = (math.hypot(j1['pos'][0] - u2['pos'][0], j1['pos'][1] - u2['pos'][1])
                if j1 and u2 else None)
        u2_ok = dist is not None and dist <= 12 + 1e-6
        ok = flow_ok and j1_ok and u2_ok
        note = (f"x 流向={_yn(flow_ok)}，J1 贴边/焊盘在板内={_yn(j1_ok)}，"
                f"dist(J1,U2)={('%.2f mm' % dist) if dist is not None else '—'}（需 ≤12 mm）")
        return ok, note
    order = ' < '.join(spec['flow'])
    return flow_ok, f'x 流向需满足 {order}（{"达标" if flow_ok else "不达标"}）'


def _rule_note(rule):
    return f"{rule['name']}={STATUS_LABEL[rule['status']]}：{rule['actual'][:180]}"


def _score_task(task_id, folder, review, state=None, project=None, starter_dir=None,
                starter_review=None, reference_path=None):
    """Unified V2 six-group scorer for the six non-chaser tasks using the shared pipeline."""
    spec = TASK_SPECS[task_id]
    ctx = _prepare_evidence(spec, folder, review, state, project=project, starter_dir=starter_dir,
                            starter_review=starter_review, reference_path=reference_path)
    folder, review = ctx['folder'], ctx['review']
    sch, pcb_tree, pcb, fp_count = ctx['sch'], ctx['pcb_tree'], ctx['pcb'], ctx['fp_count']
    net_root, net_ok, net_usable = ctx['net_root'], ctx['net_ok'], ctx['net_usable']
    erc_info, drc_info = ctx['erc_info'], ctx['drc_info']
    refs, n, syms, fps = ctx['refs'], ctx['n'], ctx['syms'], ctx['fps']
    sch_ok, fp_nodes_exact = ctx['sch_ok'], ctx['fp_nodes_exact']
    evidence_complete, evidence_issues = ctx['evidence_complete'], ctx['evidence_issues']
    func, rule_map, net_bom = ctx['func'], ctx['rule_map'], ctx['net_bom']
    rule_check = ctx['rule_check']
    all_bom, widths, tracks_ok, min_w = ctx['all_bom'], ctx['widths'], ctx['tracks_ok'], ctx['min_w']
    drc_err_items, open_n, par_n, erc_n = (ctx['drc_err_items'], ctx['open_n'], ctx['par_n'], ctx['erc_n'])
    net_part_ok = {ref: bool(net_usable and ref in net_bom
                             and _part_ok(spec, ref, net_bom[ref][0], net_bom[ref][1])) for ref in refs}

    items = []

    def add(group, name, got, limit, note):
        clean_got = round(max(0.0, min(float(limit), float(got))), 4)
        items.append(dict(group=group, name=name, got=clean_got, max=limit,
                          ok=clean_got >= float(limit), note=note))

    guard = '' if net_usable else '（网表缺失/陈旧或原理图不完整，网络分不计）'
    matched = func['matched_nets'] if net_usable else 0
    add('电路功能', '目标网络匹配', (15.0 * matched / spec['net_count']) if net_usable else 0, 15,
        f"匹配 {matched}/{spec['net_count']} 个目标网络，按比例折算{guard}")
    full_rule = rule_map.get('full_pins')
    add('电路功能', '完整引脚与允许拓扑', 5 if (net_usable and full_rule and full_rule['ok']) else 0, 5,
        (_rule_note(full_rule) if full_rule else '完整引脚与拓扑规则缺失') + guard)
    for rule_id, weight, name in spec['functional_score_rules']:
        rule = rule_map.get(rule_id)
        ok = bool(net_usable and rule and rule['ok'])
        add('电路功能', name, weight if ok else 0, weight,
            (_rule_note(rule) if rule else '规则缺失') + guard)

    comp_max = [round(10.0 / n, 2)] * (n - 1)
    comp_max.append(round(10.0 - sum(comp_max), 2))
    for ref, mx in zip(refs, comp_max):
        if ref in net_bom:
            v, fp = net_bom[ref]
        else:
            v, fp = (syms.get(ref, {}).get('value', ''), syms.get(ref, {}).get('fp', ''))
        ok = bool(v or fp) and _part_ok(spec, ref, v, fp)
        need = spec['values'][ref]
        note = (f'Value={v}、封装={fp} 符合规格' if ok else
                f'实际 Value={v or "缺失"}（需 {need} 或题面允许口径），封装={fp or "缺失"}（需规格封装）')
        add('元件与封装', ref, mx if ok else 0, mx, note)

    have_pos = bool(sch and all(r in syms and syms[r]['pos'] for r in refs))
    pos_map = {r: syms[r]['pos'] for r in refs if r in syms and syms[r]['pos']}
    flow_sch = have_pos and _flow_ok(spec, pos_map)
    add('原理图可读性', '信号流向', 3 if flow_sch else 0, 3,
        ('位置达标，' if flow_sch else '位置不符，') + ' → '.join(spec['flow']) + f'（{GEOMETRY_NOTE}）')
    sch_sp = have_pos and _min_dist_ok(pos_map.values(), 8)
    add('原理图可读性', '间距与分区', 3 if sch_sp else 0, 3,
        (f'全部 {n} 件在位且原点两两间距 ≥8 mm' if sch_sp else '器件缺失或原理图间距不足 8 mm') + f'（{GEOMETRY_NOTE}）')
    w_ok = bool(sch and sch['wires'] >= spec['min_wires'] and sch['wlen'] >= spec['min_wlen'])
    add('原理图可读性', '导线与连接', 3 if w_ok else 0, 3,
        (f"导线 {sch['wires']} 段、总长 {sch['wlen']:.0f} mm" if sch else '原理图缺失') +
        f"（需 ≥{spec['min_wires']} 段、≥{spec['min_wlen']} mm）")
    vis_ok = (have_pos and all(syms[r]['ref_vis'] and syms[r]['val_vis'] for r in refs)
              and bool(sch) and sch['overlaps'] == 0)
    add('原理图可读性', '标注清晰', 3 if vis_ok else 0, 3,
        f"可见位号与值完整、文字重叠 {sch['overlaps'] if sch else '—'} 处（需 0）")
    refs_exact = bool(sch and set(syms) == set(refs))
    add('原理图可读性', '器件集合完整', 3 if refs_exact else 0, 3,
        f"原理图物理器件 {len(syms)}/{n}，位号集合{'一致' if refs_exact else '不一致'}")

    edge = ctx['edge']
    board_ok = bool(pcb and _board_ok(edge, spec))
    front_ok = bool(pcb and edge and fp_nodes_exact and all(
        fps[r]['layer'] == 'F.Cu' and _inside(fps[r]['pos'], edge) for r in refs))
    inside_ok = bool(pcb and edge and len(fps) == n and all(_inside(fps[r]['pos'], edge) for r in refs))
    pcb_pos = {r: fps[r]['pos'] for r in refs if r in fps}
    flow_pcb = len(pcb_pos) == n and _flow_ok(spec, pcb_pos)
    spacing_ok = len(pcb_pos) == n and _min_dist_ok(pcb_pos.values(), 5)
    key_ok, key_note = _key_layout(spec, fps, edge, flow_pcb)
    interface_refs = spec.get('interface_refs', ('J1',))
    interfaces_ok = all(r in fps for r in interface_refs)
    box_w = f"{edge[2] - edge[0]:.1f}×{edge[3] - edge[1]:.1f}" if edge else '—'
    add('PCB 布局', '关键定位', 4 if key_ok else 0, 4, key_note)
    add('PCB 布局', '板框与接口', 3 if (board_ok and interfaces_ok) else 0, 3,
        f"板框 {box_w}（目标 {spec['board'][2]}×{spec['board'][3]}，容差 {spec['board'][4]} mm），"
        f"接口 {','.join(interface_refs)} 在位={_yn(interfaces_ok)}")
    add('PCB 布局', '正面安装', 2 if front_ok else 0, 2,
        f'全部 {n} 个目标封装正面且在板框内={"是" if front_ok else "否"}')
    add('PCB 布局', '布局间距', 4 if (inside_ok and spacing_ok) else 0, 4,
        f"板内={_yn(inside_ok)}，原点两两间距 ≥5 mm={_yn(spacing_ok)}")

    courtyard_errs = [it for it in drc_err_items if it['type'] in COURTYARD_TYPES]
    add('PCB 布局', '装配边界', 2 if (drc_info['ok'] and fp_nodes_exact and not courtyard_errs) else 0, 2,
        f"装配/courtyard 类 DRC 错误 {len(courtyard_errs)} 项（需 0）" if drc_info['ok']
        else 'DRC 报告缺失/无效，无法核实装配边界')

    segments = _pcb_segments(pcb_tree) if pcb_tree else []
    min_tracks_ok = len(widths) >= spec['min_tracks']
    power_nets = _power_net_names(spec, fps, pcb_tree) if pcb else set()
    power_width = spec.get('power_width', 0.0)
    power_ok = (not power_width) or all(w >= power_width - 1e-6 for w, ids, _st, _en in segments if ids & power_nets)
    zones = len(judge._kids(pcb_tree, 'zone')) if pcb_tree else 0
    no_zones_ok = (not spec.get('no_zones')) or zones == 0
    add('PCB 布线', '布通', 4 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and open_n == 0) else 0, 4,
        f"未连接 {open_n if open_n is not None else '—'}（需 0 且实有走线），走线 {len(widths)} 段，封装 {fp_count}/{n}")
    tw_errs = [it for it in drc_err_items if it['type'] in TRACK_WIDTH_DRC_TYPES]
    add('PCB 布线', '线宽', 2 if (tracks_ok and min_w >= 0.25 - 1e-6 and not tw_errs and min_tracks_ok
                                  and power_ok and no_zones_ok) else 0, 2,
        f'最小线宽 {min_w:.2f}mm（需 ≥0.25mm），走线 {len(widths)} 段（需 ≥{spec["min_tracks"]}），'
        f'功率网线宽 ≥{power_width or 0.25}mm={_yn(power_ok)}，zone={zones}，track_width DRC 错误 {len(tw_errs)} 项')
    sc_items = [it for it in drc_err_items if it['type'] in SHORT_CROSS_TYPES]
    n_short = sum(1 for it in sc_items if it['type'] == 'shorting_items')
    n_cross = sum(1 for it in sc_items if it['type'] == 'tracks_crossing')
    add('PCB 布线', '无异网交叉及短路', 5 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and not sc_items) else 0, 5,
        f'短路错误 {n_short}、交叉错误 {n_cross} 项（均需 0）' if drc_info['ok'] else 'DRC 报告缺失/无效，无法核实交叉短路')

    extra79 = []
    isolation_ok = False
    if spec.get('isolation'):
        iso = _relay_isolation(pcb_tree, spec, fps) if pcb_tree else dict(min_gap=None, zones=0)
        gap = iso['min_gap']
        isolation_ok = bool(pcb_tree and fp_nodes_exact and iso['zones'] == 0
                            and gap is not None and gap >= 2.0 - 1e-6)
        add('PCB 布线', '隔离间距', 4 if isolation_ok else 0, 4,
            f"触点侧与非触点侧铜边缘最小间距 {gap:.2f} mm（需 ≥2.00），zone {iso['zones']} 个（需 0）"
            if gap is not None else f'焊盘/铜几何不足，zone {iso["zones"]} 个（需 ≥2.00 mm 且 zone=0）')
        if gap is not None and gap < 2.0 - 1e-6:
            extra79.append(('确认触点隔离间距不足', f'触点侧与非触点侧最小铜间距 {gap:.2f} mm < 2.00 mm'))
    else:
        ce_items = [it for it in drc_err_items if it['type'] in CLEAR_EDGE_TYPES]
        add('PCB 布线', '间距与板边', 4 if (drc_info['ok'] and tracks_ok and fp_nodes_exact and not ce_items) else 0, 4,
            f'间距与板边类错误 {len(ce_items)} 项（需 0）' if drc_info['ok'] else 'DRC 报告缺失/无效，无法核间距板边')

    net_parts = len(all_bom) if net_ok else 0
    add('工程验证', 'ERC', 4 if (erc_info['ok'] and erc_n == 0 and sch_ok and net_usable and net_parts == n) else 0, 4,
        f"ERC 非警告错误 {erc_n if erc_n is not None else '—'}（需 0），网表器件 {net_parts}/{n}")
    add('工程验证', '图板一致', 4 if (drc_info['ok'] and par_n == 0 and fp_nodes_exact and sch_ok and net_usable) else 0, 4,
        f"图板一致性差异 {par_n if par_n is not None else '—'}（需 0），封装 {fp_count}/{n}")
    other_errs = [it for it in drc_err_items if it['type'] not in spec['owned_drc_types']]
    add('工程验证', 'DRC 其余检查', 4 if (drc_info['ok'] and fp_nodes_exact and not other_errs) else 0, 4,
        f'布线/布局已覆盖类型之外的 DRC 非警告错误 {len(other_errs)} 项（需 0）' if drc_info['ok']
        else 'DRC 报告缺失/无效，本项不计分')
    silk_items = pcb['silk_items'] if pcb else 0
    has_plus = any('+' in t for t in (pcb['silk_texts'] if pcb else []))
    silk_ok = bool(pcb and fp_nodes_exact and silk_items >= spec['min_silk'] and has_plus)
    add('工程验证', '丝印与极性', 3 if silk_ok else 0, 3,
        f"正面丝印 {silk_items} 个（需 ≥{spec['min_silk']}），电源/极性“+”标识 {'有' if has_plus else '无'}")

    hard_gates = []

    def gate(name, ok, pass_note, fail_note):
        hard_gates.append(dict(name=name, ok=bool(ok), note=pass_note if ok else fail_note))

    gate('证据完整可复核', evidence_complete, '源文件与网表/ERC/DRC 报告齐全、可解析且网表未陈旧',
         '复核不完整（缺报告、解析失败、网表陈旧或源文件不可用）：' + '；'.join(evidence_issues))
    gate('BOM 与位号硬门槛', net_usable and bool(func.get('netlist_check') and func['netlist_check']['bom']),
         f'{n} 件位号、Value、封装完全符合题面规格',
         f'网表不可用或 {n} 件位号/Value/封装不符合题面规格')
    gate('网表连接硬门槛', net_usable and bool(func.get('netlist_check') and func['netlist_check']['wiring']),
         f"{spec['net_count']} 个目标网络与全部引脚匹配允许拓扑",
         '网表连接不符硬门槛（缺/错网络: ' + '；'.join((func.get('netlist_check') or {}).get('missing', [])[:3]) + '）')
    gate('规格封装正确', net_usable and all(net_part_ok.values()),
         '全部器件 Value/阻值窗口与封装符合题面规格', '部分器件 Value/阻值窗口或封装不符合题面规格')
    gate('PCB 封装数量', bool(pcb and fp_count == n and fp_nodes_exact),
         f'PCB 封装 {n} 个且位号集合匹配', f'PCB 封装数 {fp_count}（需 {n} 个目标封装且源文件可解析）')
    gate('核心功能通过', net_usable and func.get('core_status') == 'pass',
         '全部核心功能规则通过',
         '核心功能无法推断或确证失败：' + '；'.join(
             f"{r['name']}（{STATUS_LABEL[r['status']]}）" for r in func['rules']
             if r['core'] and r['status'] != 'pass')[:240])
    gate('ERC 零错误', erc_info['ok'] and erc_info['errors'] == 0, 'ERC 非警告错误 0',
         f"ERC 非警告错误 {erc_info['errors'] if erc_info['ok'] else '报告不可用'}（需 0）")
    gate('DRC 零错误', drc_info['ok'] and drc_info['errors'] == 0, 'DRC 非警告错误 0',
         f"DRC 非警告错误 {drc_info['errors'] if drc_info['ok'] else '报告不可用'}（需 0）")
    gate('未连接零项', drc_info['ok'] and open_n == 0, '未连接项 0',
         f"未连接 {open_n if open_n is not None else '报告不可用'}（需 0）")
    gate('图板差异零项', drc_info['ok'] and par_n == 0, '图板一致性差异 0',
         f"图板差异 {par_n if par_n is not None else '报告不可用'}（需 0）")
    gate('板框几何约束', board_ok, f"板框 {spec['board'][2]}×{spec['board'][3]} 位置符合",
         f"板框尺寸或左上角位置不符（需 {spec['board'][2]}×{spec['board'][3]} @ ({spec['board'][0]},{spec['board'][1]})）")
    gate('正面安装与板内约束', front_ok and inside_ok, f'{n} 个封装全部正面且位于板框内',
         '存在背面封装、封装缺失或原点超出板框')
    gate('布局流向与间距约束', flow_pcb and spacing_ok, 'x 流向与 ≥5 mm 间距均达标',
         f"x 流向={_yn(flow_pcb)}，≥5 mm 间距={_yn(spacing_ok)}")
    gate('关键定位约束', key_ok, '题面关键器件定位达标', key_note)
    gate('实有走线', tracks_ok, f'存在实有走线 {len(widths)} 段', 'PCB 无可解析走线段')
    if spec.get('isolation'):
        gate('触点隔离与无铺铜', isolation_ok, '触点隔离间距 ≥2.0 mm 且 zone=0',
             '触点隔离间距不足 2.0 mm 或 PCB 存在 zone 铺铜')
    gate('无规则降级或新增豁免', rule_check['status'] == 'ok', rule_check['note'], rule_check['note'])

    sim = dict(state.get('simulation')) if isinstance(state, dict) and isinstance(state.get('simulation'), dict) else {}
    sim_fail = spec['task_id'] == 'open-led' and sim.get('status') == 'fail'
    if sim_fail:
        hard_gates.append(dict(name='SPICE 独立复核', ok=False,
                               note=sim.get('note') or 'ngspice 双工况与公式结果不一致'))
    extra_meta = {'sim_fail': sim_fail} if sim_fail else {}
    if spec['task_id'] == 'open-led':
        value = net_bom.get('R1', (syms.get('R1', {}).get('value', ''), ''))[0]
        limits = _led_current_range(value)
        sim_out = dict(sim)
        sim_out.setdefault('formula_currents_mA', list(limits) if limits else None)
        sim_out.setdefault('status', 'not_run' if limits else 'unknown')
        sim_out.setdefault('method', 'worst_case_formula')
        sim_out.setdefault('note', '离线评分采用最坏工况公式；ngspice 双工况由独立复核执行')
        extra_meta['simulation'] = sim_out
    return _finalize_task_score(spec, ctx, items, hard_gates, extra79=extra79, extra_meta=extra_meta)


TASK_ROOT = Path(__file__).resolve().parent.parent / 'task'


def _swap_groups(groups, mapping):
    return [' '.join(mapping.get(tok, tok) for tok in group.split()) for group in groups]


def _make_spec(task_id, project, task_version, starter, values, nonpolar, topology_groups, net_names,
               flow, board, min_wires, min_wlen, min_tracks, min_silk, **kw):
    pins_by_ref = kw.pop('pins_by_ref', None)
    if pins_by_ref is None:
        pins_by_ref = {ref: tuple(str(i) for i in range(1, {'U1': 8, 'U2': 16}.get(ref, 2) + 1))
                       for ref in values}
    nc_pins = frozenset(kw.pop('nc_pins', ()))
    all_pins = tuple(f'{ref}.{pin}' for ref, pins in pins_by_ref.items() for pin in pins)
    expected_pins = Counter(p for p in all_pins if p not in nc_pins)
    topo_groups = tuple(tuple(_norm_groups(groups, nonpolar)) for groups in topology_groups)
    topologies = tuple(Counter(groups) for groups in topo_groups)
    owned = kw.pop('owned_drc_types', SHORT_CROSS_TYPES | CLEAR_EDGE_TYPES | COURTYARD_TYPES | TRACK_WIDTH_DRC_TYPES)
    scope = kw.pop('scope_note',
                   '仅验证指定电路的网表连接、器件规格与 PCB/原理图几何证据，未进行 SPICE 仿真或实物验证；'
                   '几何/文本包围盒为估算指标')
    spec = dict(
        task_id=task_id, task_version=task_version, project=project,
        starter_dir=TASK_ROOT / starter, values=dict(values), nonpolar=frozenset(nonpolar),
        topology_groups=topo_groups, topologies=topologies, net_count=len(topo_groups[0]),
        net_names=tuple(net_names), pins_by_ref={k: tuple(v) for k, v in pins_by_ref.items()},
        nc_pins=nc_pins, all_pins=all_pins, pins=expected_pins,
        flow=tuple(flow), board=tuple(board), min_wires=min_wires, min_wlen=min_wlen,
        min_tracks=min_tracks, min_silk=min_silk, owned_drc_types=frozenset(owned),
        scope_note=scope, interface_refs=('J1',),
        custom_rules=(), custom_rule_meta=(), functional_score_rules=(),
        power_anchor='J1.1', ground_anchor='J1.2', power_pins=None, ground_pins=None,
        power_net_names=(), power_pads=(), power_width=0.0, no_zones=False, isolation=False,
        contact_pads=(), contact_net_names=(),
    )
    spec.update(kw)
    return spec


_USB_VALUES = {
    'J1': 'USB-C', 'R1': '5.1k', 'R2': '5.1k', 'F1': '500mA', 'U2': 'USBLC6-2SC6',
    'U1': 'AMS1117-3.3', 'C1': '10u', 'C2': '22u', 'R3': '1k', 'D1': 'GREEN', 'J2': 'OUT',
}
_USB_FOOTPRINTS = {
    'J1': 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12',
    'R1': 'Resistor_SMD:R_0805_2012Metric', 'R2': 'Resistor_SMD:R_0805_2012Metric',
    'F1': 'Fuse:Fuse_1206_3216Metric', 'U2': 'Package_TO_SOT_SMD:SOT-23-6',
    'U1': 'Package_TO_SOT_SMD:SOT-223-3_TabPin2', 'C1': 'Capacitor_SMD:C_0805_2012Metric',
    'C2': 'Capacitor_SMD:C_1206_3216Metric', 'R3': 'Resistor_SMD:R_0805_2012Metric',
    'D1': 'LED_SMD:LED_0805_2012Metric',
    'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical',
}
_USB_GROUPS = [
    'J1.A4 J1.A9 J1.B4 J1.B9 F1.1 U2.5',
    'J1.A1 J1.A12 J1.B1 J1.B12 J1.SH U2.2 U1.1 R1.2 R2.2 C1.2 C2.2 D1.1 J2.3',
    'J1.A5 R1.1', 'J1.B5 R2.1', 'J1.A6 J1.B6 U2.1 U2.6 J2.4',
    'J1.A7 J1.B7 U2.3 U2.4 J2.5', 'F1.2 U1.3 C1.1 J2.1', 'U1.2 C2.1 R3.1 J2.2', 'R3.2 D1.2',
]
_USB_ESD = {'U2.1': 'U2.3', 'U2.6': 'U2.4', 'U2.3': 'U2.1', 'U2.4': 'U2.6'}
_USB_PINS = {
    'J1': ('A1', 'A12', 'B1', 'B12', 'SH', 'A4', 'A9', 'B4', 'B9', 'A5', 'B5', 'A6', 'B6', 'A7', 'B7', 'A8', 'B8'),
    'R1': ('1', '2'), 'R2': ('1', '2'), 'F1': ('1', '2'), 'U2': ('1', '2', '3', '4', '5', '6'),
    'U1': ('1', '2', '3'), 'C1': ('1', '2'), 'C2': ('1', '2'), 'R3': ('1', '2'),
    'D1': ('1', '2'), 'J2': ('1', '2', '3', '4', '5'),
}
_USB_POWER_PINS = ('J1.A4', 'J1.A9', 'J1.B4', 'J1.B9', 'U1.3', 'J2.1')
_USB_GROUND_PINS = ('J1.A1', 'J1.A12', 'J1.B1', 'J1.B12', 'J1.SH', 'U2.2', 'U1.1', 'D1.1', 'J2.3')
_USB_POWER_PADS = (('J1', 'A4'), ('U2', '5'), ('U1', '3'), ('J2', '1'), ('F1', '2'),
                   ('U1', '1'), ('J1', 'A1'), ('J2', '3'), ('D1', '1'))

_RELAY_VALUES = {
    'J1': 'PWR', 'J2': 'CTRL', 'K1': 'G5LE-1', 'Q1': 'BC547B', 'R1': '820~1780Ω', 'R2': '10k',
    'R3': '2.2k', 'C1': '100n', 'D1': '1N4007', 'D2': 'RED', 'J3': 'LOAD',
}
_RELAY_FOOTPRINTS = {
    'J1': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'J2': 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
    'K1': 'Relay_THT:Relay_SPDT_Omron-G5LE-1', 'Q1': 'Package_TO_SOT_THT:TO-92_Inline',
    'R1': 'Resistor_SMD:R_0805_2012Metric', 'R2': 'Resistor_SMD:R_0805_2012Metric',
    'R3': 'Resistor_SMD:R_0805_2012Metric', 'C1': 'Capacitor_SMD:C_0805_2012Metric',
    'D1': 'Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal', 'D2': 'LED_THT:LED_D3.0mm',
    'J3': 'Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical',
}
_RELAY_GROUPS = [
    'J1.1 K1.2 D1.1 R3.1 C1.1', 'J1.2 J2.2 Q1.3 R2.2 C1.2', 'J2.1 R1.1',
    'R1.2 R2.1 Q1.2', 'Q1.1 K1.5 D1.2 D2.1', 'R3.2 D2.2',
    'K1.1 J3.1', 'K1.3 J3.2', 'K1.4 J3.3',
]
_RELAY_COIL = {'K1.2': 'K1.5', 'K1.5': 'K1.2'}
_RELAY_PINS = {
    'J1': ('1', '2'), 'J2': ('1', '2'), 'K1': ('1', '2', '3', '4', '5'),
    'Q1': ('1', '2', '3'), 'R1': ('1', '2'), 'R2': ('1', '2'), 'R3': ('1', '2'),
    'C1': ('1', '2'), 'D1': ('1', '2'), 'D2': ('1', '2'), 'J3': ('1', '2', '3'),
}
_RELAY_CONTACT_PADS = frozenset({('K1', '1'), ('K1', '3'), ('K1', '4'), ('J3', '1'), ('J3', '2'), ('J3', '3')})
_RELAY_POWER_PADS = frozenset({
    ('J1', '1'), ('K1', '2'), ('K1', '5'), ('D1', '1'), ('J1', '2'), ('J2', '2'), ('Q1', '3'),
    ('Q1', '1'), ('D1', '2'), ('D2', '1'), ('K1', '1'), ('J3', '1'), ('K1', '3'), ('J3', '2'),
    ('K1', '4'), ('J3', '3'),
})


CHASER_SPEC = _make_spec(
    'led-chaser', 'Chase', 1, 'Starter', CHASER_VALUES, CHASER_NONPOLAR, [CHASER_NETS],
    ['+5V', 'GND', '放电节点', '定时节点', '控制端', '时钟', '复位',
     'Q0-D1', 'D1 阳极', 'Q1-D2', 'D2 阳极', 'Q2-D3', 'D3 阳极', 'Q3-D4', 'D4 阳极', 'Q4-D5', 'D5 阳极'],
    ('U1', 'U2', 'D1'), (100, 80, 60, 38, 1), 30, 400, 20, 20,
    pins_by_ref={ref: tuple(str(i) for i in range(1, {'U1': 8, 'U2': 16}.get(ref, 2) + 1)) for ref in REFS20},
    nc_pins=CHASER_NC, footprint_fn=_chaser_footprint_ok, scope_note=SCOPE_NOTE,
)

_LED_FP = {'J1': r'PinHeader.*1x0?2', 'R1': r'0805', 'D1': r'LED.*3(?:\.0)?mm'}
LED_INDICATOR_SPEC = _make_spec(
    'led-indicator', 'Indicator', 1, 'led-indicator/Starter',
    {'J1': 'POWER', 'R1': '1k', 'D1': 'RED'}, ('R1',),
    [['J1.1 R1', 'R1 D1.2', 'D1.1 J1.2']], ['+5V→R1', 'R1→D1 阳极', 'D1 阴极→GND'],
    ('J1', 'R1', 'D1'), (100, 80, 60, 38, 1), 3, 30, 3, 4,
    footprint_patterns=_LED_FP, custom_rules=(_led_polarity_rule,),
    custom_rule_meta=(('led_polarity', 'LED 与接口极性/串联位置', 'J1/D1 极性正确且 R1 串联', '极性错误会使 LED 不亮', 'polarity', True),),
    functional_score_rules=(('led_polarity', 10, 'LED 极性与串联位置'),),
)
REPAIR_LED_SPEC = _make_spec(
    'repair-led', 'Indicator', 1, 'repair-led/Starter',
    {'J1': 'POWER', 'R1': '1k', 'D1': 'RED'}, ('R1',),
    [['J1.1 R1', 'R1 D1.2', 'D1.1 J1.2']], ['+5V→R1', 'R1→D1 阳极', 'D1 阴极→GND'],
    ('J1', 'R1', 'D1'), (100, 80, 60, 38, 1), 3, 30, 3, 4,
    footprint_patterns=_LED_FP, value_rules={'R1': lambda v: v == '1k'},
    custom_rules=(_led_polarity_rule, _repair_resistor_rule),
    custom_rule_meta=(
        ('led_polarity', 'LED 与接口极性/串联位置', 'J1/D1 极性正确且 R1 串联', '极性错误会使 LED 不亮', 'polarity', True),
        ('repair_resistor', '故障修复电阻规格', 'R1 使用 1k 实现 3 mA', '阻值错误会偏离修复目标', 'repair', True)),
    functional_score_rules=(('led_polarity', 5, 'LED 极性与串联位置'), ('repair_resistor', 5, '3 mA 修复阻值')),
)
OPEN_LED_SPEC = _make_spec(
    'open-led', 'Indicator', 1, 'led-indicator/Starter',
    {'J1': 'POWER', 'R1': '选择值', 'D1': 'RED'}, ('R1',),
    [['J1.1 R1', 'R1 D1.2', 'D1.1 J1.2'], ['J1.1 D1.2', 'D1.1 R1', 'J1.2 R1']],
    ['+5V→R1', 'R1→D1 阳极', 'D1 阴极→GND'],
    ('J1', 'R1', 'D1'), (100, 80, 60, 38, 1), 3, 30, 3, 4,
    footprint_patterns={
        'J1': r'^Connector_PinHeader_2\.54mm:PinHeader_1x02_P2\.54mm_Vertical$',
        'R1': r'^Resistor_SMD:R_(?:0603_1608|0805_2012|1206_3216)Metric$',
        'D1': r'^LED_THT:LED_D[35]\.0mm$',
    },
    value_rules={'R1': _open_r1_ok},
    flow_fn=lambda pos: (pos.get('J1') and pos.get('R1') and pos.get('D1')
                         and pos['J1'][0] < min(pos['R1'][0], pos['D1'][0])
                         and abs(pos['R1'][0] - pos['D1'][0]) > 1e-9),
    custom_rules=(_led_polarity_rule, _open_current_rule),
    custom_rule_meta=(
        ('led_polarity', 'LED 与接口极性/串联位置', 'J1/D1 极性正确且 R1 位于允许限流位置', '极性错误会使 LED 不亮', 'polarity', True),
        ('led_current_window', '最坏工况 LED 电流窗口', '最坏组合下电流 2～4 mA', '电流越界会亮度不足或过流', 'current', True)),
    functional_score_rules=(('led_polarity', 5, 'LED 极性与限流位置'), ('led_current_window', 5, '最坏工况电流窗口')),
    scope_note='仅验证网表拓扑、最坏工况公式与独立 ngspice 双工况复核，未进行实物验证',
)
TIMER_LED_SPEC = _make_spec(
    'timer-led', 'Timer', 1, 'timer-led/Starter',
    {'U1': 'TLC555CP', 'J1': 'POWER', 'R1': '10k', 'R2': '33k', 'R3': '2.2k',
     'C1': '4.7u', 'C2': '10n', 'C3': '100n', 'D1': 'RED'}, ('R1', 'R2', 'R3', 'C2', 'C3'),
    [['J1.1 U1.4 U1.8 R1 C3', 'J1.2 U1.1 C1.2 C2 C3 D1.1', 'U1.7 R1 R2',
      'U1.2 U1.6 R2 C1.1', 'U1.5 C2', 'U1.3 R3', 'D1.2 R3']],
    ['+5V 供电', 'GND 地轨', '放电节点', '定时节点', '控制端', '输出驱动', 'LED 阳极'],
    ('J1', 'U1', 'D1'), (100, 80, 60, 38, 1), 10, 80, 12, 10,
    footprint_patterns={'U1': r'DIP-8(?!\d)', 'J1': r'PinHeader.*1x0?2', 'R1': r'0805', 'R2': r'0805',
                        'R3': r'0805', 'C1': r'D5(?:\.0)?mm', 'C2': r'0805', 'C3': r'0805',
                        'D1': r'LED.*3(?:\.0)?mm'},
    custom_rules=(_timer_rules,),
    custom_rule_meta=(
        ('timer_network', '555 定时网络与定时电容极性', 'R1/R2/C1/C2 构成定时网络且 C1 极性正确', '定时网络错误会破坏约 4 Hz 时钟', 'timer', True),
        ('output_led', '555 输出与 LED 极性', 'U1.3 经 R3 接 D1.2，D1.1 接地', '输出支路错误会无显示', 'output', True)),
    functional_score_rules=(('timer_network', 5, '555 定时网络'), ('output_led', 5, '输出与 LED 极性')),
)
USBC_SINK_SPEC = _make_spec(
    'usb-c-sink', 'UsbSink', 1, 'usb-c-sink/Starter', _USB_VALUES,
    ('F1', 'R1', 'R2', 'R3', 'C1', 'C2'),
    [_USB_GROUPS, _swap_groups(_USB_GROUPS, _USB_ESD)],
    ['VBUS_RAW', 'GND', 'CC1', 'CC2', 'USB_D+', 'USB_D-', '+5V', '+3V3', 'LED_A'],
    ('J1', 'U2', 'U1', 'J2'), (100, 80, 55, 35, 1), 14, 100, 18, 12,
    pins_by_ref=_USB_PINS, nc_pins=('J1.A8', 'J1.B8'),
    footprint_rules=dict(_USB_FOOTPRINTS),
    value_rules={'R1': _ohms_window(5049, 5151), 'R2': _ohms_window(5049, 5151), 'R3': _ohms_window(990, 1010)},
    custom_rules=(_usb_rules,),
    custom_rule_meta=(
        ('cc_pull_downs', 'CC1/CC2 独立下拉', 'CC1/CC2 各自 5.1k 下拉到 GND', 'CC 识别失败', 'cc', True),
        ('esd_channels', 'USB ESD 通道整组保护', 'I/O1/I/O2 整组保护数据线且可整体互换', 'ESD 通道拆分', 'esd', True),
        ('vbus_fuse', 'VBUS 熔断与 ESD 取电位置', 'VBUS 经 F1 到 +5V，U2.5 在熔断前', '保护位置错误', 'vbus', True),
        ('power_tree', 'GND/5V/3V3 电源树与指示灯极性', 'GND/5V/3V3 分轨且指示灯极性正确', '电源树错误', 'power', True),
        ('sbu_unused', 'SBU1/SBU2 保持未连接', 'J1.A8/B8 不接入网络', 'SBU 违规接入', 'nc', True)),
    functional_score_rules=(('cc_pull_downs', 2.0, 'CC 独立下拉'), ('esd_channels', 2.0, 'ESD 通道整组'),
                           ('vbus_fuse', 2.0, 'VBUS 熔断位置'), ('power_tree', 2.0, '电源树与指示极性'),
                           ('sbu_unused', 2.0, 'SBU 未连接')),
    interface_refs=('J1', 'J2'), power_anchor='J1.A4', ground_anchor='J1.A1',
    power_pins=_USB_POWER_PINS, ground_pins=_USB_GROUND_PINS,
    power_net_names=('VBUS_RAW', '+5V', 'GND'), power_pads=_USB_POWER_PADS, power_width=0.5,
)
RELAY_DRIVER_SPEC = _make_spec(
    'relay-driver', 'RelayDriver', 1, 'relay-driver/Starter', _RELAY_VALUES,
    ('R1', 'R2', 'R3', 'C1'),
    [_RELAY_GROUPS, _swap_groups(_RELAY_GROUPS, _RELAY_COIL)],
    ['+12V', 'GND', 'CTRL', 'BASE', 'COLLECTOR', 'LED_A', 'COM', 'NO', 'NC'],
    ('J2', 'Q1', 'K1', 'J3'), (100, 80, 60, 40, 1), 14, 90, 20, 14,
    pins_by_ref=_RELAY_PINS, footprint_rules=dict(_RELAY_FOOTPRINTS),
    value_rules={'R1': _relay_r1_ok, 'R2': _ohms_window(9900, 10100), 'R3': _ohms_window(2178, 2222)},
    flow_fn=lambda pos: (pos.get('J1') and pos.get('J2') and pos.get('Q1') and pos.get('K1') and pos.get('J3')
                         and pos['J1'][0] < pos['Q1'][0] < pos['K1'][0] < pos['J3'][0]
                         and pos['J2'][0] < pos['Q1'][0]),
    custom_rules=(_relay_rules,),
    custom_rule_meta=(
        ('base_drive', 'NPN 基极驱动与下拉', 'R1 满足 Ib_min 且 R2 下拉基极', '继电器驱动不可靠', 'drive', True),
        ('coil_flyback', '继电器线圈与续流二极管极性', 'K1 线圈跨接 +12V/COLLECTOR，D1 反并联', '线圈/续流错误', 'coil', True),
        ('indicator_loop', '吸合指示灯回路与极性', 'R3-D2 指示回路正确', '指示灯不亮或反灌', 'indicator', True),
        ('contact_mapping', 'COM/NO/NC 触点输出映射', 'K1 触点映射到 J3 正确', '输出端子错乱', 'contact', True)),
    functional_score_rules=(('base_drive', 2.5, '基极驱动与下拉'), ('coil_flyback', 2.5, '线圈与续流'),
                           ('indicator_loop', 2.5, '吸合指示灯'), ('contact_mapping', 2.5, '触点映射')),
    interface_refs=('J1', 'J2', 'J3'), power_anchor='J1.1', ground_anchor='J1.2',
    power_pins=None,
    ground_pins=None,
    power_net_names=('+12V', 'GND', 'COLLECTOR', 'COM', 'NO', 'NC'),
    power_pads=_RELAY_POWER_PADS, power_width=0.5, no_zones=True, isolation=True,
    contact_pads=_RELAY_CONTACT_PADS, contact_net_names=('COM', 'NO', 'NC'),
    owned_drc_types=SHORT_CROSS_TYPES | COURTYARD_TYPES | TRACK_WIDTH_DRC_TYPES,
)

TASK_SPECS = {
    'led-chaser': CHASER_SPEC,
    'led-indicator': LED_INDICATOR_SPEC,
    'timer-led': TIMER_LED_SPEC,
    'repair-led': REPAIR_LED_SPEC,
    'open-led': OPEN_LED_SPEC,
    'usb-c-sink': USBC_SINK_SPEC,
    'relay-driver': RELAY_DRIVER_SPEC,
}


class V2Judge:
    """Four-method score_version=2 judge bound to one immutable task specification."""

    def __init__(self, spec):
        self.spec = spec
        self.task_id = spec['task_id']
        self.task_version = spec['task_version']
        self.score_version = 2

    def _project(self, project):
        project = project or self.spec['project']
        if project != self.spec['project']:
            raise ValueError(f'题目 {self.task_id} 与工程 {project} 不匹配')
        return project

    def _check_state(self, state):
        if not isinstance(state, dict):
            return
        if 'task_id' in state and state['task_id'] != self.task_id:
            raise ValueError('题目与裁判不匹配')
        if 'task_version' in state and state['task_version'] != self.task_version:
            raise ValueError('题目版本与裁判不匹配')
        if 'score_version' in state and not (type(state['score_version']) is int and state['score_version'] == 2):
            raise ValueError('仅接受 score_version=2')

    def _check_fn(self):
        if self.task_id == 'led-chaser':
            return _chaser_netlist_check
        return lambda root: _generic_netlist_check(root, self.spec)

    def _score(self, folder, review, state=None, project=None, starter_dir=None,
               starter_review=None, reference_path=None):
        project = self._project(project)
        self._check_state(state)
        if self.task_id == 'led-chaser':
            return score_v2(folder, review, state, project=project, starter_dir=starter_dir,
                            starter_review=starter_review, reference_path=reference_path)
        return _score_task(self.task_id, folder, review, state, project=project,
                           starter_dir=starter_dir, starter_review=starter_review,
                           reference_path=reference_path)

    @staticmethod
    def _apply_state(state, res):
        if not isinstance(state, dict):
            return
        state.setdefault('score_version', res.get('score_version', 2))
        state.setdefault('task_id', res.get('task_id'))
        state.setdefault('task_version', res.get('task_version'))
        keys = ('raw_score', 'score_caps', 'applied_cap', 'capped', 'functional_checks', 'passed',
                'passed_reasons', 'hard_gates', 'audit_status', 'rule_status', 'evidence_complete',
                'evidence_issues', 'core_status', 'scope_note', 'simulation')
        state.update({k: res[k] for k in keys if k in res})
        if 'cycle' in res:
            state['cycle'] = res['cycle']
        if 'functional_summary' in res:
            state['functional_summary'] = res['functional_summary']

    def preview(self, cli, folder, review, kind, project=None):
        return judge.preview(cli, folder, review, kind, project=self._project(project))

    def netlist(self, cli, folder, review, project=None):
        return judge.netlist(cli, folder, review, project=self._project(project), check_fn=self._check_fn())

    def value_ok(self, ref, value):
        if self.task_id == 'led-chaser':
            return value == CHASER_VALUES.get(ref)
        return _value_ok(self.spec, ref, value)

    def component_ok(self, ref, value, fp):
        if self.task_id == 'led-chaser':
            return value == CHASER_VALUES.get(ref) and _chaser_footprint_ok(ref, fp)
        return _part_ok(self.spec, ref, value, fp)

    def check(self, root):
        if root is None:
            return dict(parts=0, values=0, nets=0, wiring=False, bom=False,
                        missing=[' '.join(g) for g in self.spec['topology_groups'][0]])
        return self._check_fn()(root)

    def evaluate(self, folder, review, state=None, project=None):
        project = self._project(project)
        res = self._score(folder, review, state, project=project, starter_dir=self.spec['starter_dir'])
        try:
            net_root = judge.ET.parse(Path(review) / 'netlist.xml').getroot()
            nc = self._check_fn()(net_root)
        except Exception:
            nc = dict(parts=0, values=0, nets=0, wiring=False, bom=False, missing=[])
        out = dict(nc)
        out.pop('topology', None)
        erc = _parse_erc_report(Path(review) / 'erc.json')
        drc = _parse_drc_report_full(Path(review) / 'drc.json')
        out.update(erc=erc['errors'] if erc['ok'] else None,
                   drc=drc['errors'] if drc['ok'] else None,
                   open=drc['open'] if drc['ok'] else None,
                   parity=drc['parity'] if drc['ok'] else None)
        try:
            _tree, _pcb, fp_n, _err = _parse_pcb_source(Path(folder) / f'{project}.kicad_pcb')
            out['footprints'] = fp_n
        except Exception:
            out['footprints'] = 0
        out.update(passed=res['passed'], score=res['score'], score_version=2, audit_status=res['audit_status'])
        if isinstance(state, dict):
            state.update(out)
            return state
        return out

    def _run_open_simulation(self, cli, folder, review, state, res):
        if self.task_id != 'open-led':
            return
        base = dict(res.get('simulation') or {})
        base.update(status='formula_only', method='worst_case_formula',
                    note='回路或阻值无效，仅保留公式结论')
        value = ''
        try:
            root = judge.ET.parse(Path(review) / 'netlist.xml').getroot()
            value = _netlist_bom(root).get('R1', ('', ''))[0]
        except (OSError, ValueError, KeyError, TypeError, judge.ET.ParseError):
            pass
        ohms = _resistance(value)
        limits = _led_current_range(value)
        if not (res.get('functional_summary', {}).get('topology_ok') and ohms and limits):
            state['simulation'] = base
            return
        dll = Path(cli).with_name('ngspice.dll')
        if not dll.is_file():
            base['note'] = 'ngspice 不可用，仅按最坏工况公式验算'
            state['simulation'] = base
            return
        try:
            cmd = [sys.executable, '-I', str(Path(__file__).with_name('led_spice.py')), str(dll), str(ohms)]
            data = subprocess.run(cmd, check=True, capture_output=True, timeout=10,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            currents = json.loads(data.stdout)
            agree = (isinstance(currents, list) and len(currents) == 2
                     and all(isinstance(v, (int, float)) and math.isfinite(v) for v in currents)
                     and all(math.isclose(a, b, rel_tol=1e-5) for a, b in zip(currents, limits)))
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            base['note'] = 'ngspice 运行失败，仅按最坏工况公式验算'
            state['simulation'] = base
            return
        if agree:
            state['simulation'] = dict(base, status='pass', method='ngspice+worst_case_formula',
                                       currents_mA=currents, formula_currents_mA=list(limits),
                                       note='ngspice 固定压降模型双工况与最坏工况公式一致')
            return
        state['simulation'] = dict(base, status='fail', method='ngspice+worst_case_formula',
                                   currents_mA=currents, formula_currents_mA=list(limits),
                                   note=f'ngspice 双工况 {currents} 与公式 {list(limits)} 不一致')
        state['passed'] = False
        state['audit_status'] = 'failed'
        raise RuntimeError('ngspice and calculated LED current disagree')

    def audit(self, cli, folder, review, state, project=None):
        project = self._project(project)
        judge.audit(cli, folder, review, state, project=project, check_fn=self._check_fn())
        res = self._score(folder, review, state, project=project, starter_dir=self.spec['starter_dir'])
        self._apply_state(state, res)
        self._run_open_simulation(cli, folder, review, state, res)
        return None

    def score(self, folder, review, state=None, project=None):
        res = self._score(folder, review, state, project=project)
        self._apply_state(state, res)
        return res['score'], res['score_detail']


JUDGE_CHASER = V2Judge(CHASER_SPEC)
JUDGE_LED_INDICATOR = V2Judge(LED_INDICATOR_SPEC)
JUDGE_TIMER_LED = V2Judge(TIMER_LED_SPEC)
JUDGE_REPAIR_LED = V2Judge(REPAIR_LED_SPEC)
JUDGE_OPEN_LED = V2Judge(OPEN_LED_SPEC)
JUDGE_USB_C_SINK = V2Judge(USBC_SINK_SPEC)
JUDGE_RELAY_DRIVER = V2Judge(RELAY_DRIVER_SPEC)
JUDGES = {
    'led_chaser_v2': JUDGE_CHASER,
    'led_indicator_v2': JUDGE_LED_INDICATOR,
    'timer_led_v2': JUDGE_TIMER_LED,
    'repair_led_v2': JUDGE_REPAIR_LED,
    'open_led_v2': JUDGE_OPEN_LED,
    'usb_c_sink_v2': JUDGE_USB_C_SINK,
    'relay_driver_v2': JUDGE_RELAY_DRIVER,
}
JUDGE = JUDGE_CHASER

def _cli():
    import argparse
    parser = argparse.ArgumentParser(description='Offline read-only V2 scorer for a copied round directory.')
    parser.add_argument('round_dir', help='Copied round directory containing A/ and B/ and *-review/')
    parser.add_argument('--task', default='led-chaser', choices=tuple(j.task_id for j in JUDGES.values()))
    parser.add_argument('--project', default=None)
    parser.add_argument('--starter-review', default=None, help='Optional baseline Starter KiCad export review dir')
    parser.add_argument('--full', action='store_true', help='Print full V2 result dicts (including all functional rules)')
    args = parser.parse_args()
    base = Path(args.round_dir)
    judge_obj = next(j for j in JUDGES.values() if j.task_id == args.task)
    out = []
    for side in ('A', 'B'):
        folder, review = base / side, base / f'{side}-review'
        res = judge_obj._score(folder, review, {}, project=args.project,
                               starter_review=args.starter_review)
        if args.full:
            out.append(res)
        else:
            out.append(dict(
                side=side, task_id=res['task_id'], score_version=res['score_version'],
                score=res['score'], raw_score=res['raw_score'], applied_cap=res['applied_cap'],
                score_caps=[{'limit': c['limit'], 'reasons': c['reasons']} for c in res['score_caps']],
                groups=res['groups'], passed=res['passed'], passed_reasons=res['passed_reasons'],
                audit_status=res['audit_status'], evidence_complete=res['evidence_complete'],
                rule_status=res['rule_status'], core_status=res['core_status'],
                functional_summary=res['functional_summary'],
            ))
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write('\n')


if __name__ == '__main__':
    _cli()
