# KiCad 模型竞技场

在同一页面并排查看两个 Codex 模型的 KiCad 原理图、PCB、工具调用和独立检查结果，内置 100 分制自动评分、`passed` 硬门槛判定、跨轮历史战绩（胜负/通过率/均分）以及 Token 用量与可配置单价的成本统计。

> **当前评分口径（2026-12-28）**：七道题统一使用 V2（`score_version=2`）六项 30/10/15/15/15/15、49/59/79 封顶与各自硬门槛。旧版评分兼容已取消：旧版、无版本或非法版本历史仅作不可计分档案，不补算、不写回、不计胜负与均分。

## 本机启动

双击项目根目录的 **Start.cmd**，或在此目录运行以下命令。

```powershell
python -B src/arena.py
```

打开 [数据概览首页](http://127.0.0.1:17851/)，首页使用 `/state`、`/history`、`/tasks` 展示累计轮次、去重模型、可用赛题、累计 Token、最近 5 场、同口径 Top 5 与 3 个推荐赛题，并按当前忙闲显示「创建比赛 / 进入实时观赛 / 创建新比赛」等入口。点击首页入口或左侧栏「竞技场」进入 `/arena`（可直接刷新），在竞技场点「换题」选择五灯流水板（默认，限时 45 分钟）、LED 指示板（15 分钟）、555 单灯指示板（25 分钟）、故障维修（15 分钟）或自主设计（20 分钟）；确认选题或点击推荐题只进入赛前配置，不会启动比赛，即使已有旧轮也会打开干净配置且刷新后仍停留配置界面。再分别选择 A、B 的模型和思考强度，点击「同时开赛」或「再赛一轮」才会访问模型服务、消耗模型额度。默认单轮标准模式。选择 3 或 5 轮会连续启动相应轮数，每轮都有两个独立模型会话。每次比赛单独写到本项目的 `Runs/` 下，Git 忽略该目录；每轮交卷后自动生成 `results.json` 与 `自动评审.md`（人工撰写的 `赛后评审.md` 不会被覆盖）。重启后竞技场自动显示最近一次保存的结果（旧记录会自动补算评分）。侧栏下部提供「单价设置」与「系统状态」（本机连接、依赖和模型目录），也可点顶部单价图标或页面内「单价设置」配置每 1M Token 的输入/缓存/输出费率（存于本机 `pricing.json`，已被 Git 忽略），历史成本随即重算。「本轮文件」可在浏览器中查看报告或下载工程文件。比赛规则、评分细则、战绩口径和 Token 统计说明见 [使用说明](使用说明.md)。

同一端口只运行一个实例。修改 Python 后，先在空闲时点击「关闭服务」，再从此目录启动。修改页面后刷新浏览器即可。

## 平台外壳、首页与三种工作态

所有页面共用 `platform.js/css` 生成的固定左侧栏：KiCad 硬件评测品牌、首页 `/`、竞技场 `/arena`、赛题库 `/task-library`、排行榜 `/leaderboard`、历史战绩 `/history-records`，下部为单价设置、系统状态和折叠按钮。桌面展开 220px、收起 64px，折叠偏好全站统一持久化，跨页导航（包括点击「竞技场」）保持当前展开/收起状态；首次直接进入竞技场默认收起以保证双图纸宽度，其他页面首次进入默认展开。移动端为可 Esc 关闭并同步 `inert` 的键盘友好抽屉。顶部保留精简页名、连接状态与各页已有操作。比赛进行中，各页侧栏「竞技场」入口显示绿色呼吸灯与「进行中」，并尊重减少动效设置。旧 `/?task_id=`、`/?taskPicker=1` 重定向到 `/arena` 的干净配置或选题弹窗，旧 `/#historyPanel` 重定向到 `/history-records`；`/history` 数据接口、`/rounds/<run>` 与 `/files/<run>/` 保持可用。页面外壳在正文解析前生成，静态资源按文件版本自动长期缓存，`/history` 按轮次与单价文件签名缓存，首页各数据区渐进渲染并预留布局高度；同源跨页过渡在支持时启用且遵循减少动效设置。

竞技场按服务端 `/state` 切换赛前配置、赛中观赛（`busy`）与赛后复盘（有 `run` 且非 `busy`）。`/arena?new=1` 会把旧轮隔离在渲染之外：题面、卡片、计时、默认模型（取服务端 `fresh()` 阵容）和按钮都按干净赛前配置显示。新建配置视图会把已校验的拟用题保存在当前导航条目的 `history.state` 中（URL 保持 `/arena?new=1`），手动换题同步更新，刷新后仍保留该题与完整时限；无指定题目的新建默认五灯流水板，忙时忽略该状态并显示实际进行中的轮次与题面、剩余时间、文件和模式，绝不覆盖当前比赛。其他未提交设置不持久化。赛后本轮图纸、标题、模式与判定始终读本轮字段，下轮选题/模式/轮数与卡片内折叠的下轮模型档位互不覆盖。赛前为「创建比赛」视图，隐藏空画布与图纸工具栏；赛后提供复盘本轮、排行榜和历史战绩入口。排行榜与历史战绩复用同一套筛选、分榜、Token/成本汇总与历史轮次渲染，历史每行可进入只读复盘。题库页以卡片网格展示拓扑、难度、规格与摘要，支持难度筛选、搜索、完整题面和失败重试；「选用此题」经 `/arena?task_id=<id>&new=1` 直达干净配置（`busy` 时禁用并拒绝参数生效），绝不自动开赛。

赛后复盘在双方最终图纸/评分卡之后、下轮配置之前提供「本轮对比」区（判定栏另有「本轮对比」跳转链接）：展示总分差（A−B）与分数较高方、仅由后端 `outcome` 生成的正式判定、`/state.lanes` 的硬门槛结论、各项得分、对比条形图和最大分差，以及 ERC/DRC/未连接/图板差异/用时/总 Token 差异。评分子项统一显示 V2 六项并附原始分对照；历史档案只显示不可计分提示。正式胜方、passed、outcome 与总分均不在前端重算；双方未通过只展示分项差并标注非正式胜方，复核 pending/unverified、中止或旧字段缺失时标注「数据不完整，仅供定位差异」，缺失显示「—」，结果随赛后轮询更新且不受下轮草稿影响。

竞技场双方 DRC 数字是可键盘操作的按钮，按需调用 `GET /rounds/<run>/<A|B>/drc` 打开与历史复盘共享的分类/类型筛选、原始证据、A/B 对照与逐处定位面板（`web/assets/drc-diagnosis.js`）。比赛中只读取已有报告，不触发实时 DRC：无复核报告时明确提示，单侧已复核可先查；`/state` 返回报告内容指纹和独立的绑定文件 `stat` 指纹，报告或绑定单独变化会在轮询后自动失效缓存与旧标记。定位还要求 `v=2` 预览（PNG 哈希）与板文件/报告绑定一致、报告 `preview_token` 匹配当前图；旧数据或绑定缺失仍可看证据但禁用定位。预览 PNG 通过 `pv` 令牌请求并返回同一份校验字节。

历史轮次只读复盘页 `GET /rounds/<run>` 可由历史战绩「复盘」直达和刷新，展示题目与冻结题面、运行模式、双方模型档位、统一判定、逐项评分明细、用时/工具调用/Token，以及原理图/PCB 切换与缩放；支持上一轮（更早有效轮次）、下一轮（更晚有效轮次）、返回历史战绩、返回榜单和本轮文件。数据只来自该轮 `results.json`、`task.json` 快照和受限预览路由 `GET /rounds/<run>/previews/<A|B>/<sch|pcb>.png`，复用 `history_lane`、`round_outcome` 与 `review-compare.js`，不读取 `/state`、不轮询、不创建或改写比赛；前后轮会跳过缺失或损坏的记录。非法轮次/路径返回 404，结果缺失或损坏、快照损坏返回明确错误页。旧轮无快照或无 `.view.json` 时按完整原图降级并保留缩放，缺图显示占位；页眉与榜单/历史行均标注「评分 vN」；五灯 V2 记录另展示原始分/最终分、封顶原因、`passed_reasons` 与五拍功能核对，旧记录只有总分而缺逐项明细时，分项显示缺失（`—`）并标注「数据不完整」，不按 0 分比较。

历史复盘页的双方 DRC 数字按需调用 `GET /rounds/<run>/<A|B>/drc`，只读取该席固定 `drc.json`（复用轮次/路径校验；缺失 404，损坏或格式错误 422，有效空数组返回 200 并标为真正零问题）。接口保留 `violations`、`unconnected_items`、`schematic_parity` 原数组及索引、类型、原文、图层、坐标、对象 UUID，按错误、警告、未连接、图板差异独立汇总，首版每条独立不合并；仅使用问题自身 `pos` 和已识别单位（`mm`/`mil`/`inch`/`in`，统一换算为毫米）计算定位坐标。页面支持类别/类型筛选、展开原始证据、A/B 对照与键盘操作；可定位项切换到对应 PCB，在同一图上高亮居中并聚焦视口，支持 `+/-` 缩放、方向键平移、`Alt+R` 或「返回问题」回到清单。无图/缺变换提前标为仅查看坐标，缺坐标、未知单位、图尺寸不匹配、越界或过期请求不绘制猜测标点并说明原因。

## 选哪种模式

首次使用建议选标准模式和 1 轮。复现旧工具限制时选传统模式。增强模式增加自动布线、仿真和工程分析工具。选择「自主设计 · 宽压指示灯」会切到自主模式，允许自行选择限流位置、阻值和封装。按 Shift+H 可同时选择两个模型各自目录中的最高思考档。历史按模式分榜。

开赛前预检分两层。第一层在创建轮次前：竞技场页面的「开赛前环境预检」面板显示 `GET /preflight` 的本机诊断（Codex 配置与 `codex.exe`、KiCad CLI、KiPy 解释器及 `kipy` 包、`kicad-mcp-pro` MCP 配置、可用模型及思考档位、赛题与初始工程三件套、输出目录临时写入可写性，以及模型单价提醒），返回标准 JSON（节选示例）：`{"ready": true, "checks": [{"name": "KiCad CLI", "status": "ok", "message": "kicad-cli 文件存在且路径有效"}, {"name": "模型单价", "status": "warn", "message": "未配置单价，仍可开赛"}]}`（实际 `checks` 含 9 项，`status` 为 `ok`/`warn`/`error`），支持「重新检查」。可开赛时面板默认折叠明细并保留提醒摘要，可用键盘聚焦摘要后按 Enter 展开；有阻断项时自动展开并给出修复原因，比赛中隐藏。单价未配置属于提醒（`warn`），不阻止开赛；其余必要条件不满足为阻断（`error`），`ready=false`。`POST /start` 在建轮前会重新读取磁盘配置、模型目录、依赖路径与输出目录，并核对两侧模型与档位：不会沿用页面检查时的过期通过结果（非法模型/档位返回 400，环境阻断返回 409，建目录或写 task.json 失败返回 500）。失败时不创建轮次、不启动模型进程、不扣费，`/state` 仍指向旧轮；目录创建或 `task.json` 写入失败也会先写暂存目录再原子改名，失败只清理自己创建的暂存目录并保留旧 `run_dir`。配置、CLI 或模型目录修复后点「重新检查」即可生效（无需重启；若某赛题在启动时未通过校验而未注册，恢复其文件后按面板提示重启服务）。该检查不发送模型推理，不能证明代理额度或上游模型可用。面板内「查看历史战绩」链接到 `/history-records`，配置损坏时仍可查看旧轮与历史。

第二层仍在原开赛流程、模型计时放行前：双方各自复制独立工程到本轮目录、启动独立 KiCad API 套接字，执行 `verify.py` 工程路径与版本验证，再运行 `src/preflight.py` 核对工具白名单和工程读写。标准、增强和自主模式还在一次性副本上实际执行删除、回滚和保存。任一侧工程预检失败就中止本轮及本次系列，双侧通过原同步屏障后才同时放行模型进程。可用 `python -B tests/test_kicad_local.py` 验证本机 KiCad/MCP 工程预检，测试仅创建临时工程，不调用参赛模型。双路本地赛程联测可运行 `python -B tests/test_kicad_race_local.py`：在系统临时副本中启动真实 KiCad 双后台与模拟参赛进程（严禁真实模型），覆盖提交、停止、单侧异常、提交时双方 `complete` 与异常/停止不计胜场，全程只写临时副本的 `Runs`。过程回放采集（R1）离线回归可运行 `python -B tests/test_replay_capture.py`：只在系统临时目录用模拟参赛子进程验证连续去重、收卷末帧、整轮共享容量、写盘异常与损坏末行降级、事件白名单及 DRC 里程碑分离，不启动真实模型比赛。

评分版本与档案口径：七题统一使用评分 V2（`score_version=2`）；旧版、无版本或非法版本历史只作不可计分档案，不补算、不改写、不计胜负与均分（详见 [使用说明](使用说明.md)）。

## 运行环境

已验证的主程序环境为 Windows、Python 3.12。若 Python 环境缺少依赖，在项目根目录执行 `python -m pip install -r requirements.txt`。另需以下本机工具和配置。

- npm 安装的 Codex CLI，使用当前 Windows 用户的 `~/.codex/config.toml`、模型目录和已登录的本地模型代理。
- 在 Codex 中配置名为 `kicad-mcp-pro` 的 stdio 服务，其环境变量 `KICAD_MCP_KICAD_CLI` 指向 KiCad 11 的 `kicad-cli.exe`。
- 工程路径验证由 `%APPDATA%\uv\tools\kicad-mcp-pro\Scripts\python.exe` 运行，使用该环境中的 KiPy。

`config.toml` 默认读取 `Path.home()/.codex/config.toml`（相对 `model_catalog_json` 路径也以该目录为基准），设置环境变量 `CODEX_HOME` 时可改用其指定目录（`src/preflight.py` 同样遵循）。配置缺失、TOML/JSON 损坏、目录为空或缺少 `APPDATA` 时服务仍能启动并提供历史与诊断接口。

模型凭据和全局配置保持在用户目录。不要将它们复制到仓库。

## 目录结构

```text
├─ Start.cmd            # 一键启动入口（根目录双击）
├─ src/                 # 后端与裁判：arena.py（服务/赛程）、tasks.py（赛题与裁判注册表）、judge.py（通用解析/导出/预览/DRC/审计导出）、judge_v2.py（七题统一 V2 评分与专属裁判）、kicad11_chaser_rules.json（KiCad 11.0 规则与默认忽略基准，七题共用）、verify.py（工程路径校验）
├─ web/                 # 前端页面（index.html、history.html、task-library.html、round.html、files.html）与共享/页面资源（assets/）
├─ task/                # 默认五灯板（task.json、brief.txt、Starter/）及 led-indicator/、timer-led/、repair-led/、open-led/
├─ tests/               # 离线测试：test_arena.py、test_judge.py、test_judge_v3.py、test_tasks.py、test_multi_task.py
├─ Runs/                # 比赛输出目录（本地生成，Git 忽略）
└─ pricing.json         # 本机 Token 单价配置（本地生成，Git 忽略）
```

## 后续开发

| 修改内容 | 入口 |
| --- | --- |
| 数据概览首页（`/`）：统计卡、最近 5 场、同口径 Top 5、推荐赛题与动态入口 | `web/home.html`、`web/assets/home.css`、`web/assets/home.js` |
| 竞技场页面骨架（`/arena`）与弹窗结构 | `web/index.html` |
| 三态工作布局、题库选题、模型/模式设置、图纸与准星、评分明细、复盘入口与轮询 | `web/assets/arena.js`、`web/assets/arena.css` |
| 赛后/历史复盘共用的「本轮对比」纯展示数据整理与渲染（后端 outcome 唯一判定来源） | `web/assets/review-compare.js`、`web/assets/review-compare.css` |
| 排行榜（`/leaderboard`）与历史战绩（`/history-records`）共用结构、筛选/分榜/汇总与历史复盘入口 | `web/history.html`、`web/assets/history.css`、`web/assets/history.js` |
| 历史轮次只读复盘页（`/rounds/<run>`）直达/刷新、前后轮导航、评分明细、图纸缩放与 DRC 诊断定位 | `web/round.html`、`web/assets/round.css`、`web/assets/round.js` |
| 多页固定侧栏、移动抽屉、连接/忙闲状态、公共设计变量/图标、系统状态与共享单价弹窗 | `web/assets/platform.css`、`web/assets/platform.js` |
| 赛题库独立页（`/task-library`）卡片、筛选/搜索、题面弹窗与忙时锁定 | `web/task-library.html`、`web/assets/task-library.css`、`web/assets/task-library.js` |
| 共享电路拓扑 SVG（竞技场选题弹窗与题库卡片/题面弹窗共用） | `web/assets/task-topology.js` |
| 本轮文件页 | `web/files.html` |
| 模型目录、文件与工具白名单、定时、双路进程、Token 统计、历史战绩、单价配置与本地 HTTP 接口 | `src/arena.py` |
| 过程回放证据采集（R1：变化帧、事件白名单、整轮容量与降级摘要，详见 [使用说明](使用说明.md#过程回放采集r1)） | `src/arena.py`（`render_loop`/`consume`/`lane` 与 `replay_*` 辅助函数） |
| 双侧同步回放页与受限回放接口（R2，详见 [使用说明](使用说明.md#双侧同步回放r2)） | `web/replay.html`、`web/assets/replay.js`、`web/assets/replay.css`、`src/arena.py`（`round_replay_*` 与路由）、历史/复盘入口 |
| 默认题名称与摘要（重启及新轮生效，进行/显示中轮次读快照） | `task/task.json` |
| 赛题注册、定义与三件套校验、公开元数据、唯一裁判注册表 `JUDGES` | `src/tasks.py` |
| 分模式工具配置、独立工程预检、LED 双工况仿真 | `src/arena_tools.py`、`src/preflight.py`、`src/led_spice.py` |
| 开赛前环境预检（`GET /preflight`）、`/start` 动态复核与原子建轮 | `src/arena.py` |
| 参赛提示和初始工程 | `task/brief.txt`、`task/Starter/` |
| 通用网表导出、预览导出、DRC 解析、ERC/DRC/网表导出审计 | `src/judge.py` |
| 七题统一 V2 六项评分、功能规则 pass/fail/unknown、五灯五拍推演（仅五灯）、49/59/79 上限、硬门槛、证据时效与规则/忽略检查 | `src/judge_v2.py`、`src/kicad11_chaser_rules.json` |
| 后台 KiCad 版本与工程路径校验 | `src/verify.py` |
| 离线网表判定与自动评分回归测试 | `python -B tests/test_judge.py` |
| 预览坐标映射 sidecar、背景色裁切与真实 KiCad 十字标校准（≤3px，无 CLI 自动跳过实机项） | `python -B tests/test_preview_view.py` |
| 深色工程台布局、板框聚焦、图上 DRC/ERC 准星与聚合定位、弹窗交互 Chromium 测试（不调用模型） | `python -B tests/test_ui_visual.py` |
| 本机参赛参数、文件、单价、Token 与历史战绩接口测试（不调用模型） | `python -B tests/test_arena.py` |
| 赛题注册校验与 `/tasks`、`/brief`、`/state.task` 接口测试（不调用模型） | `python -B tests/test_tasks.py` |
| 多题开赛、赛程/裁判参数化、白名单、历史分组与重启恢复测试（模拟进程，不调用模型） | `python -B tests/test_multi_task.py` |
| 双路真实 KiCad 后台与模拟参赛进程的提交/停止/单侧异常联测、双方 `complete`、不计正式胜负与临时 `Runs` 隔离 | `python -B tests/test_kicad_race_local.py` |
| 题库选题弹窗、赛前/赛中/赛后布局、旧锚点兼容、手机/键盘/XSS/断网保护 Chromium 离线测试（不调用模型） | `python -B tests/test_web_v3.py` |
| 首页数据、路由/旧链接、侧栏折叠与移动抽屉、干净赛前配置、默认阵容、忙闲切换与文件长路径 Chromium 测试 | `python -B tests/test_home_dashboard.py` |
| 独立战绩页直达/刷新、复盘入口、筛选/模式分榜/汇总一致性、单价持久化、跨页与旧锚点、XSS、空态与 390px Chromium 测试 | `python -B tests/test_history_page.py` |
| 历史轮次只读复盘后端/浏览器回归：磁盘隔离、前后轮跳过坏记录、旧轮缺明细/无变换、缺图、坏数据、XSS 与 390px | `python -B tests/test_round_review.py` |
| 历史轮次 DRC 解析与 `/rounds/<run>/<A|B>/drc` 固定文件接口回归：四类统计、自身坐标/单位、零问题/缺失/损坏/格式错误与越界路径 | `python -B tests/test_round_drc_backend.py` |
| 历史复盘 DRC 诊断 Chromium 回归：按需加载、筛选、原始证据、PCB 高亮居中、键盘/返回问题、旧轮无图无变换、过期请求、XSS 与窄屏 B 组 | `python -B tests/test_round_drc_ui.py` |
| 独立题库页直达/刷新、共享拓扑、筛选/搜索/零结果、题面失败重试、跨页选用与忙时锁定、参数校验/XSS/390px 测试 | `python -B tests/test_task_library.py` |
| 赛后对比区成对指标、最大差值、双失败/平局/镜像/pending/unverified/中止/缺失边界、草稿隔离、轮询更新、XSS/390px 测试 | `python -B tests/test_review_compare.py` |
| 七题统一 V2 正反网表、极性/无极性互换、等价拓扑、满分/空板/扣分与陈旧证据防护测试 | `python -B tests/test_judge_v3.py`、`python -B tests/test_usb_c_sink.py`、`python -B tests/test_relay_driver.py` |
| 五灯 V2 逐引脚功能核对与五拍推演（网名无关、无极性互换、合并/短路、未知与失败分离）离线测试 | `python -B tests/test_judge_v2_functional.py` |
| 五灯 V2 六项评分、封顶证据、硬门槛、规则与默认忽略基准离线合成测试 | `python -B tests/test_judge_v2_score.py`、`python -B tests/test_judge_v2_judge_adapter.py` |
| 版本化赛程与 `lane()` 评分路径、补算非回归与缓存隔离、混版分榜、报告与只读历史合成集成测试（不读真实历史轮） | `python -B tests/test_judge_v2_integration.py` |
| 统一 V2 评分弹窗、复盘、本轮对比与历史档案桌面及 390px Chromium 测试（纯合成数据） | `python -B tests/test_judge_v2_web.py` |
| 开赛前环境预检接口、故障启动、脱敏、动态复核、空白 slug/档位、建目录与 `task.json` 原子失败保留旧轮回归 | `python -B tests/test_preflight.py` |
| 环境预检面板折叠/展开、键盘操作、提醒不阻断、重检恢复、选择变更联动、页检后失效拦截、空目录与 390px Chromium 测试 | `python -B tests/test_preflight_ui.py` |

模型与档位来自 Codex 配置的 `model_catalog_json`；服务运行时更新配置或目录后，点面板「重新检查」或在 `POST /start` 前复核即按新快照读取（轮询 `/state` 本身不做环境重检）。题库现有七题：默认 `led-chaser`（工程 `Chase`，2700 秒）、`led-indicator`（工程 `Indicator`，900 秒，3 件 3 网）、`timer-led`（工程 `Timer`，1500 秒，9 件 7 网）、`repair-led` 与 `open-led`（均为 3 件 3 网），以及困难 L4 的 `usb-c-sink`（工程 `UsbSink`，4500 秒，11 件 9 网）和 `relay-driver`（工程 `RelayDriver`，4500 秒，11 件 9 网）；各题时限、工程主名与裁判键集中定义在 `src/tasks.py`，裁判实现集中在 `tasks.JUDGES`。`POST /start` 支持旧数组（默认题）和 `{task_id, lanes}`；页面顶部「题库选题」弹窗可选择任意已注册题目，确认选题不启动比赛，点击开赛才提交 `{task_id, lanes, mode, rounds}`。历史战绩支持按模式、题目与难度筛选。详见 [使用说明](使用说明.md) 的题库与评分口径。
