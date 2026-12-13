export interface Service {
  id: number
  name: string
  active: boolean
  sources: string[]
  description: string
  policy_names: string[]
  created_at: string
  updated_at: string
  policies: number
  rules: number
}
export interface Policy {
  id: number
  name: string
  active: boolean
  service_id: number
  source_ids: number[]
  rule_ids: number[]
  identity_mode: string
  offense_field: string
  identity_aql: string
  query_mode: string
  minutes: number
  max_rows: number
  timeout: number
  summary_template: string | null
  explanation: string
  severity: string
  description: string
  keywords: string[]
  aql: string
  fields: string[]
  user_id_field: string
  user_name_field: string
  field_mapping: Record<string, string>
  aggregation: Record<string, unknown>
  mail_template: string | null
  excel_template: string | null
}
export interface Rule {
  id: number
  name: string
  active: boolean
  description: string
  rule_type: string
  state: string
  candidates: { policy_id: number; service_id: number; service: string; name: string; source: string }[]
}
export interface Employee {
  user_id: string
  user_name: string
  email: string | null
  status: string
}
export interface Subject extends Employee {
  id: number
  service: string
  action: string
  explanation: string
  eligible: boolean
  detected_at: string
  offense_id: number
  policy: string
  count: number
}
export interface Offense {
  id: number
  detected_at: string
  action: string
  explanation: string
  user_ids: string[]
  log_count: number
  email_status: string
  reason: string
  source_ids: number[]
  rule_ids: number[]
  rule: string
  service: string | null
  policy: string | null
  count: number
  status: string
}
export interface Logs {
  fields: string[]
  logs: Record<string, string>[]
}
export type OffenseDetail = Offense & Logs & { subjects: Subject[]; history: HistoryRow[]; executions: Execution[] }
export type SubjectDetail = Subject & Logs & { executions: Execution[] }
export interface HistoryRow { created_at: string; status: string; reason: string }
export interface Execution { stage: string; query: string; status: string; elapsed_ms: number; count: number }
export interface Source { id: number; service_id: number | null; name: string; active: boolean; action: string }
export interface Condition {
  id: number; rule_id?: number; rule_name?: string; source_id?: number; keyword?: string; reason: string; active: boolean
}
