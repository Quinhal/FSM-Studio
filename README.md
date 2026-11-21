# FSM Agent

自然语言 / 简短控制代码 → DFA 建模 → 人工确认 → 确定性推演与真实轨迹复盘。

当前已实现**第 1 步工程骨架与第 2 步 FSM 数据模型、静态校验**：FastAPI 健康检查、React 开发页、Vite API 代理、统一 FSM 数据契约及带错误/Warning 的校验器。业务接口、人工确认状态与持久化从第 3 步开始实现。完整范围见 [实施计划.md](实施计划.md)，业务原始定义见 [work.md](work.md)。

## 环境

- 本地 PowerShell 7、Git、`uv`、Python 3.12、Node.js 24、npm 12。
- Python 使用项目 `.venv`；依赖锁文件为根目录 `uv.lock` 和 `frontend/package-lock.json`。
- 不需要 LLM 密钥、数据库或 Docker 即可验证本阶段。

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
uv run --locked uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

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

两次均应返回 `{"status":"ok","service":"fsm-api"}`。健康检查表示 API 进程可响应；尚不表示数据库或模型服务已配置。前端显示检查中、可连接或失败反馈，可在后端恢复后手动重试。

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
- 允许空事件列表、部分转移表、终态出边、自环及循环；未知事件的运行时 `REJECTED` 行为留在后续推演阶段。
- `condition_note` 只是文本说明，不执行代码、变量、计数器或条件表达式。三次失败锁定案例验证显式离散状态；静态校验无法证明模型是否完整表达了任意自然语言原文的计数语义，仍需人工确认。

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
