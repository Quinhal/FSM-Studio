# FSM Agent

自然语言 / 简短控制代码 → DFA 建模 → 人工确认 → 确定性推演与真实轨迹复盘。

当前**第 1–5 步已完成本地验收，第 6–7 步容器和压缩发布已验收，第 8 步服务器发布、恢复演练与公网8080浏览器验收已通过；真实LLM已配置，提供商禁止应用SDK直连，成功调用待开通权限**：工程骨架、FSM 静态校验、会话、模型版本与确认、SQLite、确定性推演/Undo、三个 Agent 的 OpenAI 兼容调用、完整前端工作台与状态图，以及真实浏览器端到端联调套件。完整范围见 [实施计划.md](实施计划.md)，业务原始定义见 [work.md](work.md)。

## 环境

- 本地 PowerShell 7、Git、`uv`、Python 3.12、Node.js 24、npm 12。
- Python 使用项目 `.venv`；依赖锁文件为根目录 `uv.lock` 和 `frontend/package-lock.json`。
- 自动测试使用临时 SQLite 和模拟 LLM，不需要真实密钥或 Docker。开发启动自动初始化 SQLite 和三个待确认案例。

以下命令在 `E:\school\PythonProject\Test\fsm-agent` 执行。每个新终端先加载环境脚本，将缓存、临时文件和测试输出定向到工作区内；脚本只影响当前进程，不修改全局配置。

环境脚本同时为当前 PowerShell 与 Python 子进程启用 UTF-8，以免中文异常信息被错误解码。Windows 受限环境下，Python `tempfile.TemporaryDirectory` 可能创建当前进程不可访问的 POSIX `0700` 临时目录并在清理时触发 `WinError 5`；测试夹具应使用 `.tmp` 下继承工作区权限的普通目录。若其他工具仍报权限错误，先检查报错路径和该路径 ACL；不要递归修改整个工作区或系统临时目录的权限。

```powershell
Set-Location E:\school\PythonProject\Test\fsm-agent
. ./scripts/Enter-Dev.ps1
uv sync --locked --group dev
npm --prefix frontend ci
```

依赖需要首次从 PyPI/npm 下载，已有缓存时可复用。若终端配置了不可用的代理或强制 npm 离线，先检查当前进程配置并恢复可用网络，再重新执行安装。不要将本地代理凭据写入仓库。

## 本地启动

后端终端：

```powershell
. ./scripts/Enter-Dev.ps1
Copy-Item .env.example .env # 仅首次执行；已有配置不要覆盖
# 编辑 .env，填入 SHARED_PASSWORD（7–256字）及 SESSION_SECRET（至少32字）。
# 可用以下命令生成随机会话密钥，再写入本地 .env：
[Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
uv run --locked uvicorn backend.app.main:app --env-file .env --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

`.env` 由 Uvicorn `--env-file` 加载；生产单独维护 `.env.prod`，不要提交任何真实配置。未配置共享口令/会话密钥时健康接口仍可用，业务接口返回 `503 auth_not_configured`。本地 HTTP 使用 `COOKIE_SECURE=false`；HTTPS 必须设为 `true`（代码默认），并将公网 origin 加入 `ALLOWED_ORIGINS`。会话默认 12 小时，仅存 HMAC 后的随机 token，退出会撤销；共享口令模式下所有已登录访问者共享模型和轨迹，不是多租户隔离。

前端终端：

```powershell
. ./scripts/Enter-Dev.ps1
npm --prefix frontend run dev
```

打开 <http://127.0.0.1:5173>。页面请求同源 `/api/health`，Vite 转发到 `127.0.0.1:8000`。开发服务器只绑定回环地址，端口占用时报错。后端交互文档为 <http://127.0.0.1:8000/docs>。

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:5173/api/health
```

两次均应返回 `{"status":"ok","service":"fsm-api"}`。健康检查表示 API 进程可响应，不探测外部 LLM。前端先恢复会话，未登录时显示口令表单，连接异常时可重新连接。

