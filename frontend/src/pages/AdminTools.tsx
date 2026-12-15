import { useContext, useState } from 'react'
import { Link } from 'react-router-dom'
import { Role } from '../Gate'
import { downloadFile, request } from '../api/client'
import type { CatalogStatus, ScopeCounts, ScopePreview, SecurityPolicy } from '../api/types'
import { useAction, useData } from '../api/useData'
import { kst } from '../components/CaseEditor'
import { Feedback, Submit } from '../components/Controls'
import { Table } from '../components/Table'

const tasks = {
  aql:'AQL 직접 시험', 'policy-compare':'근거·전체 비교', 'draft-refresh':'기존 Offense 자료 갱신',
  catalog:'목록 동기화', security:'접근 관리·NTP', audit:'감사 내보내기',
}
type Query = 'aql'|'policy-compare'|'draft-refresh'

export function AdminTools(){
  const [task, choose]=useState<keyof typeof tasks>('aql')
  if(!['admin','fixture'].includes(useContext(Role))) return <p className="feedback">관리자 권한이 필요합니다.</p>
  return <section className="panel">
    <div className="toolbar">
      <strong>RC.2 · HF9</strong>
      <Link className="text-link" to="/integrations">QRadar 연결</Link>
      <Link className="text-link" to="/exceptions">분류용 로그소스 제외</Link>
      <Link className="text-link" to="/excel-settings">정책별 Excel 설정</Link>
      <Link className="text-link" to="/jobs">작업 이력</Link>
    </div>
    <div className="toolbar">{(Object.keys(tasks) as (keyof typeof tasks)[]).map(t=>
      <button key={t} className={'btn '+(t===task?'primary':'')} aria-pressed={t===task} onClick={()=>choose(t)}>{tasks[t]}</button>)}</div>
    <div className="grid gap-4 p-5">
      {task==='security'?<Security/>:task==='audit'?<Audit/>:task==='catalog'?<CatalogSync/>:<Search key={task} task={task}/>}
    </div>
  </section>
}

