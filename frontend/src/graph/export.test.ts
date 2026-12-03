import { afterEach, describe, expect, it, vi } from 'vitest'
import type { FSMDocument } from '../types/fsm'
import {
  buildReactFlowJson, createEditableSvg, graphExportBaseName, prepareGraphDownload,
  type ExportStateNode, type ExportTransitionEdge,
} from './export'

function fixture() {
  const document: FSMDocument = {
    is_valid_input: true,
    rejection_reason: null,
    scene_name: '门禁/测试',
    summary: '',
    initial_state: 'closed',
    states: [
      { id: 'closed', label: '关闭', type: 'initial', description: '等待开门' },
      { id: 'open', label: '打开', type: 'terminal', description: '允许通行' },
    ],
    events: [{ id: 'unlock', label: '开门' }],
    transitions: [{ source: 'closed', event: 'unlock', target: 'open', condition_note: '管理员确认' }],
    ambiguities: [],
  }
  const nodes: ExportStateNode[] = document.states.map((state, index) => ({
    id: `state:${state.id}`,
    type: 'state',
    position: { x: index * 280, y: 0 },
    width: 196,
    height: 108,
    data: { state, active: state.id === 'open' },
  }))
  const edges: ExportTransitionEdge[] = [{
    id: JSON.stringify(['closed', 'unlock', 'open']),
    source: 'state:closed',
    target: 'state:open',
    type: 'transition',
    label: '开门',
    data: { lane: 0 },
    style: { stroke: 'var(--graph-edge-active)', strokeWidth: 3 },
  }]
  return { document, nodes, edges }
}

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  window.localStorage.clear()
})

describe('graph export', () => {
  it('exports editable React Flow nodes, edges, viewport, and the source FSM document', () => {
    const { document, nodes, edges } = fixture()
    const output = buildReactFlowJson(document, 'model-1', nodes, edges, { x: 12, y: 8, zoom: 0.75 }, '2026-12-03T00:00:00.000Z')
    expect(output).toMatchObject({
      format: 'react-flow', version: 1, modelId: 'model-1', sceneName: '门禁/测试',
      currentState: 'open', viewport: { x: 12, y: 8, zoom: 0.75 },
      nodes: [
        { id: 'state:closed', position: { x: 0, y: 0 }, data: { state: { id: 'closed' } } },
        { id: 'state:open', position: { x: 280, y: 0 }, data: { state: { id: 'open' } } },
      ],
      edges: [{ id: JSON.stringify(['closed', 'unlock', 'open']), label: '开门', data: { lane: 0 } }],
      document,
    })
    expect(output.nodes[0].width).toBe(196)
  })

  it('exports a standalone editable SVG with visible state labels and routed transitions', () => {
    const { document, nodes, edges } = fixture()
    const svg = createEditableSvg(document, nodes, edges, {
      canvas: '#f8fafc', panel: '#fff', text: '#17243b', muted: '#526179',
      border: '#77849a', edge: '#60728c', success: '#087565', successSoft: '#e8f6f0',
    }, 'open')
    expect(svg).toContain('xmlns="http://www.w3.org/2000/svg"')
    expect(svg).toContain('关闭')
    expect(svg).toContain('允许通行')
    expect(svg).toContain('开门')
    expect(svg).toContain('marker-end="url(#fsm-transition-arrow-active)"')
    expect(svg).toContain('当前')
  })

  it('sanitizes scene names for download filenames', () => {
    expect(graphExportBaseName('门禁/测试:*?')).toBe('门禁-测试---')
    expect(graphExportBaseName('...')).toBe('fsm-state-graph')
  })

  it('allows only one file download per 60 seconds and does not consume the limit on failure', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:graph-export'),
      revokeObjectURL: vi.fn(),
    })
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2040-01-01T00:00:00.000Z'))
    const start = Date.now()
    await expect(prepareGraphDownload(() => { throw new Error('构造失败') })).rejects.toThrow('构造失败')
    const first = await prepareGraphDownload(() => ({ blob: new Blob(['{}']), fileName: 'graph.json' }))
    expect(first.downloaded).toBe(true)
    expect(click).toHaveBeenCalledOnce()
    const limited = await prepareGraphDownload(() => ({ blob: new Blob(['<svg/>']), fileName: 'graph.svg' }))
    expect(limited).toEqual({ downloaded: false, remainingMs: 60_000 })
    vi.setSystemTime(start + 59_000)
    expect((await prepareGraphDownload(() => ({ blob: new Blob(['x']), fileName: 'graph.png' }))).downloaded).toBe(false)
    vi.setSystemTime(start + 60_001)
    expect((await prepareGraphDownload(() => ({ blob: new Blob(['x']), fileName: 'graph.svg' }))).downloaded).toBe(true)
    expect(click).toHaveBeenCalledTimes(2)
  })

  it('honors an active cross-tab export reservation', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2041-01-01T00:00:00.000Z'))
    const now = Date.now()
    window.localStorage.setItem('fsm-studio-graph-export-lock', JSON.stringify({ owner: 'other-tab', expiresAt: now + 60_000 }))
    const build = vi.fn(() => ({ blob: new Blob(['x']), fileName: 'graph.svg' }))
    expect(await prepareGraphDownload(build, () => now)).toEqual({ downloaded: false, remainingMs: 60_000 })
    expect(build).not.toHaveBeenCalled()
  })
})
