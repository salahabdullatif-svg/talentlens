import { describe, expect, it } from 'vitest'
import { blankProfile, newCriterion, profileValid, rebalance, setWeight, totalWeight } from './jobs'
import type { Criterion } from './types'

const crit = (id: string, weight: number): Criterion => ({ ...newCriterion([], id), id, label: id, weight })

describe('job weights', () => {
  it('rebalances to exactly 100', () => {
    expect(rebalance([1, 1, 1])).toEqual([34, 33, 33])
    expect(rebalance([5, 0, 5])).toEqual([50, 0, 50])
    expect(rebalance([0, 0])).toEqual([50, 50])
  })

  it('moving one slider keeps the total at 100 and the others in proportion', () => {
    const cs = [crit('a', 50), crit('b', 30), crit('c', 20)]
    const out = setWeight(cs, 0, 80)
    expect(totalWeight(out)).toBe(100)
    expect(out[0].weight).toBe(80)
    expect(out[1].weight).toBeGreaterThan(out[2].weight)
    const all = setWeight(cs, 2, 100)
    expect(all.map((c) => c.weight)).toEqual([0, 0, 100])
    const back = setWeight(all, 2, 40)
    expect(totalWeight(back)).toBe(100)
    expect(back[0].weight).toBe(30)
  })

  it('a profile is valid only with a title, labels and 100%', () => {
    const p = blankProfile('Accountant')
    expect(profileValid(p)).toBe(true)
    expect(profileValid({ ...p, criteria: [{ ...p.criteria[0], weight: 90 }] })).toBe(false)
    expect(profileValid({ ...p, title: ' ' })).toBe(false)
  })
})
