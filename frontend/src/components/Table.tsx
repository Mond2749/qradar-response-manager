import { Inbox } from 'lucide-react'
import { Children, type ReactNode } from 'react'

export function Table({ columns, children }: { columns: ReactNode[]; children?: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left whitespace-nowrap">
        <thead><tr>{columns.map((column, i) => <th key={i} scope="col">{column}</th>)}</tr></thead>
        <tbody>{Children.toArray(children).length ? children : (
          <tr><td colSpan={columns.length} className="empty">
            <Inbox className="mx-auto mb-3" size={32} />
            표시할 데이터가 없습니다.
          </td></tr>
        )}</tbody>
      </table>
    </div>
  )
}
