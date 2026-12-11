import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import type { FSMDocument } from '../types/fsm'
import { StateGraph } from '../components/StateGraph'

interface TestNode {
  id: string
  type?: string
  position: { x: number; y: number }
  width?: number
  height?: number
  data: { active: boolean; state: { id: string } }
}
interface TestFlowProps {
  nodes: TestNode[]
  edges: { style: { stroke: string }; label?: string }[]
  onNodesChange: (changes: { applyTo: (nodes: TestNode[]) => TestNode[] }) => void
  onInit: (instance: { fitBounds: () => Promise<boolean>; toObject: () => { viewport: { x: number; y: number; zoom: number } } }) => void
  children: ReactNode
}
const flow = vi.hoisted(() => ({ current: null as TestFlowProps | null }))

vi.mock('@xyflow/react', () => ({
  ReactFlow: (props: TestFlowProps) => { flow.current = props; return <div data-testid="graph-canvas">{props.children}</div> },
  Controls: () => <div>缩放控制</div>,
  Background: () => null,
  Handle: () => null,
  BaseEdge: () => null,
  MarkerType: { ArrowClosed: 'arrowclosed' },
  Position: { Left: 'left', Right: 'right' },
}))

function model(): FSMDocument {
  return {
    is_valid_input: true, rejection_reason: null, scene_name: '门禁', summary: '', initial_state: 'closed',
    states: [
      { id: 'closed', label: '关闭', type: 'initial', description: '等待开门' },
      { id: 'open', label: '打开', type: 'terminal', description: '已开门' },
    ],
    events: [{ id: 'unlock', label: '开门' }],
    transitions: [{ source: 'closed', event: 'unlock', target: 'open', condition_note: '允许通行' }],
    ambiguities: [],
  }
}

describe('StateGraph integration', () => {
  it('preserves positions for model revisions and resets when switching model identity', async () => {
    const document = model()
    const { rerender } = render(<StateGraph document={document} modelId="one" />)
    const dragged = { x: -1400, y: 800 }
    await act(async () => flow.current!.onNodesChange({
      applyTo: (nodes) => nodes.map((node) => node.data.state.id === 'closed' ? { ...node, position: dragged } : node),
    }))
    expect(flow.current!.nodes[0].position).toEqual(dragged)
    rerender(<StateGraph document={{ ...document, summary: '修订说明' }} modelId="one" />)
    expect(flow.current!.nodes[0].position).toEqual(dragged)
    rerender(<StateGraph document={document} modelId="two" />)
    expect(flow.current!.nodes[0].position).not.toEqual(dragged)
  })

  it('updates runtime highlights without moving nodes and never highlights rejected edges', () => {
    const document = model()
    const { rerender } = render(<StateGraph document={document} modelId="one" currentState="closed" />)
    const positions = flow.current!.nodes.map((node) => node.position)
    const event = { source: 'closed', target: 'open', event: 'unlock', status: 'ACCEPTED' }
    rerender(<StateGraph document={document} modelId="one" currentState="open" lastTransition={event} />)
    expect(flow.current!.nodes.map((node) => node.position)).toEqual(positions)
    expect(flow.current!.nodes.map((node) => node.data.active)).toEqual([false, true])
    expect(flow.current!.edges[0].style.stroke).toBe('var(--graph-edge-active)')
    rerender(<StateGraph document={document} modelId="one" currentState="open" lastTransition={{ ...event, status: 'REJECTED' }} />)
    expect(flow.current!.edges[0].style.stroke).not.toBe('var(--graph-edge-active)')
  })

  it('provides complete text rules and named keyboard alternatives', () => {
    render(<StateGraph document={model()} modelId="one" />)
    expect(screen.getByRole('button', { name: '重新排版' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '适应画布' })).toBeEnabled()
    expect(screen.getByText('查看文字规则（1 条转移）')).toBeInTheDocument()
    expect(screen.getByText('允许通行')).toBeInTheDocument()
    expect(screen.getByText('等待开门', { exact: false })).toBeInTheDocument()
  })

  it('explains transitions when an older model has no condition note', () => {
    const document = model()
    document.transitions[0].condition_note = ''
    render(<StateGraph document={document} modelId="one" />)
    expect(screen.getByText('在“关闭”触发“开门”后，进入“打开”。')).toBeInTheDocument()
    expect(screen.queryByText('—')).not.toBeInTheDocument()
  })

  it('exposes editable React Flow, SVG, and PNG downloads', () => {
    render(<StateGraph document={model()} modelId="one" />)
    expect(screen.getByRole('button', { name: '导出 React Flow JSON' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '导出可编辑 SVG' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '导出 PNG' })).toBeEnabled()
  })

  it('refits changed viewport dimensions without relayout and disconnects on unmount', async () => {
    vi.useFakeTimers()
    let resize!: ResizeObserverCallback
    const disconnect = vi.fn()
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: ResizeObserverCallback) { resize = callback }
      observe() { /* Explicit resize samples below represent the browser viewport. */ }
      disconnect = disconnect
    })
    const { unmount } = render(<StateGraph document={model()} modelId="one" />)
    const positions = structuredClone(flow.current!.nodes.map((node) => node.position))
    const fitBounds = vi.fn().mockResolvedValue(true)
    act(() => flow.current!.onInit({ fitBounds, toObject: () => ({ viewport: { x: 0, y: 0, zoom: 1 } }) }))
    const notify = (width: number) => resize(
      [{ contentRect: { width, height: 430 } }] as ResizeObserverEntry[], {} as ResizeObserver,
    )
    await act(async () => { notify(340); await vi.advanceTimersByTimeAsync(100) })
    expect(fitBounds).toHaveBeenCalledTimes(1)
    await act(async () => { notify(1065); await vi.advanceTimersByTimeAsync(100) })
    expect(fitBounds).toHaveBeenCalledTimes(2)
    expect(fitBounds).toHaveBeenLastCalledWith(expect.objectContaining({ width: expect.any(Number), height: expect.any(Number) }), { padding: '32px', duration: 0 })
    await act(async () => { notify(1065); await vi.advanceTimersByTimeAsync(100) })
    expect(fitBounds).toHaveBeenCalledTimes(2)
    expect(flow.current!.nodes.map((node) => node.position)).toEqual(positions)
    unmount()
    expect(disconnect).toHaveBeenCalledOnce()
  })
})
