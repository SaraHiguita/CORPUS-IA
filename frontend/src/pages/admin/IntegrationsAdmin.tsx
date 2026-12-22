import { useState } from 'react'
import { Badge, Button, Card, CopyButton, ErrorState, Field, FormError, LoadingRows } from '../../components/ui'
import { useAuth } from '../../context/auth'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { AdminConnector } from '../../types/api'
import { connectorErrorLabel, formatDateTime } from '../../utils/format'

function proof(c: AdminConnector): { tone: 'good' | 'warn' | 'bad' | 'neutral'; text: string } {
  if (c.last_success_at) return { tone: 'good', text: `Importación real correcta el ${formatDateTime(c.last_success_at)}` }
  if (c.last_check_ok) return { tone: 'good', text: `Comprobada con la plataforma el ${formatDateTime(c.last_check_at)}` }
  if (c.last_check_ok === false) return { tone: 'bad', text: `La última comprobación falló: ${connectorErrorLabel(c.last_error_code)}` }
  return { tone: 'warn', text: 'Sin prueba real con la plataforma' }
}

function ConnectorCard({ c, onSaved }: { c: AdminConnector; onSaved: (c: AdminConnector) => void }) {
  const toast = useToast()
  const { can } = useAuth()
  const [clientId, setClientId] = useState(c.client_id ?? '')
  const [secret, setSecret] = useState('')
  const [tenant, setTenant] = useState(c.tenant ?? '')
  const [recordings, setRecordings] = useState(c.import_recordings)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const p = proof(c)
  const appChanged = clientId.trim() !== (c.client_id ?? '') || !!secret || (c.provider === 'teams' && tenant.trim() !== (c.tenant ?? ''))
    || (c.provider === 'teams' && recordings !== c.import_recordings)

  async function patch(body: Record<string, unknown>, label: string, done: string) {
    if (c.active_connections > 0 && 'client_id' in body && appChanged &&
      !window.confirm(`Cambiar la aplicación desconectará a las ${c.active_connections} personas conectadas; deberán autorizar de nuevo. ¿Continuar?`)) return
    setBusy(label)
    setError(null)
    try {
      const saved = await api<AdminConnector>(`/api/admin/connectors/${c.provider}`, { method: 'PATCH', body })
      onSaved(saved)
      setSecret('')
      toast('success', done)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  async function check() {
    setBusy('check')
    setError(null)
    try {
      const r = await api<{ account: string; meetings: number }>(`/api/admin/connectors/${c.provider}/check`, { method: 'POST' })
      toast('success', `Conexión comprobada con ${r.account}: ${r.meetings} reuniones con contenido en los últimos 7 días.`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
      const list = await api<AdminConnector[]>('/api/admin/connectors')
      const fresh = list.find((x) => x.provider === c.provider)
      if (fresh) onSaved(fresh)
    }
  }

  return (
    <Card title={c.name} action={
      <span className="flex flex-wrap gap-2">
        <Badge tone={c.enabled ? 'good' : 'neutral'}>{c.enabled ? 'Activada' : c.configured ? 'Configurada, inactiva' : 'Sin configurar'}</Badge>
        <Badge tone={p.tone}>{p.tone === 'good' ? 'Probada' : p.tone === 'bad' ? 'Con errores' : 'Sin verificar'}</Badge>
      </span>
    }>
      <div className="flex flex-col gap-5 text-sm">
        <p className={p.tone === 'bad' ? 'text-coral-ink' : 'text-tx-2'}>{p.text}. {c.active_connections} personas conectadas.</p>

        <details className="rounded-2xl border border-line px-4 py-3 text-[13px] text-tx-2">
          <summary className="cursor-pointer font-medium text-ink">Cómo registrar la aplicación en {c.name}</summary>
          <dl className="mt-3 grid gap-2">
            <div><dt className="font-medium text-ink">Dónde</dt><dd>{c.setup.portal}</dd></div>
            <div><dt className="font-medium text-ink">Tipo</dt><dd>{c.setup.app_type}</dd></div>
            <div><dt className="font-medium text-ink">Permisos</dt><dd>{c.setup.permission_type}<ul className="mt-1 list-disc pl-5">{c.setup.permissions.map((x) => <li key={x}>{x}</li>)}</ul></dd></div>
            <div>
              <dt className="font-medium text-ink">Dirección de retorno (redirect URI)</dt>
              <dd className="flex flex-wrap items-center gap-2"><code className="font-mono break-all">{c.redirect_uri}</code><CopyButton value={c.redirect_uri} /></dd>
            </div>
            <div><dt className="font-medium text-ink">Requisitos</dt><dd><ul className="list-disc pl-5">{c.setup.notes.map((x) => <li key={x}>{x}</li>)}</ul></dd></div>
            <div><dt className="font-medium text-ink">Tiempo real</dt><dd>{c.capabilities.live_reason}</dd></div>
          </dl>
        </details>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field id={`ic-${c.provider}-id`} label="Identificador de la aplicación (client ID)" maxLength={200} autoComplete="off"
            value={clientId} onChange={(e) => setClientId(e.target.value)} />
          <Field id={`ic-${c.provider}-secret`} label="Secreto de la aplicación" type="password" maxLength={500} autoComplete="new-password"
            value={secret} onChange={(e) => setSecret(e.target.value)}
            hint={c.has_secret ? 'Guardado y cifrado. Escriba uno nuevo solo para reemplazarlo; nunca se vuelve a mostrar.' : 'Se guarda cifrado y nunca se vuelve a mostrar.'} />
          {c.provider === 'teams' && (
            <Field id="ic-teams-tenant" label="Inquilino de Microsoft 365" maxLength={100} value={tenant} onChange={(e) => setTenant(e.target.value)}
              hint="Identificador (GUID) o dominio, por ejemplo empresa.onmicrosoft.com." />
          )}
        </div>
        {c.capabilities.recording ? (
          <label className="flex items-start gap-3">
            <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={recordings} onChange={(e) => setRecordings(e.target.checked)} />
            <span>
              <span className="block font-medium">Permitir importar grabaciones</span>
              <span className="block text-[13px] text-tx-3">Desactivado: solo transcripciones. Las grabaciones siguen la política de conservación de Reuniones.
                {c.provider === 'teams' && ' En Teams pide además el permiso OnlineMeetingRecording.Read.All.'}</span>
            </span>
          </label>
        ) : <p className="text-[13px] text-tx-3">Grabaciones: {c.capabilities.recording_reason}</p>}

        <FormError message={error} />
        <div className="flex flex-wrap gap-2">
          <Button loading={busy === 'save'} disabled={!!busy || (!appChanged && recordings === c.import_recordings)}
            onClick={() => patch({ client_id: clientId.trim(), ...(secret ? { client_secret: secret } : {}),
              ...(c.provider === 'teams' ? { tenant: tenant.trim() } : {}), ...(c.capabilities.recording ? { import_recordings: recordings } : {}) },
            'save', 'Configuración guardada.')}>Guardar</Button>
          {c.enabled
            ? <Button variant="secondary" loading={busy === 'toggle'} disabled={!!busy} onClick={() => patch({ enabled: false }, 'toggle', 'Integración desactivada.')}>Desactivar</Button>
            : <Button variant="secondary" loading={busy === 'toggle'} disabled={!!busy || !c.configured} onClick={() => patch({ enabled: true }, 'toggle', 'Integración activada.')}>Activar</Button>}
          {c.enabled && can('meetings:use') && (
            <Button variant="ghost" loading={busy === 'check'} disabled={!!busy} onClick={check}
              title="Usa su propia cuenta conectada (Reuniones › Nueva reunión › Conectar reunión virtual)">Comprobar con mi cuenta</Button>
          )}
          {c.has_secret && (
            <Button variant="ghost" disabled={!!busy} onClick={() => {
              if (window.confirm('¿Eliminar el secreto? La integración se desactivará y todas las personas quedarán desconectadas.'))
                void patch({ clear_secret: true }, 'clear', 'Secreto eliminado.')
            }}>Eliminar secreto</Button>
          )}
        </div>
      </div>
    </Card>
  )
}

export function IntegrationsAdminTab() {
  const list = useApi<AdminConnector[]>('/api/admin/connectors')
  if (list.loading) return <LoadingRows rows={6} />
  if (list.error) return <ErrorState message={list.error} onRetry={list.reload} />
  return (
    <div className="flex flex-col gap-6">
      <div className="rounded-2xl border border-line bg-surface px-5 py-4 text-sm text-tx-2">
        <p>
          Cada integración usa una aplicación registrada por su organización en la plataforma y permisos <strong>delegados de solo lectura</strong>: cada
          persona autoriza su propia cuenta y CORPUS AI solo ve lo que esa cuenta puede ver. No se guardan contraseñas de cuentas ni de reuniones.
        </p>
        <p className="mt-2">
          Una integración figura como <strong>probada</strong> solo después de una llamada real exitosa a la plataforma (comprobación o importación).
        </p>
      </div>
      {list.data!.map((c) => (
        <ConnectorCard key={`${c.provider}-${c.updated_at ?? ''}-${c.last_check_at ?? ''}`} c={c}
          onSaved={(saved) => list.setData(list.data!.map((x) => (x.provider === saved.provider ? saved : x)))} />
      ))}
    </div>
  )
}
