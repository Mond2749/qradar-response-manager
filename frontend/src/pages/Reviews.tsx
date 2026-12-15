import { Link, useNavigate } from 'react-router-dom'
import { AllCases } from './Responses'
import { routes } from '../navigation'
import { Role } from '../Gate'
import { ExcelEditor } from './ExcelSettings'
import { ReviewActions } from '../components/ReviewActions'
import type { ScopeCounts } from '../api/types'
import { useContext, useEffect, useState } from 'react'
import { downloadFile, request } from '../api/client'
import { useAction, useData } from '../api/useData'
import { Dialog, Feedback, Submit } from '../components/Controls'
import { Table } from '../components/Table'
import { kst } from '../components/CaseEditor'

type Row = { progress:string;exclusion_reason:string;owner:string; memo:string; deadline:string; additional:boolean; first_sent?:string; id:number; version:number; stage:string; service:string; policy:string; user_id:string
  user_name:string; offenses:number[]; mapping:string; detected:string[]; sent?:string; replied?:string; completed?:string }
type Review = Row & {
  scope_comparison:ScopeCounts[]; department_mapping:{conflict:boolean;candidates:string[];manual:boolean}
  response:string; comment:string; result:string; evidence_enabled:boolean; evidence:{round:number;sha256:string}[]
  summary_errors:string[]; summary:Record<string,unknown>[]
  profile: Record<string,string>
  detections:{ id:number; detected_at:string; description:string; rows:Record<string,unknown>[] }[]
  dispatches:{id:number; round:number; state:string; approved:string; result:{time?:string; refused?:string[]; accepted?:string[]};
    mail:{message_id?:string;manual_verification?:{actor:string;reason:string};subject:string; recipient:string; cc:string; sender:string; html:string; filename:string; server:string}}[]
  history:{ time:string; actor:string; action:string }[]
}

function DecisionPanel({count,busy,submit}:{count:number;busy:boolean;submit:(kind:string,reason?:string,result?:string)=>void}){
  const [mode,select]=useState<'exclude'|'complete'>()
  const complete=mode==='complete'
  return <section className="review-decisions">
    <div className="toolbar">
      {count>1 && <button className="btn" disabled={busy} onClick={()=>submit('merge')}>선택 건 묶기</button>}
      <button className="btn primary" disabled={busy} onClick={()=>submit('request')}>소명 요청 결정 · 메일 작성</button>
      <button className="btn" aria-pressed={complete} disabled={busy} onClick={()=>select('complete')}>소명 완료</button>
      <button className="btn" aria-pressed={mode==='exclude'} disabled={busy} onClick={()=>select('exclude')}>소명 제외</button>
    </div>
    {mode && <form key={mode} className="grid gap-3 p-4" onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      submit(mode,String(form.get('reason')),String(form.get('result')??''))
    }}>
      <strong>{count}건 · {complete?'메일 발송 및 회신 없이 검토를 완료합니다.':'소명 대상에서 제외하고 사유를 기록합니다.'}</strong>
      {complete && <label>검토 결과<input name="result" required maxLength={200}/></label>}
      <label>{complete?'검토 의견':'제외 사유'}<textarea name="reason" rows={2} required maxLength={1000}/></label>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn" onClick={()=>select(undefined)}>취소</button>
        <button disabled={busy} className="btn primary">{complete?'발송 없이 완료':'제외 확정'}</button>
      </div>
    </form>}
  </section>
}

function DetectionRows({rows}: {rows:Review['summary']}) {
  const [page,go]=useState(0)
  const size=20
  const visible=rows.slice(page*size,(page+1)*size)
  const columns=[...new Set(visible.flatMap(row=>Object.keys(row)))]
  function value(row:Record<string,unknown>, key:string) {
    if (!Object.prototype.hasOwnProperty.call(row,key)) return '—'
    const field=row[key]
    if (field===null) return 'NULL'
    return typeof field==='object' ? JSON.stringify(field) : String(field)
  }
  if (!columns.length) return <p>표시할 필드가 없습니다.</p>
  return <div className="detection-data">
    <Table columns={columns}>{visible.map((row,i)=>
      <tr key={i}>{columns.map(key=><td key={key}>{value(row,key)}</td>)}</tr>)}
    </Table>
    {rows.length>size && <div className="toolbar">
      <button className="btn" disabled={!page} onClick={()=>go(page-1)}>이전</button>
      {page+1} / {Math.ceil(rows.length/size)} · {rows.length}건
      <button className="btn" disabled={(page+1)*size>=rows.length} onClick={()=>go(page+1)}>다음</button>
    </div>}
  </div>
}

