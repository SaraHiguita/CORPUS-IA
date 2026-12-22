import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, ApiError } from '../services/api'
import type { Me } from '../types/api'

/**
 * Holds the profile returned by /api/me. Permissions here only decide what to *show*;
 * the backend re-checks every permission on every request.
 */
interface AuthState {
  me: Me | null
  loading: boolean
  reload: () => Promise<Me | null>
  logout: () => Promise<void>
  can: (perm: string) => boolean
}

const AuthCtx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)

  const reload = useCallback(async () => {
    try {
      const m = await api<Me>('/api/me')
      setMe(m)
      return m
    } catch (e) {
      if (!(e instanceof ApiError) || e.status === 401) setMe(null)
      if (e instanceof ApiError && e.status !== 401) throw e
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  const logout = useCallback(async () => {
    try {
      await api('/api/auth/logout', { method: 'POST' })
    } finally {
      setMe(null)
    }
  }, [])

  useEffect(() => {
    reload().catch(() => setMe(null))
    const onExpired = () => setMe(null)
    window.addEventListener('corpus:session-expired', onExpired)
    return () => window.removeEventListener('corpus:session-expired', onExpired)
  }, [reload])

  const can = useCallback((perm: string) => !!me?.permissions.includes(perm), [me])

  return <AuthCtx.Provider value={{ me, loading, reload, logout, can }}>{children}</AuthCtx.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthCtx)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}
