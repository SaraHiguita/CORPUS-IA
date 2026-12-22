import { Suspense, useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { cx, LoadingRows, PulseMark } from '../components/ui'
import { useAuth } from '../context/auth'
import { useTheme } from '../context/theme'
import { useToast } from '../context/toast'

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join('')
}

export function Brand() {
  return (
    <span className="flex items-center gap-2.5">
      <span className="grid size-9 place-items-center rounded-xl bg-inverse">
        <PulseMark live size={18} />
      </span>
      <span className="whitespace-nowrap font-display text-[17px] font-semibold tracking-tight">CORPUS AI</span>
    </span>
  )
}

export function ThemeToggle() {
  const { theme, toggle } = useTheme()
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={dark ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
      title={dark ? 'Modo claro' : 'Modo oscuro'}
      className="grid size-9 place-items-center rounded-full border border-line bg-surface text-tx-2 hover:text-ink"
    >
      {dark ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
        </svg>
      )}
    </button>
  )
}

function UserMenu() {
  const { me, logout } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !box.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])

  if (!me) return null
  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-full border border-line bg-surface py-1 pl-1 pr-3 hover:bg-soft"
      >
        <span className="grid size-7 place-items-center rounded-full bg-coral text-[12px] font-semibold text-white">
          {initials(me.full_name)}
        </span>
        <span className="hidden max-w-[140px] truncate text-sm font-medium sm:block">{me.full_name}</span>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-12 z-40 w-64 rounded-2xl border border-line bg-surface p-2 shadow-float">
          <div className="px-3 py-2">
            <p className="truncate text-sm font-medium">{me.full_name}</p>
            <p className="truncate text-[13px] text-tx-3">{me.email}</p>
            <p className="mt-1 truncate text-[13px] text-tx-3">{me.organization.name}</p>
          </div>
          <div className="my-1 h-px bg-line" />
          <button
            role="menuitem"
            type="button"
            className="w-full rounded-xl px-3 py-2 text-left text-sm hover:bg-soft"
            onClick={() => {
              setOpen(false)
              navigate('/cuenta')
            }}
          >
            Mi cuenta y seguridad
          </button>
          <button
            role="menuitem"
            type="button"
            className="w-full rounded-xl px-3 py-2 text-left text-sm text-coral-ink hover:bg-coral-soft"
            onClick={async () => {
              setOpen(false)
              await logout().catch(() => undefined)
              toast('info', 'Sesión cerrada.')
              navigate('/login', { replace: true })
            }}
          >
            Cerrar sesión
          </button>
        </div>
      )}
    </div>
  )
}

export default function AppLayout() {
  const { can } = useAuth()
  const tabs = [
    { to: '/', label: 'Hoy', end: true },
    ...(can('ai:use') ? [{ to: '/asistente', label: 'Asistente' }, { to: '/documentos', label: 'Documentos' }] : []),
    ...(can('analytics:use') ? [{ to: '/analisis', label: 'Análisis' }] : []),
    ...(can('meetings:use') ? [{ to: '/reuniones', label: 'Reuniones' }] : []),
    ...(can('agents:use') ? [{ to: '/agentes', label: 'Agentes' }] : []),
    ...(can('analytics:use') || can('meetings:use') || can('agents:use') ? [{ to: '/informes', label: 'Informes' }] : []),
    { to: '/cuenta', label: 'Mi cuenta' },
    ...(can('org:manage') || can('users:read') || can('audit:read') || can('security:read') || can('ai:configure') || can('agents:manage') || can('meetings:manage')
      || can('integrations:manage') || can('privacy:manage')
      ?[{ to: '/admin', label: 'Administración' }]
      : []),
  ]
  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-30 border-b border-line bg-bg/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-[1200px] items-center gap-4 px-4 sm:px-6">
          <NavLink to="/" aria-label="CORPUS AI, inicio">
            <Brand />
          </NavLink>
          <nav aria-label="Principal" className="mx-auto hidden rounded-full border border-line bg-surface p-1 xl:flex">
            {tabs.map((t) => (
              <NavLink
                key={t.to}
                to={t.to}
                end={t.end}
                className={({ isActive }) =>
                  cx(
                    'whitespace-nowrap rounded-full px-3.5 py-1.5 text-sm font-medium transition',
                    isActive ? 'bg-inverse text-inverse-tx' : 'text-tx-2 hover:text-ink',
                  )
                }
              >
                {t.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2 xl:ml-0">
            <ThemeToggle />
            <UserMenu />
          </div>
        </div>
        <nav aria-label="Principal (móvil)" className="flex gap-1 overflow-x-auto px-4 pb-3 xl:hidden">
          {tabs.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                cx(
                  'whitespace-nowrap rounded-full px-3.5 py-1.5 text-sm font-medium',
                  isActive ? 'bg-inverse text-inverse-tx' : 'border border-line bg-surface text-tx-2',
                )
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-[1200px] px-4 py-8 sm:px-6">
        <Suspense fallback={<div className="pt-4"><LoadingRows rows={4} /></div>}>
          <Outlet />
        </Suspense>
      </main>
    </div>
  )
}
