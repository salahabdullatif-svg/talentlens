import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, FileDown, FileSpreadsheet, GitCompareArrows, HelpCircle, RefreshCw, Scale, Sparkles, XCircle } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Legend, RadarChart } from '../components/charts'
import { ReportError } from '../components/ReportError'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { MAX_COLOURED, namePair } from '../lib/charts'
import { saveBlob } from '../lib/download'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct, shortId } from '../lib/format'
import { MAX_COMPARE, MIN_COMPARE, scoreTone, TIER_TONE } from '../lib/jobs'
import type { CompareCandidate, ComparisonView, DecisionMemo, EvidenceQuote, Pairwise } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

const select = 'rounded-md border border-border bg-surface px-3 py-2 text-sm'

/** Comparison and decision room (Section 3.7). */
export function ComparePage() {
  const { t } = useI18n()
  const engine = useEngine()
  const [params, setParams] = useSearchParams()
  const jobId = params.get('job') ?? ''
  const ids = useMemo(() => (params.get('ids') ?? '').split(',').filter(Boolean), [params])
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  const setSel = (job: string, next: string[]) => {
    const p: Record<string, string> = {}
    if (job) p.job = job
    if (next.length) p.ids = next.join(',')
    setParams(p, { replace: true })
  }
  const job = jobs.data?.items.find((j) => j.id === jobId)
  return (
    <div className="space-y-6 p-8">
      <PageHeader title={t('nav.compare')} subtitle={t('compare.pageSubtitle')} />
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <label className="space-y-1.5 text-sm font-medium">
            {t('compare.job')}
            <select className={`block ${select}`} value={jobId} onChange={(e) => setSel(e.target.value, [])}>
              <option value="">{t('compare.chooseJob')}</option>
              {jobs.data?.items.filter((j) => j.status !== 'closed').map((j) => (
                <option key={j.id} value={j.id}>{j.title}</option>
              ))}
            </select>
          </label>
          {jobId && <span className="pb-2 text-sm text-muted">{t('compare.picked', { n: ids.length, max: MAX_COMPARE })}</span>}
        </div>
        {job && <Picker runId={job.last_run_id} ids={ids} onChange={(next) => setSel(jobId, next)} />}
      </Card>
      {jobId && ids.length >= MIN_COMPARE && <Room jobId={jobId} ids={ids} />}
      {jobId && ids.length > 0 && ids.length < MIN_COMPARE && <Alert tone="warn">{t('compare.needTwo')}</Alert>}
    </div>
  )
}

