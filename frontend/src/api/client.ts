import type { FSMDocument } from '../types/fsm'
import type { InputType, ModelDetail, ModelList, ModelVersion, Review, Trace } from '../types/api'

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly code: string, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

type Check<T> = (value: unknown) => value is T
const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const text = (value: unknown): value is string => typeof value === 'string'
const integer = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) >= 0
const nullableText = (value: unknown) => value === null || text(value)
const status = (value: unknown) => value === 'pending' || value === 'confirmed'
const strings = (value: unknown) => Array.isArray(value) && value.every(text)
const document: Check<FSMDocument> = (value): value is FSMDocument => object(value)
  && typeof value.is_valid_input === 'boolean' && nullableText(value.rejection_reason)
  && text(value.scene_name) && text(value.summary) && nullableText(value.initial_state)
  && Array.isArray(value.states) && value.states.every(s => object(s) && text(s.id) && text(s.label)
    && text(s.description) && ['initial', 'normal', 'terminal'].includes(String(s.type)))
  && Array.isArray(value.events) && value.events.every(e => object(e) && text(e.id) && text(e.label))
  && Array.isArray(value.transitions) && value.transitions.every(t => object(t)
    && text(t.source) && text(t.event) && text(t.target) && text(t.condition_note))
  && Array.isArray(value.ambiguities) && value.ambiguities.every(a => object(a)
    && text(a.id) && text(a.quote) && text(a.question) && strings(a.options) && text(a.default_assumption))
const version: Check<ModelVersion> = (v): v is ModelVersion => object(v)
  && text(v.id) && text(v.model_id) && integer(v.version) && document(v.document) && status(v.status)
  && text(v.created_at) && nullableText(v.confirmed_at) && Array.isArray(v.warnings)
  && v.warnings.every(w => object(w) && w.severity === 'warning' && text(w.code) && text(w.message)
    && Array.isArray(w.path) && w.path.every(p => text(p) || integer(p)))
const detail: Check<ModelDetail> = (v): v is ModelDetail => object(v)
  && text(v.id) && nullableText(v.seed_key) && text(v.latest_version_id) && text(v.created_at)
  && integer(v.version_total) && Array.isArray(v.versions) && v.versions.every(version)
const list: Check<ModelList> = (v): v is ModelList => object(v) && integer(v.total)
  && Array.isArray(v.items) && v.items.every(m => object(m) && text(m.id) && nullableText(m.seed_key)
    && text(m.latest_version_id) && text(m.created_at) && text(m.scene_name) && status(m.status) && integer(m.version))
const trace: Check<Trace> = (v): v is Trace => object(v) && text(v.trace_id)
  && text(v.model_version_id) && integer(v.version) && text(v.current_state)
  && Array.isArray(v.trace_logs) && v.trace_logs.every(l => object(l) && text(l.node_id)
    && integer(l.step) && text(l.source) && text(l.event) && text(l.target)
    && (l.status === 'ACCEPTED' || l.status === 'REJECTED'))
const review: Check<Review> = (v): v is Review => object(v) && text(v.trace_id)
  && text(v.model_version_id) && integer(v.trace_version) && text(v.text) && object(v.usage)
  && Object.values(v.usage).every(integer)
const session: Check<{ authenticated: boolean }> = (v): v is { authenticated: boolean } =>
  object(v) && typeof v.authenticated === 'boolean'
const deletion: Check<{ deleted: true }> = (v): v is { deleted: true } =>
  object(v) && v.deleted === true

async function request<T>(
  path: string,
  check: Check<T>,
  body?: unknown,
  timeout = 10000,
  method = body === undefined ? 'GET' : 'POST',
): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    const response = await fetch(`/api${path}`, {
      method, credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal,
    })
    let value: unknown
    try { value = await response.json() } catch (error) {
      if (controller.signal.aborted) throw error
      throw new ApiError(response.status, 'invalid_response', '服务返回了无法读取的数据，请重试。')
    }
    if (!response.ok) {
      const error = object(value) && object(value.error) ? value.error : null
      throw new ApiError(response.status, error && text(error.code) ? error.code : 'request_failed',
        error && text(error.message) ? error.message : `请求失败（HTTP ${response.status}）。`)
    }
    if (!check(value)) throw new ApiError(response.status, 'invalid_response', '服务返回的数据不完整，请重新加载。')
    return value
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (controller.signal.aborted) throw new ApiError(0, 'timeout', '请求超时；请刷新当前数据后再决定是否重试。')
    throw new ApiError(0, 'network', '无法连接服务，请检查网络后重试。')
  } finally { clearTimeout(timer) }
}

const id = encodeURIComponent
export const api = {
  me: () => request('/auth/me', session),
  login: (password: string) => request('/auth/login', session, { password }),
  logout: () => request('/auth/logout', session, {}),
  listModels: (offset = 0) => request(`/fsm/models?limit=50&offset=${offset}`, list),
  getModel: (modelId: string, versionOffset = 0) => request(`/fsm/models/${id(modelId)}?version_limit=100&version_offset=${versionOffset}`, detail),
  generate: (user_input: string, input_type: InputType) => request('/fsm/models', detail, { user_input, input_type }, 215000),
  revise: (modelId: string, model_version_id: string, clarifications: string) => request(`/fsm/models/${id(modelId)}/clarifications`, detail, { model_version_id, clarifications }, 215000),
  confirm: (modelId: string, model_version_id: string, accept_defaults: boolean) => request(`/fsm/models/${id(modelId)}/confirm`, detail, { model_version_id, accept_defaults }),
  restoreVersion: (modelId: string, model_version_id: string, source_version_id: string) => request(`/fsm/models/${id(modelId)}/restore`, detail, { model_version_id, source_version_id }),
  deleteModel: (modelId: string, model_version_id: string) => request(`/fsm/models/${id(modelId)}`, deletion, { model_version_id }, 10000, 'DELETE'),
  createSimulation: (model_version_id: string) => request('/simulations', trace, { model_version_id }),
  step: (traceId: string, event_id: string, expected_version: number) => request(`/simulations/${id(traceId)}/steps`, trace, { event_id, expected_version }),
  undo: (traceId: string, expected_version: number) => request(`/simulations/${id(traceId)}/undo`, trace, { expected_version }),
  getTrace: (traceId: string) => request(`/traces/${id(traceId)}`, trace),
  review: (traceId: string, expected_version: number) => request(`/traces/${id(traceId)}/review`, review, { expected_version }, 80000),
}
export type StudioApi = typeof api
