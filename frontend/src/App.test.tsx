import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { ApiError, type StudioApi } from './api/client'
import { RESTORE_KEY, StudioStore } from './store/studio'
import type { ModelDetail, ModelVersion, Review, Trace } from './types/api'
import type { Ambiguity } from './types/fsm'

vi.mock('./components/StateGraph', () => ({
  StateGraph: ({ document, currentState }: { document: { scene_name: string }; currentState?: string }) =>
    <div data-testid="graph">{document.scene_name} / {currentState ?? '尚未推演'}</div>,
}))

function model(status: 'pending' | 'confirmed' = 'pending', number = 1, ambiguities = true): ModelDetail {
  const questions: Ambiguity[] = [
    { id: 'start', quote: '启动灯色', question: '启动时亮什么灯？', options: ['默认红灯', '默认绿灯'], default_assumption: '红灯启动' },
    { id: 'reset', quote: '复位行为', question: '是否支持手动复位？', options: ['支持复位', '不支持复位'], default_assumption: '没有复位事件' },
  ]
  const version: ModelVersion = {
    id: `v${number}`, model_id: 'model', version: number, status, created_at: 'now', confirmed_at: status === 'confirmed' ? 'now' : null, warnings: [],
    document: { is_valid_input: true, rejection_reason: null, scene_name: '交通信号灯', summary: '计时事件驱动灯色切换。', initial_state: 'red',
      states: [{ id: 'red', label: '红灯', type: 'initial', description: '禁止通行' }, { id: 'green', label: '绿灯', type: 'normal', description: '允许通行' }],
      events: [{ id: 'tick', label: '计时结束' }], transitions: [{ source: 'red', event: 'tick', target: 'green', condition_note: '' }],
      ambiguities: ambiguities ? questions : [],
    },
  }
  return { id: 'model', seed_key: 'traffic_light', latest_version_id: version.id, created_at: 'now', version_total: number, versions: [version] }
}

