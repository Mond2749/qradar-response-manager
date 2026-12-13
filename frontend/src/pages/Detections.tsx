import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download } from 'lucide-react'
import { request } from '../api/client'
import type { Logs, Rule, Source, Offense, OffenseDetail, Policy, Service, Subject, SubjectDetail } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { CaseEditor, ProgressBadge } from '../components/CaseEditor'
import { Table } from '../components/Table'

function RawLogs({ data }: { data: Logs }) {
  const [all, setAll] = useState(false)
  const columns = [...new Set(all || !data.fields.length ? data.logs.flatMap(row => Object.keys(row)) : data.fields)]
  if (!data.logs.length) return <p>표시할 원본 로그가 없습니다.</p>
  return <section className="panel">
    <div className="panel-title">
      <h2>원본 로그 {data.logs.length}건</h2>
      <button className="btn" onClick={() => setAll(!all)}>{all ? '추출 필드' : '전체 필드'}</button>
    </div>
    <Table columns={columns}>
      {data.logs.map((log, i) => <tr key={i}>{columns.map(key =>
        <td key={key}>{Object.hasOwn(log, key) ? log[key] : '—'}</td>)}</tr>)}
    </Table>
  </section>
}

function SubjectsTable({ rows, select }: { rows: Subject[]; select: (row: Subject) => void }) {
  return <section className="panel">
    <Table columns={['Offense', '대상자', '사용자 ID', '시스템 / 소명내역', '탐지 건수', '수신자', '매핑 결과', '소명 상태']}>
      {rows.map(row => <tr key={row.id}>
        <td>#{row.offense_id}</td>
        <td><button className="text-link" onClick={() => select(row)}>{row.user_name}</button></td>
        <td>{row.user_id}</td><td>{row.service}<small>{row.explanation || row.policy}</small></td><td>{row.count}건</td><td>{row.email || '—'}</td><td><Status value={row.status}/></td>
        <td><ProgressBadge value={row.progress}/></td>
      </tr>)}
    </Table>
  </section>
}

function Detail({ offense, subject, back, select, changed }: {
  changed?: () => void
  offense: string; subject: string | null; back: () => void; select: (row: Subject) => void
}) {
  const path = '/offenses/' + encodeURIComponent(offense) + (subject ? '/subjects/' + encodeURIComponent(subject) : '')
  const action = useAction()
  const { data, error } = useData<SubjectDetail | OffenseDetail>(path, action.revision)
  return <Dialog title={`Offense #${offense} · ${subject ? '소명 대상자 상세' : '탐지 상세'}`} close={back}>
    <Feedback error={error} />
    {!data && !error && <p>불러오는 중…</p>}
    {data && <>
      {'subjects' in data ? <>
        <div className="flex items-center gap-3 flex-wrap">
          <strong>{data.rule}</strong><Status value={data.status}/>
          <span>{data.service} {data.policy}</span>
        </div>
        <div>Rule ID　{data.rule_ids.join(', ')}　·　로그소스　{data.source_ids.join(', ')}　·　{data.action}</div>
        {data.reason && <p className="feedback">{data.reason}</p>}
        <details open={data.status === '제외'}><summary>처리 이력 {data.history.length}건</summary>
          {data.history.map((h, i) => <div className="history-item" key={i}>{new Date(h.created_at).toLocaleString('ko-KR')}　{h.status}　{h.reason}</div>)}
        </details>
        <details><summary>AQL 실행 이력 {data.executions.length}건</summary>
          {data.executions.map((r, i) => <div className="history-item" key={i}>
            {r.stage} · {r.status} · {r.count}건 · {r.elapsed_ms}ms<pre>{r.query}</pre>
          </div>)}
        </details>
        {data.status !== '제외' && <div>
          <button className="btn" disabled={action.busy} onClick={() => action.run(async () => {
            await request('/offenses/' + data.id + '/run', 'POST')
            return '처리 상태와 AQL 이력을 확인하세요. 기존 소명 자료는 덮어쓰지 않습니다.'
          })}>{action.busy ? '조회 중…' : '정책 AQL 실행'}</button>
        </div>}
        <Feedback error={action.error} notice={action.notice}/>
        <h2>소명 대상자 {data.count}명</h2>
        <SubjectsTable rows={data.subjects} select={select} />
      </> : <>
        <div className="flex items-center gap-3 flex-wrap">
          <h2>{data.user_name}</h2><span>{data.user_id}</span><Status value={data.status}/>
        </div>
        <p>{data.service} · {data.action} · {data.explanation} · {new Date(data.detected_at).toLocaleString('ko-KR')}</p>
        <CaseEditor key={data.id} row={data} saved={() => {
          changed?.()
          void action.run(async () => '소명 정보를 저장했습니다.')
        }}/>
        <Feedback error={action.error} notice={action.notice}/>
        <details><summary>대상자 AQL 조회 결과 ({data.executions.length})</summary>
          {data.executions.map((item, i) => <div className="history-item" key={i}>
            {item.status} · 조회 {item.count}건 · {item.elapsed_ms}ms<pre>{item.query}</pre>
          </div>)}
        </details>
        <p>{data.policy}　·　수신자　{data.email || '확정 불가'}　·　탐지 {data.count}건</p>
      </>}
      <RawLogs data={data} />
    </>}
  </Dialog>
}

