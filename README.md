# FSM Agent

自然语言 / 简短控制代码 → DFA 建模 → 人工确认 → 确定性推演与真实轨迹复盘。

当前已实现**第 1–4 步**：工程骨架、FSM 静态校验、会话、模型版本与确认、SQLite、确定性推演/Undo、三个 Agent 的 OpenAI 兼容调用，以及完整前端工作台与状态图。完整范围见 [实施计划.md](实施计划.md)，业务原始定义见 [work.md](work.md)。

## 环境

- 本地 PowerShell 7、Git、`uv`、Python 3.12、Node.js 24、npm 12。
- Python 使用项目 `.venv`；依赖锁文件为根目录 `uv.lock` 和 `frontend/package-lock.json`。
- 自动测试使用临时 SQLite 和模拟 LLM，不需要真实密钥或 Docker。开发启动自动初始化 SQLite 和三个待确认案例。

以下命令在 `E:\school\PythonProject\Test\fsm-agent` 执行。每个新终端先加载环境脚本，将缓存、临时文件和测试输出定向到工作区内；脚本只影响当前进程，不修改全局配置。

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
# 编辑 .env，填入 SHARED_PASSWORD（8–256字）及 SESSION_SECRET（至少32字）。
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
4. 已确认版本可创建推演、触发事件和Undo。未定义事件仍可尝试，后端记录REJECTED且状态不变；Undo也能撤销该尝试。图中当前节点高亮，最近一步为成功转移时高亮对应边，轨迹列出有效路径。
5. 推演写请求期间按钮禁用。失败或409后只重新读取真实轨迹，不自动重发；同步失败则暂停写入，点击“重新读取轨迹”恢复。新建推演保留旧记录，但当前界面切到新轨迹。
6. 复盘为异步JSON，显示加载和可重试错误；推演改变后清除旧复盘并丢弃迟到结果。复盘文本安全渲染，不执行HTML。旧复盘请求未结束前不重复发送。
7. 刷新时先验证会话，再从后端恢复保存的模型/轨迹；本地仅保存两个ID，不存口令、模型正文或日志。历史推演使用绑定的旧模型快照，返回最新版本后才能修订。会话过期返回登录页。

第4步已验证桌面与375px窄屏基本流程、键盘焦点、文本规则及真实案例推演；自然语言/代码建模、部分/全部澄清与复盘内容的前端流程使用模拟API组件测试。真实LLM和完整Playwright端到端套件留在后续联调阶段，详见`docs/reviews/step-04.md`。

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

| 方法与路径 | 请求/查询字段 |
| --- | --- |
| `POST /api/auth/login` | `password` |
| `POST /api/auth/logout`、`GET /api/auth/me` | 退出传 `{}`；查询恢复会话 |
| `POST /api/fsm/models` | `user_input`、`input_type`（`natural_language` 或 `code`） |
| `GET /api/fsm/models` | `limit` 默认50、最大100；`offset` |
| `GET /api/fsm/models/{id}` | `version_limit` 默认20、最大100；`version_offset`；返回 `version_total` |
| `POST /api/fsm/models/{id}/clarifications` | `model_version_id`、`clarifications`；创建新的待确认版本 |
| `POST /api/fsm/models/{id}/confirm` | `model_version_id`、`accept_defaults`；仍有歧义时必须明确接受默认假设 |
| `POST /api/simulations` | 已确认的 `model_version_id` |
| `POST /api/simulations/{trace_id}/steps` | `event_id`、`expected_version` |
| `POST /api/simulations/{trace_id}/undo` | `expected_version` |
| `GET /api/traces/{trace_id}` | 读取当前状态、版本及有效 `trace_logs` |
| `POST /api/traces/{trace_id}/review` | `expected_version`；一次返回 `text`、`usage`、`trace_version` 等 JSON 字段 |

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

每阶段先验证，执行独立 Review，修复并复测，记录结果，再仅暂存相关文件并创建本地 Git 提交。默认不 push。真实环境文件、密钥、数据库、依赖目录和构建产物不入库。Linux 部署将在后续阶段使用 LF 换行的 Bash 脚本，本阶段尚无容器或上线交付。
