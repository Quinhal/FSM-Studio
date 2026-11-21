# FSM Agent 开发规范

本项目继承上级 `AGENTS.md`。以下内容记录用户已确认的项目约定，供独立检出后执行。

- 本地终端使用 PowerShell 7 (`pwsh`)。Linux 服务器部署脚本按用户要求使用 Bash，保存为 UTF-8 无 BOM、LF 换行。
- Python 使用 `uv` 管理版本、依赖和项目 `.venv`，脚本通过 `uv run python` 执行。
- 开发前从项目根目录运行 `. ./scripts/Enter-Dev.ps1`，将临时文件、缓存、测试输出和构建产物限定在工作区内。当前工作区 UV 缓存固定为 `E:\school\PythonProject\Test\.cache\uv`。
- 本项目全部代码、文档和依赖锁文件置于 `fsm-agent`。`实施计划.md` 是维护源；当前工作区父目录同名文件为同步交付副本。
- `work.md` 保留原始业务定义；最新用户批准的校验边界、JSON 复盘传输、Bash 部署等差异以 `实施计划.md` 为准。
- 每阶段执行：实施 → 验证 → 独立 Review → 修复与复测 → 审查记录 → Git 提交 → 汇报。
- 审查记录存放 `docs/reviews/step-XX.md`。未完成实际环境验收的阶段须标为待验证。
- Git 提交只包含经过检查的阶段文件；默认本地提交，不自动 push，不修改全局 Git 配置。
- `.env`、`.env.prod`、密钥、数据库、虚拟环境、缓存和发布产物不得提交；提交 `.env.example` 与依赖锁文件。
