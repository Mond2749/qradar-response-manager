import { Diagnostics } from './Diagnostics'
import { Integration } from './Integration'
import { PageTitle } from '../components/Layout'
import { Table } from '../components/Table'
import { Registry } from './Registry'
import { Catalog } from './Catalog'
import { Rules } from './Rules'
import { Responses, ResponseHistory } from './Responses'
import { Detections } from './Detections'
import { Employees } from './Employees'
import { Templates } from './Templates'
import { HrIntegration } from './HrIntegration'
import '../modules.css'
import type { MenuItem } from '../navigation'

export function ModulePage({ item }: { item: MenuItem }) {
  switch (item.path) {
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
    case '/detections': return <Detections/>
    case '/responses': return <Responses/>
    case '/history': return <ResponseHistory/>
    case '/templates/mail': return <Templates kind="mail"/>
    case '/templates/summary': return <Templates kind="summary"/>
    case '/templates/excel': return <Templates kind="excel"/>
  }
  return (
    <>
      <PageTitle title={item.label} />
      <p className="description">{item.description}</p>
      <section className="panel">
          <Table columns={item.columns ?? ['템플릿명', '버전', '적용 정책', '수정 일시']}>
            {item.path === '/delivery' ? (
              <tr><td>미설정</td><td>발송 비활성화</td></tr>
            ) : null}
          </Table>
      </section>
    </>
  )
}
