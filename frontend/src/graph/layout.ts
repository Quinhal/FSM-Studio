import dagre from '@dagrejs/dagre'
import type { FSMDocument, State, Transition } from '../types/fsm'

export const NODE_WIDTH = 196
export const NODE_HEIGHT = 108
const NODE_GAP = 36

export interface Point { x: number; y: number }
export interface Bounds extends Point { width: number; height: number }
export interface PositionedState { state: State; position: Point }
export interface RoutedTransition { id: string; transition: Transition; lane: number }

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
  return document.states.map((state) => {
    const kept = retained.get(state.id)
    if (kept) return { state, position: kept }
    const point = graph.node(names.get(state.id)!)
    const position = { x: point.x - NODE_WIDTH / 2, y: point.y - NODE_HEIGHT / 2 }
    while (occupied.some((other) =>
      Math.abs(other.x - position.x) < NODE_WIDTH + NODE_GAP
      && Math.abs(other.y - position.y) < NODE_HEIGHT + NODE_GAP,
    )) position.y += NODE_HEIGHT + NODE_GAP
    occupied.push(position)
    return { state, position }
  })
}

/** Distinct lanes include reverse transitions, preserving every event label. */
export function routeTransitions(transitions: Transition[]): RoutedTransition[] {
  const groups = new Map<string, number[]>()
  transitions.forEach((transition, index) => {
    const pair = JSON.stringify([transition.source, transition.target].sort())
    groups.set(pair, [...(groups.get(pair) ?? []), index])
  })
  const lanes = new Map<number, number>()
  for (const group of groups.values()) {
    group.forEach((index, lane) => lanes.set(index, lane))
  }
  return transitions.map((transition, index) => ({
    id: JSON.stringify([transition.source, transition.event, transition.target]),
    transition,
    lane: lanes.get(index) ?? 0,
  }))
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
  for (const { transition, lane } of routeTransitions(document.transitions)) {
    const source = positions.get(transition.source)
    const target = positions.get(transition.target)
    if (!source || !target) continue
    const geometry = transitionPath(
      { x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 },
      { x: target.x, y: target.y + NODE_HEIGHT / 2 }, transition.source === transition.target, lane,
    )
    const halfLabelWidth = [...(labels.get(transition.event) ?? transition.event)].length * 6 + 10
    points.push(...geometry.controls,
      { x: geometry.labelX - halfLabelWidth, y: geometry.labelY - 16 },
      { x: geometry.labelX + halfLabelWidth, y: geometry.labelY + 16 },
    )
  }
  const xs = points.map((point) => point.x)
  const ys = points.map((point) => point.y)
  const x = Math.min(...xs) - 8
  const y = Math.min(...ys) - 8
  return { x, y, width: Math.max(...xs) - x + 8, height: Math.max(...ys) - y + 8 }
}
