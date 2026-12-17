/* Colour assignment for chart series (tokens in index.css). */

export const SERIES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)']
/** Beyond three series the hues stop being safe to tell apart: emphasise one, grey the rest. */
export const MAX_COLOURED = SERIES.length

export function seriesColour(index: number, count: number, focus: string | null, id: string): string {
  if (count > MAX_COLOURED) return focus === id ? SERIES[0] : 'var(--deemph)'
  if (focus && focus !== id) return 'var(--deemph)'
  return SERIES[index]
}

/** "Candidate A/B" (or المرشح أ/ب) in tie-breaker text → the names shown to the recruiter.
 *  The Arabic letter must stand alone, so «المرشح بخبرة» is left as it is. */
export function namePair(text: string, a: string, b: string): string {
  return text
    .replace(/Candidate A\b|المرشح أ(?![\u0621-\u064A])/g, a)
    .replace(/Candidate B\b|المرشح ب(?![\u0621-\u064A])/g, b)
}
