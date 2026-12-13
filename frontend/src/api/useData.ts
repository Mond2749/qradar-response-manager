import { useEffect, useState } from 'react'
import { request } from './client'

export function useData<T>(path: string, revision = 0): { data?: T; error?: string } {
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>()
  const key = path + ':' + revision
  useEffect(() => {
    const controller = new AbortController()
    request<T>(path, 'GET', undefined, controller.signal).then(data => {
      if (!controller.signal.aborted) setResult({ key, data })
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ key, error: error.message })
    })
    return () => controller.abort()
  }, [path, key])
  return result?.key === key ? result : {}
}

export function useAction() {
  const [revision, refresh] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function run(action: () => Promise<string>) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      setNotice(await action())
      refresh(value => value + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : '처리하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }
  return { revision, busy, error, notice, run, clear: () => { setError(''); setNotice('') } }
}
