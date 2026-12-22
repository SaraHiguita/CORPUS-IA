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

type Options = { method?: string; body?: unknown; retry?: boolean }

export async function api<T>(path: string, { method = 'GET', body, retry = true }: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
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
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'No hay conexión con el servidor.')
  }

  const isAuthCall = path.startsWith('/api/auth/')
  if (res.status === 401 && retry && !isAuthCall) {
    if (await refreshSession()) return api<T>(path, { method, body, retry: false })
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
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}
