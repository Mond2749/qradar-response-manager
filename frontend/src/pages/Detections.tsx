import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Download } from 'lucide-react'
import { request } from '../api/client'
import type {
  CollectionPreview, CollectionRun, CollectionStatus, Logs, Rule, Source, Offense, OffenseDetail,
  Policy, Service, Subject, SubjectDetail,
} from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { CaseEditor, ProgressBadge } from '../components/CaseEditor'
import { Table } from '../components/Table'

function kst(value: string | number) {
  const moment = new Date(typeof value === 'string' && !/Z$|[+-]\d\d:\d\d$/.test(value) ? value + 'Z' : value)
  return Number.isNaN(moment.getTime()) ? String(value) : moment.toLocaleString('ko-KR', { timeZone: 'Asia/Seoul' })
}

function OffenseFields({ data, save, busy }: {
  data: OffenseDetail; save: (value: unknown) => void; busy: boolean
}) {
  const services = useData<Service[]>('/services')
  const policies = useData<Policy[]>('/policies')
  const [system, choose] = useState(data.service_id || 0)
  return <>
    <details><summary>Offense 전체 필드 · 원본 JSON</summary>
      {data.raw_json ? <>
        <Table columns={['필드', '값 · 시각은 KST']}>
          {Object.entries(data.raw_json).map(([key, value]) => <tr key={key}>
            <td>{key}</td><td className="whitespace-pre-wrap break-all">
              {key.endsWith('_time') && (typeof value === 'number' || typeof value === 'string')
                ? kst(value) : JSON.stringify(value)}
            </td></tr>)}
        </Table>
        <pre className="whitespace-pre-wrap break-all">{JSON.stringify(data.raw_json, null, 2)}</pre>
      </> : <p>전체 원본을 저장하기 전에 수집한 건입니다.</p>}
    </details>
    {data.status !== '제외' && <details><summary>관리자 수동 분류 · 재분류 {data.manual_policy_id && '(수동 지정 중)'}</summary>
      <p>저장 후 재검토 상태로 전환됩니다. 같은 정책과 대상자 범위가 다시 검증될 때까지 기존 소명 자료는 보존하고 조회를 보류합니다.</p>
      <form className="toolbar" onSubmit={e => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        save({ policy_id: Number(form.get('policy')) || null, reason: form.get('reason'), confirmed: form.has('confirmed') })
      }}>
        <label>분류 시스템<select value={system} onChange={e => choose(Number(e.target.value))}>
          <option value={0}>시스템 선택</option>
          {services.data?.filter(s => s.active).map(s => <option value={s.id} key={s.id}>{s.name}</option>)}
        </select></label>
        <label>분류 정책<select name="policy" key={system} required defaultValue="">
          <option value="">정책 선택</option><option value="0">수동 지정 해제 · 자동 재분류</option>
          {policies.data?.filter(p => p.active && p.service_id === system).map(p =>
            <option value={p.id} key={p.id}>{p.name}</option>)}
        </select></label>
        <label>변경 사유<input name="reason" required maxLength={150}/></label>
        <label className="check"><input type="checkbox" name="confirmed" required/>관리자 확인</label>
        <button className="btn" disabled={busy}>분류 저장</button>
      </form>
      <Feedback error={services.error || policies.error}/>
    </details>}
  </>
}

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
        <td>{row.user_id}</td><td>{row.service}<small>{row.explanation || row.policy}</small></td><td>{row.count}건{row.scope_stats && <small>근거 {row.scope_stats.offense_count}건 / 전체 {row.scope_stats.policy_count}건</small>}</td><td>{row.email || '—'}</td><td><Status value={row.status}/></td>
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
        <div>발생 {kst(data.detected_at)} KST · {data.origin || '이전 수집'} · {data.description}</div>
        <div>Rule ID　{data.rule_ids.join(', ')}　·　로그소스　{data.source_ids.join(', ')}　·　{data.action}</div>
        {data.reason && <p className="feedback">{data.reason}</p>}
        <OffenseFields data={data} busy={action.busy} save={value => action.run(async () => {
          await request('/offenses/' + data.id + '/classification', 'POST', value)
          changed?.()
          return '분류를 저장했습니다. 작업 실행 이력에서 해당 건을 재처리하세요.'
        })}/>
        <details open={data.status === '제외'}><summary>처리 이력 {data.history.length}건</summary>
          {data.history.map((h, i) => <div className="history-item" key={i}>{kst(h.created_at)}　{h.status}　{h.reason}</div>)}
        </details>
        <details><summary>AQL 실행 이력 {data.executions.length}건</summary>
          {data.executions.map((r, i) => <div className="history-item" key={i}>
            {r.stage} · {r.status} · {r.count}건 · {r.elapsed_ms}ms<pre>{r.query}</pre>
          </div>)}
        </details>
        {data.status !== '제외' && data.origin === 'mock' && <div>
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
        <p>{data.service} · {data.action} · {data.explanation} · {kst(data.detected_at)}</p>
        {data.managed ? <Link className="btn" to="/reviews">소명 통합 목록에서 처리</Link> :
        <CaseEditor key={data.id} row={data} saved={() => {
          changed?.()
          void action.run(async () => '소명 정보를 저장했습니다.')
        }}/>}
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

function localDateTime(value: Date) {
  return new Date(value.getTime() + 9 * 3600000).toISOString().slice(0, 16)
}

export function ManualCollection({ refresh,historyOnly=false }: { refresh: () => void; historyOnly?:boolean }) {
  const [search, setSearch] = useState({ description: '', offense_type: '', offense_source: '', source_id: '', qradar_status: '', limit: '10' })
  const action = useAction()
  const [statusRevision, setStatusRevision] = useState(0)
  const [runRevision, setRunRevision] = useState(0)
  const [start, setStart] = useState(() => localDateTime(new Date(Date.now() - 24 * 60 * 60 * 1000)))
  const [end, setEnd] = useState(() => localDateTime(new Date(Date.now() + 5 * 60 * 1000)))
  const [offenseId, setOffenseId] = useState('')
  const [preview, setPreview] = useState<CollectionPreview | null>(null)
  const [selected, setSelected] = useState<number[]>([])
  const [confirming, setConfirming] = useState(false)
  const [runId, setRunId] = useState('')
  const status = useData<CollectionStatus>('/collection/status', statusRevision)
  const run = useData<CollectionRun>(runId ? `/collection/runs/${runId}` : '/health', runRevision)
  const currentRun = runId ? run.data : undefined
  const history = useData<CollectionRun[]>('/collection/runs', statusRevision)

  useEffect(() => {
    if (!runId || !currentRun || !['pending', 'running'].includes(currentRun.status)) return
    const timer = window.setInterval(() => setRunRevision(value => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [runId, currentRun?.status])

  useEffect(() => {
    if (runId && currentRun && !['pending', 'running'].includes(currentRun.status)) {
      refresh()
      setStatusRevision(value => value + 1)
    }
  }, [runId, currentRun?.status])

  async function loadPreview(offset = 0) {
    setSelected([])
    setConfirming(false)
    await action.run(async () => {
      const result = await request<CollectionPreview>('/collection/preview', 'POST', {
        ...search, source_id: Number(search.source_id) || null, limit: Number(search.limit), offset,
        start: start + ':00+09:00', end: end + ':59+09:00',
        ...(offenseId ? { offense_id: Number(offenseId) } : {}),
      })
      setPreview(result)
      setSelected([])
      setConfirming(false)
      return `Offense ${result.offenses.length}건을 미리보기 했습니다.`
    })
  }

  async function startCollection() {
    if (!preview || !selected.length) return
    await action.run(async () => {
      const result = await request<{ id: string }>('/collection/runs', 'POST', {
        preview_id: preview.preview_id,
        offense_ids: selected,
        confirmed: true,
      })
      setRunId(result.id)
      setRunRevision(value => value + 1)
      setStatusRevision(value => value + 1)
      setPreview(null)
      return `수집 작업 ${result.id}을 시작했습니다.`
    })
  }

  const selectedMode = status.data?.mode === 'real' ? 'Real' : 'Mock'
  const connection = status.data?.connection ?? '확인 중'
  const completed = currentRun ? Object.values(currentRun.counts).reduce((sum, count) => sum + count, 0) : 0
  const total = currentRun?.scope.offense_ids.length ?? 0

  return <>
    <section className={historyOnly ? "panel" : "panel mt-5"}>
      {!historyOnly && <><div className="panel-title">
        <h2>QRadar 수동 수집 · {selectedMode}</h2>
        <span className="badge waiting">{connection}</span>
      </div>
      <form className="toolbar" onSubmit={e => {e.preventDefault(); void loadPreview()}}>
        <label>조회 시작 (KST)<input aria-label="QRadar 조회 시작" type="datetime-local" value={start}
          onChange={event => setStart(event.target.value)} required/></label>
        <label>조회 종료 (KST)<input aria-label="QRadar 조회 종료" type="datetime-local" value={end}
          onChange={event => setEnd(event.target.value)} required/></label>
        <label>Offense ID (선택)<input aria-label="수집 Offense ID" type="number" min="1" max="2147483647"
          value={offenseId} onChange={event => setOffenseId(event.target.value)}/></label>
        {Object.entries({description: 'Description', offense_type: 'Offense Type', offense_source: 'Offense Source',
          source_id: 'Log Source ID', qradar_status: 'QRadar 상태', limit: '페이지 건수'}).map(([name, label]) =>
          <label key={name}>{label}<input aria-label={'수집 ' + label} value={search[name as keyof typeof search]}
            type={['source_id', 'limit'].includes(name) ? 'number' : 'search'} min={1} max={name === 'limit' ? 100 : undefined}
            required={name === 'limit'} onChange={e => setSearch({...search, [name]: e.target.value})}/></label>)}
        <button className="btn primary" disabled={action.busy}>
          {action.busy ? '조회 중…' : 'Offense 미리보기'}
        </button>
      </form>
      <div className="px-5 pb-4">
        <p>미리보기는 연결 상태를 자동 확인하지 않습니다. 선택 후 별도 승인해야 수집을 시작하며, 수집은 현재 선택된 Mock/Real 모드만 사용합니다.</p>
        <p>마지막 수집: {status.data?.last_collection_at
          ? kst(status.data.last_collection_at) : '기록 없음'}</p>
      </div></>}
      <div className="px-5 pb-4">
        <details open={historyOnly}><summary>수집 이력 · 최근 30회</summary>
          {history.data?.length===0 && <p>수집 이력이 없습니다.</p>}
          {history.data?.map(r => <div className="history-item" key={r.id}>
            <button className="text-link" onClick={() => setRunId(r.id)}>{kst(r.created_at)} · {r.mode} · {r.status} · Trace ID {r.trace_id}</button>
          </div>)}
        </details>
        <Feedback error={action.error || history.error || run.error} notice={action.notice}/>
      </div>
    </section>
    {currentRun && <section className="panel mt-4" aria-live="polite">
      <div className="panel-title">
        <h2>수집 진행 · {currentRun.mode === 'real' ? 'Real' : 'Mock'}</h2>
        <Status value={currentRun.status === 'completed' ? '완료'
          : currentRun.status === 'partial' ? '일부 실패'
            : currentRun.status === 'failed' ? '실패'
              : currentRun.status === 'running' ? '진행 중' : '대기 중'}/>
      </div>
      <div className="px-5 pb-4">
        <progress className="w-full" max={Math.max(total, 1)} value={completed}/>
        <p>진행 {completed}/{total} · 성공 {currentRun.counts.success} · 실패 {currentRun.counts.failed}
          · 중복 {currentRun.counts.duplicate} · 기본 Offense 제외 {currentRun.counts.excluded}
          · 미분류 {currentRun.counts.unclassified}</p>
        <p>Trace ID: {currentRun.trace_id}</p>
        {currentRun.items.filter(item => item.status !== 'success').map(item =>
          <p className="feedback" key={item.offense_id}>
            Offense #{item.offense_id} · {item.status} · {item.reason || '사유 없음'} · Trace ID {item.trace_id}
          </p>)}
      </div>
    </section>}
    {preview && <Dialog title="QRadar Offense 미리보기" close={() => {
      setPreview(null)
      setConfirming(false)
    }}>
      {!confirming ? <>
        <p>모드: {preview.mode === 'real' ? 'Real' : 'Mock'} · 미리보기 만료 {kst(preview.expires_at)}</p>
        {!offenseId && <div className="toolbar">
          <button className="btn" disabled={action.busy || !preview.offset} onClick={() => loadPreview(Math.max(0, preview.offset - preview.limit))}>이전 페이지</button>
          <span>{1 + Math.floor(preview.offset / preview.limit)}페이지 · 원본 {preview.scanned}건 중 조건 일치 {preview.offenses.length}건</span>
          <button className="btn" disabled={action.busy || !preview.truncated} onClick={() => loadPreview(preview.offset + preview.limit)}>다음 페이지</button>
          <small>조건은 페이지별로 적용됩니다. 페이지를 바꾸면 선택이 해제됩니다.</small>
        </div>}
        <Table columns={['선택', 'Offense', '탐지 시간', '룰', '로그소스', '분류', '판정 사유']}>
          {preview.offenses.map(item => <tr key={item.id}>
            <td><input aria-label={`Offense ${item.id} 선택`} type="checkbox"
              checked={selected.includes(item.id)}
              onChange={event => setSelected(value => event.target.checked
                ? [...value, item.id] : value.filter(id => id !== item.id))}/></td>
            <td>#{item.id}</td>
            <td>{kst(item.detected_at)}</td>
            <td>{item.rules.map((name, index) => `${name} (#${item.rule_ids[index]})`).join(' · ') || '—'}</td>
            <td>{item.source_ids.join(', ') || '—'}</td>
            <td><Status value={item.classification}/><small>{item.mapping}</small></td>
            <td>{item.reason || '—'}</td>
          </tr>)}
        </Table>
        <Feedback error={action.error}/>
        <div className="flex justify-end gap-2 p-4">
          <button className="btn" onClick={() => setPreview(null)}>취소</button>
          <button className="btn primary" disabled={!selected.length || action.busy}
            onClick={() => setConfirming(true)}>선택 항목 검토 후 승인</button>
        </div>
      </> : <>
        <h2>수집 확인</h2>
        <p>{preview.mode === 'real' ? 'Real QRadar' : 'Mock QRadar'}에서 다음 Offense {selected.length}건을 다시 조회하고, 기존 분류·대상자 분리 절차로 처리합니다.</p>
        <p>선택 ID: {selected.join(', ')}</p>
        <p>원본 로그 조회와 저장이 수행됩니다. 이 요청은 메일 발송을 하지 않습니다.</p>
        <Feedback error={action.error}/>
        <div className="flex justify-end gap-2">
          <button className="btn" disabled={action.busy} onClick={() => setConfirming(false)}>이전</button>
          <button className="btn primary" disabled={action.busy} onClick={() => void startCollection()}>
            {action.busy ? '시작 중…' : '명시적으로 승인하고 수집 시작'}
          </button>
        </div>
      </>}
    </Dialog>}
  </>
}

export function Detections({unclassified=false}:{unclassified?:boolean}) {
  const action = useAction()
  const [revision, setRevision] = useState(0)
  const refresh = () => setRevision(v => v + 1)
  const [page, setPage] = useState(1)
  const initial = { description: '', offense_type: '', offense_source: '', qradar_status: '', service_id: '', policy_id: '', status: unclassified ? '미분류 전체' : '', start: '', end: '', source_id: '', user_id: '', offense_id: '' }
  const [filters, updateFilters] = useState(initial)
  function setFilters(next: typeof initial) { updateFilters(next); setPage(1) }
  const [scenario, setScenario] = useState(false)
  const rules = useData<Rule[]>('/rules')
  const [extended, setExtended] = useState(false)
  const sources = useData<Source[]>('/log-sources')
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  const { data, error } = useData<{rows: Offense[]; total: number}>('/offenses?page=' + page + '&' + params, action.revision + revision)
  const services = useData<Service[]>('/services')
  const policies = useData<Policy[]>('/policies')
  const { detail, show } = useDetail(refresh)
  async function collect() {
    const result = await request<{ added: number; reviewed: number; skipped: number }>('/offenses/collect?extended=' + extended, 'POST')
    return `신규 ${result.added}건 · 재검토 ${result.reviewed}건 · 기존 유지 ${result.skipped}건`
  }
  return <div className="module">
    <PageTitle title={unclassified?'미분류 탐지':'Offense 조회 및 수집'}>
      {!unclassified && <>
      <div className="flex flex-wrap gap-2">
      <button className="btn" onClick={() => {action.clear(); setScenario(true)}}>가상 탐지 생성</button>
      <select aria-label="시연 범위" value={String(extended)} onChange={e => setExtended(e.target.value === 'true')}>
        <option value="false">기존 시연 5건</option><option value="true">통합 시연 21건</option>
      </select>
      <button className="btn primary" disabled={action.busy} onClick={() => action.run(collect)}>
        <Download size={16}/>{action.busy ? '수집 중…' : 'Mock QRadar 탐지 수집'}
      </button></div>
    </>}
    </PageTitle>
    {!unclassified && <ManualCollection refresh={refresh}/>}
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
        {Object.entries({description: 'Description', offense_type: 'Offense Type', offense_source: 'Offense Source', qradar_status: 'QRadar 상태'}).map(([name, label]) =>
          <input key={name} type="search" aria-label={'저장 ' + label} placeholder={label} value={filters[name as keyof typeof initial]}
            onChange={e => setFilters({...filters, [name]: e.target.value})}/>)}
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
          <option value="">전체 상태</option><option>미분류 전체</option>
          {['수집 완료', '분류 완료', '미매핑', '검토 필요', '비활성', '조회 실패', '결과 없음', '식별 오류', '시간 초과', '재검토', '미분류', '제외'].map(s => <option key={s}>{s}</option>)}
        </select>
        <button className="btn" onClick={() => setFilters({...initial, status: '제외'})}>제외 이력</button>
        <button className="btn" onClick={() => setFilters(initial)}>초기화</button>
      </div>
      <div className="toolbar">
        <span>총 {data?.total ?? 0}건 · {page}페이지</span>
        <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>이전</button>
        <button className="btn" disabled={page * 25 >= (data?.total ?? 0)} onClick={() => setPage(page + 1)}>다음</button>
      </div>
      <div className="detection-grid">
      <Table columns={['Offense ID', '탐지 시간 (KST)', '룰 이름', '시스템 / 행위', '정책 / 소명내역', 'User ID', '대상자 / 로그', '이메일 매핑', '처리 상태']}>
        {data?.rows.map(row => <tr key={row.id}>
          <td><button className="text-link" onClick={() => show(row.id)}>#{row.id}</button></td>
          <td className="timestamp">{new Date(row.detected_at).toLocaleString('sv-SE', { timeZone: 'Asia/Seoul' })}</td>
          <td>{row.rule}<small>{row.description} · {row.qradar_status}</small></td><td>{row.service || '—'}<small>{row.action}</small></td>
          <td>{row.policy || '—'}<small>{row.explanation}</small></td><td>{row.user_ids.join(', ') || '—'}</td>
          <td>{row.count}명 / {row.log_count}건</td><td>{row.email_status || '—'}</td>
          <td><Status value={row.status}/>{row.reason && <small>{row.reason}</small>}</td>
        </tr>)}
      </Table></div>
    </section>
    {detail}
  </div>
}
