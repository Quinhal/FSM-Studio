# 第 2 步：FSM 数据模型与静态校验

日期：2026-11-21。

## 交付范围

- `backend/app/schemas/fsm.py`：完整 FSM/状态/事件/转移/歧义字段契约，以及诊断与校验结果；严格类型、必填字段、禁止未知字段，模型实例入口也重新验证嵌套字段。
- `backend/app/domain/fsm.py`：纯函数 `validate_fsm(payload)`，接收解码后的 JSON 或 `FSMDocument`，聚合字段/图错误，生成有字段路径的 Warning，不改变输入。
- `frontend/src/types/fsm.ts`：对应的 TypeScript 字段、枚举、nullable 和结果结构。
- `backend/tests/test_fsm_validation.py`：136 个专项用例；README 补齐使用示例、验证命令与语义边界。
- 沿用锁定依赖，无新增依赖、业务接口、数据库、LLM 调用或页面交互。

## 关键规则及验收

| 规则 | 实现与验证结果 |
| --- | --- |
| 有效模型与拒绝输入 | 拒绝输入须有非空理由、`initial_state=null` 及空数组；结构合法的拒绝结果仍 `can_confirm=false`；有效输入不能同时带拒绝理由 |
| 文本边界 | 标签 1/8/9/16 字通过，0/17 字和纯空白拒绝；描述 0/15/16/40 字通过，41 字拒绝；中文标签、原 Prompt 风格长度不额外阻断 |
| ID 与严格结构 | 完整匹配 `[a-z0-9_]+`，支持数字/下划线开头；拒绝类型强转、缺失字段、未知字段与尾部换行；状态、事件、歧义 ID 各自唯一，跨集合可同名 |
| 初始状态 | 必须存在唯一 `type=initial`，且 `initial_state` 引用同一节点；缺失、不存在、多标记及不一致均阻断 |
| 引用及确定性 | source/target/event 悬空、同 `(source,event)` 重复（包括相同 target）均阻断，错误包含具体路径 |
| 孤岛与不可达 | 非初始无有效入边阻断；图结构通过后，不可达双环、自环及其后继仅产生 `unreachable_state` Warning，`can_confirm=true` |
| 合法图边界 | 单初始节点且空 events/transitions、部分转移表、未使用事件、终态出边均通过 |
| 计数器离散化 | 三次失败依次 `idle → fail_1 → fail_2 → locked`，锁定前均有成功分支；图内容原样保留 |
| 报告语义 | `model/errors/warnings/can_confirm` 可序列化；诊断带 severity/code/path/message；结构错误无 model，图错误保留 model，均不可确认；独立错误聚合 |

`can_confirm` 仅是进入人工确认的静态资格，不是实际确认状态。Warning 不阻断该资格；第 3 步的显式确认、版本、推演门禁仍须另外实现。存在结构/图阻断错误时暂不计算可达性 Warning，避免错误引用造成派生误报。

`condition_note` 仅作说明，不执行条件或运行时变量。静态检查不能证明任意自然语言计数语义已被完整建模；本步用显式离散案例验证，保留人工确认。Prompt 与复盘风格、自愈调用和数据库 seed 按后续阶段交付。

## 已执行验证

全部命令在项目根目录的 PowerShell 7 中执行；开发环境脚本将缓存、临时文件和构建产物定向到工作区。

| 命令/检查 | 实际结果 |
| --- | --- |
| `. ./scripts/Enter-Dev.ps1` 后 `uv run --locked pytest backend/tests/test_fsm_validation.py -q` | 136 项通过 |
| `pwsh -NoProfile -File ./scripts/Check.ps1` | 退出码 0；锁定依赖同步成功；Ruff 通过，9 个 Python 文件格式通过；后端 138 项通过；TypeScript 通过；前端 6 项通过；Vite 生产构建成功 |
| `git diff --check` | 通过 |

实现中初次 Ruff 检查发现两行超长，已调整格式并在完整检查中复验通过。测试编写代理只负责专项测试文件，未并发运行 pytest；全部测试由主代理顺序执行，避免共享临时目录竞争。

## 独立 Review

独立代理 `step2_contract_review` 未参与实现或测试编写，只读审查本轮全部代码、测试、TypeScript 契约、README 和本记录，结论通过，无阻断问题。额外通过 PowerShell 7 开发环境中的 `uv run --locked python` 执行独立检查：

- 穷举 4,096 种三节点、双事件图，以独立的入边判定和传递闭包算法核对阻断错误、不可达 Warning 及 `can_confirm`，全部一致。
- 5,000 状态长链通过，迭代图遍历不受递归深度限制。
- JSON 报告字段及只读派生 `can_confirm` 与 TypeScript 契约一致；修改原始输入字典不会改变校验后的模型。
- `git diff --check` 通过；没有额外收紧部分转移表、终态出边等合法边界，也没有越界实现后续业务。

**最终结论：第 2 步验收与独立 Review 通过。** 项目实施计划与上级交付副本同步，准备仅提交本阶段代码、测试与文档。后续实际人工确认、推演、LLM、SQLite、Docker 与上线验收仍未执行，基础页面维持第 1 步展示。
