// Server datetimes are naive UTC ("2026-12-21T14:03:00.123456"): mark them as UTC before parsing.
export function parseUtc(value: string): Date {
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)
}

const dateTime = new Intl.DateTimeFormat('es-CO', { dateStyle: 'medium', timeStyle: 'short' })
const relative = new Intl.RelativeTimeFormat('es', { numeric: 'auto' })

export function formatDateTime(value: string | null): string {
  return value ? dateTime.format(parseUtc(value)) : '—'
}

export function formatRelative(value: string | null): string {
  if (!value) return '—'
  const diff = (parseUtc(value).getTime() - Date.now()) / 1000
  const abs = Math.abs(diff)
  if (abs < 60) return 'hace un momento'
  if (abs < 3600) return relative.format(Math.round(diff / 60), 'minute')
  if (abs < 86400) return relative.format(Math.round(diff / 3600), 'hour')
  return relative.format(Math.round(diff / 86400), 'day')
}

export function describeDevice(ua: string | null): string {
  if (!ua) return 'Dispositivo desconocido'
  const browser = /Edg\//.test(ua) ? 'Edge' : /Chrome\//.test(ua) ? 'Chrome' : /Firefox\//.test(ua) ? 'Firefox'
    : /Safari\//.test(ua) ? 'Safari' : 'Navegador'
  const os = /Windows/.test(ua) ? 'Windows' : /Mac OS X/.test(ua) ? 'macOS' : /Android/.test(ua) ? 'Android'
    : /iPhone|iPad/.test(ua) ? 'iOS' : /Linux/.test(ua) ? 'Linux' : 'sistema desconocido'
  return `${browser} en ${os}`
}

const ACTIONS: Record<string, string> = {
  'auth.login': 'Inicio de sesión',
  'auth.mfa': 'Verificación en dos pasos',
  'auth.logout': 'Cierre de sesión',
  'auth.refresh': 'Renovación de sesión',
  'auth.password_change': 'Cambio de contraseña',
  'authz.check': 'Acceso a un recurso',
  'sessions.revoke': 'Cierre de una sesión',
  'sessions.revoke_others': 'Cierre de otras sesiones',
  'sessions.admin_revoke': 'Cierre de sesiones por un administrador',
  'mfa.setup_started': 'Configuración de verificación en dos pasos',
  'mfa.enabled': 'Verificación en dos pasos activada',
  'mfa.disabled': 'Verificación en dos pasos desactivada',
  'mfa.disable': 'Intento de desactivar la verificación en dos pasos',
  'mfa.recovery_codes_regenerated': 'Nuevos códigos de recuperación',
  'users.add': 'Alta de usuario',
  'users.update': 'Cambio en un usuario',
  'users.password_reset': 'Restablecimiento de contraseña',
  'users.manage_denied': 'Intento de modificar a un usuario con más privilegios',
  'departments.create': 'Creación de departamento',
  'ai.settings': 'Cambio en la configuración de IA',
  'ai.message': 'Consulta al asistente',
  'chat.conversation_deleted': 'Conversación eliminada',
  'documents.upload': 'Documento subido',
  'documents.update': 'Documento modificado',
  'documents.delete': 'Documento eliminado',
  'documents.download': 'Documento descargado',
  'datasets.upload': 'Datos subidos',
  'datasets.update': 'Datos modificados',
  'datasets.delete': 'Datos eliminados',
  'datasets.download': 'Datos descargados',
  'analytics.query': 'Consulta analítica',
  'analyses.create': 'Análisis guardado',
  'analyses.update': 'Análisis modificado',
  'analyses.delete': 'Análisis eliminado',
  'indicators.create': 'Indicador creado',
  'indicators.update': 'Indicador modificado',
  'indicators.delete': 'Indicador eliminado',
  'reports.export': 'Informe exportado',
  'agents.launch': 'Tarea encargada a un agente',
  'agents.execution': 'Ejecución de agente terminada',
  'agents.tool': 'Herramienta usada por un agente',
  'agents.approval_requested': 'Un agente pidió aprobación',
  'agents.approval': 'Decisión sobre una acción de agente',
  'agents.cancel': 'Ejecución de agente cancelada',
  'agents.configure': 'Configuración de agente',
  'org.bootstrap': 'Creación de la organización',
}

