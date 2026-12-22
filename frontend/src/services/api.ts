/**
 * API client. Session tokens live only in HttpOnly cookies set by the server:
 * this code never reads or stores them. The CSRF token (not a credential) is read
 * from its cookie and echoed in the X-CSRF-Token header on state-changing calls.
 */

export class ApiError extends Error {
  status: number
  code: string
  details?: Record<string, unknown>

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

const UNSAFE = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

function readCookie(name: string): string | null {
  const match = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null
}

let csrfReady: Promise<void> | null = null
async function ensureCsrf(): Promise<void> {
  if (readCookie('corpus_csrf')) return
  csrfReady ??= fetch('/api/auth/csrf', { credentials: 'same-origin' }).then(() => undefined)
  await csrfReady
  csrfReady = null
}

// Only one refresh at a time: a refresh token is single-use, and sending it twice
// would be detected by the server as theft and end the session.
let refreshing: Promise<boolean> | null = null
async function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      await ensureCsrf()
      const r = await fetch('/api/auth/refresh', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': readCookie('corpus_csrf') ?? '' },
      })
      return r.ok
    } catch {
      return false
    } finally {
      setTimeout(() => (refreshing = null), 0)
    }
  })()
  return refreshing
}

type Options = { method?: string; body?: unknown; retry?: boolean; signal?: AbortSignal; accept?: string }

/** Low-level request with CSRF, JSON or FormData bodies, and one transparent session refresh. */
export async function request(path: string, { method = 'GET', body, retry = true, signal, accept }: Options = {}): Promise<Response> {
  const headers: Record<string, string> = { Accept: accept ?? 'application/json' }
  const isForm = body instanceof FormData
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json'
  if (UNSAFE.has(method)) {
    await ensureCsrf()
    headers['X-CSRF-Token'] = readCookie('corpus_csrf') ?? ''
  }

  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers,
      credentials: 'same-origin',
      signal,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'network_error', 'No hay conexión con el servidor.')
  }

  const isAuthCall = path.startsWith('/api/auth/')
  if (res.status === 401 && retry && !isAuthCall) {
    if (await refreshSession()) return request(path, { method, body, retry: false, signal, accept })
    window.dispatchEvent(new CustomEvent('corpus:session-expired'))
  }

  if (!res.ok) {
    let payload: { error?: { code?: string; message?: string; details?: Record<string, unknown> } } = {}
    try {
      payload = await res.json()
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(
      res.status,
      payload.error?.code ?? 'http_error',
      payload.error?.message ?? 'Ocurrió un error inesperado.',
      payload.error?.details,
    )
  }
  return res
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const res = await request(path, options)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Downloads through fetch (so an expired session is refreshed) and saves with the given name. */
export async function download(path: string, filename: string, post?: { body: unknown }): Promise<void> {
  const res = await request(path, post ? { method: 'POST', body: post.body, accept: '*/*' } : { accept: '*/*' })
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** Reads a text/event-stream response and calls onEvent for every complete event. */
export async function readEvents(res: Response, onEvent: (event: string, data: unknown) => void): Promise<void> {
  if (!res.body) return
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      let event = 'message'
      const data: string[] = []
      for (const line of raw.split('\n')) {
        if (line.startsWith('event: ')) event = line.slice(7)
        else if (line.startsWith('data: ')) data.push(line.slice(6))
      }
      if (data.length) onEvent(event, JSON.parse(data.join('\n')))
    }
  }
}
