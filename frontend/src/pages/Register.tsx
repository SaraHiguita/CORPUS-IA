import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router'
import { Button, Field, FormError } from '../components/ui'
import { useAuth } from '../context/auth'
import { errorMessage } from '../hooks/useApi'
import { api } from '../services/api'
import { AuthShell } from './Login'

function slugify(text: string): string {
  return text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
}

export default function Register() {
  const { me, reload } = useAuth()
  const navigate = useNavigate()
  const [orgName, setOrgName] = useState('')
  const [orgSlug, setOrgSlug] = useState('')
  const [slugEdited, setSlugEdited] = useState(false)
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (me) return <Navigate to="/" replace />

  function changeOrgName(value: string) {
    setOrgName(value)
    if (!slugEdited) setOrgSlug(slugify(value))
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (password !== confirm) {
      setError('Las contraseñas no coinciden.')
      return
    }
    setError(null)
    setBusy(true)
    try {
      await api('/api/auth/register', {
        method: 'POST',
        body: {
          org_name: orgName.trim(),
          org_slug: orgSlug.trim(),
          full_name: fullName.trim(),
          email: email.trim(),
          password,
        },
      })
      setPassword('')
      setConfirm('')
      await reload()
      navigate('/', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell>
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <div>
          <h2 className="font-display text-[28px] font-semibold tracking-tight">Crear su organización</h2>
          <p className="mt-1.5 text-[15px] text-tx-3">
            Se crea un espacio privado e independiente y usted queda como propietario. Luego podrá invitar a su equipo
            desde Administración y activar el asistente en Administración › IA.
          </p>
        </div>
        <FormError message={error} />
        <Field
          id="org-name"
          label="Nombre de la organización"
          required
          maxLength={200}
          value={orgName}
          onChange={(e) => changeOrgName(e.target.value)}
        />
        <Field
          id="org-slug"
          label="Identificador de la organización"
          hint="Minúsculas, números y guiones; 3 a 80 caracteres. No se puede cambiar después."
          required
          maxLength={80}
          value={orgSlug}
          onChange={(e) => { setSlugEdited(true); setOrgSlug(e.target.value) }}
        />
        <Field
          id="full-name"
          label="Nombre completo"
          autoComplete="name"
          required
          maxLength={200}
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
        />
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
          autoComplete="new-password"
          hint="Mínimo 12 caracteres, al menos tres clases (mayúsculas, minúsculas, números, símbolos); sin su nombre ni correo."
          required
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <Field
          id="confirm"
          label="Confirmar contraseña"
          type="password"
          autoComplete="new-password"
          required
          maxLength={128}
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <Button
          type="submit"
          loading={busy}
          disabled={!orgName || !orgSlug || !fullName || !email || !password || !confirm}
          className="h-11"
        >
          Crear cuenta y organización
        </Button>
        <p className="text-[13px] text-tx-3">
          ¿Ya tiene una cuenta?{' '}
          <Link to="/login" className="text-tx-2 underline underline-offset-4 hover:text-ink">
            Iniciar sesión
          </Link>
        </p>
      </form>
    </AuthShell>
  )
}
