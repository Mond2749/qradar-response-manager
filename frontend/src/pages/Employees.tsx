import { useState } from 'react'
import { Upload } from 'lucide-react'
import type { Employee } from '../api/types'
import { request } from '../api/client'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Status, Submit } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

interface Preview {
  sheets: string[]
  sheet: string
  columns: string[]
  sample: string[][]
  count: number
}

function UploadForm({ done }: { done: (message: string) => void }) {
  const [file, setFile] = useState<File>()
  const [preview, setPreview] = useState<Preview>()
  const action = useAction()
  function inspect(upload?: File, sheet = '') {
    setFile(upload)
    setPreview(undefined)
    if (!upload) return
    void action.run(async () => {
      const form = new FormData()
      form.set('file', upload)
      form.set('sheet', sheet)
      setPreview(await request<Preview>('/employees/preview', 'POST', form))
      return ''
    })
  }
  return <form onSubmit={e => {
    e.preventDefault()
    if (!file || !preview) return
    const form = new FormData(e.currentTarget)
    form.set('file', file)
    void action.run(async () => {
      const result = await request<{ count: number; issues: number }>('/employees/import', 'POST', form)
      done(`${result.count}행 적용 · 확인 필요 ${result.issues}행 · 소명 대상자 매핑을 갱신했습니다.`)
      return ''
    })
  }}>
    <p>합성한 가상 명단만 선택하세요. 적용하면 새 명단을 기준으로 모든 소명 대상자를 다시 매핑합니다.</p>
    <input aria-label="가상 명단" type="file" accept=".xlsx" disabled={action.busy} onChange={e => inspect(e.target.files?.[0])}/>
    {preview && <>
      <label>시트 · {preview.count}행<select name="sheet" value={preview.sheet} onChange={e => inspect(file, e.target.value)}>
        {preview.sheets.map(s => <option key={s}>{s}</option>)}
      </select></label>
      <Table columns={preview.columns}>
        {preview.sample.map((row, i) => <tr key={i}>{preview.columns.map((c, j) => <td key={c}>{row[j]}</td>)}</tr>)}
      </Table>
      <div className="fields" key={preview.sheet}>
        {['user_id', 'user_name', 'email'].map(key => <label key={key}>{key}
          <select required name={key} defaultValue={preview.columns.includes(key) ? key : ''}>
            <option value="">열 선택</option>{preview.columns.map(c => <option key={c}>{c}</option>)}
          </select></label>)}
      </div>
      <Submit busy={action.busy} label="명단 적용"/>
    </>}
    <Feedback error={action.error} />
  </form>
}

type Person = Employee & { id: number; department: string; position: string }

export function Employees() {
  const [person, edit] = useState<Partial<Person>>()
  const [term, search] = useState('')
  const [open, setOpen] = useState(false)
  const action = useAction()
  const { data, error } = useData<Person[]>('/employees', action.revision)
  return <div className="module">
    <PageTitle title="사용자 정보">
      <button className="btn" onClick={() => edit({})}>수동 등록</button>
      <button className="btn primary" onClick={() => setOpen(true)}><Upload size={16}/>Excel 업로드</button>
    </PageTitle>
    <Feedback error={error} notice={action.notice}/>
    <section className="panel">
      <div className="toolbar"><input type="search" placeholder="ID, 이름, 이메일 검색" value={term} onChange={e => search(e.target.value)}/></div>
      <Table columns={['사번 / 사용자 ID', '이름', '부서', '직급', '이메일', '검증 결과', '관리']}>
        {data?.filter(r => [r.user_id, r.user_name, r.department, r.position, r.email].join(' ').toLowerCase().includes(term.toLowerCase())).map((r, i) => <tr key={i}><td>{r.user_id}</td><td>{r.user_name}</td><td>{r.department}</td><td>{r.position}</td><td>{r.email || '—'}</td>
          <td><Status value={r.status} /></td><td><button className="btn" onClick={() => edit(r)}>수정</button></td></tr>)}
      </Table>
    </section>
    {person && <Dialog title="사용자 정보" close={() => edit(undefined)}>
      <form onSubmit={e => {
        e.preventDefault()
        const value = Object.fromEntries(new FormData(e.currentTarget))
        void action.run(async () => {
          await request(person.id ? '/employees/' + person.id : '/employees', person.id ? 'PUT' : 'POST', value)
          edit(undefined)
          return '명단과 대상자 매핑을 갱신했습니다.'
        })
      }}>
        <p>정책의 AQL 사용자 ID 필드는 사번과, 이름 필드는 이름과 대조합니다.</p>
        <div className="fields">{Object.entries({user_id:'사번', user_name:'이름', department:'부서', position:'직급', email:'이메일'}).map(([key,label]) =>
          <label key={key}>{label}<input name={key} type={key === 'email' ? 'email' : 'text'} required={key.startsWith('user_')}
            defaultValue={person[key as keyof Person] ?? ''}/></label>)}</div>
        <Feedback error={action.error}/><Submit busy={action.busy}/>
      </form>
    </Dialog>}
    {open && <Dialog title="가상 임직원 명단 업로드" close={() => setOpen(false)}>
      <UploadForm done={message => { setOpen(false); void action.run(async () => message) }} />
    </Dialog>}
  </div>
}
