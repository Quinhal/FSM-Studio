import { describe, expect, it } from 'vitest'
import { transitionNote } from './transitionNote'

const states = new Map([['idle', '待处理'], ['done', '已完成']])
const events = new Map([['finish', '处理完成']])

describe('transitionNote', () => {
  it('keeps an explicit business explanation', () => {
    expect(transitionNote(
      { source: 'idle', event: 'finish', target: 'done', condition_note: '校验通过后提交' },
      states,
      events,
    )).toBe('校验通过后提交')
  })

  it('describes a missing note using the deterministic transition', () => {
    expect(transitionNote(
      { source: 'idle', event: 'finish', target: 'done', condition_note: '' },
      states,
      events,
    )).toBe('在“待处理”触发“处理完成”后，进入“已完成”。')
  })

  it('explains a self-loop as keeping the current state', () => {
    expect(transitionNote(
      { source: 'idle', event: 'finish', target: 'idle', condition_note: '' },
      states,
      events,
    )).toBe('在“待处理”触发“处理完成”后，保持当前状态。')
  })

  it('does not mistake two different states with the same label for a self-loop', () => {
    expect(transitionNote(
      { source: 'waiting_payment', event: 'finish', target: 'waiting_delivery', condition_note: '' },
      new Map([['waiting_payment', '等待'], ['waiting_delivery', '等待']]),
      events,
    )).toBe('在“等待”触发“处理完成”后，进入“等待”。')
  })
})
