import type { PrivacyRequestItem, PrivacyStatus } from '../types/api'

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
  'departments.update': 'Departamento renombrado',
  'departments.delete': 'Departamento eliminado',
  'org.settings': 'Configuración de la organización',
  'knowledge.create': 'Base de conocimiento creada',
  'knowledge.update': 'Base de conocimiento modificada',
  'knowledge.delete': 'Base de conocimiento eliminada',
  'knowledge.add_document': 'Documento añadido a una base',
  'knowledge.remove_document': 'Documento retirado de una base',
  'documents.compare': 'Comparación de documentos',
  'chat.export': 'Conversación exportada',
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
  'meetings.create': 'Reunión creada',
  'meetings.update': 'Reunión modificada',
  'meetings.delete': 'Reunión eliminada',
  'meetings.access': 'Acceso a una reunión',
  'meetings.share': 'Reunión compartida',
  'meetings.unshare': 'Acceso a una reunión retirado',
  'meetings.consent': 'Consentimiento declarado',
  'meetings.consent_missing': 'Intento sin consentimiento',
  'meetings.participant': 'Cambio en participantes',
  'meetings.upload': 'Grabación subida',
  'meetings.import_transcript': 'Transcripción importada',
  'meetings.transcription_retry': 'Transcripción reintentada',
  'meetings.capture': 'Captura en vivo',
  'meetings.job': 'Procesamiento de reunión',
  'meetings.file_play': 'Grabación reproducida',
  'meetings.file_download': 'Archivo de reunión descargado',
  'meetings.segment_edit': 'Transcripción corregida',
  'meetings.speaker_rename': 'Hablante renombrado',
  'meetings.item': 'Cambio en decisiones o compromisos',
  'meetings.item_review': 'Propuesta de IA revisada',
  'meetings.sections': 'Resumen de reunión editado',
  'meetings.analysis_request': 'Análisis con IA solicitado',
  'meetings.analysis': 'Análisis con IA terminado',
  'meetings.report_generate': 'Informe de reunión generado',
  'meetings.report_export': 'Informe de reunión exportado',
  'meetings.report_delete': 'Informe de reunión eliminado',
  'meetings.policy': 'Política de reuniones modificada',
  'integrations.update': 'Integración de videoconferencia configurada',
  'integrations.authorize_start': 'Conexión con plataforma iniciada',
  'integrations.authorize_complete': 'Autorización de plataforma rechazada',
  'integrations.connect': 'Cuenta de plataforma conectada',
  'integrations.disconnect': 'Cuenta de plataforma desconectada',
  'integrations.call': 'Llamada a plataforma fallida',
  'integrations.import': 'Reunión importada de una plataforma',
  'integrations.check': 'Integración comprobada',
  'meetings.retention': 'Retención aplicada',
  'org.bootstrap': 'Creación de la organización',
  'incidents.create': 'Incidente registrado',
  'incidents.status': 'Incidente: cambio de etapa',
  'incidents.update': 'Incidente actualizado',
  'incidents.note': 'Nota en un incidente',
  'incidents.contain': 'Contención aplicada',
  'security.audit_chain_verify': 'Cadena de auditoría verificada',
  'security.detection_run': 'Detección ejecutada',
  'privacy.export': 'Descarga de sus datos',
  'privacy.request': 'Solicitud de privacidad registrada',
  'privacy.resolve': 'Solicitud de privacidad respondida',
  'backup.create': 'Respaldo creado',
  'backup.verify': 'Respaldo verificado por restauración',
  'backup.restore': 'Restauración desde respaldo',
  'backup.prune': 'Respaldos vencidos eliminados',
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
  resource_probing: 'Muchos accesos a recursos inexistentes o ajenos (posible enumeración)',
  incident_opened: 'Incidente grave registrado',
  incident_containment: 'Contención aplicada por un incidente',
  audit_chain_broken: 'La cadena de auditoría no cuadra',
  'backup.failed': 'Falló un respaldo',
  'backup.verify_failed': 'Un respaldo no superó la restauración de prueba',
  'backup.restored': 'Se restauró un respaldo',
  'detection.auth_failures': 'Intentos repetidos de autenticación',
  'detection.access_denied': 'Intentos repetidos de acceso sin permiso',
  'detection.mass_downloads': 'Descargas masivas',
  'detection.mass_queries': 'Consultas masivas',
  'detection.unusual_exports': 'Exportaciones inusuales',
  'detection.permission_changes': 'Muchos cambios de permisos',
  'detection.tool_overuse': 'Uso excesivo de agentes',
  'detection.integration_errors': 'Uso irregular de integraciones',
  'detection.tool_denied_burst': 'Agentes con herramientas denegadas repetidamente',
  'detection.session_manipulation': 'Manipulación de sesión',
  'detection.new_location': 'Acceso desde una dirección nueva',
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

/* ---------------------------------------------------------------- meetings */

export const MODALITY_LABEL = {
  presencial: 'Presencial',
  virtual: 'Virtual',
  grabacion: 'Grabación',
  transcripcion: 'Transcripción importada',
} as const

export const MEETING_STATUS_LABEL = {
  programada: 'Programada',
  en_curso: 'En curso',
  procesando: 'Procesando',
  lista: 'Lista',
  error: 'Con error',
} as const

export function meetingTone(status: keyof typeof MEETING_STATUS_LABEL): 'neutral' | 'good' | 'warn' | 'bad' {
  if (status === 'lista') return 'good'
  if (status === 'en_curso' || status === 'procesando') return 'warn'
  if (status === 'error') return 'bad'
  return 'neutral'
}

