import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Settings2, Plug, Play, ShieldCheck, Copy, Download } from 'lucide-react'
import { request } from '../api/client'
import type { Policy } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Submit } from '../components/Controls'
import { Table } from '../components/Table'

const tasks = { auth: '인증 · 버전', offenses: 'Offense', sources: '로그소스', rules: '룰', ariel: 'Ariel 검색' }
type Kind = keyof typeof tasks
type Options = {
  mode: 'real' | 'mock'
  base_url: string
  version: string
  has_token: boolean
  has_ca: boolean
  verify_ssl: boolean
  auto_collect: boolean
  connect_timeout: number
  search_timeout: number
  max_rows: number
  max_minutes: number
  interval_minutes: number
}
type Report = {
  path: string
  trace_id: string
  success: boolean
  http_status: number | null
  count: number
  fields: string[]
  structure?: object
  elapsed_ms: number
  error?: string
  versions?: string[]
  normalized?: object[]
  subjects?: number
  mapping?: { field: string; column: string; present: number }[]
  items?: { id: number; name: string; local_name: string | null; state: string; mapped: boolean }[]
  calls: { method: string; path: string; status: number }[]
}

type ArielPreview = {
  preview_id: string
  mode: Options['mode']
  offense_id: number
  policy_id: number
  policy_name: string
  rule_ids: number[]
  user_id: string | null
  source_ip: string | null
  source_ids: number[]
  start_time: string
  end_time: string
  max_rows: number
  timeout_seconds: number
  query: string
  expires_at: string
}

const exportPaths: Record<Kind, string> = {
  auth: '/api/help/versions',
  offenses: '/api/siem/offenses',
  sources: '/api/config/event_sources/log_source_management/log_sources',
  rules: '/api/analytics/rules',
  ariel: '/api/ariel/searches',
}

function ExportReview({ kind, mode, apiVersion, result, close }: {
  kind: Kind; mode: Options['mode']; apiVersion: string; result: Report; close: () => void
}) {
  const [approved, approve] = useState(false)
  const [error, setError] = useState('')
  const exportedAt = new Date().toISOString()
  const json = JSON.stringify({
    schema_version: 1,
    exported_at: exportedAt,
    mode,
    diagnostic: {
      check: tasks[kind],
      endpoint: exportPaths[kind],
      api_version: apiVersion || null,
      api_version_compatibility: !result.versions ? '미확인'
        : !apiVersion ? '버전 미설정'
          : result.versions.includes(apiVersion) ? '지원' : '불일치',
      success: result.success,
      http_status: result.http_status,
      elapsed_ms: result.elapsed_ms,
      count: result.count,
      trace_id: result.trace_id,
      call_count: result.calls.length,
      supported_versions: result.versions,
    },
    response_structure: {
      fields: result.fields,
      sample_shape: result.structure,
    },
  }, null, 2)

  function download() {
    try {
      const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }))
      const link = document.createElement('a')
      link.href = url
      link.download = `qradar-diagnostic-${exportedAt.replace(/[:.]/g, '-')}.json`
      link.click()
      URL.revokeObjectURL(url)
    } catch {
      setError('진단 파일을 다운로드하지 못했습니다.')
    }
  }

  return <Dialog title="진단 결과 반출 전 검토" close={close}>
    <p>아래 파일에는 응답 필드명과 구조가 포함됩니다. 내부 호스트명, IP, 사용자·정책 식별정보가 없는지 확인하세요. 자동 마스킹은 회사의 반출 승인을 대신하지 않습니다.</p>
    <pre className="max-h-96 overflow-auto">{json}</pre>
    <label className="check"><input type="checkbox" checked={approved} onChange={event => approve(event.target.checked)}/>
      승인된 환경에서 검토를 마쳤습니다.</label>
    <Feedback error={error}/>
    <div className="flex flex-wrap justify-end gap-2">
      <button className="btn" disabled={!approved} onClick={() => {
        void Promise.resolve().then(() => navigator.clipboard.writeText(json))
          .then(() => setError('')).catch(() => setError('진단 결과를 복사하지 못했습니다.'))
      }}><Copy size={15}/>JSON 복사</button>
      <button className="btn primary" disabled={!approved} onClick={download}><Download size={15}/>JSON 다운로드</button>
    </div>
  </Dialog>
}

