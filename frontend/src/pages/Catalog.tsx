import { useState, type FormEvent, type ReactNode } from 'react'
import { Plus } from 'lucide-react'
import { request } from '../api/client'
import type { Service, Policy, Source, Rule } from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

const period = "START '{{start_time}}' STOP '{{end_time}}'"
const events = "SELECT * FROM events WHERE INOFFENSE({{offense_id}}) " + period
const userQuery = `SELECT * FROM events WHERE logsourceid IN ({{logsource_ids}}) AND "user_id" = '{{user_id}}' ` + period

function PolicyFields({ policy, services, children }: { policy?: Policy; services: Service[]; children: ReactNode }) {
  const [system, setSystem] = useState(policy?.service_id)
  const [mode, setMode] = useState(policy?.identity_mode ?? 'events')
  const [scope, setScope] = useState(policy?.query_mode ?? 'offense')
  const [daily, setDaily] = useState(policy?.aggregation.period_mode === 'day_kst')
  const [late, setLate] = useState(Number(policy?.aggregation.late_minutes ?? 0))
  const [dedicated, setDedicated] = useState(!!(policy?.aggregation.dedicated_source_ids as number[] | undefined)?.length)
  const [query, setQuery] = useState(policy?.aql || events)
  const [summaryFields, setSummaryFields] = useState(policy?.summary_fields.join(', ') ?? '')
  const [fields, setFields] = useState(policy?.fields.join(', ') ?? 'marker, action')
  const [revision,retry] = useState(0)
  const sources = useData<Source[]>('/log-sources',revision)
  const rules = useData<Rule[]>('/rules',revision)
  const ready = !!(sources.data && rules.data)
  return <>
    <label>시스템<select name="service_id" required value={system ?? ''} onChange={e => {setSystem(Number(e.target.value));setDedicated(false)}}>
      <option value="">시스템 선택</option>
      {services.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
    </select></label>
    <label>심각도<select name="severity" defaultValue={policy?.severity ?? '중간'}>
      {['낮음', '중간', '높음', '긴급'].map(level => <option key={level}>{level}</option>)}
    </select></label>
    <label className="span-all">소명내역<input name="explanation" defaultValue={policy?.explanation}/></label>
    <label>설명<input name="description" defaultValue={policy?.description} /></label>
    <label className="span-all">Description 키워드 · 쉼표로 구분
      <input name="description_keywords" defaultValue={policy?.description_keywords.join(', ')} placeholder="예시  고객조회, 과다"/>
    </label>
    <label>문자열 비교<select name="keyword_mode" defaultValue={policy?.keyword_mode}>
      <option value="contains">포함</option><option value="exact">전체 일치</option>
    </select></label>
    <label>키워드 결합<select name="keyword_logic" defaultValue={policy?.keyword_logic}>
      <option>OR</option><option>AND</option>
    </select></label>
    <label className="span-all">제외 키워드 · 하나라도 포함되면 제외
      <input name="exclude_keywords" defaultValue={policy?.exclude_keywords.join(', ')}/>
    </label>
    <small className="span-all">시스템에 Description 조건을 등록하면 해당 시스템은 활성 Description 정책으로만 분류합니다. 기존 룰 전용 정책도 함께 검토하세요.</small>
    <label className="span-all">자동 매핑 키워드 · 쉼표로 구분
      <input name="keywords" defaultValue={policy?.keywords.join(', ')} placeholder="룰 이름에 포함된 단어 중 하나와 일치" />
    </label>
    <input type="hidden" name="loaded" value={ready ? 'yes' : 'no'}/>
    <label>연결 로그소스 · 복수 선택
      {sources.data && <select multiple name="source_ids" onChange={()=>setDedicated(false)} key={system} defaultValue={policy?.source_ids.map(String)}>
        {sources.data.filter(s => s.service_id === system).map(s => <option key={s.id} value={s.id}>{s.id} · {s.name}</option>)}
      </select>}
    </label>
    <label>직접 연결 룰 · 복수 선택
      {rules.data && <select multiple name="rule_ids" defaultValue={policy?.rule_ids.map(String)}>
        {rules.data.map(r => <option key={r.id} value={r.id} disabled={r.candidates.some(c => c.source === 'manual' && c.policy_id !== policy?.id)}>{r.id} · {r.name}</option>)}
      </select>}
    </label>
    <small className="span-all">Ctrl 키로 여러 항목을 선택하세요. 자동 매핑 룰　{rules.data?.filter(r => r.candidates.some(c => c.source === 'keyword' && c.policy_id === policy?.id)).map(r => r.name).join(', ') || '없음'}</small>
    <label>대상자 추출 방식<select name="identity_mode" value={mode} onChange={e => setMode(e.target.value)}>
      <option value="events">관련 이벤트</option><option value="field">Offense 필드</option><option value="custom">사용자 정의 AQL</option>
    </select></label>
    <label>Offense 식별 필드<input name="offense_field" defaultValue={policy?.offense_field ?? 'offense_source'}/></label>
    <label className="span-all">대상자 추출 AQL · 사용자 정의 방식에 적용
      <textarea name="identity_aql" rows={2} defaultValue={policy?.identity_aql || events}/></label>
    <label>사용자 ID 필드<input required name="user_id_field" defaultValue={policy?.user_id_field ?? 'user_id'} /></label>
    <label>사용자 이름 필드<input required name="user_name_field" defaultValue={policy?.user_name_field ?? 'user_name'} /></label>
    <details className="span-all query-test">
      <summary>QRadar 반환 필드 매핑</summary>
      <div className="fields">
        {Object.entries({event_time:'로그 발생 시간', logsource_id:'로그소스 식별', source_ip:'출발지 IP', raw_log:'원본 로그', department:'부서 반환 필드'}).map(([key, label]) =>
          <label key={key}>{label}<input name={'map_' + key} defaultValue={policy?.field_mapping[key] ?? ''} placeholder={key === 'logsource_id' ? '기본 logsourceid' : '반환 열 이름'}/></label>)}
      </div>
      <label>사용자 정의 매핑 · 표준명과 반환 열의 JSON 객체
        <textarea name="custom_mapping" defaultValue={JSON.stringify(Object.fromEntries(Object.entries(policy?.field_mapping ?? {})
          .filter(([key]) => !['event_time', 'logsource_id', 'source_ip', 'raw_log', 'department'].includes(key))))}/>
      </label>
    </details>
    <label>원본 조회 방식<select name="query_mode" value={scope} onChange={e => {
      setScope(e.target.value)
      if(e.target.value==='policy_user') {
        setMode('field')
        if([events,userQuery].includes(query)) setQuery(userQuery.replace(period, "AND \"ACTION\" = 'download'"))
        return
      }
      if (e.target.value !== 'custom' && [events, userQuery].includes(query)) setQuery(e.target.value === 'user' ? userQuery : events)
    }}><option value="offense">Offense ID</option><option value="user">User ID</option><option value="policy_user">사용자·정책 전체 조회</option><option value="custom">사용자 정의 AQL</option></select></label>
    {scope==='policy_user' && <fieldset className="span-all fields">
      <legend>근거와 전체 조회 범위</legend>
      <p className="span-all">Offense 필드 방식과 offense_source를 사용하세요. Raw에 사용자 ID와 이름, 로그소스, 시간, 행위 필드를 반환하고 사용자 조건의 필드명을 맞추세요. ACTION 예시는 실제 행위 조건으로 바꾸세요. INOFFENSE는 근거 조회에 자동 적용합니다. Summary AQL은 비워 두세요.</p>
      <label>기간 방식<select name="period_mode" value={daily?'day_kst':'rolling'} onChange={e=>setDaily(e.target.value==='day_kst')}>
        <option value="rolling">조회 기간</option><option value="day_kst">당일 (KST)</option></select></label>
      {daily && <>
        <label>업무일 기준<select name="business_days_back" defaultValue={Number(policy?.aggregation.business_days_back ?? 0)}>
          <option value="0">Offense 시작일</option><option value="1">전일 배치</option></select></label>
        <label>지연 수신 (분)<input type="number" required min={0} max={1440} value={late} name="late_minutes" onChange={e=>setLate(Number(e.target.value))}/></label>
        <p>연결 최대 조회 기간을 {1440+late}분 이상으로 설정하세요. devicetime은 업무일 하루로 제한합니다.</p>
      </>}
      <label className="span-all"><input type="checkbox" name="dedicated" checked={dedicated} onChange={e=>setDedicated(e.target.checked)}/> 선택한 로그소스 모두가 해당 업무 전용임을 확인했습니다. 혼합 소스는 행위 필터가 필요합니다.</label>
    </fieldset>}
    {scope==='policy_user' && daily ? <input type="hidden" name="minutes" value={1440+late}/> : <label>조회 기간 (분)<input name="minutes" type="number" required min="1" max="10080" defaultValue={policy?.minutes ?? 60}/></label>}
    <label>최대 결과 (건)<input name="max_rows" type="number" required min="1" max="10000" defaultValue={policy?.max_rows ?? 500}/></label>
    <label>타임아웃 (초)<input name="timeout" type="number" required min="1" max="120" defaultValue={policy?.timeout ?? 15}/></label>
    <label className="span-all">Raw · 원본 로그 추출 AQL
      <textarea required name="aql" rows={4} value={query} onChange={e => setQuery(e.target.value)}/></label>
    <label>회신 기한 일수 · 0 미설정<input name="deadline_days" type="number" min="0" max="3650" defaultValue={policy?.deadline_days ?? 0}/></label>
    <label className="span-all">Summary AQL · 대상자별 동적 집계
      <textarea name="summary_aql" rows={3} defaultValue={policy?.summary_aql}
        placeholder={'SELECT user_id, COUNT(*) AS total FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY user_id ' + period}/></label>
    <label className="span-all">Summary 필드 · 쉼표로 구분
      <input name="summary_fields" value={summaryFields} onChange={e => setSummaryFields(e.target.value)}/></label>
    <QueryTest policy={policy} fields={fields} setFields={setFields} summaryFields={summaryFields} setSummaryFields={setSummaryFields}/>
    <label className="span-all">추출 필드 · 쉼표로 구분
      <input name="fields" value={fields} onChange={e => setFields(e.target.value)} /></label>
    <label className="span-all">추가 집계 조건 · JSON 객체
      <small>raw_schema · summary_schema 배열에서 key, label, format(text/number/kst), required를 설정합니다. 배열 순서가 요약 출력 순서입니다.</small>
      <input name="aggregation" defaultValue={JSON.stringify(Object.fromEntries(Object.entries(policy?.aggregation ?? {}).filter(([key])=>!['period_mode','business_days_back','late_minutes','dedicated_source_ids'].includes(key))))} /></label>
    <p className="span-all unit">메일·요약·Excel 템플릿은 각 템플릿 관리 화면에서 시스템 또는 정책 단위로 연결합니다.</p>
    <input type="hidden" name="mail_template" value={policy?.mail_template ?? ''}/>
    <input type="hidden" name="summary_template" value={policy?.summary_template ?? ''}/>
    <input type="hidden" name="excel_template" value={policy?.excel_template ?? ''}/>
    {!ready && (sources.error || rules.error ? <div className="span-all">
      <Feedback error={sources.error || rules.error}/>
      <button type="button" className="btn" onClick={()=>retry(v=>v+1)}>룰과 로그소스 다시 불러오기</button>
    </div> : <p className="span-all operation-hint" role="status">룰과 로그소스를 불러온 후 검증하고 저장할 수 있습니다.</p>)}
    <fieldset disabled={!ready} className="span-all grid gap-3">{children}</fieldset>
  </>
}

function policyValues(form: FormData) {
  const read = (key: string) => String(form.get(key) ?? '').trim()
  const list = (key: string) => read(key).split(',').map(v => v.trim()).filter(Boolean)
  if (form.get('loaded') !== 'yes') throw Error('룰과 로그소스를 불러온 뒤 다시 시도하세요.')
  if (!form.has('service_id') || !form.get('service_id')) throw Error('시스템을 선택하세요.')
  let aggregation, field_mapping
  try {
    field_mapping = JSON.parse(read('custom_mapping') || '{}')
    if (!field_mapping || typeof field_mapping !== 'object' || Array.isArray(field_mapping)) throw Error()
    for (const key of ['event_time', 'logsource_id', 'source_ip', 'raw_log', 'department']) {
      if (read('map_' + key)) field_mapping[key] = read('map_' + key)
    }
    aggregation = JSON.parse(read('aggregation') || '{}')
    if(!aggregation || Array.isArray(aggregation) || typeof aggregation!=='object') throw Error()
    for(const k of ['period_mode','business_days_back','late_minutes','dedicated_source_ids']) delete aggregation[k]
    if(read('query_mode')==='policy_user'){
      if(form.has('dedicated')) aggregation.dedicated_source_ids=form.getAll('source_ids').map(Number)
      if(read('period_mode')==='day_kst') Object.assign(aggregation,{
        period_mode:'day_kst',business_days_back:Number(read('business_days_back')),late_minutes:Number(read('late_minutes')),
      })
    }
  } catch {
    throw new Error('사용자 정의 매핑과 집계 조건에 올바른 JSON 객체를 입력하세요.')
  }
  return {
    service_id: Number(read('service_id')), severity: read('severity'), description: read('description'),
    source_ids: form.getAll('source_ids').map(Number), rule_ids: form.getAll('rule_ids').map(Number),
    identity_mode: read('identity_mode'), offense_field: read('offense_field'), identity_aql: read('identity_aql'),
    query_mode: read('query_mode'), explanation: read('explanation'), summary_template: read('summary_template') || null,
    minutes: Number(read('minutes')), timeout: Number(read('timeout')), max_rows: Number(read('max_rows')),
    description_keywords: list('description_keywords'), exclude_keywords: list('exclude_keywords'),
    keyword_mode: read('keyword_mode'), keyword_logic: read('keyword_logic'),
    deadline_days:Number(read('deadline_days')), summary_aql: read('summary_aql'), summary_fields: list('summary_fields'),
    keywords: list('keywords'), fields: list('fields'), field_mapping, aggregation, aql: read('aql'),
    user_id_field: read('user_id_field'), user_name_field: read('user_name_field'),
    mail_template: read('mail_template') || null, excel_template: read('excel_template') || null,
  }
}

export function Catalog({ title, path }: { title: string; path: string }) {
  const mode = path === '/services' ? '시스템' : '정책'
  const extraction = path === '/extraction'
  const endpoint = mode === '시스템' ? '/services' : '/policies'
  const [editing, edit] = useState<Service | Policy | 'new' | null>(null)
  const [copy, setCopy] = useState<Policy>()
  const [service, setService] = useState('')
  const action = useAction()
  const services = useData<Service[]>('/services', action.revision)
  const policies = useData<Policy[]>('/policies', action.revision)
  const names = new Map(services.data?.map(s => [s.id, s.name]))
  const current = editing && editing !== 'new' ? editing : undefined

  const [validated, markValidated] = useState(false)
  function validate(form:FormData) {
    void action.run(async()=>{
      markValidated(false)
      await request('/policies/validate'+(current?'?key='+current.id:''),'POST',{
        name:form.get('name'),active:form.has('active'),...policyValues(form),
      })
      markValidated(true)
      return '정책 설정 검증 완료'
    })
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (extraction && !current) return
    const form = new FormData(event.currentTarget)
    void action.run(async () => {
      const body = {
        name: form.get('name'), active: form.has('active'),
        ...(mode === '정책' ? policyValues(form) : { description: form.get('description') }),
      }
      if (mode==='정책' && body.active) {
        await request('/policies/validate'+(current?'?key='+current.id:''),'POST',body)
      }
      await request(current ? endpoint + '/' + current.id : endpoint, current ? 'PUT' : 'POST', body)
      setCopy(undefined)
      markValidated(false)
      edit(null)
      return '저장했습니다.'
    })
  }

  function controls(row: Service | Policy) {
    const { id, ...data } = row
    return <div className="flex gap-2">
      <button className="btn" onClick={() => { action.clear(); edit(row) }}>수정</button>
      {!extraction && 'rule_ids' in row && <button className="btn" onClick={() => {
        action.clear()
        setCopy({ ...row, id: 0, active: false, name: row.name + ' 복사본', rule_ids: [] })
        edit('new')
      }}>복제</button>}
      {!extraction && <>
        <button className="btn" onClick={() => action.run(async () => {
          const body = mode === '시스템' ? { name: row.name } : data
          await request(endpoint + '/' + id, 'PUT', { ...body, active: !row.active })
          return '활성 상태를 변경했습니다.'
        })}>{row.active ? '비활성화' : '활성화'}</button>
        <button className="btn danger" onClick={() => {
          if (confirm(`‘${row.name}’ 항목을 삭제하시겠습니까?`)) void action.run(async () => {
            await request(endpoint + '/' + id, 'DELETE')
            return '삭제했습니다.'
          })
        }}>삭제</button>
      </>}
    </div>
  }

  return <div className="module">
    <PageTitle title={title}>
      {path==='/policies' && <div className="flex gap-2"><a className="btn" href="/excel-settings">정책별 Excel 열</a><a className="btn" href="/rules">QRadar 룰 매핑</a><a className="btn" href="/exceptions">탐지 예외 관리</a></div>}
      {extraction && <a className="btn" href="/integrations">QRadar Ariel 실행</a>}
      {extraction && <button className="btn primary" onClick={() => {action.clear(); edit('new')}}>AQL 직접 실행 · Mock</button>}
      {!extraction && <button className="btn primary" onClick={() => { action.clear(); edit('new') }}>
        <Plus size={16}/>{mode} 추가</button>}
    </PageTitle>
    <Feedback error={services.error || policies.error || (!editing ? action.error : '')} notice={action.notice} />
    {mode === '정책' && !extraction && <section className="panel mb-4">
      <div className="panel-title"><h2>시스템별 탐지 정책</h2></div>
      <div className="px-5 pb-4">
        {services.data?.map(s => <details key={s.id}>
          <summary>{s.name} · 정책 {s.policies}개 · 로그소스 {s.sources.length}개</summary>
          <div className="flex flex-wrap gap-3 p-3">
            <a className="btn" href={'/sources?service=' + s.id}>로그소스 관리</a>
            {policies.data?.filter(p => p.service_id === s.id).map(p =>
              <button key={p.id} className="text-link" onClick={() => {action.clear(); edit(p)}}>{p.name}{p.active ? '' : ' (비활성)'}</button>)}
          </div>
        </details>)}
        <MappingTest/>
      </div>
    </section>}
    <section className="panel">
      {mode === '시스템' ?
        <Table columns={['ID', '시스템명', '연결 로그소스', '등록 정책', '매핑 룰', '등록 / 수정일', '상태', '관리']}>
          {services.data?.map(row => <tr key={row.id}><td>{row.id}</td><td><strong>{row.name}</strong><div>{row.description}</div></td>
            <td><details><summary>{row.sources.length}개</summary>{row.sources.map(name => <div key={name}>{name}</div>)}</details></td>
            <td><details><summary>{row.policies}개</summary>{row.policy_names.map(name => <div key={name}>{name}</div>)}</details></td><td>{row.rules}개</td>
            <td>{row.created_at.slice(0, 10)} / {row.updated_at.slice(0, 10)}</td>
            <td><Status value={row.active ? '활성' : '비활성'} /></td><td>{controls(row)}</td></tr>)}
        </Table> :
        <>
          <div className="toolbar">
            <select aria-label="시스템 필터" value={service} onChange={e => setService(e.target.value)}>
              <option value="">전체 시스템</option>
              {services.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <Table columns={['시스템', '탐지 정책', ...(extraction ? ['사용자 식별 필드', '추출 필드'] : ['심각도', '키워드']), '상태', '관리']}>
            {policies.data?.filter(p => !service || String(p.service_id) === service).map(p =>
              <tr key={p.id}><td>{names.get(p.service_id)}</td><td><strong>#{p.id} {p.name}</strong><div>{p.explanation}</div></td>
                {extraction ? <><td>{p.user_id_field} / {p.user_name_field}</td><td>{p.fields.join(', ')}</td></>
                  : <><td>{p.severity}</td><td>{p.description_keywords.join(', ') || p.keywords.join(', ') || '—'}</td></>}
                <td><Status value={p.active ? '활성' : '비활성'} /></td><td>{controls(p)}</td>
              </tr>)}
          </Table>
        </>}
    </section>
    {editing && <Dialog title={extraction && !current ? 'AQL 직접 실행 · Mock' : mode + (current ? ' 수정' : ' 추가')} close={() => { edit(null); setCopy(undefined); markValidated(false); action.clear() }}>
      <form onSubmit={save} onChange={()=>markValidated(false)}>
        <div className="fields">
          <label>{mode}명<input required maxLength={150} name="name" defaultValue={current?.name ?? copy?.name}/></label>
          <label className="check"><input type="checkbox" name="active" defaultChecked={current?.active ?? copy?.active ?? true}/>활성화</label>
          {mode === '시스템' && <label className="span-all">시스템 설명<input name="description" defaultValue={current?.description}/></label>}
          {mode === '정책' && <PolicyFields policy={(current ?? copy) as Policy | undefined} services={services.data ?? []}>
            {(!extraction || current) && <>
              <button type="button" className="btn" disabled={action.busy}
                onClick={e=>validate(new FormData(e.currentTarget.form!))}>정책 검증</button>
              <small>{validated ? '검증 완료 · 저장 시 다시 확인합니다.' : '작성 중 · 활성화 저장 전에 매핑, 필드, AQL 구문을 검증합니다.'}</small>
            </>}
            <Feedback error={action.error} />
            {extraction && !current ? <p>시스템과 조회 조건을 입력한 후 미리보기 또는 Mock 실행을 사용하세요. 정책은 저장되지 않습니다.</p> : <Submit busy={action.busy} />}
          </PolicyFields>}
        </div>
        {mode === '시스템' && <><Feedback error={action.error}/><Submit busy={action.busy}/></>}
      </form>
    </Dialog>}
  </div>
}

interface Result {
  status: string
  error?: string
  query: string
  rows: Record<string, string>[]
  elapsed_ms: number
}

function QueryTest({ policy, fields, setFields, summaryFields, setSummaryFields }: {
  policy?: Policy; fields: string; setFields: (s: string) => void
  summaryFields: string; setSummaryFields: (s: string) => void
}) {
  const [stage, setStage] = useState('logs')
  const summary = stage === 'summary'
  const apply = summary ? setSummaryFields : setFields
  const [result, show] = useState<Result>()
  const action = useAction()
  function test(form: HTMLFormElement, operation: string) {
    const data = new FormData(form)
    const date = (name: string) => data.get(name) ? new Date(String(data.get(name))).toISOString() : null
    show(undefined)
    void action.run(async () => {
      const result = await request<Result>('/aql/' + operation, 'POST', {
        policy: { ...policyValues(data), name: data.get('name') || '시연 정책', active: data.has('active') },
        policy_id: policy?.id || undefined, stage: data.get('stage'), offense_id: Number(data.get('test_id')),
        user_id: data.get('test_user'), start: date('start'), end: date('end'),
      })
      if (result.error) throw Error(result.error)
      show(result)
      return ''
    })
  }
  const columns = [...new Set(result?.rows.flatMap(row => Object.keys(row)))]
  const selected = (summary ? summaryFields : fields).split(',').map(s => s.trim()).filter(Boolean)
  return <details className="span-all query-test" open={!policy}>
    <summary>AQL 변수 안내 · 미리보기 및 Mock 테스트</summary>
    <p>{'{{offense_id}} 탐지 ID · {{user_id}} 대상자 · {{source_ip}} 출발지 IP · {{logsource_id}} 단일 소스 · {{logsource_ids}} 복수 소스 · {{start_time}} 시작 · {{end_time}} 종료'}</p>
    <div className="fields">
      <label>테스트 Offense ID<input name="test_id" type="number" defaultValue="7001"/></label>
      <label>테스트 User ID<input name="test_user" defaultValue="demo-a"/></label>
      <label>조회 시작 (현지 시간)<input name="start" type="datetime-local"/></label>
      <label>조회 종료 (현지 시간)<input name="end" type="datetime-local"/></label>
      <label>테스트 대상<select name="stage" value={stage} onChange={e => {setStage(e.target.value); show(undefined)}} disabled={action.busy}>
        <option value="logs">Raw · 원본 로그</option><option value="summary">Summary · 동적 집계</option><option value="identity">대상자 추출 AQL</option></select></label>
      <small>시간을 비우면 탐지 시각과 정책 기간을 사용합니다. 치환 결과는 UTC입니다.</small>
    </div>
    <div className="flex gap-2">
      <button type="button" className="btn" disabled={action.busy} onClick={e => test(e.currentTarget.form!, 'preview')}>변수 미리보기</button>
      <button type="button" className="btn primary" disabled={action.busy} onClick={e => test(e.currentTarget.form!, 'test')}>Mock 실행</button>
    </div>
    <Feedback error={action.error} notice={action.busy ? 'Ariel 검색 진행 중…' : undefined}/>
    {result && <>
      <pre>{result.query}</pre>
      <strong>{result.status} · {result.rows.length}건 · {result.elapsed_ms}ms</strong>
      <div className="flex flex-wrap gap-3">
        {columns.map(key => <label key={key} className="check">
          <input type="checkbox" checked={selected.includes(key)} onChange={e =>
            apply((e.target.checked ? [...selected, key] : selected.filter(k => k !== key)).join(', '))}/>{key}
        </label>)}
      </div>
      {columns.length > 0 && <Table columns={columns}>{result.rows.map((r, i) =>
        <tr key={i}>{columns.map(c => <td key={c}>{typeof r[c] === 'object' ? JSON.stringify(r[c]) : r[c]}</td>)}</tr>)}</Table>}
    </>}
  </details>
}

function MappingTest() {
  const action = useAction()
  return <details>
    <summary>Description 매핑 테스트</summary>
    <form className="toolbar" onSubmit={e => {
      e.preventDefault()
      const data = new FormData(e.currentTarget)
      void action.run(async () => {
        const ids = String(data.get('ids')).split(',').map(Number)
        if (ids.some(n => !Number.isSafeInteger(n) || n <= 0)) throw Error('로그소스 ID를 확인하세요.')
        const result = await request<{status: string; service: string; policy: string; reason: string}>(
          '/offenses/mapping-test', 'POST', {source_ids: ids, description: data.get('description')})
        return [result.status, result.service, result.policy, result.reason].filter(Boolean).join(' · ')
      })
    }}>
      <label>Log Source ID<input name="ids" placeholder="1, 2" required/></label>
      <label>Description<input name="description" required maxLength={4096}/></label>
      <button className="btn" disabled={action.busy}>매핑 테스트</button>
    </form>
    <Feedback error={action.error} notice={action.notice}/>
  </details>
}
