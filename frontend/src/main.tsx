import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css'
import './styles.css'
import { Layout } from './components/Layout'
import { groups } from './navigation'
import { Dashboard } from './pages/Dashboard'
import { ModulePage } from './pages/ModulePage'

function report(code: 'WEB'|'ASSET'|'CLIENT'|'FETCH') {
  void fetch('/api/v1/diagnostics/browser',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({code})}).catch(()=>{})
}
window.addEventListener('error',e=>report(e.target===window?'CLIENT':'ASSET'),true)
window.addEventListener('unhandledrejection',()=>report('CLIENT'))
window.addEventListener('qrm-fetch-error',()=>report('FETCH'))
report('WEB')

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          {groups.flatMap(group => group.items.map(item =>
            <Route key={item.path} path={item.path}
              element={item.path === '/' ? <Dashboard /> : <ModulePage item={item} />} />
          ))}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
