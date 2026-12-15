import { useRef, useState, type FormEvent } from 'react'
import { Copy, Eye, History, Plus } from 'lucide-react'
import { downloadFile, request } from '../api/client'
import type {
  DocumentTemplate, TemplateColumn, MaterialsPreview, Policy, Service, TemplateKind, TemplateRevision,
} from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

const labels: Record<TemplateKind, string> = {mail:'메일', summary:'요약', excel:'Excel'}
const variableNames = [
  'case_id', 'offense_id', 'detected_at', 'user_id', 'user_name', 'email', 'policy',
  'service', 'department', 'deadline', 'explanation', 'progress', 'count', 'summary', 'response_text', 'review_comment',
]
const excelDefaults = JSON.stringify([
  {label:'Offense ID', variable:'offense_id'},
  {label:'대상자', variable:'user_name'},
], null, 2)

function TemplateEditor({kind, current, services, policies, close, saved}: {
  kind: TemplateKind
  current?: DocumentTemplate
  services: Service[]
  policies: Policy[]
  close: () => void
  saved: () => void
}) {
  const [name, setName] = useState(current?.name ?? '')
  const [subject, setSubject] = useState(current?.subject_template ?? '')
  const [body, setBody] = useState(current?.body_template ?? '')
  const [columns, setColumns] = useState(JSON.stringify(current?.columns ?? JSON.parse(excelDefaults), null, 2))
  const [scope, setScope] = useState(current?.policy_id ? 'policy' : current?.service_id ? 'service' : 'global')
  const [serviceId, setServiceId] = useState(current?.service_id ? String(current.service_id) : '')
  const [policyId, setPolicyId] = useState(current?.policy_id ? String(current.policy_id) : '')
  const [sample, showSample] = useState<{html:string; subject:string; headers:string[]}>()
  const [options, settings] = useState({heading:'정보보안 이상행위 소명 요청',intro:'안녕하세요. 아래 탐지 내역을 확인하고 회신 부탁드립니다.',signature:'정보보호팀',filename:'상세_탐지내역.xlsx',sheet:'상세 내역',header:true,filter:true,...current?.options})
  const fields = useData<string[]>('/templates/raw-fields/available?' +
    (serviceId ? '&service_id=' + serviceId : '') + (policyId ? '&policy_id=' + policyId : ''))
  const [active, setActive] = useState(current?.active ?? true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const endpoint = `/templates/${kind}` + (current?.id ? `/${current.id}` : '')

  function insert(value: string) {
    const field = bodyRef.current
    const start = field?.selectionStart ?? body.length
    const end = field?.selectionEnd ?? body.length
    const next = body.slice(0, start) + `{{${value}}}` + body.slice(end)
    setBody(next)
    requestAnimationFrame(() => {
      field?.focus()
      field?.setSelectionRange(start + value.length + 4, start + value.length + 4)
    })
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    let excelColumns: unknown[] = []
    if (kind === 'excel') {
      try {
        excelColumns = JSON.parse(columns)
        if (!Array.isArray(excelColumns)) throw new Error()
      } catch {
        setError('Excel 열 설정은 JSON 배열로 입력하세요.')
        return
      }
    }
    const payload = {
      name, service_id:scope === 'global' ? null : Number(serviceId) || null,
      policy_id:scope === 'policy' ? Number(policyId) || null : null,
      subject_template:kind === 'mail' ? subject : '',
      body_template:kind === 'excel' ? '' : body,
      columns:kind === 'excel' ? excelColumns : [],
      options:kind !== 'summary' ? options : null,
      active,
    }
    try {
      setBusy(true)
      if ((event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'sample') {
        showSample(await request('/templates/sample/' + kind + '/preview', 'POST', payload))
        return
      }
      await request(endpoint, current?.id ? 'PUT' : 'POST', payload)
      saved()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '템플릿을 저장하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }

  const dynamicFields = [...new Set([...(policies.find(row => row.id === Number(policyId))?.fields ?? []), ...(fields.data ?? [])])]
  return <Dialog title={`${current?.id ? '템플릿 수정' : '템플릿 추가'} · ${labels[kind]}`} close={close}>
    <form className="fields template-editor" onSubmit={save} onChange={() => showSample(undefined)}>
      <label>템플릿 이름<input required maxLength={150} value={name} onChange={e => setName(e.target.value)}/></label>
      <label>적용 범위<select value={scope} onChange={e => {
        setScope(e.target.value)
        if (e.target.value !== 'policy') setPolicyId('')
        if (e.target.value === 'global') setServiceId('')
      }}>
        <option value="global">공통 기본값</option><option value="service">시스템별</option><option value="policy">정책별</option>
      </select></label>
      {scope !== 'global' && <label>시스템<select required value={serviceId} onChange={e => {
        setServiceId(e.target.value)
        setPolicyId('')
      }}>
        <option value="">시스템 선택</option>
        {services.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
      </select></label>}
      {scope === 'policy' && <label>정책<select required value={policyId} onChange={e => setPolicyId(e.target.value)}>
        <option value="">정책 선택</option>
        {policies.filter(row => String(row.service_id) === serviceId)
          .map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
      </select></label>}
      {kind === 'mail' && <label className="span-all">메일 제목<input required maxLength={2000}
        value={subject} onChange={e => setSubject(e.target.value)}/></label>}
      {kind === 'mail' && <>
        <label>보고서 제목<input value={options.heading} onChange={e => settings({...options,heading:e.target.value})}/></label>
        <label>서명<input value={options.signature} onChange={e => settings({...options,signature:e.target.value})}/></label>
        <label className="span-all">안내문<textarea value={options.intro} onChange={e => settings({...options,intro:e.target.value})}/></label>
      </>}
      {kind !== 'excel' && <label className="span-all">{kind === 'mail' ? '메일 본문 HTML' : '요약 본문'}
        <textarea ref={bodyRef} required rows={8} maxLength={50000} value={body}
          onChange={e => setBody(e.target.value)}/></label>}
      {kind === 'excel' && <>
        <label>파일명<input required value={options.filename} onChange={e => settings({...options,filename:e.target.value})}/></label>
        <label>시트명<input required maxLength={31} value={options.sheet} onChange={e => settings({...options,sheet:e.target.value})}/></label>
        <label className="check"><input type="checkbox" checked={options.header} onChange={e => settings({...options,header:e.target.checked})}/>헤더 표시</label>
        <label className="check"><input type="checkbox" checked={options.filter} disabled={!options.header} onChange={e => settings({...options,filter:e.target.checked})}/>자동 필터</label>
        <Columns value={columns} setValue={setColumns} fields={dynamicFields}/>
        <details className="span-all"><summary>고급 설정</summary><label>Excel 열 설정 · JSON 배열
        <textarea required rows={9} value={columns} onChange={e => setColumns(e.target.value)}/>
      </label></details></>}
      {kind !== 'excel' && <div className="span-all template-variables">
        <strong>사용 변수 삽입</strong>
        <div className="flex flex-wrap gap-2">
          {[...variableNames.filter(value => kind === 'mail' || value !== 'summary'),
            ...dynamicFields.map(field => `log.${field}`)].map(value =>
            <button type="button" className="btn" key={value} onClick={() => insert(value)}>{`{{${value}}}`}</button>
          )}
        </div>
        {kind === 'mail' && <small>허용 서식 태그만 지원합니다. 링크, 스크립트, 이미지 등 외부 연결은 허용하지 않습니다.</small>}
      </div>}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)}/> 활성 템플릿
      </label>
      <Feedback error={error}/>
      <Submit busy={busy} label="저장"/>
      <button className="btn" type="submit" disabled={busy} value="sample">예시 미리보기</button>
      {sample && <div className="span-all"><strong>{sample.subject}</strong>
        {kind === 'excel' ? <Table columns={sample.headers}><tr>{sample.headers.map(h => <td key={h}>예시</td>)}</tr></Table>
          : <iframe sandbox="" title="양식 예시" style={{width:'100%',height:480,background:'white'}} srcDoc={sample.html}/>}</div>}
    </form>
  </Dialog>
}

function scopeLabel(template: DocumentTemplate, services: Service[], policies: Policy[]) {
  if (template.policy_id) {
    const policy = policies.find(row => row.id === template.policy_id)
    const service = services.find(row => row.id === template.service_id)
    return `${service?.name ?? template.service_id} · ${policy?.name ?? template.policy_id}`
  }
  if (template.service_id) return services.find(row => row.id === template.service_id)?.name ?? String(template.service_id)
  return '공통 기본값'
}

export function Templates({kind}: {kind: TemplateKind}) {
  const action = useAction()
  const base = useData<DocumentTemplate & {preview:string;headers:string[];rows:string[][]}>('/templates/defaults/'+kind)
  const list = useData<DocumentTemplate[]>(`/templates/${kind}`, action.revision)
  const services = useData<Service[]>('/services')
  const policies = useData<Policy[]>('/policies')
  const [editing, edit] = useState<DocumentTemplate | 'new' | null>(null)
  const [versions, setVersions] = useState<Record<number, TemplateRevision[]>>({})
  const [versionError, setVersionError] = useState('')
  const title = `${labels[kind]} 템플릿`

  async function showVersions(row: DocumentTemplate) {
    setVersionError('')
    try {
      const data = await request<TemplateRevision[]>(`/templates/${kind}/${row.id}/versions`)
      setVersions(previous => ({...previous, [row.id]:data}))
    } catch (reason) {
      setVersionError(reason instanceof Error ? reason.message : '버전을 불러오지 못했습니다.')
    }
  }

  return <div className="module">
    <PageTitle title={title}>
      {kind==='mail' && <a className="btn" href="/templates/summary">요약 템플릿</a>}
      <button className="btn primary" onClick={() => edit('new')}><Plus size={16}/>템플릿 추가</button>
    </PageTitle>
    <Feedback error={base.error || list.error || services.error || policies.error || versionError}
      notice={action.notice}/>
    {base.data && <section className="panel builtin-template">
      <div className="toolbar">
        <h2>{base.data.name}</h2><span className="badge done">내장 v{base.data.version}</span>
        <button className="btn ml-auto" onClick={()=>edit({...base.data!,name:base.data!.name+' 복사본',active:false})}>기본 양식으로 만들기</button>
      </div>
      <div className="grid gap-3 p-4">
        <p>정책별, 시스템별, 공통 활성 양식이 없으면 자동으로 적용합니다. 복사본은 비활성 상태로 시작합니다.</p>
        {kind==='mail' ? <details><summary>기본 메일 미리보기 · {base.data.subject_template}</summary>
          <iframe title="내장 보고서 예시" sandbox="" srcDoc={base.data.preview} style={{width:'100%',height:550,background:'white'}}/></details>
          : kind==='excel' ? <details><summary>기본 Excel 미리보기 · {base.data.options?.filename}</summary>
            <p>대상자별 Raw 결과의 전체 필드를 한 시트에 자동 출력합니다. 아래는 예시입니다. 복사할 때는 공통 열에 원하는 Raw 열을 추가하세요.</p>
            <Table columns={base.data.headers}>{base.data.rows.map((r,i)=><tr key={i}>
              {r.map((value,j)=><td key={j}>{value}</td>)}</tr>)}</Table>
            <button className="btn" disabled={action.busy} onClick={()=>action.run(async()=>{
              await downloadFile('/templates/defaults/excel/sample','기본_상세_예시.xlsx')
              return '가상 데이터로 생성한 Excel 예시를 다운로드했습니다.'
            })}>Excel 예시 다운로드</button>
          </details> : <p>기본 요약 · {base.data.body_template}</p>}
      </div>
    </section>}
    <section className="panel">
      <div className="panel-title"><h2>{title} {list.data?.length ?? 0}개</h2>
        <span className="unit">활성 매핑은 정책별 → 시스템별 → 공통 기본값 순서로 적용됩니다. 발송 승인은 소명 검토에서 진행합니다.</span>
      </div>
      <Table columns={['이름 / 버전','적용 범위','수정 일시','상태','관리']}>
        {list.data?.map(row => <tr key={row.id}>
          <td>{row.name}<small>v{row.version}</small></td>
          <td>{scopeLabel(row, services.data ?? [], policies.data ?? [])}</td>
          <td className="timestamp">{row.updated_at}</td>
          <td><Status value={row.active ? '활성' : '비활성'}/></td>
          <td><div className="flex flex-wrap gap-2">
            <button className="btn" onClick={() => edit(row)}>수정</button>
            <button className="btn" onClick={() => void action.run(async () => {
              await request(`/templates/${kind}/${row.id}/duplicate`, 'POST')
              return '비활성 복사본을 만들었습니다.'
            })}><Copy size={14}/>복제</button>
            <button className="btn" onClick={() => void showVersions(row)}><History size={14}/>버전</button>
            {row.active && <button className="btn danger" onClick={() => void action.run(async () => {
              await request(`/templates/${kind}/${row.id}/deactivate`, 'POST')
              return '템플릿을 비활성화했습니다.'
            })}>비활성화</button>}
          </div>
            {versions[row.id] && <details className="template-versions" open>
              <summary>버전 이력 {versions[row.id].length}개</summary>
              {versions[row.id].map(version => <details key={version.version}>
                <summary>v{version.version} · {version.created_at}</summary>
                <pre>{JSON.stringify(version.snapshot, null, 2)}</pre>
              </details>)}
            </details>}
          </td>
        </tr>)}
      </Table>
    </section>
    {editing && <TemplateEditor kind={kind} current={editing === 'new' ? undefined : editing}
      services={services.data ?? []} policies={policies.data ?? []}
      close={() => {
        edit(null)
        action.clear()
      }}
      saved={() => {
        edit(null)
        void action.run(async () => '템플릿을 저장했습니다.')
      }}/>}
  </div>
}

export function SubjectMaterials({subjectId}: {subjectId: number}) {
  const [preview, setPreview] = useState<MaterialsPreview>()
  const action = useAction()
  return <section className="subject-materials">
    <div className="flex items-center gap-2">
      <h3>소명자료 미리보기</h3>
      <button className="btn" onClick={() => void action.run(async () => {
        const result = await request<MaterialsPreview>(`/templates/subjects/${subjectId}/preview`)
        setPreview(result)
        return '대상자 전용 미리보기를 생성했습니다.'
      })}><Eye size={14}/>미리보기</button>
      <button className="btn" onClick={() => void action.run(async () => {
        await downloadFile(`/templates/subjects/${subjectId}/excel`, preview?.excel.filename?.replace(/(\.xlsx)?$/i, '.xlsx') || `소명자료-${subjectId}.xlsx`)
        return 'Excel 파일을 다운로드했습니다.'
      })}>Excel 다운로드</button>
    </div>
    <Feedback error={action.error} notice={action.notice}/>
    {preview && <>
      <p>수신 대상: {preview.recipient} · 고유 식별자: {preview.email.subject}</p>
      <iframe title="안전한 메일 본문 미리보기" sandbox="" srcDoc={preview.email.body_html}/>
      <details><summary>요약</summary><pre>{preview.summary.text}</pre></details>
      <details><summary>Excel 미리보기 · {preview.excel.row_count}행{preview.excel.truncated ? ' 중 첫 200행' : ''}</summary>
        <div className="table-scroll"><table><thead><tr>{preview.excel.headers.map((value, index) =>
          <th key={index}>{value}</th>)}</tr></thead><tbody>
          {preview.excel.rows.map((row, index) => <tr key={index}>{row.map((value, cell) =>
            <td key={cell}>{String(value ?? '')}</td>)}</tr>)}
        </tbody></table></div>
      </details>
    </>}
  </section>
}

export function Columns({value,setValue,fields}:{value:string;setValue:(v:string)=>void;fields:string[]}) {
  const [field, type] = useState('')
  let rows: TemplateColumn[]
  try {
    rows = JSON.parse(value)
    if (!Array.isArray(rows) || rows.some(r => !r || typeof r.variable !== 'string' || typeof r.label !== 'string')) throw Error()
  } catch { return <p>열 설정 JSON을 확인하세요.</p> }
  const save = (next: TemplateColumn[]) => setValue(JSON.stringify(next,null,2))
  function add(key:string) {
    if (key) save([...rows,{label:key,variable:'log.'+key,format:key==='devicetime'?'kst':'auto'}])
  }
  return <div className="span-all">
    <h3>Raw 출력 필드</h3>
    <label>기본 변수 추가<select value="" onChange={e=>{
      const key=e.target.value
      if(key)save([...rows,{label:key,variable:key}])
    }}><option value="">선택</option>{variableNames.map(key=><option key={key}>{key}</option>)}</select></label>
    <div className="flex flex-wrap gap-2">{fields.map(key => <button type="button" className="btn" key={key}
      disabled={rows.some(r=>r.variable==='log.'+key)} onClick={()=>add(key)}>+ {key}</button>)}</div>
    <div className="toolbar"><input placeholder="Raw 필드명" value={field} onChange={e=>type(e.target.value)}/>
      <button type="button" className="btn" onClick={()=>{add(field.trim());type('')}}>수동 등록</button></div>
    {rows.map((col,i) => {
      const update = (changes:Partial<TemplateColumn>) => save(rows.map((r,j)=>i===j?{...r,...changes}:r))
      return <div key={i} className="toolbar">
        <span>{col.variable}</span>
        <label>표시명<input required value={col.label} onChange={e=>update({label:e.target.value})}/></label>
        <label>너비<input type="number" min={5} max={100} value={col.width ?? 20} onChange={e=>update({width:Number(e.target.value)})}/></label>
        <select aria-label="열 형식" value={col.format ?? 'auto'} onChange={e=>update({format:e.target.value})}>
          <option value="auto">자동</option><option value="text">문자</option><option value="number">숫자</option><option value="kst">KST</option>
        </select>
        <button type="button" className="btn" disabled={!i} onClick={()=>{const next=[...rows];next.splice(i,1);next.splice(i-1,0,col);save(next)}}>위로</button>
        <button type="button" className="btn" onClick={()=>save(rows.filter((_,j)=>j!==i))}>제거</button>
      </div>
    })}
  </div>
}
