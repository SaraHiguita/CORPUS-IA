import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { cx } from '../components/ui'

type Kind = 'success' | 'error' | 'info'
interface Toast {
  id: number
  kind: Kind
  text: string
}

// Toasts carry short status text only: never secrets, codes or personal data.
const ToastCtx = createContext<((kind: Kind, text: string) => void) | null>(null)

let seq = 0

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((kind: Kind, text: string) => {
    const id = ++seq
    setToasts((t) => [...t.slice(-3), { id, kind, text }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' ? 7000 : 4500)
  }, [])

  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-[min(380px,calc(100vw-40px))] flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.kind === 'error' ? 'alert' : 'status'}
            className={cx(
              'pointer-events-auto flex items-start gap-3 rounded-2xl px-4 py-3 text-sm shadow-float',
              t.kind === 'error' ? 'bg-coral-soft text-coral-ink' : 'bg-inverse text-inverse-tx',
            )}
          >
            <span
              aria-hidden="true"
              className={cx(
                'mt-1.5 size-2 shrink-0 rounded-full',
                t.kind === 'success' ? 'bg-green' : t.kind === 'error' ? 'bg-coral' : 'bg-inverse-tx-2',
              )}
            />
            <span className="flex-1">{t.text}</span>
            <button
              type="button"
              aria-label="Cerrar aviso"
              className="opacity-70 hover:opacity-100"
              onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}
            >
              ✕
            </button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function useToast() {
  const ctx = useContext(ToastCtx)
  if (!ctx) throw new Error('useToast outside ToastProvider')
  return ctx
}
