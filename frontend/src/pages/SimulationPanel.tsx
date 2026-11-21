import { useState } from 'react'
import type { ModelVersion, Review, Trace } from '../types/api'

interface Props {
  version: ModelVersion
  trace: Trace | null
  review: Review | null
  busy: boolean
  reviewBusy: boolean
  traceStale: boolean
  onStart: () => Promise<void>
  onStep: (event: string) => Promise<void>
  onUndo: () => Promise<void>
  onRefresh: () => Promise<void>
  onReview: () => Promise<void>
}

export function SimulationPanel({
  version,
  trace,
  review,
  busy,
  reviewBusy,
  traceStale,
  onStart,
  onStep,
  onUndo,
  onRefresh,
  onReview,
}: Props) {
  const [customEvent, setCustomEvent] = useState('')
  const document = version.document
  const stateLabel = (id: string) =>
    document.states.find((state) => state.id === id)?.label ?? id
  const eventLabel = (id: string) =>
    document.events.find((event) => event.id === id)?.label ?? id
  const locked = busy || traceStale
  return (
    <section
      className="panel simulation-panel"
      aria-labelledby="simulation-title"
    >
      <div className="section-heading">
        <h2 id="simulation-title">交互推演</h2>
        <span className="badge">
          {trace ? `${trace.trace_logs.length} 步` : '尚未开始'}
        </span>
      </div>
      {traceStale && !trace ? (
        <div className="empty-state">
          <h3>恢复上次推演</h3>
          <p>暂时未能读取保存的轨迹，请重试同步。</p>
          <button disabled={busy} onClick={() => void onRefresh()}>
            重新读取轨迹
          </button>
        </div>
      ) : version.status !== 'confirmed' ? (
        <div className="empty-state">
          <span className="empty-symbol" aria-hidden="true">
            ◎
          </span>
          <h3>先确认，再推演</h3>
          <p>完成规则确认，事件操作才会开放。</p>
        </div>
      ) : !trace ? (
        <div className="empty-state">
          <h3>从初始状态出发</h3>
          <p>触发一个事件，观察状态如何变化。每次操作都可以撤销。</p>
          <button disabled={busy} onClick={() => void onStart()}>
            开始推演
          </button>
        </div>
      ) : (
        <>
          <div className="current-state" role="status">
            <span>当前状态</span>
            <strong>{stateLabel(trace.current_state)}</strong>
            <code>{trace.current_state}</code>
          </div>
          {traceStale && (
            <p className="warning">
              轨迹尚未同步，操作暂时暂停。请先重新读取。
            </p>
          )}
          <div className="section-heading">
            <h3>触发事件</h3>
            <button
              className="text-button"
              disabled={busy}
              onClick={() => void onRefresh()}
            >
              重新读取轨迹
            </button>
          </div>
          <div className="event-list">
            {document.events.map((event) => {
              const allowed = document.transitions.some(
                (edge) =>
                  edge.source === trace.current_state &&
                  edge.event === event.id,
              )
              return (
                <button
                  className={`event-button ${allowed ? '' : 'undefined-event'}`}
                  key={event.id}
                  disabled={locked}
                  onClick={() => void onStep(event.id)}
                >
                  <span>{event.label}</span>
                  <small>
                    {allowed ? '单步前进 →' : '未定义 · 尝试将被拦截'}
                  </small>
                </button>
              )
            })}
          </div>
          {document.events.length === 0 && (
            <p className="hint">此模型未定义事件，可用下方输入测试拦截。</p>
          )}
          <details>
            <summary>测试其他事件</summary>
            <form
              className="custom-event"
              onSubmit={(event) => {
                event.preventDefault()
                if (customEvent.trim()) void onStep(customEvent.trim())
              }}
            >
              <label htmlFor="custom-event">事件 ID</label>
              <input
                id="custom-event"
                value={customEvent}
                maxLength={1000}
                onChange={(event) => setCustomEvent(event.target.value)}
                placeholder="例如：unknown_event"
                disabled={locked}
              />
              <button
                className="secondary"
                disabled={locked || !customEvent.trim()}
              >
                尝试事件
              </button>
            </form>
          </details>
          <div className="simulation-actions">
            <button
              className="secondary"
              disabled={locked || trace.trace_logs.length === 0}
              onClick={() => void onUndo()}
            >
              撤销上一步（Undo）
            </button>
            <button
              className="ghost"
              disabled={busy}
              onClick={() => void onStart()}
            >
              新建推演
            </button>
          </div>
          <div className="trace-section">
            <h3>有效轨迹</h3>
            {trace.trace_logs.length === 0 ? (
              <p className="hint">
                尚未触发事件，起点为{stateLabel(document.initial_state ?? '')}。
              </p>
            ) : (
              <ol className="trace-list">
                {trace.trace_logs.map((entry) => (
                  <li
                    key={entry.node_id}
                    className={entry.status === 'REJECTED' ? 'rejected' : ''}
                  >
                    <span className="step-index">{entry.step}</span>
                    <div>
                      <div className="trace-route">
                        {stateLabel(entry.source)}{' '}
                        <span aria-hidden="true">→</span>{' '}
                        {stateLabel(entry.target)}
                      </div>
                      <small>{eventLabel(entry.event)}</small>
                      {entry.status === 'REJECTED' && (
                        <p>已拦截：当前状态未定义此事件，状态保持不变。</p>
                      )}
                    </div>
                    <span className="trace-outcome">
                      {entry.status === 'ACCEPTED' ? '通过' : '拦截'}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>
          <div className="review-section">
            <div className="section-heading">
              <h3>AI 轨迹复盘</h3>
              <button
                disabled={locked || reviewBusy}
                onClick={() => void onReview()}
              >
                {reviewBusy ? '正在复盘…' : review ? '重新复盘' : '生成复盘'}
              </button>
            </div>
            <p className="hint">
              按需解读当前有效路径；继续推演后，旧复盘会清除。
            </p>
            {reviewBusy && <p role="status">正在整理本次轨迹，请稍候…</p>}
            {review && (
              <article className="review-text" aria-label="轨迹复盘内容">
                {review.text
                  .split('\n')
                  .map((line, index) =>
                    /^#{1,3}\s/.test(line) ? (
                      <h4 key={index}>{line.replace(/^#{1,3}\s+/, '')}</h4>
                    ) : (
                      <p key={index}>{line || '\u00a0'}</p>
                    ),
                  )}
              </article>
            )}
          </div>
        </>
      )}
    </section>
  )
}