function trace(version = 0): Trace {
  return { trace_id: 'trace', model_version_id: 'v1', version, current_state: version ? 'green' : 'red', trace_logs: version ? [
    { node_id: 'node-1', step: 1, source: 'red', event: 'tick', target: 'green', status: 'ACCEPTED' },
  ] : [] }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function setup(value = model(), restoredTrace?: Trace) {
  const latest = value.versions[0]
  const client = {
    me: vi.fn().mockResolvedValue({ authenticated: true }),
    login: vi.fn().mockResolvedValue({ authenticated: true }), logout: vi.fn().mockResolvedValue({ authenticated: false }),
    listModels: vi.fn().mockResolvedValue({ items: [{ id: value.id, seed_key: value.seed_key, latest_version_id: value.latest_version_id,
      created_at: value.created_at, scene_name: latest.document.scene_name, status: latest.status, version: latest.version }], total: 1 }),
    getModel: vi.fn().mockResolvedValue(value), generate: vi.fn().mockResolvedValue(value), revise: vi.fn().mockResolvedValue(model('pending', 2)),
    confirm: vi.fn().mockResolvedValue(model('confirmed')), createSimulation: vi.fn().mockResolvedValue(trace()),
    deleteModel: vi.fn().mockResolvedValue({ deleted: true }),
    restoreVersion: vi.fn().mockResolvedValue(value),
    step: vi.fn().mockResolvedValue(trace(1)), undo: vi.fn().mockResolvedValue({ ...trace(), version: 2 }),
    getTrace: vi.fn().mockResolvedValue(restoredTrace ?? trace()),
    review: vi.fn().mockResolvedValue({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0, text: '### 本次结论\n尚未触发事件。', usage: {} }),
  } satisfies StudioApi
  const storage = {
    getItem: vi.fn((key: string) => key === RESTORE_KEY && restoredTrace ? JSON.stringify({ modelId: value.id, traceId: restoredTrace.trace_id }) : null),
    setItem: vi.fn(), removeItem: vi.fn(),
  }
  return { client, store: new StudioStore(client, storage), storage }
}

async function openStudio(value = model(), restoredTrace?: Trace) {
  const fixture = setup(value, restoredTrace)
  render(<App store={fixture.store} />)
  await screen.findByRole('heading', { name: '规则确认台' })
  await waitFor(() => expect(fixture.store.getSnapshot().busy).toBeNull())
  return fixture
}

describe('FSM Studio user flows', () => {
  it('restores a session, displays its model, and never starts a trace automatically', async () => {
    const { client } = await openStudio()
    expect(screen.getByRole('heading', { name: '交通信号灯', level: 1 })).toBeVisible()
    expect(await screen.findByTestId('graph')).toHaveTextContent('尚未推演')
    expect(screen.getByRole('heading', { name: '先确认，再推演' })).toBeVisible()
    expect(screen.queryByRole('button', { name: '开始推演' })).not.toBeInTheDocument()
    expect(client.createSimulation).not.toHaveBeenCalled()
  })

  it('recovers a failed session check through the visible reconnect action', async () => {
    const { client, store } = setup()
    client.me.mockRejectedValueOnce(new ApiError(503, 'offline', '服务暂不可用'))
    render(<App store={store} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('服务暂不可用')
    await userEvent.click(screen.getByRole('button', { name: '重新连接' }))
    expect(await screen.findByRole('heading', { name: '规则确认台' })).toBeVisible()
    expect(client.me).toHaveBeenCalledTimes(2)
  })

  it('allows retrying an invalid password and verifies the resulting cookie session', async () => {
    const { client, store } = setup()
    client.me.mockRejectedValueOnce(new ApiError(401, 'unauthenticated', '请登录'))
    client.login.mockRejectedValueOnce(new ApiError(401, 'invalid_password', '共享口令不正确'))
    render(<App store={store} />)
    await userEvent.type(await screen.findByLabelText('共享口令'), 'incorrect')
    await userEvent.click(screen.getByRole('button', { name: '进入工作台' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('共享口令不正确')
    await userEvent.clear(screen.getByLabelText('共享口令'))
    await userEvent.type(screen.getByLabelText('共享口令'), 'correct-password')
    await userEvent.click(screen.getByRole('button', { name: '进入工作台' }))
    expect(await screen.findByRole('heading', { name: '规则确认台' })).toBeVisible()
    expect(client.login).toHaveBeenLastCalledWith('correct-password')
    expect(client.me).toHaveBeenCalledTimes(2)
  })

  it('requires explicit acknowledgement and defaults acceptance while allowing nonblocking warnings', async () => {
    const value = model()
    value.versions[0].warnings = [{ severity: 'warning', code: 'unreachable_state', path: ['states', 2], message: '孤立环从初始状态不可达，请核对。' }]
    const { client } = await openStudio(value)
    expect(screen.getByRole('note')).toHaveTextContent('不影响确认')
    const confirm = screen.getByRole('button', { name: '确认此版本，允许推演' })
    expect(confirm).toBeDisabled()
    await userEvent.click(screen.getByLabelText('我已核对状态与转移规则'))
    expect(confirm).toBeDisabled()
    await userEvent.click(screen.getByLabelText('明确接受当前全部剩余默认假设'))
    expect(confirm).toBeEnabled()
    await userEvent.click(confirm)
    expect(await screen.findByRole('button', { name: '开始推演' })).toBeEnabled()
    expect(client.confirm).toHaveBeenCalledWith('model', 'v1', true)
    expect(client.createSimulation).not.toHaveBeenCalled()
  })

  it('submits partial answers, retains unresolved assumptions, then still requires confirmation after all answers', async () => {
    const { client } = await openStudio()
    const partial = model('pending', 2)
    partial.versions[0].document.ambiguities = [partial.versions[0].document.ambiguities[1]]
    client.revise.mockResolvedValueOnce(partial)
    await userEvent.selectOptions(screen.getAllByLabelText('澄清选择')[0], '默认红灯')
    await userEvent.click(screen.getByRole('button', { name: '提交反馈并生成修订版本' }))
    await waitFor(() => expect(screen.getAllByLabelText('澄清选择')).toHaveLength(1))
    expect(client.revise).toHaveBeenLastCalledWith('model', 'v1', '启动时亮什么灯？\n我的选择：默认红灯')
    expect(screen.getByRole('heading', { name: '先确认，再推演' })).toBeVisible()
    expect(screen.getByLabelText('我已核对状态与转移规则')).not.toBeChecked()
    client.revise.mockResolvedValueOnce(model('pending', 3, false))
    await userEvent.selectOptions(screen.getByLabelText('澄清选择'), '不支持复位')
    await userEvent.click(screen.getByRole('button', { name: '提交反馈并生成修订版本' }))
    expect(await screen.findByText(/没有待澄清的歧义/)).toBeVisible()
    expect(screen.getByRole('button', { name: '确认此版本，允许推演' })).toBeDisabled()
    expect(screen.queryByLabelText('明确接受当前全部剩余默认假设')).not.toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('我已核对状态与转移规则'))
    expect(screen.getByRole('button', { name: '确认此版本，允许推演' })).toBeEnabled()
    expect(client.confirm).not.toHaveBeenCalled()
  })

  it('starts a confirmed model and disables repeated event or Undo commands while waiting', async () => {
    const { client } = await openStudio(model('confirmed'))
    await userEvent.click(screen.getByRole('button', { name: '开始推演' }))
    const tick = await screen.findByRole('button', { name: /计时结束/ })
    expect(screen.getByRole('button', { name: '撤销上一步（Undo）' })).toBeDisabled()
    const pending = deferred<Trace>()
    client.step.mockReturnValueOnce(pending.promise)
    await userEvent.dblClick(tick)
    expect(client.step).toHaveBeenCalledTimes(1)
    expect(tick).toBeDisabled()
    expect(screen.getByRole('button', { name: '撤销上一步（Undo）' })).toBeDisabled()
    await act(async () => pending.resolve(trace(1)))
    expect(await screen.findByTestId('graph')).toHaveTextContent('green')
    const undo = deferred<Trace>()
    client.undo.mockReturnValueOnce(undo.promise)
    await userEvent.dblClick(screen.getByRole('button', { name: '撤销上一步（Undo）' }))
    expect(client.undo).toHaveBeenCalledTimes(1)
    expect(tick).toBeDisabled()
    await act(async () => undo.resolve({ ...trace(), version: 2 }))
    expect(screen.getByTestId('graph')).toHaveTextContent('red')
    expect(screen.getByRole('button', { name: '撤销上一步（Undo）' })).toBeDisabled()
    expect(client.undo).toHaveBeenCalledWith('trace', 1)
  })

  it('presents rejected events as unchanged state and permits undoing that attempt', async () => {
    const { client } = await openStudio(model('confirmed'))
    await userEvent.click(screen.getByRole('button', { name: '开始推演' }))
    await screen.findByRole('button', { name: /计时结束/ })
    await userEvent.click(screen.getByText('测试其他事件'))
    await userEvent.type(screen.getByLabelText('事件 ID'), 'unknown')
    client.step.mockResolvedValueOnce({ ...trace(), version: 1, trace_logs: [
      { node_id: 'rejected', step: 1, source: 'red', event: 'unknown', target: 'red', status: 'REJECTED' },
    ] })
    await userEvent.click(screen.getByRole('button', { name: '尝试事件' }))
    expect(await screen.findByText('已拦截：当前状态未定义此事件，状态保持不变。')).toBeVisible()
    expect(screen.getByTestId('graph')).toHaveTextContent('red')
    expect(screen.getByRole('button', { name: '撤销上一步（Undo）' })).toBeEnabled()
  })

  it('shows review loading, renders safe text and removes the old review after a step', async () => {
    const { client } = await openStudio(model('confirmed'))
    await userEvent.click(screen.getByRole('button', { name: '开始推演' }))
    const pending = deferred<Review>()
    client.review.mockReturnValueOnce(pending.promise)
    await userEvent.click(await screen.findByRole('button', { name: '生成复盘' }))
    expect(screen.getByRole('button', { name: '正在复盘…' })).toBeDisabled()
    expect(screen.getByText('正在整理本次轨迹，请稍候…')).toBeVisible()
    expect(screen.getByRole('button', { name: /计时结束/ })).toBeEnabled()
    await act(async () => pending.resolve({ trace_id: 'trace', model_version_id: 'v1', trace_version: 0,
      text: '### 本次结论\n<img src=x onerror=alert(1)>\n当前红灯，尚未操作。', usage: {} }))
    const article = screen.getByRole('article', { name: '轨迹复盘内容' })
    expect(within(article).getByRole('heading', { name: '本次结论' })).toBeVisible()
    expect(article).toHaveTextContent('<img src=x onerror=alert(1)>')
    expect(article.querySelector('img')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /计时结束/ }))
    expect(screen.queryByRole('article', { name: '轨迹复盘内容' })).not.toBeInTheDocument()
  })

  it('switches to code input and submits the entered source as modeling text', async () => {
    const { client } = await openStudio()
    await userEvent.click(screen.getByRole('button', { name: '＋ 新建模型' }))
    await userEvent.selectOptions(screen.getByLabelText('输入方式'), 'code')
    expect(screen.getByRole('button', { name: '生成状态机 →' })).toBeDisabled()
    await userEvent.type(screen.getByLabelText('场景规则'), 'if state == "red": state = "green"')
    const pending = deferred<ModelDetail>()
    client.generate.mockReturnValueOnce(pending.promise)
    await userEvent.click(screen.getByRole('button', { name: '生成状态机 →' }))
    expect(screen.getByRole('button', { name: '正在生成…' })).toBeDisabled()
    expect(screen.getByLabelText('场景规则')).toBeDisabled()
    expect(client.generate).toHaveBeenCalledWith('if state == "red": state = "green"', 'code')
    const generated = model()
    generated.id = 'generated'
    generated.versions[0].model_id = 'generated'
    await act(async () => pending.resolve(generated))
    expect(await screen.findByRole('heading', { name: '规则确认台' })).toBeVisible()
  })

  it('keeps a failed generation editable for an explicit retry', async () => {
    const { client } = await openStudio()
    await userEvent.click(screen.getByRole('button', { name: '＋ 新建模型' }))
    await userEvent.type(screen.getByLabelText('场景规则'), '红灯计时后变绿灯')
    client.generate.mockRejectedValueOnce(new ApiError(503, 'llm_not_configured', '尚未配置建模服务'))
    await userEvent.click(screen.getByRole('button', { name: '生成状态机 →' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('尚未配置建模服务')
    expect(screen.getByLabelText('场景规则')).toHaveValue('红灯计时后变绿灯')
    expect(screen.getByRole('button', { name: '生成状态机 →' })).toBeEnabled()
  })

  it('restores the historical graph tied to a trace and offers a return to the latest rules', async () => {
    const latest = model('pending', 2)
    const old = model('confirmed').versions[0]
    old.document.scene_name = '历史红灯规则'
    latest.versions.push(old)
    const { client } = await openStudio(latest, trace(1))
    expect(screen.getByRole('heading', { name: '历史红灯规则', level: 1 })).toBeVisible()
    expect(screen.getByText(/此推演使用历史版本 v1/)).toBeVisible()
    expect(screen.getByLabelText('补充或修改意见')).toBeDisabled()
    expect(screen.getByRole('button', { name: '提交反馈并生成修订版本' })).toBeDisabled()
    expect(screen.getByTestId('graph')).toHaveTextContent('green')
    await userEvent.click(screen.getByRole('button', { name: '返回最新版本' }))
    expect(await screen.findByRole('heading', { name: '交通信号灯', level: 1 })).toBeVisible()
    expect(screen.queryByText(/此推演使用历史版本/)).not.toBeInTheDocument()
    expect(client.getModel).toHaveBeenCalledTimes(2)
  })

  it('does not confirm a version while answers or feedback remain unsubmitted', async () => {
    const { client } = await openStudio()
    await userEvent.click(screen.getByLabelText('我已核对状态与转移规则'))
    await userEvent.click(screen.getByLabelText('明确接受当前全部剩余默认假设'))
    const confirm = screen.getByRole('button', { name: '确认此版本，允许推演' })
    await userEvent.selectOptions(screen.getAllByLabelText('澄清选择')[0], '默认绿灯')
    expect(confirm).toBeDisabled()
    expect(screen.getByText(/有尚未提交的反馈/)).toBeVisible()
    await userEvent.selectOptions(screen.getAllByLabelText('澄清选择')[0], '')
    await userEvent.type(screen.getByLabelText('补充或修改意见'), '增加复位')
    expect(confirm).toBeDisabled()
    await userEvent.clear(screen.getByLabelText('补充或修改意见'))
    expect(confirm).toBeEnabled()
    expect(client.confirm).not.toHaveBeenCalled()
  })

  it('does not treat inherited object names as selected ambiguity answers', async () => {
    const value = model()
    value.versions[0].document.ambiguities[1].id = '__proto__'
    const { client } = await openStudio(value)
    await userEvent.selectOptions(screen.getAllByLabelText('澄清选择')[0], '默认红灯')
    expect(screen.getAllByLabelText('澄清选择')[1]).toHaveValue('')
    await userEvent.click(screen.getByRole('button', { name: '提交反馈并生成修订版本' }))
    expect(client.revise).toHaveBeenCalledWith('model', 'v1', '启动时亮什么灯？\n我的选择：默认红灯')
  })

  it('offers trace recovery when the initial restored request fails', async () => {
    const fixture = setup(model('confirmed'), trace(1))
    fixture.client.getTrace.mockRejectedValueOnce(new ApiError(503, 'offline', '网络暂不可用'))
    render(<App store={fixture.store} />)
    expect(await screen.findByRole('heading', { name: '恢复上次推演' })).toBeVisible()
    await waitFor(() => expect(screen.getByRole('button', { name: '重新读取轨迹' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '重新读取轨迹' }))
    await waitFor(() => expect(screen.getByTestId('graph')).toHaveTextContent('green'))
    expect(fixture.client.createSimulation).not.toHaveBeenCalled()
  })

  it('opens a created model even if the subsequent library refresh fails', async () => {
    const { client } = await openStudio()
    const generated = model()
    generated.id = 'generated'
    generated.versions[0].model_id = 'generated'
    generated.versions[0].document.scene_name = '已经生成的新模型'
    client.generate.mockResolvedValueOnce(generated)
    client.listModels.mockRejectedValueOnce(new ApiError(503, 'offline', '列表网络错误'))
    await userEvent.click(screen.getByRole('button', { name: '＋ 新建模型' }))
    await userEvent.type(screen.getByLabelText('场景规则'), '红灯变绿灯')
    await userEvent.click(screen.getByRole('button', { name: '生成状态机 →' }))
    expect(await screen.findByRole('heading', { name: '已经生成的新模型', level: 1 })).toBeVisible()
    expect(screen.queryByLabelText('场景规则')).not.toBeInTheDocument()
    expect(client.generate).toHaveBeenCalledTimes(1)
  })
})
