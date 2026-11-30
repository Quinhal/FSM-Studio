import { useId, useRef } from 'react'

interface Props {
  name: string
  busy: boolean
  onDelete: () => void
}

export function DeleteModelButton({ name, busy, onDelete }: Props) {
  const titleId = useId()
  const detailId = useId()
  const dialog = useRef<HTMLDialogElement>(null)

  return <>
    <button className="delete-model-button" type="button" disabled={busy} onClick={() => {
      if (!dialog.current) return
      dialog.current.returnValue = ''
      dialog.current.showModal()
    }}>
      删除案例
    </button>
    <dialog ref={dialog} className="delete-model-dialog" aria-labelledby={titleId} aria-describedby={detailId}
      onClose={event => {
        if (event.currentTarget.returnValue === 'delete') onDelete()
      }}>
      <h2 id={titleId}>删除案例「{name}」？</h2>
      <p id={detailId}>删除后，所有成员都将失去此案例的历史版本和推演轨迹。此操作无法在工作台撤销。</p>
      <form method="dialog" className="delete-model-actions">
        <button className="ghost" value="cancel">取消</button>
        <button className="delete-model-confirm" value="delete" disabled={busy}>确认删除</button>
      </form>
    </dialog>
  </>
}
