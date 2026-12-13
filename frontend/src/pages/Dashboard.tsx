import { useState } from 'react'
import { CalendarDays, ChevronDown, ChevronRight, CircleCheck, Clock3, Loader, Radar } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DetectionTable } from '../components/DetectionTable'
import { PageTitle } from '../components/Layout'
import { dayLabel, samples, services } from '../demo'

function sum(values: number[]) {
  return values.reduce((a, b) => a + b, 0)
}

function Metrics({ days }: { days: number }) {
  const { total, waiting, active } = samples
  const done = total.map((value, i) => value - waiting[i] - active[i])
  const metrics = [
    { label: '전체 탐지', values: total, icon: Radar, tone: 'total' },
    { label: '소명 대기', values: waiting, icon: Clock3, tone: 'waiting' },
    { label: '소명 진행 중', values: active, icon: Loader, tone: 'active' },
    { label: '소명 완료', values: done, icon: CircleCheck, tone: 'done' },
  ]
  return (
    <section aria-label="탐지 요약" className="metrics">
      {metrics.map(({ label, icon: Icon, tone, values }) => {
        const data = values.slice(-days)
        const points = data.map((value, i) =>
          `${i * 92 / (days - 1)},${34 - value / Math.max(...data) * 32}`).join(' ')
        return (
          <article key={label} className={`panel metric ${tone}`}>
            <div className="flex items-center gap-2.5">
              <span className="tile"><Icon size={18} /></span>
              <h2>{label}</h2>
            </div>
            <div className="flex items-end justify-between gap-2">
              <p><strong>{sum(data)}</strong>건</p>
              <svg viewBox="-2 0 96 36" aria-hidden="true">
                <polygon fill="currentColor" opacity=".08" points={`0,36 ${points} 92,36`} />
                <polyline points={points} stroke="currentColor" strokeWidth="2" fill="none" strokeLinejoin="round" strokeLinecap="round" />
              </svg>
            </div>
          </article>
        )
      })}
    </section>
  )
}

function Trend({ data }: { data: number[] }) {
  const [selected, setSelected] = useState<number | null>(null)
  const values = data.map((value, i) => ({
    value, day: dayLabel(data.length - i - 1), x: 100 * i / (data.length - 1), y: 100 - value * 2.5,
  }))
  const points = values.map(({ x, y }) => `${x},${y}`).join(' ')
  return (
    <section className="panel chart">
      <div className="panel-title"><h2>일별 탐지 추이</h2><span className="unit">단위 · 건</span></div>
      <div className="plot">
        {[40, 30, 20, 10, 0].map((tick, i) =>
          <div key={tick} className="gridline" style={{ top: i * 25 + '%' }}><span>{tick}</span></div>)}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <polygon fill="currentColor" opacity=".07" points={`0,100 ${points} 100,100`} />
          <polyline points={points} stroke="currentColor" fill="none" strokeWidth="2.6"
            strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        </svg>
        {values.map(({ value, day, x, y }, i) =>
          <div className="marker" key={day} style={{ left: x + '%', top: y + '%' }}
            tabIndex={0} aria-label={`${day} 탐지 ${value}건`}
            onFocus={() => setSelected(i)} onBlur={() => setSelected(null)}
            onMouseEnter={() => setSelected(i)} onMouseLeave={() => setSelected(null)}>
            {selected === i && <span>{value}건</span>}
          </div>
        )}
        {values.map(({ day, x }, i) => (data.length === 7 || i % 2 === 1) &&
          <span className="day" key={day} style={{ left: x + '%' }}>{day}</span>)}
      </div>
    </section>
  )
}

function ServiceChart({ total }: { total: number }) {
  const counts = services.map(({ share }) => Math.round(share * total))
  counts[counts.length - 1] += total - sum(counts)
  return (
    <section className="panel chart">
      <div className="panel-title"><h2>서비스별 탐지 현황</h2></div>
      <div className="distribution">
        <div className="donut">
          <svg viewBox="0 0 120 120" aria-hidden="true">
            {services.map(({ name, color }, i) =>
              <circle key={name} cx="60" cy="60" r="51" fill="none" stroke={color}
                strokeWidth="16" pathLength="100" transform="rotate(-90 60 60)"
                strokeDasharray={`${counts[i] * 100 / total - 0.65} 100`}
                strokeDashoffset={-sum(counts.slice(0, i)) * 100 / total} />)}
          </svg>
          <div>전체<strong>{total}</strong></div>
        </div>
        <ul>
          {services.map(({ name, color }, i) =>
            <li key={name}><i style={{ background: color }} />{name}<strong>{counts[i]}건</strong></li>)}
        </ul>
      </div>
    </section>
  )
}

export function Dashboard() {
  const [days, setDays] = useState(7)
  const data = samples.total.slice(-days)
  return (
    <div className="dashboard">
      <PageTitle title="대시보드">
        <label className="period">
          <CalendarDays size={16} />
          <select aria-label="조회 기간" value={days} onChange={event => setDays(Number(event.target.value))}>
            <option value={7}>최근 7일</option>
            <option value={14}>최근 14일</option>
          </select>
          <ChevronDown size={15} />
        </label>
      </PageTitle>
      <Metrics days={days} />
      <div className="charts">
        <Trend data={data} />
        <ServiceChart total={sum(data)} />
      </div>
      <section className="panel">
        <div className="panel-title">
          <h2>최근 탐지 내역</h2>
          <Link to="/detections">전체 보기 <ChevronRight size={15} /></Link>
        </div>
        <DetectionTable limit={5} />
      </section>
    </div>
  )
}
