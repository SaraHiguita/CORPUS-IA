import { useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, SecretReveal, Select } from '../components/ui'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { AiSettings, AuditEntry, Department, Member, Page, Role, UsageRow } from '../types/api'
import { actionLabel, formatDateTime, formatNumber, formatRelative, OUTCOME_LABEL, roleLabel } from '../utils/format'
import { AgentsAdminTab } from './admin/AgentsAdmin'
import { IntegrationsAdminTab } from './admin/IntegrationsAdmin'
import { MeetingsAdminTab } from './admin/MeetingsAdmin'
import { OrganizationAdminTab } from './admin/OrganizationAdmin'
import { PrivacyAdminTab } from './admin/PrivacyAdmin'
import { SecurityAdminTab } from './admin/SecurityAdmin'

const PERMISSION_LABEL: Record<string, string> = {
  'org:manage': 'Administrar la organización',
  'users:read': 'Ver usuarios',
  'users:manage': 'Gestionar usuarios',
  'roles:read': 'Ver roles',
  'departments:manage': 'Gestionar departamentos',
  'audit:read': 'Consultar auditoría',
  'security:read': 'Ver eventos de seguridad',
  'security:manage': 'Gestionar seguridad: incidentes, contención y cierre de sesiones',
  'ai:use': 'Usar el asistente',
  'ai:configure': 'Autorizar y configurar la IA',
  'documents:upload': 'Subir documentos',
  'documents:manage': 'Gestionar todos los documentos',
  'analytics:use': 'Consultar datos, indicadores e informes',
  'datasets:upload': 'Subir conjuntos de datos',
  'datasets:manage': 'Gestionar todos los conjuntos de datos',
  'agents:use': 'Encargar tareas a agentes y aprobar sus acciones',
  'agents:manage': 'Configurar agentes y ver su actividad',
  'meetings:use': 'Registrar y analizar sus reuniones',
  'meetings:manage': 'Política de reuniones, conservación y eliminación controlada',
  'integrations:manage': 'Configurar las integraciones con Teams, Google Meet y Zoom',
  'privacy:manage': 'Atender solicitudes de privacidad de los titulares'
}

function RoleChecks({ roles, value, onChange, assignable }: {
  roles: Role[]; value: string[]; onChange: (v: string[]) => void; assignable: (r: Role) => boolean
}) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-[13px] font-medium text-tx-2">Roles</legend>
      {roles.map((r) => {
        const allowed = assignable(r)
        return (
          <label key={r.key} className={cx('flex items-start gap-3 rounded-xl border border-line px-3 py-2.5', allowed ? 'cursor-pointer hover:bg-soft' : 'opacity-50')}>
            <input type="checkbox" className="mt-1 accent-[var(--coral)]" disabled={!allowed}
              checked={value.includes(r.key)}
              onChange={(e) => onChange(e.target.checked ? [...value, r.key] : value.filter((k) => k !== r.key))} />
            <span>
              <span className="block text-sm font-medium">{roleLabel(r.key)}</span>
              <span className="block text-[13px] text-tx-3">{r.description}</span>
            </span>
          </label>
        )
      })}
    </fieldset>
  )
}

/** UI hint only: the server enforces the same anti-escalation rules. */
function useAssignable() {
  const { me } = useAuth()
  return (r: Role) => !!me && (r.key === 'owner' ? me.roles.includes('owner') : r.permissions.every((p) => me.permissions.includes(p)))
}

function deptOptions(depts: Department[]) {
  return [{ value: '', label: 'Sin departamento' }, ...depts.map((d) => ({ value: d.id, label: d.name }))]
}

