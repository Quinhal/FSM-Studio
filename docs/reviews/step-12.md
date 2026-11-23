# 浅色版本服务器发布与公网验收

日期：2026-11-23（UTC+8）。用户明确批准部署第11步浅色方案。应用源码提交`9daca16`，新发布`20261123-01`，原发布`20261122-02`保留。访问地址：http://120.55.181.240:8080/ 。本轮本地未运行Docker。

## 构建与发布

- 本地PowerShell 7先执行`Enter-Dev.ps1`，以原生Node执行`npm --prefix frontend run build -- --outDir <工作区Web输入目录>`。TypeScript和构建通过，7个输入的长度及SHA-256记录在构建清单。上游Vite/Rolldown非阻断警告保留。
- 临时Dockerfile从既有`Dockerfile.remote`的Web阶段提取，只修改输入路径，保留Nginx配置、UID10001、健康检查等。避免legacy builder顺序访问API阶段；没有前端服务器编译或重新安装后端依赖。
- 服务器Web构建使用不可变Nginx image ID，明确限制`--memory=512m --memory-swap=512m --cpu-quota=150000 --cpu-period=100000 --network=none --pull=false`。构建期间旧服务继续运行。
- 首次SFTP将普通构建文件设为0600，非root `nginx -t`因此拒绝读取，构建中止。将这些不含秘密的文件改为0644、Web目录改为0755后重新构建通过；父构建目录仍0700。首轮未执行API retag、镜像导出或发布，未影响线上；没有放宽生产环境文件权限。
- Web新镜像：`sha256:c42ffc9e7d182f74cf21daaa55330f3b97240d7ccdff08cc8b5b2dca58187b20`。API复用原镜像`sha256:e259ea12b595045715d291229f10fd98048a48a41c65b11a0f84eb292f230867`，只在服务器添加新tag；新旧API内容相同，旧API/Web标签不变。
- 双镜像服务器`docker save`导出，下载后校验tar SHA-256。本地`Compress-Release.ps1`使用原生.NET GZipStream，将532178432字节压到206065345字节；流全部释放、校验成功后删除中间tar。归档SHA-256：`2894335bde0aa10f540f21d19344c74b810613dbb2ec20b23cdcb4292ecd3d0a`。
- 本地`.env.prod`与原服务器文件预先核对哈希一致，随后只变更`APP_IMAGE_API`和`APP_IMAGE_WEB`两个标签；口令、会话密钥、DeepSeek配置、端口均不变。
- 通过既有`Upload.ps1`和固定SSH主机指纹上传不可变新目录。上传报告`passed`、`remote_exit_code=0`。发布脚本停Web/API写入、创建SQLite快照、先启动API再启动Web、校验后原子切换`current`；本次存在正常短暂停机，没有重新初始化数据卷。

## 服务器与数据验收

- `server-start.sh`成功后单独执行`verify.sh`，浏览器验收后再次通过。新current为`/opt/fsm/releases/20261123-01`，previous为`20261122-02`。
- API实际640MiB/1.5CPU，Web128MiB/0.5CPU，UID10001、只读根、单Uvicorn worker；SQLite仍为`fsm_data:/data`。两个容器healthy、OOMKilled=false。
- 最终空闲时API约41.75MiB、Web3.711MiB；宿主机可见1670MiB、available约1174MiB、无swap。以上为验收后的实际快照，不宣称测得调用期间峰值或压力容量。
- 发布前快照`/opt/fsm/backups/20261123T105846Z-20261122-02-2e1f04f6341243d9b930309ed996725c.sqlite3`，98304字节，schema1，8模型/13版本/31轨迹/55审计节点；SHA-256为`5f07ad7551caa35d3a3244472cb87103bf7604c356be2c3ea7b9a23a330483ed`。脚本校验一致性、外键、schema及导出哈希，快照与新发布`.env.prod`均0600。
- 部署前通过公网读取既有真实Agent模型与轨迹，部署后及浏览器验收后再次读取，完整JSON逐字段一致。没有为了检查数据而恢复快照或删除数据。
- 公网`/api/health`返回200及`ok/fsm-api`。首页与4个实际CSS/JS文件SHA-256全部匹配本地构建清单，首页`no-cache`、哈希资源immutable，证明服务的是本次浅色资产。

