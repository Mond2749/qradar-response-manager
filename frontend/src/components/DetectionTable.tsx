import { Link } from 'react-router-dom'
import type { Offense } from '../api/types'
import { Status } from './Controls'
import { Table } from './Table'

export function DetectionTable({ rows }: { rows: Offense[] }) {
  return (
    <Table columns={['Offense', '탐지 일시 (KST)', '시스템', '탐지 정책', '소명 건수', '탐지 처리 상태']}>
      {rows.map(row => <tr key={row.id}>
        <td><Link className="text-link" to={'/detections?offense=' + row.id}>#{row.id}</Link></td>
        <td className="timestamp">{new Date(row.detected_at).toLocaleString('sv-SE',{timeZone:'Asia/Seoul'})}</td>
        <td>{row.service || '—'}</td>
        <td className="font-medium">{row.policy || '—'}</td>
        <td>{row.count}건</td>
        <td><Status value={row.status}/></td>
      </tr>)}
    </Table>
  )
}
