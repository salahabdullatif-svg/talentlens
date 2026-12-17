import type { Tone } from '../components/ui/badge'
import type { Criterion, JobProfile, JobStatus, MatchTier } from './types'

export const STATUS_TONE: Record<JobStatus, Tone> = { open: 'ok', draft: 'warn', closed: 'neutral' }

export const TIERS: MatchTier[] = ['strong', 'potential', 'stretch', 'not_a_match']

export const TIER_TONE: Record<MatchTier, Tone> = {
  strong: 'ok',
  potential: 'accent',
  stretch: 'warn',
  not_a_match: 'neutral',
}

export const KINDS: Criterion['kind'][] = [
  'skill', 'experience', 'competency', 'education', 'language', 'certification', 'location', 'role', 'other',
]

export const totalWeight = (criteria: Criterion[]) => criteria.reduce((s, c) => s + c.weight, 0)

/** Scale integer weights to sum to 100 (largest remainders), zeros stay zero. */
export function rebalance(weights: number[]): number[] {
  const total = weights.reduce((a, b) => a + b, 0)
  if (!weights.length) return []
  if (total <= 0) return weights.map((_, i) => Math.floor(100 / weights.length) + (i < 100 % weights.length ? 1 : 0))
  const raw = weights.map((w) => (w * 100) / total)
  const out = raw.map(Math.floor)
  const order = raw.map((x, i) => [x - out[i], i] as const).sort((a, b) => b[0] - a[0])
  for (let k = 0; k < 100 - out.reduce((a, b) => a + b, 0); k++) out[order[k % order.length][1]] += 1
  return out
}

/** Set one weight and spread the difference over the others in proportion, so the total stays 100. */
export function setWeight(criteria: Criterion[], index: number, value: number): Criterion[] {
  const v = Math.max(0, Math.min(100, Math.round(value)))
  if (criteria.length === 1) return [{ ...criteria[0], weight: 100 }]
  const others = criteria.map((c, i) => (i === index ? 0 : c.weight))
  // When every other weight is zero, share the rest equally among them.
  const base = others.some((w) => w > 0) ? others : others.map((_, i) => (i === index ? 0 : 1))
  const scaled = distribute(base, 100 - v)
  return criteria.map((c, i) => ({ ...c, weight: i === index ? v : scaled[i] }))
}

/** Integer shares of `target` proportional to `base` (largest remainders). */
function distribute(base: number[], target: number): number[] {
  const sum = base.reduce((a, b) => a + b, 0)
  const raw = base.map((w) => (sum ? (w * target) / sum : 0))
  const out = raw.map(Math.floor)
  const order = raw.map((x, i) => [x - out[i], i] as const).sort((a, b) => b[0] - a[0])
  let missing = target - out.reduce((a, b) => a + b, 0)
  for (const [, i] of order) {
    if (missing <= 0) break
    if (base[i] > 0) {
      out[i] += 1
      missing -= 1
    }
  }
  return out
}

export function newCriterionId(criteria: Criterion[]): string {
  let n = criteria.length + 1
  while (criteria.some((c) => c.id === `c${n}`)) n++
  return `c${n}`
}

export function newCriterion(criteria: Criterion[], label: string): Criterion {
  return {
    id: newCriterionId(criteria), kind: 'skill', label, description: '', indicators: [], must_have: false,
    weight: 0, trainable: false, check: null,
  }
}

export function blankProfile(title = ''): JobProfile {
  return {
    title, language: 'en', purpose: '', responsibilities: [], location: '', employment_type: '',
    min_years: null, ideal_years: null, roles: [], budget: '',
    criteria: [{ ...newCriterion([], ''), id: 'c1', label: title || 'Fit', kind: 'other', weight: 100 }],
  }
}

export function profileValid(p: JobProfile): boolean {
  return !!p.title.trim() && p.criteria.length > 0 && totalWeight(p.criteria) === 100
    && p.criteria.every((c) => c.label.trim())
}

export function scoreTone(score: number | null | undefined): Tone {
  if (score == null) return 'neutral'
  if (score >= 75) return 'ok'
  if (score >= 55) return 'accent'
  if (score >= 45) return 'warn'
  return 'neutral'
}

/** The comparison room takes 2 to 5 candidates. */
export const MIN_COMPARE = 2
export const MAX_COMPARE = 5