function Diagnostics({ options, onVersions }: { options: Options; onVersions: (versions: string[]) => void }) {
  const [kind, choose] = useState<Kind>('auth')
  const [result, show] = useState<Report>()
  const [reviewExport, setReviewExport] = useState(false)
  const [traceCopyError, setTraceCopyError] = useState('')
  const [offset, page] = useState(0)
  const [ids, select] = useState<number[]>([])
  const [aqlPreview, setAqlPreview] = useState<ArielPreview>()
  const [aqlApproved, approveAql] = useState(false)
  const policies = useData<Policy[]>('/policies')
  const action = useAction()
  const catalog = kind === 'rules' || kind === 'sources'
  function run(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    void action.run(async () => {
      show(undefined)
      select([])
      setAqlPreview(undefined)
      approveAql(false)
      const start = Number(data.get('offset')) || 0
      page(start)
      if (kind === 'ariel') {
        const preview = await request<ArielPreview>('/integration/ariel/preview', 'POST', {
          mode: options.mode, kind, offense_id: Number(data.get('offense_id')),
          policy_id: Number(data.get('policy_id')),
          user_id: data.get('user_id') || null, source_ip: data.get('source_ip') || null,
        })
        setAqlPreview(preview)
        return 'AQL을 실행하지 않았습니다. 미리보기를 확인한 뒤 별도 승인하세요.'
      }
      const report = await request<Report>('/integration/probe', 'POST', {
        mode: options.mode, kind, offset: start, offense_id: Number(data.get('offense_id')) || null,
        policy_id: Number(data.get('policy_id')) || null,
        user_id: data.get('user_id') || null, source_ip: data.get('source_ip') || null,
      })
      show(report)
      if (kind === 'auth') onVersions(options.mode === 'real' ? report.versions ?? [] : [])
      return ''
    })
  }
  function confirmAql() {
    if (!aqlPreview || !aqlApproved) return
    const preview = aqlPreview
    setAqlPreview(undefined)
    approveAql(false)
    show(undefined)
    void action.run(async () => {
      const report = await request<Report>('/integration/ariel/confirm', 'POST', { preview_id: preview.preview_id })
      show(report)
      return ''
    })
  }
  return <section className="panel connection">
    <h2><Plug size={18}/>API 테스트</h2>
    <div className="flex flex-wrap gap-2">{(Object.keys(tasks) as Kind[]).map(task =>
      <button disabled={action.busy} key={task} className={kind === task ? 'btn primary' : 'btn'}
        aria-pressed={kind === task} onClick={() => {
          choose(task); show(undefined); select([]); setAqlPreview(undefined); approveAql(false); action.clear()
        }}>
        {tasks[task]}</button>)}</div>
    {(!aqlPreview || kind !== 'ariel') && <form key={kind} onSubmit={run}>
      {kind === 'auth' && <p>버전 헤더 없이 지원 목록을 조회합니다. 버전을 입력한 뒤 각 API의 권한을 별도로 확인하세요.</p>}
      {catalog && <label>조회 시작 위치 · 0부터 {options.max_rows}개씩
        <input name="offset" type="number" min={0} max={1000000} defaultValue={0}/></label>}
      {(kind === 'offenses' || kind === 'ariel') && <label>Offense ID
        <input name="offense_id" type="number" min={1} max={2147483647} required={kind === 'ariel'}
          placeholder="비워 두면 최근 최대 5건"/></label>}
      {kind === 'ariel' && <>
        <label>등록된 정책<select name="policy_id" required defaultValue="">
          <option value="">정책 선택</option>{policies.data?.filter(p => p.active).map(p =>
            <option value={p.id} key={p.id}>#{p.id} · {p.name} ({p.minutes}분)</option>)}
        </select></label>
        <div className="fields">
          <label>User ID<input name="user_id" autoComplete="off" placeholder="사용자 기반 정책만 입력"/></label>
          <label>출발지 IP<input name="source_ip" autoComplete="off" placeholder="선택 입력"/></label>
        </div>
        <p>미리보기 단계에서는 Offense와 정책만 읽습니다. AQL 검색은 실행하지 않습니다. <Link to="/policies" className="text-link">반환 필드 설정</Link></p>
      </>}
      <button className="btn" disabled={action.busy}><Play size={15}/>{action.busy ? '요청 처리 중…' : kind === 'ariel' ? 'AQL 미리보기' : (options.mode === 'mock' ? 'Mock 테스트 실행' : 'Real 테스트 실행')}</button>
    </form>}
    {aqlPreview && kind === 'ariel' && <div className="probe-result">
      <h3>Ariel AQL 실행 전 검토</h3>
      <p>아직 QRadar Ariel 검색을 실행하지 않았습니다. 아래 범위와 쿼리를 확인하고, 검색 실행을 명시적으로 승인하세요.</p>
      <dl>
        <div><dt>모드</dt><dd>{aqlPreview.mode === 'mock' ? 'Mock' : 'Real QRadar'}</dd></div>
        <div><dt>Offense · 정책</dt><dd>#{aqlPreview.offense_id} · #{aqlPreview.policy_id} {aqlPreview.policy_name}</dd></div>
        <div><dt>Rule ID</dt><dd>{aqlPreview.rule_ids.join(', ') || '없음'}</dd></div>
        <div><dt>대상 User ID</dt><dd>{aqlPreview.user_id || '정책에서 지정하지 않음'}</dd></div>
        <div><dt>출발지 IP</dt><dd>{aqlPreview.source_ip || '없음'}</dd></div>
        <div><dt>허용 Log Source ID</dt><dd>{aqlPreview.source_ids.join(', ')}</dd></div>
        <div><dt>조회 기간</dt><dd>{aqlPreview.start_time} ~ {aqlPreview.end_time}</dd></div>
        <div><dt>최대 결과 · Timeout</dt><dd>{aqlPreview.max_rows}건 · {aqlPreview.timeout_seconds}초</dd></div>
        <div><dt>승인 만료</dt><dd>{new Date(aqlPreview.expires_at).toLocaleString()}</dd></div>
      </dl>
      <h4>실행될 AQL</h4>
      <pre className="max-h-96 overflow-auto">{aqlPreview.query}</pre>
      <label className="check"><input type="checkbox" checked={aqlApproved}
        onChange={event => approveAql(event.target.checked)}/>
        위 QRadar Offense, 대상, 기간, 결과 제한 및 AQL 검색 실행을 승인합니다.</label>
      <div className="flex flex-wrap justify-end gap-2">
        <button className="btn" disabled={action.busy} onClick={() => {
          setAqlPreview(undefined); approveAql(false)
        }}>취소</button>
        <button className="btn primary" disabled={!aqlApproved || action.busy} onClick={confirmAql}>
          <ShieldCheck size={15}/>{action.busy ? 'Ariel 검색 중…' : '승인하고 Ariel 검색 실행'}
        </button>
      </div>
    </div>}
    <Feedback error={action.error || result?.error || policies.error} notice={action.notice}/>
    {result && <div className="probe-result">
    <div className="flex flex-wrap items-center gap-2">
      <button className="btn" onClick={() => setReviewExport(true)}>진단 결과 내보내기</button>
      <span>Trace ID · {result.trace_id}</span>
      <button className="btn" onClick={() => {
        void Promise.resolve().then(() => navigator.clipboard.writeText(result.trace_id))
          .then(() => setTraceCopyError('')).catch(() => setTraceCopyError('Trace ID를 복사하지 못했습니다.'))
      }}>Trace ID 복사</button>
    </div>
    <Feedback error={traceCopyError}/>
      <div className="flex flex-wrap items-center gap-3">
        <span className={result.success ? 'badge done' : 'badge error'}>{result.success ? '성공' : '실패'}</span>
        <strong>{result.http_status ? 'HTTP ' + result.http_status : options.mode === 'mock' ? 'Mock' : '응답 없음'}</strong>
        <span>{result.elapsed_ms} ms</span><span>{result.count}건</span>
      </div>
      <pre>{result.path}</pre>
      {result.calls.length > 1 && <details><summary>호출 내역</summary>
        {result.calls.map((c,i) => <pre key={i}>{c.status}　{c.method} {c.path}</pre>)}</details>}
      {result.versions && <p>지원 버전　{result.versions.join(', ')}</p>}
      {result.normalized && <><h3>내부 정규화 미리보기</h3><pre>{JSON.stringify(result.normalized, null, 2)}</pre></>}
      {result.mapping && <>
        <h3>필드 매핑 · {result.subjects === undefined ? '식별 검증 실패' : '대상자 ' + result.subjects + '명'}</h3>
        <Table columns={['표준 필드', '응답 필드', '값이 있는 행']}>
          {result.mapping.map(m => <tr key={m.field}><td>{m.field}</td><td>{m.column}</td><td>{m.present}</td></tr>)}
        </Table>
      </>}
      {result.items && <>
        <Table columns={['선택', 'ID', 'QRadar 이름', '기존 이름', '상태', '매핑']}>
          {result.items.map(r => <tr key={r.id}>
            <td><input type="checkbox" aria-label={r.name} checked={ids.includes(r.id)} disabled={r.state !== '신규'}
              onChange={e => select(e.target.checked ? [...ids,r.id] : ids.filter(i => i !== r.id))}/></td>
            <td>{r.id}</td><td>{r.name}</td><td>{r.local_name ?? '—'}</td><td>{r.state}</td><td>{r.mapped ? '연결' : '미매핑'}</td>
          </tr>)}
        </Table>
        <p>선택한 신규 ID와 이름만 로컬에 등록합니다. 기존 항목은 유지합니다.</p>
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn" disabled={!ids.length || action.busy} onClick={() => action.run(async () => {
            const r = await request<{added:number}>('/integration/register','POST',{ mode:options.mode, kind, offset, ids })
            show(undefined); select([])
            return `${r.added}개 등록 완료`
          })}>선택 등록 ({ids.length})</button>
          <Link className="text-link" to={kind === 'rules' ? '/rules' : '/sources'}>{kind === 'rules' ? '정책 매핑' : '시스템 매핑'}</Link>
        </div>
      </>}
      {result.fields.length > 0 && <><h3>응답 필드</h3><p>{result.fields.join(', ')}</p>
        <details><summary>첫 응답 JSON 구조 · 값 마스킹</summary><pre>{JSON.stringify(result.structure, null, 2)}</pre></details></>}
      {reviewExport && <ExportReview kind={kind} mode={options.mode} apiVersion={options.version}
        result={result} close={() => setReviewExport(false)}/>}
    </div>}
  </section>
}

