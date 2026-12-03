import type { Edge, Node } from '@xyflow/react'
import type { FSMDocument, State } from '../types/fsm'
import { graphBounds, NODE_HEIGHT, NODE_WIDTH, routeTransitions, transitionLabelSize, transitionPath } from './layout'

const EXPORT_TIMESTAMP_KEY = 'fsm-studio-graph-export-at'
const EXPORT_LOCK_KEY = 'fsm-studio-graph-export-lock'
const EXPORT_COOLDOWN_MS = 60_000
const EXPORT_LOCK_MS = 120_000
const SVG_NS = 'http://www.w3.org/2000/svg'
let memoryLastExportAt = 0
let memoryLastLockUntil = 0

export interface ExportStateNode extends Node<{ state: State; active?: boolean }> {}
export interface ExportTransitionEdge extends Edge<{ lane: number }> {}
export interface GraphExportTheme {
  canvas: string
  panel: string
  text: string
  muted: string
  border: string
  edge: string
  success: string
  successSoft: string
}

export interface PreparedGraphDownload { blob: Blob; fileName: string }

export function buildReactFlowJson(
  document: FSMDocument,
  modelId: string,
  nodes: ExportStateNode[],
  edges: ExportTransitionEdge[],
  viewport: { x: number; y: number; zoom: number },
  exportedAt: string = new Date().toISOString(),
) {
  return {
    format: 'react-flow',
    version: 1,
    modelId,
    sceneName: document.scene_name,
    exportedAt,
    currentState: nodes.find((node) => node.data.active)?.data.state.id ?? null,
    document,
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.type ?? 'state',
      position: { ...node.position },
      width: node.width ?? NODE_WIDTH,
      height: node.height ?? NODE_HEIGHT,
      data: { state: { ...node.data.state }, active: Boolean(node.data.active) },
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: edge.type ?? 'transition',
      label: typeof edge.label === 'string' ? edge.label : '',
      data: { lane: edge.data?.lane ?? 0 },
      style: { ...edge.style },
    })),
    viewport: { ...viewport },
  }
}

function fitText(value: string, maxCharacters = 13): string {
  const chars = [...value]
  return chars.length > maxCharacters ? `${chars.slice(0, maxCharacters - 1).join('')}…` : value
}

function stateTypeLabel(type: State['type']): string {
  return { initial: '初始状态', normal: '普通状态', terminal: '终态' }[type]
}

function appendSvgElement<K extends keyof SVGElementTagNameMap>(
  parent: SVGElement,
  name: K,
  attributes: Record<string, string | number>,
  text?: string,
): SVGElementTagNameMap[K] {
  const element = window.document.createElementNS(SVG_NS, name)
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value))
  if (text !== undefined) element.textContent = text
  parent.append(element)
  return element
}

