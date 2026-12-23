export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export function detailMessage(body: unknown, fallback: string): string {
  if (typeof body === 'object' && body && 'detail' in body) {
    const detail = body.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) return detail.map(item => item.msg ?? JSON.stringify(item)).join('；')
  }
  return fallback
}

export async function fetchRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers: { ...(init.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...init.headers },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, '无法连接 API，请检查后端服务或切换 Mock 模式。')
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    throw new ApiError(response.status, detailMessage(body, `请求失败（${response.status}）`))
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function queryString(filters: object): string {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== '' && value !== undefined && value !== null) params.set(key, String(value))
  })
  const query = params.toString()
  return query ? `?${query}` : ''
}

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = filename; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
