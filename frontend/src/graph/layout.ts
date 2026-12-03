import dagre from '@dagrejs/dagre'
import type { FSMDocument, State, Transition } from '../types/fsm'

export const NODE_WIDTH = 196
export const NODE_HEIGHT = 108
const NODE_GAP = 36
const DENSE_X_GAP = 72
const DENSE_Y_GAP = 72
const LABEL_CHAR_WIDTH = 12
const LABEL_HORIZONTAL_PADDING = 18
const LABEL_HEIGHT = 32
const MAX_LABEL_LANE = 6
const MAX_SELF_LOOP_LANE = 12

export interface Point { x: number; y: number }
export interface Bounds extends Point { width: number; height: number }
export interface PositionedState { state: State; position: Point }
export interface RoutedTransition { id: string; transition: Transition; lane: number }
type LayoutPositions = ReadonlyMap<string, Point>
type LabelMap = ReadonlyMap<string, string>

/** Conservative dimensions for the 13px bold labels rendered by React Flow. */
export function transitionLabelSize(label: string): { width: number; height: number } {
  return { width: [...label].length * LABEL_CHAR_WIDTH + LABEL_HORIZONTAL_PADDING, height: LABEL_HEIGHT }
}

/** Dagre receives internal names, so business IDs such as __proto__ remain inert. */
export function layoutStates(
  document: FSMDocument,
  previous: ReadonlyMap<string, Point> = new Map(),
): PositionedState[] {
  const graph = new dagre.graphlib.Graph({ multigraph: true })
  graph.setGraph({ rankdir: 'LR', nodesep: 80, ranksep: 110, marginx: 80, marginy: 100 })
  graph.setDefaultEdgeLabel(() => ({}))
  const names = new Map(document.states.map((state, index) => [state.id, `n${index}`]))
  for (const name of names.values()) graph.setNode(name, { width: NODE_WIDTH, height: NODE_HEIGHT })
  document.transitions.forEach((transition, index) => {
    const source = names.get(transition.source)
    const target = names.get(transition.target)
    if (source !== undefined && target !== undefined) graph.setEdge(source, target, {}, `e${index}`)
  })
  if (names.size) dagre.layout(graph)

  // A wide left-to-right Dagre graph becomes unreadable once a model has many
  // states: fitting ten or more nodes into a 430px canvas scales every label
  // down and sends exception edges through the same corridor. Keep the Dagre
  // order (so the business flow remains stable), then pack dense graphs into a
  // small row-major grid. The resulting bounds stay close to the canvas
  // aspect ratio and leave room for edge labels.
  const dense = document.states.length > 6
  const denseColumns = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(document.states.length * 1.5))))
  const orderedStates = dense
    ? [...document.states].sort((left, right) => {
      const leftNode = graph.node(names.get(left.id)!)
      const rightNode = graph.node(names.get(right.id)!)
      return leftNode.x - rightNode.x || leftNode.y - rightNode.y
    })
    : document.states

  // Reserve every existing location first, so a new node cannot displace an old one.
  const occupied: Point[] = []
  const retained = new Map<string, Point>()
  for (const state of document.states) {
    const position = previous.get(state.id)
    if (position && Number.isFinite(position.x) && Number.isFinite(position.y)) {
      retained.set(state.id, { ...position })
      occupied.push(position)
    }
  }
  const positions = new Map<string, Point>()
  orderedStates.forEach((state, index) => {
    const point = graph.node(names.get(state.id)!)
    const densePosition = {
      x: (index % denseColumns) * (NODE_WIDTH + DENSE_X_GAP),
      y: Math.floor(index / denseColumns) * (NODE_HEIGHT + DENSE_Y_GAP),
    }
    positions.set(state.id, dense
      ? densePosition
      : { x: point.x - NODE_WIDTH / 2, y: point.y - NODE_HEIGHT / 2 })
  })
  return document.states.map((state) => {
    const kept = retained.get(state.id)
    if (kept) return { state, position: kept }
    const position = { ...(positions.get(state.id) ?? { x: 0, y: 0 }) }
    while (occupied.some((other) =>
      Math.abs(other.x - position.x) < NODE_WIDTH + NODE_GAP
      && Math.abs(other.y - position.y) < NODE_HEIGHT + NODE_GAP,
    )) position.y += NODE_HEIGHT + NODE_GAP
    occupied.push(position)
    return { state, position }
  })
}

/** Distinct lanes include reverse transitions, preserving every event label.
 * When positions are available, greedily move labels away from each other.
 * This keeps dense imported workflows readable without changing the stable
 * lane assignment used by callers that only need route metadata.
 */
