import { describe, expect, it, vi } from 'vitest'
import { ApiError, type StudioApi } from '../api/client'
import type { ModelDetail, ModelSummary, ModelVersion, Review, Trace } from '../types/api'
import { RESTORE_KEY, StudioStore } from './studio'

function model(status: 'pending' | 'confirmed' = 'confirmed', version = 1): ModelDetail {
  return { id: 'model', seed_key: 'traffic_light', latest_version_id: `v${version}`, created_at: 'now', version_total: version,
    versions: [{ id: `v${version}`, model_id: 'model', version, status, warnings: [], created_at: 'now', confirmed_at: status === 'confirmed' ? 'now' : null,
      document: { is_valid_input: true, rejection_reason: null, scene_name: '信号灯', summary: '循环', initial_state: 'red',
        states: [{ id: 'red', label: '红灯', type: 'initial', description: '' }, { id: 'green', label: '绿灯', type: 'normal', description: '' }],
        events: [{ id: 'tick', label: '计时' }], transitions: [{ source: 'red', event: 'tick', target: 'green', condition_note: '' }], ambiguities: [] } }] }
}
function summary(value: ModelDetail): ModelSummary {
  return { id: value.id, seed_key: value.seed_key, latest_version_id: value.latest_version_id, created_at: value.created_at,
    scene_name: value.versions[0].document.scene_name, status: value.versions[0].status, version: value.versions[0].version }
}
function trace(version = 0): Trace {
  return { trace_id: 'trace', model_version_id: 'v1', version, current_state: version ? 'green' : 'red', trace_logs: version ? [
    { node_id: 'node', step: 1, source: 'red', event: 'tick', target: 'green', status: 'ACCEPTED' },
  ] : [] }
}
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function setup(value = model(), storage: Storage | null = null) {
  const client = {
    me: vi.fn().mockResolvedValue({ authenticated: true }), login: vi.fn().mockResolvedValue({ authenticated: true }),
    logout: vi.fn().mockResolvedValue({ authenticated: false }), listModels: vi.fn().mockResolvedValue({ items: [summary(value)], total: 1 }),
    getModel: vi.fn().mockResolvedValue(value), generate: vi.fn().mockResolvedValue(value), revise: vi.fn().mockResolvedValue(model('pending', 2)),
    confirm: vi.fn().mockResolvedValue(model()), createSimulation: vi.fn().mockResolvedValue(trace()),
    deleteModel: vi.fn().mockResolvedValue({ deleted: true }),
    restoreVersion: vi.fn().mockResolvedValue(value),
    step: vi.fn().mockResolvedValue(trace(1)), undo: vi.fn().mockResolvedValue({ ...trace(), version: 2 }),
    getTrace: vi.fn().mockResolvedValue(trace(1)), review: vi.fn().mockResolvedValue({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0, text: '复盘', usage: {} }),
  } satisfies StudioApi
  return { client, store: new StudioStore(client, storage) }
}

