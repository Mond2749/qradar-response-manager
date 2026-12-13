import { useRef, useState, type FormEvent } from 'react'
import { Copy, Eye, History, Plus } from 'lucide-react'
import { downloadFile, request } from '../api/client'
import type {
  DocumentTemplate, MaterialsPreview, Policy, Service, TemplateKind, TemplateRevision,
} from '../api/types'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

const labels: Record<TemplateKind, string> = {mail:'메일', summary:'요약', excel:'Excel'}
const variableNames = [
  'case_id', 'offense_id', 'detected_at', 'user_id', 'user_name', 'email', 'policy',
  'service', 'explanation', 'progress', 'count', 'summary', 'response_text', 'review_comment',
]
const excelDefaults = JSON.stringify([
  {label:'Offense ID', variable:'offense_id'},
  {label:'대상자', variable:'user_name'},
  {label:'이벤트 표식', variable:'log.marker'},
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
  const [active, setActive] = useState(current?.active ?? true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const endpoint = `/templates/${kind}` + (current ? `/${current.id}` : '')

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
      active,
    }
    try {
      setBusy(true)
      await request(endpoint, current ? 'PUT' : 'POST', payload)
      saved()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '템플릿을 저장하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }

  const dynamicFields = policies.find(row => row.id === Number(policyId))?.fields ?? []
  return <Dialog title={`${current ? '템플릿 수정' : '템플릿 추가'} · ${labels[kind]}`} close={close}>
    <form className="fields template-editor" onSubmit={save}>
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
      {kind !== 'excel' && <label className="span-all">{kind === 'mail' ? '메일 본문 HTML' : '요약 본문'}
        <textarea ref={bodyRef} required rows={8} maxLength={50000} value={body}
          onChange={e => setBody(e.target.value)}/></label>}
      {kind === 'excel' && <label className="span-all">Excel 열 설정 · JSON 배열
        <textarea required rows={9} value={columns} onChange={e => setColumns(e.target.value)}/>
      </label>}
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
      <button className="btn primary" onClick={() => edit('new')}><Plus size={16}/>템플릿 추가</button>
    </PageTitle>
    <Feedback error={list.error || services.error || policies.error || versionError}
      notice={action.notice}/>
    <section className="panel">
      <div className="panel-title"><h2>{title} {list.data?.length ?? 0}개</h2>
        <span className="unit">활성 매핑은 정책별 → 시스템별 → 공통 기본값 순서로 적용됩니다. 발송은 지원하지 않습니다.</span>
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
        await downloadFile(`/templates/subjects/${subjectId}/excel`, `소명자료-${subjectId}.xlsx`)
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
