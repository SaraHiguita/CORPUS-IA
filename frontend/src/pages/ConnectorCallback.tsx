import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { Button, Card, PulseMark } from '../components/ui'
import { useToast } from '../context/toast'
import { errorMessage } from '../hooks/useApi'
import { api } from '../services/api'
import { PROVIDER_LABEL } from '../utils/format'
import { RETURN_KEY } from './meetings/ConnectorImport'

/**
 * Return address of the platforms' official sign-in (/integraciones/callback). The code and the
 * state are handed to the server, which checks the state against this person and session and
 * redeems the code with PKCE; then the address is cleaned so the code does not stay in history.
 */
export default function ConnectorCallback() {
  const navigate = useNavigate()
  const toast = useToast()
  const sent = useRef(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (sent.current) return            // React may run effects twice in development: the code is single-use
    sent.current = true
    const q = new URLSearchParams(window.location.search)
    const state = q.get('state') ?? ''
    const code = q.get('code')
    const platformError = q.get('error')
    window.history.replaceState(null, '', '/integraciones/callback')
    const back = sessionStorage.getItem(RETURN_KEY) ?? '/reuniones'
    sessionStorage.removeItem(RETURN_KEY)
    const safeBack = back.startsWith('/reuniones') ? back : '/reuniones'
    api<{ provider: string; account: string | null }>('/api/connectors/oauth/complete', {
      method: 'POST', body: { state, code, error: platformError },
    }).then((r) => {
      toast('success', `Cuenta de ${PROVIDER_LABEL[r.provider] ?? r.provider} conectada${r.account ? `: ${r.account}` : ''}.`)
      navigate(safeBack, { replace: true })
    }).catch((e) => setError(errorMessage(e)))
  }, [navigate, toast])

  return (
    <div className="mx-auto max-w-lg py-10">
      <Card title="Conexión con la plataforma">
        {error ? (
          <div className="flex flex-col gap-4 text-sm">
            <p role="alert" className="text-coral-ink">{error}</p>
            <div><Button onClick={() => navigate('/reuniones', { replace: true })}>Volver a Reuniones</Button></div>
          </div>
        ) : (
          <p className="flex items-center gap-3 text-sm" role="status"><PulseMark live size={20} /> Completando la autorización…</p>
        )}
      </Card>
    </div>
  )
}
