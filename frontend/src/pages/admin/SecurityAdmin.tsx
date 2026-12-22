import { useState, type ReactNode } from 'react'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useAuth } from '../../context/auth'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type {
  ActiveSession, Incident, IncidentCategory, IncidentStatus, IncidentSummary, Member, Page, SecurityEventEntry,
  SecurityOverview, Severity,
} from '../../types/api'
import { describeDevice, eventLabel, formatDateTime, formatRelative, SEVERITY_LABEL } from '../../utils/format'

const LIMIT = 25

const INCIDENT_STATUS_LABEL: Record<IncidentStatus, string> = {
  detectado: 'Detectado', clasificado: 'Clasificado', contenido: 'Contenido', en_investigacion: 'En investigación',
  recuperado: 'Recuperado', cerrado: 'Cerrado',
}
const FLOW: IncidentStatus[] = ['detectado', 'clasificado', 'contenido', 'en_investigacion', 'recuperado', 'cerrado']
const CATEGORY_LABEL: Record<IncidentCategory, string> = {
  acceso_no_autorizado: 'Acceso no autorizado', credenciales_comprometidas: 'Credenciales comprometidas',
  fuga_de_datos: 'Fuga o exposición de datos', abuso_de_ia: 'Abuso de la IA o de agentes', integracion: 'Integración externa',
  disponibilidad: 'Disponibilidad', codigo_malicioso: 'Código o archivo malicioso', otro: 'Otro',
}
const ENTRY_LABEL: Record<string, string> = {
  nota: 'Nota', estado: 'Cambio de etapa', contencion: 'Contención', evidencia: 'Evidencia', notificacion: 'Notificación',
  causa_raiz: 'Causa raíz', correctiva: 'Medidas correctivas', verificacion: 'Verificación posterior',
}
const CONTAIN_LABEL: Record<string, string> = {
  revoke_sessions: 'Cerrar todas sus sesiones', suspend_member: 'Suspender su acceso a la organización',
  revoke_integrations: 'Revocar sus autorizaciones de Teams, Meet y Zoom',
}
const BACKUP_STATUS_LABEL: Record<string, string> = {
  en_curso: 'En curso', creada: 'Creado sin verificar', verificada: 'Verificado', fallida: 'Fallido', eliminada: 'Eliminado',
}

function severityTone(s: Severity) {
  return s === 'low' ? 'neutral' : s === 'medium' ? 'warn' : 'bad'
}

const textArea = 'rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink'

function TextArea({ id, label, hint, value, onChange, rows = 3 }: {
  id: string; label: string; hint?: string; value: string; onChange: (v: string) => void; rows?: number
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-tx-2">{label}</label>
      <textarea id={id} rows={rows} maxLength={8000} value={value} onChange={(e) => onChange(e.target.value)} className={textArea}
        aria-describedby={hint ? `${id}-hint` : undefined} />
      {hint && <p id={`${id}-hint`} className="text-[12px] text-tx-3">{hint}</p>}
    </div>
  )
}

function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note?: ReactNode; tone?: 'good' | 'warn' | 'bad' }) {
  return (
    <div className="flex flex-col gap-1 rounded-2xl border border-line px-4 py-3.5">
      <span className="text-[12px] font-medium text-tx-3">{label}</span>
      <span className={cx('num font-display text-[26px] font-semibold leading-tight',
        tone === 'bad' ? 'text-bad' : tone === 'warn' ? 'text-warn' : undefined)}>{value}</span>
      {note && <span className="text-[12px] text-tx-3">{note}</span>}
    </div>
  )
}

/* ------------------------------------------------------------------------------------------ overview */