若默认端口被占用，可在独立后端终端使用 `--port 8002` 并将该验收前端origin加入`ALLOWED_ORIGINS`；前端终端设置 `$env:FSM_API_TARGET='http://127.0.0.1:8002'` 后运行 `npm --prefix frontend run dev -- --port 5174`。该变量仅供Vite开发代理，不包含LLM密钥，不改变生产同源API方案。

## 前端工作台与页面验收

1. 登录后选择经典案例，或点击“新建模型”输入自然语言/代码。未配置LLM也可使用三个案例推演；建模、修订和复盘缺配置时会显示错误，需显式重试。
2. 状态图使用Dagre自动排版，可拖动或通过键盘调整节点；同一模型修订保留未变节点位置，重新排版按钮重算布局。适应画布包括返回边、自环及标签范围，文字规则提供列表和转移表。
3. 在规则确认台选择歧义答案或填写反馈，可分批提交修订；新版本保持待确认。存在未提交反馈时不能直接确认旧规则。核对规则后勾选确认；有剩余歧义时还需明确接受默认假设。Warning不阻断确认。
   要恢复旧规则时，点击案例标题旁的「历史版本」，选择旧版本并查看规则，再点击「恢复为新版本」。系统会追加一个待确认的版本，已有推演仍绑定原版本。
4. 已确认版本可创建推演、触发事件和Undo。未定义事件仍可尝试，后端记录REJECTED且状态不变；Undo也能撤销该尝试。图中当前节点高亮，最近一步为成功转移时高亮对应边，轨迹列出有效路径。
5. 推演写请求期间按钮禁用。失败或409后只重新读取真实轨迹，不自动重发；同步失败则暂停写入，点击“重新读取轨迹”恢复。新建推演保留旧记录，但当前界面切到新轨迹。
6. 复盘为异步JSON，显示加载和可重试错误；推演改变后清除旧复盘并丢弃迟到结果。复盘文本安全渲染，不执行HTML。旧复盘请求未结束前不重复发送。
7. 刷新时先验证会话，再从后端恢复保存的模型/轨迹；本地仅保存两个ID，不存口令、模型正文或日志。历史推演使用绑定的旧模型快照，返回最新版本后才能修订。会话过期返回登录页。

第4步完成桌面与375px窄屏基本流程、键盘焦点、文本规则及真实案例推演。第5步增加生产前端构建、真实FastAPI/SQLite及本地OpenAI兼容服务的Playwright联调，覆盖自然语言/代码透传、修订确认、复盘及故障恢复。真实外部LLM兼容性和建模语义质量仍待凭据验证，详见`docs/reviews/step-05.md`。

## 端到端验收

首次安装依赖后下载与锁文件匹配的 Chromium；全部下载与临时配置保存在工作区：

```powershell
. ./scripts/Enter-Dev.ps1
npm --prefix frontend run test:e2e:install
npm --prefix frontend run test:e2e
```

若浏览器下载网络不可用，可显式使用已经安装的 Chrome 或 Edge；不读取个人浏览器配置，不修改系统信任：

```powershell
. ./scripts/Enter-Dev.ps1
$env:FSM_E2E_BROWSER_CHANNEL = 'chrome' # 或 msedge；不设置则使用锁定版本的 Chromium
npm --prefix frontend run test:e2e
Remove-Item Env:FSM_E2E_BROWSER_CHANNEL
```

本轮实测使用Chrome 158.0.8127.37、Playwright 1.65.1；Chromium下载因网络中断未完成。Playwright项目名`chromium`表示引擎类别，报告的`browser`注解记录实际浏览器版本。遇到受限环境禁止创建测试子进程（`spawn EPERM`）时，需要允许本轮测试进程启动；无需更改应用代码。

入口`scripts/Test-E2E.ps1`自动同步锁定Python依赖、类型检查和构建生产前端，生成一天有效的本机证书，启动隔离服务，等待健康检查，然后串行运行10个场景（不自动重试）。它不复用已有开发服务器，默认占用以下loopback端口，端口占用时直接停止：

