import { useState, type FormEvent } from 'react'
import { Badge, Button, cx, EmptyState, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { Classification, Connector, ConsentScope, MeetingsStatus, Provider, RemoteArtifact, RemoteMeeting } from '../../types/api'
import { CLASSIFICATION_LABEL, CONSENT_METHOD_LABEL, connectorErrorLabel, formatDateTime, SCOPE_LABEL } from '../../utils/format'

export const RETURN_KEY = 'corpus:connector-return'

/** Starts the platform's official sign-in. The server builds the URL (state + PKCE); nothing secret is kept here. */
async function startConnect(provider: Provider) {
  const { url } = await api<{ url: string }>(`/api/connectors/${provider}/authorize`, { method: 'POST' })
  sessionStorage.setItem(RETURN_KEY, `/reuniones?conectar=${provider}`)
  window.location.assign(url)
}

function ProviderCard({ c, onPick, onChanged }: { c: Connector; onPick: () => void; onChanged: () => void }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const conn = c.connection
  const connected = conn?.status === 'active'

  async function connect() {
    setBusy(true)
    try {
      await startConnect(c.provider)
    } catch (e) {
      toast('error', errorMessage(e))
      setBusy(false)
    }
  }

  async function disconnect() {
    if (!window.confirm(`¿Desconectar su cuenta de ${c.name}? CORPUS AI borrará los permisos guardados.`)) return
    setBusy(true)
    try {
      const r = await api<{ message: string }>(`/api/connectors/${c.provider}/connection`, { method: 'DELETE' })
      toast('success', r.message)
      onChanged()
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-display text-[16px] font-semibold tracking-tight">{c.name}</span>
        {!c.available ? <Badge>No activada</Badge>
          : connected ? <Badge tone="good">Conectada</Badge>
            : conn ? <Badge tone="warn">Debe reconectar</Badge> : <Badge>Sin conectar</Badge>}
      </div>
      <ul className="flex flex-col gap-1 text-[13px] text-tx-2">
        <li>Transcripción oficial de la plataforma: {c.capabilities.transcript ? 'sí' : 'no'}</li>
        <li>Grabación: {c.import_recordings ? 'sí' : c.capabilities.recording ? 'no habilitada por su organización' : 'no disponible'}</li>
        <li>En tiempo real durante la reunión: no</li>
      </ul>
      {!c.available ? (
        <p className="text-[13px] text-tx-3">Su organización no ha activado esta integración. Un administrador puede hacerlo en Administración › Integraciones.</p>
      ) : (
        <>
          {connected && conn?.account && <p className="text-[13px] text-tx-3">Cuenta: {conn.account}</p>}
          {conn && !connected && <p className="text-[13px] text-amber">{connectorErrorLabel('reconnect_required')}</p>}
          {!c.verified && (
            <p className="text-[12px] text-tx-3">Aún no hay una conexión real comprobada con {c.name} en su organización.</p>
          )}
          <div className="mt-auto flex flex-wrap gap-2">
            {connected ? (
              <>
                <Button size="sm" onClick={onPick}>Elegir reunión</Button>
                <Button size="sm" variant="ghost" loading={busy} onClick={disconnect}>Desconectar</Button>
              </>
            ) : (
              <Button size="sm" loading={busy} onClick={connect}>{conn ? 'Volver a conectar' : 'Conectar cuenta'}</Button>
            )}
          </div>
        </>
      )}
    </div>
  )
}

function ArtifactPicker({ provider, meeting, onPick }: { provider: Provider; meeting: RemoteMeeting; onPick: (a: RemoteArtifact) => void }) {
  const path = meeting.artifacts ? null : `/api/connectors/${provider}/artifacts?ref=${encodeURIComponent(meeting.ref)}`
  const loaded = useApi<RemoteArtifact[]>(path)
  const arts = meeting.artifacts ?? loaded.data
  if (path && loaded.loading) return <LoadingRows rows={1} />
  if (path && loaded.error) return <ErrorState message={loaded.error} onRetry={loaded.reload} />
  if (!arts || arts.length === 0) {
    return <p className="text-[13px] text-tx-3">Esta reunión no tiene transcripción ni grabación disponibles en la plataforma.</p>
  }
  return (
    <div className="flex flex-wrap gap-2">
      {arts.map((a) => (
        <Button key={a.id} size="sm" variant="secondary" disabled={!a.ready} onClick={() => onPick(a)}
          title={a.ready ? undefined : 'La plataforma todavía la está procesando'}>
          {a.label}{a.ready ? '' : ' (en proceso)'}
        </Button>
      ))}
    </div>
  )
}

function MeetingPicker({ connector, onPick, onBack }: {
  connector: Connector
  onPick: (m: RemoteMeeting, a: RemoteArtifact) => void
  onBack: () => void
}) {
  const [days, setDays] = useState('30')
  const [openRef, setOpenRef] = useState<string | null>(null)
  const list = useApi<RemoteMeeting[]>(`/api/connectors/${connector.provider}/meetings?days=${days}`)
  return (
    <div className="flex flex-col gap-4 text-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="text-tx-2">Reuniones de su cuenta de {connector.name}{connector.connection?.account ? ` (${connector.connection.account})` : ''}.</p>
        <Select id="ci-days" label="Periodo" value={days} onChange={(v) => { setDays(v); setOpenRef(null) }}
          options={[{ value: '7', label: 'Últimos 7 días' }, { value: '30', label: 'Últimos 30 días' }, { value: '90', label: 'Últimos 90 días' }]} />
      </div>
      {list.loading ? <LoadingRows rows={4} /> : list.error ? <ErrorState message={list.error} onRetry={list.reload} /> :
        list.data!.length === 0 ? <EmptyState title="Sin reuniones en este periodo">La plataforma no devolvió reuniones con contenido disponible.</EmptyState> : (
          <ul className="flex max-h-[50vh] flex-col divide-y divide-line overflow-y-auto rounded-2xl border border-line">
            {list.data!.map((m) => (
              <li key={m.ref} className="flex flex-col gap-2 px-4 py-3">
                <button type="button" onClick={() => setOpenRef(openRef === m.ref ? null : m.ref)} aria-expanded={openRef === m.ref}
                  className="flex flex-wrap items-baseline justify-between gap-2 text-left">
                  <span className="font-medium">{m.title}</span>
                  <span className="text-[13px] text-tx-3">{formatDateTime(m.start)}</span>
                </button>
                {openRef === m.ref && <ArtifactPicker provider={connector.provider} meeting={m} onPick={(a) => onPick(m, a)} />}
              </li>
            ))}
          </ul>
        )}
      <div className="flex justify-end"><Button variant="ghost" onClick={onBack}>Volver</Button></div>
    </div>
  )
}

function ImportForm({ connector, meeting, artifact, status, onBack, onDone }: {
  connector: Connector
  meeting: RemoteMeeting
  artifact: RemoteArtifact
  status: MeetingsStatus | null
  onBack: () => void
  onDone: (id: string, warning?: string) => void
}) {
  const needed: ConsentScope[] = artifact.kind === 'grabacion' ? ['grabacion', 'transcripcion'] : ['transcripcion']
  const [title, setTitle] = useState(meeting.title)
  const [classification, setClassification] = useState<Classification>('confidencial')
  const [scopes, setScopes] = useState<ConsentScope[]>(needed)
  const [method, setMethod] = useState('aviso_plataforma')
  const [confirmed, setConfirmed] = useState(false)
  const [analyze, setAnalyze] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const aiOk = !!status?.ai_allowed_for_meetings && classification !== 'restringido'
  const missing = needed.filter((s) => !scopes.includes(s))

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api<{ meeting_id: string; warning: string | null }>(`/api/connectors/${connector.provider}/import`, {
        method: 'POST',
        body: {
          ref: meeting.ref, artifact_id: artifact.id, kind: artifact.kind, title: title.trim(), scheduled_at: meeting.start,
          classification, scopes, method, confirm: true, analyze: analyze && scopes.includes('analisis_ia'),
        },
      })
      onDone(r.meeting_id, r.warning ?? undefined)
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <p className="text-sm text-tx-2">
        {artifact.label} de {connector.name}. {artifact.kind === 'grabacion'
          ? 'La grabación se descarga al servidor, se guarda cifrada y se transcribe localmente.'
          : 'La transcripción se descarga al servidor y se guarda cifrada, sin modificar el original.'}
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="ci-title" label="Título" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        <Select id="ci-class" label="Clasificación" value={classification} onChange={(v) => setClassification(v as Classification)}
          options={Object.entries(CLASSIFICATION_LABEL).map(([value, label]) => ({ value, label }))} />
      </div>
      <fieldset className="flex flex-col gap-2.5 rounded-2xl border border-line p-4">
        <legend className="px-1 text-[13px] font-semibold">Consentimiento de los participantes</legend>
        <p className="text-[13px] text-tx-2">
          Que la plataforma haya grabado o transcrito no sustituye este registro: indique para qué fueron informados y aceptaron quienes participaron.
        </p>
        {(['grabacion', 'transcripcion', 'analisis_ia'] as ConsentScope[]).map((s) => {
          const disabled = s === 'analisis_ia' && !aiOk
          return (
            <label key={s} className={cx('flex items-start gap-2.5 text-sm', disabled && 'opacity-60')}>
              <input type="checkbox" className="mt-1 accent-[var(--coral)]" disabled={disabled} checked={scopes.includes(s)}
                onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />
              <span>
                {SCOPE_LABEL[s]}
                {needed.includes(s) && <span className="text-tx-3"> (necesario)</span>}
                {s === 'analisis_ia' && disabled && <span className="block text-[12px] text-tx-3">No disponible: la organización no autorizó la IA para reuniones o la reunión es restringida.</span>}
              </span>
            </label>
          )
        })}
        <Select id="ci-method" label="¿Cómo se obtuvo?" value={method} onChange={setMethod}
          options={Object.entries(CONSENT_METHOD_LABEL).map(([value, label]) => ({ value, label }))} />
        <label className="flex items-start gap-2.5 text-sm">
          <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
          <span>Confirmo que los participantes fueron informados y aceptaron lo indicado.</span>
        </label>
      </fieldset>
      {artifact.kind === 'transcripcion' && scopes.includes('analisis_ia') && (
        <label className="flex items-start gap-2.5 text-sm">
          <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={analyze} onChange={(e) => setAnalyze(e.target.checked)} />
          <span>Analizar con IA al terminar la importación (resumen, decisiones y compromisos propuestos para su revisión).</span>
        </label>
      )}
      <FormError message={error} />
      <div className="flex items-center justify-end gap-2">
        {busy && <span className="mr-auto text-[13px] text-tx-3" role="status">Importando desde {connector.name}…</span>}
        <Button type="button" variant="ghost" onClick={onBack} disabled={busy}>Volver</Button>
        <Button type="submit" loading={busy} disabled={!title.trim() || !confirmed || missing.length > 0}>Importar</Button>
      </div>
    </form>
  )
}

/** "Conectar reunión virtual": official platform integrations, plus the manual alternatives. */
export function ConnectorImport({ status, initialProvider, onManual, onBack, onDone }: {
  status: MeetingsStatus | null
  initialProvider: Provider | null
  onManual: (kind: 'grabacion' | 'transcripcion') => void
  onBack: () => void
  onDone: (id: string, warning?: string) => void
}) {
  const list = useApi<Connector[]>('/api/connectors')
  const [provider, setProvider] = useState<Provider | null>(initialProvider)
  const [picked, setPicked] = useState<{ meeting: RemoteMeeting; artifact: RemoteArtifact } | null>(null)
  const current = list.data?.find((c) => c.provider === provider && c.available && c.connection?.status === 'active')

  if (list.loading) return <LoadingRows rows={3} />
  if (list.error) return <ErrorState message={list.error} onRetry={list.reload} />

  if (current && picked) {
    return <ImportForm connector={current} meeting={picked.meeting} artifact={picked.artifact} status={status}
      onBack={() => setPicked(null)} onDone={onDone} />
  }
  if (current) {
    return <MeetingPicker connector={current} onPick={(meeting, artifact) => setPicked({ meeting, artifact })} onBack={() => setProvider(null)} />
  }

  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="text-tx-2">
        Conecte su cuenta con la autorización oficial de la plataforma para traer la transcripción o la grabación de una reunión ya realizada.
        CORPUS AI solo lee lo que su cuenta puede ver, nunca entra a una reunión ni guarda contraseñas.
      </p>
      <div className="grid gap-3 md:grid-cols-3">
        {list.data!.map((c) => <ProviderCard key={c.provider} c={c} onPick={() => setProvider(c.provider)} onChanged={list.reload} />)}
      </div>
      <details className="rounded-2xl border border-line px-4 py-3 text-[13px] text-tx-2">
        <summary className="cursor-pointer font-medium text-ink">¿Por qué no se procesa durante la reunión?</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {list.data!.map((c) => <li key={c.provider}><strong>{c.name}:</strong> {c.capabilities.live_reason}</li>)}
        </ul>
        <p className="mt-2">Para una reunión presencial o en la que usted participa desde este equipo, puede usar «Reunión presencial» con aviso a los asistentes.</p>
      </details>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <span className="mr-auto text-[13px] text-tx-3">¿Ya tiene el archivo exportado?</span>
        <Button variant="ghost" onClick={onBack}>Volver</Button>
        <Button variant="secondary" onClick={() => onManual('grabacion')}>Importar grabación</Button>
        <Button variant="secondary" onClick={() => onManual('transcripcion')}>Importar transcripción</Button>
      </div>
    </div>
  )
}