function Overview({ manage }: { manage: boolean }) {
  const toast = useToast()
  const { data, loading, error, reload } = useApi<SecurityOverview>('/api/admin/security/overview')
  const [busy, setBusy] = useState<string | null>(null)

  async function act(key: string, path: string, done: (r: unknown) => string) {
    setBusy(key)
    try {
      const r = await api(path, { method: 'POST' })
      toast('success', done(r))
      reload()
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  if (loading) return <Card title="Estado de seguridad"><LoadingRows rows={4} /></Card>
  if (error || !data) return <Card title="Estado de seguridad"><ErrorState message={error ?? 'Sin datos'} onRetry={reload} /></Card>
  const b = data.backups
  const serious = data.events_7d.high + data.events_7d.critical
  return (
    <Card title="Estado de seguridad" action={manage && (
      <Button size="sm" variant="ghost" loading={busy === 'detect'}
        onClick={() => act('detect', '/api/admin/security/detection/run',
          (r) => { const n = (r as { raised: number }).raised; return n ? `Detección: ${n} alerta(s) nuevas.` : 'Detección: sin alertas nuevas.' })}>
        Ejecutar detección ahora
      </Button>
    )}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Verificación en dos pasos" value={`${data.mfa_enabled}/${data.members_active}`}
          tone={data.mfa_enabled < data.members_active ? 'warn' : 'good'}
          note={data.mfa_enabled < data.members_active ? 'Hay personas sin MFA' : 'Todas las personas activas'} />
        <Stat label="Sesiones activas" value={data.sessions_active}
          note={data.accounts_locked ? `${data.accounts_locked} cuenta(s) bloqueada(s)` : 'Sin cuentas bloqueadas'} />
        <Stat label="Eventos graves (7 días)" value={serious} tone={serious ? 'bad' : undefined}
          note={`${data.detections_7d} alerta(s) de detección`} />
        <Stat label="Incidentes abiertos" value={data.incidents_open} tone={data.incidents_open_critical ? 'bad' : data.incidents_open ? 'warn' : undefined}
          note={data.incidents_open_critical ? `${data.incidents_open_critical} de severidad alta o crítica` : 'Ninguno grave'} />
      </div>
      <div className="mt-5 grid gap-4 border-t border-line-2 pt-5 text-sm lg:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <span className="font-medium">Cadena de auditoría</span>
          <span className="flex flex-wrap items-center gap-2">
            {data.audit_chain.ok === null ? <Badge>Sin verificar</Badge>
              : data.audit_chain.ok ? <Badge tone="good">Íntegra</Badge> : <Badge tone="bad">Alterada</Badge>}
            <span className="text-[13px] text-tx-3">verificada {formatRelative(data.audit_chain.checked_at)}</span>
          </span>
          {manage && (
            <Button size="sm" variant="ghost" className="self-start" loading={busy === 'chain'}
              onClick={() => act('chain', '/api/admin/security/audit-chain/verify',
                (r) => (r as { ok: boolean }).ok ? 'La cadena de auditoría está íntegra.' : 'La cadena de auditoría NO cuadra: se registró un evento crítico.')}>
              Verificar ahora
            </Button>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="font-medium">Respaldos</span>
          {!b.configured ? (
            <span className="text-[13px] text-tx-3">No configurados en el servidor. Ver <span className="font-mono">docs/RESPALDOS.md</span>.</span>
          ) : (
            <>
              <span className="flex flex-wrap items-center gap-2">
                {b.last_verified_at ? <Badge tone="good">Último verificado {formatRelative(b.last_verified_at)}</Badge> : <Badge tone="warn">Ninguno verificado</Badge>}
                {b.last_status && b.last_status !== 'verificada' && (
                  <Badge tone={b.last_status === 'fallida' ? 'bad' : 'warn'}>Último intento: {BACKUP_STATUS_LABEL[b.last_status] ?? b.last_status}</Badge>
                )}
              </span>
              <span className="text-[13px] text-tx-3">
                {b.verified_available} copia(s) verificadas disponibles; se conservan {b.keep_days} días. Un respaldo solo cuenta cuando se restauró con éxito en la base de prueba.
              </span>
            </>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="font-medium">Retención de reuniones</span>
          {data.retention ? (
            <span className="text-[13px] text-tx-3">
              Grabaciones {data.retention.keep_recordings ? `${data.retention.recording_days} días` : 'no se conservan'} ·
              transcripciones {data.retention.transcript_days} · informes {data.retention.report_days} · derivados {data.retention.derived_days} días.
            </span>
          ) : <span className="text-[13px] text-tx-3">Valores por defecto (no se ha guardado una política propia).</span>}
        </div>
      </div>
    </Card>
  )
}

/* ----------------------------------------------------------------------------------------- incidents */

function NewIncident({ open, onClose, onCreated, preset }: {
  open: boolean; onClose: () => void; onCreated: (i: Incident) => void; preset?: SecurityEventEntry | null
}) {
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState<IncidentCategory>('acceso_no_autorizado')
  const [severity, setSeverity] = useState<Severity>('medium')
  const [personal, setPersonal] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [seeded, setSeeded] = useState<number | null>(null)
  if (open && preset && seeded !== preset.id) {
    setSeeded(preset.id)
    setTitle(eventLabel(preset.event_type))
    setSeverity(preset.severity as Severity)
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const inc = await api<Incident>('/api/admin/security/incidents', {
        method: 'POST',
        body: { title, description: description || null, category, severity, personal_data: personal,
          related_events: preset ? [preset.id] : [] },
      })
      setTitle(''); setDescription(''); setPersonal(false); setSeeded(null)
      onCreated(inc)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title="Registrar incidente" wide>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field id="inc-title" label="Qué pasó" required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
        <TextArea id="inc-desc" label="Descripción" hint="Hechos observados, desde cuándo y cómo se detectó. Se guarda cifrada." value={description} onChange={setDescription} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Select id="inc-cat" label="Clasificación" value={category} onChange={(v) => setCategory(v as IncidentCategory)}
            options={Object.entries(CATEGORY_LABEL).map(([value, label]) => ({ value, label }))} />
          <Select id="inc-sev" label="Severidad" value={severity} onChange={(v) => setSeverity(v as Severity)}
            options={(['low', 'medium', 'high', 'critical'] as Severity[]).map((s) => ({ value: s, label: SEVERITY_LABEL[s] }))} />
        </div>
        <label className="flex items-start gap-3 text-sm">
          <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={personal} onChange={(e) => setPersonal(e.target.checked)} />
          <span>
            <span className="block font-medium">Involucra datos personales</span>
            <span className="block text-[13px] text-tx-3">Puede requerir notificar a los titulares y a la autoridad (Ley 1581). La decisión se documenta antes de cerrar.</span>
          </span>
        </label>
        {preset && <p className="text-[13px] text-tx-3">Se vinculará el evento «{eventLabel(preset.event_type)}» del {formatDateTime(preset.created_at)}.</p>}
        <FormError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
          <Button type="submit" loading={busy}>Registrar</Button>
        </div>
      </form>
    </Dialog>
  )
}

function Stepper({ status }: { status: IncidentStatus }) {
  const at = FLOW.indexOf(status)
  return (
    <ol className="flex flex-wrap gap-1.5" aria-label="Etapas del procedimiento">
      {FLOW.map((s, i) => (
        <li key={s} aria-current={i === at ? 'step' : undefined}
          className={cx('rounded-full px-3 py-1 text-[12px] font-medium',
            i < at ? 'bg-soft text-tx-2' : i === at ? 'bg-inverse text-inverse-tx' : 'border border-line text-tx-3')}>
          {INCIDENT_STATUS_LABEL[s]}
        </li>
      ))}
    </ol>
  )
}

function IncidentDetail({ id, manage, onClose, onChanged }: { id: string; manage: boolean; onClose: () => void; onChanged: () => void }) {
  const toast = useToast()
  const { data: inc, loading, error, reload, setData } = useApi<Incident>(`/api/admin/security/incidents/${id}`)
  const members = useApi<Member[]>(manage ? '/api/admin/users' : null)
  const [note, setNote] = useState('')
  const [noteKind, setNoteKind] = useState<'nota' | 'evidencia'>('nota')
  const [analysis, setAnalysis] = useState<Record<string, string> | null>(null)
  const [contain, setContain] = useState({ action: 'revoke_sessions', membership_id: '', note: '' })
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  if (inc && analysis === null) {
    setAnalysis({ root_cause: inc.root_cause ?? '', corrective: inc.corrective ?? '', verification: inc.verification ?? '', notification_note: '' })
  }

  async function run(key: string, path: string, method: 'POST' | 'PATCH', body: unknown, ok: string) {
    setBusy(key)
    setErr(null)
    try {
      const updated = await api<Incident>(path, { method, body })
      setData(updated)
      toast('success', ok)
      onChanged()
      return true
    } catch (e) {
      setErr(errorMessage(e))
      return false
    } finally {
      setBusy(null)
    }
  }

  const base = `/api/admin/security/incidents/${id}`
  const closed = inc?.status === 'cerrado'
  const next = inc && !closed ? FLOW[FLOW.indexOf(inc.status) + 1] : null

  return (
    <Dialog open onClose={onClose} title={inc ? `Incidente #${inc.number}` : 'Incidente'} wide>
      {loading ? <LoadingRows rows={6} /> : error || !inc ? <ErrorState message={error ?? 'No encontrado'} onRetry={reload} /> : (
        <div className="flex flex-col gap-5 text-sm">
          <div className="flex flex-col gap-2">
            <h3 className="text-[17px] font-semibold">{inc.title}</h3>
            <div className="flex flex-wrap gap-2">
              <Badge tone={severityTone(inc.severity)}>{SEVERITY_LABEL[inc.severity]}</Badge>
              <Badge>{CATEGORY_LABEL[inc.category]}</Badge>
              {inc.personal_data && <Badge tone="warn">Datos personales</Badge>}
            </div>
            {inc.description && <p className="whitespace-pre-wrap text-tx-2">{inc.description}</p>}
            <p className="text-[13px] text-tx-3">Detectado {formatDateTime(inc.detected_at)} · responsable {inc.owner_name ?? '—'}</p>
          </div>
          <Stepper status={inc.status} />

          {manage && !closed && (
            <section className="flex flex-col gap-3 rounded-2xl border border-line p-4">
              <h4 className="font-semibold">Avanzar en el procedimiento</h4>
              {inc.missing_to_close.length > 0 && (
                <p className="text-[13px] text-tx-3">Para cerrar falta: {inc.missing_to_close.join(', ')}.</p>
              )}
              <div className="flex flex-wrap gap-2">
                {next && (
                  <Button size="sm" loading={busy === 'status'}
                    onClick={() => run('status', `${base}/status`, 'POST', { status: next }, `Etapa: ${INCIDENT_STATUS_LABEL[next]}.`)}>
                    Pasar a «{INCIDENT_STATUS_LABEL[next]}»
                  </Button>
                )}
                {next !== 'cerrado' && inc.missing_to_close.length === 0 && (
                  <Button size="sm" variant="ghost" loading={busy === 'close'}
                    onClick={() => run('close', `${base}/status`, 'POST', { status: 'cerrado' }, 'Incidente cerrado.')}>Cerrar incidente</Button>
                )}
              </div>
            </section>
          )}

          {manage && !closed && (
            <section className="flex flex-col gap-3 rounded-2xl border border-line p-4">
              <h4 className="font-semibold">Contención</h4>
              <p className="text-[13px] text-tx-3">Se aplica de inmediato y queda en la línea de tiempo y en la auditoría. No puede aplicarse a alguien con más privilegios que usted.</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <Select id="ct-member" label="Persona" value={contain.membership_id}
                  onChange={(v) => setContain((c) => ({ ...c, membership_id: v }))}
                  options={[{ value: '', label: 'Elija una persona' },
                    ...(members.data ?? []).map((m) => ({ value: m.id, label: `${m.full_name} (${m.email})` }))]} />
                <Select id="ct-action" label="Acción" value={contain.action}
                  onChange={(v) => setContain((c) => ({ ...c, action: v }))}
                  options={Object.entries(CONTAIN_LABEL).map(([value, label]) => ({ value, label }))} />
              </div>
              <Field id="ct-note" label="Motivo (opcional)" maxLength={2000} value={contain.note}
                onChange={(e) => setContain((c) => ({ ...c, note: e.target.value }))} />
              <Button size="sm" variant="danger" className="self-start" disabled={!contain.membership_id} loading={busy === 'contain'}
                onClick={async () => {
                  const who = members.data?.find((m) => m.id === contain.membership_id)
                  if (!window.confirm(`¿${CONTAIN_LABEL[contain.action]} de ${who?.full_name ?? 'esta persona'}?`)) return
                  if (await run('contain', `${base}/containment`, 'POST', { ...contain, note: contain.note || null }, 'Contención aplicada.')) {
                    setContain({ action: 'revoke_sessions', membership_id: '', note: '' })
                  }
                }}>Aplicar contención</Button>
            </section>
          )}

          {analysis && (
            <section className="flex flex-col gap-3 rounded-2xl border border-line p-4">
              <h4 className="font-semibold">Investigación y cierre</h4>
              {manage && !closed ? (
                <>
                  <TextArea id="an-root" label="Causa raíz" value={analysis.root_cause} onChange={(v) => setAnalysis((a) => ({ ...a!, root_cause: v }))} />
                  <TextArea id="an-corr" label="Medidas correctivas" value={analysis.corrective} onChange={(v) => setAnalysis((a) => ({ ...a!, corrective: v }))} />
                  <TextArea id="an-ver" label="Verificación posterior" hint="Cómo se comprobó que las medidas funcionan."
                    value={analysis.verification} onChange={(v) => setAnalysis((a) => ({ ...a!, verification: v }))} />
                  <fieldset className="flex flex-col gap-2">
                    <legend className="mb-1 text-[13px] font-medium text-tx-2">Notificación (titulares, autoridad u otras partes)</legend>
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" variant={inc.notification_required === true ? 'primary' : 'ghost'} loading={busy === 'nreq'}
                        onClick={() => run('nreq', base, 'PATCH', { notification_required: true, notification_note: analysis.notification_note || null }, 'Notificación marcada como necesaria.')}>
                        Hay que notificar</Button>
                      <Button size="sm" variant={inc.notification_required === false ? 'primary' : 'ghost'} loading={busy === 'nno'}
                        onClick={() => run('nno', base, 'PATCH', { notification_required: false, notification_note: analysis.notification_note || null }, 'Decisión registrada: no se notifica.')}>
                        No corresponde notificar</Button>
                      {inc.notification_required && !inc.notified_at && (
                        <Button size="sm" variant="ghost" loading={busy === 'nok'}
                          onClick={() => run('nok', base, 'PATCH', { notified: true, notification_note: analysis.notification_note || null }, 'Notificación registrada.')}>
                          Registrar que ya se notificó</Button>
                      )}
                    </div>
                    <Field id="an-nnote" label="Justificación o a quién se notificó" maxLength={2000} value={analysis.notification_note}
                      onChange={(e) => setAnalysis((a) => ({ ...a!, notification_note: e.target.value }))} />
                    {inc.notified_at && <p className="text-[13px] text-tx-3">Notificado el {formatDateTime(inc.notified_at)}.</p>}
                  </fieldset>
                  <Button size="sm" className="self-start" loading={busy === 'analysis'}
                    onClick={() => run('analysis', base, 'PATCH', {
                      root_cause: analysis.root_cause, corrective: analysis.corrective, verification: analysis.verification,
                    }, 'Análisis guardado.')}>Guardar análisis</Button>
                </>
              ) : (
                <dl className="grid gap-2">
                  <dt className="text-tx-3">Causa raíz</dt><dd className="whitespace-pre-wrap">{inc.root_cause ?? '—'}</dd>
                  <dt className="text-tx-3">Medidas correctivas</dt><dd className="whitespace-pre-wrap">{inc.corrective ?? '—'}</dd>
                  <dt className="text-tx-3">Verificación posterior</dt><dd className="whitespace-pre-wrap">{inc.verification ?? '—'}</dd>
                  <dt className="text-tx-3">Notificación</dt>
                  <dd>{inc.notification_required === null ? 'Sin decidir' : inc.notification_required
                    ? (inc.notified_at ? `Notificado el ${formatDateTime(inc.notified_at)}` : 'Pendiente de notificar') : 'No correspondía'}</dd>
                </dl>
              )}
            </section>
          )}

          <FormError message={err} />

          <section className="flex flex-col gap-3">
            <h4 className="font-semibold">Línea de tiempo</h4>
            <p className="text-[13px] text-tx-3">Las entradas no se pueden editar ni borrar: un incidente se documenta, no se oculta.</p>
            <ol className="flex flex-col gap-2.5 border-l border-line pl-4">
              {inc.entries.map((e) => (
                <li key={e.id} className="flex flex-col gap-0.5">
                  <span className="flex flex-wrap items-center gap-2 text-[13px]">
                    <span className="font-medium">{ENTRY_LABEL[e.kind] ?? e.kind}</span>
                    {e.kind === 'estado' && e.details?.to ? <span className="text-tx-2">→ {INCIDENT_STATUS_LABEL[e.details.to as IncidentStatus]}</span> : null}
                    {e.kind === 'contencion' && e.details?.action ? <span className="text-tx-2">{CONTAIN_LABEL[e.details.action as string]}</span> : null}
                    <span className="num text-tx-3">{formatDateTime(e.created_at)} · {e.author_name ?? 'Sistema'}</span>
                  </span>
                  {e.text && <span className="whitespace-pre-wrap text-tx-2">{e.text}</span>}
                </li>
              ))}
            </ol>
            {manage && (
              <div className="flex flex-col gap-2">
                <TextArea id="inc-note" label="Añadir a la línea de tiempo" value={note} onChange={setNote} rows={2} />
                <div className="flex flex-wrap items-end gap-2">
                  <Select id="inc-note-kind" label="Tipo" value={noteKind} className="w-44" onChange={(v) => setNoteKind(v as 'nota' | 'evidencia')}
                    options={[{ value: 'nota', label: 'Nota' }, { value: 'evidencia', label: 'Evidencia' }]} />
                  <Button size="sm" disabled={!note.trim()} loading={busy === 'note'}
                    onClick={async () => { if (await run('note', `${base}/notes`, 'POST', { kind: noteKind, text: note }, 'Añadido a la línea de tiempo.')) setNote('') }}>
                    Añadir</Button>
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </Dialog>
  )
}

function Incidents({ manage, onOpen, creating, setCreating, preset }: {
  manage: boolean; onOpen: (id: string) => void; creating: boolean; setCreating: (v: boolean) => void; preset: SecurityEventEntry | null
}) {
  const [filter, setFilter] = useState('abiertos')
  const { data, loading, error, reload } = useApi<IncidentSummary[]>(`/api/admin/security/incidents${filter ? `?status=${filter}` : ''}`)
  return (
    <Card title="Incidentes" action={manage && <Button size="sm" onClick={() => setCreating(true)}>Registrar incidente</Button>}>
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-xl text-[13px] text-tx-3">
          Detección → clasificación → contención → investigación → recuperación → cierre con causa raíz, medidas correctivas, decisión de notificación y verificación posterior.
        </p>
        <Select id="inc-filter" label="Mostrar" value={filter} className="w-48" onChange={setFilter}
          options={[{ value: 'abiertos', label: 'Abiertos' }, { value: '', label: 'Todos' }, { value: 'cerrado', label: 'Cerrados' }]} />
      </div>
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> :
        (data ?? []).length === 0 ? <EmptyState title={filter === 'abiertos' ? 'No hay incidentes abiertos' : 'Sin incidentes'} /> : (
          <ul className="divide-y divide-line-2">
            {data!.map((i) => (
              <li key={i.id}>
                <button type="button" onClick={() => onOpen(i.id)}
                  className="flex w-full flex-wrap items-center justify-between gap-3 py-3 text-left text-sm hover:bg-soft">
                  <span className="flex min-w-0 items-center gap-3">
                    <span className="num text-tx-3">#{i.number}</span>
                    <span className="truncate font-medium">{i.title}</span>
                  </span>
                  <span className="flex items-center gap-2">
                    <Badge tone={severityTone(i.severity)}>{SEVERITY_LABEL[i.severity]}</Badge>
                    <Badge tone={i.status === 'cerrado' ? 'good' : 'neutral'}>{INCIDENT_STATUS_LABEL[i.status]}</Badge>
                    <span className="num whitespace-nowrap text-tx-3">{formatRelative(i.updated_at)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      <NewIncident open={creating} preset={preset} onClose={() => setCreating(false)}
        onCreated={(inc) => { setCreating(false); reload(); onOpen(inc.id) }} />
    </Card>
  )
}

/* ------------------------------------------------------------------------------- sessions and events */

function Sessions({ manage }: { manage: boolean }) {
  const toast = useToast()
  const { data, loading, error, reload } = useApi<ActiveSession[]>('/api/admin/security/sessions')
  async function revoke(s: ActiveSession) {
    if (!s.membership_id || !window.confirm(`¿Cerrar todas las sesiones de ${s.user_name}?`)) return
    try {
      const r = await api<{ message: string }>(`/api/admin/users/${s.membership_id}/revoke-sessions`, { method: 'POST' })
      toast('success', r.message)
      reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }
  return (
    <Card title="Sesiones activas">
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> :
        (data ?? []).length === 0 ? <EmptyState title="No hay sesiones activas" /> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="text-left text-[12px] text-tx-3">
                <tr><th className="py-2 font-medium">Persona</th><th className="font-medium">Dispositivo</th><th className="font-medium">IP</th>
                  <th className="font-medium">Última actividad</th><th className="font-medium">MFA</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-line-2">
                {data!.map((s) => (
                  <tr key={s.id}>
                    <td className="py-2.5 pr-3">{s.user_name}<span className="block text-[12px] text-tx-3">{s.email}</span></td>
                    <td className="pr-3">{describeDevice(s.user_agent)}</td>
                    <td className="num pr-3 text-tx-3">{s.ip_address ?? '—'}</td>
                    <td className="num pr-3 text-tx-3">{formatRelative(s.last_seen_at)}</td>
                    <td>{s.mfa_verified ? <Badge tone="good">Sí</Badge> : <Badge>No</Badge>}</td>
                    <td className="text-right">{manage && s.membership_id && <Button size="sm" variant="ghost" onClick={() => revoke(s)}>Cerrar sesiones</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </Card>
  )
}

function Events({ manage, onIncident }: { manage: boolean; onIncident: (e: SecurityEventEntry) => void }) {
  const [offset, setOffset] = useState(0)
  const { data, loading, error, reload } = useApi<Page<SecurityEventEntry>>(`/api/admin/security-events?limit=${LIMIT}&offset=${offset}`)
  return (
    <Card title="Actividad sospechosa y eventos críticos">
      {loading ? <LoadingRows rows={4} /> : error ? <ErrorState message={error} onRetry={reload} /> :
        data && data.items.length > 0 ? (
          <ul className="divide-y divide-line-2">
            {data.items.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <span>{eventLabel(e.event_type)}</span>
                <span className="flex items-center gap-3">
                  <Badge tone={severityTone(e.severity as Severity)}>{SEVERITY_LABEL[e.severity]}</Badge>
                  <span className="num text-tx-3">{e.ip_address ?? '—'}</span>
                  <span className="num whitespace-nowrap text-tx-3">{formatDateTime(e.created_at)}</span>
                  {manage && <Button size="sm" variant="ghost" onClick={() => onIncident(e)}>Abrir incidente</Button>}
                </span>
              </li>
            ))}
          </ul>
        ) : <EmptyState title="Sin eventos de seguridad">Aquí aparecen bloqueos de cuenta, reutilización de sesiones, alertas de detección y otros eventos.</EmptyState>}
      {data && data.total > LIMIT && (
        <div className="mt-4 flex items-center justify-between text-[13px] text-tx-3">
          <span className="num">{offset + 1}–{Math.min(offset + LIMIT, data.total)} de {data.total}</span>
          <span className="flex gap-2">
            <Button size="sm" variant="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>Anterior</Button>
            <Button size="sm" variant="ghost" disabled={offset + LIMIT >= data.total} onClick={() => setOffset(offset + LIMIT)}>Siguiente</Button>
          </span>
        </div>
      )}
    </Card>
  )
}

export function SecurityAdminTab() {
  const { can } = useAuth()
  const manage = can('security:manage')
  const [open, setOpen] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [preset, setPreset] = useState<SecurityEventEntry | null>(null)
  const [version, setVersion] = useState(0)
  return (
    <div className="flex flex-col gap-6">
      <Overview key={`o${version}`} manage={manage} />
      <Incidents key={`i${version}`} manage={manage} onOpen={setOpen} creating={creating} preset={preset}
        setCreating={(v) => { setCreating(v); if (!v) setPreset(null) }} />
      <Events manage={manage} onIncident={(e) => { setPreset(e); setCreating(true) }} />
      <Sessions manage={manage} />
      {open && <IncidentDetail id={open} manage={manage} onClose={() => setOpen(null)} onChanged={() => setVersion((v) => v + 1)} />}
    </div>
  )
}
