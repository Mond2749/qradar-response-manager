import { useState, type FormEvent } from 'react'
import { request } from '../api/client'
import { progressStates, type Progress, type ProgressRecord, type Subject, type SubjectDetail } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Submit } from './Controls'
import { SubjectMaterials } from '../pages/Templates'

export const kst = (value: string) => new Date(value).toLocaleString('sv-SE', { timeZone: 'Asia/Seoul' })

export function ProgressBadge({ value }: { value: Progress }) {
  const tone = {
    '소명 대기': 'waiting', '소명 진행 중': 'total', '회신 완료': 'active', '검토 중': 'active',
    '소명 완료': 'done', '재소명 요청': 'error', '소명 제외': 'excluded',
  }[value]
  return <span className={'badge ' + tone}>{value}</span>
}

export function ProgressOptions() {
  return progressStates.map(state => <option key={state}>{state}</option>)
}

function send(rows: Subject[], progress: string, form: FormData, single = false) {
  return request<{changed:number}>('/subjects/progress', 'PATCH', {
    targets: rows.map(row => ({ id:row.id, version:row.progress_version })),
    progress, reason: form.get('reason'),
    ...(single && { response_text: form.get('response_text'), review_comment: form.get('review_comment') }),
  })
}

function Reason({ excluded, previous = '' }: { excluded: boolean; previous?: string }) {
  return <label>{excluded ? '소명 제외 사유 (필수)' : '변경 사유'}
    <input key={String(excluded)} name="reason" maxLength={1000} required={excluded}
      defaultValue={excluded ? previous : ''} placeholder={excluded ? '제외 근거를 입력하세요' : '변경 이유를 입력하세요'}/>
  </label>
}

export function CaseEditor({row, saved}: {row: SubjectDetail; saved: () => void}) {
  const [state, choose] = useState<Progress>(row.progress)
  const history = useData<ProgressRecord[]>('/subjects/history?subject_id=' + row.id)
  const action = useAction()
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void action.run(async () => {
      const result = await send([row], state, form, true)
      if (result.changed) saved()
      return result.changed ? '' : '변경된 내용이 없습니다.'
    })
  }
  return <>
    <form className="case-editor" onSubmit={submit}>
      <div className="flex gap-3 items-center flex-wrap">
        <h2>소명 진행 상태</h2><ProgressBadge value={row.progress}/>
        {row.completed_at && <span className="timestamp">완료일 {kst(row.completed_at)}</span>}
        {row.progress === '소명 완료' && <button type="button" className="btn ml-auto"
          onClick={() => choose('소명 진행 중')}>재오픈</button>}
      </div>
      <div className="fields">
        <label>변경할 상태<select value={state} onChange={e => choose(e.target.value as Progress)}>
          <ProgressOptions/>
        </select></label>
        <Reason excluded={state === '소명 제외'} previous={row.exclusion_reason}/>
        <label>소명 내용<textarea name="response_text" rows={4} maxLength={10000} defaultValue={row.response_text}/></label>
        <label>담당자 검토 의견<textarea name="review_comment" rows={4} maxLength={4000} defaultValue={row.review_comment}/></label>
      </div>
      {row.progress === '소명 완료' && state !== row.progress &&
        <p>저장하면 현재 완료일을 지웁니다. 이전 완료 기록은 이력에 남습니다.</p>}
      <Feedback error={action.error} notice={action.notice}/>
      <Submit busy={action.busy} label="소명 저장"/>
    </form>
    <SubjectMaterials subjectId={row.id}/>
    <Feedback error={history.error}/>
    <details className="case-history"><summary>상태 변경 이력 {history.data?.length ?? 0}건</summary>
      {history.data?.map(h => <article className="history-item" key={h.id}>
        <strong>{h.previous === h.current ? h.current + ' · 내용 수정' : h.previous + ' → ' + h.current}</strong>
        <p className="timestamp">{kst(h.changed_at)} KST · {h.actor}</p>
        {h.reason && <p>변경 사유　{h.reason}</p>}
        {h.exclusion_reason && h.reason !== h.exclusion_reason && <p>제외 사유　{h.exclusion_reason}</p>}
        <p>소명 내용　{h.response_text || '—'}</p><p>검토 의견　{h.review_comment || '—'}</p>
      </article>)}
    </details>
  </>
}

export function BulkEditor({rows, close, saved}: {rows: Subject[]; close: () => void; saved: (count:number) => void}) {
  const [state, choose] = useState('')
  const action = useAction()
  return <Dialog title={'소명 상태 일괄 변경 · ' + rows.length + '건'} close={close}>
    <form onSubmit={e => {
      e.preventDefault()
      const form = new FormData(e.currentTarget)
      void action.run(async () => {
        const result = await send(rows, state, form)
        saved(result.changed)
        return ''
      })
    }}>
      <ul className="batch-preview">{rows.map(row => <li key={row.id}>
        #{row.offense_id} · {row.user_id} · {row.policy} <ProgressBadge value={row.progress}/>
      </li>)}</ul>
      <label>변경할 상태<select required value={state} onChange={e => choose(e.target.value)}>
        <option value="">상태 선택</option><ProgressOptions/>
      </select></label>
      <Reason excluded={state === '소명 제외'}/>
      <p>개별 소명 내용과 검토 의견은 유지됩니다. 완료된 건을 다른 상태로 변경하면 현재 완료일이 지워집니다.</p>
      <Feedback error={action.error}/>
      <Submit busy={action.busy} label="일괄 적용"/>
    </form>
  </Dialog>
}