function Picker({ runId, ids, onChange }: { runId: string | null; ids: string[]; onChange: (ids: string[]) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const results = useQuery({
    queryKey: ['match-results', runId],
    queryFn: () => engine.matchResults(runId!),
    enabled: !!runId,
  })
  if (!runId) return <p className="mt-4 text-sm text-muted">{t('compare.noRun')}</p>
  const items = (results.data?.items ?? []).slice(0, 30)
  const toggle = (id: string) =>
    onChange(ids.includes(id) ? ids.filter((x) => x !== id) : ids.length < MAX_COMPARE ? [...ids, id] : ids)
  return (
    <div className="mt-4">
      <p className="mb-2 text-xs text-muted">{t('compare.pickHint')}</p>
      <ul className="grid gap-1.5 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((it) => {
          const name = it.name ?? t('candidates.hidden', { id: shortId(it.candidate_id) })
          const on = ids.includes(it.candidate_id)
          return (
            <li key={it.candidate_id}>
              <label className="flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-surface-2">
                <input type="checkbox" className="size-4" checked={on} disabled={!on && ids.length >= MAX_COMPARE}
                  onChange={() => toggle(it.candidate_id)} aria-label={t('compare.pick', { name })} />
                <span className="min-w-0 flex-1 truncate" dir="auto">{name}</span>
                {it.score != null
                  ? <Badge tone={scoreTone(it.score)}>{Math.round(it.score)}</Badge>
                  : <Badge>{Math.round(it.prescore)}</Badge>}
              </label>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function useNames(view: ComparisonView | undefined) {
  const { t } = useI18n()
  return useMemo(() => {
    const m: Record<string, string> = {}
    view?.candidates.forEach((c) => {
      m[c.candidate_id] = c.name ?? t('candidates.hidden', { id: shortId(c.candidate_id) })
    })
    return m
  }, [view, t])
}

function Room({ jobId, ids }: { jobId: string; ids: string[] }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const settings = useQuery({ queryKey: ['settings'], queryFn: engine.getSettings })
  const key = ['compare', jobId, ids.join(',')]
  const view = useQuery({
    queryKey: key,
    queryFn: () => engine.compare(jobId, ids),
    refetchInterval: (q) =>
      q.state.data?.candidates.some((c) => c.status === 'pending' || c.status === 'running') ||
      q.state.data?.pairwise.some((p) => p.status === 'running')
        ? 1500
        : false,
  })
  const v = view.data
  const names = useNames(v)
  const localOnly = !!settings.data?.local_only
  const missing = v?.candidates.filter((c) => c.status === 'not_evaluated' || c.status === 'failed') ?? []
  const evaluate = useMutation({
    mutationFn: () => engine.evaluateCompare(jobId, ids),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  })
  const exportXlsx = useMutation({
    mutationFn: async () => saveBlob(await engine.file(`/jobs/${jobId}/compare.xlsx`, { candidate_ids: ids }), 'comparison.xlsx'),
  })
  if (view.isError) return <Alert>{describe(view.error)}</Alert>
  if (!v) return null
  const busy = v.candidates.some((c) => c.status === 'pending' || c.status === 'running')
  return (
    <>
      {localOnly && <Alert tone="warn">{t('compare.localOnly')}</Alert>}
      {missing.length > 0 && !busy && (
        <Card className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm">{t('compare.evaluateHint', { n: missing.length })}</p>
          <Button onClick={() => evaluate.mutate()} disabled={localOnly || evaluate.isPending}>
            <Sparkles className="size-4" aria-hidden />
            {t('compare.evaluate', { n: missing.length })}
          </Button>
          {evaluate.isError && <div className="w-full"><Alert>{describe(evaluate.error)}</Alert></div>}
        </Card>
      )}
      {busy && <Alert tone="warn">{t('compare.evaluating')}</Alert>}
      <div className="grid gap-6 2xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <RadarCard view={v} names={names} />
        <Card>
          <CardHeader title={t('compare.tableTitle')} action={
            <Button variant="secondary" onClick={() => exportXlsx.mutate()} disabled={exportXlsx.isPending}>
              <FileSpreadsheet className="size-4" aria-hidden />{t('compare.exportCompare')}
            </Button>} />
          <SideBySide view={v} names={names} />
        </Card>
      </div>
      <CriteriaTable view={v} names={names} />
      <TieBreaker jobId={jobId} view={v} names={names} localOnly={localOnly} queryKey={key} />
      <MemoCard jobId={jobId} ids={ids} view={v} names={names} localOnly={localOnly} />
    </>
  )
}

function RadarCard({ view, names }: { view: ComparisonView; names: Record<string, string> }) {
  const { t } = useI18n()
  const [focus, setFocus] = useState<string | null>(null)
  const drawn = view.candidates.filter((c) => c.result)
  const skipped = view.candidates.filter((c) => !c.result)
  const crit = view.job.criteria
  const emphasis = drawn.length > MAX_COLOURED
  const shownFocus = emphasis ? focus ?? drawn[0]?.candidate_id ?? null : focus
  return (
    <Card>
      <CardHeader title={t('compare.radarTitle')} description={t('compare.radarHint')} />
      {emphasis && <p className="mb-2 text-xs text-muted">{t('compare.radarEmphasis')}</p>}
      <Legend items={drawn.map((c) => ({ id: c.candidate_id, name: names[c.candidate_id] }))} focus={shownFocus} onFocus={setFocus} />
      {crit.length >= 3 && drawn.length > 0 ? (
        <RadarChart
          axes={crit.map((c) => c.label)}
          series={drawn.map((c) => ({
            id: c.candidate_id,
            name: names[c.candidate_id],
            values: crit.map((k) => {
              const s = c.result!.criteria[k.id]
              return !s || s.insufficient_evidence ? null : s.score
            }),
          }))}
          focus={shownFocus}
          onFocus={setFocus}
          insufficientLabel={t('match.insufficient')}
        />
      ) : (
        <p className="mt-4 text-sm text-muted">{t('compare.radarFew')}</p>
      )}
      {skipped.length > 0 && (
        <p className="mt-2 text-xs text-muted">{t('compare.notInRadar', { names: skipped.map((c) => names[c.candidate_id]).join('، ') })}</p>
      )}
    </Card>
  )
}

function SideBySide({ view, names }: { view: ComparisonView; names: Record<string, string> }) {
  const { t } = useI18n()
  const cell = 'py-2 pe-3 align-top'
  const row = (label: string, render: (c: CompareCandidate) => ReactNode) => (
    <tr>
      <th scope="row" className={`${cell} text-start text-xs font-medium text-muted`}>{label}</th>
      {view.candidates.map((c) => <td key={c.candidate_id} className={cell}>{render(c)}</td>)}
    </tr>
  )
  const riskText = (code: string) => t(`compare.risk.${code.startsWith('flag_') ? 'flag' : code}`)
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr>
            <th className="sr-only">{t('match.criterion')}</th>
            {view.candidates.map((c) => (
              <th key={c.candidate_id} scope="col" className="pb-2 pe-3 text-start align-bottom">
                <Link to={`/candidates/${c.candidate_id}`} className="text-accent hover:underline" dir="auto">{names[c.candidate_id]}</Link>
                <p className="text-xs font-normal text-muted" dir="auto">{c.headline}</p>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {row(t('compare.score'), (c) => c.score != null
            ? <Badge tone={scoreTone(c.score)}><span data-testid="compare-score">{Math.round(c.score)}</span></Badge>
            : <Badge>{t(c.status === 'not_evaluated' ? 'compare.notEvaluated' : `match.itemStatus.${c.status}`)}</Badge>)}
          {row(t('compare.tier'), (c) => c.tier ? <Badge tone={TIER_TONE[c.tier]}>{t(`match.tier.${c.tier}`)}</Badge> : t('compare.none'))}
          {row(t('compare.experience'), (c) => c.experience_months != null ? t('match.years', { n: Math.round(c.experience_months / 12) }) : t('compare.none'))}
          {row(t('compare.availability'), (c) => <span dir="auto">{c.availability || t('compare.notStated')}</span>)}
          {row(t('compare.salary'), (c) => <span dir="auto">{c.expected_salary || t('compare.notStated')}</span>)}
          {row(t('compare.strengths'), (c) => c.strengths.length ? (
            <ul className="space-y-0.5 text-xs">{c.strengths.map((s) => <li key={s.criterion_id} dir="auto">+ {s.label} ({s.score}/4)</li>)}</ul>
          ) : t('compare.none'))}
          {row(t('compare.risks'), (c) => c.risks.length ? (
            <ul className="space-y-0.5 text-xs">
              {c.risks.map((r, i) => <li key={i} dir="auto" className="text-warn">{riskText(r.code)}{r.label ? `: ${r.label}` : ''}</li>)}
            </ul>
          ) : t('compare.none'))}
        </tbody>
      </table>
      {view.job.budget && <p className="mt-3 text-xs text-muted" dir="auto">{t('compare.budget', { budget: view.job.budget })}</p>}
    </div>
  )
}

function Quote({ e }: { e: EvidenceQuote }) {
  const { t } = useI18n()
  return (
    <p className="flex items-start gap-1 text-xs text-muted" dir="auto">
      {e.verified
        ? <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-ok" aria-label={t('match.verified')} />
        : <XCircle className="mt-0.5 size-3 shrink-0 text-danger" aria-label={t('match.notFound')} />}
      “{e.quote}”
    </p>
  )
}

/** Evidence table: every criterion for every candidate (the radar's table view). */
function CriteriaTable({ view, names }: { view: ComparisonView; names: Record<string, string> }) {
  const { t } = useI18n()
  return (
    <Card>
      <CardHeader title={t('match.evidence')} />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-xs text-muted">
              <th className="py-1 pe-3 text-start font-medium">{t('match.criterion')}</th>
              {view.candidates.map((c) => <th key={c.candidate_id} className="py-1 pe-3 text-start font-medium" dir="auto">{names[c.candidate_id]}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {view.job.criteria.map((k) => (
              <tr key={k.id} className="align-top">
                <td className="py-2 pe-3">
                  <span dir="auto">{k.label}</span>
                  <span className="ms-1 text-xs text-muted">{k.weight}%{k.must_have ? ` · ${t('jobs.editor.mustHave')}` : ''}</span>
                </td>
                {view.candidates.map((c) => {
                  const s = c.result?.criteria[k.id]
                  if (!s) return <td key={c.candidate_id} className="py-2 pe-3 text-muted">{t('compare.none')}</td>
                  return (
                    <td key={c.candidate_id} className="space-y-1 py-2 pe-3">
                      {s.insufficient_evidence
                        ? <Badge tone="warn"><HelpCircle className="size-3" aria-hidden />{t('match.insufficient')}</Badge>
                        : <span className="tabular-nums" aria-label={t('match.outOf4', { n: s.score })}>{'●'.repeat(s.score)}<span className="text-border">{'●'.repeat(4 - s.score)}</span></span>}
                      <p className="text-xs" dir="auto">{s.rationale}</p>
                      {s.evidence.slice(0, 1).map((e, i) => <Quote key={i} e={e} />)}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function TieBreaker({ jobId, view, names, localOnly, queryKey }: {
  jobId: string; view: ComparisonView; names: Record<string, string>; localOnly: boolean; queryKey: unknown[]
}) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const start = useMutation({
    mutationFn: ({ a, b, regenerate }: { a: string; b: string; regenerate?: boolean }) => engine.startPairwise(jobId, a, b, regenerate),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  })
  const latest = (a: string, b: string) =>
    view.pairwise.find((p) => (p.a_id === a && p.b_id === b) || (p.a_id === b && p.b_id === a))
  return (
    <Card>
      <CardHeader title={t('compare.tieTitle')} description={t('compare.tieHint', { n: view.tie_margin })} />
      {view.close_pairs.length === 0 && <p className="text-sm text-muted">{t('compare.noClose', { n: view.tie_margin })}</p>}
      <div className="space-y-4">
        {view.close_pairs.map((cp) => {
          const p = latest(cp.a, cp.b)
          return (
            <div key={`${cp.a}-${cp.b}`} className="rounded-md border border-border p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm font-medium" dir="auto">{t('compare.close', { a: names[cp.a], b: names[cp.b], gap: cp.gap })}</p>
                <Button variant={p ? 'secondary' : 'primary'} disabled={localOnly || start.isPending || p?.status === 'running'}
                  onClick={() => start.mutate({ a: cp.a, b: cp.b, regenerate: !!p })}>
                  {p ? <RefreshCw className="size-4" aria-hidden /> : <Scale className="size-4" aria-hidden />}
                  {p ? t('compare.regenerate') : t('compare.runTie')}
                </Button>
              </div>
              {p && <PairResult p={p} names={names} view={view} />}
            </div>
          )
        })}
      </div>
      {start.isError && <div className="mt-3"><Alert>{describe(start.error)}</Alert></div>}
    </Card>
  )
}

function PairResult({ p, names, view }: { p: Pairwise; names: Record<string, string>; view: ComparisonView }) {
  const { t, errorText } = useI18n()
  if (p.status === 'running') return <p className="mt-3 text-sm text-muted">{t('compare.tieRunning')}</p>
  if (p.status === 'failed' || !p.result) return <div className="mt-3"><Alert>{errorText(p.error_code ?? 'pairwise_failed', p.error_code ?? '')}</Alert></div>
  const r = p.result
  const side = (s: string) => (s === 'A' ? names[p.a_id] : s === 'B' ? names[p.b_id] : '')
  const sep = view.job.criteria.find((c) => c.id === r.separator)
  return (
    <div className="mt-3 space-y-3" data-testid="pairwise-result">
      <div className="flex flex-wrap gap-2">
        {r.winner === 'A' || r.winner === 'B'
          ? <Badge tone="ok">{t('compare.winner', { name: side(r.winner) })}</Badge>
          : r.winner === 'tie' ? <Badge>{t('compare.tie')}</Badge> : <Badge tone="warn">{t('compare.unclear')}</Badge>}
        {sep && <Badge tone="accent">{t('compare.separator', { label: sep.label })}</Badge>}
      </div>
      <p className="text-sm" dir="auto">{namePair(r.summary, names[p.a_id], names[p.b_id])}</p>
      <table className="w-full text-sm">
        <tbody className="divide-y divide-border">
          {r.criteria.map((c) => (
            <tr key={c.criterion_id} className="align-top">
              <td className="py-1.5 pe-3"><span dir="auto">{c.label}</span> <span className="text-xs text-muted">{c.weight}%</span></td>
              <td className="py-1.5 pe-3 whitespace-nowrap">
                {c.better === 'A' || c.better === 'B'
                  ? <span className="text-sm">{t('compare.better')}: <span dir="auto">{side(c.better)}</span></span>
                  : c.better === 'equal' ? <span className="text-muted">{t('compare.equal')}</span>
                    : <span className="text-warn">{t('compare.disagree')}</span>}
              </td>
              <td className="space-y-1 py-1.5">
                <p className="text-xs" dir="auto">{namePair(c.rationale, names[p.a_id], names[p.b_id])}</p>
                {[...c.evidence_a.slice(0, 1), ...c.evidence_b.slice(0, 1)].map((e, i) => <Quote key={i} e={e} />)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-muted">
        <span>{fmtDateTime(p.created_at)} · prompt v1 · {t('match.confidence', { n: pct(r.confidence) })}</span>
        <ReportError targetType="pairwise" targetId={p.id} />
      </div>
    </div>
  )
}

function MemoCard({ jobId, ids, view, names, localOnly }: {
  jobId: string; ids: string[]; view: ComparisonView; names: Record<string, string>; localOnly: boolean
}) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [pick, setPick] = useState('')
  const [memoId, setMemoId] = useState<string | null>(null)
  const list = useQuery({ queryKey: ['memos', jobId], queryFn: () => engine.memos(jobId) })
  const sameSet = (a: string[]) => a.length === ids.length && a.every((x) => ids.includes(x))
  const shownId = memoId ?? list.data?.items.find((m) => sameSet(m.candidate_ids))?.id ?? null
  const memo = useQuery({ queryKey: ['memo', shownId], queryFn: () => engine.memo(shownId!), enabled: !!shownId })
  const create = useMutation({
    mutationFn: (regenerate: boolean) => engine.createMemo(jobId, ids, pick || null, regenerate),
    onSuccess: (m) => {
      setMemoId(m.id)
      qc.setQueryData(['memo', m.id], m)
      qc.invalidateQueries({ queryKey: ['memos', jobId] })
    },
  })
  const allDone = view.candidates.every((c) => c.status === 'done')
  return (
    <Card>
      <CardHeader title={t('compare.memoTitle')} description={t('compare.memoHint')} />
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1.5 text-sm font-medium">
          {t('compare.teamPick')}
          <select className={`block ${select}`} value={pick} onChange={(e) => setPick(e.target.value)}>
            <option value="">{t('compare.noPick')}</option>
            {view.candidates.map((c) => <option key={c.candidate_id} value={c.candidate_id}>{names[c.candidate_id]}</option>)}
          </select>
        </label>
        <Button onClick={() => create.mutate(!!memo.data)} disabled={localOnly || !allDone || create.isPending}>
          {memo.data ? <RefreshCw className="size-4" aria-hidden /> : <GitCompareArrows className="size-4" aria-hidden />}
          {memo.data ? t('compare.regenerate') : t('compare.generate')}
        </Button>
      </div>
      {!allDone && <p className="mt-2 text-xs text-muted">{t('errors.evaluate_first')}</p>}
      {create.isError && <div className="mt-3"><Alert>{describe(create.error)}</Alert></div>}
      {memo.data && <MemoView memo={memo.data} />}
    </Card>
  )
}

function MemoView({ memo }: { memo: DecisionMemo }) {
  const { t } = useI18n()
  const engine = useEngine()
  const download = useMutation({
    mutationFn: async (kind: 'pdf' | 'docx') =>
      saveBlob(await engine.file(`/memos/${memo.id}/memo.${kind}`), `decision-memo.${kind}`),
  })
  const swap = (s: string) => s.replace(/#([1-5])(?!\d)/g, (m) => memo.display[m] ?? m)
  const list = (title: string, items: string[]) => items.length > 0 && (
    <div>
      <h4 className="text-sm font-medium">{title}</h4>
      <ul className="mt-1 list-disc space-y-0.5 ps-5 text-sm">{items.map((x, i) => <li key={i} dir="auto">{swap(x)}</li>)}</ul>
    </div>
  )
  return (
    <article className="mt-5 space-y-4 border-t border-border pt-4" data-testid="memo">
      <div className="flex flex-wrap items-center gap-2">
        {memo.recommended
          ? <Badge tone="ok">{t('compare.recommended', { name: memo.display[memo.recommended] ?? memo.recommended })}</Badge>
          : <Badge tone="warn">{t('compare.noRecommendation')}</Badge>}
        {memo.pick && <Badge>{t('compare.pickNote', { name: memo.display[memo.pick] ?? memo.pick })}</Badge>}
      </div>
      <p className="text-sm font-medium" dir="auto">{swap(memo.headline)}</p>
      {list(t('compare.reasoning'), memo.reasoning)}
      {list(t('compare.memoRisks'), memo.risks)}
      {list(t('compare.nextSteps'), memo.next_steps)}
      {memo.evidence.length > 0 && (
        <div>
          <h4 className="text-sm font-medium">{t('compare.evidence')}</h4>
          <ul className="mt-1 space-y-1 text-xs text-muted">
            {memo.evidence.map((e, i) => (
              <li key={i} dir="auto">
                <span className="text-text">{memo.display[e.label] ?? e.label}</span> — {e.criterion} ({e.score}/4): “{e.quote}”
                {e.page ? ` [${t('compare.page', { n: e.page })}]` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
        <span className="text-xs text-muted">
          {t('compare.meta', { model: memo.model, version: memo.prompt_version, at: fmtDateTime(memo.at), confidence: pct(memo.confidence) })}
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" onClick={() => download.mutate('pdf')}><FileDown className="size-4" aria-hidden />{t('compare.pdf')}</Button>
          <Button variant="secondary" onClick={() => download.mutate('docx')}><FileDown className="size-4" aria-hidden />{t('compare.docx')}</Button>
        </div>
      </div>
      <ReportError targetType="memo" targetId={memo.id} />
      <p className="text-xs text-muted">{t('match.humanDecides')}</p>
    </article>
  )
}