function Search({task}:{task:Query}){
  const [preview, show]=useState<ScopePreview>()
  const [result, display]=useState<Partial<ScopeCounts> & {status?:string;note?:string;error?:string}>()
  const [stage,setStage]=useState('logs')
  const action=useAction()
  const endpoint='/rc2/'+task
  const refresh=task==='draft-refresh'
  function clear(){show(undefined);display(undefined);action.clear()}
  return <>
    <p>{task==='aql'?'Offense에 포함된 소스만 조회합니다. 결과 값은 마스킹되며 소명 자료에는 반영되지 않습니다.':
      refresh?'먼저 메일을 저장하세요. 승인 이력이 없고 묶이지 않은 단일 대상·정책 초안의 기존 Raw를 교체합니다. 본문에 직접 적은 건수는 다시 확인하세요.':
      '동일한 Real 연결에서 저장한 Offense의 사용자·정책 전체 조회와 근거를 비교합니다. 기존 자료는 바뀌지 않습니다.'}</p>
    <form onChange={clear} onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      const read=(k:string)=>String(form.get(k)??'').trim()
      const time=(k:string)=>read(k)?read(k)+'+09:00':null
      const id=Number(read('offense_id'))
      const op=(e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')
      clear()
      void action.run(async()=>{
        if(op==='stored') display(await request('/rc2/offenses/'+id))
        else if(op==='retry'){
          if(confirm('수집 실패 건의 재처리를 요청할까요?')) display(await request('/rc2/retry','POST',{offense_id:id,confirmed:true}))
        }else{
          const sources=read('sources')
          if(sources && !/^\d+(\s*,\s*\d+)*$/.test(sources))throw Error('로그소스 ID를 쉼표로 구분하세요.')
          show(await request(endpoint+'/preview','POST',{offense_id:id,...(task!=='aql'?{}:{
            aql:read('query'),stage,user_id_field:read('field'),minutes:Number(read('minutes')),
            source_ids:sources?sources.split(',').map(Number):[],start:time('start'),end:time('end'),
          })}))
        }
        return ''
      })
    }}>
      <fieldset className="fields" disabled={action.busy}>
        <label>Offense ID<input required type="number" name="offense_id" min={1} max={2147483647}/></label>
        {task==='aql' && <>
          <label>로그소스 ID<input name="sources" placeholder="비우면 Offense 전체"/></label>
          <label>최대 조회 기간 (분)<input type="number" name="minutes" min={1} max={2880} defaultValue={60} required/></label>
          <label>검색 종류<select value={stage} onChange={e=>setStage(e.target.value)}>
            <option value="logs">Raw SELECT</option><option value="summary">Summary GROUP BY</option></select></label>
          <label>Summary 사용자 필드<input name="field" defaultValue="username" required/></label>
          <label>시작 (KST, 선택)<input type="datetime-local" name="start"/></label>
          <label>종료 (KST, 선택)<input type="datetime-local" name="end"/></label>
          <label className="span-all">AQL<textarea name="query" key={stage} rows={4} required defaultValue={stage==='logs'?
            'SELECT * FROM events WHERE INOFFENSE({{offense_id}})':
            'SELECT username, COUNT(*) AS cnt FROM events WHERE INOFFENSE({{offense_id}}) GROUP BY username'}/></label>
        </>}
        <div className="toolbar span-all">
          <button className="btn primary">{refresh?'갱신 범위 미리보기':'조회 범위 미리보기'}</button>
          {task!=='aql' && <><button className="btn" value="stored">저장된 자료 확인</button>
            <button className="btn" value="retry">수집 실패 건 재처리</button></>}
        </div>
      </fieldset>
    </form>
    <Feedback error={action.error}/>
    {action.busy && <p role="status">처리 중…</p>}
    {preview && <div className="grid gap-3">
      <strong>#{preview.offense_id} · {preview.policy} · 로그소스 {preview.source_ids.join(', ')}</strong>
      <p>{kst(preview.start)} ~ {kst(preview.end)} KST · {preview.expires_seconds}초 이내 1회 승인</p>
      <p>{preview.note} {preview.old_count!=null && '기존 '+preview.old_count+'건'}</p>
      <pre className="whitespace-pre-wrap break-all">{preview.query??preview.policy_aql}</pre>
      <button className="btn primary" disabled={action.busy} onClick={()=>{
        if(refresh && !confirm('저장된 상세 자료를 교체합니다. 갱신을 승인할까요?'))return
        show(undefined)
        void action.run(async()=>{
          display(await request(endpoint+'/confirm','POST',{preview_id:preview.preview_id,confirmed:true}))
          return ''
        })
      }}>{refresh?'자료 교체 승인':'승인 후 검색 실행'}</button>
    </div>}
    {result && <div aria-live="polite">
      <strong>{result.status} {result.error??result.note}</strong>
      {result.policy_count!=null && <p>근거 {result.offense_count}건 · 정책 전체 {result.policy_count}건</p>}
      <pre className="whitespace-pre-wrap break-all">{JSON.stringify(result,null,2)}</pre>
    </div>}
  </>
}

function Security(){
  const action=useAction()
  const {data,error}=useData<SecurityPolicy>('/rc2/security',action.revision)
  const [clock,setClock]=useState<{kst:string;status:string;output:string;expected:string;source:string;expected_match?:boolean}>()
  const limits=[
    ['min_password_length','비밀번호 최소 길이',12,64],['idle_minutes','유휴 세션 (분)',5,60],
    ['absolute_minutes','전체 세션 (분)',15,720],['login_attempts','로그인 실패 제한 (회)',3,10],
    ['lockout_minutes','잠금 시간 (분)',5,60],
  ] as const
  return <>
    <Feedback error={error||action.error} notice={action.notice}/>
    {data && <form className="fields" onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      void action.run(async()=> (await request<{note:string}>('/rc2/security','PUT',{
        ...Object.fromEntries(limits.map(([key])=>[key,Number(form.get(key))])),
        require_complexity:form.has('complex'), ntp_expected:form.get('ntp'),
      })).note)
    }}>
      <p className="span-all">저장 방식 {data.password_storage} · 보안 쿠키 {data.https_cookie?'사용':'미사용'} · 로그인 실패 횟수는 서버 재시작 시 초기화됩니다.</p>
      {limits.map(([key,label,min,max])=><label key={key}>{label}
        <input name={key} type="number" min={min} max={max} required defaultValue={data[key]}/></label>)}
      <label><input type="checkbox" name="complex" defaultChecked={data.require_complexity}/> 대소문자·숫자·특수문자 필수</label>
      <label>기대 NTP 서버<input name="ntp" defaultValue={data.ntp_expected} maxLength={253}/></label>
      <Submit busy={action.busy} label="보안 설정 저장"/>
    </form>}
    <p>OS 시간 설정은 변경하지 않습니다. 서버 보고와 동기화 원본을 직접 확인하세요.</p>
    <button className="btn" disabled={action.busy} onClick={()=>action.run(async()=>{
      setClock(await request('/rc2/clock'));return ''
    })}>NTP 상태 조회</button>
    {clock && <div><strong>{clock.status} · {clock.kst}</strong><p>기대 {clock.expected||'미설정'} · 원본 {clock.source} ·
      {clock.expected_match==null?'비교 불가':clock.expected_match?'일치':'불일치'}</p><pre className="whitespace-pre-wrap">{clock.output}</pre></div>}
  </>
}

