import QRCode from 'qrcode'
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router'
import PasswordForm from '../components/PasswordForm'
import { Badge, Button, Card, CopyButton, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, SecretReveal, Select } from '../components/ui'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api, download } from '../services/api'
import type { Activity, PrivacyKind, PrivacyRequestItem, SessionInfo } from '../types/api'
import { actionLabel, describeDevice, formatDate, formatDateTime, formatRelative, OUTCOME_LABEL, PRIVACY_KIND_LABEL, PRIVACY_STATUS_LABEL, privacyTone, roleLabel } from '../utils/format'

function RecoveryCodes({ codes, onClose }: { codes: string[]; onClose: () => void }) {
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-tx-2">
        Guarde estos códigos en un lugar seguro. Cada uno sirve una vez si pierde su teléfono.
        <strong className="font-medium text-ink"> No se volverán a mostrar.</strong>
      </p>
      <ul className="num grid grid-cols-2 gap-2 rounded-xl border border-line bg-soft p-4 font-mono text-[15px]">
        {codes.map((c) => <li key={c}>{c}</li>)}
      </ul>
      <div className="flex justify-end gap-2">
        <CopyButton value={codes.join('\n')} label="Copiar códigos" />
        <Button onClick={onClose}>Ya los guardé</Button>
      </div>
    </div>
  )
}

