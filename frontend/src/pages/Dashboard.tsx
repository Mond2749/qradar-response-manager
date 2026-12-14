import { Role } from "../Gate"
import { useContext, useState } from 'react'
import { CalendarDays, ChevronDown, ChevronRight, CircleCheck, Clock3, Inbox, ListChecks, MessageSquareText, Percent, RefreshCw, Search, ShieldOff, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DetectionTable } from '../components/DetectionTable'
import { PageTitle } from '../components/Layout'
import { useData } from '../api/useData'
import type { Offense, ProgressStats, Service } from '../api/types'
import { Feedback } from '../components/Controls'

function sum(values: number[]) {
  return values.reduce((a, b) => a + b, 0)
}

function Metrics({ stats }: {stats: ProgressStats}) {
  const { counts } = stats
  const viewer=useContext(Role)==='viewer'
  const metrics = [
    { label: '전체 소명 대상 건수', value: stats.total, icon: Users, tone: 'total', filter: '' },
    { label: '미완료 건수', value: stats.unfinished, icon: Inbox, tone: 'waiting', filter: '미완료' },
    { label: '소명 완료율', value: stats.completion_rate, icon: Percent, tone: 'done', filter: '소명 완료' },
    { label: '소명 완료', value: counts['소명 완료'], icon: CircleCheck, tone: 'done' },
    { label: '소명 제외', value: counts['소명 제외'], icon: ShieldOff, tone: 'excluded' },
    { label: '소명 대기', value: counts['소명 대기'], icon: Clock3, tone: 'waiting' },
    { label: '소명 진행 중', value: counts['소명 진행 중'], icon: ListChecks, tone: 'total' },
    { label: '회신 완료', value: counts['회신 완료'], icon: MessageSquareText, tone: 'active' },
    { label: '검토 중', value: counts['검토 중'], icon: Search, tone: 'active' },
    { label: '재소명 요청', value: counts['재소명 요청'], icon: RefreshCw, tone: 'retry' },
  ]
  return <section aria-label="소명 진행 현황" className="metrics case-metrics">
    {metrics.map(({label, value, icon: Icon, tone, filter = label}) =>
      <Link className={'panel metric ' + tone} key={label} aria-disabled={viewer} tabIndex={viewer?-1:0}
        onClick={e=>{if(viewer)e.preventDefault()}} to={viewer?'/' : filter ? '/reviews/all?progress=' + encodeURIComponent(filter) : '/reviews/all'}>
        <div className="flex items-center gap-2"><span className="tile"><Icon size={17}/></span><h2>{label}</h2></div>
        <p><strong>{value.toLocaleString('ko-KR')}</strong>{label === '소명 완료율' ? '%' : '건'}</p>
      </Link>)}
  </section>
}

function dayKey(date: Date) {
  return date.toLocaleDateString('sv-SE', {timeZone:'Asia/Seoul'})
}

function Trend({ data, dates }: { data: number[]; dates:string[] }) {
  const [selected, setSelected] = useState<number | null>(null)
  const tick = Math.max(1, Math.ceil(Math.max(...data) / 4))
  const values = data.map((value, i) => ({
    value, day: dates[i].slice(5).replace('-', '/'), x: 100 * i / (data.length - 1), y: 100 - value * 25 / tick,
  }))
  const points = values.map(({ x, y }) => `${x},${y}`).join(' ')
  return (
    <section className="panel chart">
      <div className="panel-title"><h2>일별 탐지 추이</h2><span className="unit">단위 · 건</span></div>
      <div className="plot">
        {[4,3,2,1,0].map(n => n * tick).map((tick, i) =>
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

function ServiceChart({ rows }: { rows: Offense[] }) {
  const systems = useData<Service[]>('/services')
  const names = new Map(systems.data?.map(s => [s.id, s.name]))
  const totals = new Map<string, number>()
  for (const row of rows) {
    const key = (row.service_id && names.get(row.service_id)) || row.service || '미분류'
    totals.set(key, (totals.get(key) ?? 0) + 1)
  }
  const palette = ['#4169ef','#8064e8','#18b5ac','#f5ab44','#8293ae']
  const services = [...totals.keys()].map((name,i) => ({name, color:palette[i % palette.length]}))
  const counts = [...totals.values()]
  const total = rows.length
  return (
    <section className="panel chart">
      <div className="panel-title"><h2>시스템별 탐지 현황</h2></div>
      <div className="distribution">
        <div className="donut">
          <svg viewBox="0 0 120 120" aria-hidden="true">
            {services.map(({ name, color }, i) =>
              <circle key={name} cx="60" cy="60" r="51" fill="none" stroke={color}
                strokeWidth="16" pathLength="100" transform="rotate(-90 60 60)"
                strokeDasharray={`${Math.max(.05, counts[i] * 100 / total - 0.65)} 100`}
                strokeDashoffset={-sum(counts.slice(0, i)) * 100 / total} />)}
          </svg>
          <div>전체<strong>{total}</strong></div>
        </div>
        <ul>
          {!total && <li>탐지 내역 없음</li>}
          {services.map(({ name, color }, i) =>
            <li key={name}><i style={{ background: color }} />{name}<strong>{counts[i]}건</strong></li>)}
        </ul>
      </div>
    </section>
  )
}

export function Dashboard() {
  const viewer=useContext(Role)==='viewer'
  const stats = useData<ProgressStats>('/subjects/stats')
  return <div className="dashboard">
    <PageTitle title="소명 업무 현황"/>
    <Feedback error={stats.error}/>
    <div className="flex gap-2 items-center flex-wrap">
      <h2>소명 진행 현황</h2><span className="unit">전체 기간 · 미완료와 완료율 계산에서 소명 제외 건을 뺍니다.</span>
    </div>
    {stats.data && <Metrics stats={stats.data}/>}
    {viewer?<p className="feedback">조회 전용 계정에서는 업무 현황과 서비스 상태를 확인할 수 있습니다.</p>:<RecentActivity/>}
  </div>
}

function RecentActivity(){
  const [days, setDays] = useState(7)
  const offenses = useData<Offense[]>('/offenses')
  const dates = Array.from({length:days}, (_,i) => dayKey(new Date(Date.now() - (days - 1 - i) * 86400000)))
  const data = dates.map(() => 0)
  const active = (offenses.data ?? []).filter(row => {
    const index = dates.indexOf(dayKey(new Date(row.detected_at)))
    if (index < 0) return false
    data[index]++
    return true
  })
  return (
    <>
      <Feedback error={offenses.error}/>
      <div className="flex justify-between items-center">
        <h2>탐지 현황</h2>
        <label className="period">
          <CalendarDays size={16} />
          <select aria-label="조회 기간" value={days} onChange={event => setDays(Number(event.target.value))}>
            <option value={7}>최근 7일</option>
            <option value={14}>최근 14일</option>
          </select>
          <ChevronDown size={15} />
        </label>
      </div>
      <div className="charts">
        <Trend data={data} dates={dates} />
        <ServiceChart rows={active} />
      </div>
      <section className="panel">
        <div className="panel-title">
          <h2>최근 탐지 내역</h2>
          <Link to="/detections">전체 보기 <ChevronRight size={15} /></Link>
        </div>
        <DetectionTable rows={active.slice(0,5)} />
      </section>
    </>
  )
}
