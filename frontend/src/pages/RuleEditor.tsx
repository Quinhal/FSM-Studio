import { useState } from 'react'
import type { ModelVersion } from '../types/api'

interface Props {
  version?: ModelVersion
  busy: boolean
  historical?: boolean
  onGenerate?: (
    text: string,
    type: 'natural_language' | 'code',
  ) => Promise<void>
  onRevise?: (text: string) => Promise<void>
  onConfirm?: (accept: boolean) => Promise<void>
}

export function RuleEditor({
  version,
  busy,
  historical,
  onGenerate,
  onRevise,
  onConfirm,
}: Props) {
  const [input, setInput] = useState('')
  const [inputType, setInputType] = useState<'natural_language' | 'code'>(
    'natural_language',
  )
  const [answers, setAnswers] = useState<Record<string, string>>(
    () => Object.create(null) as Record<string, string>,
  )
  const [feedback, setFeedback] = useState('')
  const [accepted, setAccepted] = useState(false)
  const [acknowledged, setAcknowledged] = useState(false)
  if (!version)
    return (
      <section className="panel compose-panel">
        <p className="eyebrow">01 / 建立规则</p>
        <h1>描述你的场景</h1>
        <p className="muted">
          谁处于什么状态？哪些事件会让状态变化？次数限制也可以直接写出来。
        </p>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void onGenerate?.(input, inputType)
          }}
        >
          <label htmlFor="input-type">输入方式</label>
          <select
            id="input-type"
            value={inputType}
            disabled={busy}
            onChange={(event) =>
              setInputType(event.target.value as typeof inputType)
            }
          >
            <option value="natural_language">自然语言</option>
            <option value="code">代码 / 伪代码</option>
          </select>
          <label htmlFor="rule-input">场景规则</label>
          <textarea
            id="rule-input"
            className={inputType === 'code' ? 'code-input' : ''}
            rows={8}
            required
            maxLength={12000}
            value={input}
            disabled={busy}
            placeholder="例如：密码输错三次后账号锁定；锁定前输入正确密码即可登录成功。"
            onChange={(event) => setInput(event.target.value)}
          />
          <div className="form-footer">
            <span className="hint">
              {input.length} / 12,000 · 代码仅用于建模分析
            </span>
            <button disabled={busy || !input.trim()}>
              {busy ? '正在生成…' : '生成状态机 →'}
            </button>
          </div>
        </form>
        <div className="notice">
          暂时没有建模服务？从左侧选择经典案例，仍可完整体验确认与推演。
        </div>
      </section>
    )
  const ambiguities = version.document.ambiguities
  const selectedAnswers = ambiguities
    .filter((item) => Object.hasOwn(answers, item.id) && answers[item.id])
    .map((item) => `${item.question}\n我的选择：${answers[item.id]}`)
  const clarification = [...selectedAnswers, feedback.trim()]
    .filter(Boolean)
    .join('\n\n')
  const disabled = busy || historical
  return (
    <section className="panel rules-panel" aria-labelledby="rules-title">
      <div className="section-heading">
        <h2 id="rules-title">规则确认台</h2>
        <span className="count">{ambiguities.length} 项假设</span>
      </div>
      <p className="muted">
        检查当前规则，选择需要澄清的边界。未回答的假设会留待下一次确认。
      </p>
      {ambiguities.length === 0 && (
        <p className="notice">
          没有待澄清的歧义。核对状态图后，仍需显式确认当前版本。
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void onRevise?.(clarification)
        }}
      >
        {ambiguities.map((item, index) => (
          <fieldset key={item.id} disabled={!!disabled} className="ambiguity">
            <legend>
              {index + 1}. {item.question}
            </legend>
            <blockquote>{item.quote}</blockquote>
            <p className="assumption">当前假设：{item.default_assumption}</p>
            <label htmlFor={`answer-${index}`}>澄清选择</label>
            <select
              id={`answer-${index}`}
              value={Object.hasOwn(answers, item.id) ? answers[item.id] : ''}
              onChange={(event) =>
                setAnswers((previous) => ({
                  ...previous,
                  [item.id]: event.target.value,
                }))
              }
            >
              <option value="">暂不回答，保留当前假设</option>
              {item.options.map((option, optionIndex) => (
                <option key={optionIndex} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </fieldset>
        ))}
        <label htmlFor="feedback">补充或修改意见</label>
        <textarea
          id="feedback"
          rows={3}
          maxLength={10000}
          value={feedback}
          disabled={!!disabled}
          placeholder="例如：增加管理员解锁事件，回到未登录状态。"
          onChange={(event) => setFeedback(event.target.value)}
        />
        <button
          className="secondary full-width"
          disabled={
            !!disabled || !clarification.trim() || clarification.length > 12000
          }
        >
          {busy ? '正在处理…' : '提交反馈并生成修订版本'}
        </button>
        {clarification.length > 12000 && (
          <p className="error-text">
            反馈总长度超过 12,000 字，请缩短补充意见。
          </p>
        )}
      </form>
      {version.status === 'pending' ? (
        <div className="confirmation">
          {clarification.trim() && (
            <p className="notice">
              有尚未提交的反馈。请先生成修订版本，或清空反馈后确认当前规则。
            </p>
          )}
          <label className="check-label">
            <input
              type="checkbox"
              checked={acknowledged}
              disabled={!!disabled}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />
            <span>我已核对状态与转移规则</span>
          </label>
          {ambiguities.length > 0 && (
            <label className="check-label">
              <input
                type="checkbox"
                checked={accepted}
                disabled={!!disabled}
                onChange={(event) => setAccepted(event.target.checked)}
              />
              <span>明确接受当前全部剩余默认假设</span>
            </label>
          )}
          <button
            className="full-width"
            disabled={
              !!disabled ||
              !!clarification.trim() ||
              !acknowledged ||
              (ambiguities.length > 0 && !accepted)
            }
            onClick={() => void onConfirm?.(accepted)}
          >
            确认此版本，允许推演
          </button>
        </div>
      ) : (
        <p className="confirmed-note">
          ✓ 此版本已确认。再次修订会创建新的待确认版本。
        </p>
      )}
    </section>
  )
}
