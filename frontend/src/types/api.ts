export interface Org {
  id: string
  name: string
  slug: string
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
}

export interface SearchHit {
  document_id: string
  title: string
  page: number | null
  excerpt: string
  classification: Classification
}