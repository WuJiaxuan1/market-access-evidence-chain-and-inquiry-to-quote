let csrfToken = sessionStorage.getItem('csrfToken') || ''

export class ApiError extends Error {
  status: number
  payload: any
  constructor(message: string, status: number, payload: any) {
    super(message)
    this.status = status
    this.payload = payload
  }
}

function remember(token?: string) {
  if (token) {
    csrfToken = token
    sessionStorage.setItem('csrfToken', token)
  }
}

export function clearToken() {
  csrfToken = ''
  sessionStorage.removeItem('csrfToken')
}

async function request(path: string, options: RequestInit = {}) {
  const method = (options.method || 'GET').toUpperCase()
  const headers: Record<string, string> = { ...((options.headers as Record<string, string>) || {}) }
  if (!(options.body instanceof FormData) && !headers['Content-Type']) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfToken) headers['X-CSRFToken'] = csrfToken
  const response = await fetch('/api/v1/' + path, { ...options, method, headers, credentials: 'same-origin' })
  const type = response.headers.get('content-type') || ''
  const data = type.includes('json') ? await response.json() : await response.blob()
  if (data && typeof data === 'object' && 'csrfToken' in data) remember(data.csrfToken)
  if (!response.ok) {
    const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : '请求失败'
    throw new ApiError(detail, response.status, data)
  }
  return data
}

export function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  return request(path, options)
}

export function post<T = any>(path: string, body: any = {}): Promise<T> {
  return request(path, { method: 'POST', body: JSON.stringify(body) })
}

export function upload<T = any>(path: string, body: FormData): Promise<T> {
  return request(path, { method: 'POST', body })
}

export async function download(path: string, filename: string) {
  const blob: Blob = await request(path)
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

export function message(error: unknown): string {
  if (error instanceof ApiError) {
    const blockers = error.payload?.blockers
    if (Array.isArray(blockers) && blockers.length) return `${error.message}：${blockers.join('；')}`
    return error.message
  }
  return error instanceof Error ? error.message : String(error)
}
