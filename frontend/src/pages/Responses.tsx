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

function datePlus(value: string, days: number) {
  const date = new Date(value + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function monthRange(month: string) {
  const [year, value] = month.split('-').map(Number)
  const start = month + '-01'
  const end = new Date(Date.UTC(year, value, 0)).getUTCDate()
  return [start, month + '-' + String(end).padStart(2, '0')] as const
}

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
  function apply(next: URLSearchParams) {
    pick([])
    notify('')
    setParams(next, {replace:true})
  }
  const { select, detail } = useDetail(reload)
  function filter(key?: string, text?: string) {
    const next = new URLSearchParams(filters)
    if (key && text) next.set(key, text)
    else if (key) next.delete(key)
    if (key === 'service_id') next.delete('policy_id')
    apply(key ? next : new URLSearchParams())
  }
  function dateRange(start: string, end: string) {
    const next = new URLSearchParams(filters)
    next.set('start', start)
    next.set('end', end)
    apply(next)
  }
  function preset(value: string) {
    const today = new Date().toLocaleDateString('sv-SE', {timeZone:'Asia/Seoul'})
    if (value === 'today') dateRange(today, today)
    if (value === '7days') dateRange(datePlus(today, -6), today)
    if (value === '30days') dateRange(datePlus(today, -29), today)
    if (value === 'this_month') dateRange(today.slice(0, 7) + '-01', today)
    if (value === 'previous_month') {
      const current = today.slice(0, 7).split('-').map(Number)
      const month = current[1] === 1 ? `${current[0] - 1}-12` : `${current[0]}-${String(current[1] - 1).padStart(2, '0')}`
      const [start, end] = monthRange(month)
      dateRange(start, end)
    }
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
        <label>날짜 기준<select value={value('date_by') || 'detected_at'} onChange={e => filter('date_by', e.target.value)}>
          <option value="detected_at">탐지일</option><option value="requested_at">소명 요청일</option>
          <option value="completed_at">완료일</option><option value="status_changed_at">상태 변경일</option>
        </select></label>
        <label>빠른 기간<select defaultValue="" onChange={e => preset(e.target.value)}>
          <option value="">기간 선택</option><option value="today">오늘</option>
          <option value="7days">최근 7일</option><option value="30days">최근 30일</option>
          <option value="this_month">이번 달</option><option value="previous_month">지난 달</option>
        </select></label>
        <label>월 선택 (KST)<input type="month" onChange={e => {
          if (e.target.value) {
            const [start, end] = monthRange(e.target.value)
            dateRange(start, end)
          }
        }}/></label>
        <label>시작일 (KST)<input type="date" value={value('start')} onChange={e => filter('start',e.target.value)}/></label>
        <label>종료일 (KST)<input type="date" value={value('end')} onChange={e => filter('end',e.target.value)}/></label>
        <label>정렬<select value={value('sort') || 'detected_at'} onChange={e => filter('sort', e.target.value)}>
          <option value="detected_at">탐지일</option><option value="requested_at">요청일</option>
          <option value="completed_at">완료일</option><option value="status_changed_at">상태 변경일</option>
          <option value="offense_id">Offense ID</option><option value="user_name">대상자명</option>
          <option value="progress">소명 상태</option><option value="policy">정책</option>
        </select></label>
        <label>정렬 방향<select value={value('direction') || 'desc'} onChange={e => filter('direction', e.target.value)}>
          <option value="desc">내림차순</option><option value="asc">오름차순</option>
        </select></label>
        <button className="btn" onClick={() => filter()}>초기화</button>
      </div>
      <p className="unit">소명 요청일은 실제 요청이 수행된 경우에만 기록합니다. 현재는 메일 발송 기능이 없어 비어 있습니다.</p>
      <div className="toolbar">
        <h2>소명 대상 {rows.length}건</h2>
        <span className="unit">대상자 또는 상태를 눌러 내용을 검토하고 수정하세요.</span>
        <button className="btn primary ml-auto" disabled={!checked.length}
          onClick={() => edit(true)}>일괄 상태 변경 ({checked.length})</button>
      </div>
      <Table columns={[all,'Offense / 탐지일','소명 요청일','대상자','시스템 / 정책','로그','수신자 / 매핑','소명 상태','최초 / 최근 완료','최근 상태 변경']}>
        {rows.map(r => <tr key={r.id} className={selected.includes(r.id) ? 'case-selected' : ''}>
          <td><input type="checkbox" aria-label={r.offense_id + ' ' + r.user_id + ' ' + r.policy + ' 선택'}
            checked={selected.includes(r.id)}
            onChange={e => pick(e.target.checked ? [...selected, r.id] : selected.filter(id => id !== r.id))}/></td>
          <td>#{r.offense_id}<small>{kst(r.detected_at).slice(0,10)}</small></td>
          <td className="timestamp">{r.requested_at ? kst(r.requested_at).slice(0,10) : '—'}</td>
          <td><button className="text-link" onClick={() => select(r)}>{r.user_name}</button><small>{r.user_id}</small></td>
          <td>{r.service}<small>{r.policy}</small></td><td>{r.count}건</td>
          <td><Status value={r.status}/><small>{r.email || '—'}</small></td>
          <td><button className="flex items-center gap-1" onClick={() => select(r)}>
            <ProgressBadge value={r.progress}/><ChevronRight size={14}/></button></td>
          <td className="timestamp">{r.first_completed_at ? kst(r.first_completed_at).slice(0,10) : '—'}
            <small>{r.last_completed_at ? kst(r.last_completed_at).slice(0,10) : '—'}</small></td>
          <td className="timestamp">{r.last_status_changed_at ? kst(r.last_status_changed_at).slice(0,10) : '—'}</td>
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
  const [params, setParams] = useSearchParams()
  const filters = new URLSearchParams(params)
  const value = (key: string) => filters.get(key) ?? ''
  const {data, error} = useData<ProgressRecord[]>('/subjects/history?' + filters)
  function filter(key: string, text: string) {
    const next = new URLSearchParams(filters)
    if (text) next.set(key, text)
    else next.delete(key)
    setParams(next, {replace:true})
  }
  return <div className="module">
    <PageTitle title="소명 이력"/>
    <Feedback error={error}/>
    <section className="panel case-log">
      <div className="toolbar case-filters">
        <label>검색<input type="search" placeholder="Offense / 대상자 / 상태 / 사유" value={value('q')}
          onChange={e => filter('q', e.target.value)}/></label>
        <label>시작일 (KST)<input type="date" value={value('start')} onChange={e => filter('start',e.target.value)}/></label>
        <label>종료일 (KST)<input type="date" value={value('end')} onChange={e => filter('end',e.target.value)}/></label>
        <label>정렬<select value={value('sort') || 'changed_at'} onChange={e => filter('sort',e.target.value)}>
          <option value="changed_at">변경 시각</option><option value="offense_id">Offense ID</option>
          <option value="user_id">사용자 ID</option><option value="user_name">대상자명</option>
          <option value="current">변경 후 상태</option>
        </select></label>
        <label>방향<select value={value('direction') || 'desc'} onChange={e => filter('direction',e.target.value)}>
          <option value="desc">내림차순</option><option value="asc">오름차순</option>
        </select></label>
        <button className="btn" onClick={() => setParams({}, {replace:true})}>초기화</button>
      </div>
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
