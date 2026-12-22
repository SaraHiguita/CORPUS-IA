export interface Org {
  id: string
  name: string
  slug: string
  default_classification: Classification
  privacy_contact: string | null
}

export interface Me {
  id: string
  email: string
  full_name: string
  organization: Org
  roles: string[]
  permissions: string[]
  department: string | null
  mfa_enabled: boolean
  recovery_codes_left: number
  must_change_password: boolean
  password_changed_at: string | null
  last_login_at: string | null
}

export interface SessionInfo {
  id: string
  created_at: string
  last_seen_at: string
  expires_at: string
  ip_address: string | null
  user_agent: string | null
  mfa_verified: boolean
  current: boolean
}

export interface Activity {
  id: number
  created_at: string
  action: string
  outcome: 'success' | 'failure' | 'denied'
  ip_address: string | null
  resource_type: string | null
}

export interface Member {
  id: string
  user_id: string
  email: string
  full_name: string
  status: 'active' | 'suspended'
  roles: string[]
  department_id: string | null
  department: string | null
  mfa_enabled: boolean
  last_login_at: string | null
  locked: boolean
}

export interface Role {
  key: string
  name: string
  description: string
  permissions: string[]
}

export interface Department {
  id: string
  name: string
  members?: number | null
}

export interface AuditEntry {
  id: number
  created_at: string
  actor_type: string
  actor_user_id: string | null
  actor_name: string | null
  action: string
  resource_type: string | null
  resource_id: string | null
  outcome: 'success' | 'failure' | 'denied'
  ip_address: string | null
  details: Record<string, unknown> | null
}

export interface SecurityEventEntry {
  id: number
  created_at: string
  user_id: string | null
  event_type: string
  severity: 'low' | 'medium' | 'high' | 'critical'
  ip_address: string | null
  details: Record<string, unknown> | null
}

export interface Page<T> {
  items: T[]
  total: number
}

/* ---------- Fase 2: asistente ---------- */