| 环境变量 | 默认端口 | 用途 |
| --- | --- | --- |
| `FSM_E2E_HTTP_PORT` | 18765 | HTTP前端与同源API代理 |
| `FSM_E2E_HTTPS_PORT` | 18766 | HTTPS前端与同源API代理 |
| `FSM_E2E_API_PORT` | 18767 | HTTP会话API |
| `FSM_E2E_PROVIDER_PORT` | 18768 | 可控OpenAI兼容测试服务 |
| `FSM_E2E_SECURE_API_PORT` | 18769 | Secure Cookie API |

可在当前终端覆盖端口，所有端口必须不同且在1024–65535之间。API和provider仅供本机验收；fixture完全显式配置，不读取用户`.env`、真实模型密钥或开发数据库。HTTP、HTTPS分别使用独立SQLite；固定测试口令和dummy key仅用于隔离环境。测试专用控制接口只存在于`backend/tests/`，生产应用不导入它们。

用例覆盖三个经典案例、自然语言/伪代码输入、部分/全部澄清、确认门禁、前进/Undo/非法事件、分支复盘、刷新恢复、静态自愈/二次失败/拒绝输入、真实上游超时、Warning、CAS冲突、服务端撤销会话、迟到复盘丢弃和HTTP/HTTPS Cookie。React Flow当前节点与每条有效轨迹均核对真实API响应；复盘请求快照与后端轨迹逐字段比较。浏览器请求不拦截、不替换应用API，检查构建JS/浏览器请求和存储中没有上游密钥。HTTPS只在一次性测试上下文接受临时证书，健康检查则仅信任该证书并校验主机名。

每轮输出独立目录：`.artifacts/e2e/<run>/report/index.html`、`results.json`、截图、失败trace、服务日志及构建产物；临时证书和两份SQLite在`.tmp/e2e/<run>`。这些文件均忽略，不提交Git。成功或失败后脚本关闭自己启动的进程树，保留证据，不停止现有服务。选择性重跑可用`npm --prefix frontend run test:e2e -- --grep HTTPS`，仍创建全新的隔离环境。

测试provider提供确定性模型与故障场景，用于验证接口协议、真实网络调用和应用协同；它不证明外部模型对任意自然语言/代码的语义正确性。测试专用超时为A1/2单次0.6秒、总2秒，A3单次5秒、总6秒；生产预算保持30/25/20秒和75/65/25秒。迟到复盘通过显式gate释放控制时序，不依赖固定等待。当前代理是测试用Node服务；Nginx、Docker资源限制及2C2G服务器验收属于第6–8步。

## 验证

先安装依赖，再运行完整检查：

```powershell
pwsh -File ./scripts/Check.ps1
```

也可按子系统运行：

```powershell
. ./scripts/Enter-Dev.ps1
uv run --locked pytest -q
uv run --locked ruff check backend
uv run --locked ruff format --check backend
npm --prefix frontend run typecheck
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

前端构建输出为 `.artifacts/frontend`，Vite 缓存为 `.cache/vite`。临时文件在 `.tmp`；当前工作区的 uv 缓存按上级规范使用 `../.cache/uv`。停止终端中的开发服务使用 Ctrl+C。

## FSM 静态校验

后端契约位于 `backend/app/schemas/fsm.py`，前端镜像类型位于 `frontend/src/types/fsm.ts`。服务层应调用 `backend.app.domain.fsm.validate_fsm(payload)`，传入已解码 JSON 对象；直接构造 `FSMDocument` 只完成字段结构检查，不代表图规则通过。

```python
from backend.app.domain.fsm import validate_fsm

