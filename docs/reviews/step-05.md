# 第 5 步：前后端联调与端到端验收

日期：2026-11-21。

## 交付范围

- Playwright 1.65.1 固定依赖、配置、10个浏览器场景与共享断言；串行运行、零自动重试，禁止遗留`test.only`。
- `scripts/Test-E2E.ps1`同步Python锁定依赖、类型检查、生产前端构建、独立端口与运行目录、临时TLS证书、健康检查、浏览器运行及进程树清理；`Install-E2E.ps1`安装浏览器到项目缓存。
- `scripts/e2e-web.mjs`以HTTP/HTTPS托管实际构建，真实转发`/api/`；`e2e-health.mjs`只信任本轮证书并检查HTTPS健康。
- `backend/tests/e2e_server.py`在回环地址启动HTTP会话API、Secure-cookie API与兼容provider。两份SQLite独立；Settings显式固定，不使用用户`.env`、真实密钥或开发数据。
- `e2e_provider.py`通过真实HTTP接收AgentService请求，验证dummy Bearer；可控合法模型、自愈、持续无效、无效输入、超时、Warning与迟到复盘。复盘内容从后端实际发送的轨迹快照派生。
- 测试控制接口仅存在于测试目录，生产API没有新增测试钩子。本步没有修改应用业务代码，没有开始Docker/Nginx实现。

## 最终验证

| 检查 | 实际结果 |
| --- | --- |
| `pwsh -NoProfile -File ./scripts/Check.ps1` | Ruff及33个Python文件格式通过；后端255项、前端53项、TypeScript与生产构建通过。随后鉴权负例补齐后，后端全量再次通过257项，Ruff再次通过 |
| `$env:FSM_E2E_BROWSER_CHANNEL='chrome'; npm --prefix frontend run test:e2e` | 最终10项通过，0跳过、0失败、0 flaky，16.8秒；运行前重新类型检查和生产构建成功 |
| PowerShell语法 / Node语法 | 两份`.ps1` AST解析无错误，两个`.mjs`的`node --check`通过 |
| 结束后资源检查 | 18765–18769五个端口均可重新独占监听；API/Web错误日志为空，没有终止已有开发服务 |
| 差异与交付副本 | `git diff --check`通过；项目与父目录实施计划按SHA-256检查一致 |

最终报告：`.artifacts/e2e/20261121-124036-9871cade/report/index.html`；结构化结果`results.json`的SHA-256为`0b4666f71a1cc4c3b1c944c5eb0dbe7207ae5a4dcc3f93574d289f8ded3eeed4`。截图、运行日志和构建保留于同一运行目录，SQLite和证书在对应`.tmp/e2e/`目录，均不提交Git。

实际浏览器为本机 **Chrome 158.0.8127.37**，Playwright配置通道`chrome`，报告项目名/引擎名为`chromium`；注解保存实际版本。首次尝试下载Playwright匹配Chromium因连接重置及DNS错误未完成，因此不宣称固定Chromium已验收。Windows沙箱最初拒绝Playwright子进程（`spawn EPERM`），经允许启动测试进程后执行通过。

保留Vite/Rolldown的上游`react-compiler-runtime`模块指令`use no memo`提示，构建退出码0；运行环境还输出npm继承配置`global-ignore-file`及`NO_COLOR/FORCE_COLOR`提示，未通过修改全局配置掩盖。应用浏览器未捕获异常。

## 场景与证据