export function routeTransitions(
  transitions: Transition[], positions?: LayoutPositions, labels: LabelMap = new Map(),
): RoutedTransition[] {
  const groups = new Map<string, number[]>()
  transitions.forEach((transition, index) => {
    const pair = JSON.stringify([transition.source, transition.target].sort())
    groups.set(pair, [...(groups.get(pair) ?? []), index])
  })
  const lanes = new Map<number, number>()
  for (const group of groups.values()) group.forEach((index, lane) => lanes.set(index, lane))
  if (!positions) {
    return transitions.map((transition, index) => ({
      id: JSON.stringify([transition.source, transition.event, transition.target]),
      transition, lane: lanes.get(index) ?? 0,
    }))
  }

  const placed: Array<{ x: number; y: number; width: number; height: number }> = []
  const boxesOverlap = (left: typeof placed[number], right: typeof placed[number]) =>
    Math.abs(left.x - right.x) < (left.width + right.width) / 2
    && Math.abs(left.y - right.y) < (left.height + right.height) / 2
  const routed = transitions.map((transition, index) => {
    const source = positions.get(transition.source)
    const target = positions.get(transition.target)
    const preferred = Math.min(MAX_LABEL_LANE, lanes.get(index) ?? 0)
    let lane = preferred
    if (source && target) {
      const sourcePoint = { x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 }
      const targetPoint = { x: target.x, y: target.y + NODE_HEIGHT / 2 }
      const label = labels.get(transition.event) ?? transition.event
      const size = transitionLabelSize(label)
      const pair = JSON.stringify([transition.source, transition.target].sort())
      const pairSize = groups.get(pair)?.length ?? 1
      const laneLimit = transition.source === transition.target
        ? Math.min(MAX_SELF_LOOP_LANE, Math.max(MAX_LABEL_LANE, pairSize - 1))
        : MAX_LABEL_LANE
      const candidateLanes = [...new Set([preferred, ...Array.from({ length: laneLimit + 1 }, (_, offset) => offset)])]
      let fallback: { lane: number; box: typeof placed[number]; overlaps: number } | undefined
      for (const candidate of candidateLanes) {
        const geometry = transitionPath(sourcePoint, targetPoint, transition.source === transition.target, candidate)
        const box = { x: geometry.labelX, y: geometry.labelY, ...size }
        const overlaps = placed.filter((other) => boxesOverlap(box, other)).length
        if (!fallback || overlaps < fallback.overlaps) fallback = { lane: candidate, box, overlaps }
        if (overlaps === 0) {
          lane = candidate
          placed.push(box)
          break
        }
      }
      if (fallback && !placed.some((box) => box === fallback!.box)) {
        lane = fallback.lane
        placed.push(fallback.box)
      }
    }
    return { id: JSON.stringify([transition.source, transition.event, transition.target]), transition, lane }
  })
  return routed
}

export function transitionPath(
  source: Point, target: Point, selfLoop: boolean, lane: number,
): { path: string; labelX: number; labelY: number; controls: Point[] } {
  const distance = Math.abs(target.x - source.x)
  // Arc indexes are nonnegative and unique. Centered/absolute lane indexes make
  // many self-loops overlap, or bend some of them back through their own node.
  const arc = Math.max(0, lane)
  const forwardLane = arc === 0 ? 0 : Math.ceil(arc / 2) * (arc % 2 ? -1 : 1)
  const lift = selfLoop || target.x <= source.x ? -150 - arc * 48 : forwardLane * 76
  const controlX = selfLoop || target.x <= source.x ? 90 : Math.max(65, distance * 0.4)
  const first = { x: source.x + controlX, y: source.y + lift }
  const second = { x: target.x - controlX, y: target.y + lift }
  return {
    path: `M ${source.x},${source.y} C ${first.x},${first.y} ${second.x},${second.y} ${target.x},${target.y}`,
    labelX: (source.x + 3 * first.x + 3 * second.x + target.x) / 8,
    labelY: (source.y + 3 * first.y + 3 * second.y + target.y) / 8,
    controls: [source, first, second, target],
  }
}

/** Fit the whole drawing, including Bézier control hulls and full event labels. */
export function graphBounds(states: PositionedState[], document: FSMDocument): Bounds {
  if (!states.length) return { x: 0, y: 0, width: 1, height: 1 }
  const positions = new Map(states.map(({ state, position }) => [state.id, position]))
  const labels = new Map(document.events.map((event) => [event.id, event.label]))
  const points: Point[] = states.flatMap(({ position }) => [
    position, { x: position.x + NODE_WIDTH, y: position.y + NODE_HEIGHT },
  ])
  for (const { transition, lane } of routeTransitions(document.transitions, positions, labels)) {
    const source = positions.get(transition.source)
    const target = positions.get(transition.target)
    if (!source || !target) continue
    const geometry = transitionPath(
      { x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 },
      { x: target.x, y: target.y + NODE_HEIGHT / 2 }, transition.source === transition.target, lane,
    )
    const labelSize = transitionLabelSize(labels.get(transition.event) ?? transition.event)
    points.push(...geometry.controls,
      { x: geometry.labelX - labelSize.width / 2, y: geometry.labelY - labelSize.height / 2 },
      { x: geometry.labelX + labelSize.width / 2, y: geometry.labelY + labelSize.height / 2 },
    )
  }
  const xs = points.map((point) => point.x)
  const ys = points.map((point) => point.y)
  const x = Math.min(...xs) - 8
  const y = Math.min(...ys) - 8
  return { x, y, width: Math.max(...xs) - x + 8, height: Math.max(...ys) - y + 8 }
}