result = validate_fsm({
    "is_valid_input": True,
    "rejection_reason": None,
    "scene_name": "等待",
    "summary": "无已定义事件的最小状态机",
    "initial_state": "idle",
    "states": [{"id": "idle", "label": "等待", "type": "initial", "description": ""}],
    "events": [],
    "transitions": [],
    "ambiguities": [],
})
assert result.can_confirm
print(result.model_dump_json())
```

脚本通过加载环境后的 `uv run --locked python <脚本路径>` 运行。专项测试：

```powershell
. ./scripts/Enter-Dev.ps1
uv run --locked pytest backend/tests/test_fsm_validation.py -q
```

结果包含 `model`、`errors`、`warnings`、`can_confirm`。诊断提供稳定 `code`、字段 `path`、`severity` 和说明 `message`。结构错误返回 `model=null`；图错误保留模型用于诊断，禁止进入确认。合法拒绝输入要求非空拒绝理由、空数组及 `initial_state=null`，即使没有校验错误也不能确认。`can_confirm` 仅表示静态上可进入人工确认，**不等于已获得人工确认或可以推演**。

- 标签硬边界为 1–16 字且不能全为空白，状态描述最多 40 字；ID 完整匹配 `[a-z0-9_]+`。中文标签、标签 2–8 字、描述 15 字、场景名 12 字属于 Prompt 风格，未额外作为硬限制。
- 所有契约字段必填、类型严格、未知字段拒绝；状态、事件、歧义 ID 各自在集合内唯一。有效模型必须有唯一初始标记且与 `initial_state` 一致。
- 悬空引用、重复 `(source,event)`（含同目标重复边）、非初始且无有效入边状态均阻断。存在这些错误时不继续生成可能误导的可达性提示；图结构通过后，有入边但从初始状态不可达的状态产生 Warning，仍可进入人工确认。
- 允许空事件列表、部分转移表、终态出边、自环及循环；未知事件由后端推演接口记录为 `REJECTED` 并保持状态。
- `condition_note` 只是文本说明，不执行代码、变量、计数器或条件表达式。三次失败锁定案例验证显式离散状态；静态校验无法证明模型是否完整表达了任意自然语言原文的计数语义，仍需人工确认。

## 后端 API 与手动验收

所有修改请求使用 `Content-Type: application/json`，退出也传 `{}`；除 health/login/logout 外均要求会话。请求错误统一为 `{"error":{"code":"...","message":"...","details":...}}`，不回显口令或上游错误正文。完整请求字段可查看 `/docs`。

登录请求使用全站共享的 60 秒滑动窗口，最多 50 次。进入密码校验的成功和失败请求都计入，超额返回 `429 login_rate_limited`。

| 方法与路径 | 请求/查询字段 |
| --- | --- |
| `POST /api/auth/login` | `password` |
| `POST /api/auth/logout`、`GET /api/auth/me` | 退出传 `{}`；查询恢复会话 |
| `POST /api/fsm/models` | `user_input`、`input_type`（`natural_language` 或 `code`） |
| `GET /api/fsm/models` | `limit` 默认50、最大100；`offset` |
| `GET /api/fsm/models/{id}` | `version_limit` 默认20、最大100；`version_offset`；返回 `version_total` |
| `DELETE /api/fsm/models/{id}` | JSON 中传当前最新的 `model_version_id`；删除自建案例及其版本与轨迹，成功返回 `{"deleted":true}` |
| `POST /api/fsm/models/{id}/clarifications` | `model_version_id`、`clarifications`；创建新的待确认版本 |
| `POST /api/fsm/models/{id}/restore` | `model_version_id` 指当前最新版本，`source_version_id` 指同一案例的历史版本。返回追加新待确认版本后的模型详情 |
| `POST /api/fsm/models/{id}/confirm` | `model_version_id`、`accept_defaults`；仍有歧义时必须明确接受默认假设 |
| `POST /api/simulations` | 已确认的 `model_version_id` |
| `POST /api/simulations/{trace_id}/steps` | `event_id`、`expected_version` |
| `POST /api/simulations/{trace_id}/undo` | `expected_version` |
| `GET /api/traces/{trace_id}` | 读取当前状态、版本及有效 `trace_logs` |
| `POST /api/traces/{trace_id}/review` | `expected_version`；一次返回 `text`、`usage`、`trace_version` 等 JSON 字段 |

删除自建案例时，从模型库打开该案例的最新版本，点击标题区「删除案例」，核对名称后确认。删除会作用于共享模型库，并移除该案例的所有版本与推演轨迹。经典案例受后端保护。确认期间若有人修订了该案例，先查看新版本，再确认是否删除。

不配置 LLM 也能用三个案例验收确认与推演。PowerShell 7 示例（服务启动后）：

```powershell
$base = 'http://127.0.0.1:8000'
$session = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
$password = Read-Host '输入 .env 中的共享口令' -MaskInput
Invoke-RestMethod "$base/api/auth/login" -Method Post -WebSession $session -ContentType application/json -Body (@{password=$password} | ConvertTo-Json)
Invoke-RestMethod "$base/api/auth/me" -WebSession $session
$models = Invoke-RestMethod "$base/api/fsm/models" -WebSession $session
$model = $models.items | Where-Object seed_key -EQ 'traffic_light'
Invoke-RestMethod "$base/api/fsm/models/$($model.id)/confirm" -Method Post -WebSession $session -ContentType application/json -Body (@{model_version_id=$model.latest_version_id;accept_defaults=$true} | ConvertTo-Json)
$trace = Invoke-RestMethod "$base/api/simulations" -Method Post -WebSession $session -ContentType application/json -Body (@{model_version_id=$model.latest_version_id} | ConvertTo-Json)
$trace = Invoke-RestMethod "$base/api/simulations/$($trace.trace_id)/steps" -Method Post -WebSession $session -ContentType application/json -Body (@{event_id='timer_tick';expected_version=$trace.version} | ConvertTo-Json)
# 此时 current_state=green，version=1。
$trace = Invoke-RestMethod "$base/api/simulations/$($trace.trace_id)/undo" -Method Post -WebSession $session -ContentType application/json -Body (@{expected_version=$trace.version} | ConvertTo-Json)
# 此时回到 red，version=2；版本始终递增，Undo也需要最新版本。
Invoke-RestMethod "$base/api/traces/$($trace.trace_id)" -WebSession $session
```

过期 `expected_version` 返回409，应重新读取，不盲目重试；未知事件会记录 `REJECTED` 并保持状态，Undo可以撤销该尝试。撤销节点保留审计历史，之后前进形成分支。后端只返回当前有效路径，前端不能提交替代状态或日志。修订不改旧版本/轨迹；确认只接受明确的最新版本。复盘过程中若路径改变，响应仍携带原 `trace_version`，前端必须丢弃迟到复盘。

配置 `LLM_BASE_URL`（包含 `/v1` 的兼容基础地址）、`LLM_API_KEY`、`LLM_MODEL` 后可调用建模/修订/复盘；缺配置返回503。A1/A2共享5个名额、排队最多5秒，单次调用30/25秒，总处理预算75/65秒；校验失败最多一次修复，修复期间保留名额，HTTP传输不自动重试。预算包含请求开始、会话检查、排队、调用、校验与提交前检查；SQLite一旦进入不可中断的commit，会等待实际提交结果后返回，可能短暂超出预算，避免504后静默落库。A3独立2并发、单次20秒、总预算25秒，非SSE；只有显式请求复盘才调用。Token按提供商返回值统计，缺失usage不猜测；A1/2累计计数为进程内数据，A3响应附本次usage。

SQLite使用WAL、外键、短事务及最长1秒busy等待；迁移版本由`PRAGMA user_version`管理，发现更高版本拒绝降级。三个案例通过同一静态校验，按seed_key幂等插入，不覆盖修订。请求体上限64KiB、接收超时10秒，持久化模型上限64KiB；每轨迹最多500次事件尝试，另限制所有审计节点累计1MiB（UTF-8 source/event/target加每节点256字节预算），Undo不释放预算。达到上限返回409，可继续读取/撤销或创建新推演。模型及历史版本均分页，防止单次响应随历史无限增长。

## Docker 与实际服务器内存

本轮遵守最新授权：**本地不运行Docker**。本地原生Node构建前端、下载Linux二进制wheel并保留锁定哈希；服务器仅用`Dockerfile.remote`串行离线封装镜像，不编译前端、不编译Python源码依赖。原`Dockerfile`与`Build-Release.ps1`／`Test-Containers.ps1`保留为其他环境备用，本轮不执行这些本地Docker入口。

目标`120.55.181.240`重置后为Alibaba Cloud Linux4.0.7、x86_64、2核、系统可见1670MiB。通过发行版签名仓库安装Docker24.0.9及Compose2.26.1，未开放Docker远程API。构建串行限制512MiB/1.5CPU、无额外swap、`--network none`；运行API640MiB/1.5CPU，Web128MiB/0.5CPU，合计768MiB，为宿主机与Docker留约902MiB。单Uvicorn/Nginx worker，非root UID10001、只读根、每服务16MiB tmpfs、日志3×10MiB，SQLite固定`fsm_data:/data`。

本地原生准备（缓存与产物都在工作区；网络配置按当前进程设置，不改全局）：

```powershell
. ./scripts/Enter-Dev.ps1
# 若环境设置PIP_NO_INDEX=true，下载依赖时在当前进程取消该限制。
$env:PIP_NO_INDEX = 'false'
pwsh -NoProfile -File scripts/Prepare-RemoteRelease.ps1
uv run --locked python scripts/Pack-RemoteContext.py
```

准备脚本拒绝覆盖`.artifacts/release-inputs`；失败保留本轮产物，确认路径后改名归档再重试。`Pack-RemoteContext.py`复核清单哈希，仅包含应用源码、离线wheel、构建前端及运维文件，不包含`.env.prod`或凭据。

本轮服务器无法直连Docker Hub且镜像加速下载不完整，因此本地仅通过HTTPS读取官方Registry文件（没有Docker）：

```powershell
uv run --locked python scripts/Resolve-BaseImages.py --output .artifacts/base-images-official.json
uv run --locked python scripts/Fetch-BaseImages.py
```

该传输工具逐项检查官方manifest/config/layer SHA-256以及解压层`rootfs.diff_ids`，不解包层内路径；上传归档后**只在服务器**`docker load`，核对image ID。基础镜像证据与传输归档在`.artifacts/base-images`，应用发布归档另用.NET GZipStream。

上传白名单构建目录后在服务器Bash执行（已加载并验证`fsm-base-python:verified`、`fsm-base-nginx:verified`）：

```bash
export DOCKER_BUILDKIT=0
args=(--memory=512m --memory-swap=512m --cpu-quota=150000 --cpu-period=100000
      --network=none -f Dockerfile.remote
      --build-arg PYTHON_IMAGE=fsm-base-python:verified
      --build-arg NGINX_IMAGE=fsm-base-nginx:verified)