1. HTTP登录实际写入HttpOnly、SameSite=Lax、Path=/api、Secure=false Cookie；会话接口可用。三个经典案例均先确认再推演；桌面及390px视口操作通过，无页面横向溢出。
2. 自然语言原文进入后端provider；部分修订保留一项歧义，再提交全部澄清生成v3。未确认创建推演返回409，新版本仍需显式确认。
3. 后端生成trace_id及模型版本绑定。两次密码错误后Undo，再正确密码生成新分支；废弃节点不出现在有效路径。未知事件REJECTED且状态不变，Undo可撤销该事件。
4. 每次断言均读取真实后端轨迹，比较完整JSON；按真实模型版本映射中文标签，逐项核对UI步骤序号、source→target、event及通过/拦截状态。当前状态、React Flow高亮和UI一致，刷新后恢复同一有效路径。
5. 点击复盘才有Agent3调用，响应为JSON；provider收到的完整快照与后端轨迹逐字段相等，仅有有效分支。实际非法事件解释包含状态保持不变。推演改变后清除复盘；确定性gate证明迟到响应被丢弃。
6. 伪代码按文本透传，静态错误触发一次temp=0修复；两次无效输出返回502、无落库，业务拒绝返回422、无落库，显式重新提交成功。此测试不评价外部模型的代码理解质量。
7. 真实TCP上游延迟触发504；加载期间输入禁用，错误后解锁且不自动重放；后续显式重试成功。不可达有入边环只警告，仍可确认与推演。
8. 第二HTTP客户端推进使页面版本过期；页面写请求收到409后只读取实际轨迹，没有重复发送事件。第二客户端撤销服务器会话，而浏览器保留原Cookie，下一请求401清空界面；重登恢复保存轨迹，主动退出删除本地选择。
9. HTTPS真实TLS代理对应独立Secure-cookie API，Cookie含Secure与HttpOnly，刷新后仍能认证。浏览器仅在一次性测试上下文接受临时证书；没有改变系统信任库。
10. 浏览器请求限于应用origin，不携带上游Authorization；JS构建、浏览器请求和存储未包含dummy key，document.cookie不能读取HttpOnly会话。provider缺少或错误Bearer返回401且不记录为有效调用。

截图位于最终运行目录的`results/`：`desktop-case.png`、`mobile-graph.png`、`branch-review.png`。人工查看桌面分支复盘图与移动图，图、当前状态、轨迹及复盘一致；页面全屏截图可能保留自动化操作带来的键盘跳转焦点入口。

## 独立 Review 与修复

由未参与本步实现的`step2_contract_review`只读检查完整阶段差异、测试真实性、计划覆盖、隔离边界、脚本清理和报告，结论：**通过，无阻断项**。测试实现与启动脚本分开实现并交叉检查，独立Review另行完成。

实施及审查中处理：

- 子进程清理异常可能跳过后续进程：逐个捕获异常、继续清理、检查退出等待结果，最外层始终恢复工作目录。
- 自动清理产物目录的边界：PowerShell检查运行目录仍在项目内且不穿越链接；Playwright解析真实产物路径，拒绝项目`.artifacts/e2e`外目录。
- 300ms延迟存在慢机器时序风险：改为provider gate，先确认请求抵达，再完成前进，最后显式释放复盘；场景切换释放旧gate。
- Windows沙箱内Schannel TLS探测失败：改用Node只信任本轮证书的探测，保留TLS主机名校验。
- Review建议加强轨迹渲染证据：从只对步骤数量增加逐项真实版本标签/事件/状态比较。
- Review建议加强上游鉴权证据：provider验证固定测试Bearer，并增加缺失与错误凭据负例。

上述最终改动后，全量后端257项和E2E10项均再次通过。首次E2E10项通过发生在部分断言补强前；本记录采用最后一轮结果。

## 验收边界

第5步本地前后端联调与端到端套件验收通过。生产前端、真实API、SQLite、Cookie、确定性引擎和Agent传输已贯通；模型内容由可控测试provider提供。外部LLM尚无凭据，服务商差异、真实输出语义与质量仍待验证，不能据此宣称生产AI验收完成。

本步测试代理是Node，未验证Nginx配置、Docker资源边界、容器持久化或2C2G上线。这些仍按第6–8步实施。测试中缩短的调用时限仅存在于fixture，生产时限与并发限制未变。
