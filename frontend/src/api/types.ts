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
  description_keywords: string[]
  exclude_keywords: string[]
  keyword_mode: 'contains' | 'exact'
  keyword_logic: 'AND' | 'OR'
  summary_aql: string
  deadline_days?: number
  summary_fields: string[]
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
export const progressStates = ['소명 대기', '소명 진행 중', '회신 완료', '검토 중', '소명 완료', '재소명 요청', '소명 제외'] as const
export type Progress = typeof progressStates[number]
export interface ProgressStats {
  total: number
  counts: Record<Progress, number>
  unfinished: number
  completion_rate: number
}
export interface ProgressRecord {
  id: number
  subject_id: number
  offense_id: number
  policy_id: number
  policy: string
  user_id: string
  previous: Progress
  current: Progress
  changed_at: string
  actor: string
  reason: string
  review_comment: string
  response_text?: string
  exclusion_reason: string
}
export interface Subject extends Employee {
  scope_stats?: Omit<ScopeCounts, 'offense_id'>
  progress: Progress
  review_id?: number
  managed?: boolean
  progress_version: number
  completed_at: string | null
  requested_at: string | null
  first_completed_at: string | null
  last_completed_at: string | null
  last_status_changed_at: string | null
  service_id: number
  policy_id: number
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
  description: string | null
  offense_type: string | null
  qradar_status: string | null
  id: number
  service_id: number | null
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
export type OffenseDetail = Offense & Logs & {
  raw_json: Record<string, unknown> | null
  manual_policy_id: number | null
  origin: 'mock' | 'real' | null
  subjects: Subject[]; history: HistoryRow[]; executions: Execution[] }
export type SubjectDetail = Subject & Logs & {
  executions: Execution[]
  review_comment: string
  response_text: string
  exclusion_reason: string
}
export type TemplateKind = 'mail' | 'summary' | 'excel'
export interface TemplateColumn { label: string; variable: string; format?: string; width?: number }
export interface ExcelOptions { filename: string; sheet: string; header: boolean; filter: boolean }
export interface DocumentTemplate {
  id: number
  kind: TemplateKind
  name: string
  service_id: number | null
  policy_id: number | null
  subject_template: string
  body_template: string
  options?: Partial<ExcelOptions> & {heading?:string; intro?:string; signature?:string}
  columns: TemplateColumn[]
  active: boolean
  version: number
  created_at: string
  updated_at: string
}
export interface TemplateRevision {
  version: number
  snapshot: Omit<DocumentTemplate, 'id' | 'created_at' | 'updated_at'>
  created_at: string
}
export interface MaterialsPreview {
  subject_id: number
  recipient: string
  email: { template: string; version: number; subject: string; body_html: string }
  summary: { template: string; version: number; text: string }
  excel: { filename?: string; template: string; version: number; headers: string[]; rows: unknown[][]; row_count: number; truncated: boolean }
  generated_at: string
}
export interface HistoryRow { created_at: string; status: string; reason: string }
export interface Execution { stage: string; query: string; status: string; elapsed_ms: number; count: number }
export interface Source { source_type: string; id: number; service_id: number | null; name: string; active: boolean; action: string }
export interface CollectionPreviewOffense {
  id: number
  detected_at: string
  rule_ids: number[]
  rules: string[]
  source_ids: number[]
  mapping: string
  classification: string
  reason: string
}
export interface CollectionPreview {
  preview_id: string
  mode: 'mock' | 'real'
  expires_at: string
  offset: number
  limit: number
  scanned: number
  truncated: boolean
  offenses: CollectionPreviewOffense[]
}
export interface CollectionRunItem {
  offense_id: number
  status: 'pending' | 'success' | 'failed' | 'duplicate' | 'excluded' | 'unclassified'
  reason: string
  trace_id: string
  created_at: string
}
export interface CollectionRun {
  id: string
  mode: 'mock' | 'real'
  status: 'pending' | 'running' | 'completed' | 'partial' | 'failed'
  scope: { start: string; end: string; offense_ids: number[] }
  counts: { success: number; failed: number; duplicate: number; excluded: number; unclassified: number }
  trace_id: string
  created_at: string
  started_at: string | null
  completed_at: string | null
  reason: string
  items: CollectionRunItem[]
}
export interface CollectionStatus {
  mode: 'mock' | 'real'
  connection: string
  last_collection_at: string | null
  latest_run: CollectionRun | null
}
export interface Condition {
  id: number; rule_id?: number; rule_name?: string; source_id?: number; keyword?: string; reason: string; active: boolean
}

export interface ExcelSettings {
  policy_id:number
  template_id?:number|null
  version:number
  fields:string[]
  columns:TemplateColumn[]
  override?:boolean
  inherited?:boolean
}
export interface SecurityPolicy {
  min_password_length:number
  require_complexity:boolean
  idle_minutes:number
  absolute_minutes:number
  login_attempts:number
  lockout_minutes:number
  ntp_expected:string
  https_cookie:boolean
  password_storage:string
}
export interface CatalogStatus {
  enabled:boolean
  minutes:number
  sources:boolean
  rules:boolean
  source_match:boolean
  connection_ready:boolean
  next_at?:string
  runs:Array<{kind:string;status:string;at:string;actor:string;added?:number;added_ids?:number[]
    name_difference_count?:number;name_differences?:Array<{id:number;local_name:string;remote_name:string}>
    not_returned_count?:number;not_returned_ids?:number[]}>
}
export interface ScopePreview {
  preview_id:string
  offense_id:number
  source_ids:number[]
  start:string
  end:string
  expires_seconds:number
  query?:string
  policy_aql?:string
  policy?:string
  old_count?:number
  note?:string
}
export interface ScopeCounts {
  offense_id:number
  policy_count:number
  offense_count:number
  old_count?:number
}
