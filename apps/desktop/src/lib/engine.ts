/**
 * Client for the local engine sidecar.
 *
 * Inside the desktop app the Rust shell owns the sidecar and hands the UI its URL and
 * per-session token through the `engine_info` command. In browser development the Vite
 * dev server exposes the same information at `/__engine` (never present in a build).
 */
import type { AppSettings, ConnectionTest, Health, KeyStatus, Usage, VaultStatus } from './types'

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
    try {
      res = await fetch(this.conn.url + path, {
        method,
        headers: {
          Authorization: `Bearer ${this.conn.token}`,
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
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
}
