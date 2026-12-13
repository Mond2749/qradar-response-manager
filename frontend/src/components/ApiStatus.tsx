import { useEffect, useState } from 'react'
import { checkHealth } from '../api/client'

const labels = { checking: 'API 확인 중', online: 'API 연결됨', offline: 'API 연결 실패' }

export function ApiStatus() {
  const [status, setStatus] = useState<keyof typeof labels>('checking')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    async function update() {
      const healthy = await checkHealth(controller.signal).catch(() => false)
      if (!controller.signal.aborted) setStatus(healthy ? 'online' : 'offline')
    }
    void update()
    const timer = window.setInterval(update, 30000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [retry])

  return (
    <button className={`api-status ${status}`} aria-live="polite" title="백엔드 API 연결 다시 확인"
      onClick={() => { setStatus('checking'); setRetry(retry + 1) }}>
      <span />{labels[status]}
    </button>
  )
}
