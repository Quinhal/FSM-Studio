# 快捷实验入口审查与上线验收

日期：2026-12-11

## 交付内容

- 用户授权开放 `http://120.55.181.240:8080/fsm2026`，访问者无需填写口令即可进入共享实验工作台。
- 环境开关为 `DEMO_ENTRY_ENABLED`，默认关闭；生产本次显式开启。知道该链接的人可使用共享工作台的原有功能与操作权限。
- 入口先固定 `303` 到 `/api/auth/demo-entry`，收到 API 路径的原有 Cookie 后撤销旧会话、创建新会话，再固定 `303` 回 `/`。两个跳转不接受用户指定的目标地址，均返回 `no-store` 和 `Referrer-Policy: no-referrer`。
- 会话仍为服务端持久化的随机令牌，数据库只保存 HMAC；Cookie 保持 HttpOnly、SameSite=Lax、Path=/api。`Secure` 仍由 `COOKIE_SECURE` 控制。
- 快捷入口发放会话与原口令登录共用全站 50 次/60 秒限速。普通首页、原有登录/注销及所有业务接口继续使用现有会话逻辑。
- Nginx 精确代理 `/fsm2026`；Vite 开发代理和本地端到端代理同步支持该路径。

## 本地验证

为遵守当前工作区隔离要求，在 `E:\school\PythonProject\Test\.tmp\demo-entry-20261211-60d43317\checkout` 保存当前代码的测试副本；缓存重定向到工作区根 `.cache`。副本中的环境脚本只调整测试路径，Vite 使用 runner 配置加载器，应用和测试逻辑与工作目录一致。

- 后端完整回归：`309 passed, 1 skipped`，Windows 跳过 Linux 专属进程测试。
- 前端单元测试：6 文件、65 项通过；TypeScript 检查通过。
- 生产前端构建通过，保留已知上游 React compiler directive 提示。
- 完整浏览器验收：16 项通过，包含新增 HTTP/HTTPS 快捷登录、推演、Undo、刷新和注销；既有建模、修订、确认、异常恢复、历史版本和图导出用例均通过。
- `ruff check`、`ruff format --check` 及 `git diff --check` 通过。

本次实际执行的核心命令如下，执行前加载本任务 `env.ps1`：

```powershell
uv run --project E:\school\PythonProject\Test\fsm-agent --no-sync --offline pytest -q E:\school\PythonProject\Test\.tmp\demo-entry-20261211-60d43317\checkout\backend\tests -c E:\school\PythonProject\Test\.tmp\demo-entry-20261211-60d43317\checkout\pyproject.toml
npm --prefix E:\school\PythonProject\Test\.tmp\demo-entry-20261211-60d43317\checkout\frontend run typecheck
pwsh -NoProfile -File E:\school\PythonProject\Test\.tmp\demo-entry-20261211-60d43317\checkout\scripts\Test-E2E.ps1
```

浏览器最终报告目录：`.tmp/demo-entry-20261211-60d43317/checkout/.artifacts/e2e/20261211-074706-4b19b888`（相对工作区根）。HTTPS 使用隔离测试证书，只证明配置与 Secure Cookie 流程；公网仍为现有 HTTP 演示地址。

## 独立 Review

审查代理：`/root/demo_entry_review`，只读检查源码并用隔离 SQLite 做最小回归；未读取生产密钥，未修改源码，未运行 Docker。

- 原 P2：直接在 `/fsm2026` 发 Cookie 时，浏览器不会发送 Path=/api 的旧 Cookie，重复访问会遗留旧会话。
- 已改为两个固定跳转，并补充口令登录后复访、连续快捷登录及最终注销的旧令牌回归。
- 独立复审确认旧令牌均返回 401；开关关闭时两个入口均 404。保护依赖、Cookie、限速、代理及 Compose 配置未发现其他阻断问题。

## 服务器发布

- 基线发布 `20261204-01` 的 28 个后端应用文件与本地 HEAD 一致后，基于原 API/Web 镜像增加本次代码与 Nginx 配置层，发布 `20261211-01`。
- 本地没有运行 Docker；服务器未编译前端、未安装新的推理依赖。构建限制 512 MiB、1.5 CPU、无网络，镜像归档在 Linux 服务器通过 gzip 压缩。
- 运行上限保持 API 640 MiB/1.5 CPU、Web 128 MiB/0.5 CPU；单 Uvicorn worker，继续使用 `fsm_data` 卷。发布后两容器健康，实测 API 约 41 MiB、Web 约 3.7 MiB，宿主机可用内存约 1190 MiB。
- 通过原 `server-start.sh` 停写、备份、验证和切换；旧发布及备份保留。`/opt/fsm/current` 指向 `/opt/fsm/releases/20261211-01`。
- 发布前后原有 9 个模型、19 个版本、123 条轨迹及 1096 个轨迹节点逐行摘要一致；会话表按正常登录生命周期处理。公网验收另新增一条经典案例轨迹。
- 沿用原生产口令、会话密钥及 LLM 设置；本地忽略的 `.env.prod` 只同步镜像标签和演示开关，不加入 Git。
- 镜像归档 SHA-256：`3f651dbf5b26c694eaf29af4bd73163a20eb066d5658da7654d018c6dd57c7f7`。

## 公网验收

使用独立 Chrome 上下文直接访问公网服务，没有替换应用 API：

- 未登录访问 `/` 显示口令界面，`GET /api/auth/me` 返回 401。
- 访问 `/fsm2026` 经两个固定 303 跳转进入工作台，全程没有发送口令登录 POST；Cookie 属性符合当前 HTTP 配置。
- 交通灯案例单步推进、Undo、刷新恢复及状态图与后端轨迹一致。
- 再次访问快捷入口会撤销旧令牌；退出后新令牌也返回 401。普通口令登录仍正常。
- 390 px 手机页面无水平溢出；桌面/手机截图已查看，未发现入口改动引起的显示问题。
- 健康接口通过，浏览器页面错误为 0。

证据保存在工作区根 `.tmp/demo-entry-20261211-60d43317/`，包括 `public-acceptance.json`、桌面/手机截图、部署源文件摘要、发布前后数据摘要及服务器状态记录。报告不含登录令牌或生产密钥。

## Git 状态

按用户在实施期间的新指示，**暂不暂存、不提交 Git**，等待后续修改完成。保留用户原有的删除与未跟踪文档，不纳入本次修改处理。
