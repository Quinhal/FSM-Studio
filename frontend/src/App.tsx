import { useEffect, useState } from 'react'
import { getHealth } from './api/health'

type Connection =
  | { state: 'loading' }
  | { state: 'ready' }
  | { state: 'error'; message: string }

export function App() {
  const [attempt, setAttempt] = useState(0)
  const [connection, setConnection] = useState<Connection>({ state: 'loading' })

  useEffect(() => {
    let active = true
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), 5000)
    setConnection({ state: 'loading' })
    getHealth(controller.signal)
      .then(() => { if (active) setConnection({ state: 'ready' }) })
      .catch((error: unknown) => {
        if (active) {
          setConnection({
            state: 'error',
            message: controller.signal.aborted
              ? '请求超时，请确认后端服务已启动后重试。'
              : error instanceof Error ? error.message : '暂时无法连接后端服务。',
          })
        }
      })
      .finally(() => window.clearTimeout(timeout))
    return () => {
      active = false
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [attempt])

  return (
    <main className="workspace">
      <header className="brand">
        <span className="brand-mark" aria-hidden="true">F</span>
        <span>FSM Studio</span>
        <span className="stage">阶段 1</span>
      </header>

      <section className="intro" aria-labelledby="page-title">
        <p className="eyebrow">有限状态机实验室</p>
        <h1 id="page-title">从规则开始，<br />让状态流转清晰可见。</h1>
        <p className="description">工程骨架已就绪。当前页面用于检查前端与 API 的连接，状态机建模与交互推演将在后续阶段提供。</p>
      </section>

      <section className="connection-card" aria-labelledby="connection-title">
        <div className="card-heading">
          <h2 id="connection-title">服务连接</h2>
          <code>GET /api/health</code>
        </div>
        <div className={`connection-state ${connection.state}`} role="status" aria-live="polite">
          <span className="status-dot" aria-hidden="true" />
          <span>{connection.state === 'loading' ? '正在检查 API…' : connection.state === 'ready' ? 'API 已连接' : 'API 连接失败'}</span>
        </div>
        <p className="connection-detail">
          {connection.state === 'error' ? connection.message : connection.state === 'ready'
            ? '健康检查通过，前端可以访问后端服务。'
            : '检查中，请稍候。'}
        </p>
        <button type="button" disabled={connection.state === 'loading'} onClick={() => setAttempt((value) => value + 1)}>
          {connection.state === 'loading' ? '检查中…' : connection.state === 'error' ? '重试连接' : '重新检查'}
        </button>
      </section>
      <footer>规则输入 → 人工确认 → 确定性推演 → 轨迹复盘</footer>
    </main>
  )
}
