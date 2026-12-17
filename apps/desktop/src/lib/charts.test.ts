import { describe, expect, it } from 'vitest'
import { MAX_COLOURED, namePair, SERIES, seriesColour } from './charts'

describe('series colours', () => {
  it('follow the entity in fixed order up to three, then switch to emphasis', () => {
    expect([0, 1, 2].map((i) => seriesColour(i, 3, null, `c${i}`))).toEqual(SERIES)
    expect(seriesColour(1, 3, 'c0', 'c1')).toBe('var(--deemph)')
    expect(seriesColour(0, 3, 'c0', 'c0')).toBe(SERIES[0])
    // Four or more: one highlighted in the first slot, the rest grey — never a fourth hue.
    expect(seriesColour(3, MAX_COLOURED + 1, 'c3', 'c3')).toBe(SERIES[0])
    expect(seriesColour(0, MAX_COLOURED + 1, 'c3', 'c0')).toBe('var(--deemph)')
  })
})

describe('tie-breaker names', () => {
  it('replaces the labels in both languages and leaves other words alone', () => {
    expect(namePair('Candidate A beats Candidate B.', 'Rana', 'Omar')).toBe('Rana beats Omar.')
    expect(namePair('المرشح أ أقوى من المرشح ب.', 'رنا', 'عمر')).toBe('رنا أقوى من عمر.')
    expect(namePair('المرشح بخبرة أطول', 'رنا', 'عمر')).toBe('المرشح بخبرة أطول')
  })
})
