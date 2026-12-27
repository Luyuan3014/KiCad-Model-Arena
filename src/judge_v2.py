"""Trial-only V2 judge for the five-light chaser (led-chaser); not wired into production defaults.

Batch 1 checks real pin-to-net connections and deduces the five-step LED cycle without using net names.
"""
from collections import Counter
from pathlib import Path
import json, math, sys
import judge

SCOPE_NOTE = '仅验证指定电路的网表连接与逻辑推演，未进行 SPICE 仿真或实物验证'
ALL_TARGET_PINS = tuple(
    f'{ref}.{num}'
    for ref in judge.REFS20
    for num in range(1, {'U1': 8, 'U2': 16}.get(ref, 2) + 1)
)
CD4017_SEQUENCE = tuple(zip(
    ('Q0', 'Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6', 'Q7', 'Q8', 'Q9'),
    (3, 2, 4, 7, 10, 1, 5, 6, 9, 11),
))
Q_OUTPUT_PINS = tuple(pin for _, pin in CD4017_SEQUENCE)
EXPECTED_CYCLE_SEQUENCE = ['D1', 'D2', 'D3', 'D4', 'D5']


def _canon_token(token):
    ref = token.split('.', 1)[0]
    if ref.startswith('R') or ref in ('C2', 'C3', 'C4'):
        return ref
    return token


def _expected_counter(group_text):
    return Counter(_canon_token(tok) for tok in group_text.split())


def _yn(flag):
    return '是' if flag else '否'


class _PinIndex:
    """Maps every physical pin to an internal net id (n0, n1, ...), never keyed by net name."""

    def __init__(self, root):
        self.pin_net = {pin: None for pin in ALL_TARGET_PINS}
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
        return Counter(_canon_token(member) for member in self.members(net_id))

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
        n_disch is not None and idx.tokens(n_disch) == _expected_counter(judge.NETS[2])
        and n_tim is not None and idx.tokens(n_tim) == _expected_counter(judge.NETS[3])
        and n_ctrl is not None and idx.tokens(n_ctrl) == _expected_counter(judge.NETS[4])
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
    expected = f'U1.3(OUT) 与 U2.14(CLK) 同网且独立成网（期望引脚组 {judge.NETS[5]}）'
    impact = '555 输出未独立连接 4017 时钟输入，计数器无法按节拍推进'
    amb = _ambiguous_actual(idx, relevant)
    n_out, n_clk = idx.net_of('U1.3'), idx.net_of('U2.14')
    same = n_out is not None and n_clk == n_out
    exact = n_clk is not None and idx.tokens(n_clk) == _expected_counter(judge.NETS[5])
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
    expected = f'Q5(U2.1) 与 RESET(U2.15) 同网且独立成网（期望引脚组 {judge.NETS[6]}），不接地也不接电源'
    impact = 'Q5 未反馈到 RESET 时 4017 不在 Q5 后复位回 Q0，不能形成 D1–D5 五拍自动循环'
    amb = _ambiguous_actual(idx, relevant)
    n_q5, n_rst = idx.net_of('U2.1'), idx.net_of('U2.15')
    same = n_q5 is not None and n_q5 == n_rst
    exact = n_rst is not None and idx.tokens(n_rst) == _expected_counter(judge.NETS[6])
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
    elif 'U2.1' in idx.members(n_rst) and idx.tokens(n_rst) == _expected_counter(judge.NETS[6]):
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
    return dict(available=False, matched_nets=0, v1=None, evidence_conflict=False,
                pin_net={pin: None for pin in ALL_TARGET_PINS}, rules=rules,
                cycle=cycle, core_status='unknown', scope_note=SCOPE_NOTE)


