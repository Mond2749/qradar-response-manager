import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Accounts } from '../Gate'
import { useData } from '../api/useData'
import { Feedback } from '../components/Controls'
import { kst } from '../components/CaseEditor'
import type { CollectionStatus } from '../api/types'
import { AdminTools } from './AdminTools'
import { PolicyExcel } from './ExcelSettings'
import { Reviews } from './Reviews'
import { Operations } from './Operations'
import { MailSettings } from './MailSettings'
import { Diagnostics } from './Diagnostics'
import { Integration } from './Integration'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'
import { Registry } from './Registry'
import { Catalog } from './Catalog'
import { Rules } from './Rules'
import { ResponseHistory } from './Responses'
import { Detections, ManualCollection } from './Detections'
import { Employees } from './Employees'
import { Templates } from './Templates'
import { HrIntegration } from './HrIntegration'
import '../modules.css'
import type { MenuItem } from '../navigation'

export function ModulePage({ item }: { item: MenuItem }) {
  const heading=<PageTitle title={item.label}/>
  if(item.stage) return <div className="module">
    <PageTitle title="소명 통합 목록"><Link className="btn" to="/history">변경 이력</Link></PageTitle>
    <Reviews routeStage={item.stage}/>
  </div>
  switch (item.path) {
    case '/rc2-tools': return <div className="module">{heading}<AdminTools/></div>
    case '/excel-settings': return <div className="module">{heading}<PolicyExcel/></div>
    case '/status': return <div className="module">{heading}<ServiceStatus/></div>
    case '/unclassified': return <Detections key={item.path} unclassified/>
    case '/collections': return <div className="module">{heading}<ManualCollection historyOnly refresh={()=>{}}/></div>
    case '/delivery': return <div className="module">{heading}<MailSettings/></div>
    case '/mail-history': return <div className="module">{heading}<MailHistory/></div>
    case '/accounts': return <div className="module">{heading}<Accounts/></div>
    case '/operations':
    case '/schedule':
    case '/backup':
    case '/jobs':
    case '/audit': return <div className="module"><Operations key={item.path} title={item.label} path={item.path}/></div>
    case '/services':
    case '/policies':
    case '/extraction':
      return <Catalog key={item.path} title={item.label} path={item.path}/>
    case '/sources':
    case '/exceptions':
      return <Registry key={item.path} title={item.label} exceptions={item.path === '/exceptions'}/>
    case '/diagnostics': return <Diagnostics/>
    case '/integrations': return <Integration/>
    case '/rules': return <Rules/>
    case '/employees': return <Employees/>
    case '/hr-integration': return <HrIntegration/>
    case '/detections': return <Detections key={item.path}/>
    case '/history': return <ResponseHistory/>
    case '/templates/mail': return <Templates kind="mail"/>
    case '/templates/summary': return <Templates kind="summary"/>
    case '/templates/excel': return <Templates kind="excel"/>
  }
  return null
}

function ServiceStatus(){
  const [revision,refresh]=useState(0)
  const {data,error}=useData<CollectionStatus>('/collection/status',revision)
  return <section className="panel p-4">
    <Feedback error={error}/>
    <div className="toolbar">
      <strong>QRadar · {data?.mode}</strong>{data?.connection}
      <button className="btn" onClick={()=>refresh(revision+1)}>상태 갱신</button>
    </div>
    <Table columns={['서비스','상태']}>
      <tr><td>API 및 데이터베이스</td><td>{data?'응답 정상':error?'확인 실패':'조회 중'}</td></tr>
      <tr><td>마지막 수집</td><td>{data?.last_collection_at?kst(data.last_collection_at):'기록 없음'}</td></tr>
      <tr><td>최근 작업</td><td>{data?.latest_run?.status || '기록 없음'}</td></tr>
    </Table>
  </section>
}

type Sent={id:number;message_id?:string;case:number;state:string;time?:string;subject:string;recipient:string;trace?:string;local?:boolean}
function MailHistory(){
  const [page,setPage]=useState(0)
  const {data,error}=useData<Sent[]>('/mail/history?offset='+page*50)
  return <section className="panel mail-history">
    <Feedback error={error}/>
    <div className="toolbar">
      <button className="btn" disabled={!page} onClick={()=>setPage(page-1)}>이전</button>
      {page+1}페이지
      <button className="btn" disabled={!data||data.length<=50} onClick={()=>setPage(page+1)}>다음</button>
    </div>
    <Table columns={['처리 일시 (KST)','소명 건','제목','수신자','환경','결과','Message-ID','Trace ID']}>
      {data?.slice(0,50).map(r=><tr key={r.id}>
        <td>{r.time?kst(r.time):'—'}</td><td>#{r.case}</td><td>{r.subject}</td><td>{r.recipient}</td>
        <td>{r.local==null?'—':r.local?'로컬':'SMTP'}</td><td><span className={'badge '+(r.state==='수락'?'done':r.state==='실패'?'error':'waiting')}>{r.state}</span></td><td>{r.message_id||'—'}</td><td className="trace-cell">{r.trace||'—'}</td>
      </tr>)}
    </Table>

  </section>
}
