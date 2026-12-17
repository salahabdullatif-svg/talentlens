import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bookmark, Hash, Info, Search, ShieldOff, Sparkles, Trash2, Users, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { shortId } from '../lib/format'
import { emptyQuery, filterChips, hasFilters, TAG_TONE, taxIndex, type TaxIndex } from '../lib/search'
import type { Filters, Interpretation, SavedSearch, SearchItem, SearchQuery, Tag, TagColor } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

type Mode = 'nl' | 'keyword'

const COLORS = Object.keys(TAG_TONE) as TagColor[]

export function SearchPage() {
  const { t, lang } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [params, setParams] = useSearchParams()

  const [mode, setMode] = useState<Mode>((params.get('mode') as Mode) ?? 'nl')
  const [input, setInput] = useState(params.get('q') ?? '')
  const [useAi, setUseAi] = useState(false)
  const [query, setQuery] = useState<SearchQuery | null>(null)
  const [interp, setInterp] = useState<Interpretation | null>(null)
  const [limit, setLimit] = useState(50)
  const [selected, setSelected] = useState<Set<string>>(new Set())

  const tax = useQuery({ queryKey: ['taxonomy'], queryFn: engine.taxonomy, staleTime: Infinity })
  const status = useQuery({ queryKey: ['search-status'], queryFn: engine.searchStatus, refetchInterval: 10_000 })
  const settings = useQuery({ queryKey: ['settings'], queryFn: engine.getSettings })
  const tags = useQuery({ queryKey: ['tags'], queryFn: engine.tags })
  const pools = useQuery({ queryKey: ['pools'], queryFn: engine.pools })
  const ix = useMemo(() => taxIndex(tax.data, lang), [tax.data, lang])
  const tagName = (id: string) => tags.data?.find((x) => x.id === id)?.name ?? shortId(id)
  const poolName = (id: string) => pools.data?.find((x) => x.id === id)?.name ?? shortId(id)

  const interpret = useMutation({
    mutationFn: (text: string) => engine.interpret(text, useAi),
    onSuccess: (r) => {
      setInterp(r)
      setQuery({ ...r.query, limit: 50, offset: 0 })
    },
  })

  const lastRun = useRef<string | null>(null)
  const runWith = (raw: string, m: Mode) => {
    const text = raw.trim()
    lastRun.current = text
    setParams(text ? { q: text, mode: m } : {}, { replace: true })
    setLimit(50)
    setSelected(new Set())
    if (m === 'nl' && text) {
      interpret.mutate(text)
    } else {
      setInterp(null)
      setQuery((q) => ({ ...(q ?? emptyQuery()), text: m === 'keyword' ? text : '', semantic: '', offset: 0 }))
    }
  }
  const run = (e?: FormEvent) => {
    e?.preventDefault()
    runWith(input, mode)
  }

  // A link such as #/search?q=... (command palette) runs the search, also when this page
  // is already open.
  const urlQ = params.get('q')
  const urlMode = (params.get('mode') as Mode) ?? 'nl'
  useEffect(() => {
    if (urlQ && urlQ !== lastRun.current) {
      setInput(urlQ)
      setMode(urlMode)
      runWith(urlQ, urlMode)
    } else if (!urlQ && lastRun.current === null) {
      lastRun.current = ''
      setQuery(emptyQuery())
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlQ, urlMode])

  const results = useQuery({
    queryKey: ['search', query, limit],
    queryFn: () => engine.search({ ...query!, limit: Math.min(limit, 200) }),
    enabled: !!query,
    placeholderData: keepPreviousData,
  })

  const setFilters = (f: Filters) => setQuery((q) => ({ ...(q ?? emptyQuery()), filters: f, offset: 0 }))
  const chips = query ? filterChips(query.filters, ix, t, tagName, poolName) : []
  const items = results.data?.items ?? []

  return (
    <div className="space-y-5 p-8">
      <PageHeader title={t('search.title')} subtitle={t('search.subtitle')} />
      <div className="grid gap-5 xl:grid-cols-4">
        <div className="space-y-5 xl:col-span-3">
          <Card>
            <form onSubmit={run} className="space-y-3" role="search">
              <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label={t('search.mode')}>
                {(['nl', 'keyword'] as Mode[]).map((m) => (
                  <button
                    key={m}
                    type="button"
                    role="tab"
                    aria-selected={mode === m}
                    onClick={() => setMode(m)}
                    className={cn(
                      'rounded-full border px-3 py-1 text-xs font-medium',
                      mode === m ? 'border-accent bg-accent/10 text-accent' : 'border-border text-muted hover:text-text',
                    )}
                  >
                    {t(`search.modes.${m}`)}
                  </button>
                ))}
                {mode === 'nl' && (
                  <label className="ms-auto flex items-center gap-2 text-xs text-muted">
                    <input
                      type="checkbox"
                      checked={useAi}
                      disabled={settings.data?.local_only}
                      onChange={(e) => setUseAi(e.target.checked)}
                    />
                    <Sparkles className="size-3.5" aria-hidden />
                    {settings.data?.local_only ? t('search.aiOffLocal') : t('search.useAi')}
                  </label>
                )}
              </div>
              <div className="flex gap-2">
                <label className="relative block flex-1">
                  <Search className="pointer-events-none absolute start-3 top-3 size-4 text-muted" aria-hidden />
                  <input
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    dir="auto"
                    aria-label={t('search.input')}
                    placeholder={mode === 'nl' ? t('search.placeholderNl') : t('search.placeholderKeyword')}
                    className="w-full rounded-md border border-border bg-surface py-2.5 pe-3 ps-9 text-sm"
                  />
                </label>
                <Button type="submit" disabled={interpret.isPending}>
                  {t('search.run')}
                </Button>
              </div>
              {mode === 'keyword' && <p className="text-xs text-muted">{t('search.booleanHelp')}</p>}
              {interpret.isError && <Alert>{describe(interpret.error)}</Alert>}
            </form>

            {interp && <InterpretationNote interp={interp} />}

            <div className="mt-4 flex flex-wrap items-center gap-1.5" data-testid="filter-chips">
              {chips.map((c) => (
                <span
                  key={c.key}
                  className="inline-flex items-center gap-1 rounded-full border border-accent/30 bg-accent/10 py-0.5 pe-1 ps-2.5 text-xs font-medium text-accent"
                >
                  <span className="text-[10px] uppercase tracking-wide opacity-70">{t(`search.kind.${c.kind}`)}</span>
                  <span dir="auto">{c.label}</span>
                  <button
                    type="button"
                    onClick={() => setFilters(c.remove(query!.filters))}
                    aria-label={t('search.removeChip', { label: c.label })}
                    className="rounded-full p-0.5 hover:bg-accent/20"
                  >
                    <X className="size-3" aria-hidden />
                  </button>
                </span>
              ))}
            </div>
            {query?.semantic && (
              <p className="mt-2 text-xs text-muted">
                {t('search.meaning')}: <span dir="auto">{query.semantic}</span>
              </p>
            )}
            {query && <FilterBar ix={ix} filters={query.filters} onChange={setFilters} />}
          </Card>

          <Card>
            <CardHeader
              title={
                results.data
                  ? t('search.results', { n: results.data.total, ms: results.data.took_ms })
                  : t('search.resultsTitle')
              }
              action={
                <div className="flex items-center gap-2">
                  {status.data && !status.data.semantic_ready && (
                    <span className="text-xs text-muted">{t('search.semanticOff')}</span>
                  )}
                  {results.data?.semantic && <Badge tone="accent">{t('search.semanticOn')}</Badge>}
                  {query && (
                    <select
                      aria-label={t('search.sort')}
                      value={query.sort}
                      onChange={(e) => setQuery({ ...query, sort: e.target.value as SearchQuery['sort'] })}
                      className="rounded border border-border bg-surface px-2 py-1 text-xs"
                    >
                      {(['relevance', 'recent', 'experience'] as const).map((s) => (
                        <option key={s} value={s}>
                          {t(`search.sorts.${s}`)}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              }
            />
            {selected.size > 0 && (
              <BulkBar
                ids={[...selected]}
                tags={tags.data ?? []}
                pools={pools.data ?? []}
                onDone={() => {
                  setSelected(new Set())
                  qc.invalidateQueries({ queryKey: ['search'] })
                  qc.invalidateQueries({ queryKey: ['tags'] })
                  qc.invalidateQueries({ queryKey: ['pools'] })
                }}
              />
            )}
            {results.isError && <Alert>{describe(results.error)}</Alert>}
            {items.length === 0 && results.data ? (
              <p className="py-8 text-center text-sm text-muted">{t('search.none')}</p>
            ) : (
              <ul className="divide-y divide-border/60" data-testid="search-results">
                {items.map((item) => (
                  <ResultRow
                    key={item.id}
                    item={item}
                    ix={ix}
                    tags={tags.data ?? []}
                    checked={selected.has(item.id)}
                    onCheck={(on) =>
                      setSelected((s) => {
                        const n = new Set(s)
                        if (on) n.add(item.id)
                        else n.delete(item.id)
                        return n
                      })
                    }
                  />
                ))}
              </ul>
            )}
            {results.data && items.length < results.data.total && limit < 200 && (
              <div className="pt-3 text-center">
                <Button variant="secondary" onClick={() => setLimit((l) => l + 50)}>
                  {t('search.more')}
                </Button>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-5">
          <SavedSearches
            current={query ? { mode, input, search: query } : null}
            onOpen={(s) => {
              setMode(s.query.mode)
              setInput(s.query.input)
              setInterp(null)
              setQuery({ ...s.query.search, offset: 0 })
              engine.markSearchRun(s.id).catch(() => undefined)
            }}
          />
          <TagsPanel
            tags={tags.data ?? []}
            filters={query?.filters ?? null}
            onPick={(id) => query && setFilters({ ...query.filters, tags: [...new Set([...query.filters.tags, id])] })}
          />
          <PoolsPanel onPick={(id) => setFilters({ ...(query ?? emptyQuery()).filters, pool_id: id })} />
        </div>
      </div>
    </div>
  )
}

function InterpretationNote({ interp }: { interp: Interpretation }) {
  const { t, errorText } = useI18n()
  return (
    <div className="mt-3 space-y-1.5 text-xs text-muted" data-testid="interpretation">
      <p className="flex flex-wrap items-center gap-1.5">
        <Info className="size-3.5" aria-hidden />
        {interp.method === 'ai'
          ? t('search.readByAi', { model: interp.model ?? '' })
          : t('search.readByRules')}
        {interp.cached && <Badge>{t('search.cached')}</Badge>}
        {interp.fallback && <span>— {t('search.fallback', { reason: errorText(interp.fallback, interp.fallback) })}</span>}
      </p>
      {interp.ignored.length > 0 && (
        <p className="flex flex-wrap items-center gap-1.5 text-warn" data-testid="ignored">
          <ShieldOff className="size-3.5" aria-hidden />
          {t('search.ignored')}
          {interp.ignored.map((w) => (
            <span key={w} className="rounded border border-warn/40 px-1.5 line-through" dir="auto">
              {w}
            </span>
          ))}
        </p>
      )}
    </div>
  )
}

/** Quick filters that add to the chips (the chips remain the single place to remove). */
function FilterBar({ ix, filters, onChange }: { ix: TaxIndex; filters: Filters; onChange: (f: Filters) => void }) {
  const { t, lang } = useI18n()
  const engine = useEngine()
  const tax = useQuery({ queryKey: ['taxonomy'], queryFn: engine.taxonomy, staleTime: Infinity })
  const sortBy = (xs: { id: string; label: string }[]) => xs.sort((a, b) => a.label.localeCompare(b.label, lang))
  const roles = sortBy((tax.data?.roles ?? []).map((r) => ({ id: r.id, label: ix.role(r.id) })))
  const skills = sortBy((tax.data?.skills ?? []).map((s) => ({ id: s.id, label: ix.skill(s.id) })))
  const places = [
    ...(tax.data?.regions ?? []).map((r) => ({ id: r.id, label: ix.place(r.id) })),
    ...sortBy((tax.data?.countries ?? []).map((c) => ({ id: c.code, label: ix.place(c.code) }))),
  ]
  const languages = sortBy((tax.data?.languages ?? []).map((l) => ({ id: l.code, label: ix.language(l.code) })))
  const select = (name: string, opts: { id: string; label: string }[], add: (id: string) => Filters) => (
    <select
      aria-label={t(`search.add.${name}`)}
      value=""
      onChange={(e) => e.target.value && onChange(add(e.target.value))}
      className="rounded-md border border-border bg-surface px-2 py-1.5 text-xs"
    >
      <option value="">+ {t(`search.add.${name}`)}</option>
      {opts.map((o) => (
        <option key={o.id} value={o.id}>
          {o.label}
        </option>
      ))}
    </select>
  )
  const uniq = <T,>(xs: T[]) => [...new Set(xs)]
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border pt-3">
      {select('role', roles, (id) => ({ ...filters, roles: uniq([...filters.roles, id]) }))}
      {select('skill', skills, (id) => ({ ...filters, skills_all: uniq([...filters.skills_all, id]) }))}
      {select('place', places, (id) => ({ ...filters, countries: uniq([...filters.countries, id]) }))}
      {select('language', languages, (id) => ({
        ...filters,
        languages: [...filters.languages.filter((l) => l.code !== id), { code: id, min_level: 4 }],
      }))}
      <label className="flex items-center gap-1.5 text-xs text-muted">
        {t('search.add.minYears')}
        <input
          type="number"
          min={0}
          max={50}
          value={filters.min_years ?? ''}
          onChange={(e) => onChange({ ...filters, min_years: e.target.value === '' ? null : Number(e.target.value) })}
          className="w-16 rounded-md border border-border bg-surface px-2 py-1 text-xs"
        />
      </label>
      {filters.countries.length > 0 && (
        <select
          aria-label={t('search.add.scope')}
          value={filters.country_scope}
          onChange={(e) => onChange({ ...filters, country_scope: e.target.value as Filters['country_scope'] })}
          className="rounded-md border border-border bg-surface px-2 py-1.5 text-xs"
        >
          {(['any', 'current', 'experience'] as const).map((s) => (
            <option key={s} value={s}>
              {t(`search.scopeOption.${s}`)}
            </option>
          ))}
        </select>
      )}
      {hasFilters(filters) && (
        <button type="button" onClick={() => onChange({ ...emptyQuery().filters })} className="text-xs text-accent hover:underline">
          {t('search.clear')}
        </button>
      )}
    </div>
  )
}

function ResultRow({
  item, ix, tags, checked, onCheck,
}: {
  item: SearchItem
  ix: TaxIndex
  tags: Tag[]
  checked: boolean
  onCheck: (on: boolean) => void
}) {
  const { t, fmtNumber } = useI18n()
  const m = item.match
  const reasons: string[] = [
    ...m.roles.map((r) => ix.role(r)),
    ...m.countries.map((c) => ix.place(c)),
    ...m.languages.map((l) => ix.language(l)),
    ...m.industries.map((i) => ix.industry(i)),
    ...m.employer_groups.map((g) => ix.group(g)),
  ]
  if (m.years) reasons.push(t('search.why.years'))
  if (m.keyword) reasons.push(t('search.why.keyword'))
  const tagById = new Map(tags.map((x) => [x.id, x]))
  return (
    <li className="flex gap-3 py-3" data-testid="result">
      <input
        type="checkbox"
        className="mt-1"
        checked={checked}
        onChange={(e) => onCheck(e.target.checked)}
        aria-label={t('search.select', { name: item.name ?? shortId(item.id) })}
      />
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <Link to={`/candidates/${item.id}`} className="font-medium text-accent hover:underline" dir="auto">
            {item.name ?? t('candidates.hidden', { id: shortId(item.id) })}
          </Link>
          <span className="text-sm" dir="auto">
            {item.role ? ix.role(item.role) : (item.headline ?? '')}
          </span>
          <span className="text-xs text-muted">
            {t('candidates.years', { n: fmtNumber(item.experience_months / 12, { maximumFractionDigits: 1 }) })}
            {item.current_country && ` · ${ix.place(item.current_country)}`}
            {item.seniority != null && ` · ${t(`seniority.${item.seniority}`)}`}
          </span>
        </div>
        <div className="flex flex-wrap gap-1">
          {item.skills.map((s) => (
            <span
              key={s}
              className={cn(
                'rounded border px-1.5 py-0.5 text-[11px]',
                m.skills.includes(s) ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border text-muted',
              )}
            >
              {ix.skill(s)}
            </span>
          ))}
          {item.tags.map((id) => {
            const tag = tagById.get(id)
            return tag ? (
              <span key={id} className={cn('rounded-full border px-1.5 py-0.5 text-[11px]', TAG_TONE[tag.color])}>
                #{tag.name}
              </span>
            ) : null
          })}
        </div>
        {(reasons.length > 0 || m.similarity != null) && (
          <p className="text-xs text-muted" data-testid="why">
            {t('search.why.label')} {reasons.join(' · ')}
            {m.similarity != null && ` · ${t('search.why.similarity', { n: Math.round(m.similarity * 100) })}`}
          </p>
        )}
      </div>
    </li>
  )
}

function BulkBar({ ids, tags, pools, onDone }: { ids: string[]; tags: Tag[]; pools: { id: string; name: string }[]; onDone: () => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const add = useMutation({
    mutationFn: async ({ kind, id }: { kind: 'tag' | 'pool'; id: string }) =>
      kind === 'tag' ? engine.tagCandidates(id, ids) : engine.addToPool(id, ids),
    onSuccess: onDone,
  })
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 rounded-md border border-accent/30 bg-accent/5 px-3 py-2 text-sm" data-testid="bulk-bar">
      <span className="font-medium">{t('search.selected', { n: ids.length })}</span>
      <select
        aria-label={t('search.addToPool')}
        value=""
        onChange={(e) => e.target.value && add.mutate({ kind: 'pool', id: e.target.value })}
        className="rounded border border-border bg-surface px-2 py-1 text-xs"
      >
        <option value="">{t('search.addToPool')}</option>
        {pools.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      <select
        aria-label={t('search.addTag')}
        value=""
        onChange={(e) => e.target.value && add.mutate({ kind: 'tag', id: e.target.value })}
        className="rounded border border-border bg-surface px-2 py-1 text-xs"
      >
        <option value="">{t('search.addTag')}</option>
        {tags.filter((x) => !x.smart).map((x) => (
          <option key={x.id} value={x.id}>
            #{x.name}
          </option>
        ))}
      </select>
      {add.isError && <span className="text-xs text-danger">{describe(add.error)}</span>}
    </div>
  )
}

function SavedSearches({ current, onOpen }: { current: SavedSearch['query'] | null; onOpen: (s: SavedSearch) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['saved-searches'], queryFn: engine.savedSearches })
  const refresh = () => qc.invalidateQueries({ queryKey: ['saved-searches'] })
  const save = useMutation({
    mutationFn: (name: string) => engine.saveSearch(name, current!),
    onSuccess: refresh,
  })
  const remove = useMutation({ mutationFn: engine.deleteSavedSearch, onSuccess: refresh })
  return (
    <Card>
      <CardHeader
        title={t('search.saved')}
        action={
          <Button
            variant="secondary"
            className="px-2 py-1 text-xs"
            disabled={!current}
            onClick={() => {
              const name = window.prompt(t('search.saveName'), current?.input || '')
              if (name?.trim()) save.mutate(name.trim())
            }}
          >
            <Bookmark className="size-3.5" aria-hidden />
            {t('search.save')}
          </Button>
        }
      />
      {(list.data ?? []).length === 0 ? (
        <p className="text-xs text-muted">{t('search.savedEmpty')}</p>
      ) : (
        <ul className="space-y-1 text-sm" data-testid="saved-searches">
          {list.data!.map((s) => (
            <li key={s.id} className="flex items-center gap-2">
              <button onClick={() => onOpen(s)} className="flex-1 truncate text-start text-accent hover:underline" dir="auto">
                {s.name}
              </button>
              <button onClick={() => remove.mutate(s.id)} aria-label={t('common.remove')} className="text-muted hover:text-danger">
                <Trash2 className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function TagsPanel({ tags, filters, onPick }: { tags: Tag[]; filters: Filters | null; onPick: (id: string) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [name, setName] = useState('')
  const [color, setColor] = useState<TagColor>('blue')
  const [smart, setSmart] = useState(false)
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['tags'] })
    qc.invalidateQueries({ queryKey: ['search'] })
  }
  const create = useMutation({
    mutationFn: () => engine.createTag(name.trim(), color, smart && filters ? { ...filters, tags: [], pool_id: null } : null),
    onSuccess: () => {
      setName('')
      setSmart(false)
      refresh()
    },
  })
  const remove = useMutation({ mutationFn: engine.deleteTag, onSuccess: refresh })
  return (
    <Card>
      <CardHeader title={t('tags.title')} />
      <ul className="mb-3 flex flex-wrap gap-1.5" data-testid="tags">
        {tags.map((tag) => (
          <li key={tag.id} className={cn('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs', TAG_TONE[tag.color])}>
            <button onClick={() => onPick(tag.id)} title={tag.smart ? t('tags.smartHint') : undefined} dir="auto">
              {tag.smart ? <Sparkles className="inline size-3" aria-hidden /> : <Hash className="inline size-3" aria-hidden />}
              {tag.name} ({tag.count})
            </button>
            <button
              onClick={() => window.confirm(t('tags.deleteConfirm', { name: tag.name })) && remove.mutate(tag.id)}
              aria-label={t('tags.delete', { name: tag.name })}
            >
              <X className="size-3" aria-hidden />
            </button>
          </li>
        ))}
        {tags.length === 0 && <li className="text-xs text-muted">{t('tags.empty')}</li>}
      </ul>
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim()) create.mutate()
        }}
      >
        <div className="flex gap-1.5">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('tags.new')}
            aria-label={t('tags.new')}
            className="min-w-0 flex-1 rounded-md border border-border bg-surface px-2 py-1 text-xs"
          />
          <select
            aria-label={t('tags.color')}
            value={color}
            onChange={(e) => setColor(e.target.value as TagColor)}
            className="rounded-md border border-border bg-surface px-1 py-1 text-xs"
          >
            {COLORS.map((c) => (
              <option key={c} value={c}>
                {t(`tags.colors.${c}`)}
              </option>
            ))}
          </select>
          <Button type="submit" className="px-2 py-1 text-xs" disabled={!name.trim() || create.isPending}>
            {t('tags.add')}
          </Button>
        </div>
        <label className="flex items-center gap-1.5 text-xs text-muted">
          <input type="checkbox" checked={smart} disabled={!filters || !hasFilters(filters)} onChange={(e) => setSmart(e.target.checked)} />
          {t('tags.smartFromFilters')}
        </label>
        {create.isError && <p className="text-xs text-danger">{describe(create.error)}</p>}
      </form>
    </Card>
  )
}

function PoolsPanel({ onPick }: { onPick: (id: string) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const pools = useQuery({ queryKey: ['pools'], queryFn: engine.pools })
  const refresh = () => qc.invalidateQueries({ queryKey: ['pools'] })
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'pool' | 'shortlist'>('pool')
  const create = useMutation({
    mutationFn: () => engine.createPool(name.trim(), kind),
    onSuccess: () => {
      setName('')
      refresh()
    },
  })
  const remove = useMutation({ mutationFn: engine.deletePool, onSuccess: refresh })
  return (
    <Card>
      <CardHeader title={t('pools.title')} />
      <ul className="mb-3 space-y-1 text-sm" data-testid="pools">
        {(pools.data ?? []).map((p) => (
          <li key={p.id} className="flex items-center gap-2">
            <Users className="size-3.5 text-muted" aria-hidden />
            <button onClick={() => onPick(p.id)} className="flex-1 truncate text-start text-accent hover:underline" dir="auto">
              {p.name}
            </button>
            <Badge>{t(`pools.kinds.${p.kind}`)}</Badge>
            <span className="text-xs text-muted">{p.count}</span>
            <button
              onClick={() => window.confirm(t('pools.deleteConfirm', { name: p.name })) && remove.mutate(p.id)}
              aria-label={t('pools.delete', { name: p.name })}
              className="text-muted hover:text-danger"
            >
              <Trash2 className="size-3.5" aria-hidden />
            </button>
          </li>
        ))}
        {(pools.data ?? []).length === 0 && <li className="text-xs text-muted">{t('pools.empty')}</li>}
      </ul>
      <form
        className="flex gap-1.5"
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim()) create.mutate()
        }}
      >
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={t('pools.new')}
          aria-label={t('pools.new')}
          className="min-w-0 flex-1 rounded-md border border-border bg-surface px-2 py-1 text-xs"
        />
        <select
          aria-label={t('pools.kind')}
          value={kind}
          onChange={(e) => setKind(e.target.value as 'pool' | 'shortlist')}
          className="rounded-md border border-border bg-surface px-1 py-1 text-xs"
        >
          <option value="pool">{t('pools.kinds.pool')}</option>
          <option value="shortlist">{t('pools.kinds.shortlist')}</option>
        </select>
        <Button type="submit" className="px-2 py-1 text-xs" disabled={!name.trim()}>
          {t('pools.add')}
        </Button>
      </form>
    </Card>
  )
}
