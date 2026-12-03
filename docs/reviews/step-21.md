# 状态图可读性修复审查

日期：2026-12-03

## 变更范围

- `frontend/src/graph/layout.ts`：六个以上状态采用稳定网格布局，保留已拖动节点位置；边标签按实际节点位置选择不重叠或最少重叠的 lane；中文标签尺寸统一用于路由和 `graphBounds`；自环 lane 设置上限，避免极端流程把画布无限撑高。
- `frontend/src/components/StateGraph.tsx`：将布局位置传给边路由，标签使用 13px 粗体、白底和边框。
- `frontend/src/components/StateGraph.css`：画布高度调整为桌面 520px、中屏 460px、移动端 420px。
- `frontend/src/graph/layout.test.ts`：增加密集节点、不重叠边标签和长中文标签回归覆盖。

## 独立 Review

独立 reviewer 检查了 dense grid、中文标签尺寸、lane fallback、旧 `routeTransitions(transitions)` 调用兼容性及极端自环上限，结论为通过，无阻断问题。残余风险是复杂业务边路径可能视觉交叉，但不影响节点、标签和交互功能；当前业务案例已通过浏览器验收。

## 验证

- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend run test -- --run`：5 个文件、59 项通过。
- `npm --prefix frontend run build`：通过；仅保留上游 React compiler directive 非阻断提示。
- `npm --prefix frontend run test:e2e`：13 项通过，覆盖经典案例、复杂流程、确认、推演、Undo、删除、异常恢复、HTTPS Cookie、历史版本回退和移动端宽度。
- `git diff --check`：通过。

未运行本地 Docker。