docker build "${args[@]}" --target api-offline -t fsm-api:20261121-01 .
docker build "${args[@]}" --target web-prebuilt -t fsm-web:20261121-01 .
```

独立Dockerfile.remote仅含轻量Python安装与静态文件COPY，避免legacy builder顺序执行普通Dockerfile中的Node阶段。官方基础tag解析为不可变内容摘要并记录；实际Nginx配置检查、wget存在、镜像架构、同源API、非root卷写入和重启持久化已在服务器验证，见[第6步审查记录](docs/reviews/step-06.md)。legacy builder弃用提示保留；以后可迁移受限BuildKit，但不得回到服务器前端编译。

生产使用独立`.env.prod`，本地不公开真实值。HTTP演示设`COOKIE_SECURE=false`，Web映射8080且API无宿主机端口；HTTPS必须设true并在`ALLOWED_ORIGINS`列精确公网origin，上层TLS代理负责证书。Nginx读取期限210s，覆盖备用CLI模式含自愈的195s预算；前端建模/修订215s、复盘80s，HTTP模式后端预算保持不变。禁用上游自动重放，JSON复盘无SSE。公网IP HTTP只用于非敏感演示与临时共享口令。

## 发布与运维

应用运行于[http://120.55.181.240:8080/](http://120.55.181.240:8080/)，当前发布`20261201-04`，使用 HTTP 演示配置与 DeepSeek `deepseek-flash`。历史版本恢复和宽屏适配见[第16步记录](docs/reviews/step-16.md)，登录限速见[第15步记录](docs/reviews/step-15.md)，自建案例删除见[第14步记录](docs/reviews/step-14.md)，真实三个 Agent 验收见[第12步记录](docs/reviews/step-12.md)。生产口令与会话密钥保存在本地`.env.prod`及服务器对应发布目录的`.env.prod`（0600）。SSH密码取自用户指定的`password`文件。

镜像在服务器验证后执行`docker save --output /opt/fsm/builds/fsm-<tag>.tar fsm-api:<tag> fsm-web:<tag>`，SFTP下载到`.artifacts`，本地只压缩：

```powershell
pwsh -NoProfile -File scripts/Compress-Release.ps1 -TarPath .artifacts/fsm-<tag>.tar
```

生成`.tar.gz`和`.sha256`，全部流释放、hash成功后删除中间tar。服务器重新上传后`docker load --input <archive.tar.gz>`并核对镜像ID、架构。自动上传入口拒绝覆盖远程同名tag：

```powershell
. ./scripts/Enter-Dev.ps1
pwsh -NoProfile -File deploy/Upload.ps1 `
  -Server root@120.55.181.240 `
  -PasswordFile E:/school/PythonProject/Test/password `
  -KnownHosts .cache/ssh/known_hosts `
  -Tag 20261121-05 -TimeoutSeconds 900
