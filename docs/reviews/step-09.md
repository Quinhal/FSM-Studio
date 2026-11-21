# 第9步：LLM配置与Responses协议兼容

日期2026-11-21。用户提供服务地址、密钥及模型gpt-6.1-sol，授权写入程序配置。

## 实施

- 将LLM_BASE_URL=https://api.xingchiapi.com/v1、LLM_MODEL=gpt-6.1-sol及实际密钥写入Git忽略的.env与.env.prod；密钥不进入源码、示例、Git或验收输出。
- 首次04为同镜像配置发布，真实建模返回502。上游诊断表明/v1/chat/completions返回400 chat_completions_disabled，要求Responses API，不能将04标为大模型调用成功。
- 新增LLM_API_STYLE，默认chat_completions保持原兼容行为，responses显式选择/v1/responses；使用input/max_output_tokens、text.format JSON、store=false；解析assistant output_text/status，映射input/output usage为既有Token字段。超时、大小限制、一次自愈及JSON校验规则保持。
- .env.example只添加无密钥的协议选项；Compose注入LLM_API_STYLE。已配置环境选择responses。
- 05由服务器重新构建API镜像、Web复用相同内容；串行512MiB/离线无网络构建，本地只用.NET压缩镜像归档，不运行Docker。发布目录不可变，03/04及备份保留。

协议字段依据[官方Responses接口](https://developers.openai.com/api/reference/resources/responses/methods/create)与[JSON输出说明](https://developers.openai.com/api/docs/guides/structured-outputs)。这只证明标准协议适配依据，不证明第三方授权可用性。

## 验证与限制

- /v1/models真实200，模型列表含gpt-6.1-sol，说明凭据可读取模型目录。
- /v1/responses真实返回403 client_not_allowed：提供商只支持指定编程客户端，不允许此类脚本/SDK直接调用。没有伪装User-Agent或绕过提供商限制。
- 真实Agent1建模未成功；因上游拦截，Agent2修订与Agent3复盘不能认定通过。需要服务商开通自定义应用调用权限，或另提供允许应用直连的兼容地址/密钥。
- 新增7项测试覆盖Responses三Agent请求参数、JSON输出、usage映射、incomplete一次自愈、畸形输出拒绝与协议配置边界；原Chat29项兼容测试通过。全量后端277项、前端53项、类型检查/构建/Ruff通过。

05发布已通过服务器健康和资源校验，current为/opt/fsm/releases/20261121-05；640/128MiB上限不变，host available1170MiB。运行时读取的api_style为responses，key_configured=true，实际服务器上游请求也是403 client_not_allowed。公网三案例/图/轨迹/Undo/刷新/移动端浏览器复测1项通过（3.1秒），明确不运行原未配置LLM的503负例。

脱敏证据在.artifacts/provider-permission-check.json、real-llm-acceptance.json（04旧接口失败）、real-llm-acceptance-05.json（05上游权限失败）、llm-runtime-check-05.txt、deployment-browser/public-llm-config-05/及upload-20261121-04/05报告，均忽略不入库。配置成功与真实调用成功分别记录，禁止宣称三个Agent已实测成功。

## Review

未参与实现的llm_config_review已独立审查协议分支和秘密隔离，复跑36项协议/Agent测试通过。最终05部署、归档哈希、运行时配置布尔检查、403/502失败证据、公网浏览器与文档已独立复核通过，无代码阻断。8个阶段文件排除实际环境配置，密钥不纳入提交。
