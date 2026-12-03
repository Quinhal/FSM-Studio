import { describe, expect, it } from 'vitest'
import type { FSMDocument } from '../types/fsm'
import { graphBounds, layoutStates, NODE_HEIGHT, NODE_WIDTH, routeTransitions, transitionLabelSize, transitionPath } from './layout'

function model(ids = ['red', 'green', 'yellow']): FSMDocument {
  return {
    is_valid_input: true, rejection_reason: null, scene_name: '循环', summary: '', initial_state: ids[0],
    states: ids.map((id, index) => ({ id, label: id, type: index ? 'normal' : 'initial', description: '' })),
    events: [{ id: 'tick', label: '计时' }, { id: 'reset', label: '重置' }],
    transitions: ids.map((id, index) => ({ source: id, target: ids[(index + 1) % ids.length], event: 'tick', condition_note: '' })),
    ambiguities: [],
  }
}

describe('FSM graph layout', () => {
  it('lays out a cycle without mutating the document or overlapping nodes', () => {
    const document = model()
    const original = structuredClone(document)
    const result = layoutStates(document)
    expect(document).toEqual(original)
    for (const node of result) {
      expect(Number.isFinite(node.position.x)).toBe(true)
      expect(Number.isFinite(node.position.y)).toBe(true)
      for (const other of result.filter((entry) => entry !== node)) {
        expect(Math.abs(node.position.x - other.position.x) >= NODE_WIDTH
          || Math.abs(node.position.y - other.position.y) >= NODE_HEIGHT).toBe(true)
      }
    }
  })

  it('packs larger workflows into a readable grid without overlapping nodes', () => {
    const document = model(Array.from({ length: 11 }, (_, index) => `state_${index}`))
    const result = layoutStates(document)
    const maxX = Math.max(...result.map(({ position }) => position.x))
    const maxY = Math.max(...result.map(({ position }) => position.y))
    expect(maxX).toBeLessThanOrEqual((NODE_WIDTH + 72) * 3)
    expect(maxY).toBeLessThanOrEqual((NODE_HEIGHT + 72) * 2)
    for (const node of result) {
      for (const other of result.filter((entry) => entry !== node)) {
        expect(Math.abs(node.position.x - other.position.x) >= NODE_WIDTH
          || Math.abs(node.position.y - other.position.y) >= NODE_HEIGHT).toBe(true)
      }
    }
  })

  it('retains dragged positions and places new nodes clear of all retained ones', () => {
    const previous = new Map([['red', { x: 0, y: 0 }], ['green', { x: 80, y: 1000 }]])
    const original = structuredClone(previous)
    const result = layoutStates(model(), previous)
    expect(result[0].position).toEqual(previous.get('red'))
    expect(result[1].position).toEqual(previous.get('green'))
    for (const old of previous.values()) {
      expect(Math.abs(result[2].position.x - old.x) >= NODE_WIDTH
        || Math.abs(result[2].position.y - old.y) >= NODE_HEIGHT).toBe(true)
    }
    expect(previous).toEqual(original)
  })

  it('handles prototype-like IDs and self loops safely', () => {
    const document = model(['__proto__', 'constructor', 'toString'])
    document.transitions.push({ source: '__proto__', target: '__proto__', event: 'reset', condition_note: '' })
    expect(layoutStates(document).map((node) => node.state.id)).toEqual(['__proto__', 'constructor', 'toString'])
    expect(layoutStates(model(['__proto__']))).toHaveLength(1)
  })

  it('resets layout when no previous positions are supplied', () => {
    const document = model()
    const moved = new Map([['red', { x: -2000, y: -2000 }]])
    expect(layoutStates(document, moved)[0].position).toEqual(moved.get('red'))
    expect(layoutStates(document)[0].position).not.toEqual(moved.get('red'))
  })

  it('keeps distinct labels and lanes for parallel, reversed, and self-loop events', () => {
    const document = model(['red', 'green'])
    document.transitions.push(
      { source: 'red', target: 'green', event: 'reset', condition_note: '' },
      { source: 'red', target: 'red', event: 'loop', condition_note: '' },
      { source: 'red', target: 'red', event: 'loop_again', condition_note: '' },
    )
    const routes = routeTransitions(document.transitions)
    expect(new Set(routes.map((edge) => edge.id)).size).toBe(5)
    expect(new Set(routes.slice(0, 3).map((edge) => edge.lane)).size).toBe(3)
    const loops = routes.slice(3).map((edge) => transitionPath({ x: 196, y: 54 }, { x: 0, y: 54 }, true, edge.lane))
    expect(loops[0].path).not.toBe(loops[1].path)
    expect(loops[0].labelY).not.toBe(loops[1].labelY)
    expect(loops.every((edge) => edge.labelY < 0)).toBe(true)
  })

  it('separates dense edge labels when a workflow has many exception branches', () => {
    const document = model(Array.from({ length: 11 }, (_, index) => `state_${index}`))
    document.events = [{ id: 'ok', label: '处理完成' }, { id: 'exception', label: '未捕获阶段异常' }]
    document.transitions = document.states.slice(0, 10).map((state, index) => ({
      source: state.id, event: index === 0 ? 'ok' : 'exception', target: document.states[index + 1].id, condition_note: '',
    }))
    document.transitions.push(...document.states.slice(2, 10).map((state) => ({
      source: state.id, event: 'exception', target: 'state_10', condition_note: '',
    })))
    const states = layoutStates(document)
    const positions = new Map(states.map(({ state, position }) => [state.id, position]))
    const labels = new Map(document.events.map((event) => [event.id, event.label]))
    const routes = routeTransitions(document.transitions, positions, labels)
    const boxes: Array<{ x: number; y: number; width: number; height: number }> = []
    for (const { transition, lane } of routes) {
      const source = positions.get(transition.source)!
      const target = positions.get(transition.target)!
      const geometry = transitionPath(
        { x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 },
        { x: target.x, y: target.y + NODE_HEIGHT / 2 },
        transition.source === transition.target, lane,
      )
      const label = labels.get(transition.event)!
      const box = { x: geometry.labelX, y: geometry.labelY, ...transitionLabelSize(label) }
      expect(boxes.some((other) => Math.abs(box.x - other.x) < (box.width + other.width) / 2
        && Math.abs(box.y - other.y) < (box.height + other.height) / 2)).toBe(false)
      boxes.push(box)
    }
  })

  it('places nine self-loop labels outside the node with unique paths and includes them in fit bounds', () => {
    const document = model(['idle'])
    document.events = Array.from({ length: 9 }, (_, index) => ({ id: `e${index}`, label: `事件${index}` }))
    document.transitions = document.events.map((event) => ({ source: 'idle', target: 'idle', event: event.id, condition_note: '' }))
    const states = [{ state: document.states[0], position: { x: 0, y: 0 } }]
    const bounds = graphBounds(states, document)
    const positions = new Map(states.map(({ state, position }) => [state.id, position]))
    const labels = new Map(document.events.map((event) => [event.id, event.label]))
    const curves = routeTransitions(document.transitions, positions, labels).map(({ lane }) => transitionPath(
      { x: NODE_WIDTH, y: NODE_HEIGHT / 2 }, { x: 0, y: NODE_HEIGHT / 2 }, true, lane,
    ))
    expect(new Set(curves.map((curve) => curve.path)).size).toBe(9)
    expect(new Set(curves.map((curve) => curve.labelY)).size).toBe(9)
    for (const curve of curves) {
      expect(curve.labelY + 16).toBeLessThan(0)
      expect(curve.labelY - 16).toBeGreaterThan(bounds.y)
      expect(curve.controls.every((point) => point.y >= bounds.y)).toBe(true)
    }
  })

  it('fits return arcs and labels outside the node-only rectangle', () => {
    const document = model(['red', 'green'])
    const states = layoutStates(document)
    const bounds = graphBounds(states, document)
    const positions = new Map(states.map(({ state, position }) => [state.id, position]))
    const source = positions.get('green')!
    const target = positions.get('red')!
    const curve = transitionPath({ x: source.x + NODE_WIDTH, y: source.y + NODE_HEIGHT / 2 }, { x: target.x, y: target.y + NODE_HEIGHT / 2 }, false, 1)
    expect(bounds.y).toBeLessThan(Math.min(...states.map(({ position }) => position.y)))
    expect(curve.labelY - 16).toBeGreaterThan(bounds.y)
    expect(curve.controls.every((point) => point.x > bounds.x && point.x < bounds.x + bounds.width && point.y > bounds.y)).toBe(true)
  })
})
