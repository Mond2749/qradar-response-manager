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

export function Employees() {
  const [term, search] = useState('')
  const [open, setOpen] = useState(false)
  const action = useAction()
  const { data, error } = useData<Employee[]>('/employees', action.revision)
  return <div className="module">
    <PageTitle title="임직원 명단">
      <button className="btn primary" onClick={() => setOpen(true)}><Upload size={16}/>Excel 업로드</button>
    </PageTitle>
    <Feedback error={error} notice={action.notice}/>
    <section className="panel">
      <div className="toolbar"><input type="search" placeholder="ID, 이름, 이메일 검색" value={term} onChange={e => search(e.target.value)}/></div>
      <Table columns={['사용자 ID', '이름', '이메일', '검증 결과']}>
        {data?.filter(r => [r.user_id, r.user_name, r.email].join(' ').toLowerCase().includes(term.toLowerCase())).map((r, i) => <tr key={i}><td>{r.user_id}</td><td>{r.user_name}</td><td>{r.email || '—'}</td>
          <td><Status value={r.status} /></td></tr>)}
      </Table>
    </section>
    {open && <Dialog title="가상 임직원 명단 업로드" close={() => setOpen(false)}>
      <UploadForm done={message => { setOpen(false); void action.run(async () => message) }} />
    </Dialog>}
  </div>
}
