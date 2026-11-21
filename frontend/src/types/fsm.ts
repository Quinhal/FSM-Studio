/** Wire contracts mirrored from backend/app/schemas/fsm.py.
 * The backend owns runtime validation; TypeScript alone cannot certify a graph.
 */
export type StateType = 'initial' | 'normal' | 'terminal'

export interface State {
  id: string
  label: string
  type: StateType
  description: string
}

export interface Event {
  id: string
  label: string
}

export interface Transition {
  source: string
  event: string
  target: string
  /** Explanatory text, never an executable guard. */
  condition_note: string
}

export interface Ambiguity {
  id: string
  quote: string
  question: string
  options: string[]
  default_assumption: string
}

/** Parsed structure; cross-field and graph validity require validate_fsm. */
export interface FSMDocument {
  is_valid_input: boolean
  rejection_reason: string | null
  scene_name: string
  summary: string
  initial_state: string | null
  states: State[]
  events: Event[]
  transitions: Transition[]
  ambiguities: Ambiguity[]
}

export interface ValidationIssue {
  severity: 'error' | 'warning'
  code: string
  path: (string | number)[]
  message: string
}

export interface FSMValidationResult {
  model: FSMDocument | null
  errors: ValidationIssue[]
  warnings: ValidationIssue[]
  /** Static eligibility for human confirmation; this is not approval itself. */
  readonly can_confirm: boolean
}
