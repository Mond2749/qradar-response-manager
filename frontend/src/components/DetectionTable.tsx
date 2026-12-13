import { dayLabel, recent } from '../demo'
import { Table } from './Table'

const badge = { '대기': 'waiting', '진행 중': 'active', '완료': 'done' }

export function DetectionTable({ limit }: { limit?: number }) {
  return (
    <Table columns={['탐지 일시', '서비스', '탐지 정책', '대상자 수', '소명 상태']}>
      {recent.slice(0, limit).map(([time, service, policy, count, status]) => (
        <tr key={time}>
          <td className="timestamp">{dayLabel(0, true)} {time}</td>
          <td>{service}</td>
          <td className="font-medium">{policy}</td>
          <td>{count}명</td>
          <td><span className={`badge ${badge[status]}`}>{status}</span></td>
        </tr>
      ))}
    </Table>
  )
}
