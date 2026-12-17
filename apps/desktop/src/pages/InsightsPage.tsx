import { useMutation, useQuery } from '@tanstack/react-query'
import { FileSpreadsheet } from 'lucide-react'
import { useMemo, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { BarList, Dumbbell, HeatCellView, HeatLegend } from '../components/charts'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { saveBlob } from '../lib/download'
import { useEngine } from '../lib/engine-context'
import { pct } from '../lib/format'
import type { HeatCell, Heatmap, StrategyOption } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

/** Gap analysis and talent-pool intelligence (Section 3.8): counted locally, no AI. */
export function InsightsPage() {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const exportXlsx = useMutation({
    mutationFn: async () => saveBlob(await engine.file('/insights/report.xlsx'), 'talent-insights.xlsx'),
  })
  return (
    <div className="space-y-6 p-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <PageHeader title={t('nav.insights')} subtitle={t('insights.pageSubtitle')} />
        <Button variant="secondary" onClick={() => exportXlsx.mutate()} disabled={exportXlsx.isPending}>
          <FileSpreadsheet className="size-4" aria-hidden />{t('insights.export')}
        </Button>
      </div>
      {exportXlsx.isError && <Alert>{describe(exportXlsx.error)}</Alert>}
      <HeatmapCard />
      <PoolCard />
      <TrendCard />
    </div>
  )
}

function cellTitle(t: (k: string, v?: Record<string, string | number>) => string, c: HeatCell) {
  if (c.source === 'index') return t('insights.cellIndex', { label: c.label, meet: c.meet ?? 0, of: c.of ?? 0 })
  if (c.source === 'ai') return t('insights.cellAi', { label: c.label, meet: c.meet ?? 0, of: c.of ?? 0 })
  return t('insights.cellNone', { label: c.label })
}

function HeatmapCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const data = useQuery({ queryKey: ['insights', 'heatmap'], queryFn: engine.heatmapOverview })
  const items = data.data?.items ?? []
  return (
    <Card>
      <CardHeader title={t('insights.heatTitle')} description={t('insights.heatHint')} />
      <HeatLegend labels={{
        well_covered: t('insights.level.well_covered'), scarce: t('insights.level.scarce'),
        absent: t('insights.level.absent'), unknown: t('insights.level.unknown'),
      }} />
      {data.isError && <div className="mt-3"><Alert>{describe(data.error)}</Alert></div>}
      {data.data && items.length === 0 && <p className="mt-4 text-sm text-muted">{t('insights.heatEmpty')}</p>}
      <div className="mt-4 space-y-5">
        {items.map((h) => <JobHeat key={h.job_id} h={h} />)}
      </div>
    </Card>
  )
}

function JobHeat({ h }: { h: Heatmap }) {
  const { t } = useI18n()
  return (
    <section aria-label={h.title} data-testid="job-heat">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Link to={`/jobs/${h.job_id}`} className="font-medium text-accent hover:underline" dir="auto">{h.title}</Link>
      </div>
      <ul className="flex flex-wrap gap-2">
        {h.cells.map((c) => (
          <li key={c.criterion_id} className="w-36 space-y-1">
            <HeatCellView
              level={c.level}
              title={cellTitle(t, c)}
              text={c.meet == null ? '—' : `${c.meet}${c.source === 'ai' ? ` / ${c.of} ${t('insights.aiMark')}` : ''}`}
            />
            <p className="truncate text-xs text-muted" dir="auto" title={c.label}>
              {c.must_have ? '● ' : ''}{c.label}
            </p>
          </li>
        ))}
      </ul>
      <Strategy jobId={h.job_id} />
    </section>
  )
}

