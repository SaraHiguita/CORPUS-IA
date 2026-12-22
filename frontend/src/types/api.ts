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
