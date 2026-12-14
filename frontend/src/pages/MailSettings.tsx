import { useContext, useState, type FormEvent } from 'react'
import { Check, Mail, Plug, Plus, Send, Server, ShieldCheck, Square, Trash2, UserRound } from 'lucide-react'
import { Environment, Role } from '../Gate'
import { request } from '../api/client'
import { useData } from '../api/useData'
import { Feedback } from '../components/Controls'
import { usePolicyOptions } from '../components/PolicyOptions'
import './MailSettings.css'

type Settings = {
  required_addresses: string[]; policy_senders: Record<string, string>; display: string
  domains: string[]; tests: string[]; mask: string[]; max_mb: number; max_batch: number
  host: string; port: number; username: string; tls: string; timeout: number; enabled: boolean; sender: string
}
type Operation = 'settings' | 'sender' | 'connect' | 'test' | 'stop'
type Message = { area: Operation; error?: string; notice?: string }

function entries(value: FormDataEntryValue | null, label: string) {
  const values = String(value ?? '').split(/[,;\n]/).map(x => x.trim()).filter(Boolean)
  if (new Set(values.map(x => label === '마스킹 필드' ? x : x.toLowerCase())).size !== values.length) {
    throw Error(label + '에 중복된 값이 있습니다.')
  }
  return values
}

