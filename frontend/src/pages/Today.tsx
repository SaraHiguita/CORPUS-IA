import { Link } from 'react-router'
import { Badge, Card, EmptyState, ErrorState, LoadingRows, PulseMark } from '../components/ui'
import { useAuth } from '../context/auth'
import { useApi } from '../hooks/useApi'
import type { Activity, ChatStatus, Member, Page, SecurityEventEntry, SessionInfo } from '../types/api'
import { actionLabel, describeDevice, eventLabel, formatRelative, OUTCOME_LABEL, roleLabel, SEVERITY_LABEL } from '../utils/format'

function greeting(): string {
  const h = new Date().getHours()
  if (h < 12) return 'Buenos días'
  if (h < 19) return 'Buenas tardes'
  return 'Buenas noches'
}

/** Briefing built only from the account's real security state. */
function useBriefing() {
  const { me } = useAuth()
  const sessions = useApi<SessionInfo[]>('/api/me/sessions')
  if (!me) return { items: [], sessions }
  const items: Array<{ tone: 'good' | 'warn' | 'bad'; text: string; to?: string; cta?: string }> = []
  if (!me.mfa_enabled)
    items.push({ tone: 'warn', text: 'Su cuenta no tiene verificación en dos pasos. Actívela para proteger el acceso.', to: '/cuenta#mfa', cta: 'Activar' })
  else if (me.recovery_codes_left <= 3)
    items.push({ tone: 'warn', text: `Le quedan ${me.recovery_codes_left} códigos de recuperación.`, to: '/cuenta#mfa', cta: 'Generar nuevos' })
  else items.push({ tone: 'good', text: 'Verificación en dos pasos activa.' })
  const others = (sessions.data ?? []).filter((s) => !s.current).length
  if (sessions.data)
    items.push(
      others > 0
        ? { tone: 'warn', text: `Tiene ${others} ${others === 1 ? 'sesión abierta' : 'sesiones abiertas'} en otros dispositivos.`, to: '/cuenta#sesiones', cta: 'Revisar' }
        : { tone: 'good', text: 'Solo tiene abierta esta sesión.' },
    )
  return { items, sessions }
}

