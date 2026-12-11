import { useId, useRef, useState } from 'react'
import type { ModelDetail, ModelVersion } from '../types/api'
import { transitionNote } from '../graph/transitionNote'

interface Props {
  model: ModelDetail
  busy: boolean
  readPage: (offset: number) => Promise<ModelDetail>
  onRestore: (sourceVersionId: string) => void
}

export function VersionHistory({ model, busy, readPage, onRestore }: Props) {
  const titleId = useId()
  const descriptionId = useId()
  const selectId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useRef(0)
  const [page, setPage] = useState(model)
  const [offsets, setOffsets] = useState([0])
  const [sourceId, setSourceId] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const offset = offsets[offsets.length - 1]
  const options = page.versions.filter(version => version.id !== model.latest_version_id)
  const source = options.find(version => version.id === sourceId)
  const latest = model.versions.find(version => version.id === model.latest_version_id)
  const hasNext = page.versions.length > 0 && offset + page.versions.length < page.version_total

  async function goTo(next: number[]) {
    const token = ++request.current
    const position = next[next.length - 1]
    setLoading(true)
    setError('')
    try {
      const result = await readPage(position)
      if (request.current !== token || !dialog.current?.open) return
      if (result.id !== model.id || result.latest_version_id !== model.latest_version_id) {
        setError('该案例已在其他窗口更新，请关闭后重新打开案例。')
        return
      }
      setOffsets(next)
      setPage(result)
      setSourceId('')
    } catch (reason) {
      if (request.current === token && dialog.current?.open) {
        setError(reason instanceof Error ? reason.message : '历史版本读取失败，请重试。')
      }
    } finally {
      if (request.current === token) setLoading(false)
    }
  }

  return <>
    <button className="secondary" type="button" disabled={busy} onClick={() => {
      request.current++
      setPage(model)
      setOffsets([0])
      setSourceId('')
      setLoading(false)
      setError('')
      dialog.current?.showModal()
    }}>历史版本</button>
    <dialog ref={dialog} className="version-history-dialog" aria-labelledby={titleId}
      aria-describedby={descriptionId} onClose={() => { request.current++ }}>
      <h2 id={titleId}>回退版本</h2>
      <p id={descriptionId}>
        最新版本 v{latest?.version}。回退会把选中的旧规则保存为一个待确认的新版本，已有版本和推演记录仍保留。
      </p>
      <form onSubmit={event => {
        event.preventDefault()
        if (busy || loading || error || !source) return
        dialog.current?.close()
        onRestore(source.id)
      }}>
        {model.version_total > 1 ? (
          <>
            <label htmlFor={selectId}>选择历史版本</label>
            <select id={selectId} value={sourceId} onChange={event => setSourceId(event.target.value)}
              disabled={loading} required>
              <option value="">请选择</option>
              {options.map(version => (
                <option key={version.id} value={version.id}>
                  v{version.version} · {version.status === 'confirmed' ? '已确认' : '待确认'}
                </option>
              ))}
            </select>
            {(offsets.length > 1 || hasNext) && (
              <nav className="version-history-pages" aria-label="历史版本分页">
                <button type="button" className="ghost" disabled={loading || offsets.length === 1}
                  onClick={() => void goTo(offsets.slice(0, -1))}>上一页</button>
                <button type="button" className="ghost" disabled={loading || !hasNext}
                  onClick={() => void goTo([...offsets, offset + page.versions.length])}>下一页</button>
              </nav>
            )}
            {source && <VersionPreview key={source.id} version={source} />}
          </>
        ) : <p className="muted">该案例目前只有一个版本，提交修订后可回退。</p>}
        {loading && <p role="status">正在读取历史版本…</p>}
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="version-history-actions">
          <button type="button" className="ghost" onClick={() => dialog.current?.close()}>
            {model.version_total > 1 ? '取消' : '关闭'}
          </button>
          {model.version_total > 1 && (
            <button type="submit" disabled={!source || busy || loading || !!error}>恢复为新版本</button>
          )}
        </div>
      </form>
    </dialog>
  </>
}

function VersionPreview({ version }: { version: ModelVersion }) {
  const { scene_name, summary, states, initial_state, transitions, events } = version.document
  const labels = new Map(states.map(state => [state.id, state.label]))
  const actions = new Map(events.map(event => [event.id, event.label]))
  return <div className="version-preview">
    <strong>{scene_name || '未命名模型'}</strong>
    {summary && <p className="muted">{summary}</p>}
    <details>
      <summary>查看状态与转移规则</summary>
      <p>初始状态：{initial_state === null ? '—' : labels.get(initial_state) ?? initial_state}</p>
      <p>状态：{states.map(state => state.label).join('、')}</p>
      {transitions.length ? <ul>
        {transitions.map(rule => (
          <li key={JSON.stringify([rule.source, rule.event, rule.target])}>
            {labels.get(rule.source) ?? rule.source} · {actions.get(rule.event) ?? rule.event} → {labels.get(rule.target) ?? rule.target}
            （{transitionNote(rule, labels, actions)}）
          </li>
        ))}
      </ul> : <p>暂无转移规则。</p>}
    </details>
  </div>
}
