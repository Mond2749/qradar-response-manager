import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} aria-label={title}
      onKeyDown={e => {
        if (e.key === 'Escape' && !e.defaultPrevented && !e.nativeEvent.isComposing) {
          e.preventDefault()
          if (!e.repeat) close()
        }
      }}
      onCancel={e => {e.preventDefault(); close()}}>
      <div className="panel-title">
        <h2>{title}</h2>
        <button type="button" className="icon-button" onClick={close} aria-label="닫기"><X size={18}/></button>
      </div>
      <div className="dialog-body">{children}</div>
    </dialog>
  )
}

export function Status({ value }: { value: string }) {
  const tone = ['정상', '수집 완료', '직접 매핑', '자동 매핑', '활성'].includes(value) ? 'done'
    : ['조회 실패', '식별 오류', '이메일 오류'].includes(value) ? 'error' : 'waiting'
  return <span className={`badge ${tone}`}>{value}</span>
}

export function Feedback({ error, notice }: { error?: string; notice?: string }) {
  if (error) return <p className="feedback failure" role="alert">{error}</p>
  if (notice) return <p className="feedback" role="status">{notice}</p>
  return null
}

export function Submit({ busy, label = '저장' }: { busy: boolean; label?: string }) {
  return <div className="flex justify-end"><button disabled={busy} className="btn primary">{busy ? '처리 중…' : label}</button></div>
}
