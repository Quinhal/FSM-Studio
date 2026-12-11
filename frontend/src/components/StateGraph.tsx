import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  Background, BaseEdge, Controls, Handle, MarkerType, Position, ReactFlow,
  type AriaLabelConfig, type Edge, type EdgeProps, type Node, type NodeProps, type ReactFlowInstance,
} from '@xyflow/react'
import '@xyflow/react/style.css'
import type { FSMDocument, State } from '../types/fsm'
import { graphBounds, layoutStates, NODE_HEIGHT, NODE_WIDTH, routeTransitions, transitionPath } from '../graph/layout'
import { transitionNote } from '../graph/transitionNote'
import {
  buildReactFlowJson, convertSvgToPng, createEditableSvg, getGraphExportCooldownMs,
  graphExportBaseName, prepareGraphDownload, resolveGraphExportTheme,
  type ExportStateNode, type ExportTransitionEdge,
} from '../graph/export'
import './StateGraph.css'

type StateNode = Node<{ state: State; active: boolean }, 'state'>
type TransitionEdge = Edge<{ lane: number }, 'transition'>
export interface StateGraphProps {
  document: FSMDocument
  modelId: string
  currentState?: string
  lastTransition?: { source: string; event: string; target: string; status: string }
}

const labels = { initial: '初始状态', normal: '普通状态', terminal: '终态' }
const flowId = (id: string) => `state:${id}`
const ariaLabels: Partial<AriaLabelConfig> = {
  'controls.ariaLabel': '状态图缩放控制',
  'controls.zoomIn.ariaLabel': '放大状态图',
  'controls.zoomOut.ariaLabel': '缩小状态图',
  'controls.fitView.ariaLabel': '适应画布',
  'node.a11yDescription.default': '按回车选择节点，使用方向键移动节点；也可查看下方文字规则。',
  'node.a11yDescription.keyboardDisabled': '状态节点；文字规则列于画布下方。',
  'node.a11yDescription.ariaLiveMessage': ({ x, y }) => `节点位置：横坐标${Math.round(x)}，纵坐标${Math.round(y)}。`,
  'edge.a11yDescription.default': '状态转移，完整规则见下方文字表格。',
  'handle.ariaLabel': '状态转移连接点',
}

function StateNodeView({ data }: NodeProps<StateNode>) {
  return <div className={`fsm-node fsm-node--${data.state.type}${data.active ? ' fsm-node--active' : ''}`}>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <div className="fsm-node__meta">{labels[data.state.type]}{data.active ? ' · 当前' : ''}</div>
    <strong title={data.state.label}>{data.state.label}</strong>
    <span className="fsm-node__description" title={data.state.description}>{data.state.description || '—'}</span>
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>
}

function TransitionEdgeView(props: EdgeProps<TransitionEdge>) {
  const { path, labelX, labelY } = transitionPath(
    { x: props.sourceX, y: props.sourceY }, { x: props.targetX, y: props.targetY },
    props.source === props.target, props.data?.lane ?? 0,
  )
  return <BaseEdge path={path} labelX={labelX} labelY={labelY} id={props.id} markerEnd={props.markerEnd} style={props.style}
    label={props.label} labelStyle={{ fill: 'var(--text)', fontSize: 13, fontWeight: 600 }}
    labelBgStyle={{ fill: 'var(--panel)', fillOpacity: 0.98, stroke: 'var(--border)', strokeWidth: 1 }}
    labelBgPadding={[9, 6]} labelBgBorderRadius={6} />
}

const nodeTypes = { state: StateNodeView }
const edgeTypes = { transition: TransitionEdgeView }