function MfaCard() {
  const { me, reload } = useAuth()
  const toast = useToast()
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [mode, setMode] = useState<'none' | 'setup' | 'disable' | 'regen'>('none')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function close() {
    setMode('none')
    setSetup(null)
    setCode('')
    setPassword('')
    setError(null)
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const startSetup = () => run(async () => {
    const r = await api<{ secret: string; otpauth_uri: string }>('/api/me/mfa/setup', { method: 'POST' })
    // QR is rendered in the browser: the secret never goes to a third-party service.
    const qr = await QRCode.toDataURL(r.otpauth_uri, { margin: 1, width: 200, errorCorrectionLevel: 'M' })
    setSetup({ secret: r.secret, qr })
    setMode('setup')
  })

  if (!me) return null
  return (
    <Card eyebrow="Seguridad" title="Verificación en dos pasos" className="scroll-mt-24" action={
      me.mfa_enabled ? <Badge tone="good">Activa</Badge> : <Badge tone="warn">Inactiva</Badge>}>
      <div id="mfa" />
      {me.mfa_enabled ? (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-tx-2">
            Al iniciar sesión se le pide un código de su aplicación de autenticación. Le quedan{' '}
            <strong className="num font-medium text-ink">{me.recovery_codes_left}</strong> códigos de recuperación.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setMode('regen')}>Generar nuevos códigos</Button>
            <Button variant="danger" onClick={() => setMode('disable')}>Desactivar</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-tx-2">
            Añada una segunda comprobación con una aplicación como Microsoft Authenticator, Google Authenticator o
            similar. Al activarla se cerrarán sus sesiones en otros dispositivos.
          </p>
          <FormError message={mode === 'none' ? error : null} />
          <Button className="self-start" loading={busy && mode === 'none'} onClick={startSetup}>Configurar</Button>
        </div>
      )}

      <Dialog open={mode === 'setup' && !!setup} onClose={close} title="Configurar verificación en dos pasos">
        {setup && (
          <form className="flex flex-col gap-4" onSubmit={(e) => {
            e.preventDefault()
            run(async () => {
              const r = await api<{ recovery_codes: string[] }>('/api/me/mfa/enable', { method: 'POST', body: { code: code.trim() } })
              close()
              setCodes(r.recovery_codes)
              await reload()
              toast('success', 'Verificación en dos pasos activada.')
            })
          }}>
            <p className="text-sm text-tx-2">1. Escanee el código con su aplicación de autenticación.</p>
            <img src={setup.qr} alt="Código QR para la aplicación de autenticación" width={200} height={200} className="self-center rounded-xl bg-white p-2" />
            <SecretReveal label="O escriba esta clave" value={setup.secret} />
            <p className="text-sm text-tx-2">2. Escriba el código de 6 dígitos que aparece en la aplicación.</p>
            <FormError message={error} />
            <Field id="mfa-enable-code" label="Código" inputMode="numeric" autoComplete="one-time-code" maxLength={6}
              value={code} onChange={(e) => setCode(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
              <Button type="submit" loading={busy} disabled={code.trim().length !== 6}>Activar</Button>
            </div>
          </form>
        )}
      </Dialog>

      <Dialog open={mode === 'disable'} onClose={close} title="Desactivar verificación en dos pasos">
        <form className="flex flex-col gap-4" onSubmit={(e) => {
          e.preventDefault()
          run(async () => {
            await api('/api/me/mfa/disable', { method: 'POST', body: { password, code: code.trim() } })
            close()
            await reload()
            toast('info', 'Verificación en dos pasos desactivada.')
          })
        }}>
          <p className="text-sm text-tx-2">Su cuenta quedará protegida solo por la contraseña. Este cambio queda registrado.</p>
          <FormError message={error} />
          <Field id="mfa-off-pw" label="Contraseña" type="password" autoComplete="current-password" maxLength={256}
            value={password} onChange={(e) => setPassword(e.target.value)} />
          <Field id="mfa-off-code" label="Código o código de recuperación" autoComplete="one-time-code" maxLength={16}
            value={code} onChange={(e) => setCode(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="submit" variant="danger" loading={busy} disabled={!password || code.trim().length < 6}>Desactivar</Button>
          </div>
        </form>
      </Dialog>

      <Dialog open={mode === 'regen'} onClose={close} title="Generar nuevos códigos de recuperación">
        <form className="flex flex-col gap-4" onSubmit={(e) => {
          e.preventDefault()
          run(async () => {
            const r = await api<{ recovery_codes: string[] }>('/api/me/mfa/recovery-codes', { method: 'POST', body: { code: code.trim() } })
            close()
            setCodes(r.recovery_codes)
            await reload()
          })
        }}>
          <p className="text-sm text-tx-2">Los códigos anteriores dejarán de funcionar.</p>
          <FormError message={error} />
          <Field id="mfa-regen-code" label="Código de su aplicación" inputMode="numeric" autoComplete="one-time-code"
            maxLength={16} value={code} onChange={(e) => setCode(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={code.trim().length < 6}>Generar</Button>
          </div>
        </form>
      </Dialog>

      <Dialog open={!!codes} onClose={() => setCodes(null)} title="Sus códigos de recuperación">
        {codes && <RecoveryCodes codes={codes} onClose={() => setCodes(null)} />}
      </Dialog>
    </Card>
  )
}

function SessionsCard() {
  const toast = useToast()
  const { data, loading, error, reload } = useApi<SessionInfo[]>('/api/me/sessions')
  const [busy, setBusy] = useState<string | null>(null)

  async function act(key: string, fn: () => Promise<{ message?: string } | unknown>, ok: string) {
    setBusy(key)
    try {
      await fn()
      toast('success', ok)
      reload()
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const others = (data ?? []).filter((s) => !s.current)
  return (
    <Card eyebrow="Acceso" title="Sesiones abiertas" className="scroll-mt-24" action={others.length > 0 && (
      <Button size="sm" variant="secondary" loading={busy === 'all'}
        onClick={() => act('all', () => api('/api/me/sessions/revoke-others', { method: 'POST' }), 'Se cerraron las demás sesiones.')}>
        Cerrar las demás
      </Button>)}>
      <div id="sesiones" />
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> : (
        <ul className="divide-y divide-line-2">
          {(data ?? []).map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div>
                <p className="flex items-center gap-2 text-sm font-medium">
                  {describeDevice(s.user_agent)}
                  {s.current && <Badge tone="good">Esta sesión</Badge>}
                  {s.mfa_verified && <Badge>2 pasos</Badge>}
                </p>
                <p className="mt-0.5 text-[13px] text-tx-3">
                  {s.ip_address ?? 'IP desconocida'} · iniciada {formatDateTime(s.created_at)} · activa {formatRelative(s.last_seen_at)}
                </p>
              </div>
              {!s.current && (
                <Button size="sm" variant="ghost" loading={busy === s.id}
                  onClick={() => act(s.id, () => api(`/api/me/sessions/${encodeURIComponent(s.id)}`, { method: 'DELETE' }), 'Sesión cerrada.')}>
                  Cerrar
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function ActivityCard() {
  const { data, loading, error, reload } = useApi<Activity[]>('/api/me/activity')
  return (
    <Card eyebrow="Transparencia" title="Su actividad registrada" className="scroll-mt-24">
      <div id="actividad" />
      <p className="mb-3 text-[13px] text-tx-3">Las últimas 100 acciones realizadas con su cuenta. El registro no se puede modificar.</p>
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> :
        data && data.length > 0 ? (
          <div className="max-h-[420px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-surface text-left text-[12px] text-tx-3">
                <tr><th className="py-2 font-medium">Acción</th><th className="font-medium">Resultado</th><th className="hidden font-medium sm:table-cell">IP</th><th className="text-right font-medium">Fecha</th></tr>
              </thead>
              <tbody className="divide-y divide-line-2">
                {data.map((a) => (
                  <tr key={a.id}>
                    <td className="py-2.5 pr-3">{actionLabel(a.action)}</td>
                    <td><Badge tone={a.outcome === 'success' ? 'good' : 'bad'}>{OUTCOME_LABEL[a.outcome]}</Badge></td>
                    <td className="num hidden text-tx-3 sm:table-cell">{a.ip_address ?? '—'}</td>
                    <td className="num whitespace-nowrap text-right text-tx-3">{formatDateTime(a.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="Sin actividad registrada" />}
    </Card>
  )
}

function PrivacyCard() {
  const toast = useToast()
  const contact = useAuth().me?.organization.privacy_contact ?? null
  const { data, loading, error, reload } = useApi<PrivacyRequestItem[]>('/api/me/privacy-requests')
  const [kind, setKind] = useState<PrivacyKind>('consulta')
  const [detail, setDetail] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  async function exportData() {
    setBusy('export')
    try {
      await download('/api/me/data-export', 'mis-datos-corpus-ai.json')
      toast('success', 'Descarga lista. La descarga quedó registrada en su actividad.')
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy('send')
    setFormError(null)
    try {
      await api('/api/me/privacy-requests', { method: 'POST', body: { kind, detail } })
      setDetail('')
      toast('success', 'Solicitud registrada. Verá aquí la respuesta.')
      reload()
    } catch (err) {
      setFormError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card eyebrow="Privacidad" title="Sus datos y sus derechos" className="scroll-mt-24">
      <div id="privacidad" />
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="flex flex-col gap-3 text-sm">
          <p className="text-tx-2">
            Descargue una copia de lo que CORPUS AI conserva sobre usted en esta organización: perfil, roles y permisos,
            sesiones, actividad, conversaciones, documentos y reuniones propias, tareas de agentes e integraciones autorizadas.
          </p>
          <Button variant="ghost" className="self-start" loading={busy === 'export'} onClick={exportData}>Descargar mis datos (JSON)</Button>
          <p className="text-[13px] text-tx-3">
            Puede cerrar sus sesiones, desactivar la verificación en dos pasos y desconectar Teams, Meet o Zoom en cualquier momento desde esta página y desde Reuniones.
          </p>
          {contact && (
            <p className="text-[13px] text-tx-2">
              Contacto de privacidad de su organización:{' '}
              <a className="font-medium text-ink underline underline-offset-2" href={`mailto:${contact}`}>{contact}</a>
            </p>
          )}
        </div>
        <form onSubmit={submit} className="flex flex-col gap-3">
          <Select id="pr-kind" label="Nueva solicitud" value={kind} onChange={(v) => setKind(v as PrivacyKind)}
            options={Object.entries(PRIVACY_KIND_LABEL).map(([value, label]) => ({ value, label }))} />
          <div className="flex flex-col gap-1.5">
            <label htmlFor="pr-detail" className="text-[13px] font-medium text-tx-2">Detalle</label>
            <textarea id="pr-detail" rows={3} maxLength={4000} required value={detail} onChange={(e) => setDetail(e.target.value)}
              className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" />
          </div>
          <FormError message={formError} />
          <Button type="submit" className="self-start" disabled={!detail.trim()} loading={busy === 'send'}>Enviar solicitud</Button>
        </form>
      </div>
      <div className="mt-5 border-t border-line-2 pt-4">
        {loading ? <LoadingRows rows={2} /> : error ? <ErrorState message={error} onRetry={reload} /> :
          (data ?? []).length === 0 ? <p className="text-[13px] text-tx-3">No ha enviado solicitudes.</p> : (
            <ul className="divide-y divide-line-2 text-sm">
              {data!.map((r) => (
                <li key={r.id} className="flex flex-col gap-1 py-3">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{PRIVACY_KIND_LABEL[r.kind]}</span>
                    <Badge tone={privacyTone(r)}>{r.overdue ? 'Vencida' : PRIVACY_STATUS_LABEL[r.status]}</Badge>
                    <span className="num text-[13px] text-tx-3">enviada {formatDateTime(r.created_at)} · respuesta antes del {formatDate(r.due_at)}</span>
                  </span>
                  {r.response && <span className="whitespace-pre-wrap text-tx-2">Respuesta: {r.response}</span>}
                </li>
              ))}
            </ul>
          )}
      </div>
    </Card>
  )
}

export default function Account() {
  const { me } = useAuth()
  const toast = useToast()
  const { hash } = useLocation()

  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.closest('section')?.scrollIntoView({ behavior: 'smooth' })
  }, [hash])

  if (!me) return null
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-[32px] font-semibold tracking-tight">Mi cuenta</h1>
        <p className="text-[15px] text-tx-3">Perfil, contraseña, verificación en dos pasos, sesiones y privacidad.</p>
      </header>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card eyebrow="Perfil" title={me.full_name}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2.5 text-sm">
            <dt className="text-tx-3">Correo</dt><dd className="break-all">{me.email}</dd>
            <dt className="text-tx-3">Organización</dt><dd>{me.organization.name}</dd>
            <dt className="text-tx-3">Roles</dt><dd>{me.roles.map(roleLabel).join(', ') || '—'}</dd>
            <dt className="text-tx-3">Departamento</dt><dd>{me.department ?? '—'}</dd>
            <dt className="text-tx-3">Último acceso</dt><dd>{formatDateTime(me.last_login_at)}</dd>
            <dt className="text-tx-3">Contraseña</dt><dd>cambiada {formatRelative(me.password_changed_at)}</dd>
          </dl>
          <p className="mt-4 text-[13px] text-tx-3">Para corregir su nombre o correo, contacte a un administrador.</p>
        </Card>
        <Card eyebrow="Seguridad" title="Cambiar contraseña">
          <PasswordForm onDone={(m) => toast('success', m)} />
        </Card>
        <MfaCard />
        <SessionsCard />
      </div>
      <ActivityCard />
      <PrivacyCard />
    </div>
  )
}