function Preflight({ options }: { options: Options }) {
  const [rows, setRows] = useState<Record<string,string>>({})
  const action = useAction()
  function run(host?: string) {
    setRows({})
    void action.run(async () => {
      setRows(await request<Record<string,string>>('/integration/preflight', 'POST', {address:host ?? ''}))
      return ''
    })
  }
  return <section className="panel connection mt-4">
    <h2>VDI 사전 점검</h2>
    <p>백엔드 실행 환경을 확인합니다. Docker에서는 호스트와 컨테이너의 환경이 다릅니다.</p>
    <button className="btn justify-self-start" disabled={action.busy} onClick={() => run()}>로컬 환경 점검</button>
    <p>저장된 QRadar Console 주소에만 직접 연결합니다. Real 모드와 SSL 검증을 확인한 후 토큰 없이 TCP 및 인증서를 점검합니다.</p>
    <button className="btn justify-self-start"
      disabled={options.mode !== 'real' || !options.base_url || action.busy}
      onClick={() => run(options.base_url)}>TCP 및 인증서 점검</button>
    <Feedback error={action.error}/>
    {action.busy && <p>점검 중…</p>}
    {Object.keys(rows).length > 0 && <dl>{Object.entries(rows).map(([name,value]) =>
      <div className="history-item flex flex-wrap justify-between gap-2" key={name}>
        <dt>{name}</dt><dd className="break-all">{value}</dd>
      </div>)}</dl>}
  </section>
}