describe('StudioStore authoritative flow', () => {
  it('keeps the displayed trace if a failed rollback did not change the latest version', async () => {
    localStorage.clear()
    const current = model('confirmed', 2)
    const { store, client } = setup({
      ...current,
      versions: [...current.versions, ...model().versions],
    }, localStorage)
    const active = { ...trace(), model_version_id: 'v2' }
    client.createSimulation.mockResolvedValueOnce(active)
    await store.bootstrap()
    await store.startSimulation()
    client.restoreVersion.mockRejectedValueOnce(new ApiError(503, 'database_busy', '请稍后重试'))
    await store.restoreVersion('model', 'v2', 'v1')
    expect(client.getModel).toHaveBeenLastCalledWith('model')
    expect(store.getSnapshot().trace).toEqual(active)
    expect(store.getSnapshot().error).toBe('请稍后重试')
    expect(JSON.parse(localStorage.getItem(RESTORE_KEY)!)).toEqual({ modelId: 'model', traceId: 'trace' })
  })
  it('clears the deleted selection and its trace even if refreshing the library fails', async () => {
    localStorage.clear()
    const { store, client } = setup({ ...model(), seed_key: null }, localStorage)
    await store.bootstrap()
    await store.startSimulation()
    client.listModels.mockRejectedValueOnce(new ApiError(0, 'network', '离线'))
    await store.deleteModel('model', 'v1')
    expect(client.deleteModel).toHaveBeenCalledExactlyOnceWith('model', 'v1')
    expect(store.getSnapshot()).toMatchObject({ selected: null, activeVersion: null, trace: null, models: [], total: 0 })
    expect(store.getSnapshot().error).toMatch(/案例已删除.*刷新列表/)
    expect(localStorage.getItem(RESTORE_KEY)).toBeNull()
  })
  it('requires another confirmation after a concurrent revision', async () => {
    const { store, client } = setup({ ...model(), seed_key: null })
    await store.bootstrap()
    client.deleteModel.mockRejectedValueOnce(new ApiError(409, 'version_conflict', '查看最新版本'))
    client.getModel.mockResolvedValueOnce({ ...model('pending', 2), seed_key: null })
    await store.deleteModel('model', 'v1')
    expect(client.deleteModel).toHaveBeenCalledExactlyOnceWith('model', 'v1')
    expect(store.getSnapshot().activeVersion?.id).toBe('v2')
    expect(store.getSnapshot().error).toBe('查看最新版本')
    await store.deleteModel('model', 'v1')
    expect(client.deleteModel).toHaveBeenCalledTimes(1)
  })
  it('verifies a lost deletion response by reading the model without retrying the write', async () => {
    localStorage.clear()
    const { store, client } = setup({ ...model(), seed_key: null }, localStorage)
    await store.bootstrap()
    client.deleteModel.mockRejectedValueOnce(new ApiError(0, 'timeout', '超时'))
    client.getModel.mockRejectedValueOnce(new ApiError(404, 'not_found', '不存在'))
    client.listModels.mockResolvedValueOnce({ items: [], total: 0 })
    await store.deleteModel('model', 'v1')
    expect(client.deleteModel).toHaveBeenCalledTimes(1)
    expect(client.getModel).toHaveBeenLastCalledWith('model')
    expect(store.getSnapshot()).toMatchObject({ selected: null, total: 0, notice: '案例已删除。', error: null })
    expect(localStorage.getItem(RESTORE_KEY)).toBeNull()
  })
  it('restores session and first model; requires confirmation before simulation', async () => {
    const { store, client } = setup(model('pending'))
    await store.bootstrap()
    expect(store.getSnapshot().auth).toBe('authenticated')
    await store.startSimulation()
    expect(client.createSimulation).not.toHaveBeenCalled()
    expect(store.getSnapshot().error).toMatch(/先明确确认/)
    await store.confirm(true)
    expect(client.confirm).toHaveBeenCalledWith('model', 'v1', true)
    await store.startSimulation()
    expect(store.getSnapshot().trace).toEqual(trace())
  })
  it('exposes anonymous and recoverable service failure during bootstrap', async () => {
    const { store, client } = setup()
    client.me.mockRejectedValueOnce(new ApiError(401, 'unauthenticated', '登录'))
    await store.bootstrap()
    expect(store.getSnapshot().auth).toBe('anonymous')
    expect(store.getSnapshot().error).toBeNull()
    client.me.mockRejectedValueOnce(new ApiError(503, 'offline', '离线'))
    await store.bootstrap()
    expect(store.getSnapshot().auth).toBe('error')
    await store.bootstrap()
    expect(store.getSnapshot().auth).toBe('authenticated')
  })
  it('verifies the login cookie through me rather than trusting login success', async () => {
    const { store, client } = setup()
    client.me.mockRejectedValue(new ApiError(401, 'unauthenticated', '会话未写入'))
    await store.login('password')
    expect(store.getSnapshot().auth).toBe('anonymous')
    expect(client.listModels).not.toHaveBeenCalled()
  })
  it('synchronously locks repeated steps and adopts only the server result', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const pending = deferred<Trace>()
    client.step.mockReturnValueOnce(pending.promise)
    const first = store.step('tick')
    await store.step('tick')
    expect(client.step).toHaveBeenCalledTimes(1)
    expect(store.getSnapshot().trace?.current_state).toBe('red')
    pending.resolve(trace(1)); await first
    expect(store.getSnapshot().trace?.current_state).toBe('green')
    await store.undo()
    expect(client.undo).toHaveBeenCalledWith('trace', 1)
    expect(store.getSnapshot().trace?.version).toBe(2)
    expect(store.getSnapshot().trace?.trace_logs).toEqual([])
  })
  it('does not resend an uncertain step, instead reads current server state', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    client.step.mockRejectedValueOnce(new ApiError(0, 'timeout', '超时'))
    await store.step('tick')
    expect(client.step).toHaveBeenCalledTimes(1)
    expect(client.getTrace).toHaveBeenCalledWith('trace')
    expect(store.getSnapshot().trace?.version).toBe(1)
    expect(store.getSnapshot().traceStale).toBe(false)
    expect(store.getSnapshot().error).toMatch(/已重新读取真实轨迹/)
  })
  it('blocks mutation after failed synchronization until explicit refresh succeeds', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    client.step.mockRejectedValueOnce(new ApiError(409, 'version_conflict', '版本冲突'))
    client.getTrace.mockRejectedValueOnce(new ApiError(0, 'network', '离线'))
    await store.step('tick')
    expect(store.getSnapshot().traceStale).toBe(true)
    await store.step('tick')
    expect(client.step).toHaveBeenCalledTimes(1)
    await store.refreshTrace()
    expect(store.getSnapshot().traceStale).toBe(false)
    await store.undo()
    expect(client.undo).toHaveBeenCalledWith('trace', 1)
  })
  it('clears private screen state on 401 without losing recoverable identifiers', async () => {
    localStorage.clear()
    const { store, client } = setup(model(), localStorage)
    await store.bootstrap(); await store.startSimulation()
    client.step.mockRejectedValueOnce(new ApiError(401, 'unauthenticated', '会话已过期'))
    await store.step('tick')
    expect(store.getSnapshot()).toMatchObject({ auth: 'anonymous', selected: null, trace: null, busy: null })
    expect(JSON.parse(localStorage.getItem(RESTORE_KEY)!)).toEqual({ modelId: 'model', traceId: 'trace' })
  })
  it('ignores a review arriving after Undo/new branch and accepts matching review only', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const pending = deferred<Review>()
    client.review.mockReturnValueOnce(pending.promise)
    const reviewTask = store.review()
    expect(store.getSnapshot().reviewBusy).toBe(true)
    await store.step('tick')
    pending.resolve({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0, text: '旧路径', usage: {} })
    await reviewTask
    expect(store.getSnapshot().review).toBeNull()
    client.review.mockResolvedValueOnce({ trace_id: 'trace', model_version_id: 'v1', trace_version: 1, text: '新路径', usage: {} })
    await store.review()
    expect(store.getSnapshot().review?.text).toBe('新路径')
    await store.undo()
    expect(store.getSnapshot().review).toBeNull()
  })
  it('discards late review after selecting a different model', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const pending = deferred<Review>()
    client.review.mockReturnValueOnce(pending.promise)
    const task = store.review()
    client.getModel.mockResolvedValueOnce({ ...model(), id: 'other' })
    await store.selectModel('other')
    pending.resolve({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0, text: '旧模型', usage: {} })
    await task
    expect(store.getSnapshot().selected?.id).toBe('other')
    expect(store.getSnapshot().review).toBeNull()
    expect(store.getSnapshot().trace).toBeNull()
  })
  it('does not let review conflict recovery restore a trace after a model switch', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const sync = deferred<Trace>()
    client.review.mockRejectedValueOnce(new ApiError(409, 'version_conflict', '轨迹变化'))
    client.getTrace.mockReturnValueOnce(sync.promise)
    const pending = store.review()
    await vi.waitFor(() => expect(client.getTrace).toHaveBeenCalled())
    client.getModel.mockResolvedValueOnce({ ...model(), id: 'other' })
    await store.selectModel('other')
    sync.resolve(trace(1)); await pending
    expect(store.getSnapshot()).toMatchObject({ trace: null, review: null, error: null, traceStale: false })
    expect(store.getSnapshot().selected?.id).toBe('other')
  })
  it('clears the previous trace when beginning a failed model generation', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    client.generate.mockRejectedValueOnce(new ApiError(503, 'llm_not_configured', '未配置'))
    await store.generate('新规则', 'code')
    expect(store.getSnapshot().trace).toBeNull()
    expect(store.getSnapshot().selected?.id).toBe('model')
    expect(store.getSnapshot().error).toBe('未配置')
  })
  it('keeps a successfully generated model when the secondary list refresh fails', async () => {
    const { store, client } = setup()
    await store.bootstrap()
    const created = { ...model('pending'), id: 'created' }
    client.generate.mockResolvedValueOnce(created)
    client.listModels.mockRejectedValueOnce(new ApiError(0, 'network', '网络错误'))
    await store.generate('新规则', 'natural_language')
    expect(store.getSnapshot().selected?.id).toBe('created')
    expect(store.getSnapshot().error).toMatch(/模型已创建.*不要重复创建/)
    expect(client.generate).toHaveBeenCalledTimes(1)
  })
  it('clears a deleted model restore identifier and provides a model-library recovery message', async () => {
    localStorage.clear()
    localStorage.setItem(RESTORE_KEY, JSON.stringify({ modelId: 'missing', traceId: 'old-trace' }))
    const { store, client } = setup(model(), localStorage)
    client.getModel.mockRejectedValueOnce(new ApiError(404, 'not_found', '不存在'))
    await store.bootstrap()
    expect(store.getSnapshot().auth).toBe('authenticated')
    expect(store.getSnapshot().models).toHaveLength(1)
    expect(store.getSnapshot().selected).toBeNull()
    expect(store.getSnapshot().error).toMatch(/从模型库重新选择/)
    expect(localStorage.getItem(RESTORE_KEY)).toBeNull()
    await store.selectModel('model')
    expect(store.getSnapshot().activeVersion?.id).toBe('v1')
  })
  it('does not start a second review while an invalidated request is still running', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const pending = deferred<Review>()
    client.review.mockReturnValueOnce(pending.promise)
    const request = store.review()
    await store.step('tick')
    expect(store.getSnapshot().reviewBusy).toBe(true)
    await store.review()
    expect(client.review).toHaveBeenCalledTimes(1)
    pending.resolve({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0, text: '旧路径', usage: {} })
    await request
    expect(store.getSnapshot().reviewBusy).toBe(false)
    expect(store.getSnapshot().review).toBeNull()
    await store.review()
    expect(client.review).toHaveBeenCalledTimes(2)
  })
  it('releases an old review after logout and login without restoring its result', async () => {
    const { store, client } = setup()
    await store.bootstrap(); await store.startSimulation()
    const pending = deferred<Review>()
    client.review.mockReturnValueOnce(pending.promise)
    const request = store.review()
    await store.logout(); await store.login('password'); await store.startSimulation()
    await store.review()
    expect(client.review).toHaveBeenCalledTimes(1)
    pending.reject(new ApiError(503, 'offline', '旧请求错误'))
    await request
    expect(store.getSnapshot()).toMatchObject({ auth: 'authenticated', reviewBusy: false, review: null, error: null })
    await store.review()
    expect(client.review).toHaveBeenCalledTimes(2)
  })
  it('refreshes a conflicting confirmation and leaves partial clarification pending', async () => {
    const { store, client } = setup(model('pending'))
    await store.bootstrap()
    client.confirm.mockRejectedValueOnce(new ApiError(409, 'version_conflict', '新版已出现'))
    client.getModel.mockResolvedValueOnce(model('pending', 2))
    await store.confirm(true)
    expect(store.getSnapshot().activeVersion?.id).toBe('v2')
    expect(store.getSnapshot().error).toBe('新版已出现')
    const partial = model('pending', 3)
    partial.versions[0].document.ambiguities = [{ id: 'a', quote: '规则', question: '还有什么条件？', options: [], default_assumption: '保持' }]
    client.revise.mockResolvedValueOnce(partial)
    await store.revise('只回答第一个歧义')
    expect(client.revise).toHaveBeenCalledWith('model', 'v2', '只回答第一个歧义')
    expect(store.getSnapshot().activeVersion?.document.ambiguities).toHaveLength(1)
    await store.startSimulation()
    expect(client.createSimulation).not.toHaveBeenCalled()
  })
  it('recovers historical trace model by paging without substituting the latest rules', async () => {
    localStorage.clear()
    localStorage.setItem(RESTORE_KEY, JSON.stringify({ modelId: 'model', traceId: 'trace' }))
    const newest = model('pending', 102)
    newest.versions = Array.from({ length: 100 }, (_, i) => ({ ...model('confirmed', 102 - i).versions[0] }))
    const old: ModelVersion = model().versions[0]
    const { store, client } = setup(newest, localStorage)
    client.getModel.mockResolvedValueOnce(newest).mockResolvedValueOnce({ ...newest, versions: [model('confirmed', 2).versions[0], old] })
    await store.bootstrap()
    expect(client.getModel).toHaveBeenLastCalledWith('model', 100)
    expect(store.getSnapshot().activeVersion?.id).toBe('v1')
    expect(store.getSnapshot().selected?.latest_version_id).toBe('v102')
    await store.revise('变化')
    expect(client.revise).not.toHaveBeenCalled()
    expect(store.getSnapshot().error).toMatch(/最新版本/)
  })
  it('persists only identifiers and logout clears them', async () => {
    localStorage.clear()
    const { store } = setup(model(), localStorage)
    await store.login('secret'); await store.startSimulation()
    expect(localStorage.getItem(RESTORE_KEY)).toBe('{"modelId":"model","traceId":"trace"}')
    await store.logout()
    expect(localStorage.getItem(RESTORE_KEY)).toBeNull()
    expect(store.getSnapshot().auth).toBe('anonymous')
  })
  it('storage denial does not prevent using server state', async () => {
    const storage = { getItem: () => { throw new Error('denied') }, setItem: () => { throw new Error('denied') }, removeItem: () => { throw new Error('denied') } }
    const { client } = setup()
    const store = new StudioStore(client, storage)
    await store.bootstrap(); await store.startSimulation(); await store.logout()
    expect(store.getSnapshot().auth).toBe('anonymous')
  })
})