export function createEditableSvg(
  document: FSMDocument,
  nodes: ExportStateNode[],
  edges: ExportTransitionEdge[],
  theme: GraphExportTheme,
  currentState?: string,
): string {
  const positioned = nodes.map((node) => ({ state: node.data.state, position: node.position }))
  const bounds = graphBounds(positioned, document)
  const svg = window.document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('width', String(Math.ceil(bounds.width)))
  svg.setAttribute('height', String(Math.ceil(bounds.height)))
  svg.setAttribute('viewBox', `${bounds.x} ${bounds.y} ${bounds.width} ${bounds.height}`)
  svg.setAttribute('role', 'img')
  svg.setAttribute('aria-label', `${document.scene_name} 状态图`)
  appendSvgElement(svg, 'title', {}, `${document.scene_name} 状态图`)

  const defs = appendSvgElement(svg, 'defs', {})
  const marker = appendSvgElement(defs, 'marker', {
    id: 'fsm-transition-arrow', markerWidth: 10, markerHeight: 10, refX: 8, refY: 5,
    orient: 'auto', markerUnits: 'strokeWidth',
  })
  const activeMarker = appendSvgElement(defs, 'marker', {
    id: 'fsm-transition-arrow-active', markerWidth: 10, markerHeight: 10, refX: 8, refY: 5,
    orient: 'auto', markerUnits: 'strokeWidth',
  })
  appendSvgElement(marker, 'path', { d: 'M 0 0 L 10 5 L 0 10 z', fill: theme.edge })
  appendSvgElement(activeMarker, 'path', { d: 'M 0 0 L 10 5 L 0 10 z', fill: theme.success })
  appendSvgElement(svg, 'rect', {
    x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height, fill: theme.canvas,
  })
  const drawing = appendSvgElement(svg, 'g', { 'font-family': 'Microsoft YaHei, Arial, sans-serif' })
  const eventLabels = new Map(document.events.map((event) => [event.id, event.label]))
  const positionedById = new Map(nodes.map((node) => [node.data.state.id, node.position]))

  for (const { transition, lane } of routeTransitions(document.transitions, positionedById, eventLabels)) {
    const source = positionedById.get(transition.source)
    const target = positionedById.get(transition.target)
    if (!source || !target) continue
    const edgeId = JSON.stringify([transition.source, transition.event, transition.target])
    const edge = edges.find((candidate) => candidate.id === edgeId)
    const active = Boolean(edge?.style?.stroke?.includes('active'))
    const stroke = active ? theme.success : theme.edge
    const geometry = transitionPath(
      { x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 },
      { x: target.x, y: target.y + NODE_HEIGHT / 2 },
      transition.source === transition.target,
      lane,
    )
    const label = eventLabels.get(transition.event) ?? transition.event
    const labelSize = transitionLabelSize(label)
    const edgeGroup = appendSvgElement(drawing, 'g', { class: 'transition' })
    appendSvgElement(edgeGroup, 'path', {
      d: geometry.path, fill: 'none', stroke,
      'stroke-width': edge?.style?.strokeWidth ?? 1.6,
      'marker-end': `url(#${active ? 'fsm-transition-arrow-active' : 'fsm-transition-arrow'})`,
    })
    appendSvgElement(edgeGroup, 'rect', {
      x: geometry.labelX - labelSize.width / 2,
      y: geometry.labelY - labelSize.height / 2,
      width: labelSize.width,
      height: labelSize.height,
      rx: 6,
      fill: theme.panel,
      stroke: theme.border,
    })
    appendSvgElement(edgeGroup, 'text', {
      x: geometry.labelX, y: geometry.labelY + 4, 'text-anchor': 'middle',
      fill: theme.text, 'font-size': 13, 'font-weight': 600,
    }, label)
  }

  for (const node of nodes) {
    const { state } = node.data
    const active = state.id === (currentState ?? nodes.find((candidate) => candidate.data.active)?.data.state.id)
    const x = node.position.x
    const y = node.position.y
    const group = appendSvgElement(drawing, 'g', { class: `state-node state-node--${state.type}` })
    appendSvgElement(group, 'rect', {
      x, y, width: NODE_WIDTH, height: NODE_HEIGHT, rx: 12,
      fill: active ? theme.successSoft : theme.panel,
      stroke: active ? theme.success : theme.border,
    })
    appendSvgElement(group, 'text', {
      x: x + 16, y: y + 30, fill: active ? theme.success : theme.muted, 'font-size': 12,
    }, `${stateTypeLabel(state.type)}${active ? ' · 当前' : ''}`)
    appendSvgElement(group, 'text', {
      x: x + 16, y: y + 58, fill: theme.text, 'font-size': 18, 'font-weight': 700,
    }, fitText(state.label))
    appendSvgElement(group, 'text', {
      x: x + 16, y: y + 82, fill: theme.muted, 'font-size': 13,
    }, fitText(state.description || '—'))
  }

  return `<?xml version="1.0" encoding="UTF-8"?>\n${new XMLSerializer().serializeToString(svg)}`
}

export function graphExportBaseName(sceneName: string): string {
  const safe = sceneName.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-').replace(/[. ]+$/g, '').trim()
  return safe || 'fsm-state-graph'
}

function readLastExportAt(): number {
  try {
    return Math.max(memoryLastExportAt, Number(window.localStorage.getItem(EXPORT_TIMESTAMP_KEY)) || 0)
  } catch {
    return memoryLastExportAt
  }
}

function readExportLockUntil(): number {
  try {
    const lock = JSON.parse(window.localStorage.getItem(EXPORT_LOCK_KEY) ?? 'null') as { expiresAt?: number } | null
    return typeof lock?.expiresAt === 'number' ? lock.expiresAt : 0
  } catch {
    return 0
  }
}

export function getGraphExportCooldownMs(now: number = Date.now()): number {
  return Math.max(0, readLastExportAt() + EXPORT_COOLDOWN_MS - now, readExportLockUntil() - now, memoryLastLockUntil - now)
}

