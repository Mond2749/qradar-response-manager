import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Download, RefreshCw } from 'lucide-react'
import { request } from '../api/client'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

type Status = { checks: Record<string,string>; files: string[] }
type RecordLine = { time: string; level: string; module: string; trace: string; code: string; message: string }
const stamp = (s: string) => new Date(s).toLocaleString('ko-KR',{hour12:false})

export function Diagnostics() {
  const [status,setStatus] = useState<Status>()
  const [rows,setRows] = useState<RecordLine[]>([])
  const [notice,setNotice] = useState('')
  const [filters,setFilters] = useState({file:'error',level:'',start:'',end:'',q:''})
  const [revision,refresh] = useState(0)
  const [busy,setBusy] = useState(false)
  useEffect(() => {
    const abort = new AbortController()
    const timer = window.setTimeout(async () => {
      setBusy(true)
      setNotice('')
      const params = new URLSearchParams(filters)
      for (const key of ['start','end'] as const) {
        if (filters[key]) params.set(key,new Date(filters[key]+(key==='start'?'T00:00:00':'T23:59:59.999')).toISOString())
        else params.delete(key)
      }
      try {
        const [health,logs] = await Promise.all([
          request<Status>('/diagnostics/status','GET',undefined,abort.signal),
          request<RecordLine[]>('/diagnostics/logs?'+params,'GET',undefined,abort.signal)
        ])
        setStatus(health)
        setRows(logs)
      } catch (error) {
        if (!abort.signal.aborted) {
          setStatus(undefined)
          setRows([])
          setNotice((error instanceof Error ? error.message : '조회 실패')+' · 서버가 응답하지 않으면 diagnose.bat을 실행하세요.')
        }
      } finally {
        if (!abort.signal.aborted) setBusy(false)
      }
    },200)
    return () => { window.clearTimeout(timer); abort.abort() }
  },[revision,filters])
  const text = rows.map(row => JSON.stringify(row)).join('\n')
  function download() {
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}))
    link.download = 'masked-'+filters.file+'.log'
    link.click()
    window.setTimeout(()=>URL.revokeObjectURL(link.href),1000)
  }
  const bind = (key: keyof typeof filters) => ({value:filters[key],onChange:(e: React.ChangeEvent<HTMLInputElement|HTMLSelectElement>)=>{
    setRows([])
    setFilters({...filters,[key]:e.target.value})
  }})
  return <div className="module">
    <PageTitle title="시스템 진단 및 로그">
      <button className="btn" onClick={()=>refresh(revision+1)} disabled={busy}><RefreshCw size={15}/>새로고침</button>
    </PageTitle>
    <section className="panel">
      <div className="toolbar justify-between">
        <h2>실행 상태</h2>
        <Link className="text-link" to="/integrations">API 연동 설정에서 수동 점검</Link>
      </div>
      <dl className="grid grid-cols-2 lg:grid-cols-5 gap-4 p-5">
        {Object.entries(status?.checks??{}).map(([name,value])=>
          <div key={name}><dt className="text-xs mb-2 text-[var(--muted)]">{name}</dt>
            <dd className={/실패|불일치|오류/.test(value)?'text-[var(--red)]':'font-semibold'}>
              {name==='최근 오류' && value!=='없음'?stamp(value):value}
            </dd></div>)}
      </dl>
      <p className="px-5 pb-4 text-xs text-[var(--muted)]">TCP와 인증서는 마지막 수동 점검 결과입니다. API와 검색 결과는 현재 설정 기준입니다. 새로고침은 QRadar에 접속하지 않습니다.</p>
    </section>
    {notice && <p role="status" className="feedback">{notice}</p>}
    <section className="panel">
      <div className="toolbar">
        {Object.entries({error:'오류 로그',qradar_api:'QRadar API',aql:'AQL 실행',collection:'수집',workflow:'소명 처리'}).map(([file,label])=>
          <button key={file} className={'btn '+(filters.file===file?'primary':'')} aria-pressed={filters.file===file}
            onClick={()=>{setRows([]);setFilters({...filters,file});refresh(n=>n+1)}}>{label}</button>)}
      </div>
      <div className="toolbar">
        <select aria-label="로그 파일" {...bind('file')}>{(status?.files??['error']).map(f=><option key={f} value={f}>{f}.log</option>)}</select>
        <select aria-label="로그 레벨" {...bind('level')}><option value="">전체 레벨</option>{['ERROR','WARN','INFO','DEBUG'].map(x=><option key={x}>{x}</option>)}</select>
        <input aria-label="시작일" type="date" {...bind('start')}/> ~ <input aria-label="종료일" type="date" {...bind('end')}/>
        <input aria-label="오류 검색" placeholder="코드, 메시지, 추적 ID 검색" maxLength={100} {...bind('q')}/>
      </div>
      <div className="toolbar">
        <span className="mr-auto">{busy?'조회 중…':`최근 ${rows.length}건 · 최대 300건`}</span>
        <button disabled={!rows.length} className="btn" onClick={async()=>{
          try { await navigator.clipboard.writeText(text); setNotice('조회한 로그를 복사했습니다.') }
          catch { setNotice('클립보드 권한을 확인하거나 다운로드를 사용하세요.') }
        }}><Copy size={15}/>마스킹 로그 복사</button>
        <button disabled={!rows.length} className="btn" onClick={download}><Download size={15}/>다운로드</button>
      </div>
      <Table columns={['발생 시간','레벨','모듈','코드','메시지 및 상세','요청 추적 ID']}>
        {rows.map(({time,level,module,code,message,trace,...detail},index)=>
          <tr key={index}><td>{stamp(time)}</td><td><span className={level==='ERROR'?'badge error':'badge'}>{level}</span></td>
          <td>{module}</td><td><code>{code}</code></td>
          <td><details><summary className="cursor-pointer">{message}</summary>
            <pre className="text-xs whitespace-pre-wrap">{JSON.stringify(detail,null,2)}</pre></details></td>
          <td><code className="text-xs">{trace}</code></td></tr>)}
      </Table>
    </section>
  </div>
}