export function actionLabel(action: string): string {
  return ACTIONS[action] ?? action
}

export const OUTCOME_LABEL = { success: 'Correcto', failure: 'Fallido', denied: 'Denegado' } as const

const EVENTS: Record<string, string> = {
  account_locked: 'Cuenta bloqueada por intentos fallidos',
  refresh_token_reuse: 'Posible robo de sesión (token reutilizado)',
  ip_rate_limited: 'Demasiados intentos desde una conexión',
  admin_password_reset: 'Contraseña restablecida por un administrador',
  mfa_disabled: 'Verificación en dos pasos desactivada',
  ai_provider_enabled: 'Uso del proveedor de IA autorizado',
  ai_provider_disabled: 'Uso del proveedor de IA desactivado',
  agent_tool_denied: 'Un agente intentó usar una herramienta no permitida',
  agent_execution_blocked: 'Ejecución de agente bloqueada por seguridad',
}

export const EXECUTION_STATUS_LABEL = {
  queued: 'En cola',
  running: 'Trabajando',
  awaiting_approval: 'Espera su aprobación',
  completed: 'Terminada',
  failed: 'Falló',
  cancelled: 'Cancelada',
  blocked: 'Bloqueada por seguridad',
  limit_reached: 'Alcanzó un límite',
  interrupted: 'Interrumpida',
} as const

export function executionTone(status: keyof typeof EXECUTION_STATUS_LABEL): 'neutral' | 'good' | 'warn' | 'bad' {
  if (status === 'completed') return 'good'
  if (status === 'awaiting_approval' || status === 'limit_reached' || status === 'interrupted') return 'warn'
  if (status === 'failed' || status === 'blocked') return 'bad'
  return 'neutral'
}

export const CLASSIFICATION_LABEL = {
  publico: 'Público',
  interno: 'Interno',
  confidencial: 'Confidencial',
  restringido: 'Restringido',
} as const

export const VISIBILITY_LABEL = {
  organization: 'Toda la organización',
  department: 'Solo un departamento',
  private: 'Solo yo',
} as const

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1_048_576) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1_048_576).toFixed(1)} MB`
}

const numberFmt = new Intl.NumberFormat('es-CO')
export function formatNumber(n: number): string {
  return numberFmt.format(n)
}

const compactFmt = new Intl.NumberFormat('es-CO', { notation: 'compact', maximumFractionDigits: 2 })
/** 1.050.000 -> "1,05 M" — for axis ticks and stat tiles, never for tables. */
export function formatCompact(n: number): string {
  return Math.abs(n) < 10_000 ? formatNumber(Math.round(n * 100) / 100) : compactFmt.format(n)
}

export const AGG_LABEL = {
  sum: 'Suma', avg: 'Promedio', count: 'Conteo', min: 'Mínimo', max: 'Máximo', count_distinct: 'Valores distintos',
} as const

export const GRANULARITY_LABEL = { day: 'Día', week: 'Semana', month: 'Mes', quarter: 'Trimestre', year: 'Año' } as const

export const OP_LABEL = {
  eq: 'es igual a', ne: 'es distinto de', gt: 'es mayor que', gte: 'es mayor o igual a', lt: 'es menor que',
  lte: 'es menor o igual a', contains: 'contiene', in: 'es uno de', between: 'está entre', empty: 'está vacío',
  not_empty: 'no está vacío',
} as const

export const COLUMN_TYPE_LABEL = { text: 'Texto', number: 'Número', date: 'Fecha' } as const

export function eventLabel(type: string): string {
  return EVENTS[type] ?? type
}

export const SEVERITY_LABEL = { low: 'Baja', medium: 'Media', high: 'Alta', critical: 'Crítica' } as const

const ROLES: Record<string, string> = {
  owner: 'Propietario',
  admin: 'Administrador',
  security_officer: 'Oficial de seguridad',
  member: 'Miembro',
}

export function roleLabel(key: string): string {
  return ROLES[key] ?? key
}
