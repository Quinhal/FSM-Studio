import {
  lazy,
  Suspense,
  useEffect,
  useState,
  useSyncExternalStore,
} from 'react'
import { StudioStore } from './store/studio'
import { DeleteModelButton } from './components/DeleteModelButton'
import { VersionHistory } from './components/VersionHistory'
import { ProjectRepositoryLink } from './components/ProjectRepositoryLink'
import { RuleEditor } from './pages/RuleEditor'
import { SimulationPanel } from './pages/SimulationPanel'

const StateGraph = lazy(() =>
  import('./components/StateGraph').then((module) => ({
    default: module.StateGraph,
  })),
)

export function App({ store: providedStore }: { store?: StudioStore }) {
  const [store] = useState(() => providedStore ?? new StudioStore())
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot)
  const [password, setPassword] = useState('')
  const [creating, setCreating] = useState(false)
  useEffect(() => {
    void store.bootstrap()
  }, [store])
  const { selected, activeVersion, trace, busy } = state
  const historical =
    !!selected &&
    !!activeVersion &&
    selected.latest_version_id !== activeVersion.id
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        跳到主内容
      </a>
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            F
          </span>
          <div>
            FSM Studio<small>有限状态机实验室</small>
          </div>
        </div>
        <span className="header-note">规则有据 · 推演可见</span>
        <div className="header-actions">
          <ProjectRepositoryLink />
          {state.auth === 'authenticated' && (
            <button
              className="ghost"
              disabled={!!busy}
              onClick={() => {
                setPassword('')
                void store.logout()
              }}
            >
              退出登录
            </button>
          )}
        </div>
      </header>
      {state.error && (
        <div className="error-banner" role="alert">
          <span>{state.error}</span>
          <button className="ghost" onClick={() => store.clearError()}>
            关闭提示
          </button>
        </div>
      )}
      {state.auth !== 'authenticated' ? (
        <main id="main-content" className="welcome">
          <section>
            <p className="eyebrow">从一句规则，到每一步结果</p>
            <h1>
              让复杂逻辑，
              <br />
              变成清晰的状态流转。
            </h1>
            <p className="muted">
              描述场景，确认边界，再亲手验证每一次变化。用一张状态图，看懂规则如何运作。
            </p>
            <ol className="welcome-steps">
              <li>
                <b>01</b>
                <span>
                  建立规则<small>自然语言或简短代码</small>
                </span>
              </li>
              <li>
                <b>02</b>
                <span>
                  确认假设<small>把歧义留给人来决定</small>
                </span>
              </li>
              <li>
                <b>03</b>
                <span>
                  推演与复盘<small>每一步都有真实轨迹</small>
                </span>
              </li>
            </ol>
          </section>
          <section className="panel login-panel" aria-labelledby="login-title">
            <p className="eyebrow">开始探索</p>
            <h2 id="login-title">进入实验室</h2>
            <p className="muted">
              使用共享口令登录，即可打开案例与保存的模型。
            </p>
            {state.auth === 'checking' ? (
              <p role="status">正在恢复会话…</p>
            ) : state.auth === 'error' ? (
              <button onClick={() => void store.bootstrap()} disabled={!!busy}>
                重新连接
              </button>
            ) : (
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  void store.login(password).then(() => setPassword(''))
                }}
              >
                <label htmlFor="password">共享口令</label>
                <input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  maxLength={256}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <button className="full-width" disabled={!!busy || !password}>
                  {busy === 'login' ? '正在登录…' : '进入工作台'}
                </button>
              </form>
            )}
            <p className="hint">登录后的模型与推演记录在实验室内共享。</p>
          </section>
        </main>
      ) : (
        <div className="studio-layout">
          <aside className="library" aria-label="模型库">
            <div className="section-heading">
              <h2>模型库</h2>
              <span className="count">{state.total}</span>
            </div>
            <button
              className="full-width"
              disabled={!!busy}
              onClick={() => {
                setCreating(true)
                store.clearError()
              }}
            >
              ＋ 新建模型
            </button>
            <div className="library-heading">
              <span>案例与我的模型</span>
              <button
                className="text-button"
                disabled={!!busy}
                onClick={() => void store.loadModels(state.offset)}
              >
                刷新列表
              </button>
            </div>
            <nav className="model-list" aria-label="选择模型">
              {state.models.map((model) => (
                <button
                  key={model.id}
                  className={`model-card ${selected?.id === model.id && !creating ? 'selected' : ''}`}
                  aria-pressed={selected?.id === model.id && !creating}
                  disabled={!!busy}
                  onClick={() => {
                    setCreating(false)
                    void store.selectModel(model.id)
                  }}
                >
                  <span className="model-category">
                    {model.seed_key ? '经典案例' : '规则模型'}
                    <span>v{model.version}</span>
                  </span>
                  <strong>{model.scene_name || '未命名模型'}</strong>
                  <span className={`model-status ${model.status}`}>
                    {model.status === 'confirmed' ? '已确认' : '待确认'}
                  </span>
                </button>
              ))}
            </nav>
            {!state.models.length && (
              <p className="muted">暂无模型，创建一个规则开始。</p>
            )}
            <div className="pagination">
              <button
                className="ghost"
                disabled={!!busy || state.offset === 0}
                onClick={() =>
                  void store.loadModels(Math.max(0, state.offset - 50))
                }
              >
                上一页
              </button>
              <button
                className="ghost"
                disabled={
                  !!busy || state.offset + state.models.length >= state.total
                }
                onClick={() => void store.loadModels(state.offset + 50)}
              >
                下一页
              </button>
            </div>
            <div className="library-tip">
              <span className="eyebrow">试试看</span>
              <p>登录锁定、智能门禁、交通信号灯，三个经典案例随时开始。</p>
            </div>
          </aside>
          <main id="main-content" className="studio-main">
            <ol className="workflow" aria-label="工作流程">
              <li
                className={creating || !activeVersion ? 'current' : 'complete'}
              >
                01 规则建模
              </li>
              <li
                className={
                  !creating && activeVersion?.status === 'pending'
                    ? 'current'
                    : ''
                }
              >
                02 人工确认
              </li>
              <li
                className={
                  !creating && activeVersion?.status === 'confirmed'
                    ? 'current'
                    : ''
                }
              >
                03 推演与复盘
              </li>
            </ol>
            <div className="operation-status" role="status" aria-live="polite">
              {busy
                ? (busyLabels[busy] ?? '正在处理…')
                : state.reviewBusy
                  ? '正在生成轨迹复盘，您仍可继续推演。'
                  : '工作台已就绪'}
            </div>
            <div className="operation-notice" role="status">{state.notice}</div>
            {creating || !activeVersion || !selected ? (
              <RuleEditor
                key="new"
                busy={!!busy}
                onGenerate={async (text, type) => {
                  const previousId = store.getSnapshot().selected?.id
                  await store.generate(text, type)
                  const next = store.getSnapshot().selected
                  if (next && next.id !== previousId) setCreating(false)
                }}
              />
            ) : (
              <>
                <div className="model-heading">
                  <div>
                    <p className="eyebrow">
                      {selected.seed_key ? '经典案例' : '规则模型'} / 版本{' '}
                      {activeVersion.version}
                    </p>
                    <h1>{activeVersion.document.scene_name || '未命名模型'}</h1>
                    <p className="muted">{activeVersion.document.summary}</p>
                  </div>
                  <div className="model-heading-actions">
                    <span className={`badge ${activeVersion.status}`}>
                      {activeVersion.status === 'confirmed'
                        ? '规则已确认'
                        : '等待人工确认'}
                    </span>
                    <VersionHistory
                      key={`history:${selected.latest_version_id}`}
                      model={selected}
                      busy={!!busy}
                      readPage={(offset) => store.readVersionPage(selected.id, offset)}
                      onRestore={(sourceId) => void store.restoreVersion(selected.id, selected.latest_version_id, sourceId)}
                    />
                    {selected.seed_key === null && !historical && (
                      <DeleteModelButton
                        key={activeVersion.id}
                        name={activeVersion.document.scene_name || '未命名模型'}
                        busy={!!busy}
                        onDelete={() => void store.deleteModel(selected.id, activeVersion.id)}
                      />
                    )}
                  </div>
                </div>
                {historical && (
                  <div className="notice">
                    此推演使用历史版本 v{activeVersion.version}
                    。如需修订最新规则，请
                    <button
                      className="text-button"
                      disabled={!!busy}
                      onClick={() => void store.selectModel(selected.id)}
                    >
                      返回最新版本
                    </button>
                    。
                  </div>
                )}
                {activeVersion.warnings.length > 0 && (
                  <div className="warning" role="note">
                    <strong>模型提示 · 不影响确认</strong>
                    <ul>
                      {activeVersion.warnings.map((warning, index) => (
                        <li key={index}>{warning.message}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <section className="panel graph-panel" aria-label="状态图">
                  <div className="section-heading">
                    <div>
                      <h2>状态流转图</h2>
                      <p className="hint">
                        {activeVersion.document.states.length} 个状态 ·{' '}
                        {activeVersion.document.transitions.length} 条规则
                      </p>
                    </div>
                    <span className="legend">
                      <i /> 当前状态
                    </span>
                  </div>
                  <Suspense
                    fallback={
                      <div className="graph-loading" role="status">
                        正在加载状态图…
                      </div>
                    }
                  >
                    <StateGraph
                      document={activeVersion.document}
                      modelId={selected.id}
                      currentState={trace?.current_state}
                      lastTransition={trace?.trace_logs.at(-1)}
                    />
                  </Suspense>
                </section>
                <div className="work-panels">
                  <RuleEditor
                    key={activeVersion.id}
                    version={activeVersion}
                    busy={!!busy}
                    historical={historical}
                    onRevise={(value) => store.revise(value)}
                    onConfirm={(accept) => store.confirm(accept)}
                  />
                  <SimulationPanel
                    version={activeVersion}
                    trace={trace}
                    review={state.review}
                    busy={!!busy}
                    reviewBusy={state.reviewBusy}
                    traceStale={state.traceStale}
                    onStart={() => store.startSimulation()}
                    onStep={(value) => store.step(value)}
                    onUndo={() => store.undo()}
                    onRefresh={() => store.refreshTrace()}
                    onReview={() => store.review()}
                  />
                </div>
              </>
            )}
          </main>
        </div>
      )}
      <footer className="app-footer">
        FSM Studio<span>建模 → 确认 → 推演 → 复盘</span>
      </footer>
    </div>
  )
}

const busyLabels: Record<string, string> = {
  bootstrap: '正在恢复工作台…',
  login: '正在登录…',
  logout: '正在退出…',
  models: '正在加载模型库…',
  select: '正在读取模型…',
  generate: '正在分析规则与生成模型，请稍候…',
  revise: '正在根据反馈修订规则，请稍候…',
  confirm: '正在确认当前版本…',
  restoreVersion: '正在恢复历史规则…',
  delete: '正在删除案例…',
  start: '正在创建推演…',
  step: '正在校验事件…',
  undo: '正在撤销最近一次事件…',
  refresh: '正在同步真实轨迹…',
}
