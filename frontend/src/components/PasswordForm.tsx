import { useState, type FormEvent } from 'react'
import { errorMessage } from '../hooks/useApi'
import { api, ApiError } from '../services/api'
import { Button, Field, FormError } from './ui'

/** Mirrors the server policy for instant feedback; the server remains the authority. */
function localChecks(pw: string): string[] {
  const issues: string[] = []
  if (pw.length < 12) issues.push('Al menos 12 caracteres')
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length
  if (classes < 3) issues.push('Combine al menos 3 de: minúsculas, mayúsculas, números y símbolos')
  return issues
}

export default function PasswordForm({ onDone, submitLabel = 'Cambiar contraseña' }: {
  onDone: (message: string) => void
  submitLabel?: string
}) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [serverIssues, setServerIssues] = useState<string[]>([])
  const [busy, setBusy] = useState(false)

  const issues = next ? localChecks(next) : []
  const mismatch = confirm.length > 0 && confirm !== next

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setServerIssues([])
    setBusy(true)
    try {
      const r = await api<{ message: string }>('/api/me/password', {
        method: 'POST',
        body: { current_password: current, new_password: next },
      })
      setCurrent('')
      setNext('')
      setConfirm('')
      onDone(r.message)
    } catch (err) {
      setError(errorMessage(err))
      const list = err instanceof ApiError ? err.details?.rules : undefined
      if (Array.isArray(list)) setServerIssues(list.map(String))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <FormError message={error} />
      {serverIssues.length > 0 && (
        <ul className="list-disc pl-5 text-[13px] text-coral-ink">
          {serverIssues.map((i) => <li key={i}>{i}</li>)}
        </ul>
      )}
      <Field id="pw-current" label="Contraseña actual" type="password" autoComplete="current-password"
        maxLength={256} value={current} onChange={(e) => setCurrent(e.target.value)} />
      <Field id="pw-new" label="Nueva contraseña" type="password" autoComplete="new-password" maxLength={256}
        value={next} onChange={(e) => setNext(e.target.value)}
        hint={issues.length ? issues.join(' · ') : next ? 'Cumple los requisitos básicos.' : 'Mínimo 12 caracteres; evite frases comunes y su nombre o correo.'} />
      <Field id="pw-confirm" label="Repita la nueva contraseña" type="password" autoComplete="new-password"
        maxLength={256} value={confirm} onChange={(e) => setConfirm(e.target.value)}
        error={mismatch ? 'Las contraseñas no coinciden.' : undefined} />
      <Button type="submit" loading={busy} disabled={!current || !next || issues.length > 0 || confirm !== next}>
        {submitLabel}
      </Button>
    </form>
  )
}
