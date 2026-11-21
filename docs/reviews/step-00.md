# 文档准备自检记录

日期：2026-11-21。

## 范围

整理独立项目目录下的 `实施计划.md`。本文是文档准备自检，不代表后续工程、Docker 或服务器部署已验证。

## 已整理内容

- 八阶段目标、预计文件和可执行验证；每阶段 Review、修复复测、记录和 Git 提交流程。
- Dagre、会话/模型/确认 API、三个演示 seed、服务端单步与 Undo、预期轨迹版本和有效分支。
- 标签/描述放宽、不可达环 Warning、Agent 3 异步 JSON、Nginx 90 秒总耗时覆盖。
- API 640m、Web 128m；本地与生产环境文件、Cookie Secure 开关、SQLite 数据卷。
- Bash/LF 服务器脚本、本地 .NET 压缩、流关闭后校验与删除中间 tar、上传加载及备份回滚。

## 自检与限制

- 已按用户已确认意见核对章节间约定，并将未执行阶段标明。
- 已用 PowerShell 的 `System.Management.Automation.Language.Parser.ParseInput` 解析文档内三个 PowerShell 代码块，均无语法错误；确认八个阶段标题齐全。
- 已搜索接口、90 秒代理超时、GZipStream、清理命令、640m/128m、Cookie 和预期轨迹版本，确认关键修订存在；旧服务器 `.ps1` 和旧推演路径未残留。
- 独立审查者 `step1_independent_review` 已审查并指出发布覆盖旧配置与 Bash 语法检查命令问题；修订后的独立复核通过，无遗留阻断项。
- 发布改为独立 `/opt/fsm/releases/<tag>`，新上传不覆盖 active 配置；更新前使用旧发布配置备份，固定 Compose 项目 `fsm` 和显式卷 `fsm_data`，验证通过后切换 `current`，保留旧目录用于回滚。
- 将 `bash -n` 通配符调用改为逐文件循环，避免仅检查第一个脚本。
- 未运行 Docker、上传、服务器脚本或部署验收；这些命令属于后续阶段方案。
- 主代理已同步上级计划副本并核对 SHA-256 一致；`work.md` 与父目录业务原文哈希也一致。Git 使用独立的文档准备提交。
