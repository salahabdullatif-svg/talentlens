import type { DocumentStatus } from './types'
import type { Tone } from '../components/ui/badge'

/** Dates are shown as YYYY-MM-DD HH:mm in local time, Latin digits in both languages (ADR-014). */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

export function pct(n: number | null | undefined): string {
  return n == null ? '—' : `${Math.round(n * 100)}%`
}

export function confidenceTone(n: number | null | undefined): Tone {
  if (n == null) return 'neutral'
  if (n >= 0.85) return 'ok'
  if (n >= 0.7) return 'accent'
  return 'warn'
}

export const STATUS_TONE: Record<DocumentStatus, Tone> = {
  queued: 'neutral',
  processing: 'accent',
  waiting: 'warn',
  done: 'ok',
  failed: 'danger',
  duplicate: 'neutral',
}

/** Short stable label for blind mode: last 6 characters of the id. */
export function shortId(id: string): string {
  return id.slice(-6).toUpperCase()
}