function PolicySenders({initial, onEdit}: {initial: Settings['policy_senders']; onEdit: () => void}) {
  const { options, error, loading } = usePolicyOptions()
  const [rows, setRows] = useState(() => Object.entries(initial).map(([id, email]) => ({id, email})))
  return <div className="smtp-policy">
    <div className="smtp-line">
      <h3>정책별 발신자</h3>
      <button type="button" className="btn" disabled={loading || rows.length >= options.length}
        onClick={() => {setRows([...rows, {id:'',email:''}]); onEdit()}}><Plus size={15}/>정책 추가</button>
    </div>
    <Feedback error={error}/>
    {!rows.length && <p>지정하지 않은 정책에는 기본 발신자를 사용합니다.</p>}
    {rows.map(({id, email}, i) => <div key={i} className="smtp-mapping">
      <select aria-label={'탐지 정책 '+(i+1)} name="policy" value={id} required onChange={e =>
        setRows(rows.map((row, n) => i===n ? {...row,id:e.target.value} : row))}>
        <option value="">시스템 / 정책 선택</option>
        {id && !options.some(p => String(p.id)===id) && <option value={id}>정책 #{id}</option>}
        {options.map(p => <option key={p.id} value={p.id}
          disabled={rows.some((row,n) => n!==i && row.id===String(p.id))}>{p.label}</option>)}
      </select>
      <input type="email" aria-label={'정책 발신 주소 '+(i+1)} name="policy_email" required value={email}
        placeholder="발신 주소" onChange={e => setRows(rows.map((row,n) => i===n ? {...row,email:e.target.value} : row))}/>
      <button type="button" className="btn danger" aria-label={'정책 발신자 삭제 '+(i+1)}
        onClick={() => {setRows(rows.filter((_, n) => n!==i)); onEdit()}}><Trash2 size={15}/></button>
    </div>)}
  </div>
}

export function MailSettings() {
  const role = useContext(Role)
  if (role === 'viewer') return <p className="feedback">SMTP 설정은 관리자와 운영자만 조회할 수 있습니다.</p>
  return <ServerSettings readOnly={role!=='admin' && role!=='fixture'}/>
}

function ServerSettings({readOnly}: {readOnly: boolean}) {
  const {data, error} = useData<Settings>('/mail/settings')
  if (error) return <Feedback error={error}/>
  if (!data) return <p role="status">SMTP 설정을 불러오는 중입니다.</p>
  return <MailForms initial={data} readOnly={readOnly}/>
}

function MailForms({initial,readOnly}: {initial: Settings; readOnly:boolean}) {
  const local = useContext(Environment) !== 'production'
  const [saved, setSaved] = useState(initial)
  const [pending, setPending] = useState<Operation>()
  const [message, setMessage] = useState<Message>()
  const [dirty, setDirty] = useState(false)
  const [senderDirty, setSenderDirty] = useState(false)
  const [enabled, setEnabled] = useState(initial.enabled)
  const [revision, reset] = useState(0)
  const [stopping, setStopping] = useState(false)
  const [stopMessage, setStopMessage] = useState<Message>()
  const [testAddress, choose] = useState('')
  const busy = !!pending || stopping
  const recipient = saved.tests.includes(testAddress) ? testAddress : ''
  const connectHint = dirty ? '변경한 서버 설정을 먼저 저장하세요.' : !saved.host ? '서버 설정을 저장하면 연결을 확인할 수 있습니다.' : ''
  const testHint = connectHint || (senderDirty || !saved.sender ? '기본 발신자를 저장하세요.'
    : !saved.enabled ? '서버 설정에서 SMTP 발송을 활성화하세요.'
    : !saved.tests.length ? '서버 설정에 승인된 테스트 주소를 등록하세요.' : '')
  function edit() {
    setDirty(true)
    setMessage(undefined)
    setStopMessage(undefined)
  }
  function feedback(area: Operation) {
    if (message?.area === area) return <Feedback error={message.error} notice={message.notice}/>
  }
  async function run(area: Operation, task: () => Promise<string>) {
    if (busy) return
    setPending(area)
    setMessage(undefined)
    try {
      setMessage({area,notice:await task()})
    } catch (err) {
      setMessage({area,error:err instanceof Error ? err.message : '요청에 실패했습니다.'})
    } finally {
      setPending(undefined)
    }
  }
  async function stop() {
    if (stopping) return
    setStopping(true)
    try {
      await request('/mail/stop','POST',{})
      setSaved(current => ({...current,enabled:false}))
      setEnabled(false)
      setMessage(undefined)
      setStopMessage({area:'stop',notice:'신규 발송을 중지했습니다. 이미 전송 중인 메일은 이력에서 확인하세요.'})
    } catch (err) {
      setStopMessage({area:'stop',error:err instanceof Error ? err.message : '발송 중지 결과를 확인하세요.'})
    } finally {
      setStopping(false)
    }
  }
  function saveServer(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void run('settings',async () => {
      const host = String(f.get('host')).trim().toLowerCase()
      const username = String(f.get('username')).trim()
      const password = String(f.get('password'))
      const domains = entries(f.get('domains'),'허용 도메인').map(d => d.toLowerCase())
      if (!host && (enabled || username || password)) throw Error('발송 또는 인증을 사용하려면 SMTP 서버를 입력하세요.')
      if (local && host && !['127.0.0.1','localhost'].includes(host)) throw Error('이 환경에서는 로컬 Mailpit만 사용할 수 있습니다.')
      if (!!username !== !!password) throw Error('인증을 사용하려면 ID와 비밀번호를 모두 입력하세요.')
      if (f.get('tls')==='none' && username) throw Error('인증을 사용하려면 STARTTLS 또는 SSL을 선택하세요.')
      if (domains.some(d => !/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(d))) throw Error('허용 도메인에는 @와 주소 앞부분을 빼고 도메인만 입력하세요.')
      const tests = entries(f.get('tests'),'승인 테스트 주소')
      const required_addresses = entries(f.get('required_addresses'),'추가 필수 수신 주소')
      if (tests.some(address => !(domains.length ? domains : ['example.invalid']).includes(address.split('@')[1]?.toLowerCase()))) {
        throw Error('승인 테스트 주소의 도메인을 확인하세요. 허용 도메인을 비우면 example.invalid만 사용할 수 있습니다.')
      }
      const ids = f.getAll('policy')
      const emails = f.getAll('policy_email')
      const policy_senders = Object.fromEntries(ids.map((id,i) => [String(id),String(emails[i]).trim()]))
      const next = await request<Settings>('/mail/settings','PUT',{
        host, username, password, enabled, port:f.get('port'), tls:f.get('tls'), timeout:f.get('timeout'),
        max_mb:f.get('max_mb'), max_batch:f.get('max_batch'), policy_senders, domains, tests, required_addresses,
        mask:entries(f.get('mask'),'마스킹 필드'),
      })
      setSaved(next)
      setEnabled(next.enabled)
      setDirty(false)
      reset(v=>v+1)
      choose('')
      setStopMessage(undefined)
      return '서버 설정을 저장했습니다.'
    })
  }
  function saveSender(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void run('sender',async () => {
      const next = await request<Settings>('/mail/sender','PUT',Object.fromEntries(f))
      setSaved(next)
      setSenderDirty(false)
      return '기본 발신자를 저장했습니다.'
    })
  }
  function check(kind: 'connect' | 'test') {
    if (kind==='test' && (!recipient || testHint ||
        !confirm(saved.sender+'에서 '+recipient+'로 테스트 메일 1통을 발송할까요?'))) return
    void run(kind,async () => {
      const {state} = await request<{state:string}>('/mail/'+kind,'POST',kind==='test'?{email:recipient}:{})
      if (kind==='connect' && state==='연결 성공') return '연결 성공 · '+saved.host+':'+saved.port
      if (kind==='test' && state==='수락') return 'SMTP 서버가 테스트 메일을 수락했습니다. 수신함을 확인하세요.'
      if (state==='결과 불명확') throw Error('발송 결과가 불명확합니다. 다시 보내기 전에 수신함과 SMTP 기록을 확인하세요.')
      throw Error(kind==='connect' ? '연결 실패 · 서버 주소, 포트, TLS와 인증 정보를 확인하세요.' : '테스트 메일 발송 실패 · SMTP 설정과 수신 주소를 확인하세요.')
    })
  }
  return <>
    <section className="panel smtp-strip">
      <div>
        <div className="smtp-line">
          <span className={'badge '+(saved.enabled?'done':'excluded')}>SMTP 설정 · {saved.enabled?'발송 활성':'발송 꺼짐'}</span>
          <strong>{saved.host ? saved.host+':'+saved.port : '서버 미등록'}</strong>
          {saved.host && <span>{saved.tls==='none'?'TLS 없음':saved.tls}</span>}
        </div>
        <p>{local?'이 환경에서는 로컬 Mailpit만 사용할 수 있습니다. ':''}서버 재시작 시 설정이 초기화됩니다.</p>
      </div>
      <button type="button" className="btn danger" disabled={readOnly || !saved.enabled || stopping || pending==='settings'}
        onClick={stop}><Square size={14} fill="currentColor"/>{stopping?'중지 중…':'긴급 발송 중지'}</button>
    </section>
    <Feedback error={stopMessage?.error} notice={stopMessage?.notice}/>
    {readOnly && <p className="feedback">운영자 계정은 조회만 가능합니다. 설정 변경과 발송 테스트는 관리자에게 요청하세요.</p>}
    <fieldset className="smtp-grid" disabled={readOnly}>
      <form className="panel smtp-card" onSubmit={saveServer} onChange={edit} onInvalid={e => {
        const disclosure = (e.target as HTMLElement).closest('details')
        if (disclosure) disclosure.open = true
      }}>
        <div className="smtp-line">
          <h2><Server/>서버 연결</h2>
          {dirty && <span className="edit-flag">저장 전</span>}
        </div>
        <fieldset disabled={busy} key={revision}>
          <div className="fields smtp-endpoint">
            <label>SMTP 서버<input name="host" autoComplete="off" placeholder={local?'127.0.0.1':'smtp.example.invalid'}
              maxLength={253} required={enabled} defaultValue={saved.host}/></label>
            <label>Port<input name="port" type="number" required min={1} max={65535} defaultValue={saved.port}/></label>
          </div>
          <div className="fields">
            <label>TLS<select name="tls" defaultValue={saved.tls}><option>STARTTLS</option><option>SSL</option><option value="none">없음 · 로컬 전용</option></select></label>
            <label>연결 제한 시간 (초)<input name="timeout" type="number" required min={1} max={60} defaultValue={saved.timeout}/></label>
            <label>인증 ID · 선택<input name="username" autoComplete="off" placeholder="인증 없이 연결하려면 비워 두세요" maxLength={254} defaultValue={saved.username}/></label>
            <label>비밀번호<input type="password" name="password" autoComplete="new-password" placeholder="인증 사용 시 저장할 때마다 입력"/></label>
          </div>
          <div className="smtp-rule">
            <h3><ShieldCheck/>수신 제한</h3>
            <p>여러 값은 쉼표로 구분하세요. 테스트 주소도 허용 도메인에 속해야 합니다.</p>
            <div className="fields">
              <label>허용 도메인<input name="domains" defaultValue={saved.domains.join(', ')} placeholder="example.invalid"/></label>
              <label>승인 테스트 주소<input name="tests" defaultValue={saved.tests.join(', ')} placeholder="test@example.invalid"/></label>
            </div>
          </div>
          <details className="smtp-extra">
            <summary>발송 한도 · 마스킹 · 정책별 발신자</summary>
            <div className="fields">
              <label>첨부파일 상한 (MB)<input name="max_mb" type="number" min={1} max={25} required defaultValue={saved.max_mb}/></label>
              <label>일괄 및 분당 발송 상한 (건)<input name="max_batch" type="number" min={1} max={100} required defaultValue={saved.max_batch}/></label>
              <label className="span-all">추가 필수 수신 허용 주소<input name="required_addresses" placeholder="여러 주소는 쉼표로 구분" defaultValue={saved.required_addresses.join(', ')}/></label>
              <label className="span-all">마스킹 필드명<input name="mask" defaultValue={saved.mask.join(', ')} placeholder="여러 필드명은 쉼표로 구분"/></label>
            </div>
            <PolicySenders initial={saved.policy_senders} onEdit={edit}/>
          </details>
          <label className="check smtp-toggle"><input name="enabled" type="checkbox" checked={enabled}
            onChange={e=>setEnabled(e.target.checked)}/>SMTP 발송 활성화</label>
          <p>설정을 변경하면 기존 승인 건은 승인을 취소한 뒤 다시 승인해야 합니다.</p>
          {feedback('settings')}
          <div className="smtp-actions">
            {dirty && <button type="button" className="btn" onClick={() => {
              setEnabled(saved.enabled); reset(v=>v+1); setDirty(false); setMessage(undefined)
            }}>변경 취소</button>}
            <button className="btn primary" disabled={!dirty}><Check size={16}/>{pending==='settings'?'저장 중…':'서버 설정 저장'}</button>
          </div>
        </fieldset>
      </form>
      <div className="smtp-aside">
        <form className="panel smtp-card" onSubmit={saveSender} onReset={()=>{setSenderDirty(false); setMessage(undefined)}} onChange={()=>{setSenderDirty(true); setMessage(undefined)}}>
          <div className="smtp-line"><h2><UserRound/>기본 발신자</h2>{senderDirty && <span className="edit-flag">저장 전</span>}</div>
          <fieldset disabled={busy}>
            <label>발신자<input name="email" type="email" required placeholder="sender@example.invalid" defaultValue={saved.sender}/></label>
            <label>표시 이름<input name="display" maxLength={80} placeholder="메일에 표시할 이름" defaultValue={saved.display}/></label>
            {feedback('sender')}
            <div className="smtp-actions">
              {senderDirty && <button type="reset" className="btn">발신자 변경 취소</button>}
              <button className="btn" disabled={!senderDirty}>{pending==='sender'?'저장 중…':'발신자 저장'}</button>
            </div>
          </fieldset>
        </form>
        <section className="panel smtp-card">
          <h2><Mail/>연결 및 발송 테스트</h2>
          <p>연결 테스트는 메일을 보내지 않습니다.</p>
          <button type="button" className="btn" disabled={busy||!!connectHint} onClick={()=>check('connect')}>
            <Plug size={16}/>{pending==='connect'?'연결 확인 중…':'연결 테스트'}
          </button>
          {feedback('connect')}
          <div className="smtp-rule">
            <label>테스트 수신자<select value={recipient} disabled={busy||!saved.tests.length}
              onChange={e=>{choose(e.target.value);setMessage(undefined)}}>
              <option value="">{saved.tests.length?'승인된 주소 선택':'등록된 테스트 주소가 없습니다'}</option>
              {saved.tests.map(email=><option key={email} value={email}>{email}</option>)}
            </select></label>
            {testHint && <p>{testHint}</p>}
            <button className="btn" disabled={busy||!!testHint||!recipient} onClick={()=>check('test')}>
              <Send size={16}/>{pending==='test'?'발송 중…':'테스트 메일 발송'}</button>
            {feedback('test')}
          </div>
        </section>
      </div>
    </fieldset>
  </>
}
