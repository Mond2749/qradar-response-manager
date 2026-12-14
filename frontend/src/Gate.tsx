import { createContext, useContext, useState, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { LogOut, ShieldCheck } from 'lucide-react'
import { request } from './api/client'
import { useData, useAction } from './api/useData'
import { Dialog, Feedback, Submit } from './components/Controls'
import { Table } from './components/Table'

export const Role = createContext('')
export const Environment = createContext("mock")
export const Account = createContext<ReactNode>(null)
const Identity = createContext('')
const labels = {admin:'관리자',operator:'운영자',viewer:'조회 전용'}
type Permission = keyof typeof labels
type User = {name:string;role:Permission;enabled:boolean;version:number}
type Session = {role:Permission|'fixture'|'';name:string;environment:string;initial:boolean;setup_file?:string}

function Credentials({create,reset=false}:{create:boolean;reset?:boolean}) {
  return <>
    {!reset && <label>계정 ID<input autoComplete="username" name="name" required pattern="[A-Za-z0-9_.\-]{2,48}"
      title="영문, 숫자, 마침표, 밑줄, 하이픈 2~48자" maxLength={48}/></label>}
    <label>{reset?'새 비밀번호 · 변경 시에만 입력':'비밀번호'}<input name="password" autoComplete={create?'new-password':'current-password'}
      required={!reset} type="password" minLength={12} maxLength={128} placeholder="12자 이상"/></label>
    {create && <label>비밀번호 확인<input name="confirm" type="password" required={!reset} autoComplete="new-password" maxLength={128}/></label>}
  </>
}

function payload(form:HTMLFormElement){
  const values=Object.fromEntries(new FormData(form))
  if ('confirm' in values && values.password!==values.confirm) throw Error('비밀번호와 확인 값이 다릅니다.')
  delete values.confirm
  if (!values.password) delete values.password
  return values
}

export function Gate({children}:{children:ReactNode}) {
  const action=useAction()
  const location=useLocation()
  const {data,error}=useData<Session>('/access/session',action.revision)
  if(!data) return <div className="module panel access-form">{error || '세션 확인 중…'}
    {error && <button className="btn" onClick={()=>window.location.reload()}>다시 연결</button>}</div>
  if(data.role) {
    if(location.pathname==='/login') {
      const next=location.state?.from
      return <Navigate replace to={typeof next==='string' && /^\/(?![\/\\])/.test(next) ? next : '/'}/>
    }
    if(data.role==='fixture') return <Role.Provider value="fixture">{children}</Role.Provider>
    return <Identity.Provider value={data.name}><Role.Provider value={data.role}><Environment.Provider value={data.environment}>
      <Account.Provider value={<div className="account-tools flex items-center gap-2">
        <span>{data.name} · {labels[data.role]}</span>
        <button className="btn" disabled={action.busy} onClick={()=>void action.run(async()=>{
          await request('/access/logout','POST')
          window.location.replace('/login')
          return ''
        })}><LogOut size={14}/> 로그아웃</button>
      </div>}>
        {action.error && <Feedback error={action.error}/>}
        {children}
      </Account.Provider>
    </Environment.Provider></Role.Provider></Identity.Provider>
  }
  if(location.pathname!=='/login') return <Navigate replace to="/login" state={{from:location.pathname+location.search}}/>
  return <main className="login-page">
    <form className="module panel access-form" onSubmit={e=>{
      e.preventDefault()
      const form=e.currentTarget
      void action.run(async()=>{await request('/access/login','POST',payload(form));return ''})
    }}>
      <div className="flex gap-3 items-center"><img src="/mark.svg" width="38" alt=""/><strong>QRadar Response Manager</strong></div>
      <h1>{data.initial?'최초 관리자 설정':'로그인'}</h1>
      {data.initial ? <>
        <p>서버 데이터 폴더의 <strong>{data.setup_file}</strong> 파일에서 일회용 키를 확인하고 개인별 관리자 ID를 지정하세요.</p>
        <label>초기 설정 키<input name="setup" type="password" autoComplete="off" required/></label>
      </> : <p>등록된 계정으로 로그인하세요.</p>}
      <Credentials create={data.initial}/>
      <Feedback error={action.error}/>
      <Submit busy={action.busy} label={data.initial?'관리자 생성 및 로그인':'로그인'}/>
      <small className="flex items-center gap-2"><ShieldCheck size={16}/>{{mock:'Mock · 가상 데이터',validation:'사내 검증',production:'운영'}[data.environment]} · 세션 30분</small>
    </form>
  </main>
}

export function Accounts(){
  const role=useContext(Role)
  if(role==='fixture') return <p className="feedback">브라우저 자동 테스트 환경에서는 인증이 생략됩니다. 계정 관리는 로그인이 적용된 서버에서 사용할 수 있습니다.</p>
  if(role!=='admin') return <p className="feedback">관리자만 계정을 관리할 수 있습니다.</p>
  return <AccountList/>
}

function AccountList(){
  const name=useContext(Identity)
  const [editing,edit]=useState<User|'new'>()
  const action=useAction()
  const {data,error}=useData<User[]>('/access/users',action.revision)
  const current=editing==='new'?undefined:editing
  function begin(user:User|'new'){action.clear();edit(user)}
  return <>
    <section className="panel operations-panel">
      <div className="toolbar"><h2>사용자 계정</h2>
        <button className="btn primary ml-auto" onClick={()=>begin('new')}>새 계정 등록</button></div>
      <Feedback error={error || (!editing?action.error:'')} notice={action.notice}/>
      <Table columns={['계정 ID','권한','상태','관리']}>
        {data?.map(r=><tr key={r.name}><td>{r.name}{r.name===name?' · 나':''}</td>
          <td>{labels[r.role]}</td><td><span className={'badge '+(r.enabled?'done':'excluded')}>{r.enabled?'사용 중':'사용 중지'}</span></td>
          <td>{r.name!==name?<button className="btn" onClick={()=>begin(r)}>계정 수정</button>:'로그인 중'}</td></tr>)}
      </Table>
      <dl className="operation-values">
        <div><dt>관리자</dt><dd>계정 및 설정 관리, 소명 처리</dd></div>
        <div><dt>운영자</dt><dd>탐지 조회, 소명 검토 및 승인·발송</dd></div>
        <div><dt>조회 전용</dt><dd>업무 현황과 서비스 상태 조회</dd></div>
      </dl>
    </section>
    {editing && <Dialog title={current?'계정 수정 · '+current.name:'새 계정 등록'} close={()=>{if(!action.busy){edit(undefined); action.clear()}}}>
      <form onSubmit={e=>{
        e.preventDefault()
        const form=e.currentTarget
        void action.run(async()=>{
          const values=payload(form)
          if(current) {
            await request('/access/users/'+encodeURIComponent(current.name),'PUT',{
              ...values,enabled:!!values.enabled,version:current.version
            })
          } else await request('/access/users','POST',values)
          edit(undefined)
          return current?'계정 설정을 변경하고 해당 계정의 세션을 종료했습니다.':'계정을 등록했습니다.'
        })
      }}>
        <Credentials create reset={!!current}/>
        <label>권한<select aria-label="권한" name="role" defaultValue={current?.role??'viewer'}>
          {Object.entries(labels).map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select></label>
        {current && <><label className="check"><input type="checkbox" name="enabled" defaultChecked={current.enabled}/>계정 사용</label>
          <p>저장하면 이 계정의 기존 세션이 종료됩니다.</p></>}
        <Feedback error={action.error}/><Submit busy={action.busy} label={current?'변경 저장':'계정 생성'}/>
      </form>
    </Dialog>}
  </>
}
