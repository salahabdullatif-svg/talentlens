export type Effort = 'low' | 'medium' | 'high' | 'xhigh' | 'max'

export interface ModelPrice {
  input: number
  output: number
  cache_read: number
  cache_write: number
}

export interface LLMSettings {
  provider: 'anthropic'
  fast_model: string
  deep_model: string
  fast_effort: Effort
  deep_effort: Effort
  refusal_fallback: boolean
  monthly_cap_usd: number
  pricing: Record<string, ModelPrice>
}

export interface AppSettings {
  language: 'ar' | 'en'
  theme: 'system' | 'light' | 'dark'
  local_only: boolean
  blind_mode: boolean
  retention_months: number
  tesseract_path: string | null
  queue_workers: number
  llm: LLMSettings
}

export interface VaultStatus {
  initialized: boolean
  unlocked: boolean
  keychain: boolean
}

export interface Health {
  status: 'ok'
  version: string
  vault: VaultStatus
  database?: { schema: string; sqlite: string; sqlcipher: string; sqlite_vec: string }
  tools?: { ocr: boolean; doc_conversion: boolean }
}

export interface KeyStatus {
  configured: boolean
  hint: string | null
}

export interface ConnectionTest {
  ok: boolean
  model: string
  prompt: string
  latency_ms: number
  cost_usd: number
  at: string
}

export interface Usage {
  last_successful_test_at: string | null
  month_to_date_usd: number
  monthly_cap_usd: number
  runs_this_month: number
  local_only: boolean
}

// --- M1: documents, queue, candidates, review, sources ---------------------------------

export type DocumentStatus = 'queued' | 'processing' | 'waiting' | 'done' | 'failed' | 'duplicate'

export interface DocumentRow {
  id: string
  filename: string
  file_type: string | null
  size_bytes: number
  status: DocumentStatus
  duplicate_of: string | null
  candidate_id: string | null
  page_count: number | null
  quality: number | null
  language: string | null
  ocr_used: number
  error_code: string | null
  error_message: string | null
  created_at: string
  source_name: string | null
  findings_count: number
}

export interface Page {
  number: number
  text: string
  method: 'text' | 'ocr'
  ocr_confidence: number | null
}

export interface Finding {
  kind: string
  page: number | null
  excerpt: string
  detail: string
}

export interface DocumentDetail extends DocumentRow {
  pages: Page[]
  findings: Finding[]
  warnings: string[]
}

export interface UploadResult {
  added: { id: string; filename: string; status: DocumentStatus; duplicate_of: string | null }[]
  rejected: { filename: string; code: string }[]
}

export interface QueueStats {
  paused: boolean
  jobs: Partial<Record<'pending' | 'running' | 'blocked' | 'done' | 'failed' | 'cancelled', number>>
  documents: Partial<Record<DocumentStatus, number>>
  blocked_reason: string | null
  open_reviews: number
  running: boolean
  ocr_available: boolean
}

export interface SourceSpan {
  page: number
  start: number
  end: number
  exact: boolean
}

interface Located {
  evidence: string
  span: SourceSpan | null
}

export interface Experience extends Located {
  title: string
  employer: string | null
  industry: string | null
  city: string | null
  country: string | null
  start: string | null
  end: string | null
  is_current: boolean
  responsibilities: string[]
  achievements: string[]
  start_ym: string | null
  end_ym: string | null
  duration_months: number | null
  seniority: number | null
}

export interface Education extends Located {
  degree: string
  level: string
  field: string | null
  institution: string | null
  start: string | null
  end: string | null
  grade: string | null
}

export interface Skill extends Located {
  name: string
  category: 'hard' | 'soft' | 'tool'
  last_used_year: number | null
}

export interface LanguageSkill extends Located {
  language: string
  level_as_written: string | null
  cefr: string | null
}

export interface Certification extends Located {
  name: string
  issuer: string | null
  date: string | null
  expiry: string | null
}

export interface Item extends Located {
  title: string
  description: string | null
  date: string | null
}

export interface Gap {
  start_ym: string
  end_ym: string
  months: number
}

export interface DerivedMetrics {
  total_experience_months: number
  roles_count: number
  average_tenure_months: number | null
  longest_tenure_months: number | null
  progression_slope: number | null
  gaps: Gap[]
  overlaps: number
  first_job_year: number | null
  latest_activity_year: number | null
}

export interface CandidateProfile {
  headline: string | null
  city: string | null
  country: string | null
  mobility: string | null
  work_authorization: string | null
  availability: string | null
  expected_salary: string | null
  experiences: Experience[]
  education: Education[]
  skills: Skill[]
  languages: LanguageSkill[]
  certifications: Certification[]
  projects: Item[]
  awards: Item[]
  publications: Item[]
  volunteering: Item[]
  derived: DerivedMetrics
  model_confidence: number
  notes: string[]
}

export interface CandidateRow {
  id: string
  name: string | null
  headline: string | null
  city: string | null
  country: string | null
  primary_language: string | null
  experience_months: number | null
  confidence: number | null
  updated_at: string
  open_reviews: number
  versions: number
}

export interface Identity {
  name: string | null
  emails: string[]
  phones: string[]
  links: string[]
  address: string | null
  protected: Record<string, string>
}

export interface DiffEntry {
  field: string
  change: 'added' | 'removed' | 'changed'
  before?: string
  after?: string
}

export interface VersionRow {
  id: string
  version: number
  document_id: string | null
  confidence: number
  evidence_total: number
  evidence_found: number
  origin: 'ai' | 'review' | 'manual'
  model: string | null
  prompt_version: number | null
  diff: DiffEntry[]
  created_at: string
}

export interface CandidateDetail {
  candidate: { id: string; headline: string | null; confidence: number | null; created_at: string; updated_at: string }
  identity: Identity | null
  profile: CandidateProfile | null
  versions: VersionRow[]
  documents: { id: string; filename: string; file_type: string | null; status: DocumentStatus; created_at: string }[]
  open_reviews: { id: string; kind: string; reasons: string[]; created_at: string }[]
}

export interface ReviewRow {
  id: string
  kind: 'extraction' | 'possible_duplicate'
  candidate_id: string
  document_id: string | null
  other_candidate_id: string | null
  reasons: string[]
  created_at: string
  headline: string | null
  confidence: number | null
  name: string | null
  filename: string | null
}

export interface ReviewDetail {
  item: ReviewRow & { version_id: string | null }
  profile?: CandidateProfile
  version?: { confidence: number; evidence_total: number; evidence_found: number }
  document?: DocumentDetail
  identity?: Identity | null
  this?: CandidateDetail
  other?: CandidateDetail
}

export interface Source {
  id: string
  kind: 'folder' | 'imap'
  name: string
  enabled: boolean
  config: Record<string, string | number | boolean>
  last_checked_at: string | null
  last_error: string | null
  documents: number
  password_set?: boolean
}

export interface SourceInput {
  kind: 'folder' | 'imap'
  name: string
  enabled: boolean
  config: Record<string, string | number | boolean>
  password?: string
}

export interface TablePreview {
  token: string
  columns: string[]
  rows: string[][]
  total: number
  fields: string[]
  suggested: Record<string, string>
}

export interface TableImportResult {
  created: number
  updated: number
  skipped: number
  possible_duplicates: number
}
