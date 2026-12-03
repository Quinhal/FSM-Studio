# React Flow 状态图导出审查

日期：2026-12-03

## 交付内容

- 在状态图操作区新增 React Flow JSON、可编辑 SVG 和 PNG 下载。
- JSON 文件包含格式版本、模型标识、完整 FSM 文档、节点当前位置和尺寸、边标签与 lane、当前视口及当前状态，可供后续导入 React Flow。
- SVG 以独立矢量元素保存节点、文字、边线、箭头和状态高亮，可在矢量编辑工具中继续编辑。PNG 从同一 SVG 渲染，导出完整状态图，不受当前缩放区域裁切。
- 三种格式共用一个浏览器下载限额：成功下载后 60 秒内不可再次下载；导出失败不占用冷却。按钮禁用并显示剩余时间，跨标签页通过浏览器锁和存储共享限制。
- 倒计时仅作视觉提示，不会每秒触发屏幕阅读器播报；成功、失败或被限流时使用单一状态区播报结果。

## 验证

- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend run test -- --run`：6 个测试文件、65 项通过。
- `npm --prefix frontend run build`：通过；仅保留上游 React compiler directive 非阻断提示。
- `npm --prefix frontend run test:e2e -- --grep '导出 React Flow JSON'`：Chromium 浏览器端到端下载通过，核对 JSON 模型/节点/边、SVG 矢量元素和中文标签、PNG 文件签名及冷却行为。
- `git diff --check`：通过。

未运行本地 Docker。SVG 是独立矢量文件，JSON 是原生 React Flow 数据；如目标编辑器要求特定扩展名或导入包装，可在此导出格式上再适配。
