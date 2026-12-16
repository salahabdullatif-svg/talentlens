/**
 * Client for the local engine sidecar.
 *
 * Inside the desktop app the Rust shell owns the sidecar and hands the UI its URL and
 * per-session token through the `engine_info` command. In browser development the Vite
 * dev server exposes the same information at `/__engine` (never present in a build).
 */
import type {
  AppSettings, CandidateDetail, CandidateProfile, CandidateRow, ConnectionTest, DocumentDetail,
  DocumentRow, Health, KeyStatus, QueueStats, ReviewDetail, ReviewRow, Source, SourceInput,
  TableImportResult, TablePreview, UploadResult, Usage, VaultStatus,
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

function isTauri(): boolean {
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
  vaultUnlock = (password: string, remember: boolean) =>
    this.request<VaultStatus>('POST', '/vault/unlock', { password, remember })
  vaultLock = (forgetDevice = false) =>
    this.request<VaultStatus>('POST', '/vault/lock', { forget_device: forgetDevice })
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
}
