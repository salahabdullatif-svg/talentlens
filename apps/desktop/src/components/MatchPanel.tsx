import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ChevronDown, FileSpreadsheet, Gem, GitCompareArrows, HelpCircle, KanbanSquare, Play, Square, XCircle } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ReportError } from './ReportError'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, Toggle } from './ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct, shortId } from '../lib/format'
import { MAX_COMPARE, scoreTone, TIER_TONE, TIERS } from '../lib/jobs'
import type { TaxIndex } from '../lib/search'
import type { JobProfile, MatchItem, MatchRun } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { saveBlob } from '../lib/download'

export function MatchPanel({ jobId, profile, ix }: { jobId: string; profile: JobProfile; ix: TaxIndex }) {
  const { t, errorText } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [deep, setDeep] = useState(true)
  const [topN, setTopN] = useState(100)
  const settings = useQuery({ queryKey: ['settings'], queryFn: engine.getSettings })
  const runs = useQuery({ queryKey: ['match-runs', jobId], queryFn: () => engine.matchRuns(jobId) })
  const [runId, setRunId] = useState<string | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const navigate = useNavigate()
  const toPipeline = useMutation({
    mutationFn: () => engine.addToPipeline(jobId, picked, 'match'),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['pipeline', jobId] }),
  })
  const toggle = (id: string) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length < MAX_COMPARE ? [...p, id] : p))
  const exportShortlist = useMutation({
    mutationFn: async () => saveBlob(await engine.file(`/match-runs/${current}/shortlist.xlsx`), 'shortlist.xlsx'),
  })
  const current = runId ?? runs.data?.items[0]?.id ?? null
  const results = useQuery({
    queryKey: ['match-results', current],
    queryFn: () => engine.matchResults(current!),
    enabled: !!current,
    refetchInterval: (q) => (q.state.data?.run.status === 'running' ? 1500 : false),
  })
  const start = useMutation({
    mutationFn: () => engine.startMatch(jobId, { deep: deep && !settings.data?.local_only, top_n: topN }),
    onSuccess: (r) => {
      setRunId(r.id)
      qc.invalidateQueries({ queryKey: ['match-runs', jobId] })
      qc.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
  const cancel = useMutation({
    mutationFn: () => engine.cancelMatch(current!),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['match-results', current] }),
  })
  const run = results.data?.run
  const items = results.data?.items ?? []
  const localOnly = !!settings.data?.local_only

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title={t('match.title')} description={t('match.hint')} />
        <div className="flex flex-wrap items-end gap-6">
          <div className="w-72">
            <Toggle
              label={t('match.deep')}
              hint={localOnly ? t('match.deepLocalOnly') : t('match.deepHint')}
              checked={deep && !localOnly}
              onChange={setDeep}
            />
          </div>
          <label className="space-y-1.5 text-sm font-medium">
            {t('match.topN')}
            <select
              className="block rounded-md border border-border bg-surface px-3 py-2 text-sm"
              value={topN}
              onChange={(e) => setTopN(Number(e.target.value))}
            >
              {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <Button onClick={() => start.mutate()} disabled={start.isPending || run?.status === 'running'}>
            <Play className="size-4" aria-hidden />
            {t('match.start')}
          </Button>
          {run?.status === 'running' && (
            <Button variant="secondary" onClick={() => cancel.mutate()}>
              <Square className="size-4" aria-hidden />
              {t('match.cancel')}
            </Button>
          )}
        </div>
        {start.isError && <div className="mt-3"><Alert>{describe(start.error)}</Alert></div>}
        {runs.data && runs.data.items.length > 1 && (
          <label className="mt-4 flex items-center gap-2 text-sm text-muted">
            {t('match.history')}
            <select
              className="rounded-md border border-border bg-surface px-2 py-1 text-sm"
              value={current ?? ''}
              onChange={(e) => setRunId(e.target.value)}
            >
              {runs.data.items.map((r) => (
                <option key={r.id} value={r.id}>
                  {fmtDateTime(r.started_at)} · {t('jobs.version', { n: r.job_version ?? '?' })} · {t(`match.status.${r.status}`)}
                </option>
              ))}
            </select>
          </label>
        )}
      </Card>

      {run && <RunSummary run={run} />}
      {run?.error_code && run.status !== 'running' && (
        <Alert tone={run.status === 'failed' ? 'danger' : 'warn'}>
          {run.error_code.startsWith('deep_skipped:')
            ? t('match.deepSkipped', { reason: errorText(run.error_code.slice(13), run.error_code.slice(13)) })
            : errorText(run.error_code, run.error_message ?? run.error_code)}
        </Alert>
      )}

      {run && items.length > 0 && (
        <section aria-label={t('match.results')} className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-muted">{t('match.humanDecides')}</p>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" onClick={() => exportShortlist.mutate()} disabled={exportShortlist.isPending}>
                <FileSpreadsheet className="size-4" aria-hidden />
                {t('compare.exportShortlist')}
              </Button>
              <Button variant="secondary" disabled={picked.length < 1 || toPipeline.isPending} onClick={() => toPipeline.mutate()}>
                <KanbanSquare className="size-4" aria-hidden />
                {t('pipeline.addSelected', { n: picked.length })}
              </Button>
              <Button
                disabled={picked.length < 2}
                onClick={() => navigate(`/compare?job=${jobId}&ids=${picked.join(',')}`)}
              >
                <GitCompareArrows className="size-4" aria-hidden />
                {t('compare.openWith', { n: picked.length, max: MAX_COMPARE })}
              </Button>
            </div>
          </div>
          {exportShortlist.isError && <Alert>{describe(exportShortlist.error)}</Alert>}
          {toPipeline.isError && <Alert>{describe(toPipeline.error)}</Alert>}
          {toPipeline.data && (
            <Alert tone="ok">
              {t('pipeline.addedN', { n: toPipeline.data.added })}
              {toPipeline.data.already.length > 0 && ` · ${t('pipeline.already', { n: toPipeline.data.already.length })}`}{' '}
              <Link to={`/pipeline?job=${jobId}`} className="font-medium underline">
                {t('pipeline.open')}
              </Link>
            </Alert>
          )}
          {items.map((it) => (
            <ResultRow
              key={it.candidate_id}
              item={it}
              profile={profile}
              deep={run.deep}
              ix={ix}
              runId={run.id}
              picked={picked.includes(it.candidate_id)}
              canPick={picked.length < MAX_COMPARE}
              onPick={() => toggle(it.candidate_id)}
            />
          ))}
        </section>
      )}
      {run && items.length === 0 && run.status !== 'running' && (
        <Card className="text-sm text-muted">{t('match.noneEligible')}</Card>
      )}
    </div>
  )
}

