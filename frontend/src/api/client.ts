const baseUrl = '/api/v1'

export async function request<T = unknown>(path: string, method = 'GET', data?: unknown, signal?: AbortSignal): Promise<T> {
  const timeout = AbortSignal.timeout(path === '/health' ? 5000 : path.startsWith('/integration/') ? 220000 : 30000)
  const multipart = data instanceof FormData
  const response = await fetch(baseUrl + path, {
    method,
    headers: multipart || !data ? {} : { 'Content-Type': 'application/json' },
    body: multipart ? data : JSON.stringify(data),
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
  }).catch(error=>{
    if (!signal?.aborted) window.dispatchEvent(new Event('qrm-fetch-error'))
    throw error
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail || `API 요청 실패 (${response.status})`)
  }
  return response.json()
}

export async function checkHealth(signal: AbortSignal) {
  const data = await request('/health', 'GET', undefined, signal)
  return typeof data === 'object' && data !== null && 'status' in data && data.status === 'ok'
}
