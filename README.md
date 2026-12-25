# KiCad 模型竞技场

在同一页面并排查看两个 Codex 模型的 KiCad 原理图、PCB、工具调用和独立检查结果，内置 100 分制自动评分、`passed` 硬门槛判定、跨轮历史战绩（胜负/通过率/均分）以及 Token 用量与可配置单价的成本统计。

## 本机启动

双击项目根目录的 **Start.cmd**，或在此目录运行以下命令。

```powershell
python -B src/arena.py
```

打开 [本机竞技场](http://127.0.0.1:17851/)，分别选择 A、B 的模型和思考强度。点击「同时开赛」或「再赛一轮」才会访问模型服务、消耗模型额度。每次比赛单独写到本项目的 `Runs/` 下，Git 忽略该目录；每轮交卷后自动生成 `results.json` 与 `自动评审.md`（人工撰写的 `赛后评审.md` 不会被覆盖）。重启后自动显示最近一次保存的结果（旧记录会自动补算评分）。点页面「Token 单价设置」配置每 1M Token 的输入/缓存/输出费率（存于本机 `pricing.json`，已被 Git 忽略），历史成本随即重算。「本轮文件」可在浏览器中查看报告或下载工程文件。比赛规则、评分细则、战绩口径和 Token 统计说明见 [使用说明](使用说明.md)。

同一端口只运行一个实例。修改 Python 后，先在空闲时点击「关闭服务」，再从此目录启动。修改页面后刷新浏览器即可。

## 运行环境

已验证的主程序环境为 Windows、Python 3.12。若 Python 环境缺少依赖，在项目根目录执行 `python -m pip install -r requirements.txt`。另需以下本机工具和配置。

- npm 安装的 Codex CLI，使用当前 Windows 用户的 `~/.codex/config.toml`、模型目录和已登录的本地模型代理。
- 在 Codex 中配置名为 `kicad-mcp-pro` 的 stdio 服务，其环境变量 `KICAD_MCP_KICAD_CLI` 指向 KiCad 11 的 `kicad-cli.exe`。
- 工程路径验证由 `%APPDATA%\uv\tools\kicad-mcp-pro\Scripts\python.exe` 运行，使用该环境中的 KiPy。

模型凭据和全局配置保持在用户目录。不要将它们复制到仓库。

## 目录结构

```text
├─ Start.cmd            # 一键启动入口（根目录双击）
├─ src/                 # 后端与裁判：arena.py（服务/赛程）、judge.py（评分）、verify.py（路径校验）
├─ web/                 # 前端页面：index.html、files.html
├─ task/                # 赛题显示信息 task.json、题面 brief.txt、初始工程 Starter/
├─ tests/               # 离线测试：test_arena.py、test_judge.py
├─ Runs/                # 比赛输出目录（本地生成，Git 忽略）
└─ pricing.json         # 本机 Token 单价配置（本地生成，Git 忽略）
```

## 后续开发

| 修改内容 | 入口 |
| --- | --- |
| 模型设置、进度和图纸预览 | `web/index.html` |
| 本轮文件页 | `web/files.html` |
| 模型目录、文件与工具白名单、定时、双路进程、Token 统计、历史战绩、单价配置与本地 HTTP 接口 | `src/arena.py` |
| 赛题名称与摘要（重启服务后生效） | `task/task.json` |
| 参赛提示和初始工程 | `task/brief.txt`、`task/Starter/` |
| 引脚网络、器件规则、预览导出、ERC/DRC 和 100 分制自动评分 | `src/judge.py` |
| 后台 KiCad 版本与工程路径校验 | `src/verify.py` |
| 离线网表判定与自动评分回归测试 | `python -B tests/test_judge.py` |
| 本机参赛参数、文件、单价、Token 与历史战绩接口测试（不调用模型） | `python -B tests/test_arena.py` |

模型与档位来自 Codex 配置的 `model_catalog_json`，更新目录后重启竞技场并刷新页面。修改赛题时同步更新器件及网络判定、初始工程、测试数据和页面计数。原理图及 PCB 文件主名当前为 `Chase`。修改时限时一并更新 `LIMIT` 和赛题说明。
