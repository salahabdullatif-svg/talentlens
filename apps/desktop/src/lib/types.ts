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
  blind_hide_institutions: boolean
  retention_months: number
  retention_action: 'anonymize' | 'delete'
  retention_auto: boolean
  auto_lock_minutes: number
  backup_auto: boolean
  backup_dir: string
  backup_keep: number
  tesseract_path: string | null
  queue_workers: number
  llm: LLMSettings
  mail: MailSettings
}

export interface MailSettings {
  company_name: string
  sender_name: string
  from_address: string
  smtp_host: string
  smtp_port: number
  smtp_security: 'starttls' | 'ssl' | 'none'
  smtp_username: string
}

export interface VaultStatus {
  initialized: boolean
  unlocked: boolean
  keychain: boolean
  demo: boolean
  multi_user: boolean // user accounts (M8): sign-in with a user name
  user: SessionUser | null
}

export type Role = 'admin' | 'hr_manager' | 'recruiter' | 'hiring_manager'

export interface SessionUser {
  id: string
  username: string
  display_name: string
  role: Role
}

export interface Me {
  accounts: boolean
  user: SessionUser | null // null in single-user mode (the one user is the Admin)
  role: Role
  jobs: string[] // jobs assigned to a hiring manager
}

export interface UserItem {
  id: string
  username: string
  display_name: string
  role: Role
  active: boolean
  created_at: string
  updated_at: string
}

