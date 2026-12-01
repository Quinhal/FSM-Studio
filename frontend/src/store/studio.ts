import { api, ApiError, type StudioApi } from '../api/client'
import type { InputType, ModelDetail, ModelSummary, ModelVersion, Review, Trace } from '../types/api'

export const RESTORE_KEY = 'fsm-studio-selection'
export interface StudioState {
  auth: 'checking' | 'anonymous' | 'authenticated' | 'error'
  models: ModelSummary[]
  total: number
  offset: number
  selected: ModelDetail | null
  activeVersion: ModelVersion | null
  trace: Trace | null
  review: Review | null
  busy: string | null
  reviewBusy: boolean
  error: string | null
  notice: string | null
  traceStale: boolean
}
interface Selection { modelId: string | null; traceId: string | null }
type StoragePort = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
const initial = (): StudioState => ({ auth: 'checking', models: [], total: 0, offset: 0,
  selected: null, activeVersion: null, trace: null, review: null, busy: null,
  reviewBusy: false, error: null, notice: null, traceStale: false })
const message = (error: unknown) => error instanceof Error ? error.message : '操作失败，请重试。'
const modelMissing = (error: unknown) => error instanceof ApiError
  && error.status === 404 && error.code === 'not_found'

export class StudioStore {
  private state = initial()
  private listeners = new Set<() => void>()
  private epoch = 0
  private reviewToken = 0
  private reviewInFlight = false
  private selection: Selection = { modelId: null, traceId: null }
  private storage: StoragePort | null

