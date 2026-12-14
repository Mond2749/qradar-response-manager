import { Account, Environment, Role } from '../Gate'
import { useContext, useEffect, useState } from 'react'
import { ChevronRight, FlaskConical, Moon, PanelLeft, Sun, UserRound, X } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { groups, secondary } from '../navigation'
import { ApiStatus } from './ApiStatus'
import { version } from '../../package.json'

export function Layout() {
  const { pathname } = useLocation()
  const role=useContext(Role)
  const menu=groups.map(group=>({...group,items:group.items.filter(({path})=>{
    if (role==='viewer') return ['/', '/status'].includes(path)
    if (role==='operator') return !['/operations','/jobs','/accounts','/audit','/diagnostics','/backup','/schedule','/hr-integration','/integrations'].includes(path)
    return true
  })})).filter(g=>g.items.length)
  const [dark, setDark] = useState(() => localStorage.getItem('theme') === 'dark')
  const [compact, setCompact] = useState(() => localStorage.getItem('compact') === 'true')
  const [drawer, setDrawer] = useState(false)
  const child = secondary.find(item=>item.path===pathname)
  const group = groups.find(g => g.items.some(item => item.path === (child?.parent ?? pathname)))
  const current = child ?? group?.items.find(item => item.path === pathname)
  const themeLabel = dark ? '밝은 테마로 전환' : '어두운 테마로 전환'

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('theme', dark ? 'dark' : 'light')
  }, [dark])

  useEffect(() => {
    localStorage.setItem('compact', String(compact))
  }, [compact])

  useEffect(() => {
    document.title = `${current?.label ?? '대시보드'} · QRadar Response Manager`
    setDrawer(false)
    window.scrollTo(0, 0)
    document.querySelector('nav a.active')?.scrollIntoView({block:'nearest'})
  }, [current])

  function toggleMenu() {
    if (window.matchMedia('(max-width: 800px)').matches) setDrawer(!drawer)
    else setCompact(!compact)
  }

  return (
    <div className={`shell ${compact ? 'compact' : ''} ${drawer ? 'drawer' : ''}`}
      onKeyDown={event => { if (event.key === 'Escape') setDrawer(false) }}>
      {drawer && <button className="backdrop" aria-label="메뉴 닫기" onClick={() => setDrawer(false)} />}
      <aside id="sidebar">
        <div className="brand">
          <Link to="/" aria-label="QRadar Response Manager" className="flex items-center gap-2.5">
            <img src="/mark.svg" alt="" width="33" />
            <span>QRadar<small>Response Manager</small><small className="release">v{version}</small></span>
          </Link>
          <button className="icon-button mobile-close" aria-label="사이드바 닫기" onClick={toggleMenu}><X /></button>
        </div>
        <nav aria-label="주 메뉴">
          {menu.map(({ title, items }) =>
            <section key={title}>
              <h2>{title}</h2>
              {items.map(({ icon: Icon, path, label }) =>
                <NavLink end className={({isActive}) => isActive || child?.parent===path ? 'active' : ''} key={path} to={path} title={label} aria-label={label} onClick={() => setDrawer(false)}>
                  <Icon size={18} /><span>{label}</span>
                </NavLink>
              )}
            </section>
          )}
        </nav>
      </aside>
      <div className="workspace">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <button className="icon-button" onClick={toggleMenu} aria-controls="sidebar" aria-label="사이드바 전환" title="사이드바 전환">
              <PanelLeft size={20} />
            </button>
            <span className="divider" />
            <span className="crumb">{group?.title}</span><ChevronRight className="crumb" size={14} />
            <strong>{current?.label}</strong>
          </div>
          <div className="flex items-center gap-3">
            <ApiStatus />
            <span className="divider" />
            <button className="icon-button" onClick={() => setDark(!dark)} aria-label={themeLabel} title={themeLabel}>
              {dark ? <Sun size={20} /> : <Moon size={19} />}
            </button>
            <Account.Consumer>{menu=>menu ?? <div className="profile"><span><UserRound size={17} /></span>보안 담당자</div>}</Account.Consumer>
          </div>
        </header>
        <main><Outlet /></main>
      </div>
    </div>
  )
}

export function PageTitle({ title, children }: { title: string; children?: React.ReactNode }) {
  const environment = useContext(Environment)
  return (
    <div className="page-heading flex items-center justify-between gap-3 flex-wrap">
      <div className="flex items-center gap-3">
        <h1>{title}</h1>
        <span className="mock"><FlaskConical size={13}  />{environment==='production'?'실제 운영':environment==='validation'?'사내 검증':'가상 데이터'}</span>
      </div>
      {children}
    </div>
  )
}