export interface SyncStatus {
  enabled: boolean
  folder: string
  interval_s: number
  device?: string
  pending?: number
  peers?: { device: string; last_seq: number; last_seen: string | null }[]
  last_run?: string | null
  last_ok?: string | null
  last_error?: { code: string; message: string } | null
  last_sent?: number
  last_received?: number
  snapshot_at?: string | null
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
  blind?: boolean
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

// --- M2: search, tags, pools, intelligence card -----------------------------------------

export interface LanguageReq {
  code: string
  min_level: number // CEFR rank: 1 A1 … 6 C2, 7 native; 0 = listed
}

export interface Filters {
  roles: string[]
  isco: string[]
  skills_all: string[]
  skills_any: string[]
  min_years: number | null
  max_years: number | null
  seniority_min: number | null
  seniority_max: number | null
  countries: string[]
  country_scope: 'any' | 'current' | 'experience'
  languages: LanguageReq[]
  education_min: number | null
  industries: string[]
  employer_groups: string[]
  tags: string[]
  pool_id: string | null
  active_within_years: number | null
}

export interface SearchQuery {
  text: string
  semantic: string
  filters: Filters
  sort: 'relevance' | 'recent' | 'experience'
  limit: number
  offset: number
}

export interface MatchInfo {
  roles: string[]
  skills: string[]
  countries: string[]
  languages: string[]
  industries: string[]
  employer_groups: string[]
  years: boolean
  keyword: boolean
  similarity: number | null
  semantic_rank: number | null
}

export interface SearchItem {
  id: string
  name: string | null
  role: string | null
  isco: string | null
  seniority: number | null
  experience_months: number
  education: number | null
  current_country: string | null
  headline: string | null
  city: string | null
  updated_at: string
  confidence: number
  open_reviews: number
  skills: string[]
  languages: Record<string, number>
  countries: string[]
  tags: string[]
  match: MatchInfo
  score: number
}

export interface SearchResult {
  items: SearchItem[]
  total: number
  took_ms: number
  semantic: boolean
  terms: string[]
  blind: boolean
}

export interface Chip {
  kind: string // role | skill | skill_any | country | language | years | seniority | education | industry | employer_group | ignored | ...
  value: string
  source: string
}

export interface Interpretation {
  query: SearchQuery
  chips: Chip[]
  remainder: string
  method: 'rules' | 'ai'
  ignored: string[]
  model: string | null
  cached: boolean
  fallback: string | null
}

export type Labels = { en: string; ar?: string; fr?: string }
export interface Taxonomy {
  version: string
  roles: ({ id: string; isco: string } & Labels)[]
  isco: ({ code: string } & Labels)[]
  skills: ({ id: string; group: string } & Labels)[]
  skill_groups: ({ id: string } & Labels)[]
  countries: ({ code: string } & Labels)[]
  regions: ({ id: string; countries: string[] } & Labels)[]
  languages: ({ code: string } & Labels)[]
  industries: ({ id: string } & Labels)[]
  employer_groups: ({ id: string } & Labels)[]
}

export interface ModelStatus {
  model: string
  status: 'absent' | 'downloading' | 'verifying' | 'ready' | 'failed'
  received: number
  total: number
  error: string | null
  available: boolean
}

export interface SearchStatus {
  indexed: number
  embedded: number
  pending_embeddings: number
  indexing: boolean
  taxonomy_version: string
  model: ModelStatus
  semantic_ready: boolean
}

export interface SavedSearch {
  id: string
  name: string
  query: { mode: 'nl' | 'keyword'; input: string; search: SearchQuery; chips?: Chip[] }
  created_at: string
  updated_at: string
  last_run_at: string | null
}

export type TagColor = 'slate' | 'blue' | 'green' | 'amber' | 'red' | 'violet' | 'teal' | 'pink'
export interface Tag {
  id: string
  name: string
  color: TagColor
  rule: Filters | null
  smart: boolean
  count: number
  created_at: string
}

export interface Pool {
  id: string
  name: string
  description: string | null
  kind: 'pool' | 'shortlist'
  count: number
  created_at: string
  updated_at: string
}

export interface Memberships {
  tags: string[]
  pools: { id: string; name: string; kind: 'pool' | 'shortlist'; note: string | null }[]
}

export interface EvidenceQuote {
  quote: string
  span: SourceSpan | null
  verified: boolean
}

export interface Rating {
  score: number
  insufficient_evidence: boolean
  weight: number
  rationale: string
  evidence: EvidenceQuote[]
}

export interface CardPoint {
  point: string
  evidence: EvidenceQuote[]
}

export interface IntelligenceCard {
  ratings: Record<string, Rating>
  executive_summary: string[]
  narrative: string
  strengths: CardPoint[]
  development_areas: CardPoint[]
  notes: string[]
  model_confidence: number
  evidence_total: number
  evidence_found: number
  weights: Record<string, number>
  rubric_version: number
  language: string
  score: number | null
  confidence: number
  flags: ConsistencyFlag[]
  source: 'document' | 'profile'
}

export interface ConsistencyFlag {
  kind: 'overlap' | 'gap' | 'title_jump' | 'unsupported_skill'
  months: number | null
  start_ym: string | null
  end_ym: string | null
  items: string[]
  evidence: string[]
}

export interface CardRow {
  id: string
  version_id: string
  status: 'running' | 'done' | 'failed'
  prompt_version: number
  rubric_version: number
  model: string | null
  cached: number
  score: number | null
  confidence: number | null
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

export interface CardView {
  latest: (CardRow & { card: IntelligenceCard | null; stale: boolean }) | null
  history: CardRow[]
  flags: ConsistencyFlag[]
  weights: Record<string, number>
}

// --- M3: job profiles and matching ---

export type CriterionKind =
  | 'role' | 'skill' | 'experience' | 'education' | 'language' | 'certification' | 'location'
  | 'competency' | 'other'

export interface Criterion {
  id: string
  kind: CriterionKind
  label: string
  description: string
  indicators: string[]
  must_have: boolean
  weight: number
  trainable: boolean
  check: Filters | null
}

export interface JobProfile {
  title: string
  language: 'ar' | 'en' | 'fr'
  purpose: string
  responsibilities: string[]
  location: string
  employment_type: string
  min_years: number | null
  ideal_years: number | null
  roles: string[]
  budget?: string // stated salary budget; internal, never sent to a model
  criteria: Criterion[]
}

export interface ProxyWarning {
  criterion_id: string | null
  code: string
  excerpt: string
}

export type JobOrigin = 'manual' | 'text' | 'file' | 'title' | 'clone' | 'sample'
export type JobStatus = 'draft' | 'open' | 'closed'

export interface JobRow {
  id: string
  title: string
  status: JobStatus
  origin: JobOrigin
  updated_at: string
  version: number
  warnings: number
  last_run_id: string | null
}

export interface DescriptionText {
  title: string
  summary: string
  responsibilities: string[]
  requirements: string[]
  nice_to_have: string[]
  closing: string
}

export interface JobDescription {
  ar: DescriptionText
  en: DescriptionText
}

export interface Job {
  id: string
  title: string
  status: JobStatus
  origin: JobOrigin
  current_version_id: string
  version: number
  profile: JobProfile
  warnings: ProxyWarning[]
  description: JobDescription | null
  created_at: string
  updated_at: string
  changed?: boolean
}

export interface JobVersion {
  id: string
  version: number
  profile: JobProfile
  warnings: ProxyWarning[]
  created_at: string
}

export interface JobDraft {
  profile: JobProfile
  warnings: ProxyWarning[]
  ignored: string[]
  unmapped: string[]
  origin: JobOrigin
  model?: string | null
  cached?: boolean
  run_id?: string | null
}

export interface MarketItem {
  criterion_id: string
  label: string
  meet: number
  relaxed_total: number
  gain: number
}

export interface MarketCheck {
  pool: number
  meet_all: number
  must_haves: MarketItem[]
  softer: { criterion_id: string; kind: 'min_years'; from: number; to: number; total: number }[]
  unchecked: { criterion_id: string; label: string }[]
  suggestion: MarketItem | null
}

export type MatchTier = 'strong' | 'potential' | 'stretch' | 'not_a_match'
export type MatchStatus = 'pending' | 'running' | 'done' | 'failed' | 'skipped'

export interface MatchRun {
  id: string
  job_id: string
  job_version_id: string
  job_version: number | null
  status: 'running' | 'done' | 'failed' | 'cancelled'
  deep: boolean
  top_n: number
  pool_id: string | null
  pool_size: number
  passed_knockout: number
  retrieved: number
  evaluated: number
  failed: number
  cost_usd: number
  error_code: string | null
  error_message: string | null
  started_at: string
  finished_at: string | null
  progress: Record<MatchStatus, number>
  tiers: Partial<Record<MatchTier, number>>
  hidden_gems: number
}

export interface CriterionResult {
  score: number
  insufficient_evidence: boolean
  rationale: string
  evidence: EvidenceQuote[]
  unsupported?: boolean
  missing?: boolean
}

export interface MatchResultDetail {
  criteria: Record<string, CriterionResult>
  score: number
  tier: MatchTier
  gaps: string[]
  trainable_gaps: string[]
  transferable_skills: { skill: string; evidence: EvidenceQuote }[]
  hidden_gem: boolean
  recommendation: string
  confidence: number
  notes: string[]
  evidence_total: number
  evidence_found: number
  verify: string[]
}

export interface MatchItem {
  candidate_id: string
  retrieval_rank: number
  prescore: number
  prescore_detail: Record<string, number>
  status: MatchStatus
  score: number | null
  tier: MatchTier | null
  hidden_gem: boolean
  confidence: number | null
  result: MatchResultDetail | null
  cached: boolean
  error_code: string | null
  headline: string | null
  role: string | null
  experience_months: number | null
  current_country: string | null
  name: string | null
}

export interface CandidateJobMatch {
  job_id: string
  title: string
  status: JobStatus
  version: number
  knockouts_failed: { criterion_id: string; label: string }[]
  prescore: number
  score: number | null
  tier: MatchTier | null
  hidden_gem: boolean
  run_id: string | null
}

// --- M4: comparison room, decision memo, insights ---

export interface CompareRisk {
  code: string // knockout | weak_must_have | unverified_must_have | unsupported_score | flag_<kind>
  criterion_id: string | null
  label: string
}

export interface CompareStrength {
  code: 'strong_criterion'
  criterion_id: string
  label: string
  score: number
}

export interface CompareCandidate {
  candidate_id: string
  name: string | null
  headline: string | null
  role: string | null
  experience_months: number | null
  availability: string
  expected_salary: string
  status: MatchStatus | 'not_evaluated'
  score: number | null
  tier: MatchTier | null
  hidden_gem: boolean
  confidence: number | null
  result: MatchResultDetail | null
  knockouts_failed: { criterion_id: string; label: string }[]
  strengths: CompareStrength[]
  risks: CompareRisk[]
}

export interface PairCriterionResult {
  criterion_id: string
  label: string
  weight: number
  better: 'A' | 'B' | 'equal' | 'unclear'
  consistent: boolean
  rationale: string
  evidence_a: EvidenceQuote[]
  evidence_b: EvidenceQuote[]
}

export interface Pairwise {
  id: string
  a_id: string
  b_id: string
  status: 'running' | 'done' | 'failed'
  cost_usd: number
  error_code: string | null
  created_at: string
  result: {
    winner: 'A' | 'B' | 'tie' | 'unclear'
    separator: string | null
    criteria: PairCriterionResult[]
    summary: string
    confidence: number
    position_consistent: boolean
  } | null
}

export interface ComparisonView {
  job: {
    id: string
    title: string
    version: number
    version_id: string
    budget: string
    criteria: Omit<Criterion, 'check'>[]
  }
  candidates: CompareCandidate[]
  close_pairs: { a: string; b: string; gap: number }[]
  pairwise: Pairwise[]
  tie_margin: number
}

export interface MemoCandidate {
  candidate_id: string
  label: string
  name: string
  score: number | null
  tier: MatchTier | null
  availability: string
  expected_salary: string
}

export interface DecisionMemo {
  id: string
  job_id: string
  job: { title: string; version: number }
  budget: string
  candidates: MemoCandidate[]
  recommended: string | null
  pick: string | null
  headline: string
  reasoning: string[]
  risks: string[]
  next_steps: string[]
  evidence: { label: string; criterion: string; score: number; quote: string; page: number | null }[]
  confidence: number
  model: string
  prompt_version: number
  at: string
  language: string
  created_at: string
  ai_run_id: string | null
  display: Record<string, string>
}

export type Coverage = 'well_covered' | 'scarce' | 'absent' | 'unknown'

export interface HeatCell {
  criterion_id: string
  label: string
  weight: number
  must_have: boolean
  kind: CriterionKind
  source: 'index' | 'ai' | 'none'
  meet: number | null
  of: number | null
  share: number | null
  level: Coverage
}

export interface Heatmap {
  job_id: string
  title: string
  pool: number
  run_id: string | null
  evaluated: number
  cells: HeatCell[]
}

export interface CountItem {
  id: string | null
  label?: string | null
  count: number
}

export interface PoolAnalytics {
  total: number
  skills: (CountItem & { group: string | null })[]
  experience: { from: number; to: number | null; count: number }[]
  seniority: { level: number; id: string; count: number }[]
  education: { level: number; id: string; count: number }[]
  geography: CountItem[]
  languages: CountItem[]
  sources: { channel: string; count: number; evaluated: number; good_matches: number; good_rate: number | null }[]
}

export type StrategyOption =
  | { kind: 'hire_externally'; meet_all: number; strong: number; note?: string }
  | {
      kind: 'train'
      candidate: {
        candidate_id: string
        name: string | null
        score: number
        tier: MatchTier
        gaps: { criterion_id: string; label: string }[]
      }
    }
  | {
      kind: 'redefine_role'
      criterion_id: string
      label: string
      from: number
      to: number
      years_from?: number
      years_to?: number
    }

export interface Recommendations {
  job_id: string
  title: string
  pool: number
  meet_all: number
  run_id: string | null
  tiers: Partial<Record<MatchTier, number>>
  options: StrategyOption[]
}

export interface TrendSkill {
  id: string
  label: string
  recent_share: number
  earlier_share: number
  change: number
  jobs: number
}

export interface SkillsTrend {
  days: number
  recent: number
  earlier: number
  radar: TrendSkill[]
  emerging: TrendSkill[]
  unmet_demand: TrendSkill[]
}

// --- M5: hiring workflow, interview kits, email, talent assistant ---

export const STAGES = ['new', 'screened', 'shortlisted', 'interview', 'offer', 'hired', 'rejected', 'on_hold'] as const
export type Stage = (typeof STAGES)[number]
export type AppSource = 'manual' | 'match' | 'search' | 'compare' | 'rediscovery'

export interface PipelineCard {
  id: string
  candidate_id: string
  name: string | null
  headline: string | null
  experience_months: number | null
  stage: Stage
  source: AppSource
  days_in_stage: number
  stale: boolean
  score: number | null
  tier: MatchTier | null
  hidden_gem: boolean
  notes: number
  rating: number | null
  next_reminder: string | null
  last_reason: string | null
}

export interface PipelineBoard {
  job: { id: string; title: string; status: JobStatus }
  stages: Stage[]
  columns: Record<Stage, PipelineCard[]>
  total: number
}

export interface AddResult {
  added: number
  already: string[]
  unknown: string[]
  application_ids: string[]
}

export interface Application {
  id: string
  job_id: string
  title: string
  job_status: JobStatus
  stage: Stage
  source: AppSource
  updated_at: string
}

export interface StageEvent {
  id: string
  application_id: string
  job_id: string
  candidate_id: string
  from_stage: Stage | null
  to_stage: Stage
  reason: string
  actor: string
  created_at: string
  title: string | null
  name: string | null
}

export interface Note {
  id: string
  candidate_id: string
  job_id: string | null
  title?: string | null
  body: string
  rating: number | null
  created_at: string
  updated_at: string
}

export interface Reminder {
  id: string
  candidate_id: string
  job_id: string | null
  due_at: string
  text: string
  done_at: string | null
  name?: string | null
  headline?: string | null
  title?: string | null
}

export interface TimelineEvent {
  at: string
  kind: 'created' | 'document' | 'stage' | 'note' | 'reminder' | 'match' | 'kit' | 'email'
  detail?: string
  from?: Stage | null
  to?: Stage
  reason?: string
  job?: string | null
  job_id?: string
  rating?: number | null
  due_at?: string
  done?: boolean
  score?: number
  tier?: MatchTier
  template?: string
  status?: string
}

export interface PipelineHealth {
  jobs: { job_id: string; title: string; counts: Record<Stage, number>; active: number; stale: number }[]
  reminders_due: number
  stale_days: number
  stale: number
}

export interface Rediscovered {
  candidate_id: string
  name: string | null
  headline: string | null
  experience_months: number | null
  prescore: number
  past_stage: { stage: Stage; job_id: string; job: string } | null
  past_tier: { tier: MatchTier; score: number; job_id: string; job: string } | null
}

export interface KitQuestion {
  criterion_id: string
  focus: 'gap' | 'claim' | 'flag' | 'core'
  question: string
  why: string
  quote: string
  quote_span: SourceSpan | null
  quote_dropped: boolean
  strong_answer: string
  red_flags: string[]
  follow_ups: string[]
}

export interface ScorecardRow {
  criterion_id: string
  label: string
  weight: number
  must_have: boolean
  anchors: Record<'1' | '2' | '3' | '4', string> | null
}

export type Recommendation = 'strong_yes' | 'yes' | 'no' | 'strong_no'

export interface Scorecard {
  id: string
  kit_id: string
  interviewer: string
  ratings: Record<string, { level: number | null; comment: string }>
  recommendation: Recommendation | null
  summary: string
  score?: number | null
  created_at: string
  updated_at: string
}

export interface InterviewKit {
  id: string
  job_id: string
  candidate_id: string
  title: string
  language: string
  ai_run_id: string | null
  created_at: string
  stale: boolean
  questions: KitQuestion[]
  scorecard: ScorecardRow[]
  removed_questions: { criterion_id: string; topic: string }[]
  interviewer_notes: string
  confidence: number
  focus_points: { criterion_id: string; focus: string; detail: string }[]
  meta: AiMeta & { job_version: number }
  scorecards: Scorecard[]
}

export interface AiMeta {
  model: string
  prompt: string
  prompt_version: number
  at: string
  cached: boolean
}

export type EmailKind = 'acknowledgment' | 'interview_invite' | 'regret' | 'custom'

export interface EmailTemplate {
  id: string
  kind: EmailKind
  language: 'ar' | 'en'
  name: string
  subject: string
  body: string
  builtin: boolean
  variables: string[]
  updated_at: string
}

export interface EmailMessage {
  id: string
  candidate_id: string | null
  job_id: string | null
  template_id: string | null
  kind: EmailKind
  language: 'ar' | 'en'
  to_addr: string
  subject: string
  body: string
  status: 'draft' | 'sending' | 'sent' | 'failed' | 'discarded' | 'copied'
  approved_by: string | null
  approved_at: string | null
  sent_at: string | null
  error: string | null
  created_at: string
  unresolved: string[]
}

export interface MailStatus {
  ready: boolean
  missing: string[]
  password_set: boolean
}

export interface AssistantRecord {
  label: string
  kind: 'candidate' | 'job' | 'stat'
  candidate_id?: string
  job_id?: string
  name?: string | null
  headline?: string | null
  title?: string | null
}

export interface AssistantMessage {
  id: string
  thread_id: string
  role: 'user' | 'assistant'
  created_at: string
  ai_run_id: string | null
  text?: string
  mode?: 'answer' | 'refused' | 'retrieval_only'
  reason?: 'local_only' | 'no_api_key'
  answer?: string
  refused?: boolean
  refusal?: '' | 'outside_data' | 'not_enough_data' | 'protected_attribute'
  citations?: { record: string; quote: string }[]
  cited?: string[]
  invalid_citations?: string[]
  dropped_quotes?: number
  uncited?: boolean
  confidence?: number
  records?: AssistantRecord[]
  ignored?: string[]
  meta?: AiMeta
}

export interface AssistantThread {
  thread_id: string
  started_at: string
  updated_at: string
  title: string | null
  messages: number
}

// --- M6: privacy, audit, fairness ---

export type ConsentStatus = 'unknown' | 'given' | 'refused' | 'withdrawn'
export type FairnessAttribute = 'gender' | 'age_band' | 'nationality' | 'disability'
export interface SelfId {
  gender: 'woman' | 'man' | 'other' | 'undisclosed' | null
  age_band: 'under_30' | '30_44' | '45_plus' | 'undisclosed' | null
  nationality: 'local' | 'other' | 'undisclosed' | null
  disability: 'yes' | 'no' | 'undisclosed' | null
}
export interface CandidatePrivacy {
  id: string
  consent_status: ConsentStatus
  consent_at: string | null
  consent_note: string | null
  hold_until: string | null
  anonymized_at: string | null
  created_at: string
  updated_at: string
  self_id: SelfId | null
  sources: { id: string; filename: string; created_at: string; source_ref: string | null; source_name: string | null; channel: string }[]
  retention_months: number
  retention_action: 'anonymize' | 'delete'
}
export interface PrivacyInput {
  consent_status: ConsentStatus
  consent_note: string
  hold_until: string | null
  self_id?: SelfId
}
export interface RetentionPlan {
  cutoff: string
  action: 'anonymize' | 'delete'
  items: { candidate_id: string; headline: string | null; last_activity: string; reason: 'consent_withdrawn' | 'retention_expired' }[]
  kept: { in_process: number; hold: number }
  months: number
  auto: boolean
  last_run: { at: string; processed: number; kept: { in_process: number; hold: number } } | null
  counts: { total: number; anonymized: number; consent_given: number; consent_withdrawn: number; on_hold: number }
  processed?: number
}
export interface AuditEntry {
  id: string
  at: string
  actor: string
  action: string
  entity_type: string | null
  entity_id: string | null
  details: Record<string, unknown>
  hash: string
}
export interface AuditPage {
  items: AuditEntry[]
  total: number
  actions: string[]
}
export interface AuditVerify {
  ok: boolean
  entries: number
  head?: string
  broken_at?: string
  reason?: 'unsealed' | 'missing_entry' | 'altered'
}
export interface FairnessGroup {
  group: string
  n: number
  selected: number
  rate: number | null
  mean_score: number | null
  comparable: boolean
  impact_ratio: number | null
  below_four_fifths: boolean
}
export interface FairnessReport {
  job_id: string
  attribute: FairnessAttribute
  outcome: 'advanced' | 'ai_tier'
  population: number
  declared: number
  undeclared: number
  groups: FairnessGroup[]
  flagged: string[]
  status: 'ok' | 'warning' | 'insufficient'
  threshold: number
  min_group: number
}
export interface FairnessOverviewItem {
  job_id: string
  title: string
  status: 'ok' | 'warning' | 'insufficient'
  population: number
  declared: number
  flags: { attribute: FairnessAttribute; groups: string[] }[]
}
export interface FairnessSnapshot {
  id: string
  created_at: string
  flags: FairnessAttribute[]
}

export interface BackupItem {
  file: string
  path: string
  size: number
  created_at: string
  app_version: string
  schema: string | null
  reason: 'manual' | 'auto'
}

export interface BackupList {
  dir: string
  auto: boolean
  keep: number
  items: BackupItem[]
  demo?: boolean
}

export interface BackupVerify {
  format: string
  created_at: string
  app_version: string
  integrity: string
}

export interface DashboardAlert {
  kind: 'retention_due' | 'retention_soon' | 'backup_off' | 'backup_stale' | 'documents_failed' | 'ai_budget'
  severity: 'info' | 'warn' | 'danger'
  link: string
  count?: number
  days?: number
  percent?: number
  since?: string | null
}
