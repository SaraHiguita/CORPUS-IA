import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router'
import { Button, Field, FormError, PulseMark } from '../components/ui'
import { useAuth } from '../context/auth'
import { errorMessage } from '../hooks/useApi'
import { Brand, ThemeToggle } from '../layouts/AppLayout'
import { api } from '../services/api'

export function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      <aside className="relative hidden bg-inverse p-12 text-inverse-tx lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto">
        <Brand />
        <div className="flex flex-1 flex-col justify-center py-10">
          <div className="max-w-md">
            <PulseMark live size={40} />
            <h1 className="mt-6 font-display text-[44px] font-semibold leading-[1.05] tracking-tight">
              El conocimiento de su empresa, con criterio y con control.
            </h1>
            <p className="mt-5 text-[15px] leading-relaxed text-inverse-tx-2">
              Cada acceso se verifica en el servidor, cada acción queda registrada y cada organización está aislada de
              las demás.
            </p>
          </div>
        </div>
      </aside>
      <main className="flex flex-col p-6 sm:p-10">
        <div className="flex items-center justify-between">
          <span className="lg:hidden">
            <Brand />
          </span>
          <span className="ml-auto">
            <ThemeToggle />
          </span>
        </div>
        <div className="m-auto w-full max-w-[400px] py-10">{children}</div>
      </main>
    </div>
  )
}

export default function Login() {
  const { me, reload } = useAuth()
  const navigate = useNavigate()
  const [step, setStep] = useState<'password' | 'mfa'>('password')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [useRecovery, setUseRecovery] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (me) return <Navigate to="/" replace />

  async function finish() {
    setPassword('')
    setCode('')
    await reload()
    navigate('/', { replace: true })
  }

  async function submitPassword(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const r = await api<{ status: 'ok' | 'mfa_required' }>('/api/auth/login', {
        method: 'POST',
        body: { email: email.trim(), password },
      })
      if (r.status === 'mfa_required') {
        setPassword('')
        setStep('mfa')
      } else await finish()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function submitCode(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await api('/api/auth/mfa', { method: 'POST', body: { code: code.trim() } })
      await finish()
    } catch (err) {
      setError(errorMessage(err))
      if (err instanceof Error && 'status' in err && (err as { status: number }).status === 401) {
        // challenge expired or invalid: start again
        setStep('password')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell>
      {step === 'password' ? (
        <form onSubmit={submitPassword} className="flex flex-col gap-5" noValidate>
          <div>
            <h2 className="font-display text-[28px] font-semibold tracking-tight">Iniciar sesión</h2>
            <p className="mt-1.5 text-[15px] text-tx-3">Use la cuenta que le entregó el administrador de su organización.</p>
          </div>
          <FormError message={error} />
          <Field
            id="email"
            label="Correo electrónico"
            type="email"
            autoComplete="username"
            required
            maxLength={320}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <Field
            id="password"
            label="Contraseña"
            type="password"
            autoComplete="current-password"
            required
            maxLength={256}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Button type="submit" loading={busy} disabled={!email || !password} className="h-11">
            Continuar
          </Button>
          <p className="text-[13px] text-tx-3">
            ¿Olvidó su contraseña? Pida al administrador de su organización que la restablezca.
          </p>
          <p className="text-[13px] text-tx-3">
            ¿Aún no tiene organización?{' '}
            <Link to="/registro" className="text-tx-2 underline underline-offset-4 hover:text-ink">
              Crear una cuenta
            </Link>
          </p>
        </form>
      ) : (
        <form onSubmit={submitCode} className="flex flex-col gap-5" noValidate>
          <div>
            <h2 className="font-display text-[28px] font-semibold tracking-tight">Verificación en dos pasos</h2>
            <p className="mt-1.5 text-[15px] text-tx-3">
              {useRecovery
                ? 'Escriba uno de sus códigos de recuperación. Cada código funciona una sola vez.'
                : 'Escriba el código de 6 dígitos que muestra su aplicación de autenticación.'}
            </p>
          </div>
          <FormError message={error} />
          <Field
            id="code"
            label={useRecovery ? 'Código de recuperación' : 'Código'}
            inputMode={useRecovery ? 'text' : 'numeric'}
            autoComplete="one-time-code"
            autoFocus
            maxLength={16}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="[&_input]:num [&_input]:tracking-[0.2em]"
          />
          <Button type="submit" loading={busy} disabled={code.trim().length < 6} className="h-11">
            Verificar
          </Button>
          <div className="flex flex-wrap justify-between gap-2 text-[13px]">
            <button type="button" className="text-tx-2 underline underline-offset-4 hover:text-ink" onClick={() => {
              setUseRecovery((r) => !r)
              setCode('')
            }}>
              {useRecovery ? 'Usar la aplicación de autenticación' : 'Usar un código de recuperación'}
            </button>
            <button type="button" className="text-tx-3 hover:text-ink" onClick={() => {
              setStep('password')
              setError(null)
              setCode('')
            }}>
              Volver
            </button>
          </div>
        </form>
      )}
    </AuthShell>
  )
}