function DetectionDetail({detection:d}:{detection:Review['detections'][number]}) {
  const [expanded,setExpanded]=useState(false)
  return <details className="review-detection" onToggle={e=>setExpanded(e.currentTarget.open)}>
    <summary>Offense #{d.id} · {kst(d.detected_at)} · {d.description} · Raw {d.rows.length}건</summary>
    {expanded && <>
      <DetectionRows rows={d.rows}/>
      <details><summary>원본 JSON 보기</summary>
        <pre className="whitespace-pre-wrap">{JSON.stringify(d.rows,null,2)}</pre>
      </details>
    </>}
  </details>
}

export function Reviews({routeStage:stage}:{routeStage:string}) {
  const action = useAction()
  const [listRevision,refreshList] = useState(0)
  const navigate = useNavigate()
  function filter(next:string) {
    const target=routes.find(r=>r.stage===next)
    if(target) navigate(target.path)
  }
  const [selected, pick] = useState<number[]>([])
  const [approval,previewBatch]=useState<Material[]>([])
  const [key, open] = useState<number>()
  const list = useData<Row[]>('/reviews', action.revision+listRevision)
  function inspect(id:number){action.clear();open(id)}
  const detail = useData<Review>(key ? '/reviews/' + key : '/health', action.revision)
  const row = key ? detail.data : undefined
  const [period, periodBy] = useState<'detected'|'sent'|'replied'|'completed'>('detected')
  const [subset,setSubset] = useState('')
  const empty = {user:'',service:'',policy:'',from:'',to:''}
  const [search, setSearch] = useState(empty)
  const [profileDirty, changeProfile] = useState(false)
  const [draftDirty, changeDraft] = useState(false)
  const invalidRange = !!(search.from && search.to && search.from > search.to)
  const filtering = !!subset || Object.values(search).some(Boolean)
  function resetFilters() {
    setSearch(empty); periodBy('detected'); setSubset(''); setPage(0); pick([])
  }
  useEffect(() => {
    if (!draftDirty && !profileDirty) return
    const warn=(e:BeforeUnloadEvent)=>{ e.preventDefault(); e.returnValue = true }
    window.addEventListener('beforeunload',warn)
    return ()=>window.removeEventListener('beforeunload',warn)
  },[draftDirty, profileDirty])
  function closeCase() {
    if ((draftDirty || profileDirty) && !confirm('저장하지 않은 변경 내용이 있습니다. 변경을 버리고 닫을까요?')) return
    changeDraft(false); changeProfile(false); open(undefined)
  }
  const [page,setPage] = useState(0)
  const [sort,setSort] = useState<'id'|'user_id'|'policy'|'deadline'>('id')
  useEffect(() => {
    setPage(0)
    setSubset('')
    pick([])
  }, [stage])
  const today = new Date(Date.now()+32400000).toISOString().slice(0,10)
  const overdue = (r:Row) => r.stage==='소명 진행' && r.deadline && r.deadline < today
  const rows = list.data?.filter(r => r.stage === stage && (!subset || (subset==='추가 소명' ? r.additional : overdue(r))) &&
    (r.user_name+' '+r.user_id).toLowerCase().includes(search.user.toLowerCase()) &&
    r.service?.includes(search.service) && r.policy?.includes(search.policy) &&
    ((!search.from && !search.to) || (period === 'detected' ? r.detected : [r[period]]).every(value => {
      if (!value) return false
      const day = new Date(Date.parse(value)+32400000).toISOString().slice(0,10)
      return (!search.from || day >= search.from) && (!search.to || day <= search.to)
    }))) ?? []
  rows.sort((a,b)=>sort==='id'?b.id-a.id:String(a[sort]).localeCompare(String(b[sort])))
  const current = page*20>=rows.length ? 0 : page
  function decide(kind: string, targets:Row[],reason="",resultText="") {
    void action.run(async () => {
      const result = await request<{id:number}>('/reviews/decide','POST',{
        action:kind, reason, result:resultText, targets:targets.map(({id,version}) => ({id,version})),
      })
      pick([])
      if (kind === 'request') filter('메일 작성')
      open(kind==='merge' || (kind==='request' && targets.length===1) ? result.id : undefined)
      return kind === 'request' ? '메일 작성 단계로 이동했습니다. 발송되지 않습니다.' :
        kind==='complete' ? targets.length+'건을 메일 발송 없이 완료했습니다.' :
        kind==='exclude' ? targets.length+'건을 소명에서 제외했습니다.' : '선택한 탐지를 한 건으로 묶었습니다.'
    })
  }
  function controls(targets:Row[]) {
    return <DecisionPanel key={targets.map(r=>r.id+'-'+r.version).join(',')} count={targets.length}
      busy={action.busy} submit={(kind,reason,result)=>decide(kind,targets,reason,result)}/>
  }
  function send(targets:Row[]) {
    if (!confirm('승인한 소명 메일 '+targets.length+'건을 발송할까요?')) return
    void action.run(async () => {
      const settings = await request<{max_batch:number}>('/mail/settings')
      if (targets.length > settings.max_batch) throw Error('발송 상한 '+settings.max_batch+'건을 초과했습니다.')
      const results:string[] = []
      for (const t of targets) {
        try {
          const result = await request<{state:string}>('/mail/'+t.id+'/send','POST',{version:t.version})
          results.push('#'+t.id+' '+result.state)
          if (result.state !== '수락') break
        } catch (err) {
          results.push('#'+t.id+' '+String(err)+' · 이력 확인 필요')
          break
        }
      }
      pick([])
      return results.join(' / ') + (results.length < targets.length ? ' · 나머지 발송 중단' : '')
    })
  }
  const targets = rows.filter(r => selected.includes(r.id))
  const visible = rows.slice(current*20,current*20+20)
  const pageSelected = visible.length>0 && visible.every(r=>selected.includes(r.id))
  const selectedHere = visible.some(r=>selected.includes(r.id))
  return <section className="panel reviews-panel">
    <div className="toolbar review-stages" role="group" aria-label="소명 단계">
      {['전체','검토 대기','메일 작성','발송 대기','전송 확인 필요','소명 진행','회신 완료','소명 완료','제외'].map(s =>
        <button className={'btn '+(s===stage?'primary':'')} key={s} aria-pressed={s===stage}
          aria-label={s==='검토 대기' && stage==='전체'?'소명 검토 대기':undefined}
          onClick={()=>filter(s)}>{s==='전체' ? '전체 · 상세 검색' : s+' · '+(list.data?.filter(r=>r.stage===s).length??0)}</button>)}
    </div>
    <Feedback error={list.error || (!key ? action.error : '')} notice={!key?action.notice:''}/>
    {stage==='전체' ? <AllCases reviews={list.data??[]} onReview={inspect} pending={ids=>controls((list.data??[]).filter(r=>ids.includes(r.id)))} revision={action.revision}
      updated={()=>refreshList(n=>n+1)}/> : <>
    <div className="toolbar review-filters">
      <label>기간 기준<select value={period} onChange={e => {periodBy(e.target.value as typeof period);pick([]);setPage(0)}}>
        <option value="detected">탐지일</option><option value="sent">발송일</option>
        <option value="replied">회신일</option><option value="completed">완료일</option>
      </select></label>
      {Object.entries({user:'사용자',service:'시스템',policy:'정책',from:'시작일',to:'종료일'}).map(([field,label]) =>
      <label key={field}>{label}<input value={search[field as keyof typeof search]} type={['from','to'].includes(field)?'date':'search'}
        placeholder={field==='user'?'이름 또는 사용자 ID':field==='service'?'시스템명':field==='policy'?'정책명':undefined} onChange={e => {
        setSearch({...search,[field]:e.target.value}); pick([]); setPage(0)
      }}/></label>)}
      <button className="btn" disabled={!filtering && period==='detected'} onClick={resetFilters}>필터 초기화</button>
    </div>
    {invalidRange && <p role="alert" className="feedback failure">종료일은 시작일과 같거나 이후여야 합니다.</p>}
    <div className="toolbar review-list-tools">
      <select aria-label="추가 필터" value={subset} onChange={e=>{setSubset(e.target.value);pick([]);setPage(0)}}>
        <option value="">전체</option><option>추가 소명</option><option>기한 초과</option>
      </select>
      <select aria-label="정렬" onChange={e=>{setSort(e.target.value as typeof sort);setPage(0)}}>
        <option value="id">최신순</option><option value="policy">정책순</option><option value="user_id">사용자순</option><option value="deadline">기한순</option>
      </select>
      <span aria-live="polite">{rows.length}건{targets.length>0 && <strong> · {targets.length}건 선택</strong>}</span>
      {targets.length>0 && <button className="text-link" onClick={()=>{pick([])}}>선택 해제</button>}
      {rows.length>20 && <>
        <button className="btn" disabled={!current} onClick={()=>setPage(current-1)}>이전</button>
        {current+1} / {Math.ceil(rows.length/20)}
        <button className="btn" disabled={(current+1)*20>=rows.length} onClick={()=>setPage(current+1)}>다음</button>
      </>}
      <button className="btn ml-auto" disabled={!rows.length || action.busy} onClick={()=>action.run(async()=>{
        await downloadFile('/reviews/export','history.xlsx',(targets.length?targets:rows).map(({id,version})=>({id,version})))
        return '이력 다운로드 완료'
      })}>{targets.length?'선택':'검색'} 이력 Excel</button>
    </div>
    {targets.length>0 && ['검토 대기','메일 작성','소명 진행','회신 완료'].includes(stage) && <form className="toolbar" onSubmit={e=>{
      e.preventDefault()
      const data=Object.fromEntries(new FormData(e.currentTarget))
      void action.run(async()=>{
        await request('/reviews/assign','POST',{...data,targets:targets.map(({id,version})=>({id,version}))})
        pick([])
        return '담당자와 메모를 저장했습니다.'
      })
    }}><input name="owner" aria-label="담당자" placeholder="담당자"/><input name="memo" aria-label="내부 메모" placeholder="내부 메모"/><Submit busy={action.busy} label="선택 건에 적용"/></form>}
    {targets.length>0 && ['메일 작성','소명 진행','회신 완료','소명 완료','제외'].includes(stage) && <ReviewActions key={targets.map(t=>t.id).join(',')} selection={targets} refresh={()=>{pick([]);refreshList(n=>n+1)}}/>}
    {stage === '검토 대기' && targets.length>0 && controls(targets)}
    {stage==='메일 작성' && targets.length>0 && <button className="btn primary m-3" disabled={!targets.length||targets.length>20||action.busy} onClick={()=>action.run(async()=>{
      previewBatch(await Promise.all(targets.map(r=>request<Material>('/reviews/'+r.id+'/materials'))))
      return ''
    })}>선택 승인 미리보기 · 최대 20건</button>}
    {approval.length>0 && <Dialog title="선택 메일 최종 확인" close={()=>previewBatch([])}>
      <Feedback error={action.error}/>
      {approval.map(m=><section key={m.id}>
        <strong>#{m.id} · {m.subject}</strong>
        {m.manual_required && <p role="alert">수신자 매핑 확인 필요 · 관리자 개별 승인 대상</p>}
        <p>{m.sender} → {m.recipient} · 참조 {m.cc}</p>
        <iframe sandbox="" title={'승인 검토 '+m.id} srcDoc={m.html} style={{width:'100%',height:420}}/>
        <button className="btn" onClick={()=>downloadFile('/reviews/'+m.id+'/excel?version='+m.version,m.excel.filename)}>{m.excel.filename} · {m.excel.count}건</button>
      </section>)}
      <button className="btn primary" disabled={action.busy||approval.some(m=>m.manual_required)} onClick={()=>{
        if(confirm('표시된 메일과 첨부를 모두 확인하고 승인할까요?'))void action.run(async()=>{
          await request('/mail/batch','POST',approval.map(({id,version,fingerprint})=>({id,version,fingerprint})))
          previewBatch([]);pick([]);filter('발송 대기')
          return '선택 승인 완료'
        })
      }}>모두 승인</button>
    </Dialog>}
    {stage === '발송 대기' && targets.length>0 && <button className="btn primary m-3" disabled={!targets.length || action.busy} onClick={() => send(targets)}>선택 발송</button>}
    <Table columns={[<input type="checkbox" aria-label="현재 페이지 전체 선택" checked={pageSelected}
      ref={node=>{if(node)node.indeterminate=selectedHere&&!pageSelected}} disabled={!visible.length||action.busy}
      onChange={e=>pick(e.target.checked ? [...new Set([...selected,...visible.map(r=>r.id)])] :
        selected.filter(id=>!visible.some(r=>r.id===id)))}/>, '시스템 / 정책','대상자','Offense','명단 매핑','단계']}>
      {visible.map(r => <tr key={r.id} className={selected.includes(r.id)?'case-selected':''}><td>{<input type="checkbox" aria-label={'검토 선택 ' + r.id}
        checked={selected.includes(r.id)} onChange={e => pick(e.target.checked ? [...selected,r.id] : selected.filter(id => id !== r.id))}/>}</td>
        <td>{r.service}<small>{r.policy}</small></td><td><button className="text-link" onClick={()=>inspect(r.id)}>{r.user_name} · {r.user_id}</button></td>
        <td>{r.offenses.map(n=>'#'+n).join(', ')}<small>{r.detected[0] && kst(r.detected[0]).slice(0,10)}</small></td><td><span className={'badge '+(r.mapping==='정상'?'done':'waiting')}>{r.mapping}</span></td>
        <td><button className="btn" onClick={()=>inspect(r.id)}>{r.stage==='검토 대기'?'검토하기':r.stage==='메일 작성'?'메일 작성':r.stage==='기존 처리'?r.progress:r.stage}</button><small>{r.owner} {r.deadline} {overdue(r) && <strong className="danger">기한 초과</strong>}</small></td></tr>)}
    </Table>
    </>}
    {key && <Dialog title={(row?.stage==='메일 작성'?'메일 작성 #':'소명 검토 #') + key} close={closeCase}>
      <Feedback error={detail.error || action.error} notice={action.notice}/>
      {row && <>
        <strong>{row.service} · {row.policy} · {row.user_id} / {row.stage}</strong>
        {row.stage === '메일 작성' && !profileDirty && <Composer dirty={draftDirty} change={changeDraft} key={row.id + '-' + row.version} row={row} refresh={(approved) => void action.run(async () => {changeDraft(false);if (approved) filter('발송 대기'); return '자료를 갱신했습니다.'})}/>}
        {row.exclusion_reason && <p>제외 사유 · {row.exclusion_reason}</p>}
        {row.stage==='검토 대기' && !profileDirty && controls([row])}
        <p>담당자 {row.owner || '미지정'}{row.memo && ' · '+row.memo} · 기한 {row.deadline || '미지정'}</p>
        <p>발송 {row.sent ? kst(row.sent) : '—'} · 회신 {row.replied || '—'} · 완료 {row.completed ? kst(row.completed) : '—'}</p>
        <p>{Object.values(row.profile).filter(Boolean).join(' · ')}</p>
        <h3>탐지 요약</h3>
        {row.scope_comparison.map(s=><p key={s.offense_id}>#{s.offense_id} · 근거 {s.offense_count}건 / 정책 전체 {s.policy_count}건</p>)}
        {row.summary_errors.map((err,i)=><p role="alert" key={i}>{err}</p>)}
        {row.summary.length ? <DetectionRows rows={row.summary}/> : <p>배정 가능한 요약 없음 · 설정 확인 필요</p>}
        <h3>연결 Offense 및 상세 내역</h3>
        {row.detections.map(d => <DetectionDetail key={d.id} detection={d}/>)}
        {['검토 대기','메일 작성'].includes(row.stage) && <form key={row.version} onReset={()=>changeProfile(false)} onChange={()=>changeProfile(true)} onSubmit={e => {
          e.preventDefault()
          const profile = Object.fromEntries(new FormData(e.currentTarget))
          void action.run(async () => {
            await request('/reviews/'+row.id+'/profile','PUT',{...profile,version:row.version})
            changeProfile(false)
            return '이 건의 대상자 정보를 저장했습니다.'
          })
        }}>
          <h3>이 건의 대상자 정보</h3>
          {row.department_mapping.conflict && <p className="feedback">부서 후보 충돌 · {row.department_mapping.candidates.join(', ')} · {row.department_mapping.manual?'수동 입력됨':'직접 확인해 저장하세요.'}</p>}
          <fieldset className="fields" disabled={draftDirty}>{Object.entries({user_name:'이름',department:'부서',email:'이메일'}).map(([k,label]) =>
            <label key={k}>{label}<input name={k} defaultValue={row.profile[k]} required={k==='user_name'} type={k==='email'?'email':'text'}/></label>)}</fieldset>
          {profileDirty && <p className="operation-hint">대상자 정보를 저장한 뒤 다음 단계를 진행하세요.</p>}
          {draftDirty && <p className="operation-hint">메일 초안을 임시 저장하면 대상자 정보를 수정할 수 있습니다.</p>}
          <div className="flex gap-3 justify-end">
            {profileDirty && <button type="reset" className="btn">변경 취소</button>}
            <button type="submit" className="btn primary" disabled={!profileDirty || action.busy}>건별 대상자 저장</button>
          </div>
        </form>}
        {row.stage === '발송 대기' && <div className="toolbar">
          <button className="btn" disabled={action.busy} onClick={() => action.run(async () => {
            await request('/mail/'+row.id+'/cancel','POST',{version:row.version})
            filter('메일 작성')
            return '수정 후 다시 승인하세요.'
          })}>승인 취소 및 수정</button>
          <button className="btn primary" disabled={action.busy} onClick={() => send([row])}>승인본 발송</button>
        </div>}
        {row.stage==='전송 확인 필요' && row.dispatches[0]?.state==='결과 불명확' &&
          <button className="btn" onClick={()=>{
            const reason=prompt('관리자 전용 · SMTP 로그에서 미수락을 확인한 근거를 입력하세요.')
            if(reason) void action.run(async()=>{
              await request('/mail/'+row.id+'/resolve','POST',{version:row.version,reason})
              return '미수락 확인 · 다시 승인해야 합니다.'
            })
          }}>미수락 확인 후 작성으로 복귀</button>}
        {row.dispatches.map(d => <details key={d.id} open={d.state==='승인'}>
          <summary>{d.round}차 · {kst(d.approved)} 승인 · {d.state} {d.result.time && kst(d.result.time)}</summary>
          <p>Message-ID {d.mail.message_id || '기존 승인본 · 이력 확인 필요'}</p>
          {d.mail.manual_verification && <p>주소 확인 · {d.mail.manual_verification.actor} · {d.mail.manual_verification.reason}</p>}
          <p>{d.mail.server} · 발신 {d.mail.sender} · 수신 {d.mail.recipient} · 참조 {d.mail.cc || '없음'}</p>
          <p>수락 {d.result.accepted?.join(', ')} / 거절 {d.result.refused?.join(', ')}</p>
          <p>{d.mail.subject}</p>
          <iframe sandbox="" title="승인본" style={{width:'100%',height:490}} srcDoc={d.mail.html}/>
          <button className="btn" onClick={() => action.run(async () => {
            await downloadFile('/mail/'+row.id+'/archive/'+d.id,d.mail.filename)
            return ''
          })}>승인본 Excel · {d.mail.filename}</button>
        </details>)}
        {row.evidence?.map(e=><button key={e.round} className="btn" onClick={()=>action.run(async()=>{
          await downloadFile('/reviews/'+row.id+'/evidence/'+e.round,'reply-'+row.id+'-'+e.round+'.txt')
          return ''
        })}>{e.round}차 회신 증빙 다운로드</button>)}
        {row.response && <p>회신 내용　{row.response}</p>}
        {row.result && <p>검토 결과　{row.result} · {row.comment}</p>}
        {!row.result && row.comment && <p>검토 의견　{row.comment}</p>}
        {!profileDirty && !draftDirty && ['메일 작성','소명 진행','회신 완료','제외','소명 완료'].includes(row.stage) &&
          <form key={'workflow'+row.version} onSubmit={e => {
            e.preventDefault()
            const name = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement).value
            const values = Object.fromEntries(new FormData(e.currentTarget))
            const file=values.evidence
            delete values.evidence
            if (!confirm(name+' 처리할까요?')) return
            void action.run(async () => {
              if(file instanceof File && file.name){
                if(name!=='회신 완료'||file.size>65536||!file.name.toLowerCase().endsWith('.txt')) throw Error('회신 완료 시 64 KiB 이하의 TXT만 첨부하세요.')
                values.evidence_text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer())
              }
              const next = await request<{stage:string}>('/reviews/'+row.id+'/transition','POST',
                {...values,replied:values.replied || null,version:row.version,action:name})
              filter(next.stage); pick([])
              return name+' 처리했습니다.'
            })
          }}>
            {row.stage==='소명 진행' && <>
              <label>회신일 · Outlook 수동 확인<input name="replied" type="date"/></label>
              {row.evidence_enabled && <label>선택 증빙 · UTF-8 TXT 64 KiB<input type="file" accept=".txt" name="evidence"/></label>}
              <label>소명 내용<textarea name="response"/></label>
              <button className="btn primary" disabled={action.busy} value="회신 완료">회신 완료</button>
            </>}
            {row.stage==='회신 완료' && <>
              <label>검토 결과<input name="result"/></label><label>검토 의견<textarea name="comment"/></label>
              <button className="btn primary" disabled={action.busy} value="소명 완료">소명 완료</button>
            </>}
            <div className="toolbar">
              <label>처리 사유<input name="reason"/></label>
              {['소명 진행','회신 완료'].includes(row.stage) && <button className="btn" disabled={action.busy} value="추가 소명">추가 소명</button>}
              {['제외','소명 완료'].includes(row.stage)
                ? <button className="btn" disabled={action.busy} value="재처리">재처리</button>
                : <button className="btn" disabled={action.busy} value="제외">제외</button>}
            </div>
          </form>}
        <details><summary>검토 이력</summary>{row.history.map((h,i) => <p key={i}>{kst(h.time)} · {h.actor} · {h.action}</p>)}</details>
      </>}
    </Dialog>}
  </section>
}

