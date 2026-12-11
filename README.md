# FSM Studio · 有限状态机实验室

**把一句业务规则变成状态图，确认后亲手验证每一步变化。**

FSM Studio 是一个“AI + 需求建模与验证”的在线交互作品。输入自然语言或简短伪代码，AI 会整理出状态、事件和转移关系，并指出没有写清楚的条件；你确认规则后，可以点击事件逐步推演、撤销操作，再让 AI 解释实际发生的轨迹。

> AI 负责理解与解释，程序负责确定执行，人来做最终确认。

- **适用对象**：软件开发者、产品经理、业务规则设计者，以及希望理解状态机的人。
- **使用场景**：需求评审、业务流程梳理、上线前的原型验证。
- **作品形式**：React 前端 + FastAPI 后端的网页应用，支持 Docker 容器部署。
- **在线演示**：[打开 FSM Studio](http://120.55.181.240:8080/)。演示口令由维护者提供，README 不公开真实口令或模型密钥。

## 目录

- [它能解决什么问题](#它能解决什么问题)
- [核心功能](#核心功能)
- [使用流程](#使用流程)
- [技术原理与项目结构](#技术原理与项目结构)
- [本地运行](#本地运行)
- [测试与验证](#测试与验证)
- [Docker 与 2C2G 服务器部署](#docker-与-2c2g-服务器部署)
- [能力边界与常见问题](#能力边界与常见问题)
- [进一步阅读](#进一步阅读)

## 它能解决什么问题

业务规则中的“之后”“失败三次”“审核通过后”等描述，常常省略初始状态、异常操作或恢复条件。直接进入编码阶段，容易把不同人的理解写进程序。

FSM（有限状态机）把这些规则拆成三个问题：

| 概念 | 通俗理解 | 交通灯示例 |
| --- | --- | --- |
| 状态 | 现在是什么情况？ | 红灯、绿灯、黄灯 |
| 事件 | 发生了什么事情？ | 计时结束 |
| 转移 | 发生这件事后，会变成什么？ | 红灯 → 绿灯 |

例如，“交通灯依次切换”还没有说明从哪盏灯开始。FSM Studio 会把这个问题呈现出来，让人确认，再按照确认后的规则运行。

~~~mermaid
flowchart LR
    A[输入业务规则] --> B[AI 建模与静态检查]
    B --> C[人工核对与修订]
    C --> D[确认规则版本]
    D --> E[点击事件逐步推演]
    E --> F[按需生成轨迹复盘]
~~~

## 核心功能

| 功能 | 可以做什么 |
| --- | --- |
| AI 建模 | 将自然语言、简短控制代码或伪代码整理为状态机，标出歧义与默认假设 |
| 静态校验 | 检查状态引用、初始状态及转移冲突；无效输出最多进行一次自动修复 |
| 人工修订与确认 | 回答歧义或补充意见，生成新版本；明确确认后才允许推演 |
| 状态图与文字规则 | 自动排版、缩放、拖动、键盘调整节点；同步查看状态、事件和转移表 |
| 单步推演与 Undo | 点击事件前进，撤销上一步；未定义事件会被记录为拦截，状态保持不变 |
| 历史版本恢复 | 查看旧规则，将其恢复成一个新的待确认版本，保留已有版本与轨迹 |
| AI 轨迹复盘 | 根据后端保存的实际有效轨迹解释结果和未覆盖的边界，使用带加载状态的 JSON 响应 |
| 模型管理与持久化 | 保存模型、版本和轨迹；刷新可恢复选择，自建案例支持确认删除，经典案例受保护 |
| 图文件导出 | 导出 React Flow JSON、可编辑 SVG、PNG；成功下载后有 60 秒冷却提示 |

首次初始化数据库会预置 **登录锁定、智能门禁、交通信号灯**三个经典案例。即使不接入大模型，也能确认这些案例并进行推演。

仓库还提供[电商订单售后](docs/examples/order-after-sales.md)和[SGBlog 五个复杂业务流程](docs/examples/sgblog/README.md)的规则与验收说明。它们是扩展案例资料；新建本地数据库不会自动复制演示服务器的业务数据。

## 使用流程

### 先用交通灯体验

1. 登录工作台，在模型库选择“交通信号灯”。
2. 阅读状态图和文字规则，核对“从哪盏灯开始”等默认假设。
3. 若该版本尚未确认，勾选核对规则；有未解决歧义时，还需明确接受当前默认假设，再点击确认按钮。
4. 点击“开始推演”。已有轨迹时，也可以使用“新建推演”从初始状态重新开始。
5. 点击“计时结束”，观察红灯 → 绿灯 → 黄灯 → 红灯；点击 Undo 回到上一步。
6. 展开“测试其他事件”，输入一个未定义事件，观察拦截记录及保持不变的状态。
7. 接入模型服务后，点击“生成复盘”，阅读本次实际轨迹的解释。

这里的“计时结束”是手动触发的事件，当前没有自动倒计时或自动换灯。

### 再建立自己的规则

例如输入：

~~~text
订单从待支付开始。支付成功后等待发货，未支付时可以取消。
已支付但未发货时可以申请退款；退款成功后订单结束。
发货后进入待收货，用户确认收货后完成。
~~~

点击“生成状态机”后，先检查 AI 是否正确理解了退款、取消等边界。可以分次提交修订；每次修订都会形成新的待确认版本，确认后再开始推演。

**Undo 与历史版本恢复的区别**：Undo 撤销当前推演中的一个事件；“历史版本 → 恢复为新版本”则恢复模型规则，之后仍需人工确认。旧轨迹始终绑定原来的模型版本。

删除自建案例会同时删除其版本和推演轨迹，操作前会显示确认框。经典案例不能删除。

## 技术原理与项目结构

### AI、程序和人的分工

| 模块 | 职责 |
| --- | --- |
| Agent 1 | 提取状态与转移，识别输入中的歧义 |
| Agent 2 | 根据人工反馈修订规则，尽量保留未变化节点的 ID |
| Agent 3 | 根据模型快照和后端真实轨迹生成复盘 |
| 后端确定性引擎 | 使用确认后的规则计算下一状态，保存事件、拦截、Undo 和有效路径 |
| 用户 | 判断规则是否符合业务，接受或修正默认假设，做最终确认 |

模型和轨迹保存在 SQLite 中。前端发送事件 ID 和轨迹版本，由后端校验并计算结果；并发冲突时重新读取真实轨迹，避免重复推进。

三个 Agent 是按需调用的职责分工，模型由远程服务提供，服务器不加载大模型权重。建模、修订和复盘会请求模型服务；单步推演、Undo 与读取轨迹直接使用后端规则。

### 技术栈

- 前端：React、TypeScript、Vite。
- 状态图：React Flow、`@dagrejs/dagre` 自动布局。
- 后端：FastAPI、Pydantic、HTTPX、SQLite。
- 模型接入：OpenAI 兼容 HTTP 接口，另有 Responses API 和可选 Codex CLI 传输。
- 验证：pytest、Ruff、Vitest、Playwright。
- 部署：Nginx + FastAPI 两个容器，Docker Compose 管理，Bash 脚本负责发布与运维。

~~~text
FSM-Studio/
├─ backend/
│  ├─ app/api/             会话、模型、推演与复盘接口
│  ├─ app/domain/          FSM 静态校验
│  ├─ app/db/              SQLite、模型版本与推演引擎
│  ├─ app/prompts/         三个 Agent 的实际提示词
│  └─ tests/               后端与部署工具测试
├─ frontend/src/           工作台、规则确认、状态图和交互推演
├─ frontend/tests/         浏览器验收
├─ scripts/                本地环境、检查与发布材料准备
├─ deploy/                 Nginx 配置、Linux 发布/备份/回滚脚本
├─ docs/examples/          扩展业务案例
├─ docs/reviews/           各阶段审查和验收记录
├─ Dockerfile.remote       低内存服务器离线封装入口
├─ Dockerfile              多阶段构建及备用构建入口
├─ docker-compose.yml      容器资源与持久化配置
├─ .env.example            配置模板，不含真实密钥
├─ pyproject.toml
└─ uv.lock                 Python 依赖锁文件
~~~

## 本地运行

以下是 **Windows + PowerShell 7** 的开发流程。本地运行和测试均不需要 Docker。

### 1. 准备环境并安装依赖

需要 Git、PowerShell 7、uv、Python 3.12、Node.js 24 和 npm 12。Python 和 Node 依赖分别由 `uv.lock`、`frontend/package-lock.json` 锁定。

下载或克隆仓库后，在项目根目录打开 PowerShell：

~~~powershell
git clone https://github.com/Quinhal/FSM-Studio.git
Set-Location ./FSM-Studio
. ./scripts/Enter-Dev.ps1
uv sync --locked --group dev
npm --prefix frontend ci
~~~

如果已经取得项目文件，跳过前两行。环境脚本只调整当前终端的 UTF-8、项目虚拟环境及工作区缓存/临时路径，不修改全局配置；每个新终端都应重新加载。

### 2. 创建本地配置

仅首次创建 `.env`，已有文件会保留：

~~~powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
[Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
~~~

最后一条命令生成随机会话密钥。编辑 `.env`，至少填写下面的两个占位值：

~~~dotenv
SHARED_PASSWORD=REPLACE_WITH_YOUR_LOGIN_PASSWORD
SESSION_SECRET=REPLACE_WITH_RANDOM_SECRET_AT_LEAST_32_CHARACTERS
COOKIE_SECURE=false
DEMO_ENTRY_ENABLED=false
~~~

这些是占位符，必须替换。共享口令支持 7–256 字符，会话密钥至少 32 字符。初次体验可以先不填写 LLM 配置。

### 3. 启动后端

~~~powershell
. ./scripts/Enter-Dev.ps1
uv run --locked uvicorn backend.app.main:app --env-file .env --host 127.0.0.1 --port 8000 --reload --reload-dir backend
~~~

启动时会创建本地 SQLite 数据库及三个经典案例。不要将本地数据文件提交到 Git。

### 4. 启动前端

另开一个 PowerShell 终端，在同一项目根目录执行：

~~~powershell
. ./scripts/Enter-Dev.ps1
npm --prefix frontend run dev
~~~

- 页面：[http://127.0.0.1:5173](http://127.0.0.1:5173)
- API 文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 前端通过同源 `/api` 请求，由 Vite 转发到后端。

健康检查：

~~~powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:5173/api/health
~~~

两次都应返回 `{"status":"ok","service":"fsm-api"}`。这只表示 API 可以响应，模型服务是否可用需通过实际建模请求验证。

### 5. 接入大模型

在 `.env` 中填写服务商提供的地址、密钥和模型 ID，然后重启后端。下面的域名和大写值均为占位内容：

~~~dotenv
LLM_BASE_URL=https://api.example.com/v1
LLM_API_KEY=REPLACE_WITH_PROVIDER_API_KEY
LLM_MODEL=REPLACE_WITH_PROVIDER_MODEL_ID
LLM_API_STYLE=chat_completions
~~~

| 变量 | 用途 |
| --- | --- |
| `LLM_BASE_URL` | 服务商的兼容 API 基础地址，通常包含 `/v1` |
| `LLM_API_KEY` | 仅后端使用的服务商密钥 |
| `LLM_MODEL` | 服务商实际支持的模型 ID |
| `LLM_API_STYLE` | `chat_completions`、`responses` 或 `codex_cli` |

默认调用 `/chat/completions`；仅接受 Responses API 的服务商应使用 `responses`。不同服务商的模型、协议及权限需匹配。建模与修订校验失败时最多自愈一次，复盘按用户操作触发，以普通异步 JSON 返回。

`codex_cli` 是可选传输模式，要求可用的 Codex 可执行文件及兼容服务配置。该模式限制为一个推理进程，禁用工具调用，并设置队列与总超时；HTTP 模式更适合先完成本地接入。提示词实际使用版本在 [backend/app/prompts](backend/app/prompts)。

### 会话与配置约定

- `.env` 用于本地，`.env.prod` 用于部署；真实值只保存在各自环境文件中。
- HTTP 调试设置 `COOKIE_SECURE=false`；HTTPS 设置 `true`，并填写准确的 `ALLOWED_ORIGINS`。
- 采用共享口令与服务端会话，默认有效期 12 小时；登录成功和失败都计入全站每分钟 50 次限速。
- 所有已登录访问者共享模型库与轨迹，当前没有独立用户账号或权限分组。
- `DEMO_ENTRY_ENABLED` 默认关闭；开启后提供无需手动填写口令的演示入口，并沿用普通会话、限速与注销机制。仅在准备开放共享工作台时启用。
- GitHub 入口地址暂留空，显示“待上传”。上传后可在 [frontend/src/config/project.ts](frontend/src/config/project.ts) 填入公开仓库或 README 地址，重新构建前端后启用。

## 测试与验证

完整检查会执行依赖同步、后端校验与测试、前端类型检查、单元测试和生产构建：

~~~powershell
pwsh -NoProfile -File ./scripts/Check.ps1
~~~

也可分别执行：

~~~powershell
. ./scripts/Enter-Dev.ps1
uv run --locked pytest -q
uv run --locked ruff check backend
uv run --locked ruff format --check backend
npm --prefix frontend run typecheck
npm --prefix frontend run test -- --run
npm --prefix frontend run build
~~~

浏览器端到端验收：

~~~powershell
. ./scripts/Enter-Dev.ps1
npm --prefix frontend run test:e2e:install
npm --prefix frontend run test:e2e
~~~

可复用已安装的 Chrome 或 Edge：

~~~powershell
$env:FSM_E2E_BROWSER_CHANNEL = 'chrome' # Edge 使用 msedge
npm --prefix frontend run test:e2e
~~~

E2E 使用隔离数据库和可控测试模型服务，不需要真实模型密钥，也不连接开发数据库。默认测试端口为 18765–18769，报告、截图和临时证书保存在项目的忽略目录下；用例验证建模、修订、确认、推演/Undo、版本恢复、异常恢复及 HTTP/HTTPS 会话。

模拟服务测试验证应用协同，真实服务商兼容性需要另外联调。已完成的真实三 Agent、公网和容器验收可查阅 [审查记录](docs/reviews)。

## Docker 与 2C2G 服务器部署

### 部署方案

采用 **Web（Nginx）+ API（FastAPI）两个容器**：

| 项目 | 设计 |
| --- | --- |
| 本地准备 | 原生 Node 构建前端，下载锁定的 Linux 二进制依赖，本地不运行 Docker |
| 服务器封装 | 使用 `Dockerfile.remote`，串行构建；不在 2G 服务器编译前端 |
| 构建限制 | 512 MiB、1.5 CPU、无网络安装依赖 |
| API 容器 | 640 MiB、1.5 CPU，单 Uvicorn worker |
| Web 容器 | 128 MiB、0.5 CPU；默认对外 8080，API 只在容器网络内访问 |
| 持久化 | SQLite 放在命名卷 `fsm_data:/data` |
| 日志与临时目录 | 有界日志轮转、只读根文件系统、每容器 16 MiB 临时目录 |
| 发布 | 唯一版本标签、数据库备份、健康校验、失败恢复和版本回滚 |

运行容器的内存上限合计 768 MiB，为宿主机和 Docker 留出空间。目标服务器还需有足够磁盘保存镜像、发布归档和备份，部署前用 `free -m` 和 `df -h` 检查实际资源。

以下路径面向 **Linux x86_64**，已验收环境为 Alibaba Cloud Linux、Docker 24.x 和 Compose v2；示例使用 legacy builder 的内存/CPU 参数，其他 Docker 版本需核对构建器支持。已有的 `deploy/install-docker.sh` 针对 Alibaba Cloud Linux；其他发行版先完成 Docker Engine、Compose v2 以及 Bash/coreutils/flock 的安装，再准备 `/opt/fsm/{builds,releases,backups}` 目录。Linux 运维脚本统一为 LF 换行的 Bash，不要求安装 PowerShell。

### 1. 本地准备发布材料

在已安装开发依赖的项目根目录执行：

~~~powershell
. ./scripts/Enter-Dev.ps1
pwsh -NoProfile -File ./scripts/Prepare-RemoteRelease.ps1
uv run --locked python ./scripts/Pack-RemoteContext.py
~~~

得到 `.artifacts/release-inputs/` 和 `.artifacts/remote-context.tar.gz`。材料包含构建后的前端、锁定哈希的 Linux wheel、Codex 二进制及部署所需源码，不包含真实 `.env.prod`。

准备脚本会拒绝覆盖旧输入；每次发布使用独立的干净工作副本及新标签。所有配置先完成占位值替换。

仅首次从 `.env.example` 创建 `.env.prod`，然后填写真实的口令、随机会话密钥和模型配置。公网 HTTP 的部署配置示意：

~~~dotenv
APP_IMAGE_API=fsm-api:release-001
APP_IMAGE_WEB=fsm-web:release-001
HTTP_BIND_ADDRESS=0.0.0.0
HTTP_PORT=8080
COOKIE_SECURE=false
DEMO_ENTRY_ENABLED=false
ALLOWED_ORIGINS=http://YOUR_SERVER_IP:8080
~~~

这只是需要调整的部分，仍需保留并填写 `SHARED_PASSWORD`、`SESSION_SECRET` 等模板字段。两个镜像标签必须与本次发布标签完全一致；`release-001`、服务器地址和所有密钥占位值都应替换成自己的值。

### 2. 上传到服务器

本地 PowerShell 示例：

~~~powershell
$Server = 'root@YOUR_SERVER_IP'
$Tag = 'release-001'
ssh $Server "install -d -m 0700 /opt/fsm/builds/$Tag"
(Get-FileHash -LiteralPath ./.artifacts/remote-context.tar.gz -Algorithm SHA256).Hash
scp ./.artifacts/remote-context.tar.gz ($Server + ":/opt/fsm/builds/$Tag/context.tar.gz")
scp ./.env.prod ($Server + ":/opt/fsm/builds/$Tag/.env.prod")
ssh $Server "chmod 600 /opt/fsm/builds/$Tag/.env.prod"
ssh $Server
~~~

首次 SSH 连接应核对服务器主机指纹。记录本地输出的 SHA-256，下一步与服务器结果比对。源码材料与生产环境文件分别传输，环境文件不进入镜像。

### 3. 在服务器封装镜像

以下在服务器 **Bash** 中执行，`TAG` 与上面的 `$Tag` 相同：

~~~bash
set -euo pipefail
TAG=release-001
cd "/opt/fsm/builds/$TAG"
sha256sum context.tar.gz
# 与本地摘要一致后再解包
tar -xzf context.tar.gz

# 未安装 Docker 时，使用 Alibaba Cloud Linux 专用安装脚本
# 其他发行版应按前面的环境要求预先安装 Docker
if ! command -v docker >/dev/null 2>&1; then
    bash deploy/install-docker.sh
fi
docker compose version
docker info >/dev/null

# 不论 Docker 是新装还是预装，都准备完整的发布目录
install -d -m 0750 /opt/fsm /opt/fsm/builds /opt/fsm/releases
install -d -m 0700 /opt/fsm/backups

free -m
df -h /opt/fsm

# 先取得基础镜像，构建时使用其确定的内容摘要
docker pull python:3.12-slim-bookworm
docker pull nginx:stable-alpine
PYTHON_IMAGE=$(docker image inspect python:3.12-slim-bookworm --format '{{index .RepoDigests 0}}')
NGINX_IMAGE=$(docker image inspect nginx:stable-alpine --format '{{index .RepoDigests 0}}')

# 使用新标签；已存在的发布镜像不应被覆盖
if docker image inspect "fsm-api:$TAG" >/dev/null 2>&1 ||
   docker image inspect "fsm-web:$TAG" >/dev/null 2>&1; then
    echo '请更换一个未使用的发布标签'
    exit 1
fi

export DOCKER_BUILDKIT=0
args=(--memory=512m --memory-swap=512m --cpu-quota=150000 --cpu-period=100000
      --network=none -f Dockerfile.remote
      --build-arg "PYTHON_IMAGE=$PYTHON_IMAGE"
      --build-arg "NGINX_IMAGE=$NGINX_IMAGE")
docker build "${args[@]}" --target api-offline -t "fsm-api:$TAG" .
docker build "${args[@]}" --target web-prebuilt -t "fsm-web:$TAG" .
~~~

前端已经在本地完成构建，服务器只做二进制依赖安装和文件封装。如果服务器无法直接下载基础镜像，可使用 [Resolve-BaseImages.py](scripts/Resolve-BaseImages.py) 和 [Fetch-BaseImages.py](scripts/Fetch-BaseImages.py) 准备经过摘要校验的官方镜像归档，再仅在服务器导入。

### 4. 压缩归档并启动发布

继续在同一服务器 Bash 中执行：

~~~bash
archive="/opt/fsm/builds/$TAG/fsm-$TAG.tar.gz"
docker save "fsm-api:$TAG" "fsm-web:$TAG" | gzip -1 > "$archive"
SHA=$(sha256sum "$archive")
SHA=${SHA%% *}

release="/opt/fsm/releases/$TAG"
mkdir -m 0700 "$release"
install -d -m 0750 "$release/deploy"
install -m 0600 .env.prod "$release/.env.prod"
install -m 0644 docker-compose.yml "$release/docker-compose.yml"
for file in common.sh sqlite_admin.py smoke.py server-start.sh verify.sh backup.sh rollback.sh; do
    install -m 0644 "deploy/$file" "$release/deploy/$file"
done
cp -- "$archive" "$release/fsm-$TAG.tar.gz"

bash "$release/deploy/server-start.sh" "$TAG" "$SHA"
~~~

启动脚本会校验归档和镜像、备份已有数据库、启动 API/Web 并等待健康检查，通过后切换 `/opt/fsm/current`。失败时按原发布配置恢复，保留发布证据。首次部署应使用干净的数据卷；升级需保留已有 `fsm_data`。

如果要在 Windows 压缩从服务器导出的原始 `.tar`，可运行：

~~~powershell
pwsh -NoProfile -File ./scripts/Compress-Release.ps1 -TarPath .artifacts/fsm-YOUR_TAG.tar
~~~

该工具使用 .NET GZipStream，流关闭且校验成功后删除中间 `.tar`，不依赖 Windows 安装 gzip。上面的主流程直接在服务器流式压缩，无需本地 Docker。

### 5. 上线验收与日常运维

在云安全组或防火墙放行计划使用的 Web 端口后，从本地检查公网：

~~~powershell
Invoke-RestMethod http://YOUR_SERVER_IP:8080/healthz
Invoke-RestMethod http://YOUR_SERVER_IP:8080/api/health
~~~

再用浏览器打开 `http://YOUR_SERVER_IP:8080/`，检查登录、打开经典案例、确认、单步前进、Undo 和刷新。配置模型服务后，再测试新建规则、修订和复盘。

在服务器检查发布状态、备份和回滚：

~~~bash
bash /opt/fsm/current/deploy/verify.sh --release "$(readlink -f /opt/fsm/current)"
bash /opt/fsm/current/deploy/backup.sh --release "$(readlink -f /opt/fsm/current)"
bash /opt/fsm/current/deploy/rollback.sh --tag PREVIOUS_RELEASE_TAG
~~~

替换 `PREVIOUS_RELEASE_TAG` 为真实的旧标签。代码回滚与业务数据恢复分开处理；恢复指定备份需要显式使用回滚脚本的 `--restore` 参数，并按运维流程停写、校验备份。

HTTP 配置用于演示。正式 HTTPS 部署需要在外层配置域名和 TLS 反向代理，将 `COOKIE_SECURE=true`、`ALLOWED_ORIGINS` 改为准确的 HTTPS origin；Nginx 的 210 秒读取超时保留对模型长请求的覆盖。

## 能力边界与常见问题

- **推演范围**：当前使用离散状态和事件，不执行上传代码，不进行金额、库存等运行时变量计算，也没有自动定时调度。次数限制需要展开为“失败一次、失败两次、已锁定”等独立状态。
- **条件说明**：转移上的文字说明用于帮助理解，不会作为程序表达式执行。业务条件通常需要拆成不同事件。
- **AI 准确性**：AI 可能遗漏规则或误解文字；静态校验保证结构和确定性约束，业务语义仍由人核对。复盘文本也应结合真实轨迹判断。
- **接入失败**：检查服务地址、模型 ID、API 协议、权限及网络。未配置模型时仍能推演经典案例；建模、修订和复盘会提示服务不可用。
- **401 / 登录后仍回到登录页**：检查口令、会话状态和 Cookie 配置；HTTP 本地开发需关闭 Secure 标志。配置变更后重启后端。
- **409 / 轨迹版本冲突**：重新读取后端轨迹，再决定是否继续；页面不会自动重放失败事件。
- **图中文字偏小**：放大状态图或使用“查看文字规则”；可以重新排版、适应画布或导出图文件。
- **默认端口被占用**：后端换端口时，在前端终端设置 `$env:FSM_API_TARGET='http://127.0.0.1:8002'`；若前端也换端口，更新 `ALLOWED_ORIGINS` 后重启后端。
- **数据与密钥**：`.gitignore` 已排除真实环境配置、依赖、缓存、数据库及归档。Git 已跟踪的文件不会因新增忽略规则自动移除，上传前仍需核对待提交内容。

## 进一步阅读

- [实施计划](实施计划.md)：项目开发与交付安排。
- [原始提示词与业务定义](work.md)：设计依据；实际运行实现以代码和配置为准。
- [FSM 数据契约](backend/app/schemas/fsm.py)与[静态校验](backend/app/domain/fsm.py)。
- [后端接口](backend/app/api/routes.py)与[持久化、版本和推演逻辑](backend/app/db/repository.py)。
- [电商订单售后案例](docs/examples/order-after-sales.md)。
- [SGBlog 五个复杂流程](docs/examples/sgblog/README.md)。
- [阶段审查与验收记录](docs/reviews/)：详细测试、真实模型联调和部署证据。