function RunSummary({ run }: { run: MatchRun }) {
  const { t } = useI18n()
  const done = run.progress.done + run.progress.failed
  const total = run.retrieved
  return (
    <Card>
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label={t('match.pool')} value={run.pool_size} />
        <Stat label={t('match.passed')} value={run.passed_knockout} />
        <Stat label={t('match.retrieved')} value={run.retrieved} />
        <Stat label={t('match.evaluated')} value={run.deep ? `${run.progress.done}/${total}` : '—'} />
      </div>
      {run.deep && run.status === 'running' && (
        <div className="mt-4" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done} aria-label={t('match.progress')}>
          <div className="h-2 rounded-full bg-surface-2">
            <div className="h-2 rounded-full bg-accent transition-all" style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
          </div>
          <p className="mt-1 text-xs text-muted">{t('match.running', { done, total })}</p>
        </div>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={run.status === 'done' ? 'ok' : run.status === 'running' ? 'accent' : 'warn'}>{t(`match.status.${run.status}`)}</Badge>
        {TIERS.map((tier) => (run.tiers[tier] ? (
          <Badge key={tier} tone={TIER_TONE[tier]}>{t(`match.tier.${tier}`)}: {run.tiers[tier]}</Badge>
        ) : null))}
        {run.hidden_gems > 0 && (
          <Badge tone="accent"><Gem className="size-3" aria-hidden />{t('match.gems', { n: run.hidden_gems })}</Badge>
        )}
        {run.progress.failed > 0 && <Badge tone="danger">{t('match.failedCount', { n: run.progress.failed })}</Badge>}
        {run.cost_usd > 0 && <span className="text-xs text-muted">${run.cost_usd.toFixed(2)}</span>}
      </div>
    </Card>
  )
}

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <div>
      <p className="text-xs text-muted">{label}</p>
      <p className="text-xl font-semibold tabular-nums">{value}</p>
    </div>
  )
}

interface RowProps {
  item: MatchItem
  profile: JobProfile
  deep: boolean
  ix: TaxIndex
  runId: string
  picked: boolean
  canPick: boolean
  onPick: () => void
}