export interface ChatStatus {
  enabled: boolean
  allow_documents: boolean
  provider: string
  model: string
  searchable_documents: number
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface Source {
  n: number
  document_id: string
  title: string
  page: number | null
  chunk_id: number
  cited?: boolean
}

export interface Citation {
  n: number
  cited_text: string
}

export interface ChatMsg {
  id: number | string
  role: 'user' | 'assistant'
  status: 'complete' | 'refused' | 'error' | 'streaming'
  created_at: string
  text: string
  sources: Source[]
  citations: Citation[]
  redactions: number
  attachments?: Array<{ id: string; title: string }>
  knowledge_base?: string | null
}

export interface ConversationDetail extends Conversation {
  messages: ChatMsg[]
}

export interface AiSettings {
  enabled: boolean
  allow_documents: boolean
  max_classification: 'publico' | 'interno' | 'confidencial'
  monthly_token_limit: number | null
  authorized_by_name: string | null
  authorized_at: string | null
  provider: string
  model: string
  month_tokens: number
}

export interface UsageRow {
  user_id: string
  full_name: string | null
  requests: number
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
}

/* ---------- Fase 3: documentos ---------- */

export type Classification = 'publico' | 'interno' | 'confidencial' | 'restringido'
export type Visibility = 'organization' | 'department' | 'private'

export interface DocumentItem {
  id: string
  title: string
  original_filename: string
  file_type: 'pdf' | 'docx' | 'txt' | 'md' | 'csv'
  size_bytes: number
  classification: Classification
  visibility: Visibility
  department_id: string | null
  department: string | null
  status: 'ready' | 'no_text' | 'failed'
  page_count: number | null
  chunk_count: number
  uploaded_by: string
  uploaded_by_name: string | null
  created_at: string
  can_edit: boolean
  knowledge_bases: string[]
}

export interface SearchHit {
  document_id: string
  title: string
  page: number | null
  excerpt: string
  classification: Classification
}
/* ---------- phase 4: business intelligence ---------- */

export type ColumnType = 'text' | 'number' | 'date'
export type Agg = 'sum' | 'avg' | 'count' | 'min' | 'max' | 'count_distinct'
export type Granularity = 'day' | 'week' | 'month' | 'quarter' | 'year'
export type FilterOp = 'eq' | 'ne' | 'gt' | 'gte' | 'lt' | 'lte' | 'contains' | 'in' | 'between' | 'empty' | 'not_empty'
export type Chart = 'table' | 'bar' | 'line'

export interface DatasetColumn {
  key: string
  name: string
  type: ColumnType
  empty: number
}

export interface Dataset {
  id: string
  title: string
  description: string | null
  original_filename: string
  file_type: 'csv' | 'xlsx'
  sheet_name: string | null
  size_bytes: number
  row_count: number
  columns: DatasetColumn[]
  classification: Classification
  visibility: Visibility
  department_id: string | null
  department: string | null
  uploaded_by: string
  uploaded_by_name: string | null
  created_at: string
  can_edit: boolean
  knowledge_bases: string[]
}

export interface Measure { agg: Agg; column: string | null }
export interface GroupBy { column: string; granularity: Granularity | null }
export interface QueryFilter { column: string; op: FilterOp; value: string | number | Array<string | number> | null }
export interface QuerySort { by: 'group' | 'measure'; index: number; dir: 'asc' | 'desc' }

export interface QuerySpec {
  measures: Measure[]
  group_by: GroupBy[]
  filters: QueryFilter[]
  sort: QuerySort | null
  limit: number
}

export interface ResultColumn { key: string; label: string; kind: 'group' | 'measure'; type: ColumnType }
export type Cell = string | number | null
export interface QueryResult { columns: ResultColumn[]; rows: Cell[][]; truncated: boolean }

export interface Analysis {
  id: string
  dataset_id: string
  dataset_title: string
  name: string
  spec: QuerySpec
  chart: Chart
  shared: boolean
  created_by: string
  created_by_name: string | null
  created_at: string
  updated_at: string
  can_edit: boolean
}

export interface SeriesPoint { period: string; value: number | null; anomaly: boolean; zscore: number | null }

export interface Indicator {
  id: string
  dataset_id: string
  dataset_title: string
  name: string
  agg: Agg
  value_column: string | null
  value_column_name: string | null
  date_column: string
  date_column_name: string
  granularity: Granularity
  target: number | null
  direction: 'up' | 'down'
  unit: string | null
  shared: boolean
  can_edit: boolean
  created_by_name: string | null
  series: SeriesPoint[]
  latest: SeriesPoint | null
  previous: SeriesPoint | null
  change_pct: number | null
  partial_period: boolean
  trend: 'up' | 'down' | 'flat' | null
  trend_pct: number | null
  target_status: 'met' | 'not_met' | null
  anomalies: number
}

/* ---------- agents (phase 5) ---------- */

export interface AgentTool {
  name: string
  label: string
  description: string
  kind: 'read' | 'write'
  needs_approval: boolean
}

export interface AgentLimits {
  max_steps: number
  max_tool_calls: number
  max_tokens: number
}

export interface AgentInfo {
  slug: string
  name: string
  objective: string
  available: boolean
  unavailable_reason: string | null
  enabled: boolean
  tools: AgentTool[]
  ceiling_tools: AgentTool[]
  limits: AgentLimits
  ceiling: AgentLimits
}

export interface AgentsStatus {
  ai_enabled: boolean
  pending_approvals: number
}

export type ExecutionStatus =
  | 'queued' | 'running' | 'awaiting_approval' | 'completed' | 'failed' | 'cancelled' | 'blocked'
  | 'limit_reached' | 'interrupted'

export interface AgentStepInfo {
  id: number
  seq: number
  kind: 'model' | 'tool' | 'approval' | 'delegation' | 'final' | 'error'
  tool: string | null
  tool_label: string | null
  status: 'ok' | 'error' | 'denied' | 'pending' | 'approved' | 'rejected' | 'expired'
  created_at: string
  duration_ms: number | null
  text: string | null
  summary: string | null
  args: Record<string, unknown> | null
  calls: string[] | null
  report_title: string | null
  approval_id: string | null
}

export interface ExecutionSummary {
  id: string
  agent_slug: string
  agent_name: string
  title: string
  status: ExecutionStatus
  error_code: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  model_turns: number
  tool_calls: number
  tokens: number
  pending_approvals: number
}

export interface ChildExecution extends ExecutionSummary {
  task: string
  result: string | null
  steps: AgentStepInfo[]
}

export interface ExecutionDetail extends ExecutionSummary {
  task: string
  result: string | null
  error_message: string | null
  tools: AgentTool[]
  limits: AgentLimits
  provider: string | null
  model: string | null
  redactions: number
  steps: AgentStepInfo[]
  children: ChildExecution[]
}

export interface AgentApprovalInfo {
  id: string
  execution_id: string
  execution_title: string
  agent_name: string
  tool: string
  tool_label: string
  args: Record<string, unknown>
  requested_at: string
  expires_at: string
}

export interface AgentActivity {
  id: string
  agent_slug: string
  agent_name: string
  user_name: string | null
  parent_id: string | null
  status: ExecutionStatus
  error_code: string | null
  created_at: string
  finished_at: string | null
  model_turns: number
  tool_calls: number
  tokens: number
}
/* ---------------------------------------------------------------- meetings (phase 6) */

export type Modality = 'presencial' | 'virtual' | 'grabacion' | 'transcripcion'
export type MeetingRole = 'owner' | 'editor' | 'viewer'
export type ItemKind = 'tema' | 'decision' | 'compromiso' | 'riesgo' | 'pregunta'
export type ItemStatus = 'pendiente' | 'en_curso' | 'completado' | 'cancelado'
export type ConsentScope = 'grabacion' | 'transcripcion' | 'analisis_ia'
export type SectionKey = 'objective' | 'summary' | 'development' | 'conclusions' | 'next_steps'
export type ReportTemplate = 'minuta' | 'ejecutivo' | 'detallado' | 'acta' | 'compromisos' | 'decisiones' | 'riesgos' | 'direccion' | 'departamento'

export interface MeetingJob {
  id: string
  kind: 'transcribir_archivo' | 'transcribir_fragmento' | 'analizar'
  status: 'queued' | 'running' | 'done' | 'failed' | 'interrupted'
  progress: number
  error_code: string | null
  created_at: string
  finished_at: string | null
}

export interface MeetingSummary {
  id: string
  title: string
  series: string | null
  modality: Modality
  platform: string | null
  status: 'programada' | 'en_curso' | 'procesando' | 'lista' | 'error'
  classification: Classification
  language: string
  scheduled_at: string | null
  started_at: string | null
  ended_at: string | null
  duration_seconds: number | null
  capture_state: 'none' | 'capturing' | 'paused' | 'stopped'
  ai_status: 'none' | 'queued' | 'running' | 'done' | 'failed'
  ai_error: string | null
  owner_id: string
  owner_name: string | null
  role: MeetingRole
  created_at: string
}

export interface MeetingParticipant { id: number; name: string; speaker: string | null; user_id: string | null; source: string }
export interface MeetingConsentInfo {
  id: number
  scopes: ConsentScope[]
  method: string
  notice_version: string
  declared_by_name: string | null
  declared_at: string
  note: string | null
}
export interface MeetingFileInfo {
  id: string
  kind: 'audio' | 'video' | 'transcripcion' | 'captura'
  name: string
  file_type: string
  size_bytes: number
  duration_ms: number | null
  created_at: string
  purged_at: string | null
  purge_reason: string | null
  chunk_count: number
}
export interface MeetingAccessInfo { user_id: string; full_name: string; email: string; role: 'editor' | 'viewer' }

export interface MeetingDetail extends MeetingSummary {
  sections: Partial<Record<SectionKey, { text: string; source: 'manual' | 'ia' | 'ia_revisada' }>>
  participants: MeetingParticipant[]
  consents: MeetingConsentInfo[]
  consented_scopes: ConsentScope[]
  files: MeetingFileInfo[]
  jobs: MeetingJob[]
  access: MeetingAccessInfo[]
  documents: Array<{ id: string; title: string }>
  segment_count: number
  transcript_purged_at: string | null
  keep_recordings: boolean
  previous_meeting_id: string | null
}

export interface MeetingSegment {
  id: number
  seq: number
  start_ms: number
  end_ms: number
  speaker: string
  text: string
  original: string | null
  source: string
  edited: boolean
}

export interface MeetingItem {
  id: string
  kind: ItemKind
  text: string
  detail: string | null
  decision_state: 'acordada' | 'propuesta' | 'pendiente' | null
  origin: 'manual' | 'ia'
  review: 'propuesto' | 'confirmado' | 'descartado'
  evidence: number[]
  evidence_quote: string | null
  evidence_start_ms: number[]
  responsible_user_id: string | null
  responsible: string | null
  due_date: string | null
  status: ItemStatus | null
  overdue: boolean
  created_at: string
}

export interface Commitment extends MeetingItem {
  meeting_id: string
  meeting_title: string
  meeting_date: string
  can_edit: boolean
}

export interface MeetingReportInfo {
  id: string
  template: ReportTemplate
  template_title: string
  created_by_name: string | null
  created_at: string
  meeting_id: string
  meeting_title: string | null
}

export interface MeetingPanel {
  upcoming: MeetingSummary[]
  recent: MeetingSummary[]
  processing: Array<{ job: MeetingJob; meeting_id: string; meeting_title: string }>
  to_confirm: number
  due_soon: Commitment[]
  reports: MeetingReportInfo[]
}

export interface MeetingsStatus {
  stt_engine: string
  stt_model: string
  stt_installed: boolean
  ai_enabled: boolean
  ai_allowed_for_meetings: boolean
  keep_recordings: boolean
  max_duration_minutes: number
  notice_version: string
}

export interface MeetingSearchHit {
  meeting_id: string
  meeting_title: string
  date: string
  kind: ItemKind
  text: string
  review: string
  item_id: string
}

export interface CompareBlock { repeated: string[]; new: string[]; not_repeated: string[] }
export interface MeetingCompare {
  other_id: string | null
  other_title: string | null
  other_date: string | null
  topics: CompareBlock | null
  decisions: CompareBlock | null
  risks: CompareBlock | null
  open_commitments: Array<{ text: string; responsible: string | null; due_date: string | null; status: string }>
}

export interface RecurringCommitment { series: string; text: string; meetings: number; open: number }
export interface Person { id: string; full_name: string }

export interface MeetingPolicy {
  keep_recordings: boolean
  recording_days: number
  transcript_days: number
  report_days: number
  action_item_days: number
  derived_days: number
  allow_ai_analysis: boolean
  max_duration_minutes: number
  template: { header: string; footer: string; accent: string }
}

export interface MeetingActivity {
  id: string
  owner_name: string
  modality: Modality
  status: MeetingSummary['status']
  classification: Classification
  created_at: string
  duration_seconds: number | null
  segments: number
  files: number
}
// ---------------------------------------------------------------- meeting platform connectors (phase 7)

export type Provider = 'teams' | 'meet' | 'zoom'

export interface ConnectorCapabilities {
  list_meetings: boolean
  transcript: boolean
  recording: boolean
  participants: boolean
  live: boolean
  live_reason: string
  recording_reason: string
}

export interface ConnectorConnection {
  status: 'active' | 'expired' | 'revoked' | 'error'
  account: string | null
  connected_at: string
  last_used_at: string | null
  last_error_code: string | null
}

export interface Connector {
  provider: Provider
  name: string
  available: boolean
  import_recordings: boolean
  capabilities: ConnectorCapabilities
  connection: ConnectorConnection | null
  verified: boolean
}

export interface RemoteArtifact {
  id: string
  kind: 'transcripcion' | 'grabacion'
  label: string
  format: string
  ready: boolean
  size_bytes: number | null
}

export interface RemoteMeeting {
  ref: string
  title: string
  start: string | null
  end: string | null
  artifacts: RemoteArtifact[] | null
}

export interface AdminConnector {
  provider: Provider
  name: string
  enabled: boolean
  configured: boolean
  client_id: string | null
  has_secret: boolean
  tenant: string | null
  import_recordings: boolean
  redirect_uri: string
  capabilities: ConnectorCapabilities
  setup: { portal: string; app_type: string; permissions: string[]; permission_type: string; notes: string[] }
  active_connections: number
  last_check_at: string | null
  last_check_ok: boolean | null
  last_error_code: string | null
  last_success_at: string | null
  updated_at: string | null
}

/* ---------------------------------------------------------------- phase 8: security and privacy */

export type Severity = 'low' | 'medium' | 'high' | 'critical'
export type IncidentStatus = 'detectado' | 'clasificado' | 'contenido' | 'en_investigacion' | 'recuperado' | 'cerrado'
export type IncidentCategory = 'acceso_no_autorizado' | 'credenciales_comprometidas' | 'fuga_de_datos' | 'abuso_de_ia'
  | 'integracion' | 'disponibilidad' | 'codigo_malicioso' | 'otro'

export interface SecurityOverview {
  members_active: number
  members_suspended: number
  mfa_enabled: number
  accounts_locked: number
  sessions_active: number
  events_7d: Record<Severity, number>
  detections_7d: number
  incidents_open: number
  incidents_open_critical: number
  audit_chain: { checked_at: string | null; ok: boolean | null }
  backups: {
    configured: boolean
    last_attempt_at: string | null
    last_status: string | null
    last_error: string | null
    last_verified_at: string | null
    verified_available: number
    keep_days: number
  }
  retention: { keep_recordings: boolean; recording_days: number; transcript_days: number; report_days: number; derived_days: number } | null
}

export interface IncidentSummary {
  id: string
  number: number
  title: string
  category: IncidentCategory
  severity: Severity
  status: IncidentStatus
  personal_data: boolean
  detected_at: string
  contained_at: string | null
  closed_at: string | null
  updated_at: string
  owner_name: string | null
}

export interface IncidentEntryItem {
  id: number
  created_at: string
  kind: string
  author_name: string | null
  text: string | null
  details: Record<string, unknown> | null
}

export interface Incident extends IncidentSummary {
  description: string | null
  recovered_at: string | null
  notification_required: boolean | null
  notified_at: string | null
  root_cause: string | null
  corrective: string | null
  verification: string | null
  verified_at: string | null
  related_events: number[]
  missing_to_close: string[]
  entries: IncidentEntryItem[]
}

export interface ActiveSession {
  id: string
  membership_id: string | null
  user_name: string
  email: string
  created_at: string
  last_seen_at: string
  ip_address: string | null
  user_agent: string | null
  mfa_verified: boolean
}

export type PrivacyKind = 'consulta' | 'correccion' | 'eliminacion' | 'revocacion' | 'otro'
export type PrivacyStatus = 'recibida' | 'en_tramite' | 'resuelta' | 'rechazada'

export interface PrivacyRequestItem {
  id: string
  kind: PrivacyKind
  status: PrivacyStatus
  detail: string
  response: string | null
  created_at: string
  due_at: string
  resolved_at: string | null
  overdue: boolean
  requester_name: string | null
  requester_email: string | null
}
/* ---------- phase 9 ---------- */

export interface KnowledgeBase {
  id: string
  name: string
  description: string
  documents: number
  created_at: string
}

export type DiffBlock =
  | { op: 'equal'; count: number; first: string; last: string }
  | { op: 'replace' | 'insert' | 'delete'; a_line: number; b_line: number; removed: string[]; added: string[] }

export interface CompareResult {
  a: { id: string; title: string; lines: number }
  b: { id: string; title: string; lines: number }
  similarity: number
  added: number
  removed: number
  truncated: boolean
  blocks: DiffBlock[]
}

export interface OrgSettings {
  id: string
  name: string
  slug: string
  default_classification: Classification
  privacy_contact: string | null
  created_at: string
}

export interface AgentReport {
  execution_id: string
  step_id: number
  title: string
  agent: string
  created_at: string
}