type Material = { id:number; manual_required:boolean; missing:string[];
  sender:string; server:string; fingerprint:string; templates:string; subject:string; subject_template:string; body:string; recipient:string; cc:string; deadline:string
  version:number; html:string; excel:{filename:string; count:number; headers:string[]; rows:unknown[][]}
}
function Composer({ row, refresh, dirty, change }: {
  row: Review; refresh: (approved?:boolean) => void; dirty:boolean; change:(dirty:boolean)=>void
}) {
  const [reason,setReason]=useState('')
  const admin=useContext(Role)==='admin'
  const path = '/reviews/' + row.id
  const [revision,reload] = useState(0)
  const {data, error} = useData<Material>(path + '/materials',revision)
  const smtp = useData<{enabled:boolean}>('/mail/settings',revision)
  const action = useAction()
  const smtpHint = smtp.error ? 'SMTP 상태를 확인할 수 없습니다.' : !smtp.data ? 'SMTP 상태를 확인하고 있습니다.'
    : !data?.server || !data.sender ? 'SMTP 서버와 발신자 설정을 확인하세요.'
    : !smtp.data.enabled ? 'SMTP 발송이 꺼져 있습니다. 발송을 활성화한 뒤 설정을 다시 확인하세요.' : ''
  const approvalHint = !data?.recipient ? '수신자를 직접 입력하고 임시 저장하세요.'
    : data.manual_required && !admin ? '미매핑·이메일 누락은 관리자만 개별 승인할 수 있습니다.'
    : data.manual_required && reason.trim().length<5 ? '주소 확인 근거를 5~300자로 입력하세요.'
    : data.missing?.length ? '필수값을 입력한 뒤 다시 저장하세요.' : smtpHint
  return <section className="panel composer">
    <div className="flex flex-wrap gap-3 items-center">
      <h2>메일 작성</h2>
      <button className="btn" disabled={dirty||action.busy} onClick={() => {
        if (confirm('저장된 수신·참조·기한을 유지하고 제목과 본문을 최신 템플릿으로 교체할까요?')) void action.run(async () => {
          await request(path + '/apply?version=' + row.version, 'POST')
          refresh()
          return ''
        })
      }}>최신 템플릿 다시 적용</button>
    </div>
    <Feedback error={error || action.error}/>
    {data && <>
      <p>{data.templates}</p>
      {!dirty && <details><summary>이 건의 Excel 열 설정</summary>
        <ExcelEditor path={path+'/excel-settings'} saved={()=>refresh()}/>
      </details>}
      <p className="operation-hint">수신자와 참조자는 직접 입력하세요. 여러 주소는 쉼표로 구분합니다.</p>
      <div className="mail-layout">
      <form onChange={() => change(true)} onSubmit={e => {
        e.preventDefault()
        const draft = Object.fromEntries(new FormData(e.currentTarget))
        void action.run(async () => {
          await request(path + '/draft', 'PUT', {...draft, version:data.version})
          refresh()
          return ''
        })
      }}>
        <div className="fields">
          <label>수신자<input type="email" multiple name="recipient" placeholder="직접 입력" maxLength={254} defaultValue={data.recipient}/></label>
          <label>참조 · 쉼표 구분<input type="email" multiple name="cc" maxLength={1000} defaultValue={data.cc}/></label>
          <label>회신 기한<input type="date" name="deadline" defaultValue={data.deadline}/></label>
          <label className="span-all">메일 제목<input required name="subject" defaultValue={data.subject_template}/></label>
          <label className="span-all">메일 본문 HTML<textarea required name="body" rows={5} defaultValue={data.body}/></label>
        </div>
        <Submit label="임시 저장 및 미리보기" busy={action.busy}/>
      </form>
      <div className="mail-preview">
        <h3>{dirty?'저장된 메일 미리보기':'최종 메일 미리보기'}</h3>
        {dirty && <p className="feedback">임시 저장하면 수정 내용이 반영됩니다. 저장 전에는 승인할 수 없습니다.</p>}
        {data.missing?.length>0 && <p role="alert">필수값을 확인하세요 · {data.missing.join(', ')}</p>}
        <p>서버 {data.server || '미등록'} · 발신 {data.sender || '미등록'}</p>
        <p>제목　{data.subject}</p><p>수신　{data.recipient || '미지정'}　참조　{data.cc || '없음'}</p>
        <iframe title="보고서 미리보기" sandbox="" style={{width:'100%',height:660,background:'white'}} srcDoc={data.html}/>
        {!dirty && <><button className="btn" onClick={() => action.run(async () => {
          await downloadFile(path + '/excel?version=' + data.version, data.excel.filename.replace(/(\.xlsx)?$/i,'.xlsx'))
          return ''
        })}>{data.excel.filename} · Excel 다운로드</button>
        {data.manual_required && admin && <label>미등록 수신자 주소 확인 근거
          <textarea value={reason} onChange={e=>setReason(e.target.value)} maxLength={300} placeholder="대상자와 주소를 독립적으로 대조한 근거 (5~300자)"/>
        </label>}
        {approvalHint && <div className="feedback" role="status">
          {approvalHint}
          {approvalHint===smtpHint && (smtp.error || smtp.data) && <div className="toolbar">
            <Link to="/delivery" className="text-link" target="_blank" rel="noopener">SMTP 설정 열기</Link>
            <button type="button" className="text-link" disabled={action.busy} onClick={()=>reload(v=>v+1)}>설정 및 미리보기 새로고침</button>
          </div>}
        </div>}
        <button className="btn primary" disabled={action.busy || !!approvalHint} onClick={() => {
          if (confirm('수신자와 본문, 첨부 내역을 확인하고 발송 대기로 승인할까요?')) void action.run(async () => {
            await request('/mail/'+row.id+'/approve','POST',{version:data.version,fingerprint:data.fingerprint,manual_reason:reason.trim()})
            refresh(true)
            return ''
          })
        }}>최종 발송 승인</button></>}
      </div>
      </div>
      {!dirty && <details><summary>Excel 미리보기 · 전체 {data.excel.count}건</summary>
        <p>전체 {data.excel.count}건 · 최대 100건 표시</p>
        <Table columns={data.excel.headers}>{data.excel.rows.map((r,i) =>
          <tr key={i}>{r.map((cell,j) => <td key={j}>{String(cell ?? '')}</td>)}</tr>)}</Table>
      </details>}
    </>}
  </section>
}
