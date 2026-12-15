import { useState, type FormEvent } from 'react'
import { Plus, RefreshCw } from 'lucide-react'
import { request } from '../api/client'
import type { Service, Source, Condition } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

export function Registry({ title, exceptions }: { title: string; exceptions: boolean }) {
  const endpoint = exceptions ? '/exceptions' : '/log-sources'
  const label = exceptions ? '예외' : '로그소스'
  const [term, search] = useState('')
  const [filter, setFilter] = useState(() => exceptions ? '' : new URLSearchParams(location.search).get('service') || '')
  const [selected, select] = useState<number[]>([])
  const [target, setTarget] = useState(filter)
  const [editing, edit] = useState<Source | Condition | 'new' | null>(null)
  const current = editing && editing !== 'new' ? editing : null
  const action = useAction()
  const records = useData<(Source | Condition)[]>(endpoint, action.revision)
  const systems = useData<Service[]>('/services')
  const names = new Map(systems.data?.map(s => [s.id, s.name]))
  const options = systems.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)
  const rows = records.data?.filter(r => Object.values(r).join(' ').toLowerCase().includes(term.toLowerCase())
    && (!filter || ('service_id' in r && String(r.service_id) === filter)))
  const condition = current && 'reason' in current ? current : null
  const source = current && 'action' in current ? current : null
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const read = (key: string) => String(form.get(key) ?? '').trim() || null
    void action.run(async () => {
      const body = exceptions ? {
        rule_id: Number(read('rule_id')) || null, source_id: Number(read('source_id')) || null,
        rule_name: read('rule_name'), keyword: read('keyword'), reason: read('reason'),
      } : {
        id: Number(read('id')), name: read('name'), source_type: read('source_type') || '', action: read('action'), service_id: Number(read('service_id')) || null,
      }
      if (exceptions && !body.rule_id && !body.source_id && !body.rule_name && !body.keyword) {
        throw Error('적어도 하나의 제외 조건을 입력하세요.')
      }
      await request(current ? endpoint + '/' + current.id : endpoint, current ? 'PUT' : 'POST',
        { ...body, active: form.has('active') })
      edit(null)
      return '저장했습니다.'
    })
  }
  return <div className="module">
    <PageTitle title={title}>
      <div className="flex gap-2">
        {!exceptions && <button className="btn" onClick={() => action.run(async () => {
          const result = await request<{added: number}>('/sync/sources', 'POST')
          return `신규 로그소스 ${result.added}건을 추가했습니다.`
        })}><RefreshCw size={15}/>QRadar 목록 동기화</button>}
        <button className="btn primary" onClick={() => {action.clear(); edit('new')}}><Plus size={16}/>{label} 추가</button>
      </div>
    </PageTitle>
    {exceptions && <p>Rule ID를 지정한 조건을 먼저 확인합니다. 한 조건에 입력한 항목이 모두 일치할 때 해당 룰을 제외합니다. 실제 기본 탐지 조건은 미정입니다.</p>}
    <Feedback error={records.error || systems.error || (!editing ? action.error : '')} notice={action.notice}/>
    <section className="panel">
      <div className="toolbar">
        <input value={term} placeholder={exceptions ? '조건 및 사유 검색' : 'ID, 이름, 행위 유형 검색'} onChange={e => {search(e.target.value); select([])}}/>
        {!exceptions && <select value={filter} onChange={e => {setFilter(e.target.value); select([])}} aria-label="시스템 필터">
          <option value="">전체 시스템</option><option value="null">미분류 · 미매핑</option>{options}
        </select>}
        {!exceptions && <>
          <select aria-label="일괄 지정 시스템" value={target} onChange={e => setTarget(e.target.value)}>
            <option value="">대상 시스템 선택</option><option value="null">매핑 해제</option>{options}
          </select>
          <button className="btn" disabled={!target || !selected.length || action.busy} onClick={() => action.run(async () => {
            await request('/log-sources/mapping', 'POST', { source_ids: selected, service_id: target === 'null' ? null : Number(target) })
            select([])
            return selected.length + '개 로그소스 매핑을 변경했습니다.'
          })}>선택 {selected.length}건 일괄 지정</button>
        </>}
      </div>
      <Table columns={exceptions ? ['Rule ID', '룰 이름', '로그소스 ID', '탐지명 키워드', '제외 사유', '상태', '관리']
        : ['선택', '로그소스 ID', '로그소스명', '로그소스 유형', '시스템', '행위 유형', '상태', '관리']}>
        {rows?.map(row => <tr key={row.id}>
          {'reason' in row ? <><td>{row.rule_id ?? '—'}</td><td>{row.rule_name || '—'}</td>
            <td>{row.source_id ?? '—'}</td><td>{row.keyword || '—'}</td><td>{row.reason}</td></>
            : <><td><input type="checkbox" aria-label={'로그소스 ' + row.id + ' 선택'} checked={selected.includes(row.id)}
              onChange={e => select(e.target.checked ? [...selected, row.id] : selected.filter(id => id !== row.id))}/></td>
              <td>{row.id}</td><td>{row.name}</td><td>{row.source_type || '—'}</td><td>{names.get(row.service_id ?? 0) ?? '미분류'}</td><td>{row.action}</td></>}
          <td><Status value={row.active ? '활성' : '비활성'}/></td>
          <td><button className="btn" onClick={() => {action.clear(); edit(row)}}>수정</button>
            {exceptions && <button className="btn danger ml-2" onClick={() => {
              if (confirm('이 예외 조건을 삭제하시겠습니까?')) void action.run(async () => {
                await request(endpoint + '/' + row.id, 'DELETE')
                return '삭제했습니다. 보류 건은 다시 수집하세요.'
              })
            }}>삭제</button>}</td>
        </tr>)}
      </Table>
    </section>
    {editing && <Dialog title={label + (current ? ' 수정' : ' 추가')} close={() => edit(null)}>
      <form onSubmit={save}>
        <div className="fields">
          {exceptions ? <>
            <label>Rule ID<input type="number" name="rule_id" min={1} defaultValue={condition?.rule_id ?? ''}/></label>
            <label>Rule Name<input name="rule_name" defaultValue={condition?.rule_name ?? ''}/></label>
            <label>Log Source ID<input name="source_id" type="number" min={1} defaultValue={condition?.source_id ?? ''}/></label>
            <label>탐지명 키워드<input name="keyword" defaultValue={condition?.keyword ?? ''}/></label>
            <label className="span-all">제외 사유<input name="reason" required defaultValue={condition?.reason}/></label>
          </> : <>
            <label>Log Source ID<input required min={1} type="number" name="id" readOnly={!!source} defaultValue={source?.id}/></label>
            <label>로그소스명<input required name="name" defaultValue={source?.name}/></label>
            <label>시스템<select name="service_id" defaultValue={source?.service_id ?? filter}>
              <option value="">미분류</option>{options}</select></label>
            <label>로그소스 유형<input name="source_type" maxLength={150} defaultValue={source?.source_type}/></label>
            <label>행위 유형<input name="action" required defaultValue={source?.action}/></label>
          </>}
          <label className="check"><input type="checkbox" name="active" defaultChecked={current?.active ?? true}/>활성화</label>
        </div>
        <Feedback error={action.error}/><Submit busy={action.busy}/>
      </form>
    </Dialog>}
  </div>
}
