import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ChevronRight, History } from 'lucide-react'
import type { Policy, ProgressRecord, Service, Subject } from '../api/types'
import { useData } from '../api/useData'
import { BulkEditor, kst, ProgressBadge, ProgressOptions } from '../components/CaseEditor'
import { Feedback, Status } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'
import { useDetail } from './Detections'

export function Responses() {
  const [params, setParams] = useSearchParams()
  const [revision, refresh] = useState(0)
  const [selected, pick] = useState<number[]>([])
  const [bulk, edit] = useState(false)
  const [notice, notify] = useState('')
  const filters = new URLSearchParams(params)
  filters.delete('offense')
  filters.delete('subject')
  const value = (key: string) => filters.get(key) ?? ''
  const services = useData<Service[]>('/services')
  const policies = useData<Policy[]>('/policies')
  const list = useData<Subject[]>('/subjects?' + filters, revision)
  const rows = list.data ?? []
  const checked = rows.filter(r => selected.includes(r.id))
  function reload() {
    pick([])
    refresh(n => n + 1)
    notify('')
  }
  const { select, detail } = useDetail(reload)
  function filter(key?: string, text?: string) {
    const next = new URLSearchParams(filters)
    if (key && text) next.set(key, text)
    else if (key) next.delete(key)
    if (key === 'service_id') next.delete('policy_id')
    pick([])
    notify('')
    setParams(key ? next : {}, {replace:true})
  }
  const all = <input type="checkbox" aria-label="현재 목록 전체 선택" disabled={!rows.length}
    checked={rows.length > 0 && checked.length === rows.length}
    ref={el => { if (el) el.indeterminate = checked.length > 0 && checked.length < rows.length }}
    onChange={e => pick(e.target.checked ? rows.map(r => r.id) : [])}/>
  return <div className="module">
    <PageTitle title="소명 처리">
      <Link className="btn" to="/history"><History size={16}/>변경 이력</Link>
    </PageTitle>
    <Feedback error={list.error || services.error || policies.error} notice={notice}/>
    <section className="panel">
      <div className="toolbar case-filters">
        <label>검색<input type="search" placeholder="Offense / ID / 이름 / 상태" value={value('q')}
          onChange={e => filter('q', e.target.value)}/></label>
        <label>소명 상태<select value={value('progress')} onChange={e => filter('progress', e.target.value)}>
          <option value="">전체 상태</option><option>미완료</option><ProgressOptions/>
        </select></label>
        <label>시스템<select value={value('service_id')} onChange={e => filter('service_id', e.target.value)}>
          <option value="">전체 시스템</option>
          {services.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select></label>
        <label>정책<select value={value('policy_id')} onChange={e => filter('policy_id', e.target.value)}>
          <option value="">전체 정책</option>
          {policies.data?.filter(p => !value('service_id') || String(p.service_id) === value('service_id'))
            .map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></label>
        <label>탐지 시작일 (KST)<input type="date" value={value('start')} onChange={e => filter('start',e.target.value)}/></label>
        <label>탐지 종료일 (KST)<input type="date" value={value('end')} onChange={e => filter('end',e.target.value)}/></label>
        <button className="btn" onClick={() => filter()}>초기화</button>
      </div>
      <div className="toolbar">
        <h2>소명 대상 {rows.length}건</h2>
        <span className="unit">대상자 또는 상태를 눌러 내용을 검토하고 수정하세요.</span>
        <button className="btn primary ml-auto" disabled={!checked.length}
          onClick={() => edit(true)}>일괄 상태 변경 ({checked.length})</button>
      </div>
      <Table columns={[all,'Offense / 탐지일','대상자','시스템 / 정책','로그','수신자 / 매핑','소명 상태','완료일 (KST)']}>
        {rows.map(r => <tr key={r.id} className={selected.includes(r.id) ? 'case-selected' : ''}>
          <td><input type="checkbox" aria-label={r.offense_id + ' ' + r.user_id + ' ' + r.policy + ' 선택'}
            checked={selected.includes(r.id)}
            onChange={e => pick(e.target.checked ? [...selected, r.id] : selected.filter(id => id !== r.id))}/></td>
          <td>#{r.offense_id}<small>{kst(r.detected_at).slice(0,10)}</small></td>
          <td><button className="text-link" onClick={() => select(r)}>{r.user_name}</button><small>{r.user_id}</small></td>
          <td>{r.service}<small>{r.policy}</small></td><td>{r.count}건</td>
          <td><Status value={r.status}/><small>{r.email || '—'}</small></td>
          <td><button className="flex items-center gap-1" onClick={() => select(r)}>
            <ProgressBadge value={r.progress}/><ChevronRight size={14}/></button></td>
          <td className="timestamp">{r.completed_at ? kst(r.completed_at).slice(0,10) : '—'}</td>
        </tr>)}
      </Table>
    </section>
    {bulk && checked.length > 0 && <BulkEditor rows={checked} close={() => edit(false)} saved={n => {
      edit(false)
      reload()
      notify(n ? n + '건의 소명 상태를 반영했습니다.' : '변경된 내용이 없습니다.')
    }}/>}
    {detail}
  </div>
}

export function ResponseHistory() {
  const {data, error} = useData<ProgressRecord[]>('/subjects/history')
  return <div className="module">
    <PageTitle title="소명 이력"/>
    <Feedback error={error}/>
    <section className="panel case-log">
      <div className="panel-title"><h2>상태 및 내용 변경 {data?.length ?? 0}건</h2></div>
      <Table columns={['변경 시각 (KST)','Offense / 대상자','정책','상태 변경','담당자','변경 사유','검토 의견']}>
        {data?.map(h => <tr key={h.id}>
          <td>{kst(h.changed_at)}</td>
          <td><Link className="text-link" to={'/responses?offense=' + h.offense_id + '&subject=' + h.subject_id}>
            #{h.offense_id} · {h.user_id}</Link></td>
          <td>{h.policy}</td>
          <td>{h.previous === h.current ? '내용 수정' : h.previous + ' →'} <ProgressBadge value={h.current}/></td>
          <td>{h.actor}</td><td>{h.reason || '—'}</td><td>{h.review_comment || '—'}</td>
        </tr>)}
      </Table>
    </section>
  </div>
}
