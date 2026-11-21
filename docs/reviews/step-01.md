# 第 1 步：工程骨架与开发环境

日期：2026-11-21。

## 交付范围

- 独立 `fsm-agent` 仓库；完整计划、原始业务来源和开发约定已先形成 step-00 文档提交。
- Python 3.12、项目 `.venv`、`pyproject.toml` / `uv.lock`；FastAPI 应用工厂与 `/api/health` 活性接口。
- Node.js 24 / npm 12、React / TypeScript / Vite、精确版本及 `package-lock.json`；基础健康检查页面、失败重试、5 秒超时和请求取消。
- React Flow / Dagre 依赖已锁定，当前不实现 FSM 数据模型或业务交互。
- PowerShell 环境脚本和统一检查脚本；本地 npm 子脚本也显式使用 `pwsh`。临时文件、缓存和产物均在工作区中，真实环境与产物由 `.gitignore` 排除。

## 已执行验证

| 验证 | 实际结果 |
| --- | --- |
| `uv sync --locked --group dev` | 成功，锁定环境可同步 |
| `uv run --locked ruff check backend` | 通过 |
| `uv run --locked ruff format --check backend` | 4 个文件通过 |
| `uv run --locked pytest -q` | 2 项通过；健康契约及未知业务接口 404 |
| `npm --prefix frontend ci --offline --no-audit --no-fund` | 缓存中干净安装成功，120 packages |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run test -- --run` | 6 项通过：加载/成功、失败重试、HTTP 错误、无效服务响应、非 JSON、超时 |
| `npm --prefix frontend run build` | 通过；产物在 `.artifacts/frontend`，JS gzip 69.94 kB |
| `pwsh -File ./scripts/Check.ps1` | 整体退出码 0，重新执行上述同步、Python 检查、测试、类型检查与构建 |
| 实际启动 Uvicorn 与 Vite | API health、Vite 代理 health、前端 `/` 及 `/src/App.tsx` 均为 HTTP 200；两个 health 响应相同 |
| Git 忽略规则 | `.env`、`.env.prod`、`.venv`、`node_modules`、产物、缓存及数据库均被忽略 |
| 文档一致性 | 原始 `work.md` 哈希一致；计划维护源与上级交付副本保持同步 |

## 实施中发现及处理

- 当前进程的不可用代理及 npm 强制离线配置影响首次下载。仅在安装进程调整环境后从 PyPI/npm 获取依赖，未修改全局配置；下载和安装结果由锁文件记录。
- 当前 Starlette TestClient 要求 `httpx2`；已补齐开发依赖，保留警告作为错误的测试配置并复测通过。
- Ruff 显式声明 `backend` 为项目内导入；环境脚本提前创建 pytest 缓存目录，避免受限环境中首次建目录的 chmod 失败。
- Vitest 使用单线程 worker，避免当前环境 fork 进程的限制。
- 曾在开发服务器运行时并发执行 npm 干净安装，出现 Windows 文件占用；停止服务后重新完成干净安装、测试、构建和实时 HTTP 验收。

## 独立 Review

由 `step1_independent_review` 独立检查工程、配置、计划与审查证据。计划中的发布覆盖旧配置及 Bash 检查问题已修复，见 step-00 记录。工程最终复核通过，无遗留阻断项；审查者独立重跑完整检查脚本，退出码 0，且确认 npm 清单与锁文件一致。浏览器视觉检查的环境限制保留如下。

## 首次交付时的验证边界（历史记录）

- 浏览器可视化工具访问 `http://127.0.0.1:5173` 时自动审批超时，未获得打开页面的授权。因此未完成截图、真实浏览器点击及移动尺寸视觉检查，也未通过其他 UI 路径绕过限制；本步已执行组件测试与真实 HTTP 代理验证。
- 本阶段没有模型业务、真实 LLM、数据库迁移、Docker 或服务器部署验收。这些工作按后续阶段交付。
- 首次交付前已停止当时启动的验收服务；本轮专项验收的服务状态见下文，重新启动命令见 README。

## 用户要求后的专项验收（2026-11-21）

验收对象：实现提交 `7af5679`。本轮未修改应用代码、重装依赖或进入第 2 步。

### 自动检查与独立复验

独立代理 `step1_acceptance_review` 再次执行 `pwsh -NoProfile -File ./scripts/Check.ps1`，退出码 0：锁定依赖同步、Ruff 检查和 4 个文件格式检查、后端 2 项测试、TypeScript 检查、前端 6 项测试、生产构建全部通过。核对运行环境为 PowerShell 7.6.9、Python 3.12.10、Node.js 24.21.0、npm 12.0.2；清单与锁文件一致，README 与开发代理配置一致。

