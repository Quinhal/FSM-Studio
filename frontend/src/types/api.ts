import type { FSMDocument, ValidationIssue } from './fsm'

export type InputType = 'natural_language' | 'code'
export interface ModelSummary {
  id: string
  seed_key: string | null
  latest_version_id: string
  created_at: string
  scene_name: string
  status: 'pending' | 'confirmed'
  version: number
}
export interface ModelVersion {
  id: string
  model_id: string
  version: number
  document: FSMDocument
  status: 'pending' | 'confirmed'
  warnings: ValidationIssue[]
  created_at: string
  confirmed_at: string | null
}
export interface ModelDetail {
  id: string
  seed_key: string | null
  latest_version_id: string
  created_at: string
  version_total: number
  versions: ModelVersion[]
}
export interface ModelList { items: ModelSummary[]; total: number }
export interface TraceLog {
  node_id: string
  step: number
  source: string
  event: string
  target: string
  status: 'ACCEPTED' | 'REJECTED'
}
export interface Trace {
  trace_id: string
  model_version_id: string
  version: number
  current_state: string
  trace_logs: TraceLog[]
}
export interface Review {
  trace_id: string
  model_version_id: string
  trace_version: number
  text: string
  usage: Record<string, number>
}