function Strategy({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const rec = useQuery({ queryKey: ['insights', 'rec', jobId], queryFn: () => engine.recommendations(jobId) })
  if (!rec.data) return null
  const text = (o: StrategyOption) => {
    if (o.kind === 'hire_externally')
      return o.meet_all > 0 ? t('insights.hire', { n: o.meet_all }) : t('insights.hireNone')
    if (o.kind === 'train')
      return t('insights.train', {
        name: o.candidate.name ?? t('candidates.hidden', { id: o.candidate.candidate_id.slice(-6) }),
        score: Math.round(o.candidate.score),
        gaps: o.candidate.gaps.map((g) => g.label).join('، '),
      })
    if (o.years_from != null)
      return t('insights.redefineYears', { label: o.label, from: o.years_from, to: o.years_to ?? 0, a: o.from, b: o.to })
    return t('insights.redefine', { label: o.label, from: o.from, to: o.to })
  }
  return (
    <div className="mt-3 rounded-md bg-surface-2 p-3">
      <p className="text-xs font-medium">{t('insights.strategyTitle')}</p>
      <ul className="mt-1 space-y-1 text-sm">
        {rec.data.options.map((o, i) => (
          <li key={i} dir="auto" className="flex items-start gap-2">
            <Badge tone={i === 0 ? 'accent' : 'neutral'}>{i + 1}</Badge>
            {o.kind === 'train'
              ? <span>{text(o)} <Link to={`/candidates/${o.candidate.candidate_id}`} className="text-accent hover:underline">↗</Link></span>
              : <span>{text(o)}</span>}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-xs text-muted">{t('insights.strategyHint')}</p>
    </div>
  )
}

function PoolCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const data = useQuery({ queryKey: ['insights', 'pool'], queryFn: () => engine.poolAnalytics() })
  const a = data.data
  if (data.isError) return <Alert>{describe(data.error)}</Alert>
  if (!a) return null
  const section = (title: string, body: ReactNode, hint?: string) => (
    <div>
      <h3 className="mb-2 text-sm font-medium">{title}</h3>
      {hint && <p className="mb-2 text-xs text-muted">{hint}</p>}
      {body}
    </div>
  )
  return (
    <Card>
      <CardHeader title={t('insights.poolTitle')} description={t('insights.total', { n: a.total })} />
      <div className="grid gap-8 lg:grid-cols-2">
        {section(t('insights.skills'), (
          <BarList total={a.total} rows={a.skills.slice(0, 15).map((s) => ({ key: s.id ?? '', label: s.label ?? s.id, value: s.count }))} />
        ))}
        <div className="space-y-8">
          {section(t('insights.experience'), (
            <BarList total={a.total} rows={a.experience.map((b) => ({
              key: String(b.from), label: b.to == null ? `${b.from}+` : `${b.from}–${b.to}`, value: b.count,
            }))} />
          ))}
          {section(t('insights.seniority'), (
            <BarList total={a.total} rows={[...a.seniority].reverse().map((s) => ({
              key: s.id, label: t(`seniority.${s.level}`), value: s.count,
            }))} />
          ))}
        </div>
        {section(t('insights.education'), (
          <BarList total={a.total} rows={a.education.map((e) => ({ key: e.id, label: t(`insights.edu.${e.id}`), value: e.count }))} />
        ))}
        {section(t('insights.languages'), (
          <BarList total={a.total} rows={a.languages.map((l) => ({ key: l.id ?? '', label: l.label ?? l.id, value: l.count }))} />
        ))}
        {section(t('insights.geography'), (
          <BarList total={a.total} rows={a.geography.map((g) => ({
            key: g.id ?? 'none', label: g.label ?? t('insights.unknownPlace'), value: g.count,
          }))} />
        ))}
        {section(t('insights.sources'), (
          <ul className="space-y-2 text-sm">
            {a.sources.map((s) => (
              <li key={s.channel} className="flex flex-wrap items-center justify-between gap-2">
                <span>{t(`insights.channel.${s.channel}`)} <span className="text-xs text-muted">({s.count})</span></span>
                <span className="text-xs text-muted">
                  {t('insights.sourceRow', { good: s.good_matches, evaluated: s.evaluated })}
                  {s.good_rate != null && <Badge className="ms-2" tone="accent">{pct(s.good_rate)}</Badge>}
                </span>
              </li>
            ))}
          </ul>
        ), t('insights.sourcesHint'))}
      </div>
    </Card>
  )
}

function TrendCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const data = useQuery({ queryKey: ['insights', 'trend'], queryFn: () => engine.skillsTrend() })
  const tr = data.data
  const rows = useMemo(() => (tr?.radar ?? []).map((r) => ({
    key: r.id, label: r.label, before: r.earlier_share, after: r.recent_share,
    extra: r.jobs > 0 ? <Badge tone="accent">{t('insights.jobsAsk', { n: r.jobs })}</Badge> : undefined,
  })), [tr, t])
  if (!tr) return null
  const empty = tr.recent === 0 || tr.earlier === 0
  return (
    <Card>
      <CardHeader title={t('insights.trendTitle')} description={t('insights.trendHint', { days: tr.days })} />
      {empty ? <p className="text-sm text-muted">{t('insights.trendEmpty')}</p> : (
        <div className="space-y-5">
          <Dumbbell rows={rows} labels={{
            before: t('insights.before', { n: tr.earlier }), after: t('insights.after', { days: tr.days, n: tr.recent }),
          }} />
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <h3 className="text-sm font-medium">{t('insights.emerging')}</h3>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {tr.emerging.map((e) => <li key={e.id}><Badge tone="ok">{e.label} +{pct(e.change)}</Badge></li>)}
              </ul>
            </div>
            <div>
              <h3 className="text-sm font-medium">{t('insights.unmet')}</h3>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {tr.unmet_demand.map((e) => <li key={e.id}><Badge tone="warn">{e.label}</Badge></li>)}
              </ul>
            </div>
          </div>
        </div>
      )}
    </Card>
  )
}