### 实际启动及故障恢复

| 场景 | 观察结果 | 结论 |
| --- | --- | --- |
| 后端直接请求 `/api/health` | HTTP 200，`status=ok`、`service=fsm-api` | 通过 |
| Vite 代理 `/api/health` | HTTP 200，内容与后端相同 | 通过 |
| 前端 `/` 与 `/src/App.tsx` | 分别返回 HTTP 200 HTML 与 JavaScript | 通过 |
| 代理请求尚未实现的 `/api/fsm/models` | HTTP 404 | 通过，无虚假业务成功响应 |
| 停止本次启动的后端，保留 Vite | 代理健康请求为 HTTP 502；前端 HTML 仍为 HTTP 200 | 通过 |
| 重新启动后端，再请求代理健康接口 | 恢复 HTTP 200，健康字段正确 | 通过 |

以上为真实 HTTP 行为；页面加载、失败提示、按钮重试及超时通过组件测试验证，不等同于真实浏览器点击验收。

### 专项验收时的浏览器限制（后续已解除）

本轮使用浏览器工具访问 `http://127.0.0.1:5173`，并按工具允许的次数重试一次；两次均为自动审批超时，未获得页面访问授权，工具未判定该操作不安全。未采用其他 UI 路径绕过限制，未取得截图或真实点击证据。因此结论为：**自动检查、HTTP 联通和故障恢复验收通过；浏览器视觉与真实交互验收待完成**。

本轮验收结束保留本机 Vite `http://127.0.0.1:5173` 与 API `http://127.0.0.1:8000` 服务，供用户打开页面复核。手动验收：页面显示“API 已连接”；点击“重新检查”后重新显示已连接；键盘 Tab 可定位按钮且焦点清晰；窄窗口下无水平溢出。服务仅绑定回环地址，本轮不扩大网络监听范围。

专项记录经 `step1_acceptance_review` 独立复核通过；已澄清首次交付与本轮服务状态，无遗留文档阻断项。

## 浏览器补充验收完成（2026-11-21）

用户提供了桌面页面截图，显示页面正常排版且“API 已连接”。随后通过 `cua.getTab` 成功读取用户已打开的 `http://127.0.0.1:5173/`，未绕过先前审批限制。本次实际浏览器验收补齐此前待办：

| 场景 | 真实浏览器观察 | 结论 |
| --- | --- | --- |
| 桌面基础页面 | 标题、说明、服务卡片、页脚完整可读，显示“API 已连接” | 通过 |
| 点击“重新检查” | 请求后返回“API 已连接”，按钮可再次使用 | 通过 |
| 键盘导航与触发 | Tab/Shift+Tab 回到按钮；`:focus-visible=true`、3px solid 焦点框；Enter 后再次已连接 | 通过 |
| 375×812 视口 | 页面实测 `innerWidth=375`、文档 `scrollWidth=375`；按钮宽 102px、高约 48.39px，卡片与文字无水平溢出 | 通过 |
| 后端断开 | 停止本任务启动的后端，点击按钮，页面显示“API 连接失败”“服务返回 HTTP 502”和“重试连接” | 通过 |
| 服务恢复后点击重试 | 后端重启后点击“重试连接”，页面恢复“API 已连接”和“重新检查” | 通过 |

临时视口已恢复用户原来的尺寸，前后端服务保持本机运行。截图保存在忽略的工作区产物目录：

- `.artifacts/acceptance/step-01-desktop.jpg`：API 连接状态记录；画布较宽但内容仍为窄屏排列，不作为桌面布局验收依据。桌面布局依据为用户提供的桌面截图。
- `.artifacts/acceptance/step-01-mobile.jpg`：375 像素布局。
- `.artifacts/acceptance/step-01-error.jpg`：真实断线错误。
- `.artifacts/acceptance/step-01-recovered.jpg`：重试恢复页面（375 像素视口）。

独立代理 `step1_browser_evidence_review` 已复核验收记录、截图说明及计划一致性。两处截图标注已按实际画面修正，复核通过，无遗留文档阻断项；`git diff --check` 通过，项目内外两份计划 SHA-256 一致。本次仅修改文档，无需重复运行已通过的应用测试。

**最终结论：第 1 步工程骨架验收通过。** 此结论限定于当前基础页面、健康接口及开发环境；后续 FSM、LLM、Docker 和部署阶段仍未执行。此次只更新验收文档和计划状态，应用代码保持原实现提交 `7af5679`。