```

命令示例中的已发布tag不能重复使用；新发布需新tag、对应镜像归档及`.env.prod`镜像标签。上传工具固定SSH主机指纹，未知/变更指纹拒绝连接，不自动跳过校验。仅上传Compose、生产env、归档及7个运维文件；新目录0700、env0600、运维脚本0644。连接/输出脱敏，失败保留发布证据，不重发状态修改。网络不可用且paramiko5.1.0已缓存时可在当前进程设`UV_OFFLINE=1`，不修改全局配置。

服务器固定`/opt/fsm/releases/<tag>`、项目`fsm`、卷`fsm_data`；成功后原子更新`/opt/fsm/current`。部署前停Web/API并备份，候选API先启动通过再开放Web。首版只自动处理相同SQLite schema，跨schema需另行迁移方案。失败按旧发布原始配置恢复，不删除卷或覆盖原发布目录。

```bash
bash /opt/fsm/current/deploy/verify.sh --release "$(readlink -f /opt/fsm/current)"
bash /opt/fsm/current/deploy/backup.sh --release "$(readlink -f /opt/fsm/current)"
bash /opt/fsm/current/deploy/rollback.sh --tag PREVIOUS_TAG
# 显式时间点恢复：先停写、保存当前应急快照，再替换活动库。
bash /opt/fsm/current/deploy/rollback.sh --tag PREVIOUS_TAG --restore /opt/fsm/backups/VERIFIED_BACKUP.sqlite3
```

备份用SQLite backup API，包含WAL已提交数据，校验integrity/foreign_keys/schema及SHA；备份目录0700、文件0600。工具容器128MiB、UID10001、无网络。`--restore`会回到指定时间点，之后写入保留于应急快照，不会自动出现在活动库；恢复时先校验临时库、checkpoint旧库并清旧WAL，再同卷原子替换。所有写运维使用flock；从不`down -v`。Linux仅需Bash、Docker Compose、coreutils、flock，无需PowerShell/Python/jq主机安装。

部署浏览器验收只保留list/JSON报告，关闭trace、video和HTML reporter。HTML会记录成功输入步骤的参数，因此不用它保存真实口令验收；截图仅在登录后生成。报告与截图留在忽略目录，提交前检查凭据：

```powershell
. ./scripts/Enter-Dev.ps1
$env:FSM_PUBLIC_URL='http://120.55.181.240:8080'
$env:FSM_DEPLOY_ACCESS_MODE='public'
$env:FSM_DEPLOY_ENV_FILE=Join-Path $PWD '.env.prod'
$env:FSM_E2E_BROWSER_CHANNEL='chrome'
$env:FSM_DEPLOY_EXPECT_NO_LLM='false' # 当前已配置；未配置负例不适用
$env:FSM_DEPLOY_LIVE_LLM='true' # 显式允许调用真实外部模型，产生实际用量
$env:FSM_DEPLOY_ARTIFACT_DIR=Join-Path $PWD '.artifacts/deployment-browser/NEW_RUN'
New-Item -ItemType Directory $env:FSM_DEPLOY_ARTIFACT_DIR | Out-Null
node frontend/node_modules/playwright/cli.js test --config frontend/playwright.deploy.config.ts --grep '部署三案例|真实三'
```

若用SSH隧道诊断，改为本机转发origin并设`FSM_DEPLOY_ACCESS_MODE=ssh-tunnel`，报告会明确访问边界。上述命令验证当前经典案例和真实LLM流程，测试会创建模型与轨迹；不选择只适用于未配置LLM的负例。三案例和确定性推演不依赖外部模型。

## 项目结构与阶段提交

```text
fsm-agent/
  backend/app/          FastAPI 应用
  backend/tests/        后端测试
  frontend/            React、TypeScript、Vite、Vitest
  scripts/             PowerShell 开发环境与检查入口
  docs/reviews/        每阶段独立审查与验证记录
  pyproject.toml       Python 依赖及工具配置
  uv.lock              Python 锁文件
  实施计划.md           唯一维护源，父目录保留同步交付副本
