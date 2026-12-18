/**
 * Client for the local engine sidecar.
 *
 * Inside the desktop app the Rust shell owns the sidecar and hands the UI its URL and
 * per-session token through the `engine_info` command. In browser development the Vite
 * dev server exposes the same information at `/__engine` (never present in a build).
 */
import type {
  AppSettings, BackupItem, DashboardAlert, BackupList, BackupVerify, CandidateDetail, CandidateJobMatch, Job, JobDraft, JobOrigin, JobProfile, JobRow, JobStatus,
  JobVersion, MarketCheck, MatchItem, MatchRun, ProxyWarning, JobDescription, CardView, Filters, Interpretation, Memberships, ModelStatus, Pool,
  SavedSearch, SearchQuery, SearchResult, SearchStatus, Tag, TagColor, Taxonomy, CandidateProfile, CandidateRow, ConnectionTest, DocumentDetail,
  DocumentRow, Health, KeyStatus, QueueStats, ReviewDetail, ReviewRow, Source, SourceInput,
  TableImportResult, TablePreview, UploadResult, Usage, VaultStatus, ComparisonView, DecisionMemo, Heatmap,
  Pairwise, PoolAnalytics, Recommendations, SkillsTrend, AddResult, AppSource, Application, AssistantMessage,
  AssistantThread, EmailMessage, EmailTemplate, InterviewKit, MailStatus, Note, PipelineBoard, PipelineHealth,
  Recommendation, Rediscovered, Reminder, Scorecard, Stage, StageEvent, TimelineEvent,
  AuditPage, AuditVerify, CandidatePrivacy, FairnessOverviewItem, FairnessReport, FairnessSnapshot,
  PrivacyInput, RetentionPlan, Me, Role, SyncStatus, UserItem,
} from './types'

export interface EngineConnection {
  url: string
  token: string
}