function Console({ initial }: {initial: Options}) {
  const [options, setOptions] = useState(initial)
  const [version, setVersion] = useState(initial.version)
  const [supportedVersions, setSupportedVersions] = useState<string[]>([])
  const [dirty, change] = useState(false)
  const action = useAction()
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const value = (key: string) => String(form.get(key) ?? '').trim()
    void action.run(async () => {
      const data = {
        mode:value('mode'), base_url:value('base_url'), version,
        token: form.has('clear_token') ? '' : value('token') || undefined,
        ca_pem: form.has('clear_ca') ? '' : value('ca_pem') || undefined,
        verify_ssl:form.has('verify_ssl'), auto_collect:form.has('auto_collect'),
        connect_timeout:Number(value('connect_timeout')), search_timeout:Number(value('search_timeout')),
        max_rows:Number(value('max_rows')), max_minutes:Number(value('max_minutes')),
        interval_minutes:Number(value('interval_minutes')),
      }
      setOptions(await request<Options>('/integration/settings','PUT',data))
      change(false)
      return '서버 메모리에 적용했습니다. 재시작하면 환경변수 설정으로 돌아갑니다.'
    })
  }
  return <div className="module">
    <div className="page-heading flex items-center gap-3">
      <h1>QRadar 연결</h1><span className={options.mode === 'mock' ? 'mock' : 'badge waiting'}>
        {options.mode === 'mock' ? 'Mock · 가상 응답' : 'Real · 수동 시험'}</span>
    </div>
    <div className="connection-grid">
      <section className="panel connection">
        <h2><Settings2 size={18}/>QRadar 연결</h2>
        <form onSubmit={save} key={action.revision} autoComplete="off" onChange={() => change(true)}>
          <div className="fields">
            <label>연동 모드<select name="mode" defaultValue={options.mode} onChange={() => setSupportedVersions([])}>
              <option value="mock">Mock</option><option value="real">Real</option></select></label>
            <label>API Version<input name="version" value={version} onChange={e => setVersion(e.target.value)} placeholder="버전 확인 후 입력"/></label>
          </div>
          {supportedVersions.length > 0 && <label>지원 API Version 선택
            <select aria-label="지원 API Version 선택" defaultValue="" onChange={e => {
              if (e.target.value) setVersion(e.target.value)
            }}>
              <option value="">지원 버전 목록</option>
              {supportedVersions.map(item => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>}
          <label>Console Base URL<input name="base_url" defaultValue={options.base_url} placeholder="https://console.example.invalid"/></label>
          <label>SEC API Token<input name="token" type="password" autoComplete="new-password" placeholder={options.has_token ? '등록됨 · 같은 주소에서는 유지' : '환경변수 또는 임시 입력'}/></label>
          {options.has_token && <label className="check"><input type="checkbox" name="clear_token"/>저장된 토큰 지우기</label>}
          <label className="check"><input type="checkbox" name="verify_ssl" defaultChecked={options.verify_ssl}/>SSL 인증서 검증 (권장)</label>
          <details><summary>사용자 정의 CA 인증서 {options.has_ca && '· 등록됨'}</summary>
            <label>PEM 인증서<textarea name="ca_pem" rows={4} placeholder="인증서 공개 부분만 입력하세요."/></label>
            {options.has_ca && <label className="check"><input type="checkbox" name="clear_ca"/>사용자 CA 지우기</label>}
          </details>
          <div className="fields">
            <label>연결 제한 (초)<input type="number" name="connect_timeout" min={1} max={30} required defaultValue={options.connect_timeout}/></label>
            <label>검색 제한 (초)<input type="number" name="search_timeout" min={1} max={120} required defaultValue={options.search_timeout}/></label>
            <label>최대 결과 (건)<input type="number" name="max_rows" min={1} max={100} required defaultValue={options.max_rows}/></label>
            <label>최대 조회 기간 (분)<input type="number" name="max_minutes" min={1} max={2880} required defaultValue={options.max_minutes}/></label>
            <label className="check"><input type="checkbox" name="auto_collect" defaultChecked={options.auto_collect}/>자동 수집 설정</label>
            <label>수집 주기 (분)<input type="number" name="interval_minutes" min={5} max={1440} required defaultValue={options.interval_minutes}/></label>
          </div>
          <p>자동 수집은 설정값만 보관합니다. 이번 단계에서는 수동 테스트만 실행합니다.</p>
          <Feedback error={action.error} notice={!dirty ? action.notice : undefined}/>
          <Submit busy={action.busy} label="설정 적용"/>
        </form>
      </section>
      <div className="min-w-0">
        <div className="feedback flex gap-2 items-center mb-4"><ShieldCheck size={18}/>응답 본문은 저장하지 않습니다. 진단 로그에 상태와 건수만 남깁니다. 선택 등록한 룰과 로그소스는 로컬 DB에 남습니다.</div>
        {dirty ? <section className="panel connection">설정을 적용한 뒤 테스트하세요.</section> :
          <Diagnostics key={action.revision} options={options} onVersions={setSupportedVersions}/>}
        <Preflight options={options}/>
      </div>
    </div>
  </div>
}

export function Integration() {
  const {data, error} = useData<Options>('/integration/settings')
  return data ? <Console initial={data}/> : <Feedback error={error} notice="연동 설정을 불러오는 중…"/>
}