function Audit(){
  const action=useAction()
  const today=new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'})
  return <>
    <Link className="text-link" to="/audit">감사 로그 조회</Link>
    <form className="toolbar" onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      void action.run(async()=>{
        await downloadFile('/rc2/audit-export?start='+form.get('start')+'&end='+form.get('end'),'audit.xlsx')
        return '감사 내역 다운로드 완료'
      })
    }}>
      <label>시작일 (KST)<input name="start" type="date" defaultValue={today} required/></label>
      <label>종료일 (KST)<input name="end" type="date" defaultValue={today} required/></label>
      <Submit busy={action.busy} label="감사 Excel 다운로드"/>최대 91일 · 10,000건
    </form>
    <Feedback error={action.error} notice={action.notice}/>
  </>
}

function CatalogSync(){
  const action=useAction()
  const {data,error}=useData<CatalogStatus>('/rc2/catalog-sync',action.revision)
  return <>
    <p>목록별로 모든 페이지를 검증한 뒤 신규 ID만 추가합니다. 기존 이름·매핑·예외는 유지하고 미반환 항목은 삭제하지 않습니다.</p>
    <Feedback error={error||action.error} notice={action.notice}/>
    {data && <>
      <form onSubmit={e=>{
        e.preventDefault()
        const form=new FormData(e.currentTarget)
        const sources=form.has('sources'), rules=form.has('rules')
        const run=(e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')==='run'
        void action.run(async()=>{
          if(run){
            if(!sources&&!rules) throw Error('가져올 목록을 선택하세요.')
            const results=[]
            for(const [kind,label] of [['sources','로그소스'],['rules','룰']]){
              if(!form.has(kind)) continue
              try {
                const report=await request<{added:number}>('/sync/'+kind,'POST')
                results.push(label+' 신규 '+report.added+'건')
              } catch(err){results.push(label+' 실패 · '+String(err))}
            }
            return results.join(' / ')
          }
          await request('/rc2/catalog-sync','PUT',{enabled:form.has('enabled'),minutes:Number(form.get('minutes')),sources,rules})
          return '동기화 설정 저장 완료'
        })
      }}>
        <fieldset className="toolbar" disabled={action.busy}>
          <label><input type="checkbox" name="sources" defaultChecked={data.sources}/> 로그소스</label>
          <label><input type="checkbox" name="rules" defaultChecked={data.rules}/> 룰</label>
          <button className="btn" value="run">선택 목록 지금 가져오기</button>
          <label><input type="checkbox" name="enabled" defaultChecked={data.enabled}/> 예약 동기화 활성화</label>
          <label>동기화 주기 (분)<input name="minutes" type="number" min={60} max={10080} defaultValue={data.minutes} required/></label>
          <button className="btn primary">동기화 설정 저장</button>
        </fieldset>
      </form>
      <p>예약 연결 {data.connection_ready && data.source_match?'준비 완료':'확인 필요'} · 다음 실행 {data.next_at?kst(data.next_at):'없음'}</p>
      <button className="btn" disabled={action.busy} onClick={()=>action.run(async()=>'')}>동기화 이력 새로고침</button>
      <Table columns={['시각 (KST)','목록','작업자','결과','신규','이름 차이','미반환']}>
        {data.runs.map((r,i)=><tr key={i}><td>{kst(r.at)}</td><td>{r.kind==='sources'?'로그소스':r.kind==='rules'?'룰':'예약'}</td>
          <td>{r.actor}</td><td>{r.status}</td>
          <td><details><summary>{r.added??'—'}</summary>{r.added_ids?.join(', ')}</details></td>
          <td><details><summary>{r.name_difference_count??'—'}</summary>{r.name_differences?.map(d=><p key={d.id}>#{d.id} {d.local_name} → {d.remote_name}</p>)}</details></td>
          <td><details><summary>{r.not_returned_count??'—'}</summary>{r.not_returned_ids?.join(', ')}</details></td>
        </tr>)}
      </Table>
      <small>최근 30회 · 숫자를 펼치면 항목별 최대 50개를 표시합니다.</small>
    </>}
  </>
}