```

每阶段先验证，执行独立 Review，修复并复测，记录结果，再仅暂存相关文件并创建本地 Git 提交。默认不 push。真实环境文件、密钥、数据库、依赖目录和构建产物不入库。容器、发布与LF换行Bash运维脚本已交付，服务器内部、备份回滚、公网健康与浏览器验收已通过；真实LLM联调已使用DeepSeek通过。此前服务商的client_not_allowed故障属于历史记录，见[第9步记录](docs/reviews/step-09.md)。

LLM协议可通过LLM_API_STYLE选择chat_completions（默认）、responses或codex_cli；Responses使用/v1/responses，基础地址仍写到/v1。当前生产使用deepseek-flash与chat_completions，密钥只保存在忽略的环境文件。


## DeepSeek 实际联调（2026-11-22）

2026-11-22 发布 `20261122-02` 使用 `https://api.deepseek.com/v1`、`deepseek-flash` 和 `chat_completions` 完成真实联调；当前浅色发布继续使用该模型配置。密钥仅存于忽略的环境文件。真实公网测试已完成 Agent 1 生成、Agent 2 修订、人工确认、前进、非法事件和 Agent 3 对后端真实轨迹的复盘；浏览器另验证 Undo、分支和刷新。公网地址为 http://120.55.181.240:8080/ 。