export const ITEM_KIND_LABEL = {
  tema: 'Tema',
  decision: 'Decisión',
  compromiso: 'Compromiso',
  riesgo: 'Riesgo',
  pregunta: 'Pregunta abierta',
} as const

export const ITEM_KIND_PLURAL = {
  tema: 'Temas',
  decision: 'Decisiones',
  compromiso: 'Compromisos',
  riesgo: 'Riesgos',
  pregunta: 'Preguntas abiertas',
} as const

export const DECISION_STATE_LABEL = { acordada: 'Acordada', propuesta: 'Propuesta', pendiente: 'Pendiente' } as const

export const ITEM_STATUS_LABEL = {
  pendiente: 'Pendiente',
  en_curso: 'En curso',
  completado: 'Completado',
  cancelado: 'Cancelado',
} as const

export const SCOPE_LABEL = {
  grabacion: 'Grabar el audio',
  transcripcion: 'Transcribir',
  analisis_ia: 'Analizar con IA',
} as const

export const CONSENT_METHOD_LABEL = {
  verbal: 'De palabra, al inicio',
  escrito: 'Por escrito',
  aviso_plataforma: 'Aviso de la plataforma',
  otro: 'Otro',
} as const

export const SECTION_LABEL = {
  objective: 'Objetivo',
  summary: 'Resumen',
  development: 'Desarrollo',
  conclusions: 'Conclusiones',
  next_steps: 'Próximos pasos',
} as const

export const MEETING_ROLE_LABEL = { owner: 'Responsable', editor: 'Puede editar', viewer: 'Solo lectura' } as const

const MEETING_ERRORS: Record<string, string> = {
  stt_not_installed: 'El motor de transcripción local no está instalado en el servidor.',
  unreadable_media: 'No se pudo leer el archivo de audio o video.',
  no_audio: 'El archivo no tiene una pista de audio.',
  too_long: 'La grabación supera la duración máxima permitida.',
  decode_timeout: 'El archivo tardó demasiado en procesarse.',
  audio_not_kept: 'El audio ya no está disponible (la organización no conserva grabaciones).',
  interrupted: 'El servidor se reinició durante el procesamiento.',
  internal_error: 'Error interno durante el procesamiento.',
  ai_refused: 'El proveedor de IA no quiso analizar esta transcripción.',
  ai_invalid_output: 'La respuesta de la IA no tenía el formato esperado; no se guardó nada.',
  ai_not_configured: 'El proveedor de IA aún no está configurado.',
  ai_disabled: 'La organización no ha autorizado el proveedor de IA.',
  user_inactive: 'Quien lo solicitó ya no tiene acceso.',
}

export function meetingErrorLabel(code: string | null): string {
  return code ? MEETING_ERRORS[code] ?? `Error (${code})` : ''
}

/** 83_000 -> "01:23"; 3_723_000 -> "1:02:03" */
export function formatClock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(s / 3600)
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return '—'
  if (seconds < 60) return `${seconds} s`
  const m = Math.round(seconds / 60)
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`
}

const dateOnly = new Intl.DateTimeFormat('es-CO', { dateStyle: 'medium' })
/** "2027-01-15" (a calendar date, no time zone) -> "15 ene 2027" */
export function formatDate(value: string | null): string {
  if (!value) return '—'
  const [y, m, d] = value.slice(0, 10).split('-').map(Number)
  return dateOnly.format(new Date(y, m - 1, d))
}

export const PROVIDER_LABEL: Record<string, string> = { teams: 'Microsoft Teams', meet: 'Google Meet', zoom: 'Zoom' }

/** Stable codes from the connector API, explained in plain language. */
export function connectorErrorLabel(code: string | null): string {
  const map: Record<string, string> = {
    reconnect_required: 'La autorización venció o fue revocada; hay que volver a conectar.',
    platform_permission: 'La plataforma negó el acceso (permisos o directivas de la organización).',
    platform_not_found: 'La plataforma no encontró el recurso.',
    platform_rate_limited: 'La plataforma limitó las solicitudes temporalmente.',
    platform_unavailable: 'La plataforma no estaba disponible.',
    platform_unreachable: 'No hubo comunicación con la plataforma.',
    platform_timeout: 'La plataforma tardó demasiado en responder.',
    platform_bad_response: 'La plataforma devolvió una respuesta no válida.',
    platform_file_too_large: 'El archivo superaba el tamaño permitido.',
    oauth_failed: 'La plataforma no aceptó la autorización.',
  }
  return code ? map[code] ?? 'Error de la plataforma.' : ''
}

/* ---------------------------------------------------------------- privacy */

export const PRIVACY_KIND_LABEL = {
  consulta: 'Consulta de sus datos', correccion: 'Corrección o actualización', eliminacion: 'Eliminación (supresión)',
  revocacion: 'Revocación de una autorización', otro: 'Otra solicitud',
} as const
export const PRIVACY_STATUS_LABEL: Record<PrivacyStatus, string> = {
  recibida: 'Recibida', en_tramite: 'En trámite', resuelta: 'Resuelta', rechazada: 'Rechazada',
}
export function privacyTone(r: PrivacyRequestItem): 'good' | 'warn' | 'bad' | 'neutral' {
  return r.overdue ? 'bad' : r.status === 'resuelta' ? 'good' : r.status === 'rechazada' ? 'neutral' : 'warn'
}