  constructor(private readonly client: StudioApi = api, storage?: StoragePort | null) {
    try { this.storage = storage === undefined ? window.localStorage : storage } catch { this.storage = null }
    try {
      const saved: unknown = JSON.parse(this.storage?.getItem(RESTORE_KEY) ?? 'null')
      if (saved && typeof saved === 'object' && 'modelId' in saved && typeof saved.modelId === 'string') {
        this.selection = { modelId: saved.modelId, traceId: 'traceId' in saved && typeof saved.traceId === 'string' ? saved.traceId : null }
      }
    } catch { /* Disabled/corrupt browser storage never prevents online use. */ }
  }
  getSnapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private patch(change: Partial<StudioState>) {
    this.state = { ...this.state, ...change }
    this.listeners.forEach(listener => listener())
  }
  private remember(modelId: string | null, traceId: string | null) {
    this.selection = { modelId, traceId }
    try {
      if (modelId) this.storage?.setItem(RESTORE_KEY, JSON.stringify(this.selection))
      else this.storage?.removeItem(RESTORE_KEY)
    } catch { /* Browser persistence is optional; server persistence is authoritative. */ }
  }
  private invalidateReview() {
    this.reviewToken++
    this.patch({ review: null, reviewBusy: this.reviewInFlight })
  }
  private fail(error: unknown) {
    if (error instanceof ApiError && error.status === 401) {
      this.epoch++
      this.reviewToken++
      this.patch({ ...initial(), auth: 'anonymous', error: error.message })
    } else this.patch({ error: message(error) })
  }
  private async run(name: string, action: (epoch: number) => Promise<void>, publicAction = false) {
    if (this.state.busy || (!publicAction && this.state.auth !== 'authenticated')) return
    const epoch = this.epoch
    this.patch({ busy: name, error: null, notice: null })
    try { await action(epoch) } catch (error) { if (epoch === this.epoch) this.fail(error) }
    finally { if (epoch === this.epoch) this.patch({ busy: null }) }
  }
  private latest(model: ModelDetail) {
    const value = model.versions.find(v => v.id === model.latest_version_id)
    if (!value) throw new ApiError(200, 'invalid_response', '最新模型版本缺失，请重新加载。')
    return value
  }
  private async versionFor(model: ModelDetail, versionId: string): Promise<ModelVersion> {
    let page = model
    let offset = 0
    while (true) {
      const found = page.versions.find(v => v.id === versionId)
      if (found) return found
      if (!page.versions.length || offset + page.versions.length >= page.version_total) break
      offset += page.versions.length
      page = await this.client.getModel(model.id, offset)
    }
    throw new ApiError(404, 'version_missing', '推演对应的模型版本不存在，请重新选择模型。')
  }
  private acceptModel(model: ModelDetail) {
    this.invalidateReview()
    this.patch({ selected: model, activeVersion: this.latest(model), trace: null, traceStale: false })
    this.remember(model.id, null)
    // Refresh the visible summary without introducing a second asynchronous failure.
    const v = this.latest(model)
    const item: ModelSummary = { id: model.id, seed_key: model.seed_key, latest_version_id: v.id,
      created_at: model.created_at, scene_name: v.document.scene_name, status: v.status, version: v.version }
    this.patch({ models: this.state.models.map(m => m.id === model.id ? item : m) })
  }
  private async restore(epoch: number) {
    const listing = await this.client.listModels(0)
    if (epoch !== this.epoch) return
    this.patch({ models: listing.items, total: listing.total, offset: 0 })
    const saved = { ...this.selection }
    const modelId = saved.modelId ?? listing.items[0]?.id
    if (!modelId) return
    let model: ModelDetail
    try { model = await this.client.getModel(modelId) } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        if (modelMissing(error) && epoch === this.epoch) this.remember(null, null)
        throw new Error('上次打开的模型已不可用，请从模型库重新选择。')
      }
      throw error
    }
    if (epoch !== this.epoch) return
    this.patch({ selected: model, activeVersion: this.latest(model) })
    if (!saved.traceId) { this.remember(model.id, null); return }
    this.patch({ traceStale: true })
    const trace = await this.client.getTrace(saved.traceId)
    const activeVersion = await this.versionFor(model, trace.model_version_id)
    if (epoch !== this.epoch) return
    this.patch({ trace, activeVersion, traceStale: false })
  }
  bootstrap = async () => {
    if (this.state.auth === 'authenticated') return
    await this.run('bootstrap', async epoch => {
      this.patch({ auth: 'checking' })
      try {
        const session = await this.client.me()
        if (!session.authenticated) throw new ApiError(401, 'unauthenticated', '请先登录。')
      } catch (error) {
        if (epoch !== this.epoch) return
        if (error instanceof ApiError && error.status === 401) this.patch({ auth: 'anonymous' })
        else this.patch({ auth: 'error', error: message(error) })
        return
      }
      if (epoch !== this.epoch) return
      this.patch({ auth: 'authenticated' })
      await this.restore(epoch)
    }, true)
  }
  login = async (password: string) => this.run('login', async epoch => {
    const session = await this.client.login(password)
    if (!session.authenticated) throw new ApiError(401, 'unauthenticated', '登录未成功，请重试。')
    // A Secure cookie on HTTP may not have been written: verify the actual session.
    if (!(await this.client.me()).authenticated) throw new ApiError(401, 'unauthenticated', '登录会话未建立。')
    if (epoch !== this.epoch) return
    this.patch({ auth: 'authenticated' })
    await this.restore(epoch)
  }, true)
  logout = async () => {
    if (this.state.busy) return
    await this.run('logout', async epoch => {
      await this.client.logout()
      if (epoch !== this.epoch) return
      this.remember(null, null)
      this.reviewToken++
      this.patch({ ...initial(), auth: 'anonymous' })
    })
  }
  loadModels = async (offset = 0) => this.run('models', async epoch => {
    const listing = await this.client.listModels(offset)
    if (epoch === this.epoch) this.patch({ models: listing.items, total: listing.total, offset })
  })
  selectModel = async (id: string) => this.run('select', async epoch => {
    this.invalidateReview()
    this.patch({ selected: null, activeVersion: null, trace: null, traceStale: false })
    this.remember(id, null)
    const model = await this.client.getModel(id)
    if (epoch === this.epoch) this.acceptModel(model)
  })
  generate = async (userInput: string, inputType: InputType) => this.run('generate', async epoch => {
    this.invalidateReview()
    this.patch({ trace: null, traceStale: false })
    this.remember(this.state.selected?.id ?? null, null)
    const model = await this.client.generate(userInput, inputType)
    if (epoch === this.epoch) {
      this.acceptModel(model)
      try {
        const listing = await this.client.listModels(0)
        if (epoch === this.epoch) this.patch({ models: listing.items, total: listing.total, offset: 0 })
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) throw error
        throw new Error(`模型已创建，列表刷新失败；请刷新模型库，不要重复创建。${message(error)}`)
      }
    }
  })
  private requireLatest(): ModelDetail {
    const model = this.state.selected
    if (!model || this.state.activeVersion?.id !== model.latest_version_id) {
      throw new ApiError(409, 'historical_version', '请重新选择当前模型，回到最新版本后再修改规则。')
    }
    return model
  }
  private async recoverModel(modelId: string, epoch: number, original: unknown, preserveVersionId?: string) {
    if (original instanceof ApiError && original.status === 401) throw original
    try {
      const fresh = await this.client.getModel(modelId)
      if (epoch === this.epoch && fresh.latest_version_id !== preserveVersionId) this.acceptModel(fresh)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) throw error
      throw new Error(`${message(original)} 当前模型同步失败，请重新选择模型。`)
    }
    throw original
  }
  revise = async (clarifications: string) => this.run('revise', async epoch => {
    const model = this.requireLatest()
    this.invalidateReview()
    this.patch({ trace: null, traceStale: false })
    this.remember(model.id, null)
    try {
      const result = await this.client.revise(model.id, model.latest_version_id, clarifications)
      if (epoch === this.epoch) this.acceptModel(result)
    } catch (error) { await this.recoverModel(model.id, epoch, error) }
  })
  confirm = async (acceptDefaults: boolean) => this.run('confirm', async epoch => {
    const model = this.requireLatest()
    try {
      const result = await this.client.confirm(model.id, model.latest_version_id, acceptDefaults)
      if (epoch === this.epoch) this.acceptModel(result)
    } catch (error) { await this.recoverModel(model.id, epoch, error) }
  })
  readVersionPage = async (modelId: string, offset: number) => {
    const epoch = this.epoch
    try {
      return await this.client.getModel(modelId, offset)
    } catch (error) {
      if (epoch === this.epoch && error instanceof ApiError && error.status === 401) this.fail(error)
      throw error
    }
  }
  restoreVersion = async (modelId: string, baseVersionId: string, sourceVersionId: string) => this.run('restoreVersion', async epoch => {
    const selected = this.state.selected
    if (selected?.id !== modelId || selected.latest_version_id !== baseVersionId) {
      throw new Error('已打开其他案例或版本，请重新选择要恢复的历史版本。')
    }
    try {
      const result = await this.client.restoreVersion(modelId, baseVersionId, sourceVersionId)
      if (epoch === this.epoch) {
        this.acceptModel(result)
        this.patch({ notice: '已恢复历史规则。请确认新版本后再推演。' })
      }
    } catch (error) {
      if (error instanceof ApiError &&
        (error.code === 'version_conflict' || error.status === 0 || error.status >= 500 || error.code === 'invalid_response')) {
        return this.recoverModel(modelId, epoch, error, baseVersionId)
      }
      throw error
    }
  })
  deleteModel = async (modelId: string, versionId: string) => this.run('delete', async epoch => {
    const model = this.requireLatest()
    if (model.id !== modelId || model.latest_version_id !== versionId) return
    if (model.seed_key !== null) throw new Error('经典案例不能删除。')

    try {
      await this.client.deleteModel(modelId, versionId)
    } catch (error) {
      if (!(error instanceof ApiError)) throw error
      if (error.status === 409 && error.code === 'version_conflict') {
        return this.recoverModel(modelId, epoch, error)
      }
      if (!modelMissing(error)) {
        if (error.status !== 0 && error.status < 500 && error.code !== 'invalid_response') throw error
        // A lost response may follow a committed DELETE. Only read to confirm it.
        let absent = false
        try {
          await this.client.getModel(modelId)
        } catch (probeError) {
          if (probeError instanceof ApiError && probeError.status === 401) throw probeError
          absent = modelMissing(probeError)
        }
        if (!absent) throw new Error('删除结果暂未确认。请刷新页面核对模型库后再决定是否重试。')
      }
    }
    if (epoch !== this.epoch) return
    this.invalidateReview()
    this.remember(null, null)
    this.patch({
      selected: null, activeVersion: null, trace: null, traceStale: false,
      models: this.state.models.filter(item => item.id !== modelId),
      total: Math.max(0, this.state.total - 1),
    })
    try {
      const listing = await this.client.listModels(0)
      if (epoch === this.epoch) {
        this.patch({ models: listing.items, total: listing.total, offset: 0, notice: '案例已删除。' })
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) throw error
      throw new Error('案例已删除，模型库列表未能刷新。请点击「刷新列表」。')
    }
  })
  startSimulation = async () => this.run('start', async epoch => {
    const version = this.state.activeVersion
    if (!version || version.status !== 'confirmed') throw new Error('请先明确确认模型规则。')
    this.invalidateReview()
    const trace = await this.client.createSimulation(version.id)
    if (trace.model_version_id !== version.id) throw new Error('服务返回的推演版本不一致，请重新加载。')
    if (epoch === this.epoch) {
      this.patch({ trace, traceStale: false })
      this.remember(this.state.selected!.id, trace.trace_id)
    }
  })
  private async syncTrace(traceId: string, epoch: number, current = () => true) {
    const model = this.state.selected
    if (!model) throw new Error('请先重新加载模型。')
    const trace = await this.client.getTrace(traceId)
    if (trace.trace_id !== traceId) throw new Error('服务返回的轨迹标识不一致。')
    const activeVersion = await this.versionFor(model, trace.model_version_id)
    if (epoch === this.epoch && current()) {
      this.patch({ trace, activeVersion, traceStale: false })
      this.remember(model.id, trace.trace_id)
    }
  }
  private async changeTrace(kind: 'step' | 'undo', eventId?: string) {
    await this.run(kind, async epoch => {
      const trace = this.state.trace
      if (!trace || this.state.traceStale) throw new Error('请先同步真实轨迹。')
      if (kind === 'undo' && !trace.trace_logs.length) throw new Error('当前没有可撤销的事件。')
      this.invalidateReview()
      try {
        const next = kind === 'step' ? await this.client.step(trace.trace_id, eventId!, trace.version)
          : await this.client.undo(trace.trace_id, trace.version)
        if (next.trace_id !== trace.trace_id || next.model_version_id !== trace.model_version_id || next.version <= trace.version) {
          throw new Error('服务返回的轨迹版本不一致，正在重新同步。')
        }
        if (epoch === this.epoch) this.patch({ trace: next, traceStale: false })
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) throw error
        if (epoch !== this.epoch) return
        this.patch({ traceStale: true })
        try { await this.syncTrace(trace.trace_id, epoch) } catch (syncError) {
          if (syncError instanceof ApiError && syncError.status === 401) throw syncError
          throw new Error(`${message(error)} 轨迹同步失败；继续操作前请点击同步轨迹。`)
        }
        throw new Error(`${message(error)} 已重新读取真实轨迹，请检查结果后继续。`)
      }
    })
  }
  step = async (eventId: string) => this.changeTrace('step', eventId)
  undo = async () => this.changeTrace('undo')
  refreshTrace = async () => this.run('refresh', async epoch => {
    const id = this.state.trace?.trace_id ?? this.selection.traceId
    if (!id) throw new Error('当前没有可恢复的推演。')
    this.invalidateReview()
    this.patch({ traceStale: true })
    await this.syncTrace(id, epoch)
  })
  review = async () => {
    const trace = this.state.trace
    if (this.state.auth !== 'authenticated' || this.state.busy || this.reviewInFlight || this.state.traceStale || !trace) return
    const epoch = this.epoch
    const token = ++this.reviewToken
    this.reviewInFlight = true
    this.patch({ reviewBusy: true, review: null, error: null })
    try {
      const result = await this.client.review(trace.trace_id, trace.version)
      if (epoch !== this.epoch || token !== this.reviewToken) return
      const current = this.state.trace
      if (current?.trace_id === result.trace_id && current.version === result.trace_version
        && current.model_version_id === result.model_version_id) this.patch({ review: result })
      else this.patch({ error: '轨迹已变化，本次复盘已丢弃，请按当前轨迹重新复盘。' })
    } catch (error) {
      if (epoch === this.epoch && token === this.reviewToken) {
        if (error instanceof ApiError && error.status === 409) {
          this.patch({ traceStale: true })
          try { await this.syncTrace(trace.trace_id, epoch, () => token === this.reviewToken) } catch (syncError) {
            if (epoch === this.epoch && token === this.reviewToken) this.fail(syncError)
          }
        }
        if (epoch === this.epoch && token === this.reviewToken) this.fail(error)
      }
    } finally {
      this.reviewInFlight = false
      // A stale request may release only its own activity flag, never its result/error.
      if (this.state.auth === 'authenticated' && this.state.reviewBusy) this.patch({ reviewBusy: false })
    }
  }
  clearError = async () => { this.patch({ error: null, notice: null }) }
}
