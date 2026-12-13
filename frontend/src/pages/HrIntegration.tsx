import { useState, type FormEvent } from 'react'
import { Database, Plug, Play } from 'lucide-react'
import { request } from '../api/client'
import { useAction, useData } from '../api/useData'
import { Feedback, Submit, Status } from '../components/Controls'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'

type Settings = {
  enabled: boolean
  name: string
  database_type: string
  driver_id: string
  jdbc_url: string
  username: string
  has_password: boolean
  timeout_seconds: number
  max_rows: number
  sql: string
}

type Driver = {
  id: string
  name: string
  database_type: string
  driver_class: string
  version: string
  jar: string
  sha256: string
  status: string
}

type QueryResult = { columns: string[]; types: string[]; sample: string[][]; count: number }

export function HrIntegration() {
  const [queryResult, setQueryResult] = useState<QueryResult>()
  const action = useAction()
  const connectionTest = useAction()
  const queryTest = useAction()
  const { data: settings, error } = useData<Settings>('/hr/settings', action.revision)
  const { data: drivers, error: driverError } = useData<Driver[]>('/hr/drivers', action.revision)

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void action.run(async () => {
      await request<Settings>('/hr/settings', 'PUT', {
        name: form.get('name'),
        database_type: form.get('database_type'),
        driver_id: form.get('driver_id'),
        jdbc_url: form.get('jdbc_url'),
        username: form.get('username'),
        password: form.get('password'),
        clear_password: form.has('clear_password'),
        timeout_seconds: Number(form.get('timeout_seconds')),
        max_rows: Number(form.get('max_rows')),
        sql: form.get('sql'),
      })
      return '연결 설정을 저장했습니다. 비밀번호는 백엔드 메모리에만 유지되고 재시작 시 지워집니다.'
    })
  }

  return <div className="module">
    <PageTitle title="인사정보 연동"/>
    <Feedback error={error || driverError || action.error} notice={action.notice}/>
    {!settings ? <p className="description">연동 설정을 불러오는 중…</p> : <>
      <section className="panel connection">
        <h2><Database size={18}/>JDBC Driver registry</h2>
        <p>관리자가 승인한 JAR만 지정된 로컬 Driver 폴더와 registry에 등록해야 합니다. 파일 업로드나 외부 다운로드는 제공하지 않습니다.</p>
        <Table columns={['Driver', 'DB 종류', 'Class', '파일', 'SHA-256', '상태']}>
          {drivers?.map(driver => <tr key={driver.id}>
            <td>{driver.name} · {driver.version}</td><td>{driver.database_type}</td>
            <td>{driver.driver_class}</td><td>{driver.jar}</td><td><code>{driver.sha256}</code></td>
            <td><Status value={driver.status}/></td>
          </tr>)}
        </Table>
        {!drivers?.length && <p>등록된 승인 Driver가 없습니다.</p>}
      </section>
      <section className="panel connection mt-4">
        <h2><Plug size={18}/>인사 DB 연결 설정</h2>
        <p>연결 설정은 애플리케이션 DB에 저장하고 비밀번호는 서버 메모리에만 보관하며 응답이나 로그에 반환하지 않습니다. 재시작 후 비밀번호를 다시 입력해야 합니다. 이 화면에는 로그인·역할 기반 관리자 권한이 없으므로 로컬 개발 환경에서만 사용하세요.</p>
        <p>{settings.enabled
          ? '관리자가 QRM_HR_JDBC_ENABLED=1과 QRM_HR_ALLOWED_HOSTS 허용 목록으로 연결 시험을 활성화했습니다.'
          : '연결 시험은 기본 비활성화되어 있습니다. 실제 회사 DB에 연결하지 마세요.'}</p>
        <form onSubmit={save} autoComplete="off">
          <label>연동 이름<input name="name" maxLength={120} defaultValue={settings.name}/></label>
          <div className="fields">
            <label>DB 종류<select name="database_type" defaultValue={settings.database_type}>
              {['Oracle', 'Microsoft SQL Server', 'MySQL', 'MariaDB', 'PostgreSQL', 'Other']
                .map(kind => <option key={kind}>{kind}</option>)}
            </select></label>
            <label>승인 JDBC Driver<select name="driver_id" defaultValue={settings.driver_id}>
              <option value="">Driver 선택</option>
              {drivers?.filter(driver => driver.status === '승인됨').map(driver =>
                <option key={driver.id} value={driver.id}>{driver.name} · {driver.version}</option>)}
            </select></label>
          </div>
          <label>JDBC URL<input name="jdbc_url" maxLength={2048} defaultValue={settings.jdbc_url}
            placeholder="jdbc:postgresql://db.example.invalid:5432/hr?sslmode=verify-full"/></label>
          <div className="fields">
            <label>DB 사용자명<input name="username" maxLength={256} defaultValue={settings.username}/></label>
            <label>DB 비밀번호<input name="password" type="password" autoComplete="new-password"
              placeholder={settings.has_password ? '등록됨 · 비워 두면 유지' : '현재 프로세스 메모리에만 적용'}/></label>
          </div>
          {settings.has_password && <label className="check"><input type="checkbox" name="clear_password"/>
            메모리에 보관된 비밀번호 지우기</label>}
          <div className="fields">
            <label>연결·쿼리 제한 (초)<input name="timeout_seconds" type="number" min={1} max={120}
              defaultValue={settings.timeout_seconds}/></label>
            <label>최대 조회 건수<input name="max_rows" type="number" min={1} max={10000}
              defaultValue={settings.max_rows}/></label>
          </div>
          <label>인사정보 조회 SQL<textarea name="sql" rows={8} maxLength={16000}
            defaultValue={settings.sql} placeholder={'SELECT EMP_ID, EMP_NAME, DEPT_NAME, EMAIL\nFROM VW_EMPLOYEE'}/></label>
          <p>연결 시험은 관리자의 정확한 호스트 허용 목록과 일치해야 합니다. PostgreSQL은 <code>sslmode=verify-full</code>, MySQL은 <code>sslMode=VERIFY_IDENTITY</code>, SQL Server는 <code>encrypt=true;trustServerCertificate=false</code> 등 Driver별 검증 옵션이 필요합니다. 이 URL 검사는 옵션 존재만 확인하며 인증서 검증 실제 동작은 승인된 Driver와 TrustStore로 확인해야 합니다. 조회는 단일 SELECT만 허용하며 DB 권한도 읽기 전용이어야 합니다.</p>
          <Submit busy={action.busy} label="설정 적용"/>
        </form>
        <div className="flex flex-wrap gap-2 mt-4">
          <button className="btn" disabled={!settings.enabled || connectionTest.busy}
            onClick={() => connectionTest.run(async () => {
              const result = await request<{database_product: string; database_version: string; driver_version: string}>('/hr/test', 'POST', {})
              return `연결 성공 · ${result.database_product} ${result.database_version} · Driver ${result.driver_version}`
            })}><Plug size={15}/>연결 시험</button>
          <button className="btn" disabled={!settings.enabled || queryTest.busy || !settings.sql}
            onClick={() => queryTest.run(async () => {
              const result = await request<QueryResult>('/hr/query-test', 'POST', {})
              setQueryResult(result)
              return `조회 시험 완료 · ${result.count}행 · ${result.columns.length}개 컬럼`
            })}><Play size={15}/>SQL 시험</button>
        </div>
        <Feedback error={connectionTest.error || queryTest.error}
          notice={connectionTest.notice || queryTest.notice}/>
        {queryResult && <section className="mt-4">
          <h3>조회 결과 미리보기 · {queryResult.count}행</h3>
          <Table columns={queryResult.columns}>
            {queryResult.sample.map((row, i) => <tr key={i}>
              {row.map((value, j) => <td key={queryResult.columns[j]}>{value}</td>)}
            </tr>)}
          </Table>
        </section>}
      </section>
    </>}
  </div>
}