function AddUserDialog({ open, onClose, roles, depts, onCreated }: {
  open: boolean; onClose: () => void; roles: Role[]; depts: Department[]; onCreated: () => void
}) {
  const assignable = useAssignable()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [roleKeys, setRoleKeys] = useState<string[]>(['member'])
  const [dept, setDept] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ name: string; temp: string | null } | null>(null)

  function close() {
    setEmail(''); setName(''); setRoleKeys(['member']); setDept(''); setError(null); setResult(null)
    onClose()
  }

  return (
    <Dialog open={open} onClose={close} title={result ? 'Usuario añadido' : 'Añadir usuario'}>
      {result ? (
        <div className="flex flex-col gap-4">
          {result.temp ? (
            <>
              <p className="text-sm text-tx-2">
                Entregue esta contraseña temporal a {result.name} por un canal seguro. Deberá cambiarla en su primer
                acceso. <strong className="font-medium text-ink">No se volverá a mostrar.</strong>
              </p>
              <SecretReveal label="Contraseña temporal" value={result.temp} />
            </>
          ) : (
            <p className="text-sm text-tx-2">
              {result.name} ya tenía una cuenta en CORPUS AI y se añadió a su organización con su contraseña actual.
            </p>
          )}
          <Button className="self-end" onClick={close}>Listo</Button>
        </div>
      ) : (
        <form className="flex flex-col gap-4" onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true); setError(null)
          try {
            const r = await api<{ member: Member; temporary_password: string | null }>('/api/admin/users', {
              method: 'POST',
              body: { email: email.trim(), full_name: name.trim(), role_keys: roleKeys, department_id: dept || null },
            })
            setResult({ name: r.member.full_name, temp: r.temporary_password })
            onCreated()
          } catch (err) {
            setError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <FormError message={error} />
          <Field id="new-email" label="Correo electrónico" type="email" maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} />
          <Field id="new-name" label="Nombre completo" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          <RoleChecks roles={roles} value={roleKeys} onChange={setRoleKeys} assignable={assignable} />
          <Select id="new-dept" label="Departamento" value={dept} onChange={setDept} options={deptOptions(depts)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={!email.includes('@') || name.trim().length < 2}>Añadir</Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}

function EditUserDialog({ member, onClose, roles, depts, onSaved }: {
  member: Member | null; onClose: () => void; roles: Role[]; depts: Department[]; onSaved: () => void
}) {
  const { can } = useAuth()
  const toast = useToast()
  const assignable = useAssignable()
  const [roleKeys, setRoleKeys] = useState<string[]>([])
  const [status, setStatus] = useState<'active' | 'suspended'>('active')
  const [dept, setDept] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [temp, setTemp] = useState<string | null>(null)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)

  if (member && loadedFor !== member.id) {
    setLoadedFor(member.id)
    setRoleKeys(member.roles)
    setStatus(member.status)
    setDept(member.department_id ?? '')
    setError(null)
    setTemp(null)
  }

  function close() {
    setLoadedFor(null)
    onClose()
  }

  async function act(key: string, fn: () => Promise<void>) {
    setBusy(key); setError(null)
    try { await fn() } catch (e) { setError(errorMessage(e)) } finally { setBusy(null) }
  }

  const manage = can('users:manage')
  return (
    <Dialog open={!!member} onClose={close} title={member ? member.full_name : ''}>
      {member && (
        <div className="flex flex-col gap-4">
          <p className="-mt-2 text-sm text-tx-3">{member.email}</p>
          <FormError message={error} />
          {temp && <SecretReveal label="Nueva contraseña temporal (se muestra una sola vez)" value={temp} />}
          {manage && (
            <>
              <RoleChecks roles={roles} value={roleKeys} onChange={setRoleKeys} assignable={assignable} />
              <div className="grid gap-3 sm:grid-cols-2">
                <Select id="edit-status" label="Estado" value={status} onChange={(v) => setStatus(v as 'active' | 'suspended')}
                  options={[{ value: 'active', label: 'Activo' }, { value: 'suspended', label: 'Suspendido' }]} />
                <Select id="edit-dept" label="Departamento" value={dept} onChange={setDept} options={deptOptions(depts)} />
              </div>
              <Button loading={busy === 'save'} disabled={roleKeys.length === 0} onClick={() => act('save', async () => {
                await api(`/api/admin/users/${encodeURIComponent(member.id)}`, {
                  method: 'PATCH', body: { role_keys: roleKeys, status, department_id: dept || null },
                })
                toast('success', 'Cambios guardados.')
                onSaved()
                close()
              })}>Guardar cambios</Button>
            </>
          )}
          <div className="flex flex-wrap gap-2 border-t border-line pt-4">
            {manage && (
              <Button size="sm" variant="secondary" loading={busy === 'reset'} onClick={() => act('reset', async () => {
                const r = await api<{ temporary_password: string }>(`/api/admin/users/${encodeURIComponent(member.id)}/reset-password`, { method: 'POST' })
                setTemp(r.temporary_password)
                toast('info', 'Contraseña restablecida. Sus sesiones se cerraron.')
                onSaved()
              })}>Restablecer contraseña</Button>
            )}
            {can('security:manage') && (
              <Button size="sm" variant="danger" loading={busy === 'revoke'} onClick={() => act('revoke', async () => {
                const r = await api<{ message: string }>(`/api/admin/users/${encodeURIComponent(member.id)}/revoke-sessions`, { method: 'POST' })
                toast('success', r.message)
              })}>Cerrar todas sus sesiones</Button>
            )}
          </div>
        </div>
      )}
    </Dialog>
  )
}

function UsersTab() {
  const { me, can } = useAuth()
  const users = useApi<Member[]>('/api/admin/users')
  const roles = useApi<Role[]>(can('roles:read') ? '/api/admin/roles' : null)
  const depts = useApi<Department[]>('/api/admin/departments')
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<Member | null>(null)
  const [query, setQuery] = useState('')

  const q = query.trim().toLowerCase()
  const list = (users.data ?? []).filter((m) => !q || m.full_name.toLowerCase().includes(q) || m.email.toLowerCase().includes(q))
  const canEdit = can('users:manage') || can('security:manage')

  return (
    <Card title="Usuarios" action={can('users:manage') && roles.data && (
      <Button size="sm" onClick={() => setAdding(true)}>Añadir usuario</Button>)}>
      <input type="search" aria-label="Buscar usuarios" placeholder="Buscar por nombre o correo" value={query}
        onChange={(e) => setQuery(e.target.value)}
        className="mb-4 h-10 w-full rounded-full border border-line bg-soft px-4 text-sm outline-none focus:border-ink sm:w-80" />
      {users.loading ? <LoadingRows rows={4} /> : users.error ? <ErrorState message={users.error} onRetry={users.reload} /> :
        list.length === 0 ? <EmptyState title={q ? 'Ningún usuario coincide' : 'Aún no hay usuarios'} /> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="text-left text-[12px] text-tx-3">
                <tr><th className="py-2 font-medium">Persona</th><th className="font-medium">Roles</th><th className="font-medium">Departamento</th><th className="font-medium">Estado</th><th className="font-medium">Último acceso</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-line-2">
                {list.map((m) => {
                  const self = m.user_id === me?.id
                  return (
                    <tr key={m.id}>
                      <td className="py-3 pr-3"><p className="font-medium">{m.full_name}{self && <span className="text-tx-3"> (usted)</span>}</p><p className="text-[13px] text-tx-3">{m.email}</p></td>
                      <td className="pr-3">{m.roles.map(roleLabel).join(', ') || '—'}</td>
                      <td className="pr-3 text-tx-2">{m.department ?? '—'}</td>
                      <td className="pr-3">
                        <span className="flex flex-wrap gap-1">
                          {m.status === 'active' ? <Badge tone="good">Activo</Badge> : <Badge tone="bad">Suspendido</Badge>}
                          {m.locked && <Badge tone="bad">Bloqueado</Badge>}
                          {!m.mfa_enabled && <Badge tone="warn">Sin 2 pasos</Badge>}
                        </span>
                      </td>
                      <td className="whitespace-nowrap pr-3 text-tx-3">{formatRelative(m.last_login_at)}</td>
                      <td className="text-right">
                        {canEdit && !self && roles.data && depts.data && (
                          <Button size="sm" variant="ghost" onClick={() => setEditing(m)}>Gestionar</Button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      <AddUserDialog open={adding} onClose={() => setAdding(false)} roles={roles.data ?? []} depts={depts.data ?? []} onCreated={users.reload} />
      <EditUserDialog member={editing} onClose={() => setEditing(null)} roles={roles.data ?? []} depts={depts.data ?? []} onSaved={users.reload} />
    </Card>
  )
}

function RolesTab() {
  const { data, loading, error, reload } = useApi<Role[]>('/api/admin/roles')
  return (
    <Card title="Roles y permisos">
      <p className="mb-4 text-[13px] text-tx-3">Los roles del sistema son fijos en esta fase. Los permisos se comprueban en el servidor en cada solicitud.</p>
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {(data ?? []).map((r) => (
            <div key={r.key} className="rounded-2xl bg-soft p-4">
              <p className="font-display font-semibold">{roleLabel(r.key)}</p>
              <p className="mt-0.5 text-[13px] text-tx-3">{r.description}</p>
              <ul className="mt-3 flex flex-wrap gap-1.5">
                {r.permissions.length === 0 ? <li className="text-[13px] text-tx-3">Sin permisos administrativos</li> :
                  r.permissions.map((p) => <li key={p}><Badge>{PERMISSION_LABEL[p] ?? p}</Badge></li>)}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Card>
  )
}

function DepartmentsTab() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, loading, error, reload } = useApi<Department[]>('/api/admin/departments')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [editing, setEditing] = useState<Department | null>(null)
  const [deleting, setDeleting] = useState<Department | null>(null)
  const [newName, setNewName] = useState('')
  const [rowError, setRowError] = useState<string | null>(null)

  return (
    <Card title="Departamentos">
      {can('departments:manage') && (
        <form className="mb-5 flex flex-wrap items-end gap-3" onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true); setFormError(null)
          try {
            await api('/api/admin/departments', { method: 'POST', body: { name: name.trim() } })
            setName('')
            toast('success', 'Departamento creado.')
            reload()
          } catch (err) {
            setFormError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <Field id="dept-name" label="Nuevo departamento" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} className="min-w-[240px] flex-1" />
          <Button type="submit" loading={busy} disabled={name.trim().length < 2} className="h-11">Crear</Button>
          <div className="w-full"><FormError message={formError} /></div>
        </form>
      )}
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> :
        data && data.length > 0 ? (
          <ul className="divide-y divide-line">
            {data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span className="flex items-center gap-2.5">
                  <span className="text-sm font-medium">{d.name}</span>
                  {d.members != null && <Badge>{d.members === 1 ? '1 persona' : `${d.members} personas`}</Badge>}
                </span>
                {can('departments:manage') && (
                  <span className="flex gap-2">
                    <Button size="sm" variant="ghost" onClick={() => { setEditing(d); setNewName(d.name); setRowError(null) }}>Renombrar</Button>
                    <Button size="sm" variant="ghost" onClick={() => setDeleting(d)}>Eliminar</Button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : <EmptyState title="Aún no hay departamentos" />}
      <Dialog open={editing !== null} onClose={() => setEditing(null)} title="Renombrar departamento">
        <form className="flex flex-col gap-4" onSubmit={async (e) => {
          e.preventDefault()
          if (!editing) return
          setBusy(true); setRowError(null)
          try {
            await api(`/api/admin/departments/${editing.id}`, { method: 'PATCH', body: { name: newName.trim() } })
            toast('success', 'Departamento renombrado.')
            setEditing(null)
            reload()
          } catch (err) {
            setRowError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <FormError message={rowError} />
          <Field id="dept-rename" label="Nombre" maxLength={120} value={newName} onChange={(e) => setNewName(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setEditing(null)}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={newName.trim().length < 2}>Guardar</Button>
          </div>
        </form>
      </Dialog>
      <Dialog open={deleting !== null} onClose={() => { setDeleting(null); setRowError(null) }} title="Eliminar departamento">
        <div className="flex flex-col gap-4">
          <FormError message={rowError} />
          <p className="text-sm text-tx-2">
            Se eliminará <strong>{deleting?.name}</strong>. Solo es posible si no tiene personas ni documentos asignados;
            la acción queda en la auditoría.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => { setDeleting(null); setRowError(null) }}>Cancelar</Button>
            <Button variant="danger" loading={busy} onClick={async () => {
              if (!deleting) return
              setBusy(true); setRowError(null)
              try {
                await api(`/api/admin/departments/${deleting.id}`, { method: 'DELETE' })
                toast('success', 'Departamento eliminado.')
                setDeleting(null)
                reload()
              } catch (err) {
                setRowError(errorMessage(err))
              } finally {
                setBusy(false)
              }
            }}>Eliminar</Button>
          </div>
        </div>
      </Dialog>
    </Card>
  )
}

function Pager({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (o: number) => void }) {
  if (total <= limit) return null
  return (
    <div className="mt-4 flex items-center justify-between text-[13px] text-tx-3">
      <span className="num">{offset + 1}–{Math.min(offset + limit, total)} de {total}</span>
      <span className="flex gap-2">
        <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Anterior</Button>
        <Button size="sm" variant="secondary" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Siguiente</Button>
      </span>
    </div>
  )
}

const LIMIT = 25
const AUDIT_ACTIONS = ['auth.login', 'auth.mfa', 'auth.logout', 'auth.refresh', 'auth.password_change', 'authz.check',
  'sessions.revoke', 'sessions.revoke_others', 'sessions.admin_revoke', 'mfa.setup_started', 'mfa.enabled', 'mfa.disable',
  'mfa.disabled', 'mfa.recovery_codes_regenerated', 'users.add', 'users.update', 'users.password_reset', 'users.manage_denied', 'departments.create',
  'departments.update', 'departments.delete', 'org.settings', 'org.bootstrap', 'knowledge.create', 'knowledge.update', 'knowledge.delete',
  'knowledge.add_document', 'knowledge.remove_document', 'documents.compare', 'chat.export', 'reports.export']

function AuditTab() {
  const [offset, setOffset] = useState(0)
  const [action, setAction] = useState('')
  const qs = new URLSearchParams({ limit: String(LIMIT), offset: String(offset), ...(action ? { action } : {}) })
  const { data, loading, error, reload } = useApi<Page<AuditEntry>>(`/api/admin/audit?${qs}`)
  return (
    <Card title="Registro de auditoría">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-lg text-[13px] text-tx-3">Registro encadenado e inmutable: la base de datos impide modificar o borrar entradas.</p>
        <Select id="audit-action" label="Acción" value={action} className="w-64"
          onChange={(v) => { setAction(v); setOffset(0) }}
          options={[{ value: '', label: 'Todas' }, ...AUDIT_ACTIONS.map((a) => ({ value: a, label: actionLabel(a) }))]} />
      </div>
      {loading ? <LoadingRows rows={5} /> : error ? <ErrorState message={error} onRetry={reload} /> :
        data && data.items.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-sm">
              <thead className="text-left text-[12px] text-tx-3">
                <tr><th className="py-2 font-medium">Fecha</th><th className="font-medium">Quién</th><th className="font-medium">Acción</th><th className="font-medium">Resultado</th><th className="font-medium">IP</th></tr>
              </thead>
              <tbody className="divide-y divide-line-2">
                {data.items.map((a) => (
                  <tr key={a.id}>
                    <td className="num whitespace-nowrap py-2.5 pr-3 text-tx-3">{formatDateTime(a.created_at)}</td>
                    <td className="pr-3">{a.actor_name ?? (a.actor_type === 'system' ? 'Sistema' : 'Anónimo')}</td>
                    <td className="pr-3">{actionLabel(a.action)}</td>
                    <td className="pr-3"><Badge tone={a.outcome === 'success' ? 'good' : 'bad'}>{OUTCOME_LABEL[a.outcome]}</Badge></td>
                    <td className="num text-tx-3">{a.ip_address ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="No hay registros para este filtro" />}
      {data && <Pager offset={offset} limit={LIMIT} total={data.total} onChange={setOffset} />}
    </Card>
  )
}

function AiTab() {
  const toast = useToast()
  const settings = useApi<AiSettings>('/api/admin/ai')
  const usage = useApi<UsageRow[]>('/api/admin/ai/usage')
  const [confirming, setConfirming] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [busy, setBusy] = useState(false)
  const [limit, setLimit] = useState<string | null>(null)

  async function patch(body: Record<string, unknown>, ok: string) {
    setBusy(true)
    try {
      settings.setData(await api<AiSettings>('/api/admin/ai', { method: 'PATCH', body }))
      toast('success', ok)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  if (settings.loading) return <Card title="Inteligencia artificial"><LoadingRows /></Card>
  if (settings.error) return <Card title="Inteligencia artificial"><ErrorState message={settings.error} onRetry={settings.reload} /></Card>
  const s = settings.data!
  const limitValue = limit ?? (s.monthly_token_limit?.toString() ?? '')

  return (
    <div className="flex flex-col gap-6">
      <Card title="Autorización del proveedor de IA" action={s.enabled ? <Badge tone="good">Habilitado</Badge> : <Badge tone="warn">Deshabilitado</Badge>}>
        <div className="flex flex-col gap-4 text-sm">
          <p className="text-tx-2">
            Proveedor: <strong className="font-medium text-ink">{s.provider}</strong> · modelo <code className="font-mono text-[13px]">{s.model}</code>
          </p>
          {s.enabled ? (
            <>
              <p className="text-tx-2">Autorizado por {s.authorized_by_name ?? '—'} el {formatDateTime(s.authorized_at)}.</p>
              <Button variant="danger" className="self-start" loading={busy}
                onClick={() => patch({ enabled: false }, 'El asistente quedó deshabilitado.')}>Deshabilitar el asistente</Button>
            </>
          ) : (
            <Button className="self-start" onClick={() => { setAccepted(false); setConfirming(true) }}>Revisar y autorizar</Button>
          )}
        </div>
      </Card>

      <Card title="Qué puede consultar">
        <div className="flex flex-col gap-4">
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={s.allow_documents} disabled={busy}
              onChange={(e) => patch({ allow_documents: e.target.checked }, 'Preferencia guardada.')} />
            <span>
              <span className="block font-medium">Responder con base en los documentos</span>
              <span className="block text-[13px] text-tx-3">Solo se envían fragmentos de documentos que la persona que pregunta ya puede ver.</span>
            </span>
          </label>
          <Select id="ai-max-class" label="Clasificación máxima que puede salir hacia el proveedor" value={s.max_classification} className="max-w-sm"
            onChange={(v) => patch({ max_classification: v }, 'Límite de clasificación guardado.')}
            options={[{ value: 'publico', label: 'Solo públicos' }, { value: 'interno', label: 'Públicos e internos' },
              { value: 'confidencial', label: 'Hasta confidenciales' }]} />
          <p className="-mt-2 text-[13px] text-tx-3">Los documentos «Restringidos» nunca se envían, sin importar esta opción.</p>
        </div>
      </Card>

      <Card title="Consumo de este mes">
        <form className="mb-5 flex flex-wrap items-end gap-3" onSubmit={(e) => {
          e.preventDefault()
          const n = limitValue.trim() ? Number(limitValue) : null
          if (n !== null && (!Number.isInteger(n) || n < 1000)) { toast('error', 'El límite debe ser un número entero de al menos 1.000.'); return }
          void patch({ monthly_token_limit: n }, n ? 'Límite mensual guardado.' : 'Límite mensual eliminado.')
          setLimit(null)
        }}>
          <Field id="ai-limit" label="Límite mensual de tokens (vacío = sin límite)" inputMode="numeric" className="w-72"
            value={limitValue} onChange={(e) => setLimit(e.target.value.replace(/\D/g, ''))} />
          <Button type="submit" variant="secondary" className="h-11" loading={busy}>Guardar límite</Button>
        </form>
        <p className="mb-3 text-sm text-tx-2">
          Usados este mes: <strong className="num font-medium text-ink">{formatNumber(s.month_tokens)}</strong> tokens
          {s.monthly_token_limit ? ` de ${formatNumber(s.monthly_token_limit)}` : ''}.
        </p>
        {usage.loading ? <LoadingRows /> : usage.error ? <ErrorState message={usage.error} onRetry={usage.reload} /> :
          (usage.data ?? []).length === 0 ? <EmptyState title="Sin consumo este mes" /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] text-sm">
                <thead className="text-left text-[12px] text-tx-3">
                  <tr><th className="py-2 font-medium">Persona</th><th className="text-right font-medium">Consultas</th><th className="text-right font-medium">Tokens de entrada</th><th className="text-right font-medium">Desde caché</th><th className="text-right font-medium">Tokens de salida</th></tr>
                </thead>
                <tbody className="num divide-y divide-line-2">
                  {usage.data!.map((u) => (
                    <tr key={u.user_id}>
                      <td className="py-2.5">{u.full_name ?? '—'}</td>
                      <td className="text-right">{formatNumber(u.requests)}</td>
                      <td className="text-right">{formatNumber(u.input_tokens)}</td>
                      <td className="text-right text-tx-3">{formatNumber(u.cache_read_tokens)}</td>
                      <td className="text-right">{formatNumber(u.output_tokens)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      <Dialog open={confirming} onClose={() => setConfirming(false)} title="Autorizar el uso de IA">
        <div className="flex flex-col gap-4 text-sm text-tx-2">
          <p>Al habilitar el asistente, CORPUS AI enviará a {s.provider}:</p>
          <ul className="list-disc space-y-1 pl-5">
            <li>Las preguntas que escriban las personas de su organización y el historial de cada conversación.</li>
            <li>Fragmentos de los documentos que la persona que pregunta ya puede ver, hasta la clasificación que usted defina.</li>
            <li>Cuando se usan agentes: las tareas que les encarguen y los resultados de sus consultas a documentos, datos e
              indicadores, con la misma restricción de acceso y clasificación.</li>
          </ul>
          <p>Protecciones que se mantienen: los documentos y datos restringidos nunca se envían; se ocultan contraseñas, claves y
            números de tarjeta; el asistente no tiene herramientas; los agentes solo usan herramientas fijas con los permisos de
            cada persona y nada se crea sin su aprobación; y cada operación queda auditada sin guardar su contenido en el registro.</p>
          <p>Según sus condiciones comerciales, Anthropic no usa los datos enviados por la API para entrenar sus modelos y
            los conserva por un periodo limitado; revise el contrato de su organización con el proveedor.</p>
          <label className="flex items-start gap-3 rounded-xl border border-line p-3">
            <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>Entiendo lo anterior y, como propietario, autorizo el envío de esta información al proveedor.</span>
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setConfirming(false)}>Cancelar</Button>
            <Button disabled={!accepted} loading={busy} onClick={async () => {
              await patch({ enabled: true }, 'Asistente habilitado.')
              setConfirming(false)
            }}>Autorizar y habilitar</Button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}

export default function Admin() {
  const { me, can } = useAuth()
  const [params] = useSearchParams()
  const tabs: Array<{ key: string; label: string; show: boolean; el: ReactNode }> = [
    { key: 'users', label: 'Usuarios', show: can('users:read'), el: <UsersTab /> },
    { key: 'roles', label: 'Roles', show: can('roles:read'), el: <RolesTab /> },
    { key: 'depts', label: 'Departamentos', show: can('users:read'), el: <DepartmentsTab /> },
    { key: 'organizacion', label: 'Organización', show: can('org:manage'), el: <OrganizationAdminTab /> },
    { key: 'audit', label: 'Auditoría', show: can('audit:read'), el: <AuditTab /> },
    { key: 'security', label: 'Seguridad', show: can('security:read'), el: <SecurityAdminTab /> },
    { key: 'privacidad', label: 'Privacidad', show: can('privacy:manage'), el: <PrivacyAdminTab /> },
    { key: 'ia', label: 'IA', show: can('ai:configure'), el: <AiTab /> },
    { key: 'agentes', label: 'Agentes', show: can('agents:manage'), el: <AgentsAdminTab /> },
    { key: 'reuniones', label: 'Reuniones', show: can('meetings:manage'), el: <MeetingsAdminTab /> },
    { key: 'integraciones', label: 'Integraciones', show: can('integrations:manage'), el: <IntegrationsAdminTab /> },
  ]
  const visible = tabs.filter((t) => t.show)
  const requested = params.get('tab')
  const [active, setActive] = useState(visible.some((t) => t.key === requested) ? requested! : visible[0]?.key)
  const current = visible.find((t) => t.key === active) ?? visible[0]

  if (!current) return <EmptyState title="No tiene permisos de administración" />
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-[32px] font-semibold tracking-tight">Administración</h1>
        <p className="text-[15px] text-tx-3">{me?.organization.name}</p>
      </header>
      <div role="tablist" aria-label="Secciones de administración" className="flex gap-1 overflow-x-auto">
        {visible.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={t.key === current.key}
            onClick={() => setActive(t.key)}
            className={cx('whitespace-nowrap rounded-full px-4 py-1.5 text-sm font-medium transition',
              t.key === current.key ? 'bg-inverse text-inverse-tx' : 'border border-line bg-surface text-tx-2 hover:text-ink')}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel">{current.el}</div>
    </div>
  )
}