function ResultRow({ item, profile, deep, ix, runId, picked, canPick, onPick }: RowProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const r = item.result
  const name = item.name ?? t('candidates.hidden', { id: shortId(item.candidate_id) })
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <input
            type="checkbox"
            className="mt-1 size-4 accent-[var(--accent)]"
            checked={picked}
            disabled={!picked && !canPick}
            onChange={onPick}
            aria-label={t('compare.pick', { name })}
          />
          <div className="min-w-0">
          <Link to={`/candidates/${item.candidate_id}`} className="font-medium text-accent hover:underline" dir="auto">
            {name}
          </Link>
          <p className="text-xs text-muted" dir="auto">
            {[item.headline, item.role ? ix.role(item.role) : null].filter(Boolean).join(' · ')}
            {item.experience_months != null && ` · ${t('match.years', { n: Math.round(item.experience_months / 12) })}`}
          </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {item.hidden_gem && <Badge tone="accent"><Gem className="size-3" aria-hidden />{t('match.hiddenGem')}</Badge>}
          {item.tier && <Badge tone={TIER_TONE[item.tier]}>{t(`match.tier.${item.tier}`)}</Badge>}
          {item.score != null ? (
            <Badge tone={scoreTone(item.score)}>
              <span data-testid="match-score">{t('match.score', { n: Math.round(item.score) })}</span>
            </Badge>
          ) : (
            <Badge>{t('match.prescore', { n: Math.round(item.prescore) })}</Badge>
          )}
          {deep && item.status !== 'done' && <Badge tone={item.status === 'failed' ? 'danger' : 'neutral'}>{t(`match.itemStatus.${item.status}`)}</Badge>}
          {r && (
            <Button variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
              {t('match.why')}
              <ChevronDown className={`size-4 transition ${open ? 'rotate-180' : ''}`} aria-hidden />
            </Button>
          )}
        </div>
      </div>
      {r && open && (
        <div className="mt-4 space-y-4 border-t border-border pt-4">
          <p className="text-sm" dir="auto">{r.recommendation}</p>
          <p className="text-xs text-muted">
            {t('match.confidence', { n: pct(r.confidence) })} · {t('match.evidenceFound', { found: r.evidence_found, total: r.evidence_total })}
          </p>
          {r.verify.length > 0 && (
            <Alert tone="warn">
              {t('match.verify')}: {r.verify.map((id) => profile.criteria.find((c) => c.id === id)?.label ?? id).join('، ')}
            </Alert>
          )}
          <table className="w-full text-sm">
            <thead>
              <tr className="text-start text-xs text-muted">
                <th className="py-1 text-start font-medium">{t('match.criterion')}</th>
                <th className="w-24 py-1 text-start font-medium">{t('match.criterionScore')}</th>
                <th className="py-1 text-start font-medium">{t('match.evidence')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {profile.criteria.map((c) => {
                const s = r.criteria[c.id]
                if (!s) return null
                return (
                  <tr key={c.id} className="align-top">
                    <td className="py-2 pe-3">
                      <span dir="auto">{c.label}</span>
                      <span className="ms-1 text-xs text-muted">{c.weight}%{c.must_have ? ` · ${t('jobs.editor.mustHave')}` : ''}</span>
                    </td>
                    <td className="py-2 pe-3">
                      {s.insufficient_evidence ? (
                        <Badge tone="warn"><HelpCircle className="size-3" aria-hidden />{t('match.insufficient')}</Badge>
                      ) : (
                        <span className="tabular-nums" aria-label={t('match.outOf4', { n: s.score })}>
                          {'●'.repeat(s.score)}<span className="text-border">{'●'.repeat(4 - s.score)}</span>
                        </span>
                      )}
                    </td>
                    <td className="space-y-1 py-2">
                      <p className="text-xs" dir="auto">{s.rationale}</p>
                      {s.evidence.map((e, k) => (
                        <p key={k} className="flex items-start gap-1 text-xs text-muted" dir="auto">
                          {e.verified
                            ? <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-ok" aria-label={t('match.verified')} />
                            : <XCircle className="mt-0.5 size-3 shrink-0 text-danger" aria-label={t('match.notFound')} />}
                          “{e.quote}”
                        </p>
                      ))}
                      {s.unsupported && <p className="text-xs text-danger">{t('match.unsupported')}</p>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {r.transferable_skills.length > 0 && (
            <div>
              <h4 className="text-sm font-medium">{t('match.transferable')}</h4>
              <ul className="mt-1 list-disc ps-5 text-sm">
                {r.transferable_skills.map((x, k) => (
                  <li key={k} dir="auto">{x.skill} <span className="text-xs text-muted">— “{x.evidence.quote}”</span></li>
                ))}
              </ul>
            </div>
          )}
          {r.gaps.length > 0 && (
            <p className="text-sm">
              <span className="font-medium">{t('match.gaps')}: </span>
              {r.gaps.map((id) => profile.criteria.find((c) => c.id === id)?.label ?? id).join('، ')}
            </p>
          )}
          <ReportError targetType="match" targetId={`${runId}:${item.candidate_id}`} />
        </div>
      )}
    </Card>
  )
}