另支持 `codex_cli` 模式：三 Agent 共用一个进程名额，最多三个等待、排队最多 5 秒；A1/2 单次最多 90 秒、整体最多 195 秒，A3 单次 60 秒、整体 70 秒。CLI 禁用工具、隔离临时目录并限制输出；它不保证 HTTP 模式的 temperature 和 max_tokens 参数。HTTP 模式保留原有的并发与超时。Nginx 读取超时 210 秒，前端建模/修订 215 秒、复盘 80 秒。部署重启时，正在进行的长请求可能被取消，取消路径会回收进程。

服务器实际内存 1670 MiB，API 和 Web 上限分别 640 MiB、128 MiB；本地未使用 Docker。上传工具曾在最终远程验证阶段报错，发布目录和 current 已切换；随后独立执行服务器 verify.sh、实际三 Agent API 和公网浏览器均通过，详见 `docs/reviews/step-10.md`。

## 功能复验与浅色部署（2026-11-23）

配色实施阶段后端291项通过、1项Linux专属测试在Windows跳过，前端53项通过；本地浏览器11项与公网浏览器2项通过，具体覆盖和边界见[第11步记录](docs/reviews/step-11.md)。这些是配色实施阶段的记录，本次部署复用已验证的应用代码，并重新执行类型检查、生产构建和实际公网验收。

用户确认后已部署灰白底、靛蓝操作、青绿成功与当前状态的浅色方案，保留琥珀警告及红色错误。发布`20261123-01`只重建Web，API镜像内容与旧版本一致并使用新标签；本地未运行Docker。服务器构建限制512MiB，运行API/Web上限640/128MiB，保留原SQLite卷及发布前快照。

部署后公网两项浏览器验收通过，包括实际浅色样式、SVG高亮、刷新、手机缩放及真实三个Agent。原有模型/轨迹读取结果与部署前完全一致；首页和四个静态资源的SHA-256与本地构建一致。详情见[第12步记录](docs/reviews/step-12.md)。页面刷新即可加载新配色。手机画布默认适应全图，阅读小字时可放大或展开文字规则；完整本地回归入口仍为`npm --prefix frontend run test:e2e`。
