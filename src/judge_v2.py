"""Trial-only V2 judge for the five-light chaser (led-chaser); not wired into production defaults.

Batch 1 checks real pin-to-net connections and deduces the five-step LED cycle without using net names.
"""
from collections import Counter
import judge

SCOPE_NOTE = '仅验证指定电路的网表连接与逻辑推演，未进行 SPICE 仿真或实物验证'
NC_PINS = set(judge.NC)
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
NONPOLAR_REFS = tuple(f'R{i}' for i in range(1, 8)) + ('C2', 'C3', 'C4')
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
    return dict(available=False, matched_nets=0, v1=None,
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

    return dict(available=True, matched_nets=v1['nets'], v1=v1, pin_net=dict(idx.pin_net),
                rules=rules, cycle=cycle, core_status=core_status, scope_note=SCOPE_NOTE)