function AdminSummary() {
  const { can } = useAuth()
  const users = useApi<Member[]>(can('users:read') ? '/api/admin/users' : null)
  const events = useApi<Page<SecurityEventEntry>>(can('security:read') ? '/api/admin/security-events?limit=5' : null)
  if (!can('users:read') && !can('security:read')) return null

  const list = users.data ?? []
  const withoutMfa = list.filter((m) => m.status === 'active' && !m.mfa_enabled).length
  const locked = list.filter((m) => m.locked).length

  return (
    <Card eyebrow="Organización" title="Estado de la organización" action={<Link to="/admin" className="text-sm text-tx-2 underline underline-offset-4 hover:text-ink">Administrar</Link>}>
      {can('users:read') && (
        users.loading ? <LoadingRows rows={2} /> : users.error ? <ErrorState message={users.error} onRetry={users.reload} /> : (
          <dl className="grid grid-cols-3 gap-3">
            {[
              { k: 'Usuarios activos', v: list.filter((m) => m.status === 'active').length },
              { k: 'Sin 2 pasos', v: withoutMfa },
              { k: 'Bloqueados', v: locked },
            ].map((s) => (
              <div key={s.k} className="rounded-2xl bg-soft p-4">
                <dt className="text-[12px] text-tx-3">{s.k}</dt>
                <dd className="num mt-1 font-display text-3xl font-semibold">{s.v}</dd>
              </div>
            ))}
          </dl>
        )
      )}
      {can('security:read') && (
        <div className="mt-5">
          <h3 className="mb-2 text-sm font-medium text-tx-2">Eventos de seguridad recientes</h3>
          {events.loading ? <LoadingRows rows={2} /> : events.error ? <ErrorState message={events.error} onRetry={events.reload} /> :
            events.data && events.data.items.length > 0 ? (
              <ul className="divide-y divide-line-2">
                {events.data.items.map((e) => (
                  <li key={e.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                    <span>{eventLabel(e.event_type)}</span>
                    <span className="flex shrink-0 items-center gap-2">
                      <Badge tone={e.severity === 'low' ? 'neutral' : e.severity === 'medium' ? 'warn' : 'bad'}>{SEVERITY_LABEL[e.severity]}</Badge>
                      <span className="text-[13px] text-tx-3">{formatRelative(e.created_at)}</span>
                    </span>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-tx-3">No hay eventos de seguridad registrados.</p>}
        </div>
      )}
    </Card>
  )
}

function AssistantStatus() {
  const { can } = useAuth()
  const status = useApi<ChatStatus>(can('ai:use') ? '/api/chat/status' : null)
  if (!can('ai:use')) return null
  if (status.loading) return <div className="mt-5"><LoadingRows rows={1} /></div>
  if (!status.data) return null
  const s = status.data
  return (
    <div className="mt-5 rounded-2xl bg-soft p-4">
      <p className="flex items-center gap-2 text-sm font-medium">
        <PulseMark live={s.enabled} size={14} /> Asistente {s.enabled ? 'disponible' : 'sin habilitar'}
      </p>
      <p className="mt-1 text-[13px] text-tx-3">
        {s.enabled
          ? `Puede consultar ${s.searchable_documents} ${s.searchable_documents === 1 ? 'documento' : 'documentos'} a los que usted tiene acceso.`
          : can('ai:configure') ? 'Como propietario, puede autorizarlo en Administración › IA.' : 'Un propietario de la organización debe autorizarlo.'}
      </p>
      <Link to={s.enabled ? '/asistente' : can('ai:configure') ? '/admin?tab=ia' : '/documentos'}
        className="mt-3 inline-flex rounded-full bg-inverse px-3.5 py-1.5 text-[13px] font-medium text-inverse-tx">
        {s.enabled ? 'Abrir el asistente' : can('ai:configure') ? 'Revisar y autorizar' : 'Ver documentos'}
      </Link>
    </div>
  )
}

export default function Today() {
  const { me } = useAuth()
  const { items, sessions } = useBriefing()
  const activity = useApi<Activity[]>('/api/me/activity')
  if (!me) return null
  const firstName = me.full_name.split(/\s+/)[0]

  return (
    <div className="flex flex-col gap-6">
      <section className="rounded-[24px] bg-inverse p-6 text-inverse-tx sm:p-8">
        <div className="flex items-center gap-3 text-inverse-tx-2">
          <PulseMark live size={16} />
          <span className="text-[13px]">{me.organization.name}</span>
        </div>
        <h1 className="mt-4 font-display text-[34px] font-semibold leading-tight tracking-tight sm:text-[40px]">
          {greeting()}, {firstName}.
        </h1>
        <p className="mt-1 text-[15px] text-inverse-tx-2">
          {me.roles.map(roleLabel).join(' · ') || 'Sin rol asignado'}
          {me.department ? ` — ${me.department}` : ''}
        </p>
        <ul className="mt-6 grid gap-2.5 sm:grid-cols-2">
          {sessions.loading && items.length < 2 && <li className="skeleton h-14 rounded-2xl opacity-30" />}
          {items.map((i) => (
            <li key={i.text} className="flex items-center gap-3 rounded-2xl border border-inverse-line px-4 py-3">
              <span aria-hidden="true" className={`size-2 shrink-0 rounded-full ${i.tone === 'good' ? 'bg-green' : 'bg-coral'}`} />
              <span className="flex-1 text-sm">{i.text}</span>
              {i.to && (
                <Link to={i.to} className="shrink-0 rounded-full bg-coral px-3 py-1 text-[13px] font-medium text-white hover:brightness-110">
                  {i.cta}
                </Link>
              )}
            </li>
          ))}
        </ul>
      </section>

      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <div className="flex flex-col gap-6">
          <AdminSummary />
          <Card eyebrow="Su actividad" title="Lo último en su cuenta" action={<Link to="/cuenta#actividad" className="text-sm text-tx-2 underline underline-offset-4 hover:text-ink">Ver todo</Link>}>
            {activity.loading ? <LoadingRows /> : activity.error ? <ErrorState message={activity.error} onRetry={activity.reload} /> :
              activity.data && activity.data.length > 0 ? (
                <ul className="divide-y divide-line-2">
                  {activity.data.slice(0, 6).map((a) => (
                    <li key={a.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                      <span>{actionLabel(a.action)}</span>
                      <span className="flex shrink-0 items-center gap-2">
                        {a.outcome !== 'success' && <Badge tone="bad">{OUTCOME_LABEL[a.outcome]}</Badge>}
                        <span className="text-[13px] text-tx-3">{formatRelative(a.created_at)}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <EmptyState title="Sin actividad registrada" />}
          </Card>
        </div>
        <Card eyebrow="Acceso" title="Sesiones abiertas" action={<Link to="/cuenta#sesiones" className="text-sm text-tx-2 underline underline-offset-4 hover:text-ink">Gestionar</Link>}>
          {sessions.loading ? <LoadingRows /> : sessions.error ? <ErrorState message={sessions.error} onRetry={sessions.reload} /> : (
            <ul className="flex flex-col gap-2.5">
              {(sessions.data ?? []).map((s) => (
                <li key={s.id} className="rounded-2xl bg-soft px-4 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium">{describeDevice(s.user_agent)}</span>
                    {s.current && <Badge tone="good">Esta sesión</Badge>}
                  </div>
                  <p className="mt-0.5 text-[13px] text-tx-3">
                    {s.ip_address ?? 'IP desconocida'} · activa {formatRelative(s.last_seen_at)}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <AssistantStatus />
        </Card>
      </div>
    </div>
  )
}
