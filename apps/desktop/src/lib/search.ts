/**
 * Search helpers: an empty query, taxonomy labels and the editable chips shown for the
 * active filters. Chips are derived from the filters themselves, so a chip set by the
 * natural-language reader and one set by hand look and behave the same.
 */
import type { Filters, Labels, SearchQuery, TagColor, Taxonomy } from './types'

export const emptyFilters = (): Filters => ({
  roles: [], isco: [], skills_all: [], skills_any: [], min_years: null, max_years: null,
  seniority_min: null, seniority_max: null, countries: [], country_scope: 'any', languages: [],
  education_min: null, industries: [], employer_groups: [], tags: [], pool_id: null,
  active_within_years: null,
})

export const emptyQuery = (): SearchQuery => ({
  text: '', semantic: '', filters: emptyFilters(), sort: 'relevance', limit: 50, offset: 0,
})

export function hasFilters(f: Filters): boolean {
  return JSON.stringify(f) !== JSON.stringify(emptyFilters())
}

export function label(item: Labels | undefined, lang: string, fallback: string): string {
  if (!item) return fallback
  return (lang === 'ar' ? item.ar : lang === 'fr' ? item.fr : undefined) ?? item.en ?? fallback
}

export interface TaxIndex {
  role: (id: string) => string
  skill: (id: string) => string
  place: (code: string) => string
  language: (code: string) => string
  industry: (id: string) => string
  group: (id: string) => string
  isco: (code: string) => string
}

export function taxIndex(tax: Taxonomy | undefined, lang: string): TaxIndex {
  const by = <T extends Labels>(items: T[] | undefined, key: (x: T) => string) => {
    const m = new Map<string, T>()
    for (const x of items ?? []) m.set(key(x), x)
    return (id: string) => label(m.get(id), lang, id)
  }
  const countries = by(tax?.countries, (c) => c.code)
  const regions = new Map((tax?.regions ?? []).map((r) => [r.id, r]))
  return {
    role: by(tax?.roles, (r) => r.id),
    skill: by(tax?.skills, (s) => s.id),
    place: (code) => (regions.has(code) ? label(regions.get(code), lang, code) : countries(code)),
    language: by(tax?.languages, (l) => l.code),
    industry: by(tax?.industries, (i) => i.id),
    group: by(tax?.employer_groups, (g) => g.id),
    isco: by(tax?.isco, (u) => u.code),
  }
}

export interface FilterChip {
  key: string
  kind: string
  label: string
  remove: (f: Filters) => Filters
}

const without = <T,>(xs: T[], x: T) => xs.filter((y) => y !== x)

/** One removable chip per filter value. `t` translates the generic parts. */
export function filterChips(
  f: Filters,
  ix: TaxIndex,
  t: (key: string, vars?: Record<string, string | number>) => string,
  tagName: (id: string) => string = (id) => id,
  poolName: (id: string) => string = (id) => id,
): FilterChip[] {
  const chips: FilterChip[] = []
  for (const r of f.roles) chips.push({ key: `role:${r}`, kind: 'role', label: ix.role(r), remove: (g) => ({ ...g, roles: without(g.roles, r) }) })
  for (const c of f.isco) chips.push({ key: `isco:${c}`, kind: 'role', label: ix.isco(c), remove: (g) => ({ ...g, isco: without(g.isco, c) }) })
  for (const s of f.skills_all) chips.push({ key: `skill:${s}`, kind: 'skill', label: ix.skill(s), remove: (g) => ({ ...g, skills_all: without(g.skills_all, s) }) })
  if (f.skills_any.length)
    chips.push({
      key: 'skills_any', kind: 'skill',
      label: f.skills_any.map(ix.skill).join(` ${t('search.or')} `),
      remove: (g) => ({ ...g, skills_any: [] }),
    })
  if (f.min_years != null || f.max_years != null) {
    const lbl = f.min_years != null && f.max_years != null
      ? t('search.chip.yearsRange', { min: f.min_years, max: f.max_years })
      : f.min_years != null ? t('search.chip.yearsMin', { n: f.min_years }) : t('search.chip.yearsMax', { n: f.max_years! })
    chips.push({ key: 'years', kind: 'years', label: lbl, remove: (g) => ({ ...g, min_years: null, max_years: null }) })
  }
  if (f.seniority_min != null || f.seniority_max != null) {
    const lvl = f.seniority_min ?? f.seniority_max!
    chips.push({
      key: 'seniority', kind: 'seniority',
      label: f.seniority_max != null && f.seniority_min == null
        ? t('search.chip.seniorityMax', { level: t(`seniority.${lvl}`) })
        : t('search.chip.seniorityMin', { level: t(`seniority.${lvl}`) }),
      remove: (g) => ({ ...g, seniority_min: null, seniority_max: null }),
    })
  }
  for (const c of f.countries)
    chips.push({
      key: `country:${c}`, kind: 'country',
      label: f.country_scope === 'any' ? ix.place(c) : t(`search.scope.${f.country_scope}`, { place: ix.place(c) }),
      remove: (g) => {
        const countries = without(g.countries, c)
        return { ...g, countries, country_scope: countries.length ? g.country_scope : 'any' }
      },
    })
  for (const lg of f.languages)
    chips.push({
      key: `lang:${lg.code}`, kind: 'language',
      label: lg.min_level > 0 ? `${ix.language(lg.code)} · ${t(`cefr.${lg.min_level}`)}` : ix.language(lg.code),
      remove: (g) => ({ ...g, languages: g.languages.filter((x) => x.code !== lg.code) }),
    })
  if (f.education_min != null)
    chips.push({ key: 'edu', kind: 'education', label: t('search.chip.education', { level: t(`educationRank.${f.education_min}`) }), remove: (g) => ({ ...g, education_min: null }) })
  for (const i of f.industries) chips.push({ key: `ind:${i}`, kind: 'industry', label: ix.industry(i), remove: (g) => ({ ...g, industries: without(g.industries, i) }) })
  for (const e of f.employer_groups) chips.push({ key: `grp:${e}`, kind: 'employer_group', label: ix.group(e), remove: (g) => ({ ...g, employer_groups: without(g.employer_groups, e) }) })
  for (const tag of f.tags) chips.push({ key: `tag:${tag}`, kind: 'tag', label: `#${tagName(tag)}`, remove: (g) => ({ ...g, tags: without(g.tags, tag) }) })
  if (f.pool_id) chips.push({ key: 'pool', kind: 'pool', label: poolName(f.pool_id), remove: (g) => ({ ...g, pool_id: null }) })
  if (f.active_within_years != null)
    chips.push({ key: 'active', kind: 'years', label: t('search.chip.active', { n: f.active_within_years }), remove: (g) => ({ ...g, active_within_years: null }) })
  return chips
}

export const TAG_TONE: Record<TagColor, string> = {
  slate: 'bg-surface-2 text-muted border-border',
  blue: 'bg-sky-500/10 text-sky-600 border-sky-500/30 dark:text-sky-300',
  green: 'bg-emerald-500/10 text-emerald-600 border-emerald-500/30 dark:text-emerald-300',
  amber: 'bg-amber-500/10 text-amber-700 border-amber-500/30 dark:text-amber-300',
  red: 'bg-rose-500/10 text-rose-600 border-rose-500/30 dark:text-rose-300',
  violet: 'bg-violet-500/10 text-violet-600 border-violet-500/30 dark:text-violet-300',
  teal: 'bg-teal-500/10 text-teal-700 border-teal-500/30 dark:text-teal-300',
  pink: 'bg-pink-500/10 text-pink-600 border-pink-500/30 dark:text-pink-300',
}
