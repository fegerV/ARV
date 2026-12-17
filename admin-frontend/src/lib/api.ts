export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public payload?: unknown,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

function cookie(name: string): string {
  const prefix = `${name}=`
  const value = document.cookie.split('; ').find((part) => part.startsWith(prefix))
  return value ? decodeURIComponent(value.slice(prefix.length)) : ''
}

export function errorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback
  const detail = (payload as { detail?: unknown }).detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && 'detail' in detail) {
    const nested = (detail as { detail?: unknown }).detail
    if (typeof nested === 'string') return nested
  }
  if (Array.isArray(detail)) {
    return detail.map((item) => (typeof item === 'object' && item && 'msg' in item ? String(item.msg) : '')).filter(Boolean).join('; ')
  }
  return fallback
}

export function networkErrorMessage(online: boolean): string {
  return online ? 'Сервер не отвечает. Повторите попытку.' : 'Нет подключения к интернету.'
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  const method = (options.method || 'GET').toUpperCase()
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    const token = cookie('csrf_token')
    if (token) headers.set('X-CSRF-Token', token)
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  headers.set('Accept', 'application/json')

  let response: Response
  try {
    response = await fetch(path, {
      ...options,
      headers,
      credentials: 'same-origin',
    })
  } catch (error) {
    throw new ApiError(
      networkErrorMessage(navigator.onLine),
      0,
      error,
    )
  }

  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type') || ''
  const payload: unknown = contentType.includes('application/json')
    ? await response.json().catch(() => null)
    : await response.text().catch(() => '')

  if (!response.ok) {
    if (response.status === 401 && !path.includes('/api/auth/logout')) {
      const next = encodeURIComponent(`${window.location.pathname}${window.location.search}`)
      window.location.assign(`/admin/login?next=${next}`)
    }
    throw new ApiError(errorMessage(payload, response.statusText || 'Ошибка запроса'), response.status, payload)
  }
  return payload as T
}

export function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const value = new URLSearchParams()
  Object.entries(params).forEach(([key, item]) => {
    if (item !== undefined && item !== null && item !== '') value.set(key, String(item))
  })
  const result = value.toString()
  return result ? `?${result}` : ''
}

export function upload<T>(
  path: string,
  method: string,
  data: FormData,
  onProgress: (percent: number, received?: number, total?: number) => void,
  timeoutMs = 120_000,
  idempotencyKey?: string,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(method, path)
    xhr.withCredentials = true
    xhr.timeout = timeoutMs
    xhr.setRequestHeader('Accept', 'application/json')
    if (idempotencyKey) xhr.setRequestHeader('Idempotency-Key', idempotencyKey)
    const token = cookie('csrf_token')
    if (token) xhr.setRequestHeader('X-CSRF-Token', token)
    xhr.upload.addEventListener('progress', (event) => {
      onProgress(event.lengthComputable ? Math.round((event.loaded / event.total) * 100) : 0,
        event.loaded, event.lengthComputable ? event.total : undefined)
    })
    xhr.addEventListener('load', () => {
      let payload: unknown = null
      try {
        payload = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch {
        payload = xhr.responseText
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(payload as T)
      else reject(new ApiError(errorMessage(payload, xhr.statusText || 'Ошибка загрузки'), xhr.status, payload))
    })
    xhr.addEventListener('error', () => reject(new ApiError('Сетевой сбой при загрузке', 0)))
    xhr.addEventListener('abort', () => reject(new ApiError('Загрузка отменена', 0)))
    xhr.addEventListener('timeout', () => reject(new ApiError('Истекло время ожидания загрузки. Повторите попытку.', 0)))
    xhr.send(data)
  })
}
