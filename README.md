# KiCad 模型竞技场

在同一页面并排查看两个 Codex 模型的 KiCad 原理图、PCB、工具调用和独立检查结果，内置 100 分制自动评分、`passed` 硬门槛判定、跨轮历史战绩（胜负/通过率/均分）以及 Token 用量与可配置单价的成本统计。

## 本机启动

双击项目根目录的 **Start.cmd**，或在此目录运行以下命令。

```powershell
python -B src/arena.py
```

打开 [本机竞技场](http://127.0.0.1:17851/)，可在顶部「换题」选择五灯流水板（默认，限时 45 分钟）、LED 指示板（15 分钟）、555 单灯指示板（25 分钟）、故障维修（15 分钟）或自主设计（20 分钟），确认选题不会启动比赛，再分别选择 A、B 的模型和思考强度。点击「同时开赛」或「再赛一轮」才会访问模型服务、消耗模型额度。默认单轮标准模式。选择 3 或 5 轮会连续启动相应轮数，每轮都有两个独立模型会话。每次比赛单独写到本项目的 `Runs/` 下，Git 忽略该目录；每轮交卷后自动生成 `results.json` 与 `自动评审.md`（人工撰写的 `赛后评审.md` 不会被覆盖）。重启后自动显示最近一次保存的结果（旧记录会自动补算评分）。点右上角单价设置图标或历史区「单价设置」配置每 1M Token 的输入/缓存/输出费率（存于本机 `pricing.json`，已被 Git 忽略），历史成本随即重算。「本轮文件」可在浏览器中查看报告或下载工程文件。比赛规则、评分细则、战绩口径和 Token 统计说明见 [使用说明](使用说明.md)。

同一端口只运行一个实例。修改 Python 后，先在空闲时点击「关闭服务」，再从此目录启动。修改页面后刷新浏览器即可。

## 选哪种模式

首次使用建议选标准模式和 1 轮。复现旧工具限制时选传统模式。增强模式增加自动布线、仿真和工程分析工具。选择「自主设计 · 宽压指示灯」会切到自主模式，允许自行选择限流位置、阻值和封装。按 Shift+H 可同时选择两个模型各自目录中的最高思考档。历史按模式分榜。

开赛前会在一次性副本上核对工具和工程。标准、增强和自主模式还实际执行删除、回滚和保存。任一侧预检失败就停止本次系列。可运行 `python -B tests/test_kicad_local.py` 验证本地环境，测试仅创建临时工程，不调用参赛模型。

## 运行环境

已验证的主程序环境为 Windows、Python 3.12。若 Python 环境缺少依赖，在项目根目录执行 `python -m pip install -r requirements.txt`。另需以下本机工具和配置。

- npm 安装的 Codex CLI，使用当前 Windows 用户的 `~/.codex/config.toml`、模型目录和已登录的本地模型代理。
- 在 Codex 中配置名为 `kicad-mcp-pro` 的 stdio 服务，其环境变量 `KICAD_MCP_KICAD_CLI` 指向 KiCad 11 的 `kicad-cli.exe`。
- 工程路径验证由 `%APPDATA%\uv\tools\kicad-mcp-pro\Scripts\python.exe` 运行，使用该环境中的 KiPy。

模型凭据和全局配置保持在用户目录。不要将它们复制到仓库。

## 目录结构

```text
├─ Start.cmd            # 一键启动入口（根目录双击）
├─ src/                 # 后端与裁判：arena.py（服务/赛程）、tasks.py（赛题与裁判注册表）、judge.py（五灯 V1）、judge_circuit.py（LED/555 两题评分）、verify.py（路径校验）
├─ web/                 # 前端页面：index.html、files.html
├─ task/                # 默认五灯板（task.json、brief.txt、Starter/）及 led-indicator/、timer-led/、repair-led/、open-led/
├─ tests/               # 离线测试：test_arena.py、test_judge.py、test_judge_v3.py、test_tasks.py、test_multi_task.py
├─ Runs/                # 比赛输出目录（本地生成，Git 忽略）
└─ pricing.json         # 本机 Token 单价配置（本地生成，Git 忽略）
```

## 后续开发

| 修改内容 | 入口 |
| --- | --- |
| 模型设置、题库选题、分题战绩筛选、进度与图纸预览 | `web/index.html` |
| 本轮文件页 | `web/files.html` |
| 模型目录、文件与工具白名单、定时、双路进程、Token 统计、历史战绩、单价配置与本地 HTTP 接口 | `src/arena.py` |
| 默认题名称与摘要（重启及新轮生效，进行/显示中轮次读快照） | `task/task.json` |
| 赛题注册、定义与三件套校验、公开元数据、唯一裁判注册表 `JUDGES` | `src/tasks.py` |
| 分模式工具配置、独立工程预检、LED 双工况仿真 | `src/arena_tools.py`、`src/preflight.py`、`src/led_spice.py` |
| 参赛提示和初始工程 | `task/brief.txt`、`task/Starter/` |
| 引脚网络、器件规则、预览导出、ERC/DRC 和 100 分制自动评分 | `src/judge.py` |
| 后台 KiCad 版本与工程路径校验 | `src/verify.py` |
| 离线网表判定与自动评分回归测试 | `python -B tests/test_judge.py` |
| 预览坐标映射 sidecar、背景色裁切与真实 KiCad 十字标校准（≤3px，无 CLI 自动跳过实机项） | `python -B tests/test_preview_view.py` |
| 深色工程台布局、板框聚焦、图上 DRC/ERC 准星与聚合定位、弹窗交互 Chromium 测试（不调用模型） | `python -B tests/test_ui_visual.py` |
| 本机参赛参数、文件、单价、Token 与历史战绩接口测试（不调用模型） | `python -B tests/test_arena.py` |
| 赛题注册校验与 `/tasks`、`/brief`、`/state.task` 接口测试（不调用模型） | `python -B tests/test_tasks.py` |
| 多题开赛、赛程/裁判参数化、白名单、历史分组与重启恢复测试（模拟进程，不调用模型） | `python -B tests/test_multi_task.py` |
| 题库选题弹窗、分题战绩筛选、手机/键盘/XSS/断网保护 Chromium 离线测试（不调用模型） | `python -B tests/test_web_v3.py` |
| 新题正反网表、极性/无极性互换、满分/空板/扣分与陈旧证据防护测试 | `python -B tests/test_judge_v3.py` |

模型与档位来自 Codex 配置的 `model_catalog_json`，更新目录后重启竞技场并刷新页面。题库现有五题：默认 `led-chaser`（工程 `Chase`，2700 秒）、`led-indicator`（工程 `Indicator`，900 秒，3 件 3 网）、`timer-led`（工程 `Timer`，1500 秒，9 件 7 网）、`repair-led` 和 `open-led`（均为 3 件 3 网）；各题时限、工程主名与裁判键集中定义在 `src/tasks.py`，裁判实现集中在 `tasks.JUDGES`。`POST /start` 支持旧数组（默认题）和 `{task_id, lanes}`；页面顶部「题库选题」弹窗可选择任意已注册题目，确认选题不启动比赛，点击开赛才提交 `{task_id, lanes, mode, rounds}`。历史战绩支持按模式、题目与难度筛选。详见 [使用说明](使用说明.md) 的题库与评分口径。
