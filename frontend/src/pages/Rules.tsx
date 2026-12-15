import { useState } from 'react'
import { GripVertical, Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { request } from '../api/client'
import type { Policy, Rule, Service } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

export function Rules() {
  const [adding, setAdding] = useState(false)
  const [current, setCurrent] = useState<Rule>()
  const [term, search] = useState('')
  const [state, filter] = useState('')
  const [service, choose] = useState('')
  const [dragged, drag] = useState<number>()
  const action = useAction()
  const rules = useData<Rule[]>('/rules', action.revision)
  const services = useData<Service[]>('/services', action.revision)
  const policies = useData<Policy[]>('/policies', action.revision)
  const names = new Map(services.data?.filter(s => s.active).map(s => [s.id, s.name]))
  const targets = policies.data?.filter(p => p.active && names.has(p.service_id))
  const rows = rules.data?.filter(r =>
    (r.id + ' ' + r.name).toLowerCase().includes(term.toLowerCase())
    && (!state || r.state === state)
    && (!service || r.candidates.some(c => String(c.service_id) === service)))
  function map(id: number, policy_id: number | null) {
    void action.run(async () => {
      await request(`/rules/${id}/mapping`, 'PUT', { policy_id })
      return `룰 ${id} 매핑을 변경했습니다. 탐지 현황에서 다시 수집하면 보류 건에 반영됩니다.`
    })
  }
  return <div className="module">
    <PageTitle title="QRadar 룰 매핑">
      <div className="flex gap-2">
      <button className="btn" onClick={() => action.run(async () => {
        const result = await request<{added:number}>('/sync/rules', 'POST')
        return `신규 룰 ${result.added}건을 추가했습니다.`
      })}>QRadar 목록 동기화</button>
      <button className="btn primary" onClick={() => { action.clear(); setCurrent(undefined); setAdding(true) }}><Plus size={16}/>룰 등록</button></div>
    </PageTitle>
    <Feedback error={rules.error || services.error || policies.error || (!adding ? action.error : '')} notice={action.notice}/>
    <section className="panel">
      <div className="panel-title"><h2>룰을 끌어 놓을 정책</h2><Link to="/policies">자동 매핑 키워드 설정 →</Link></div>
      <div className="targets">
        {targets?.map(p => <div className="target" key={p.id}
          onDragOver={e => { if (dragged) {e.preventDefault(); e.dataTransfer.dropEffect = 'move'} }}
          onDrop={e => { e.preventDefault(); if (dragged) map(dragged, p.id); drag(undefined) }}>
          <strong>{names.get(p.service_id)} · {p.name}</strong>
          <small>키워드　{p.keywords.join(', ') || '미설정'}</small>
        </div>)}
      </div>
    </section>
    <section className="panel">
      <div className="toolbar">
        <input placeholder="룰 ID 또는 이름 검색" aria-label="룰 검색" value={term} onChange={e => search(e.target.value)} />
        <select aria-label="시스템 필터" value={service} onChange={e => choose(e.target.value)}>
          <option value="">전체 시스템</option>
          {services.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <select aria-label="매핑 상태" value={state} onChange={e => filter(e.target.value)}>
          <option value="">전체 상태</option>
          {['직접 매핑', '자동 매핑', '검토 필요', '비활성', '미매핑'].map(s => <option key={s}>{s}</option>)}
        </select>
        {['미매핑', '검토 필요'].map(s => <button key={s} className="btn" onClick={() => {
          filter(s); search(''); choose('')
        }}>{s} {rules.data?.filter(r => r.state === s).length ?? 0}</button>)}
      </div>
      <Table columns={['룰 ID', '룰 이름', '상태', '연결 정책 / 후보', '직접 지정']}>
        {rows?.map(r => <tr key={r.id} draggable onDragStart={e => {
          drag(r.id); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(r.id))
        }} onDragEnd={() => drag(undefined)}>
          <td><GripVertical size={15} className="inline mr-2"/>{r.id}</td><td><button className="text-link" onClick={() => {setCurrent(r); setAdding(true); action.clear()}}>{r.name}</button><small>{r.rule_type}</small></td>
          <td><Status value={r.state} /></td>
          <td>{r.candidates.length ? r.candidates.map(c => <div key={c.policy_id}>{c.service} · {c.name}</div>) : '—'}</td>
          <td><select aria-label={`룰 ${r.id} 정책`} value={r.candidates[0]?.source === 'manual' ? r.candidates[0].policy_id : ''}
            onChange={e => map(r.id, Number(e.target.value) || null)}>
            <option value="">키워드 자동 판단</option>
            {r.state === '비활성' && r.candidates.length > 0 && <option disabled value={r.candidates[0].policy_id}>비활성 정책</option>}
            {targets?.map(p => <option key={p.id} value={p.id}>{names.get(p.service_id)} · {p.name}</option>)}
          </select></td>
        </tr>)}
      </Table>
    </section>
    {adding && <Dialog title={current ? 'QRadar 룰 수정' : 'QRadar 룰 등록'} close={() => { setAdding(false); action.clear() }}>
      <form onSubmit={event => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        void action.run(async () => {
          await request(current ? '/rules/' + current.id : '/rules', current ? 'PUT' : 'POST', {
            id: Number(form.get('id')), name: form.get('name'), rule_type: form.get('rule_type'),
            description: form.get('description'), active: form.has('active'),
          })
          setAdding(false); search(String(form.get('id'))); filter(''); choose('')
          return '룰을 저장하고 키워드를 확인했습니다.'
        })
      }}>
        <div className="fields">
          <label>룰 ID<input name="id" type="number" min={1} max={2147483647} required defaultValue={current?.id} readOnly={!!current} /></label>
          <label>룰 이름<input name="name" required defaultValue={current?.name}/></label>
          <label>룰 유형<input name="rule_type" required defaultValue={current?.rule_type ?? 'custom'}/></label>
          <label>설명<input name="description" defaultValue={current?.description}/></label>
          <label className="check"><input type="checkbox" name="active" defaultChecked={current?.active ?? true}/>활성화</label>
        </div>
        <Feedback error={action.error}/><Submit busy={action.busy} label={current ? '저장' : '등록'}/>
      </form>
    </Dialog>}
  </div>
}