export class EngineApiError extends Error {
  readonly code: string
  readonly status: number
  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

export function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export async function resolveConnection(): Promise<EngineConnection> {
  if (isTauri()) {
    const { invoke } = await import('@tauri-apps/api/core')
    return invoke<EngineConnection>('engine_info')
  }
  const res = await fetch('/__engine', { cache: 'no-store' })
  if (!res.ok) throw new EngineApiError('engine_unavailable', 'Engine is not running', res.status)
  return (await res.json()) as EngineConnection
}

export class EngineClient {
  private readonly conn: EngineConnection
  constructor(conn: EngineConnection) {
    this.conn = conn
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    let res: Response
    const form = body instanceof FormData
    try {
      res = await fetch(this.conn.url + path, {
        method,
        headers: {
          Authorization: `Bearer ${this.conn.token}`,
          ...(body !== undefined && !form ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body === undefined ? undefined : form ? body : JSON.stringify(body),
      })
    } catch {
      throw new EngineApiError('engine_unreachable', 'Cannot reach the local engine', 0)
    }
    const data = res.status === 204 ? null : await res.json().catch(() => null)
    if (!res.ok) {
      const err = data?.error
      if (err?.code) throw new EngineApiError(err.code, err.message, res.status)
      const detail = Array.isArray(data?.detail) ? data.detail[0]?.msg : undefined
      throw new EngineApiError('invalid_request', detail ?? `HTTP ${res.status}`, res.status)
    }
    return data as T
  }

  health = () => this.request<Health>('GET', '/health')
  vaultSetup = (password: string, remember: boolean) =>
    this.request<VaultStatus>('POST', '/vault/setup', { password, remember })
  vaultUnlock = (password: string, remember: boolean, username?: string) =>
    this.request<VaultStatus>('POST', '/vault/unlock', { password, remember, username: username || null })
  startDemo = (language: 'ar' | 'en') =>
    this.request<VaultStatus & { counts: Record<string, number> }>('POST', '/vault/demo', { language })
  vaultLock = (forgetDevice = false) =>
    this.request<VaultStatus>('POST', '/vault/lock', { forget_device: forgetDevice })
  listBackups = () => this.request<BackupList>('GET', '/backups')
  createBackup = () => this.request<BackupItem & { removed: string[] }>('POST', '/backups')
  verifyBackup = (path: string, password: string, username?: string) =>
    this.request<BackupVerify>('POST', '/backups/verify', { path, password, username: username || null })
  restoreBackup = (path: string, password: string, username?: string) =>
    this.request<{ status: 'restored'; previous_data: string }>('POST', '/backups/restore', {
      path, password, username: username || null,
    })
  // --- user accounts and roles (M8) ---
  me = () => this.request<Me>('GET', '/me')
  changeMyPassword = (current: string, password: string) =>
    this.request<{ status: string }>('POST', '/me/password', { current, password })
  listUsers = () => this.request<{ enabled: boolean; items: UserItem[] }>('GET', '/users')
  enableAccounts = (body: { username: string; display_name: string; password: string }) =>
    this.request<UserItem>('POST', '/users/enable', body)
  createUser = (body: { username: string; display_name: string; role: Role; password: string }) =>
    this.request<UserItem>('POST', '/users', body)
  updateUser = (id: string, body: { display_name?: string; role?: Role; active?: boolean }) =>
    this.request<UserItem>('PUT', `/users/${encodeURIComponent(id)}`, body)
  resetPassword = (id: string, password: string) =>
    this.request<{ status: string }>('POST', `/users/${encodeURIComponent(id)}/password`, { password })
  jobAssignees = (jobId: string) =>
    this.request<{ items: UserItem[] }>('GET', `/jobs/${encodeURIComponent(jobId)}/assignees`)
  setJobAssignees = (jobId: string, userIds: string[]) =>
    this.request<{ items: UserItem[] }>('PUT', `/jobs/${encodeURIComponent(jobId)}/assignees`, { user_ids: userIds })
  // --- sync between computers (M8) ---
  syncStatus = () => this.request<SyncStatus>('GET', '/sync')
  syncEnable = (folder: string) => this.request<SyncStatus>('POST', '/sync/enable', { folder })
  syncDisable = () => this.request<SyncStatus>('POST', '/sync/disable')
  syncNow = () => this.request<SyncStatus & { result: { sent: number; received: number } }>('POST', '/sync/now')
  syncJoin = (folder: string, password: string, username?: string) =>
    this.request<SyncStatus>('POST', '/sync/join', { folder, password, username: username || null })
  getSettings = () => this.request<AppSettings>('GET', '/settings')
  putSettings = (s: AppSettings) => this.request<AppSettings>('PUT', '/settings', s)
  keyStatus = () => this.request<KeyStatus>('GET', '/secrets/llm')
  setKey = (apiKey: string) => this.request<KeyStatus>('PUT', '/secrets/llm', { api_key: apiKey })
  deleteKey = () => this.request<KeyStatus>('DELETE', '/secrets/llm')
  testLLM = () => this.request<ConnectionTest>('POST', '/llm/test')
  usage = () => this.request<Usage>('GET', '/llm/usage')

  upload = (files: File[]) => {
    const form = new FormData()
    for (const f of files) form.append('files', f, f.name)
    return this.request<UploadResult>('POST', '/documents/upload', form)
  }
  documents = (status?: string) =>
    this.request<{ items: DocumentRow[]; total: number }>(
      'GET',
      `/documents?limit=100${status ? `&status=${encodeURIComponent(status)}` : ''}`,
    )
  document = (id: string) => this.request<DocumentDetail>('GET', `/documents/${id}`)
  deleteDocument = (id: string) => this.request<unknown>('DELETE', `/documents/${id}`)
  /** Page image as an object URL (the token must not appear in an <img src>). */
  pageImage = async (id: string, page: number): Promise<string | null> => {
    const res = await fetch(`${this.conn.url}/documents/${id}/pages/${page}.png?scale=1.5`, {
      headers: { Authorization: `Bearer ${this.conn.token}` },
    }).catch(() => null)
    if (!res || !res.ok) return null
    return URL.createObjectURL(await res.blob())
  }
  queue = () => this.request<QueueStats>('GET', '/queue')
  pauseQueue = () => this.request<QueueStats>('POST', '/queue/pause')
  resumeQueue = () => this.request<QueueStats>('POST', '/queue/resume')
  retryQueue = () => this.request<QueueStats>('POST', '/queue/retry')
  candidates = (q: string, offset = 0) =>
    this.request<{ items: CandidateRow[]; total: number; blind: boolean }>(
      'GET',
      `/candidates?limit=50&offset=${offset}${q ? `&q=${encodeURIComponent(q)}` : ''}`,
    )
  candidate = (id: string) => this.request<CandidateDetail>('GET', `/candidates/${id}`)
  eraseCandidate = (id: string) => this.request<unknown>('DELETE', `/candidates/${id}`)
  reviews = () => this.request<{ items: ReviewRow[] }>('GET', '/review')
  review = (id: string) => this.request<ReviewDetail>('GET', `/review/${id}`)
  approveReview = (id: string, profile: CandidateProfile | null) =>
    this.request<{ version_id: string; corrections: number }>('POST', `/review/${id}/approve`, { profile })
  resolveDuplicate = (id: string, action: 'merge' | 'keep_separate') =>
    this.request<{ candidate_id: string }>('POST', `/review/${id}/duplicate`, { action })
  dismissReview = (id: string) => this.request<unknown>('POST', `/review/${id}/dismiss`)
  sources = () => this.request<{ items: Source[]; suggested_folder: string }>('GET', '/sources')
  createSource = (s: SourceInput) => this.request<Source>('POST', '/sources', s)
  updateSource = (id: string, s: SourceInput) => this.request<Source>('PUT', `/sources/${id}`, s)
  deleteSource = (id: string) => this.request<unknown>('DELETE', `/sources/${id}`)
  checkSource = (id: string) =>
    this.request<{ added: number; rejected: number; error: string | null }>('POST', `/sources/${id}/check`)
  tablePreview = (file: File) => {
    const form = new FormData()
    form.append('file', file, file.name)
    return this.request<TablePreview>('POST', '/import/tabular/preview', form)
  }
  tableCommit = (token: string, mapping: Record<string, string>) =>
    this.request<TableImportResult>('POST', '/import/tabular/commit', { token, mapping })

  // --- M2: search, tags, pools, intelligence card ---
  taxonomy = () => this.request<Taxonomy>('GET', '/taxonomy')
  search = (q: SearchQuery) => this.request<SearchResult>('POST', '/search', q)
  interpret = (query: string, useAi: boolean) =>
    this.request<Interpretation>('POST', '/search/interpret', { query, use_ai: useAi })
  searchStatus = () => this.request<SearchStatus>('GET', '/search/status')
  installModel = () => this.request<ModelStatus>('POST', '/search/model/install')
  removeModel = () => this.request<ModelStatus>('DELETE', '/search/model')
  savedSearches = () => this.request<SavedSearch[]>('GET', '/saved-searches')
  saveSearch = (name: string, query: SavedSearch['query']) =>
    this.request<SavedSearch>('POST', '/saved-searches', { name, query })
  markSearchRun = (id: string) => this.request<unknown>('POST', `/saved-searches/${id}/run`)
  deleteSavedSearch = (id: string) => this.request<unknown>('DELETE', `/saved-searches/${id}`)
  tags = () => this.request<Tag[]>('GET', '/tags')
  createTag = (name: string, color: TagColor, rule: Filters | null = null) =>
    this.request<Tag>('POST', '/tags', { name, color, rule })
  deleteTag = (id: string) => this.request<unknown>('DELETE', `/tags/${id}`)
  tagCandidates = (id: string, ids: string[]) =>
    this.request<{ added: number }>('POST', `/tags/${id}/candidates`, { candidate_ids: ids })
  untagCandidates = (id: string, ids: string[]) =>
    this.request<unknown>('POST', `/tags/${id}/candidates/remove`, { candidate_ids: ids })
  pools = () => this.request<Pool[]>('GET', '/pools')
  createPool = (name: string, kind: Pool['kind'], description: string | null = null) =>
    this.request<Pool>('POST', '/pools', { name, kind, description })
  deletePool = (id: string) => this.request<unknown>('DELETE', `/pools/${id}`)
  addToPool = (id: string, ids: string[]) =>
    this.request<{ added: number }>('POST', `/pools/${id}/candidates`, { candidate_ids: ids })
  removeFromPool = (id: string, ids: string[]) =>
    this.request<unknown>('POST', `/pools/${id}/candidates/remove`, { candidate_ids: ids })
  memberships = (id: string) => this.request<Memberships>('GET', `/candidates/${id}/memberships`)
  card = (id: string) => this.request<CardView>('GET', `/candidates/${id}/card`)
  generateCard = (id: string, regenerate = false) =>
    this.request<{ id: string; status: string }>('POST', `/candidates/${id}/card`, { regenerate })
  reportError = (
    targetType: 'card' | 'extraction' | 'search_interpretation' | 'match' | 'pairwise' | 'memo' | 'kit' | 'assistant',
    targetId: string,
    note: string,
  ) =>
    this.request<{ id: string }>('POST', '/ai-feedback', { target_type: targetType, target_id: targetId, note })

  // --- M3: jobs and matching ---
  jobs = () => this.request<{ items: JobRow[] }>('GET', '/jobs')
  job = (id: string) => this.request<Job>('GET', `/jobs/${id}`)
  createJob = (profile: JobProfile, origin: JobOrigin = 'manual', aiRunId: string | null = null) =>
    this.request<Job>('POST', '/jobs', { profile, origin, ai_run_id: aiRunId })
  updateJob = (id: string, profile: JobProfile) => this.request<Job>('PUT', `/jobs/${id}`, { profile })
  setJobStatus = (id: string, status: JobStatus) => this.request<Job>('POST', `/jobs/${id}/status`, { status })
  deleteJob = (id: string) => this.request<unknown>('DELETE', `/jobs/${id}`)
  jobVersions = (id: string) => this.request<{ items: JobVersion[] }>('GET', `/jobs/${id}/versions`)
  loadSampleJobs = () => this.request<{ created: string[] }>('POST', '/jobs/samples')
  loadAiJobTemplates = () => this.request<{ created: string[] }>('POST', '/jobs/samples?set=ai')
  jobWarnings = (profile: JobProfile) =>
    this.request<{ warnings: ProxyWarning[] }>('POST', '/jobs/warnings', { profile })
  draftJob = (text: string, mode: 'text' | 'title', language?: 'ar' | 'en' | 'fr') =>
    this.request<JobDraft>('POST', '/jobs/draft', { text, mode, language })
  draftJobFile = (file: File, language?: 'ar' | 'en' | 'fr') => {
    const form = new FormData()
    form.append('file', file, file.name)
    if (language) form.append('language', language)
    return this.request<JobDraft>('POST', '/jobs/draft/file', form)
  }
  jobFromCandidate = (id: string) => this.request<JobDraft>('POST', `/jobs/from-candidate/${id}`)
  market = (id: string) => this.request<MarketCheck>('GET', `/jobs/${id}/market`)
  marketPreview = (profile: JobProfile) => this.request<MarketCheck>('POST', '/jobs/market', { profile })
  startMatch = (id: string, opts: { deep: boolean; top_n: number; pool_id?: string | null; regenerate?: boolean }) =>
    this.request<MatchRun>('POST', `/jobs/${id}/match`, opts)
  matchRuns = (id: string) => this.request<{ items: MatchRun[] }>('GET', `/jobs/${id}/runs`)
  matchRun = (id: string) => this.request<MatchRun>('GET', `/match-runs/${id}`)
  matchResults = (id: string) => this.request<{ run: MatchRun; items: MatchItem[] }>('GET', `/match-runs/${id}/results`)
  cancelMatch = (id: string) => this.request<MatchRun>('POST', `/match-runs/${id}/cancel`)
  candidateJobs = (id: string) => this.request<{ items: CandidateJobMatch[] }>('GET', `/candidates/${id}/jobs`)
  generateDescription = (id: string) =>
    this.request<{ description: JobDescription }>('POST', `/jobs/${id}/description`)
  /** The DOCX as a Blob (the token must stay in the header, never in a link). */
  descriptionDocx = async (id: string): Promise<Blob> => {
    const res = await fetch(`${this.conn.url}/jobs/${id}/description.docx`, {
      headers: { Authorization: `Bearer ${this.conn.token}` },
    }).catch(() => null)
    if (!res || !res.ok) throw new EngineApiError('not_found', 'Not found', res?.status ?? 0)
    return res.blob()
  }

  // --- M4: comparison room, decision memo, insights ---
  compare = (jobId: string, ids: string[]) =>
    this.request<ComparisonView>('POST', `/jobs/${jobId}/compare`, { candidate_ids: ids })
  evaluateCompare = (jobId: string, ids: string[], regenerate = false) =>
    this.request<{ run: MatchRun | null }>('POST', `/jobs/${jobId}/compare/evaluate`, { candidate_ids: ids, regenerate })
  startPairwise = (jobId: string, a: string, b: string, regenerate = false) =>
    this.request<Pairwise>('POST', `/jobs/${jobId}/pairwise`, { a_id: a, b_id: b, regenerate })
  pairwise = (id: string) => this.request<Pairwise>('GET', `/pairwise/${id}`)
  createMemo = (jobId: string, ids: string[], recommendedId: string | null, regenerate = false) =>
    this.request<DecisionMemo>('POST', `/jobs/${jobId}/memos`, {
      candidate_ids: ids, recommended_id: recommendedId, regenerate,
    })
  memos = (jobId: string) =>
    this.request<{ items: { id: string; created_at: string; language: string; candidate_ids: string[] }[] }>(
      'GET', `/jobs/${jobId}/memos`)
  memo = (id: string) => this.request<DecisionMemo>('GET', `/memos/${id}`)
  heatmap = (jobId: string) => this.request<Heatmap>('GET', `/jobs/${jobId}/heatmap`)
  heatmapOverview = () => this.request<{ items: Heatmap[] }>('GET', '/insights/heatmap')
  recommendations = (jobId: string) => this.request<Recommendations>('GET', `/jobs/${jobId}/recommendations`)
  poolAnalytics = (poolId?: string | null) =>
    this.request<PoolAnalytics>('GET', `/insights/pool${poolId ? `?pool_id=${encodeURIComponent(poolId)}` : ''}`)
  skillsTrend = (days = 180) => this.request<SkillsTrend>('GET', `/insights/skills-trend?days=${days}`)

  // --- M5: hiring workflow ---
  pipeline = (jobId: string) => this.request<PipelineBoard>('GET', `/jobs/${jobId}/pipeline`)
  addToPipeline = (jobId: string, ids: string[], source: AppSource = 'manual', reason = '') =>
    this.request<AddResult>('POST', `/jobs/${jobId}/pipeline`, { candidate_ids: ids, source, reason })
  moveApplication = (appId: string, stage: Stage, reason: string, beforeId: string | null = null) =>
    this.request<{ id: string; stage: Stage }>('POST', `/applications/${appId}/move`, { stage, reason, before_id: beforeId })
  decisions = (jobId: string) => this.request<{ items: StageEvent[] }>('GET', `/jobs/${jobId}/decisions`)
  rediscovery = (jobId: string) =>
    this.request<{ job_id: string; items: Rediscovered[]; considered: number }>('GET', `/jobs/${jobId}/rediscovery`)
  applications = (candidateId: string) =>
    this.request<{ items: Application[] }>('GET', `/candidates/${candidateId}/applications`)
  timeline = (candidateId: string) => this.request<{ items: TimelineEvent[] }>('GET', `/candidates/${candidateId}/timeline`)
  notes = (candidateId: string) => this.request<{ items: Note[] }>('GET', `/candidates/${candidateId}/notes`)
  addNote = (candidateId: string, body: string, rating: number | null, jobId: string | null) =>
    this.request<Note>('POST', `/candidates/${candidateId}/notes`, { body, rating, job_id: jobId })
  editNote = (id: string, body: string, rating: number | null) => this.request<Note>('PUT', `/notes/${id}`, { body, rating })
  deleteNote = (id: string) => this.request<{ ok: boolean }>('DELETE', `/notes/${id}`)
  reminders = () => this.request<{ items: Reminder[] }>('GET', '/reminders')
  candidateReminders = (candidateId: string) =>
    this.request<{ items: Reminder[] }>('GET', `/candidates/${candidateId}/reminders`)
  addReminder = (candidateId: string, dueAt: string, text: string, jobId: string | null) =>
    this.request<Reminder>('POST', `/candidates/${candidateId}/reminders`, { due_at: dueAt, text, job_id: jobId })
  reminderDone = (id: string, done = true) => this.request<Reminder>('POST', `/reminders/${id}/done`, { done })
  deleteReminder = (id: string) => this.request<{ ok: boolean }>('DELETE', `/reminders/${id}`)
  pipelineHealth = () => this.request<PipelineHealth>('GET', '/pipeline/health')
  // interview kits
  createKit = (candidateId: string, jobId: string, regenerate = false) =>
    this.request<InterviewKit>('POST', `/candidates/${candidateId}/kits`, { job_id: jobId, regenerate })
  kits = (candidateId: string, jobId?: string) =>
    this.request<{ items: InterviewKit[] }>('GET', `/candidates/${candidateId}/kits${jobId ? `?job_id=${jobId}` : ''}`)
  saveScorecard = (
    kitId: string,
    body: { interviewer: string; ratings: Scorecard['ratings']; recommendation: Recommendation | null; summary: string },
    scorecardId?: string,
  ) =>
    scorecardId
      ? this.request<Scorecard>('PUT', `/kits/${kitId}/scorecards/${scorecardId}`, body)
      : this.request<Scorecard>('POST', `/kits/${kitId}/scorecards`, body)
  // email
  emailTemplates = () => this.request<{ items: EmailTemplate[]; variables: string[] }>('GET', '/email/templates')
  saveTemplate = (t: { name: string; subject: string; body: string; language: string }, id?: string) =>
    id ? this.request<EmailTemplate>('PUT', `/email/templates/${id}`, t) : this.request<EmailTemplate>('POST', '/email/templates', t)
  resetTemplate = (id: string) => this.request<EmailTemplate>('POST', `/email/templates/${id}/reset`)
  deleteTemplate = (id: string) => this.request<{ ok: boolean }>('DELETE', `/email/templates/${id}`)
  draftEmail = (body: { candidate_id: string; template_id: string; job_id: string | null; values: Record<string, string> }) =>
    this.request<EmailMessage>('POST', '/emails', body)
  emails = (candidateId?: string) =>
    this.request<{ items: EmailMessage[] }>('GET', `/emails${candidateId ? `?candidate_id=${candidateId}` : ''}`)
  editEmail = (id: string, body: { to_addr: string; subject: string; body: string }) =>
    this.request<EmailMessage>('PUT', `/emails/${id}`, body)
  sendEmail = (id: string, approved: boolean) => this.request<EmailMessage>('POST', `/emails/${id}/send`, { approved })
  copiedEmail = (id: string, approved: boolean) => this.request<EmailMessage>('POST', `/emails/${id}/copied`, { approved })
  discardEmail = (id: string) => this.request<EmailMessage>('POST', `/emails/${id}/discard`)
  mailStatus = () => this.request<MailStatus>('GET', '/email/status')
  setSmtpPassword = (password: string) => this.request<MailStatus>('PUT', '/secrets/smtp', { password })
  deleteSmtpPassword = () => this.request<MailStatus>('DELETE', '/secrets/smtp')
  testMail = () => this.request<{ ok: boolean }>('POST', '/email/test')
  // assistant
  ask = (question: string, threadId: string | null, regenerate = false) =>
    this.request<AssistantMessage>('POST', '/assistant/ask', { question, thread_id: threadId, regenerate })
  assistantThreads = () => this.request<{ items: AssistantThread[] }>('GET', '/assistant/threads')
  assistantThread = (id: string) => this.request<{ items: AssistantMessage[] }>('GET', `/assistant/threads/${id}`)
  deleteThread = (id: string) => this.request<{ ok: boolean }>('DELETE', `/assistant/threads/${id}`)

  /** A file from the engine as a Blob (the token stays in the header, never in a link). */
  // --- M6: privacy, audit, fairness ---
  privacy = (id: string) => this.request<CandidatePrivacy>('GET', `/candidates/${id}/privacy`)
  savePrivacy = (id: string, body: PrivacyInput) =>
    this.request<CandidatePrivacy>('PUT', `/candidates/${id}/privacy`, body)
  alerts = () => this.request<{ items: DashboardAlert[] }>('GET', '/alerts')
  retention = () => this.request<RetentionPlan>('GET', '/privacy/retention')
  applyRetention = () => this.request<RetentionPlan>('POST', '/privacy/retention/apply')
  auditLog = (q: { action?: string; entity_id?: string; since?: string; until?: string; limit?: number; offset?: number }) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '') params.set(k, String(v))
    return this.request<AuditPage>('GET', `/audit?${params}`)
  }
  verifyAudit = () => this.request<AuditVerify>('GET', '/audit/verify')
  fairness = (outcome: 'advanced' | 'ai_tier') =>
    this.request<{ items: FairnessOverviewItem[]; threshold: number; min_group: number }>('GET', `/fairness?outcome=${outcome}`)
  jobFairness = (jobId: string, outcome: 'advanced' | 'ai_tier') =>
    this.request<{ items: FairnessReport[]; snapshots: FairnessSnapshot[] }>('GET', `/fairness/jobs/${jobId}?outcome=${outcome}`)
  fairnessSnapshot = (jobId: string) =>
    this.request<{ id: string; snapshots: FairnessSnapshot[] }>('POST', `/fairness/jobs/${jobId}/snapshot`)

  file = async (path: string, body?: unknown): Promise<Blob> => {
    const res = await fetch(this.conn.url + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: {
        Authorization: `Bearer ${this.conn.token}`,
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).catch(() => null)
    if (!res || !res.ok) throw new EngineApiError('not_found', 'Not found', res?.status ?? 0)
    return res.blob()
  }
}
