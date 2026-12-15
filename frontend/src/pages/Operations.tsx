import {useState,useEffect} from 'react'
import {request, downloadFile} from '../api/client'
import {useData,useAction} from '../api/useData'
import {Feedback,Submit} from '../components/Controls'
import {kst} from '../components/CaseEditor'
import {Table} from '../components/Table'
import {usePolicyOptions} from '../components/PolicyOptions'
import {PageTitle} from '../components/Layout'

type AuditRow={time:string;client_ip?:string;trace_id?:string;actor:string;method:string;route:string;target?:Record<string,string>;status:number}
type Job={offense_id:number;status:string;reason:string;trace_id:string;stages:Record<string,string>}
type State={metrics:string;schedule:{enabled:boolean; minutes:number; window:number; retries:number; overlap:number; jdbc_minutes:number;policies:number[];result?:string;next?:string;last?:string;counts?:object;jdbc_result?:string}
  disk:number;qr:string;smtp:boolean;jdbc:boolean;db:string;backups:{file:string;size:number}[];audit:AuditRow[];jobs:Job[];errors:{time:string;module:string;message:string;trace:string}[];versions:{policy:string;count:number}[]}
type Preview={status:string;reason:string;previews:{user:string;policy:string;html:string;summary:object[];raw:object[];excel:object}[]}

const countNames: Record<string,string> = {
  success:'완료',failed:'실패',duplicate:'중복',excluded:'제외',unclassified:'미분류',pending:'대기',
}

function PolicyVersions({versions}:{versions:State['versions']}) {
  const {options}=usePolicyOptions()
  const names=new Map(options.map(p=>['policy:'+p.id,p.label]))
  return <Table columns={['시스템 / 탐지 정책','보존 버전 수']}>
    {versions.map(v=><tr key={v.policy}>
      <td>{names.get(v.policy)??v.policy.replace('policy:', '정책 #')}</td><td>{v.count}개</td>
    </tr>)}
  </Table>
}

function PolicyScope({initial}:{initial:number[]}) {
  const [all,setAll]=useState(!initial.length)
  const [selected,setSelected]=useState(initial)
  const {options,loading,error}=usePolicyOptions()
  const unknown=initial.filter(id=>!options.some(p=>p.id===id))
  return <div>
    <label>수집 대상 정책
      <select name="scope" value={all?'all':'some'} onChange={e=>setAll(e.target.value==='all')}>
        <option value="all">전체 정책</option>
        <option value="some">선택한 정책만</option>
      </select>
    </label>
    {!all && <div className="policy-checks">
      <Feedback error={error}/>
      {loading && !error && <p>정책을 불러오는 중입니다.</p>}
      {!loading && !options.length && <p>등록된 정책이 없습니다.</p>}
      {[...options,...unknown.map(id=>({id,label:'정책 #'+id}))].map(({id,label})=>
        <label key={id}><input type="checkbox" name="policy" value={id} checked={selected.includes(id)}
          onChange={e=>setSelected(e.target.checked?[...selected,id]:selected.filter(k=>k!==id))}/>{label}</label>)}
    </div>}
  </div>
}

const retentionLabels: Record<string,string> = {
  offense:'Offense', raw:'Raw 상세', summary:'Summary 요약', history:'소명 이력', attachments:'첨부파일', audit:'감사 로그',
}

