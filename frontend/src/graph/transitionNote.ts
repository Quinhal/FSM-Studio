import type { Transition } from '../types/fsm'

/**
 * Returns the explanation shown next to a transition.
 *
 * Older saved models may contain an empty condition_note. The transition is
 * still deterministic, so the UI can explain the actual state change without
 * inventing a business guard or changing the stored FSM document.
 */
export function transitionNote(
  transition: Transition,
  stateLabels: ReadonlyMap<string, string>,
  eventLabels: ReadonlyMap<string, string>,
): string {
  const note = transition.condition_note.trim()
  if (note) return note

  const source = stateLabels.get(transition.source) ?? transition.source
  const event = eventLabels.get(transition.event) ?? transition.event
  const target = stateLabels.get(transition.target) ?? transition.target
  if (transition.source === transition.target) return `在“${source}”触发“${event}”后，保持当前状态。`
  return `在“${source}”触发“${event}”后，进入“${target}”。`
}
