# KiCad 模型竞技场 · 开发进度与验收

**当前阶段**　竞技场和历史复盘已共用 DRC 证据清单，图纸版本核验通过后可逐处定位。题库已有五题，预检和多轮比赛已接入，以下进度按独立验收范围记录。

| 入口 | 用途 |
| --- | --- |
| [V2 开发方案](V2开发方案.md) | 实现顺序、改动位置、判定表、接口与逐项验收 |
| [后续路线图](后续路线图.md) | 回放、题库、批量比赛、成本和观赛功能的依赖及交付边界 |
| [UI 视觉化改造方案](UI视觉化改造方案.md) | 工程台视觉语言、信息降噪、预览坐标变换、图上 DRC/ERC 标点与验收截图 |
| [现行使用说明](../使用说明.md) | 已上线行为。方案中的新规则在验收前均为拟议规则 |

## 进度台账

**V2 整项已验收 3 / 6**。下一项为 V2-03，先验证五灯板引脚连接，再比较新旧评分。

| 编号 | 交付物 | 前置 | 状态 | 验收记录或下一步 |
| --- | --- | --- | --- | --- |
| BASE | 当前目录与旧版行为核对 | 无 | 已验收 | 见下方首次检查记录 |
| 历史复盘 | 从排行榜只读查看指定轮次的最终结果 | V2-01 | 已验收 | 2026-12-27 复核，过程回放另见 [R1 / R2](后续路线图.md) |
| [V2-01](V2开发方案.md#v2-01) | 主页面、历史、战绩、报告使用同一胜负规则 | BASE | 已验收 | R1–R3 与恢复后再次生成报告的边界用例通过，见 2026-12-26 记录 |
| [V2-02](V2开发方案.md#v2-02) | 从现有报告生成 DRC 分类及可核验的问题清单 | V2-01 | 已验收 | 两页共用问题清单。单侧完成复核即可查阅，不触发额外 DRC |
| [V2-03](V2开发方案.md#v2-03) | 五灯板功能核对与评分第二版 | V2-02 | 可开工 | 先用引脚连接解释五拍复位等功能差异，再对照旧分试算 |
| [V2-04](V2开发方案.md#v2-04) | 点击 DRC 问题定位到 PCB | V2-02 | 已验收 | 版本校验与逐处导航通过。旧轮缺少匹配记录时保留证据，禁用定位 |
| [V2-05](V2开发方案.md#v2-05) | 开赛前环境预检 | BASE | 待开始 | 不发送模型请求，能区分阻断和提醒 |
| [V2-06](V2开发方案.md#v2-06) | V2 联合回归与发布验收 | 前五项 | 待开始 | 新旧记录、故障、浏览器、文档一起复查 |
| [V3-01](后续路线图.md#v3-01--赛题独立化) | 分难度题库、选题、独立裁判与分题战绩 | 本次优先开发，保留五灯板 V1 | 已验收 | 三题离线回归、双路 KiCad 与浏览器验证通过，未运行真实模型比赛 |
| [UI-P0/P1](UI视觉化改造方案.md) | 工程台视觉重构、板框聚焦、图上错误标点、视觉化选题与评分弹窗 | 无（不改判定与赛程） | 待验收 | 实现与 8 项离线测试已完成，详见下方检查记录与本地截图证据 |

## 如何监督开发

**开发者**按编号实现，先补能够暴露旧问题的测试，再修改代码。每批 Git 提交只解决一个能独立验证的问题，包含必要的测试和说明。提交前查看 `git status`、`git diff`、`git diff --cached`，按路径或代码块暂存。不得捎带他人已暂存的改动。

**Codex 担任监督与验收人**。每次项目复核先读本页，再查看新提交、未提交差异和测试证据。按方案重跑关键用例，记录通过项、复现步骤、阻塞点和下一项。看到实现或提交记录只能证明有改动，复核通过才更新为“已验收”。仅在项目复核时更新台账，本文件不启动后台定时任务。

**状态流转**　待开始 → 可开工 → 开发中 → 待验收 → 已验收。验收失败转“需返工”，写明预期、实际、最短复现步骤。外部依赖无法满足时标“阻塞”，注明解除条件。完工比例只计算已验收项。

**变更与发布**　评分权重、封顶条件、正式战绩口径变动要留下前后对照、受影响的历史记录和规则版本。工程被覆盖、误发模型请求、错误计入战绩、界面与报告结论冲突，均阻止该批发布。未完成的后续功能不阻挡已独立验收的修复。

### 每次交付填写

复制下表追加到“检查记录”。一项可有多次复核，保留此前结论。测试证据用命令、关键输出和仓库相对路径，避免上传原始模型日志、密钥或私有配置。

| 记录项 | 填写内容 |
| --- | --- |
| 日期、任务、开发者 | 实际提交人及任务编号 |
| 版本与范围 | 提交号或工作区差异，涉及的源码、测试、说明 |
| 证据 | 测试命令及结果、界面操作和实际结果、旧数据是否改变 |
| Codex 复核 | 已验收 / 需返工 / 阻塞，列出未验证部分 |
| 下一步 | 下一项编号，或返工责任与复测条件 |

## 检查记录

### 2026-12-27 · V2-02、V2-04 · 竞技场与历史复盘已验收

- Orca 开发窗口从 `5701084` 交付 `c07e72d`（预览与报告版本核验）、`cba07c4`（共享面板与历史页）、`e2f099d`（竞技场接入与轮询）。本批没有修改正式判分规则。
- 独立复核发现比赛入口重复拼接席位目录，修复前从 `lane()` 复现 `board_missing`。修复后使用旧轮 `20261225-042358-381034` 的工程副本、模拟参赛进程和实际 KiCad CLI 重新导出与审计。A 组 3 错误、5 警告，B 组 19 错误、11 警告，双方报告均与图纸匹配。标准模式得分为 88 / 80，按 legacy 复算为 96 / 88。
- 在 1440px 和 390px 的 Chromium 中，分别从竞技场、历史复盘定位双方共 6 个走线交叉点。24 次定位均在可视区域内，按 Alt+R 可回到原问题。标记反算回 PNG 的最大投影偏差为 0.0104 像素，独立十字标校准最大误差为 0.226 像素，限值为 3 像素。
- 复核期间新增报告先到、绑定后到的测试。仅补写绑定后，轮询可恢复定位，移除绑定后清除标记。重点回归见 `tests/test_arena_drc_ui.py`、`tests/test_round_drc_ui.py`、`tests/test_preview_binding.py` 和 `tests/test_preview_view.py`。
- 监督端分别运行 18 个离线脚本和 `tests/test_kicad_local.py`，本次均通过。开发窗口在当前版本和临时导出的 `5701084` 上均遇到 `tests/test_history_page.py:333` 的 Chromium `ViewTransition opt-in disabled` 报错。该跨页动画问题可间歇复现，留待 V2-06 复查。
- 未发起付费比赛，未验证上游推理。正式 Runs 的 59 个文件内容和修改时间未变。旧预览无可靠版本关联时只读证据，不自动重写旧轮。

### 2026-12-27 · 历史复盘 DRC 诊断与定位 · 历史页范围已验收

- Orca 开发窗口交付 `c571a32`、`43b1b6a`、`f3dc80b`。复核修正 `4671cc7`、`dbe6392`。从「复盘」点击双方 DRC 数字即可分别载入清单，对照分类、按类型筛选和展开原始记录。
- Codex 逐项核对旧轮 `20261225-042358-381034`。A 组 3 错误、5 警告，B 组 19 错误、11 警告。38 条的数组索引、对象 UUID 和问题坐标均与原报告一致。临时副本上验证缺报告返回 404、坏 JSON 返回 422、空报告返回 200 且明确为零。原图缺少坐标变换时能查看证据，不画准星。
- 在临时工程副本用 KiCad 重新导出 PCB。1440px、390px 的 Chromium 分别点击 6 处走线交叉，标记均在屏幕内。由标记中心反算到 PNG 后，与报告坐标按变换投影的最大偏差小于 0.01 像素。另一项独立十字标校准 `python -B tests/test_preview_view.py` 实测最大误差 0.226 像素。叠图可能遮挡走线，定位时图旁显示图层和坐标，按 Alt+R 返回问题。
- 开发窗口报告 16 个离线脚本通过。重点回归为 `tests/test_round_drc_backend.py`、`tests/test_round_drc_ui.py`、`tests/test_drc_audit_independence.py`。复查基线 `be2c4fb`，正式审计计数和评分规则未变。真实 Runs 的 59 个文件内容与修改时间均未变化。未开赛，未在原目录生成变换文件。

### 2026-12-27 · 历史轮次复盘 · 已验收

- Orca 开发窗口交付 `1027f80`、`fbed261`、`28bf7e4`。入口为排行榜每行的「复盘」，可直接刷新 `/rounds/{run}`。回归见 `tests/test_history_page.py`、`tests/test_round_review.py`。
- Codex 独立复验使用旧轮 `20261225-042358-381034` 的临时副本。副本不含评审文档，同时模拟另一轮比赛正在进行。1440px 和 390px 的 Chromium 均能查看双方图纸及明细，A、B 分别为 96、88 分，双方未通过，不计正式胜负。页面没有读取 `/state` 或 `/history`，没有补写报告或改变比赛状态。
- 复核后修正了两处边界。前后轮跳过损坏的题目快照，只有总分的旧记录保留总分并将缺失分项留空。复盘仅展示已保存的最终状态，不还原过程帧。

### 2026-12-25 · BASE · 已验收

- 核对基准为 HEAD `b0e7f90` 加当时已暂存的目录迁移，实际路径见 [仓库说明](../README.md)。本轮仅检查现状，没有验收目录迁移本身。
- 在仓库根目录运行 `python -B tests/test_judge.py`，输出 `PASS` 和 `SCORE PASS`。运行 `python -B tests/test_arena.py`，输出 `PASS`。测试使用本机配置和临时比赛目录，没有调用付费模型。
- 只读复算本机 `Runs/20261225-042358-381034/`。A 得 96 分，PCB 24/24，DRC 3 项错误。B 得 88 分，PCB 20/24，DRC 19 项错误。双方 `passed=false`，现行 `round_outcome()` 返回 A 胜且计入战绩。旧版测试还要求双未通过同分计平局，V2-01 将有意修订该断言。
- 本地历史目录被 Git 忽略。后续回归必须有可随仓库运行的合成样例。现场这轮数据只作补充核对，不作为测试的唯一输入。
- 下一步由开发者交付 V2-01。Codex 重点复核双未通过、双方通过同分、镜像对局及复核中断四种边界。

### 2026-12-25 · V2-01 · 待验收

| 记录项 | 填写内容 |
| --- | --- |
| 日期、任务、开发者 | 2026-12-25 · V2-01 统一胜负判定与统计口径 · 开发者（执行代理） |
| 版本与范围 | 功能提交 `24f73a0`（`Unify round outcome rules and stats (V2-01)`）+ 本台账提交。涉及 `src/arena.py`、`web/index.html`、`tests/test_arena.py`、`使用说明.md`、`docs/README.md`。未开始 V2-02 或其他后续任务。 |
| 证据 | 1) TDD 先测后改：未改代码前 `python -B tests/test_arena.py` 在新增断言处失败（`KeyError: 'outcome'`，退出码 1）；单独调用旧版 `build_history()` 输入双方 `已交卷`、`passed=False`、96/88 分，旧版返回 `winner='A'`, `counted=True`，统计 A 为 `1 胜 0 负 0 平`。修改后 `python -B tests/test_judge.py` 输出 `PASS` 与 `SCORE PASS`，`python -B tests/test_arena.py` 输出 `PASS`。2) 覆盖七种 `reason`（`incomplete`/`unverified`/`mirror`/`both_failed`/`only_pass`/`higher_score`/`draw`）、同分双失败 vs 同分双通过、同模型不同档位、A/B 互换、空历史、复核失败（`audit_status=failed`）、非法分数与缺失证据、`score_version` 不一致及版本分组、排序与样本量、面板刷新与重启恢复、模型选择与 Token/成本统计保持。3) 浏览器实测（Python Playwright Chromium 159，进程内临时 HTTP 服务）：1280px 桌面与 390px 窄屏下主页结论与 `/state.outcome.note` 一致，历史列表显示“按新版胜负规则复盘”与 `note`，轮询不重置已选模型，无 JS `pageerror`，页面无横向溢出；`node --check` 通过，`outcomeText()` 仅返回后端 `note`。4) 真实 `Runs/20261225-042358-381034/` 只读复盘：96/88 分，`reason=both_failed`、`winner=null`、`leader=A`、`counted=false`、`outcome_version=2`，复盘前后 `Runs/` 下全部文件 SHA-256 与 mtime 完全一致（变化列表为空）。合成测试中已有 `自动评审.md`、`赛后评审.md` 与 `results.json` 在多次读取 `/history` 后逐字节不变。 |
| Codex 复核 | 待监督模型复核（开发者不自行标记“已验收”）。 |
| 下一步 | 待监督模型按方案复核 V2-01 并决定是否转为“已验收”或“需返工”。开发者未验证事项：① 未跑真实付费双模型完整开赛（仅用 mock 进程测试 `lane()` 的 `audit_status` 流转，KiCad 后台与真实模型推理端到端未现场验证）；② 未人工打开桌面 GUI 浏览器（内置 browser host 不可用，已用 Playwright 无头 Chromium 代替验证 DOM）；③ V2-03 的评分第二版（`score_version=2`）尚未实现，本次仅预留按版本分组及同轮版本不一致判 `unverified`（默认 `score_version=1`、`task_version=1`）。验收通过前不开始 V2-02。 |

### 2026-12-25 · V2-01 首次独立验收 · 需返工

**复核对象**　功能提交 `24f73a0`，交付记录 `c249261`。本次以监督身份复验，下面的异常均在独立临时目录复现，未改动胜负实现或正式历史。

**已通过**

- `python -B tests/test_judge.py` 输出 `PASS` 和 `SCORE PASS`，`python -B tests/test_arena.py` 输出 `PASS`。另用临时 HTTP 服务分别验证七类结论和 A/B 对调，共 14 组。重载后的 `/state`、`/history` 及新生成的报告在这些样例中一致。
- 实战轮 `20261225-042358-381034` 保留 96 / 88，`both_failed`、`winner=null`、`leader=A`、`counted=false`。双方 0 胜 0 负 0 平，胜率“—”，通过率 0/1。复盘前后 `Runs/` 下 59 个文件的 SHA-256 与修改时间均未变化。
- 原自动报告仍记载旧规则的“A 组胜”。历史列表可见“按新版胜负规则复盘”。复验时继续保留原报告，不应用新结论覆盖。

**返工与复测清单**

复用 `tests/test_arena.py` 的 `lane_rec()` 和 `put_round()`。以不同模型、同档位 A 通过 80 分、B 未通过 70 分为正常对照。每个变体单独使用临时目录，写入后调用 `arena.latest()` 恢复席位，再查两个接口并生成新报告。只有测试 `round_outcome()` 本身无法覆盖读盘路径。

| 编号 | 最短复现 | 首验实际行为 | 复验必须满足 |
| --- | --- | --- | --- |
| R1 · 阻断 | 将 A 的 `score_detail` 置为空数组，分别将 `score` 设为 `true`、101、-1，保留 `audit_status=complete` | `ensure_score()` 因明细为空先补算，非法分数被替换，三个案例均返回 `only_pass`，A 被计为正式胜方 | 先校验显式提供的分数。非法时 `unverified`、不计战绩、不增加有效席位。合法旧分缺明细时保持原分。真正缺分的旧记录仍按原规则补算 |
| R2 · 阻断 | 将正常对照中 A 的 `audit_status` 改为未定义值 `interrupted` | `_audit_status()` 将未知状态推断成 `complete`，A 获得正式胜场 | 只有字段缺失的旧记录可按证据推断。新记录未知状态应视为复核不完整。检查状态接口、历史、报告与统计分母 |
| R3 · 阻断 | `busy=True`，B 已交卷。A 设为 `audit_status=pending`，状态分别为“原理图设计”“PCB 设计”“执行中”“检查中” | 四种状态下 `/state.outcome` 均提前返回 `incomplete`，前端因比赛未结束而隐藏该结论 | 进行中统一返回 `null`，避免只枚举部分状态。结束后仍能区分正常交卷、超时、停止与复核失败 |

**交付要求**　R1、R2 覆盖证据有效性，R3 覆盖进行中状态。按功能分别提交修正及回归测试，保留已有七类用例。补充复核失败的界面检查，避免把“复核缺失”显示成已证实的工程失败。提交后列出新提交号、复测命令和结果，交由 Codex 独立复验。

**界面调整单独核对**　平台名称统一为“KiCad 模型竞技场”。题名和摘要由 `task/task.json` 提供，经 `/state.task` 只返回 `title` 和 `summary`。Chromium 在 1440、1024、390、350 像素下验证标题、题面弹窗、历史数据与文件页返回链接，切换测试题目后轮询不重置模型。此次未实现多席位或题库选择，未发起真实付费比赛。

### 2026-12-25 · V2-01 返工 · 待验收

| 记录项 | 填写内容 |
| --- | --- |
| 日期、任务、开发者 | 2026-12-25 · V2-01 返工（R1–R3 与复核失败界面检查） · Codex 开发者 |
| 版本与范围 | 基于监督模型 `5c7eb1d`（保留 `7f4ad47` 平台名称与赛题标题/摘要改动），按功能分三批提交：R1 `d37e43f`、R2 `23efbb4`、R3 `9dd8fe7`；本条台账记录随文档单独提交。涉及 `src/arena.py`、`tests/test_arena.py`、`web/index.html`（仅 R2 复核状态展示）、`使用说明.md`、`docs/README.md`。`task/task.json`、`task/brief.txt` 未改。 |
| 证据 | **测试先行（修改实现前均已失败）**：R1 回归在 `True` 用例报 `AssertionError: (True, 'invalid explicit score was recomputed', 1)`；R2 未知 `audit_status` 断言失败；R3 在 `原理图设计` 报 `AssertionError: ('原理图设计', {'reason': 'incomplete', ...})`。<br>**离线测试与语法检查**：修复后运行 `python -B tests/test_arena.py` 输出 `PASS`（原七类结论、A/B 对调、镜像、复盘保护等用例全部保留）；`python -B tests/test_judge.py` 输出 `PASS` 和 `SCORE PASS`；抽取 `web/index.html` 内联脚本执行 `node --check` 退出码 0。<br>**R1（`d37e43f`）**：复用 `lane_rec()`、`put_round()`，每个变体清空独立临时 `runs2` 后写入，调用 `arena.latest()` 恢复席位，再查 `/state`、`/history` 并调用 `write_report()`。对照 A 80 通过 / B 70 未通过为 `only_pass`（双方 `valid_lanes=1`）。A `score_detail=[]` 且 `score=True/101/-1` 时，`score_design` 调用次数为 0，两接口均 `unverified`、`winner=null`、`counted=false`，A 席 `score=null`、`valid_lanes=0`、`passes=0`、`games=0`、`win_rate/pass_rate/median_score=null`，B 席 `valid_lanes=1` 且 `games=0`；报告含 `reason=unverified` 与同一 `note`、无“A 组胜”。合法 `80` 缺明细保持 `80` 且不补算，判 `only_pass`；真正缺 `score` 字段的旧记录调用补算并采用补算结果。各用例 `results.json` 读取前后字节完全一致。<br>**R2（`23efbb4`）**：`audit_status` 仅字段缺失时按证据推断；显式 `interrupted`、`unknown_state`、`null`、`123` 及 `complete` 但证据无效均不返回 `complete`。磁盘恢复后 `/state`、`/history`、新报告与统计一致判 `unverified`、不计胜负和有效席位（双方 `games=0`，A `valid_lanes=0`，B `valid_lanes=1`），`legacy=false`，报告 `passed` 格为“未确认”。缺字段且证据合法的旧记录仍推断通过并标 `legacy=true`。Chromium 实测（Python Playwright，临时 HTTP 服务与临时目录）：`failed` 与 `interrupted` 下 A 卡片显示“复核不完整”、无“未过硬门槛/硬门槛通过”，日志提示“硬门槛结论未确认”，历史行 A 显示“复核不完整”且结果“不计战绩”，评分明细弹窗显示“硬门槛 passed：未确认（复核不完整）”，`#note` 显示复核不完整；对照 B 卡片仍正常显示“未过硬门槛”和“自动项未通过。”；1440/390px 无横向溢出、零 `pageerror`。<br>**R3（`9dd8fe7`）**：`busy=True` 时，“原理图设计”“PCB 设计”“执行中”“检查中”、未列举的“自定义未列举阶段”及两席短暂同时看似完成的场景，`/state.outcome` 与 `round_outcome()` 均返回 `null`。`busy=False` 后正常交卷返回 `only_pass`（A 胜、计入战绩）；`已超时/已停止/调用异常/后台中断/启动或运行失败`（含 `audit_status=failed`）均返回 `incomplete` 且 `note` 保留具体原因；`已交卷` 但复核失败返回 `unverified`。恢复未完成的落盘记录时 `/state.outcome=null`，历史与报告 `reason=pending`、`counted=false`。Chromium 实测 `busy=True` 四种进行中状态下 `/state.outcome` 为 `null` 且 `#note` 无胜负结论；切到 `busy=False` 后 `#note` 分别正确显示“复核不完整，无法判胜”（复核失败）、“A 组已超时”（超时）与“A 组通过硬门槛，通过方胜”（正常交卷），零 `pageerror`。<br>**正式数据与配置保护**：返工前快照与本批次全部测试结束后对比，仓库 `Runs/` 下 59 个文件的 SHA-256 与 `mtime_ns` 完全一致（新增/删除/修改均为 0）。只读复算 `Runs/20261225-042358-381034/` 得 96 / 88、`both_failed`、`winner=null`、`leader=A`、`counted=false`，未调用写报告。`git diff 7f4ad47 HEAD -- task/task.json` 为空；主页 `<title>`/标题、`files.html` 返回链接、`README.md`、`使用说明.md` 均为“KiCad 模型竞技场”；`arena.TASK` 与 `task/task.json` 的 `title`/`summary` 一致且只含这两个键。 |
| Codex 复核 | 待监督模型（Codex 验收人）按首验复测清单独立复验；开发者不自行标记“已验收”。 |
| 下一步 | 交 Codex 独立复验 V2-01。V2-02 保持“待开始”，本次未开发。未现场发起付费双模型完整比赛（本轮均为离线合成数据、mock 与无头 Chromium 验证，不调用模型、不消耗 Token）；KiCad 后台与真实模型端到端链路留待验收人按需核对。 |

### 2026-12-26 · V2-01 独立复验

在 `eccfc84` 基础上检查了 R1–R3。另复现了一条遗漏路径。磁盘中有显式非法分数时，`latest()` 将其转成空值，再对恢复后的席位调用 `write_report()` 会触发补算，误报 A 获胜。Orca 开发窗口修正了 `src/arena.py` 并补充 `tests/test_arena.py`。复验后，布尔值、101、−1 均判为 `unverified`，真正缺分的旧记录仍可补算。

监督复测运行 `python -B tests/test_arena.py` 和 `python -B tests/test_judge.py` 均通过。用临时目录独立复验恢复、历史和报告，Orca 浏览器核对了复核中断的卡片、评分明细与历史提示。只读复算原五灯板为 96 / 88，双方未通过，A 分项领先，正式胜场为零。对比正式 `Runs/` 下 59 个文件，内容与修改时间均未改变。未发起付费比赛。

### 2026-12-26 · V3-01 分难度题库与自由选题

Orca 的 Codex 窗口在 `eccfc84` 基础上分批实现了题库、赛程、裁判、页面与历史统计。监督复核使用同一工作区的未提交差异。保留五灯板 V1，新增 LED 指示板与 555 单灯指示板。详见[题库使用说明](../使用说明.md#赛题与多题接口)。

| 验收范围 | 证据 |
| --- | --- |
| 题库和调度 | `tests/test_tasks.py`、`tests/test_multi_task.py` 和 `tests/test_arena.py` 均通过。非法选题在创建比赛目录前拒绝，旧数组仍开默认题。三道题都在临时目录验证了两份独立工程、题面、限时、文件下载与轮次恢复。 |
| 评分 | `tests/test_judge.py` 和 `tests/test_judge_v3.py` 通过。新题的参考网表按题面独立列出，逐个改错 6 和 24 个引脚均被识别。合成满分和错误用例通过。返工后，缺原理图或无走线时旧报告不足以通过，删除 ERC、DRC 报告后缺分补算缓存会失效。 |
| 运行环境 | 临时目录以模拟选手替代模型，使用本机真实 KiCad 后台和 KiPy 绑定、导出图纸、网表、ERC 和 DRC。三题六个空白工程均为 0 分且未通过。 |
| 页面 | `tests/test_web_v3.py` 通过。Orca 浏览器复验桌面和手机宽度、改选与锁定、分题计数及 Token 汇总。筛掉已选题或筛选无结果时不能确认。 |
| 正式数据 | 经授权在服务空闲时正常重启。原轮次可查看文件，成绩 96 / 88，双方正式对局数均为 0，原有 59 个文件均未改写。未启动真实模型比赛，未验证新题实物功能。 |

本次验收不涵盖 V2-02 至 V2-06 或自动连赛。后续可按 V2-02 继续整理 DRC 问题与证据。

### 2026-12-26 · UI-P0/P1 工程台视觉化与图上错误定位 · 待验收

| 记录项 | 填写内容 |
| --- | --- |
| 日期、任务、开发者 | 2026-12-26 · UI-P0 / UI-P1 · Codex 开发者窗口 |
| 版本与范围 | 基于工作区未提交差异实现（未新建提交，未触碰既有 `.gitignore` 修改）。方案：`docs/UI视觉化改造方案.md`；代码：`web/index.html`、`src/judge.py`、`src/arena.py`；新增测试：`tests/test_preview_view.py`、`tests/test_ui_visual.py`；文档：`README.md`、`使用说明.md`、`docs/V2开发方案.md`。不改动胜负判定、评分权重与赛程。 |
| 证据 | 8 个离线测试脚本连续运行全部通过（总耗时 26.1s）：`test_judge.py`（`PASS` / `SCORE PASS`）、`test_judge_v3.py`、`test_arena.py`、`test_tasks.py`、`test_multi_task.py` 均 `PASS`；`test_preview_view.py` 输出真实 `kicad-cli` 十字标校准最大像素误差 `0.226px`（限值 3px）与 `PASS`；`test_web_v3.py` 未修改原断言输出 `PASS` / `BROWSER PASS`；`test_ui_visual.py` 输出 `PASS`（覆盖深色系主题、双方未通过中性分色、SVG 准星像素位置误差 <2px、聚焦/完整画布切换、聚合与弹窗前后定位、无 sidecar 不画猜测标点、模型总结安全加粗与 XSS、满分折叠、拓扑卡选择、390px 无横向溢出）。正式 `Runs/20261225-042358-381034/` 未改写：文件仍为 59 个、`.view.json` 数为 0。截图在临时副本上生成，保存在本机 `work/screenshots/`（该目录已被 Git 忽略）：`01_live_schematic.png`（默认原理图首屏）、`02_live_pcb_focus_pins.png`（板框聚焦 + 准星/数字聚合徽标 + 详情弹卡）、`03_live_pcb_full_canvas.png`（完整画布对照，可见 A 组 stray 线把板子缩在右下）、`04_task_picker.png`（拓扑卡选题弹窗）、`05_score_modal.png`（条形图评分明细）、`06_history_panel.png`（历史区）、`07_mobile_390.png`（390px 手机视图）。复现脚本：`work/capture_ui.py`。 |
| Codex 复核 | 待独立复核（开发者自测通过，按台账规则标「待验收」而非「已验收」）。未验证：真实付费模型开赛流程、P2 历史缩略图与独立路由（不在本次范围）；V2-04 全量验收（任意历史轮次/旧图重新导出校准与 V2-02 问题分类）仍需按原方案单独复核。 |
| 下一步 | 复核上述截图与测试证据；如需调整配色/密度按反馈微调，确认后可按功能小批次提交（方案文档、后端预览变换与测试、前端视觉与交互及测试、使用说明分别成批）。 |
### 2026-12-26 · UI-P0 补丁：放大预览滚轮缩放与背景锁滚 · 待验收

- 问题：全屏「图纸放大预览」只显示「滚轮缩放」提示文字但未绑定滚轮事件，弹窗内容恰好不超高时滚轮穿透滚动底层页面。
- 修复（仅 `web/index.html`）：`#zoom` 增加以光标为中心的非被动滚轮缩放（50%–1200%，`e.preventDefault()`）、拖拽平移、双击/按钮「适应」复位、`+/−` 按钮与百分比显示；用纯 CSS `:root:has(#zoom[open])` 同步锁定根节点与 body 的 `overflow`（避免 `<dialog>` 异步 `close` 事件导致解锁延迟），关闭后自动恢复；打开时焦点落在对话框容器本身，不设默认按钮焦点圈。
- 证据：`tests/test_ui_visual.py` 新增断言——打开时 `getComputedStyle(document.documentElement).overflow === 'hidden'`，连续滚轮放大后矩阵缩放增大且 `window.scrollY` 不变、拖拽不改变背景滚动、双击恢复 100%、按钮缩放有效、Esc 关闭后 `overflow` 解锁且滚动位置不变。`tests/test_ui_visual.py` 与未改动的 `tests/test_web_v3.py` 均 `PASS`；`work/screenshots/08_zoom_modal_wheel.png` 为 201% 缩放实测截图。纯前端修改，刷新页面即可生效。