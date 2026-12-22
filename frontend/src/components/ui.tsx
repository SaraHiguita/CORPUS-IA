import { useEffect, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from 'react'

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}

/* ---------- brand ---------- */

export function PulseMark({ live = false, size = 22 }: { live?: boolean; size?: number }) {
  const bars = [0.45, 0.75, 1, 0.7, 0.4]
  return (
    <span
      aria-hidden="true"
      className={cx('inline-flex items-center gap-[2px]', live && 'pulse-live')}
      style={{ height: size }}
    >
      {bars.map((h, i) => (
        <span
          key={i}
          className="pulse-bar block w-[3px] rounded-full bg-coral"
          style={{ height: `${h * 100}%` }}
        />
      ))}
    </span>
  )
}

/* ---------- buttons ---------- */

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'

const VARIANT: Record<Variant, string> = {
  primary: 'bg-inverse text-inverse-tx hover:opacity-90',
  secondary: 'bg-surface text-ink border border-line hover:bg-soft',
  ghost: 'text-tx-2 hover:bg-soft hover:text-ink',
  danger: 'bg-coral-soft text-coral-ink hover:brightness-95',
}

export function Button({
  variant = 'primary',
  size = 'md',
  loading = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md'; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cx(
        'inline-flex items-center justify-center gap-2 rounded-full font-medium transition',
        'disabled:cursor-not-allowed disabled:opacity-50',
        size === 'sm' ? 'h-8 px-3.5 text-[13px]' : 'h-10 px-5 text-sm',
        VARIANT[variant],
        className,
      )}
    >
      {loading && <Spinner />}
      {children}
    </button>
  )
}

export function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="inline-block size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent"
    />
  )
}

/* ---------- forms ---------- */

export function Field({
  label,
  hint,
  error,
  id,
  className,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string; id: string }) {
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined
  return (
    <div className={cx('flex flex-col gap-1.5', className)}>
      <label htmlFor={id} className="text-[13px] font-medium text-tx-2">
        {label}
      </label>
      <input
        id={id}
        {...rest}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={cx(
          'h-11 rounded-xl border bg-surface px-3.5 text-[15px] text-ink outline-none transition',
          'placeholder:text-tx-3 focus:border-ink',
          error ? 'border-coral' : 'border-line',
        )}
      />
      {error ? (
        <p id={`${id}-error`} className="text-[13px] text-coral-ink">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-[13px] text-tx-3">
          {hint}
        </p>
      ) : null}
    </div>
  )
}

export function Select({
  label,
  id,
  value,
  onChange,
  options,
  className,
}: {
  label: string
  id: string
  value: string
  onChange: (v: string) => void
  options: Array<{ value: string; label: string }>
  className?: string
}) {
  return (
    <div className={cx('flex flex-col gap-1.5', className)}>
      <label htmlFor={id} className="text-[13px] font-medium text-tx-2">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 rounded-xl border border-line bg-surface px-3 text-[15px] text-ink outline-none focus:border-ink"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  )
}

export function FormError({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div role="alert" className="rounded-xl bg-coral-soft px-3.5 py-2.5 text-sm text-coral-ink">
      {message}
    </div>
  )
}

/* ---------- surfaces ---------- */

export function Card({
  title,
  eyebrow,
  action,
  children,
  className,
}: {
  title?: ReactNode
  eyebrow?: string
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={cx('rounded-[20px] border border-line bg-surface p-5 sm:p-6', className)}>
      {(title || action) && (
        <header className="mb-4 flex items-start justify-between gap-3">
          <div>
            {eyebrow && <p className="mb-1 text-[12px] font-medium uppercase tracking-wider text-tx-3">{eyebrow}</p>}
            {title && <h2 className="font-display text-lg font-semibold tracking-tight">{title}</h2>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  )
}

type Tone = 'neutral' | 'good' | 'warn' | 'bad'
const TONE: Record<Tone, string> = {
  neutral: 'bg-soft text-tx-2 border border-line',
  good: 'bg-green-soft text-green',
  warn: 'bg-amber-soft text-amber',
  bad: 'bg-coral-soft text-coral-ink',
}

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={cx('inline-flex items-center rounded-full px-2.5 py-0.5 text-[12px] font-medium', TONE[tone])}>
      {children}
    </span>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cx('skeleton h-4', className)} />
}

export function LoadingRows({ rows = 3 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-3" role="status" aria-label="Cargando">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className={i % 2 ? 'w-2/3' : 'w-full'} />
      ))}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-line px-6 py-10 text-center">
      <PulseMark size={18} />
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-sm text-sm text-tx-3">{children}</p>}
    </div>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-2xl bg-coral-soft px-5 py-4 text-coral-ink">
      <p className="text-sm">{message}</p>
      {onRetry && (
        <Button size="sm" variant="secondary" onClick={onRetry}>
          Reintentar
        </Button>
      )}
    </div>
  )
}

/* ---------- dialog ---------- */

export function Dialog({
  open,
  onClose,
  title,
  children,
  wide = false,
}: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (open && !el.open) el.showModal()
    if (!open && el.open) el.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="dialog-title"
      className={cx('m-auto rounded-[20px]', wide ? 'w-[min(980px,calc(100vw-32px))]' : 'w-[min(520px,calc(100vw-32px))]', ' border border-line bg-surface p-0 text-ink shadow-float')}
    >
      {open && (
        <div className="p-6">
          <div className="mb-4 flex items-start justify-between gap-4">
            <h2 id="dialog-title" className="font-display text-lg font-semibold tracking-tight">
              {title}
            </h2>
            <button
              type="button"
              onClick={onClose}
              aria-label="Cerrar"
              className="-mr-2 -mt-1 grid size-8 place-items-center rounded-full text-tx-3 hover:bg-soft hover:text-ink"
            >
              ✕
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  )
}

/** Shows a secret exactly once with a copy button. Nothing is persisted. */
export function SecretReveal({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-line bg-soft p-3.5">
      <p className="mb-1.5 text-[12px] font-medium uppercase tracking-wider text-tx-3">{label}</p>
      <div className="flex items-center justify-between gap-3">
        <code className="num break-all font-mono text-[15px]">{value}</code>
        <CopyButton value={value} />
      </div>
    </div>
  )
}

export function CopyButton({ value, label = 'Copiar' }: { value: string; label?: string }) {
  const [state, setState] = useState<'idle' | 'ok' | 'fail'>('idle')
  return (
    <Button
      size="sm"
      variant="secondary"
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value)
          setState('ok')
        } catch {
          setState('fail')
        }
      }}
    >
      {state === 'ok' ? 'Copiado' : state === 'fail' ? 'No se pudo copiar' : label}
    </Button>
  )
}