## 公网浏览器验收

新增`frontend/tests/deployment.spec.ts`浅色断言，实际检查`color-scheme: light`、灰白背景、靛蓝按钮、青绿当前节点/文字、SVG连线与箭头；刷新后再次检查，390px手机视口核对无横溢和放大按钮实际增加节点尺寸。TypeScript检查通过。

按README部署浏览器命令设置`FSM_DEPLOY_ACCESS_MODE=public`、`FSM_DEPLOY_LIVE_LLM=true`、Chrome通道，仅选择`部署三案例|真实三`：**2通过，0失败/跳过/flaky，11.8秒，无重试**。

1. 登录锁定、智能门禁、交通信号灯：模型读取、推演、图高亮与真实后端轨迹一致；非法事件拦截、Undo、刷新恢复和移动端缩放通过。已有经典案例已确认，本轮复用原确认版本。
2. 真实DeepSeek三个Agent：伪代码建模→修订→显式确认→前进→非法事件→Undo→新分支→复盘→刷新通过。Agent 2保留原状态/事件ID及转移规则。Agent 3绑定真实trace `184112ea10cd44f5901914d246f5f8c5`、轨迹版本5、模型版本`81f003a45c474ffa87e5b371b194bc32`；文本准确描述红→绿→黄，黄灯未知事件REJECTED且状态不变，未加入已撤销分支，并说明没有完成整个循环。

浏览器直接访问公网Nginx/API，没有SSH隧道或响应替换。截图在登录后保存，关闭HTML、trace和video，6个产物未发现真实应用口令、会话密钥或LLM密钥。独立验收代理目视桌面、真实复盘、移动放大截图无阻断。

## Review、范围与证据

独立代理`light_deploy_review`分阶段审查发布约束、实际构建输入/脚本/权限修正、归档与部署证据、生产资源、持久化比较、浏览器测试和最终文档；阻断问题为0。公网验收由另一代理`light_public_acceptance`执行并核对复盘，未参与镜像构建/服务器部署。

本次沿用第11步已验证的应用代码与后端镜像，没有重复宣称执行291/53/11项全套回归；本轮实际重跑类型检查、生产构建、服务器校验、公网资产/原数据核对和两个部署浏览器场景。没有重新演练回滚恢复，旧版本、备份和既有回滚入口保留。HTTP演示入口与Cookie配置不变；浏览器覆盖Chrome，不是跨浏览器或全量无障碍认证。手机全图默认缩放后文字偏小，可放大或展开文字规则。

证据均在项目忽略目录：

- `.artifacts/light-deploy/`：`preflight.log`、`build-manifest.json`、`build.log`（首轮失败）、`build-fixed.log`、`archive.json`、`config-change.json`、`upload.log`、`verify.log`、`final-status.log`、`public-integrity.json`；构建输入与原数据比较记录同目录保存。
- `.artifacts/upload-20261123-01-20261123-105748.json`：上传和远端退出码，SHA-256 `101DFBB12EC735707F479DF499161BCE22A66236ED47EA8047236341F874893E`。
- `.artifacts/deployment-browser/light-release-20261123-01/results.json`：浏览器报告，SHA-256 `966C2F3DF6EE84EF098CC5E16C38E51CCA8CAADE8528325DC26961C847188312`，同目录`results/`为截图。
- `.artifacts/fsm-20261123-01.tar.gz`及sidecar：已校验归档，不提交Git。

Git提交仅包括新增部署验收断言、README、本文和实施计划；父目录计划副本同步。真实环境文件、秘密、数据库、镜像和测试产物不入库。