function GraphCanvas({ document, modelId, currentState, lastTransition }: StateGraphProps) {
  const hintId = useId()
  const canvas = useRef<HTMLDivElement | null>(null)
  const instance = useRef<ReactFlowInstance<StateNode, TransitionEdge> | null>(null)
  const previousDocument = useRef(document)
  const fitFrame = useRef(0)
  const makeNodes = (previous: ReadonlyMap<string, { x: number; y: number }> = new Map()): StateNode[] =>
    layoutStates(document, previous).map(({ state, position }) => ({
      id: flowId(state.id), type: 'state', position, width: NODE_WIDTH, height: NODE_HEIGHT,
      data: { state, active: false }, deletable: false,
      ariaLabel: `${state.label}，${labels[state.type]}。${state.description}`,
    }))
  const [nodes, setNodes] = useState<StateNode[]>(() => makeNodes())
  const [exportCooldownMs, setExportCooldownMs] = useState(() => getGraphExportCooldownMs())
  const [exporting, setExporting] = useState(false)
  const [exportStatus, setExportStatus] = useState('')
  const bounds = useMemo(() => graphBounds(nodes.map((node) => ({ state: node.data.state, position: node.position })), document), [nodes, document])
  const latestBounds = useRef(bounds)
  latestBounds.current = bounds
  const fitDrawing = useCallback(() => {
    // React Flow 13 numeric padding is pixels, not a ratio. Use explicit units.
    void instance.current?.fitBounds(latestBounds.current, { padding: '32px', duration: 0 })
  }, [])
  const scheduleFit = useCallback(() => {
    cancelAnimationFrame(fitFrame.current)
    fitFrame.current = requestAnimationFrame(() => {
      fitFrame.current = requestAnimationFrame(fitDrawing)
    })
  }, [fitDrawing])
  useEffect(() => () => cancelAnimationFrame(fitFrame.current), [])
  useEffect(() => {
    const updateCooldown = () => setExportCooldownMs(getGraphExportCooldownMs())
    updateCooldown()
    const timer = window.setInterval(updateCooldown, 1000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    if (previousDocument.current === document) return
    previousDocument.current = document
    setNodes((existing) => makeNodes(new Map(existing.map((node) => [node.data.state.id, node.position]))))
    scheduleFit()
    // Document revisions retain current node positions. Runtime highlights don't relayout.
  }, [document])
  useEffect(() => {
    if (!canvas.current || typeof ResizeObserver === 'undefined') return
    let width = 0
    let height = 0
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return
      const size = entry.contentRect
      if (size.width <= 0 || size.height <= 0 || (size.width === width && size.height === height)) return
      width = size.width
      height = size.height
      // Allow React Flow's own observer to publish the new viewport dimensions first.
      scheduleFit()
    })
    observer.observe(canvas.current)
    return () => { observer.disconnect() }
  }, [scheduleFit])
  const visibleNodes = useMemo(() => nodes.map((node) => ({
    ...node, data: { ...node.data, active: node.data.state.id === currentState },
    ariaLabel: `${node.data.state.label}，${labels[node.data.state.type]}${node.data.state.id === currentState ? '，当前状态' : ''}。${node.data.state.description}`,
  })), [nodes, currentState])
  const edges = useMemo(() => {
    const eventLabels = new Map(document.events.map((event) => [event.id, event.label]))
    const positions = new Map(nodes.map((node) => [node.data.state.id, node.position]))
    return routeTransitions(document.transitions, positions, eventLabels).map(({ id, transition, lane }): TransitionEdge => {
      const active = lastTransition?.status === 'ACCEPTED'
        && lastTransition.source === transition.source && lastTransition.event === transition.event
        && lastTransition.target === transition.target
      return {
        id, source: flowId(transition.source), target: flowId(transition.target),
        type: 'transition', data: { lane }, label: eventLabels.get(transition.event) ?? transition.event,
        markerEnd: { type: MarkerType.ArrowClosed, color: active ? 'var(--graph-edge-active)' : 'var(--graph-edge)' },
        style: { stroke: active ? 'var(--graph-edge-active)' : 'var(--graph-edge)', strokeWidth: active ? 3 : 1.6 },
        focusable: false, selectable: false, deletable: false, reconnectable: false,
      }
    })
  }, [document, lastTransition, nodes])
  const stateLabels = new Map(document.states.map((state) => [state.id, state.label]))
  const eventLabels = new Map(document.events.map((event) => [event.id, event.label]))

  function relayout() {
    setNodes(makeNodes())
    scheduleFit()
  }

  async function exportGraph(format: 'json' | 'svg' | 'png') {
    if (exporting) return
    const initialCooldown = getGraphExportCooldownMs()
    if (initialCooldown > 0) {
      setExportCooldownMs(initialCooldown)
      setExportStatus(`下载受限：每 60 秒只能下载一个状态图文件，请 ${Math.ceil(initialCooldown / 1000)} 秒后再试。`)
      return
    }

    setExporting(true)
    setExportStatus('正在准备状态图文件…')
    try {
      const snapshot = instance.current?.toObject()
      const viewport = snapshot?.viewport ?? { x: 0, y: 0, zoom: 1 }
      const exportNodes = visibleNodes as ExportStateNode[]
      const exportEdges = edges as ExportTransitionEdge[]
      const baseName = graphExportBaseName(document.scene_name)
      const result = await prepareGraphDownload(async () => {
        if (format === 'json') {
          const data = buildReactFlowJson(document, modelId, exportNodes, exportEdges, viewport)
          return { blob: new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' }), fileName: `${baseName}.reactflow.json` }
        }
        const svg = createEditableSvg(document, exportNodes, exportEdges, resolveGraphExportTheme(), currentState)
        if (format === 'svg') {
          return { blob: new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }), fileName: `${baseName}.svg` }
        }
        return convertSvgToPng(svg, document.scene_name)
      })
      setExportCooldownMs(result.remainingMs)
      if (!result.downloaded) {
        setExportStatus(`下载受限：每 60 秒只能下载一个状态图文件，请 ${Math.ceil(result.remainingMs / 1000)} 秒后再试。`)
        return
      }
      setExportStatus('文件已生成。每 60 秒只能下载一个状态图文件。')
    } catch (error) {
      setExportStatus(error instanceof Error ? `导出失败：${error.message}` : '导出失败，请稍后重试。')
    } finally {
      setExporting(false)
    }
  }

  return <section className="state-graph" aria-label="状态图">
    <div className="state-graph__heading">
      <div className="state-graph__actions">
        <button type="button" className="secondary" onClick={relayout}>重新排版</button>
        <button type="button" className="secondary" onClick={fitDrawing}>适应画布</button>
        <button type="button" className="secondary" onClick={() => void exportGraph('json')} disabled={exportCooldownMs > 0 || exporting}>
          导出 React Flow JSON
        </button>
        <button type="button" className="secondary" onClick={() => void exportGraph('svg')} disabled={exportCooldownMs > 0 || exporting}>
          导出可编辑 SVG
        </button>
        <button type="button" className="secondary" onClick={() => void exportGraph('png')} disabled={exportCooldownMs > 0 || exporting}>
          导出 PNG
        </button>
      </div>
    </div>
    {exportCooldownMs > 0 && <p className="state-graph__export-cooldown">
      距离下次下载还需 {Math.ceil(exportCooldownMs / 1000)} 秒
    </p>}
    {exportStatus && <p className={`state-graph__export-status${exportStatus.startsWith('导出失败') ? ' is-error' : ''}`} role="status" aria-live="polite" aria-atomic="true">{exportStatus}</p>}
    <p id={hintId} className="state-graph__hint">拖动节点可调整位置，方向键也可移动选中的节点。青绿色粗线表示最近一次成功转移。</p>
    <div ref={canvas} className="state-graph__canvas" aria-describedby={hintId}>
      <ReactFlow<StateNode, TransitionEdge> nodes={visibleNodes} edges={edges}
        nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={(changes) => setNodes((existing) => changes.applyTo(existing))}
        onInit={(flow) => { instance.current = flow; scheduleFit() }}
        minZoom={0.02} maxZoom={1.8} forceColorMode="light" ariaLabelConfig={ariaLabels}
        nodesConnectable={false} edgesReconnectable={false} deleteKeyCode={null}
        zoomOnScroll={false} preventScrolling={false}>
        <Background color="var(--graph-dot)" gap={24} />
        <Controls showFitView={false} showInteractive={false} />
      </ReactFlow>
    </div>
    <details className="state-graph__rules">
      <summary>查看文字规则（{document.transitions.length} 条转移）</summary>
      <ul className="state-graph__states">
        {document.states.map((state) => <li key={state.id}>
          <strong>{state.label}</strong> · {labels[state.type]}{state.id === currentState ? ' · 当前状态' : ''}
          {state.description && <span> — {state.description}</span>}
        </li>)}
      </ul>
      {document.transitions.length ? <div className="state-graph__table-scroll"><table>
        <caption>确定性转移规则</caption><thead><tr><th scope="col">原状态</th><th scope="col">事件</th><th scope="col">目标状态</th><th scope="col">说明</th></tr></thead>
        <tbody>{document.transitions.map((transition) => <tr key={JSON.stringify([transition.source, transition.event])}>
          <td>{stateLabels.get(transition.source)}</td><td>{eventLabels.get(transition.event)}</td>
          <td>{stateLabels.get(transition.target)}</td><td>{transitionNote(transition, stateLabels, eventLabels)}</td>
        </tr>)}</tbody>
      </table></div> : <p>当前模型没有定义转移。</p>}
    </details>
  </section>
}

/** Switching models resets positions; revisions of the same model preserve them. */
export function StateGraph(props: StateGraphProps) {
  return <GraphCanvas key={props.modelId} {...props} />
}