def check_functional(root):
    """Evaluate pin-level functional rules and five-step cycle on a parsed netlist root (or None)."""
    if root is None or not hasattr(root, 'findall') or root.find('nets') is None or root.find('components') is None:
        return _unavailable_functional()
    try:
        v1 = judge.check(root)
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

    return dict(available=True, matched_nets=v1['nets'], v1=v1, evidence_conflict=bool(idx.ambiguous_pins),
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
    ref_applies = bool(ref_doc and project == ref_doc.get('project') and project == 'Chase')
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

def _pcb_power_ground_nets(func, fps):
    pin_net = func.get('pin_net') or {}
    n_vcc, n_gnd = pin_net.get('J1.1'), pin_net.get('J1.2')

    def pad_net(ref, pnum):
        for pad in fps.get(ref, {}).get('pads', []):
            if pad[0] == str(pnum):
                return pad[3]
        return ''

    def clean(name):
        return isinstance(name, str) and bool(name) and not name.startswith('unconnected-')

    vcc_members = [k for k, v in pin_net.items() if n_vcc is not None and v == n_vcc]
    gnd_members = [k for k, v in pin_net.items() if n_gnd is not None and v == n_gnd]
    power_nets, ground_nets = set(), set()
    for pin_key in vcc_members:
        ref, pnum = pin_key.split('.', 1)
        name = pad_net(ref, pnum)
        if clean(name):
            power_nets.add(name)
    for pin_key in gnd_members:
        ref, pnum = pin_key.split('.', 1)
        name = pad_net(ref, pnum)
        if clean(name):
            ground_nets.add(name)
    j1_pad1, j1_pad2 = pad_net('J1', '1'), pad_net('J1', '2')
    j1_ok = (clean(j1_pad1) and clean(j1_pad2) and j1_pad1 != j1_pad2
             and j1_pad1 in power_nets and j1_pad2 in ground_nets)
    return vcc_members, gnd_members, power_nets, ground_nets, j1_ok

def _power_short_findings(func, net_usable, drc_info, pcb_tree, fps):
    """Power-ground cap 49 requires clear netlist rails AND resolved PCB objects AND physical conflict."""
    findings = {}
    pin_net = func.get('pin_net') or {}
    n_vcc, n_gnd = pin_net.get('J1.1'), pin_net.get('J1.2')
    netlist_clear = (
        net_usable and func.get('available') and not func.get('evidence_conflict')
        and n_vcc is not None and n_gnd is not None and n_vcc != n_gnd
    )
    if not netlist_clear or not (drc_info['ok'] and pcb_tree is not None):
        return findings

    vcc_members, gnd_members, power_nets, ground_nets, j1_ok = _pcb_power_ground_nets(func, fps)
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

def _compute_caps(func, net_usable, net_ok, drc_info, pcb_tree, fps):
    caps = []
    ps_findings = _power_short_findings(func, net_usable, drc_info, pcb_tree, fps)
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
        if reasons:
            total = len(short_items) + len(cross_items) + len(open_items) + len(edge_items)
            caps.append(dict(limit=79, name='其他短路/交叉/未布通/严重板边违规', reasons=reasons,
                             evidence=evidence, count=total, effective=False))

    caps.sort(key=lambda c: c['limit'])
    applied_cap = min((c['limit'] for c in caps), default=None)
    for cap in caps:
        cap['effective'] = cap['limit'] == applied_cap
    return caps, applied_cap

def score_v2(folder, review, state=None, project='Chase', starter_dir=None, starter_review=None, reference_path=None):
    """Independent V2 six-group trial score for led-chaser. Reads disk sources/reports only; state is ignored for credit."""
    folder, review = Path(folder), Path(review)
    starter_dir = Path(starter_dir) if starter_dir is not None else DEFAULT_STARTER_DIR

    sch, sch_err = _parse_sch_source(folder / f'{project}.kicad_sch')
    pcb_tree, pcb, fp_count, pcb_err = _parse_pcb_source(folder / f'{project}.kicad_pcb')
    net_err = None
    net_root, v1_check = None, None
    try:
        net_root = judge.ET.parse(review / 'netlist.xml').getroot()
        if net_root.find('nets') is None or net_root.find('components') is None:
            raise ValueError('netlist.xml 缺少 components 或 nets')
        v1_check = judge.check(net_root)
    except (OSError, ValueError, KeyError, TypeError, judge.ET.ParseError) as exc:
        net_root, v1_check = None, None
        net_err = f'网表报告缺失或解析失败（{exc}）'
    net_ok = net_root is not None and v1_check is not None
    erc_info = _parse_erc_report(review / 'erc.json')
    drc_info = _parse_drc_report_full(review / 'drc.json')

    syms = sch['syms'] if sch else {}
    sch_ok_20 = bool(sch and all(r in syms for r in judge.REFS20))
    net_usable = net_ok and sch_ok_20
    fps = pcb['fps'] if pcb else {}
    fp_nodes_exact = bool(pcb and fp_count == 20 and len(fps) == 20 and set(fps) == set(judge.REFS20))
    widths = pcb['widths'] if pcb else []
    tracks_ok = bool(pcb and widths)
    min_w = min(widths) if widths else 0.0

    evidence_issues = []
    if sch is None:
        evidence_issues.append(f'原理图源文件不可用（{sch_err or "缺失"}）')
    if pcb is None:
        evidence_issues.append(f'PCB 源文件不可用（{pcb_err or "缺失"}）')
    if not net_ok:
        evidence_issues.append(net_err or '网表不可用')
    if not erc_info['ok']:
        evidence_issues.append(erc_info['error'])
    if not drc_info['ok']:
        evidence_issues.append(drc_info['error'])
    evidence_complete = not evidence_issues

    func = check_functional(net_root if net_ok else None)
    rule_map = {r['rule']: r for r in func['rules']}

    # Reuse V1 pure source-derived geometry/BOM helpers in legacy mode (no routing_quality mode penalty).
    _, v1_detail = judge.score(folder, review, {'mode': 'legacy'}, project=project)
    v1_by_name = {it['name']: it for it in v1_detail}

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

    guard_note = '' if net_usable else '（网表缺失/解析失败或原理图源文件不完整，网络分不计）'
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

    net_bom = {}
    if net_ok:
        for comp in net_root.findall('components/comp'):
            net_bom[comp.get('ref')] = (comp.findtext('value') or '', (comp.findtext('footprint') or '').strip())
    net_part_ok = {}
    for ref in judge.REFS20:
        v_net, fp_net = net_bom.get(ref, (None, None))
        net_part_ok[ref] = net_usable and v_net == judge.VALUES[ref] and judge.footprint_ok(ref, fp_net or '')
        v, fp = net_bom.get(ref, (syms.get(ref, {}).get('value', ''), syms.get(ref, {}).get('fp', '')))
        part_ok = v == judge.VALUES[ref] and judge.footprint_ok(ref, fp)
        note = (f'Value={v}、封装={fp} 符合规格' if part_ok else
                f'实际 Value={v or "缺失"}（需 {judge.VALUES[ref]}），封装={fp or "缺失"}（需规格封装）')
        add('元件与封装', ref, 0.5 if part_ok else 0, 0.5, note)

    for v1_name in ('信号流向', '功能分区', '五路显示', '导线与连接点', '标注清晰'):
        v1_it = v1_by_name.get(v1_name, {'ok': False, 'note': '源文件缺失'})
        add('原理图可读性', v1_name, 3 if v1_it['ok'] else 0, 3, f"{v1_it['note']}（{GEOMETRY_NOTE}）")

    edge = pcb['edge'] if pcb else None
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

    front_cnt = sum(1 for ref in judge.REFS20 if fps.get(ref, {}).get('layer') == 'F.Cu') if pcb else 0
    add('PCB 布局', 'LED 位置', 4 if v1_by_name['LED 定位']['ok'] else 0, 4, v1_by_name['LED 定位']['note'])
    add('PCB 布局', '板框与排针', 3 if (box_ok and j1_ok) else 0, 3, box_note)
    add('PCB 布局', '正面安装', 2 if (fp_nodes_exact and front_cnt == 20) else 0, 2,
        f'F.Cu 正面封装 {front_cnt}/20（需全部 20 个目标封装且正面安装）')
    add('PCB 布局', '去耦', 4 if v1_by_name['去耦距离']['ok'] else 0, 4, v1_by_name['去耦距离']['note'])

    drc_err_items = ([it for it in drc_info['items'] if it['source'] == 'violations' and it['severity'] != 'warning']
                     if drc_info['ok'] else [])
    courtyard_errs = [it for it in drc_err_items if it['type'] in COURTYARD_TYPES]
    add('PCB 布局', '装配边界', 2 if (drc_info['ok'] and fp_nodes_exact and not courtyard_errs) else 0, 2,
        f"装配/courtyard 类 DRC 错误 {len(courtyard_errs)} 项（需 0；归属布局项，不在工程验证重复扣）" if drc_info['ok'] else 'DRC 报告缺失/无效，无法核实装配边界')

    open_n = drc_info['open'] if drc_info['ok'] else None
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

    erc_n = erc_info['errors'] if erc_info['ok'] else None
    add('工程验证', 'ERC', 4 if (erc_info['ok'] and erc_n == 0 and sch_ok_20) else 0, 4,
        f"ERC 非警告错误 {erc_n if erc_n is not None else '—'}（需 0），原理图目标器件齐全={_yn(sch_ok_20)}")
    par_n = drc_info['parity'] if drc_info['ok'] else None
    add('工程验证', '图板一致', 4 if (drc_info['ok'] and par_n == 0 and fp_nodes_exact and sch_ok_20) else 0, 4,
        f"图板一致性差异 {par_n if par_n is not None else '—'}（需 0），封装 {fp_count}/20")
    other_errs = [it for it in drc_err_items if it['type'] not in OWNED_DRC_TYPES]
    add('工程验证', 'DRC 其余检查', 4 if (drc_info['ok'] and fp_nodes_exact and not other_errs) else 0, 4,
        (f'布线/布局已覆盖类型之外的 DRC 非警告错误 {len(other_errs)} 项（需 0，不重复扣布线/布局项）'
         if drc_info['ok'] else 'DRC 报告缺失/无效，本项不计分'))
    add('工程验证', '丝印与极性', 3 if (fp_nodes_exact and v1_by_name['丝印和极性']['ok']) else 0, 3,
        v1_by_name['丝印和极性']['note'])

    raw_score = round(sum(it['got'] for it in items), 1)
    groups_summary = {
        g: [round(sum(it['got'] for it in items if it['group'] == g), 1), mx]
        for g, mx in GROUP_MAX.items()
    }
    rule_check = check_rules(folder, review, project=project, starter_dir=starter_dir,
                             starter_review=starter_review, reference_path=reference_path)
    score_caps, applied_cap = _compute_caps(func, net_usable, net_ok, drc_info, pcb_tree, fps)
    final_score = round(min(raw_score, applied_cap), 1) if applied_cap is not None else raw_score
    capped = applied_cap is not None and final_score < raw_score

    hard_gates = []

    def gate(name, ok, pass_note, fail_note):
        hard_gates.append(dict(name=name, ok=bool(ok), note=pass_note if ok else fail_note))

    gate('证据完整可复核', evidence_complete, '源文件与网表/ERC/DRC 报告齐全且可解析',
         '复核不完整（缺报告或解析失败/源文件不可用）：' + '；'.join(evidence_issues))
    gate('V1 BOM 硬门槛', net_usable and bool(v1_check and v1_check['bom']),
         '20 件位号与 Value 完全一致且均填封装', '网表不可用或 20 件位号/Value/封装填写不符 V1 硬门槛')
    gate('V1 网表连接硬门槛', net_usable and bool(v1_check and v1_check['wiring']),
         '17 个目标网络与 55 个非 NC 引脚连接匹配 V1',
         '网表连接不符 V1 硬门槛（缺/错网络: ' + '；'.join((v1_check['missing'] if v1_check else [])[:3]) + '）')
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
    gate('LED 位置几何约束', bool(v1_by_name['LED 定位']['ok']), 'LED 中点位置达标', 'LED 位置偏差超限：' + v1_by_name['LED 定位']['note'])
    gate('排针靠左几何约束', j1_ok, 'J1 靠左达标', 'J1 排针未满足靠左位置约束或缺失')
    gate('正面安装几何约束', fp_nodes_exact and front_cnt == 20, '20 个封装全部正面安装', f'正面安装封装 {front_cnt}/20 或封装集合不全')
    gate('去耦距离几何约束', bool(v1_by_name['去耦距离']['ok']), '去耦距离达标', '去耦距离超限：' + v1_by_name['去耦距离']['note'])
    gate('线宽几何约束', tracks_ok and min_w >= 0.25 - 1e-6, '线宽均 ≥0.25mm', f'最小线宽 {min_w:.2f}mm（需 ≥0.25mm）或无实有走线')
    gate('无规则降级或新增豁免', rule_check['status'] == 'ok', rule_check['note'], rule_check['note'])

    passed = all(g['ok'] for g in hard_gates)
    passed_reasons = [f"{g['name']}：{g['note']}" for g in hard_gates if not g['ok']]

    return dict(
        task_id='led-chaser', task_version=1, score_version=2,
        score=final_score, raw_score=raw_score, score_detail=items, groups=groups_summary,
        score_caps=score_caps, applied_cap=applied_cap, capped=capped,
        passed=passed, passed_reasons=passed_reasons, hard_gates=hard_gates,
        audit_status='complete' if (evidence_complete and rule_check['status'] != 'unknown') else 'failed',
        evidence_complete=evidence_complete, evidence_issues=evidence_issues,
        functional_checks=func['rules'], cycle=func['cycle'], core_status=func.get('core_status'),
        functional_summary=dict(matched_nets=func.get('matched_nets', 0), cycle=func['cycle'], scope_note=SCOPE_NOTE),
        rule_status=rule_check['status'], rule_check=rule_check,
        scope_note=SCOPE_NOTE + '；可读性/部分布局为源文件几何与文本包围盒估算指标',
    )



class ChaserV2Judge:
    """Four-method judge object for led-chaser score_version=2; previews/delegates reuse V1 helpers."""

    score_version = 2

    def preview(self, cli, folder, review, kind, project='Chase'):
        return judge.preview(cli, folder, review, kind, project=project)

    def netlist(self, cli, folder, review, project='Chase'):
        return judge.netlist(cli, folder, review, project=project)

    def audit(self, cli, folder, review, state, project='Chase'):
        judge.audit(cli, folder, review, state, project=project)
        res = score_v2(folder, review, state, project=project)
        state.update(passed=res['passed'], raw_score=res['raw_score'], score_caps=res['score_caps'],
                     functional_checks=res['functional_checks'], audit_status=res['audit_status'],
                     passed_reasons=res['passed_reasons'],
                     rule_status=res['rule_status'], evidence_complete=res['evidence_complete'])
        return None

    def score(self, folder, review, state=None, project='Chase'):
        res = score_v2(folder, review, state, project=project)
        if isinstance(state, dict):
            state.update(raw_score=res['raw_score'], score_caps=res['score_caps'],
                         functional_checks=res['functional_checks'], passed=res['passed'],
                         passed_reasons=res['passed_reasons'],
                         audit_status=res['audit_status'], rule_status=res['rule_status'],
                         evidence_complete=res['evidence_complete'])
        return res['score'], res['score_detail']


JUDGE = ChaserV2Judge()

def _cli():
    import argparse
    parser = argparse.ArgumentParser(description='Offline read-only V2-03 trial scorer for a copied round directory.')
    parser.add_argument('round_dir', help='Copied round directory containing A/ and B/ and *-review/')
    parser.add_argument('--project', default='Chase')
    parser.add_argument('--starter-review', default=None, help='Optional baseline Starter KiCad export review dir')
    parser.add_argument('--full', action='store_true', help='Print full score_v2 dicts (including all functional rules)')
    args = parser.parse_args()
    base = Path(args.round_dir)
    saved = []
    res_path = base / 'results.json'
    if res_path.is_file():
        try:
            doc = json.loads(res_path.read_bytes())
            if isinstance(doc, list) and len(doc) == 2:
                saved = doc
        except (OSError, ValueError):
            saved = []
    out = []
    for idx, side in enumerate(('A', 'B')):
        folder, review = base / side, base / f'{side}-review'
        state = saved[idx] if idx < len(saved) and isinstance(saved[idx], dict) else {}
        v1_state = {k: state[k] for k in ('nets', 'erc', 'drc', 'open', 'parity') if k in state}
        v1_state['mode'] = 'legacy'
        v1_total, _ = judge.score(folder, review, v1_state, project=args.project)
        res = score_v2(folder, review, state, project=args.project, starter_review=args.starter_review)
        if args.full:
            out.append(res)
        else:
            out.append(dict(
                side=side, v1_saved_score=state.get('score'), v1_legacy_score=v1_total,
                v2_score=res['score'], v2_raw_score=res['raw_score'], applied_cap=res['applied_cap'],
                score_caps=[{'limit': c['limit'], 'reasons': c['reasons']} for c in res['score_caps']],
                groups=res['groups'], passed=res['passed'], passed_reasons=res['passed_reasons'],
                audit_status=res['audit_status'], evidence_complete=res['evidence_complete'],
                rule_status=res['rule_status'], core_status=res['core_status'],
                cycle_status=res['cycle']['status'],
            ))
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write('\n')


if __name__ == '__main__':
    _cli()
