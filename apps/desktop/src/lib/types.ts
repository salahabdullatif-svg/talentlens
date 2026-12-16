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