export function Operations({path,title}:{path:string;title:string}){
  const status=path==='/operations'
  const schedule=path==='/schedule'
  const jobs=path==='/jobs'
  const a=useAction()
  const [tick,refresh]=useState(0)
  const [ids,pick]=useState<number[]>([])
  const [simulation,show]=useState<Preview>()
  const [waiting,wait]=useState(false)
  const {data,error}=useData<State>('/ops',tick+a.revision)
  const s=data?.schedule
  const running=waiting || s?.result==='진행 중'
  const [editing,edit]=useState(false)
  const [scopeError,setScopeError]=useState('')
  useEffect(()=>{
    if(!running || editing)return
    const t=setTimeout(()=>{refresh(i=>i+1);wait(false)},2000)
    return ()=>clearTimeout(t)
  },[editing,running,tick])
  function run(keys:number[]){
    void a.run(async()=>{
      await request('/ops/run','POST',keys)
      pick([]);wait(true)
      return '수집 작업을 요청했습니다.'
    })
  }
  if(path==='/audit') return <>
    <PageTitle title={title}><button className="btn" onClick={()=>refresh(tick+1)}>새로고침</button></PageTitle>
    <Feedback error={error}/>
    <section className="panel p-4">
      <h2>최근 변경·상세 조회·권한 거부 · 최대 50건</h2>
      <Table columns={['시각 (KST)','작업자','접속 IP','Trace ID','요청','경로','대상','HTTP 결과']}>
        {data?.audit.map((row,index)=><tr key={index}>
          <td>{kst(row.time)}</td><td>{row.actor}</td><td>{row.client_ip||'—'}</td><td>{row.trace_id||'—'}</td><td>{row.method}</td><td>{row.route}</td>
          <td>{Object.entries(row.target??{}).map(([key,value])=>key+' '+value).join(', ')||'—'}</td>
          <td>{row.status}</td>
        </tr>)}
      </Table>

    </section>
  </>
  return <>
    <PageTitle title={title}/>
    <Feedback error={error||a.error} notice={a.notice}/>
    {!s && !error && <p role="status">작업 정보를 불러오는 중입니다.</p>}
    {s && data && <section className="panel operations-panel">
      {status && <>
      <h2>수집 및 연결 상태</h2>
      <dl className="operation-values">
        <div><dt>QRadar 모드</dt><dd>{data.qr==='real'?'Real':'Mock'}</dd></div>
        <div><dt>데이터베이스</dt><dd>{data.db}</dd></div>
        <div><dt>SMTP 발송</dt><dd>{data.smtp?'활성':'꺼짐'}</dd></div>
        <div><dt>JDBC 설정</dt><dd>{data.jdbc?'등록됨':'미등록'}</dd></div>
      </dl>
      <p>{data.metrics} · 디스크 여유 공간 {data.disk.toLocaleString('ko-KR')} MB</p>
      <div className="toolbar">
        <a className="btn" href="/diagnostics">진단 화면 열기</a>
        <a className="btn" href="/jobs">작업 내역 확인</a>
        <a className="btn" href="/schedule">예약 설정</a>
      </div></>}
      {schedule && <form onChange={()=>{edit(true);setScopeError('')}} onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        const policies=f.getAll('policy').map(Number)
        if(f.get('scope')==='some' && !policies.length) {
          setScopeError('대상 정책을 한 개 이상 선택하세요.')
          return
        }
        void a.run(async()=>{
          const scope=f.get('scope')
          f.delete('scope')
          f.delete('policy')
          const fields=Object.fromEntries(f)
          await request('/ops/schedule','PUT',{...fields,enabled:f.has('enabled'),policies:scope==='some'?policies:[]})
          edit(false)
          return '예약 설정을 저장했습니다.'
        })
      }}>
        <div className="toolbar">
          <h2>Offense 수집 일정</h2>
          <span className={'badge '+(s.enabled?'done':'excluded')}>{s.enabled?'예약 사용 중':'예약 꺼짐'}</span>
        </div>
        <label className="check"><input type="checkbox" name="enabled" defaultChecked={s.enabled}/>자동 수집 활성화</label>
        <div className="fields">
          {(['minutes','window','overlap','retries','jdbc_minutes'] as const).map((k,i)=><label key={k}>
            {['수집 간격 (분)','최초 조회 범위 (분)','중첩 조회 (분)','조회 재시도 (회)','JDBC 동기화 (분)'][i]}
            <input name={k} type="number" required min={i<3?1:0} max={[1440,43200,1440,3,10080][i]} defaultValue={s[k]}/></label>)}
        </div>
        <p className="operation-hint">예약을 켜고 저장하면 첫 수집이 시작됩니다. JDBC 동기화는 별도 일정으로 실행하며 0분이면 꺼집니다.</p>
        <PolicyScope initial={s.policies}/>
        <Feedback error={scopeError}/>
        <div className="flex flex-wrap gap-3 items-center justify-end">
          {editing && <><span className="operation-hint">변경한 일정을 저장하면 상태 갱신을 재개합니다.</span>
            <button className="btn" type="button" onClick={()=>{edit(false); setScopeError(''); refresh(tick+1)}}>변경 취소</button></>}
          <Submit label="예약 저장" busy={a.busy}/>
        </div>
      </form>}
      {(jobs||schedule) && <>
        <dl className="operation-values">
          <div><dt>최근 수집 결과</dt><dd>{s.result || '실행 기록 없음'}</dd></div>
          <div><dt>마지막 성공 (KST)</dt><dd>{s.last ? kst(s.last) : '기록 없음'}</dd></div>
          <div><dt>다음 수집 (KST)</dt><dd>{s.enabled ? s.next ? kst(s.next) : '예약 대기' : '예약 꺼짐'}</dd></div>
        </dl>
        {s.counts && <p>{Object.entries(s.counts).map(([k,v])=>(countNames[k] || k)+' '+v+'건').join(' · ')}</p>}
        {s.jdbc_result && <p>JDBC · {s.jdbc_result}</p>}
        <div className="toolbar">
          <button className="btn primary" disabled={running||a.busy||editing} onClick={()=>run([])}>{running?'수집 중…':'즉시 수집'}</button>
          <button className="btn" disabled={editing} onClick={()=>refresh(tick+1)}>상태 갱신</button>
          {jobs && <button className="btn" disabled={!ids.length||a.busy||running} onClick={()=>run(ids)}>선택 재처리 ({ids.length})</button>}
        </div>
      </>}
      {jobs && <>
      <Table columns={['선택','Offense','상태','단계','사유','Trace ID']}>
        {data.jobs.map((j,i)=><tr key={i}><td>{['failed','unclassified'].includes(j.status)&&data.jobs.findIndex(x=>x.offense_id===j.offense_id)===i&&<input type="checkbox" aria-label={'Offense #'+j.offense_id+' 재처리 선택'} checked={ids.includes(j.offense_id)}
          onChange={e=>pick(e.target.checked?[...ids,j.offense_id]:ids.filter(k=>k!==j.offense_id))}/>}</td>
          <td>#{j.offense_id}</td>
          <td><span className={'badge '+(j.status==='success'?'done':j.status==='failed'?'error':'waiting')}>{countNames[j.status]||j.status}</span></td>
          <td><div className="operation-steps">{Object.entries(j.stages || {}).map(([k,v])=><span key={k} data-state={v}>{k} · {v}</span>)}{!Object.keys(j.stages||{}).length && '—'}</div></td>
          <td className="job-result">{j.reason || '—'}</td><td className="trace-cell">{j.trace_id}</td></tr>)}
      </Table>
      <details><summary>정책 시뮬레이션 · 보존 Raw 기준</summary>
        <form onSubmit={e=>{
          e.preventDefault()
          const id=Number(new FormData(e.currentTarget).get('id'))
          show(undefined)
          void a.run(async()=>{show(await request<Preview>('/ops/simulation/'+id));return ''})
        }}><div className="flex flex-wrap gap-3 items-end"><label>Offense ID<input type="number" name="id" required min={1}/></label><Submit label="자료 확인" busy={a.busy}/></div></form>
        {simulation && <p>{simulation.status} · {simulation.reason}</p>}
        {simulation?.previews.map((p,i)=><details key={i}><summary>{p.user} · {p.policy}</summary>
          <iframe title="모의 보고서" sandbox="" srcDoc={p.html} style={{width:'100%',height:480}}/>
          <pre>{JSON.stringify({raw:p.raw,summary:p.summary,excel:p.excel},null,2)}</pre></details>)}
      </details>
      </>}
      {schedule && <details><summary>설정 이전 · 일정과 회신 기한</summary>
        <button className="btn" onClick={()=>downloadFile('/ops/export','settings.json')}>내보내기</button>
        <input type="file" aria-label="설정 파일 가져오기" disabled={a.busy||editing} accept=".json" onChange={e=>{
          const file=e.target.files?.[0]
          if(file)void a.run(async()=>{
            const config=JSON.parse(await file.text())
            delete config.confirm
            const preview=await request<{before:object;after:object;confirm:string}>('/ops/import','POST',config)
            if(!confirm(JSON.stringify([preview.before,preview.after],null,2)+' 변경을 반영할까요?')) return ''
            await request('/ops/import','POST',{...config,confirm:preview.confirm})
            return '설정을 적용했습니다. 예약은 꺼져 있습니다.'
          })
        }}/>
      </details>}
      {path==='/backup' && <details open><summary>보존 기간 및 백업</summary>
        <p>복구는 배포 가이드에 따라 현재 DB를 먼저 백업한 뒤 격리된 별도 DB에서 검증하세요. 이 화면에서는 복원을 실행하지 않습니다.</p>
        <p>단위 일 · 0 무기한 · 자동 삭제 꺼짐 · 후보 조회만 지원</p>
        <Retention/>
        <button className="btn" disabled={a.busy} onClick={()=>a.run(async()=>{
          const backup=await request<{file:string;sha256:string}>('/ops/backup','POST',{})
          return '백업 생성 완료 · '+backup.file+' · SHA-256 '+backup.sha256
        })}>DB 백업 생성</button>
        <Table columns={['백업 파일','크기 (바이트)']}>
          {data.backups.map(b=><tr key={b.file}><td>{b.file}</td><td>{b.size.toLocaleString('ko-KR')}</td></tr>)}
        </Table>

      </details>}
      {status && <>
        <details><summary>최근 오류 · {data.errors.length}건</summary>
          {data.errors.length ? <Table columns={['시각 (KST)','기능','오류 내용','Trace ID']}>
            {data.errors.map((row,i)=><tr key={i}>
              <td>{kst(row.time)}</td><td>{row.module}</td><td className="whitespace-normal">{row.message}</td>
              <td className="trace-cell">{row.trace}</td>
            </tr>)}
          </Table> : <p>최근 오류 기록이 없습니다.</p>}
        </details>
        <details><summary>정책 버전 · {data.versions.length}개 정책</summary>
          {data.versions.length ? <PolicyVersions versions={data.versions}/> : <p>변경 이력이 있는 정책이 없습니다.</p>}
        </details>
      </>}
    </section>}
  </>
}

function Retention(){
  const a=useAction()
  const retention=useData<{policy:Record<string,number>;review_only:Record<string,number[]>}>('/ops/retention',a.revision)
  return <>
    <Feedback error={retention.error||a.error} notice={a.notice}/>
    {retention.data && <form onSubmit={e=>{
      e.preventDefault()
      const data=Object.fromEntries(new FormData(e.currentTarget))
      void a.run(async()=>{await request('/ops/retention','PUT',data);return '보존 기준을 저장했습니다.'})
    }}><div className="fields">{Object.entries(retention.data.policy).map(([k,v])=><label key={k}>{retentionLabels[k]||k} (일)
      <input type="number" name={k} defaultValue={v} min={0} max={36500} required/></label>)}</div>
      <Submit label="기간 저장 및 후보 확인" busy={a.busy}/>
      {Object.entries(retention.data.review_only).map(([kind,ids])=>
        <p key={kind}>{retentionLabels[kind]||kind} · 보존 검토 대상 {ids.length}건 {ids.map(id=>'#'+id).join(', ')}</p>)}</form>}
  </>
}
