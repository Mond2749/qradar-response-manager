const baseUrl = '/api/v1'

export async function request<T = unknown>(path: string, method = 'GET', data?: unknown, signal?: AbortSignal): Promise<T> {
  const timeout = AbortSignal.timeout(path === '/health' ? 5000
    : ['/integration/', '/sync/', '/rc2/'].some(prefix=>path.startsWith(prefix)) ? 220000
      : path.startsWith('/hr/') ? 130000 : 30000)
  const multipart = data instanceof FormData
  const response = await fetch(baseUrl + path, {
    method,
    headers: { 'X-QRM':'1', ...(!multipart && data ? { 'Content-Type': 'application/json' } : {}) },
    body: multipart ? data : JSON.stringify(data),
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
  }).catch(error=>{
    if (!signal?.aborted) window.dispatchEvent(new Event('qrm-fetch-error'))
    throw error
  })
  if(response.status===401 && !path.startsWith('/access/')) location.reload()
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    const detail = Array.isArray(error?.detail)
      ? '입력한 값의 형식과 허용 범위를 확인하세요.'
      : error?.detail || `API 요청 실패 (${response.status})`
    const traceId = response.headers.get('X-Request-ID')
    throw new Error(traceId ? `${detail} · Trace ID ${traceId}` : detail)
  }
  return response.json()
}

export async function checkHealth(signal: AbortSignal) {
  const data = await request('/health', 'GET', undefined, signal)
  return typeof data === 'object' && data !== null && 'status' in data && data.status === 'ok'
}

export async function downloadFile(path: string, filename: string, data?:unknown) {
  const response = await fetch(baseUrl + path, {cache:'no-store',signal:AbortSignal.timeout(30000),method:data?'POST':'GET',headers:data?{'Content-Type':'application/json','X-QRM':'1'}:{},body:data?JSON.stringify(data):undefined}).catch(error => {
    window.dispatchEvent(new Event('qrm-fetch-error'))
    throw error
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail || `파일 요청 실패 (${response.status})`)
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}