export async function prepareGraphDownload(
  build: () => Promise<PreparedGraphDownload> | PreparedGraphDownload,
  now: () => number = Date.now,
): Promise<{ downloaded: boolean; remainingMs: number }> {
  const perform = async () => {
    const currentTime = now()
    const remainingMs = getGraphExportCooldownMs(currentTime)
    if (remainingMs > 0) return { downloaded: false, remainingMs }
    const lock = { owner: `${currentTime}-${Math.random().toString(36).slice(2)}`, expiresAt: currentTime + EXPORT_LOCK_MS }
    let storageAvailable = true
    try {
      window.localStorage.setItem(EXPORT_LOCK_KEY, JSON.stringify(lock))
      const acquired = JSON.parse(window.localStorage.getItem(EXPORT_LOCK_KEY) ?? 'null') as { owner?: string } | null
      if (acquired?.owner !== lock.owner) {
        return { downloaded: false, remainingMs: getGraphExportCooldownMs(now()) || EXPORT_COOLDOWN_MS }
      }
      memoryLastLockUntil = lock.expiresAt
    } catch {
      storageAvailable = false
      if (memoryLastExportAt + EXPORT_COOLDOWN_MS > currentTime) {
        return { downloaded: false, remainingMs: memoryLastExportAt + EXPORT_COOLDOWN_MS - currentTime }
      }
    }
    try {
      const { blob, fileName } = await build()
      const reservedAt = now()
      memoryLastExportAt = reservedAt
      if (storageAvailable) window.localStorage.setItem(EXPORT_TIMESTAMP_KEY, String(reservedAt))
      startBlobDownload(blob, fileName)
      return { downloaded: true, remainingMs: EXPORT_COOLDOWN_MS }
    } finally {
      if (storageAvailable) {
        try {
          const existing = JSON.parse(window.localStorage.getItem(EXPORT_LOCK_KEY) ?? 'null') as { owner?: string } | null
          if (existing?.owner === lock.owner) window.localStorage.removeItem(EXPORT_LOCK_KEY)
        } catch {
          // The reservation expires automatically if browser storage cleanup is blocked.
        }
      }
      if (memoryLastLockUntil === lock.expiresAt) memoryLastLockUntil = 0
    }
  }

  if (typeof navigator !== 'undefined' && navigator.locks?.request) {
    return navigator.locks.request('fsm-studio-graph-export', { ifAvailable: true }, (lock) =>
      lock ? perform() : { downloaded: false, remainingMs: getGraphExportCooldownMs(now()) || EXPORT_COOLDOWN_MS },
    )
  }
  return perform()
}

export function startBlobDownload(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = window.document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  anchor.hidden = true
  window.document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function convertSvgToPng(svg: string, sceneName: string, pixelRatio = 2): Promise<PreparedGraphDownload> {
  return new Promise((resolve, reject) => {
    const sourceBlob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' })
    const imageUrl = URL.createObjectURL(sourceBlob)
    const image = new Image()
    image.onload = () => {
      try {
        const canvas = window.document.createElement('canvas')
        const width = Math.ceil(image.naturalWidth * pixelRatio)
        const height = Math.ceil(image.naturalHeight * pixelRatio)
        if (!width || !height || width * height > 80_000_000) {
          throw new Error('图片尺寸超出浏览器导出上限。请先放大图形布局或导出 SVG。')
        }
        canvas.width = width
        canvas.height = height
        const context = canvas.getContext('2d')
        if (!context) throw new Error('浏览器无法创建图片画布。')
        context.scale(pixelRatio, pixelRatio)
        context.drawImage(image, 0, 0)
        canvas.toBlob((blob) => {
          if (!blob) {
            reject(new Error('浏览器无法生成 PNG 图片。请尝试导出 SVG。'))
            return
          }
          resolve({ blob, fileName: `${graphExportBaseName(sceneName)}.png` })
        }, 'image/png')
      } catch (error) {
        reject(error)
      } finally {
        URL.revokeObjectURL(imageUrl)
      }
    }
    image.onerror = () => {
      URL.revokeObjectURL(imageUrl)
      reject(new Error('状态图转换失败。请尝试导出 SVG。'))
    }
    image.src = imageUrl
  })
}

export function resolveGraphExportTheme(): GraphExportTheme {
  const root = window.getComputedStyle(window.document.documentElement)
  const read = (name: string, fallback: string) => {
    const value = root.getPropertyValue(name).trim()
    return value && !value.startsWith('var(') ? value : fallback
  }
  return {
    canvas: read('--surface', '#f8fafc'),
    panel: read('--panel', '#ffffff'),
    text: read('--text', '#17243b'),
    muted: read('--muted', '#526179'),
    border: read('--control-border', '#77849a'),
    edge: read('--graph-edge', '#60728c'),
    success: read('--success', '#087565'),
    successSoft: read('--success-soft', '#e8f6f0'),
  }
}