export function useDetail(changed?: () => void) {
  const [params, setParams] = useSearchParams()
  const offense = params.get('offense')
  const subject = params.get('subject')
  function navigate(id?: number, caseId?: number, replace = false) {
    const next = new URLSearchParams(params)
    if (id) next.set('offense', String(id))
    else next.delete('offense')
    if (caseId) next.set('subject', String(caseId))
    else next.delete('subject')
    setParams(next, { replace })
  }
  const select = (row: Subject) => navigate(row.offense_id, row.id)
  const detail = offense && <Detail key={offense + '/' + subject} offense={offense} subject={subject}
    select={select} changed={changed}
    back={() => navigate(subject && location.pathname === '/detections' ? Number(offense) : undefined, undefined, true)} />
  return { detail, select, show: (id: number) => navigate(id) }
}

export function Detections() {
  const action = useAction()
  const initial = { service_id: '', policy_id: '', status: '', start: '', end: '', source_id: '', user_id: '', offense_id: '' }
  const [filters, setFilters] = useState(initial)
  const [scenario, setScenario] = useState(false)
  const rules = useData<Rule[]>('/rules')
  const [extended, setExtended] = useState(false)
  const sources = useData<Source[]>('/log-sources')
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  const { data, error } = useData<Offense[]>('/offenses?' + params, action.revision + (location.search ? 1 : 0))
  const services = useData<Service[]>('/services')
  const policies = useData<Policy[]>('/policies')
  const { detail, show } = useDetail()
  async function collect() {
    const result = await request<{ added: number; reviewed: number; skipped: number }>('/offenses/collect?extended=' + extended, 'POST')
    return `신규 ${result.added}건 · 재검토 ${result.reviewed}건 · 기존 유지 ${result.skipped}건`
  }
  return <div className="module">
    <PageTitle title="탐지 현황">
      <div className="flex flex-wrap gap-2">
      <button className="btn" onClick={() => {action.clear(); setScenario(true)}}>가상 탐지 생성</button>
      <select aria-label="시연 범위" value={String(extended)} onChange={e => setExtended(e.target.value === 'true')}>
        <option value="false">기존 시연 5건</option><option value="true">통합 시연 21건</option>
      </select>
      <button className="btn primary" disabled={action.busy} onClick={() => action.run(collect)}>
        <Download size={16}/>{action.busy ? '수집 중…' : 'Mock QRadar 탐지 수집'}
      </button></div>
    </PageTitle>
    {scenario && <Dialog title="가상 탐지 생성" close={() => setScenario(false)}>
      <form onSubmit={e => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        void action.run(async () => {
          const result = await request<{ id: number; status: string }>('/offenses/scenario', 'POST', {
            offense_id: Number(form.get('offense_id')), rule_id: Number(form.get('rule_id')), source_id: Number(form.get('source_id')),
          })
          setScenario(false)
          setFilters(initial)
          return `가상 Offense #${result.id} · ${result.status}`
        })
      }}>
        <p>등록한 룰과 로그소스로 가상대상 A의 합성 이벤트 2건을 생성합니다. 실제 QRadar에 전송하지 않습니다.</p>
        <label>신규 Offense ID<input type="number" name="offense_id" min="1" max="2147483647" required/></label>
        <label>탐지 룰<select name="rule_id" required defaultValue=""><option value="">선택</option>
          {rules.data?.map(r => <option key={r.id} value={r.id}>{r.id} · {r.name}</option>)}</select></label>
        <label>로그소스<select name="source_id" required defaultValue=""><option value="">선택</option>
          {sources.data?.map(s => <option key={s.id} value={s.id}>{s.id} · {s.name}</option>)}</select></label>
        <Feedback error={rules.error || action.error}/><Submit busy={action.busy} label="생성"/>
      </form>
    </Dialog>}
    <Feedback error={error || services.error || policies.error || action.error} notice={action.notice}/>
    <section className="panel">
      <div className="toolbar">
        <input type="number" placeholder="Offense ID" aria-label="Offense ID" value={filters.offense_id} onChange={e => setFilters({...filters, offense_id: e.target.value})}/>
        <input type="search" placeholder="User ID" aria-label="User ID" value={filters.user_id} onChange={e => setFilters({...filters, user_id: e.target.value})}/>
        <select aria-label="로그소스 필터" value={filters.source_id} onChange={e => setFilters({...filters, source_id: e.target.value})}>
          <option value="">전체 로그소스</option>{sources.data?.map(s => <option key={s.id} value={s.id}>{s.id} · {s.name}</option>)}
        </select>
        <input type="date" aria-label="시작일" value={filters.start} onChange={e => setFilters({...filters, start: e.target.value})}/>
        <span>~</span>
        <input type="date" aria-label="종료일" value={filters.end} onChange={e => setFilters({...filters, end: e.target.value})}/>
        <select aria-label="시스템 필터" value={filters.service_id} onChange={e => setFilters({...filters, policy_id: '', service_id: e.target.value})}>
          <option value="">전체 시스템</option>
          {services.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <select aria-label="정책 필터" value={filters.policy_id} onChange={e => setFilters({...filters, policy_id: e.target.value})}>
          <option value="">전체 정책</option>
          {policies.data?.filter(p => !filters.service_id || String(p.service_id) === filters.service_id)
            .map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="처리 상태" value={filters.status} onChange={e => setFilters({...filters, status: e.target.value})}>
          <option value="">전체 상태</option>
          {['수집 완료', '미매핑', '검토 필요', '비활성', '조회 실패', '결과 없음', '식별 오류', '시간 초과', '재검토', '미분류', '제외'].map(s => <option key={s}>{s}</option>)}
        </select>
        <button className="btn" onClick={() => setFilters({...initial, status: '제외'})}>제외 이력</button>
        <button className="btn" onClick={() => setFilters(initial)}>초기화</button>
      </div>
      <div className="detection-grid">
      <Table columns={['Offense ID', '탐지 시간 (KST)', '룰 이름', '시스템 / 행위', '정책 / 소명내역', 'User ID', '대상자 / 로그', '이메일 매핑', '처리 상태']}>
        {data?.map(row => <tr key={row.id}>
          <td><button className="text-link" onClick={() => show(row.id)}>#{row.id}</button></td>
          <td className="timestamp">{new Date(row.detected_at).toLocaleString('sv-SE', { timeZone: 'Asia/Seoul' })}</td>
          <td>{row.rule}</td><td>{row.service || '—'}<small>{row.action}</small></td>
          <td>{row.policy || '—'}<small>{row.explanation}</small></td><td>{row.user_ids.join(', ') || '—'}</td>
          <td>{row.count}명 / {row.log_count}건</td><td>{row.email_status || '—'}</td>
          <td><Status value={row.status}/>{row.status === '제외' && <small>{row.reason}</small>}</td>
        </tr>)}
      </Table></div>
    </section>
    {detail}
  </div>
}
