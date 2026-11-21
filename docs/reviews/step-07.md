# 第7步：远程容器验证与压缩发布归档

日期2026-11-21。按最新授权本地不运行Docker；所有docker build/save/load/inspect在120.55.181.240执行。

## 验证结果

- 第6步隔离容器健康/资源/重启轨迹验证通过后，服务器docker save导出两已验镜像，tar217043456字节，SHA-256 `9cfc941f6298d0f53879b044b9fcac0a2ab11062d255cbf7530cf4fcf0469dda`。
- SFTP下载到项目.artifacts，独立核对tar哈希相同。`pwsh -NoProfile -File scripts/Compress-Release.ps1 -TarPath .artifacts/fsm-20261121-01.tar`通过，使用原生.NET GZipStream二进制复制，嵌套finally释放所有流后写SHA并删除本轮tar。未调用gzip命令。
- 产物`fsm-20261121-01.tar.gz`，80303347字节（约76.6MiB），SHA-256 `1aaa8fe2c39213418ce0f527a156191f1d0e0abc6af716084872489809959013`。
- 重新上传服务器并sha256sum --check通过，docker load --input归档成功；API/Web镜像ID与第6步已验镜像完全一致、linux/amd64。远端原中间tar在路径核验和加载通过后删除；本地tar也确认已删除。
- `Test-ReleaseArchive.ps1`真实随机二进制往返、hash、流关闭、成功清理、KeepSource、拒绝覆盖与失败保留通过。脚本AST与git diff --check通过。
- `.artifacts/fsm-20261121-01.release.json`记录镜像ID/平台/哈希和本地无Docker。归档、配置、缓存均不入Git。

## 独立Review

deployment_review_final审查原生准备、压缩与流释放逻辑通过；不将旧Build-Release.ps1/Test-Containers.ps1的本地Docker路径当本轮执行证据。两脚本保留备用，本轮未运行。服务器输出与归档实际文件复核通过后完成本步提交。

## 边界

发布包可加载且对应验收镜像；正式新发布目录启动、公网浏览器、备份恢复与失败回退属于第8步。真实LLM仍无配置，不宣称AI内容验收。
