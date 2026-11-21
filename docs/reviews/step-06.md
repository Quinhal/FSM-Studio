# 第6步：容器封装与实际低内存验收

日期：2026-11-21。最新授权：本地不运行Docker；在重置后的120.55.181.240安装Docker并部署。

## 实际实现与验证

- 服务器Alibaba Cloud Linux4.0.7，2核，系统可见1670MiB，x86_64；发行版仓库安装Docker24.0.9/Compose2.26.1，服务启用。SSH重置后重新记录新key，旧key与备份按用户要求删除；未把SSH密码写入源码。
- 本地原生前端构建成功，uv.lock导出及18个Linux CPython312 wheel哈希校验通过。PIP_NO_INDEX与Windows沙箱0700临时目录阻止的首轮下载均未忽略错误，调整当前进程网络设置并允许进程执行后完整重跑成功。
- 服务器官方Hub连接超时，加速源大层不完整；已停止本轮拉取。使用本地纯HTTPS官方Registry文件传输，逐manifest/config/blob/diff_id验证；服务器加载后imageID精确对应官方config。没有在本地安装或运行Docker。
- 独立Dockerfile.remote以512MiB/无额外swap/1.5CPU/无网络串行封装；没有Node阶段，没有sdist编译。两镜像linux/amd64：API `sha256:d5343d5dfbfc72f4abb4a27936c3fbb741cbb3f8d1dbe4251d0d57dada3a5e70`；Web `sha256:951e75c446d421f0d525cfbd57f37f06960b6c8fd76eee26f09504bf999a5ff7`。
- Nginx镜像内`nginx -t`成功，wget实际存在。服务器Compose config通过；隔离项目fsm-acceptance与独立卷fsm_acceptance_20261121运行两镜像，正式fsm_data未触碰。
- 真实同源HTTP：登录Cookie→三seed→确认交通灯→前进绿灯→未知事件REJECTED→Undo→新分支黄灯→GET完整一致。两个容器重启后再次登录，trace JSON逐字段一致；trace_id `6b24f9714b664859be8b5ff4f29f83b3`。
- 实际inspect：API memory671088640/cpu1500000000，Web memory134217728/cpu500000000；均UID10001:10001、read-only、healthy、OOMKilled=false。stats API40.35MiB/Web1.953MiB；宿主机available1166MiB。运行上限合计768MiB，对1670MiB宿主机预留约902MiB。
- 隔离验收结束仅down容器/网络，未删测试卷，不创建或删除正式数据卷。初次尝试docker cp到只读容器被拒绝，改为exec通过参数传脚本和stdin读trace完成复验，保持只读配置不放宽。
- 本地完整检查：全工作区后端270项、前端53项通过；其中9项属于提前实现的第8步SQLite运维测试，不纳本步提交，第6步提交本身对应261项后端测试；类型检查、生产构建、Ruff通过。部署SQLite9项与基础镜像传输4项包含在270内。压缩独立自检通过。Vite上游use-no-memo与Docker legacy弃用提示保留。

证据：`.artifacts/server-preflight.json`、`server-api-build.log`、`server-web-build.log`、`server-isolated-trace.json`、`base-images-official.json`、`base-images/20261121-134510-1fa0b0e1/transport.json`、`release-inputs/manifest.json`。全部忽略不提交。

## 独立Review

由未参与实现的deployment_review_final只读审查：容器配置、安装脚本、remote builder、官方镜像传输边界通过。指出legacy builder可能执行无关Node阶段，已采用独立Dockerfile.remote消除；不把源码review替代运行验证。根补齐上述真实证据后提交阶段文件。

## 边界

本步证明服务器封装、资源、健康、确定性API和容器持久化；公网浏览器、正式压缩发布、备份回滚属于第7–8步。没有真实LLM凭据，外部模型质量仍待验证。HTTP演示不等同HTTPS正式业务上线。
