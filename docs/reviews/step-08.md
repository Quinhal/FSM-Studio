# 第8步：服务器发布与运维验收

日期2026-11-21。服务器120.55.181.240；本地未运行Docker。当前发布20261121-03。

## 已通过的实现与实际验证

- Upload.ps1/ssh_transport.py读取指定密码文件，严格pinned主机key，无自动信任/绕过；只上传归档、Compose、.env.prod和7个运维文件，新tag不可覆盖，目录0700、env0600、代码0644。已实际完成01/02/03三次上传与启动，所有报告remote_exit_code=0。密码与口令不入Git，最终保留的部署验收报告已完成凭据检查（HTML报告修复见下文）。
- 首次创建固定fsm_data；之后新发布与回滚使用同一卷。Compose项目名始终fsm，current原子切换，历史发布目录不覆盖。Docker只在服务器运行。
- Bash语法与非法release/backup路径拒绝在服务器实测通过。工具容器128MiB/UID10001/无网络，标准库SQLite检查、备份、恢复，不要求宿主机PowerShell、Python或jq。
- 正式Nginx→FastAPI同源健康200，登录/确认/前进/REJECTED/Undo/新分支后，API+Web重启仍读取原trace `afe21ac9820a43179f6cf9643fb24ba5`完全一致。
- 一致性SQLite快照含WAL提交；integrity/foreign_keys/schema及SHA检查通过。首次生产备份61440字节，schema1，含3模型、3版本、1轨迹、3审计节点。
- 真实双向回滚03→02→03通过，原trace逐字段不变。
- 显式时间点恢复演练：先备份，再创建额外测试轨迹；rollback --restore后原轨迹仍在、额外轨迹不在活动库，演练新增数据保留在恢复前应急快照中。恢复未覆盖历史发布或删除卷。
- 使用独立failure-drill目录和故意不合法的SESSION_TTL_SECONDS=1触发API启动失败，验证自动回到旧03，current不改变，数据仍可读。失败发布及其备份保留供审查，不用作运行版本。
- 真实服务器浏览器通过SSH临时隧道：2测试通过、0跳过、0flaky，首次4.8秒，全部恢复演练后最终03复测4.2秒，Chrome158；三经典案例、显式确认、逐项轨迹/图高亮、非法事件Undo、刷新恢复、390px移动视口、缺LLM时503负例通过。登录密码和Cookie不录trace，截图仅登录后保存。
- 安全组放行后，2026-11-21 22:49（UTC+8）从本机直接访问公网`http://120.55.181.240:8080`：首页与`/api/health`均HTTP200，health为`ok/fsm-api`，首页包含真实应用入口。健康检查使用`-NoProxy`，浏览器进程清空HTTP/HTTPS/ALL_PROXY，未使用SSH隧道。
- 公网Chrome158浏览器2项通过，0跳过、0失败、0flaky；首次4.110秒，报告隐私修复后最终复测3.912秒。报告metadata为`accessMode=public`、origin=`http://120.55.181.240:8080`。覆盖三案例、已确认版本推演、真实API与每条页面轨迹一致、React Flow高亮、非法事件Undo、刷新恢复、390px移动布局和HTTP Cookie。案例在先前验收中已确认，本轮复用该版本；未将其描述为重复完成确认门禁。
- 公网第2项是LLM缺配置的负例：建模与复盘均503且不落库、不产生复盘，不代表外部模型成功联调。首次浏览器启动遇沙箱`spawn EPERM`，允许隔离测试进程启动后通过；未修改服务器应用或资源限制。
- 公网验收后只读复核服务器：current仍为20261121-03，两容器healthy、UID10001、只读根、OOMKilled=false；API/Web实际内存限制640/128MiB，占用40.88/1.961MiB，宿主机available1189MiB。

## 独立Review与发现修复

由未参与实现的deployment_review_final检查源码、包/镜像哈希、浏览器报告及运维证据。实现阶段发现并修复：

1. Bash在$(...)中不保证errexit，路径检查可能最终printf返回成功：fail统一exit，真实负例拒绝通过。
2. docker load可能覆盖旧image tag：加载前捕获旧ID，部分加载失败或tag变更后恢复旧映射并中止。
3. docker -i / Compose默认交互可能吞掉SSH bash-s后续stdin：数据库仅restore保留-i；其余</dev/null；Web检查exec同时--interactive=false。修复按新不可变版本02/03发布，未修改原01/02目录；最后两项哨兵输出均成功。
4. Windows fsync只读fd不兼容：快照用r+b同步，9项真实SQLite单测通过。
5. 公网补充Review由未参与实现的public_deployment_review执行，发现关闭trace仍不足以阻止HTML reporter保存成功`fill`步骤的口令参数。已从部署配置移除HTML reporter，只保留list和JSON；按核验路径删除本任务三份历史HTML报告，保留JSON和截图。修复后公网重跑2项通过，类型检查通过；扫描剩余20个部署产物，没有HTML报告，未出现实际SSH密码、应用口令、会话密钥或LLM密钥。该检查不输出任何凭据值，结果留于忽略目录。

完整本地回归后端270项、前端53项，TypeScript/构建/Ruff通过；部署Playwright在隧道与公网各2项通过。公网验收单独记为public模式，不将先前隧道结果充作公网证据。

最终独立Review通过，无遗留阻断项；公网结果、修复后的报告、运维演练、归档哈希和15个阶段文件已复核。真实LLM成功联调仍保留为待验项。

## 证据与当前限制

- `.artifacts/upload-20261121-01-*.json`、02、03：实际上传与远程退出记录。
- `.artifacts/deployment-browser/tunnel-20261121-03-final/`（另保留02首次报告）：报告、桌面/移动/未配置LLM截图；metadata明确ssh-tunnel。
- `.artifacts/server-deployment-drill.log`、`server-production-trace.json`、`server-final-status.txt`：服务器演练和最终状态（已下载核对）。
- `.artifacts/deployment-external-status.json`：安全组放行前的外部访问超时历史记录。
- `.artifacts/public-health-20261121.json`、`server-public-postcheck.txt`：放行后的公网HTTP200及服务器只读状态。
- `.artifacts/deployment-browser/public-final-20261121-145453/`：最终公网JSON报告及桌面/移动/缺LLM截图，不生成HTML。`results.json` SHA-256：`2a72f3710092b64e224614015903e272b55a8b880c0bb9e703dcacd078016cce`。首次公网结果`public-20261121-144943/results.json`另行保留，但包含口令步骤的HTML已删除。
- `.artifacts/deployment-report-secret-check.json`：修复后的部署产物凭据检查，只记录布尔结果、文件数和报告哈希。

**第8步服务器发布、恢复演练、公网健康与浏览器验收通过；真实LLM成功联调仍待凭据，不宣称全部AI功能已上线验收。**

公网访问历史：此前TCP8080超时，服务器本机健康正常；用户随后确认安全组已放行TCP8080，本轮直接公网HTTP与public模式浏览器均通过，原外部访问阻断已解除。端口80与HTTPS不属于本轮8080 HTTP演示验收。

真实LLM：没有LLM_API_KEY/LLM_MODEL，建模、修订、复盘不会调用外部模型；当前仅经典案例与确定性推演可用。需要提供商配置后实际验证三个Agent。HTTP公网IP方案是非敏感演示，HTTPS/域名仍未配置。
