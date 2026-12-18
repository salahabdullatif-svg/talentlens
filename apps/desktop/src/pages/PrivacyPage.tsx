import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Download, Eraser, ShieldAlert, Camera } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert, SelectField, TextField } from '../components/ui/field'
import { useI18n } from '../i18n'
import { saveBlob } from '../lib/download'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct, shortId } from '../lib/format'
import type { FairnessReport } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

/** Responsible-AI centre (Section 4): retention, fairness monitor and the audit log. */
export function PrivacyPage() {
  const { t } = useI18n()
  return (
    <div className="space-y-6 p-8">
      <PageHeader title={t('nav.privacy')} subtitle={t('privacy.pageSubtitle')} />
      <RetentionCard />
      <FairnessCard />
      <AuditCard />
    </div>
  )
}

function RetentionCard() {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const plan = useQuery({ queryKey: ['retention'], queryFn: () => engine.retention() })
  const apply = useMutation({
    mutationFn: () => engine.applyRetention(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['retention'] })
      qc.invalidateQueries({ queryKey: ['candidates'] })
      qc.invalidateQueries({ queryKey: ['audit'] })
    },
  })
  const p = plan.data
  return (
    <Card>
      <CardHeader
        title={t('privacy.retentionTitle')}
        description={
          p
            ? t('privacy.retentionHint', {
                months: p.months,
                action: t(`privacy.action_${p.action}`),
                cutoff: p.cutoff,
              })
            : undefined
        }
        action={
          <Button
            variant="danger"
            disabled={!p || p.items.length === 0 || apply.isPending}
            onClick={() => window.confirm(t('privacy.applyConfirm', { n: p?.items.length ?? 0 })) && apply.mutate()}
          >
            <Eraser className="size-4" aria-hidden />
            {t('privacy.applyNow')}
          </Button>
        }
      />
      {plan.isError && <Alert>{describe(plan.error)}</Alert>}
      {apply.isError && <Alert>{describe(apply.error)}</Alert>}
      {apply.data && <Alert tone="ok">{t('privacy.applied', { n: apply.data.processed ?? 0 })}</Alert>}
      {p && (
        <>
          <dl className="mb-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-5" data-testid="retention-counts">
            {(['total', 'consent_given', 'consent_withdrawn', 'on_hold', 'anonymized'] as const).map((k) => (
              <div key={k} className="rounded-md border border-border p-3">
                <dt className="text-xs text-muted">{t(`privacy.count_${k}`)}</dt>
                <dd className="text-lg font-semibold tabular-nums">{fmtNumber(p.counts[k])}</dd>
              </div>
            ))}
          </dl>
          <p className="mb-2 text-sm">
            {t('privacy.dueSummary', { n: p.items.length, process: p.kept.in_process, hold: p.kept.hold })}
          </p>
          {p.items.length > 0 && (
            <ul className="max-h-56 space-y-1 overflow-auto text-sm" data-testid="retention-due">
              {p.items.map((i) => (
                <li key={i.candidate_id} className="flex flex-wrap items-center gap-2">
                  <Badge tone={i.reason === 'consent_withdrawn' ? 'danger' : 'warn'}>{t(`privacy.reason_${i.reason}`)}</Badge>
                  <Link className="text-accent hover:underline" to={`/candidates/${i.candidate_id}`} dir="auto">
                    {i.headline ?? shortId(i.candidate_id)}
                  </Link>
                  <span className="text-xs text-muted" dir="ltr">{i.last_activity.slice(0, 10)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted">
            {p.auto ? t('privacy.autoOn') : t('privacy.autoOff')}
            {p.last_run && ` · ${t('privacy.lastRun', { at: fmtDateTime(p.last_run.at), n: p.last_run.processed })}`}
          </p>
        </>
      )}
    </Card>
  )
}

function FairnessCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const [outcome, setOutcome] = useState<'advanced' | 'ai_tier'>('advanced')
  const [jobId, setJobId] = useState<string | null>(null)
  const overview = useQuery({ queryKey: ['fairness', outcome], queryFn: () => engine.fairness(outcome) })
  const items = overview.data?.items ?? []
  const current = jobId ?? items[0]?.job_id ?? null
  return (
    <Card>
      <CardHeader
        title={t('fairness.title')}
        description={t('fairness.hint', { threshold: pct(overview.data?.threshold ?? 0.8), min: overview.data?.min_group ?? 5 })}
        action={
          <SelectField
            label={t('fairness.outcome')}
            value={outcome}
            onChange={(e) => setOutcome(e.target.value as 'advanced' | 'ai_tier')}
            options={[
              { value: 'advanced', label: t('fairness.outcome_advanced') },
              { value: 'ai_tier', label: t('fairness.outcome_ai_tier') },
            ]}
          />
        }
      />
      {overview.isError && <Alert>{describe(overview.error)}</Alert>}
      {overview.data && items.length === 0 && <p className="text-sm text-muted">{t('fairness.none')}</p>}
      {items.length > 0 && (
        <div className="grid gap-5 lg:grid-cols-3">
          <ul className="space-y-1.5" data-testid="fairness-jobs">
            {items.map((j) => (
              <li key={j.job_id}>
                <button
                  onClick={() => setJobId(j.job_id)}
                  aria-pressed={current === j.job_id}
                  className={
                    'flex w-full items-center justify-between gap-2 rounded-md border px-3 py-2 text-start text-sm ' +
                    (current === j.job_id ? 'border-accent bg-surface-2' : 'border-border hover:bg-surface-2')
                  }
                >
                  <span dir="auto">{j.title}</span>
                  <StatusBadge status={j.status} />
                </button>
              </li>
            ))}
          </ul>
          <div className="lg:col-span-2">{current && <JobFairness jobId={current} outcome={outcome} />}</div>
        </div>
      )}
    </Card>
  )
}

function StatusBadge({ status }: { status: FairnessReport['status'] }) {
  const { t } = useI18n()
  return (
    <Badge tone={status === 'warning' ? 'danger' : status === 'ok' ? 'ok' : 'neutral'}>
      {status === 'warning' && <ShieldAlert className="me-1 inline size-3" aria-hidden />}
      {t(`fairness.status_${status}`)}
    </Badge>
  )
}

function JobFairness({ jobId, outcome }: { jobId: string; outcome: 'advanced' | 'ai_tier' }) {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const q = useQuery({ queryKey: ['fairness-job', jobId, outcome], queryFn: () => engine.jobFairness(jobId, outcome) })
  const snap = useMutation({
    mutationFn: () => engine.fairnessSnapshot(jobId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['fairness-job', jobId] }),
  })
  if (q.isError) return <Alert>{describe(q.error)}</Alert>
  if (!q.data) return <p className="text-sm text-muted">{t('common.loading')}</p>
  const first = q.data.items[0]
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted">
          {t('fairness.population', { n: first?.population ?? 0, declared: first?.declared ?? 0 })}
        </p>
        <Button variant="secondary" onClick={() => snap.mutate()} disabled={snap.isPending}>
          <Camera className="size-4" aria-hidden />
          {t('fairness.snapshot')}
        </Button>
      </div>
      {q.data.items.map((r) => (
        <div key={r.attribute} data-testid={`fairness-${r.attribute}`}>
          <div className="mb-1 flex items-center gap-2">
            <h3 className="text-sm font-medium">{t(`fairness.attr_${r.attribute}`)}</h3>
            <StatusBadge status={r.status} />
          </div>
          <table className="w-full text-sm">
            <thead className="text-xs text-muted">
              <tr>
                <th className="py-1 text-start font-normal">{t('fairness.group')}</th>
                <th className="py-1 text-end font-normal">{t('fairness.n')}</th>
                <th className="py-1 text-end font-normal">{t('fairness.selected')}</th>
                <th className="py-1 text-end font-normal">{t('fairness.rate')}</th>
                <th className="py-1 text-end font-normal">{t('fairness.ratio')}</th>
              </tr>
            </thead>
            <tbody>
              {r.groups.map((g) => (
                <tr key={g.group} className="border-t border-border">
                  <td className="py-1">{t(`fairness.group_${g.group}`)}</td>
                  <td className="py-1 text-end tabular-nums">{fmtNumber(g.n)}</td>
                  <td className="py-1 text-end tabular-nums">{fmtNumber(g.selected)}</td>
                  <td className="py-1 text-end tabular-nums">{g.rate === null ? '—' : pct(g.rate)}</td>
                  <td className="py-1 text-end tabular-nums">
                    {g.impact_ratio === null ? (
                      <span className="text-xs text-muted">{g.comparable ? '—' : t('fairness.tooFew')}</span>
                    ) : g.below_four_fifths ? (
                      <span className="font-medium text-danger">
                        {g.impact_ratio.toFixed(2)} · {t('fairness.below')}
                      </span>
                    ) : (
                      g.impact_ratio.toFixed(2)
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      <p className="text-xs text-muted">{t('fairness.disclaimer')}</p>
      {q.data.snapshots.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-medium">{t('fairness.history')}</h3>
          <ul className="space-y-0.5 text-xs text-muted">
            {q.data.snapshots.map((s) => (
              <li key={s.id}>
                <span dir="ltr">{fmtDateTime(s.created_at)}</span> ·{' '}
                {s.flags.length ? s.flags.map((f) => t(`fairness.attr_${f}`)).join('، ') : t('fairness.noFlags')}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

const PAGE = 50

function AuditCard() {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const [action, setAction] = useState('')
  const [entity, setEntity] = useState('')
  const [offset, setOffset] = useState(0)
  const log = useQuery({
    queryKey: ['audit', action, entity, offset],
    queryFn: () => engine.auditLog({ action, entity_id: entity.trim(), limit: PAGE, offset }),
  })
  const verify = useMutation({ mutationFn: () => engine.verifyAudit() })
  const exportCsv = useMutation({
    mutationFn: async () => {
      const q = action ? `?action=${encodeURIComponent(action)}` : ''
      saveBlob(await engine.file(`/audit/export.csv${q}`), 'audit-log.csv')
    },
  })
  return (
    <Card>
      <CardHeader
        title={t('audit.title')}
        description={t('audit.hint')}
        action={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => verify.mutate()} disabled={verify.isPending}>
              <CheckCircle2 className="size-4" aria-hidden />
              {t('audit.verify')}
            </Button>
            <Button variant="secondary" onClick={() => exportCsv.mutate()} disabled={exportCsv.isPending}>
              <Download className="size-4" aria-hidden />
              {t('audit.export')}
            </Button>
          </div>
        }
      />
      {verify.data &&
        (verify.data.ok ? (
          <Alert tone="ok">{t('audit.intact', { n: verify.data.entries })}</Alert>
        ) : (
          <Alert>{t('audit.broken', { reason: t(`audit.reason_${verify.data.reason}`), id: shortId(verify.data.broken_at ?? '') })}</Alert>
        ))}
      {(verify.isError || exportCsv.isError || log.isError) && (
        <Alert>{describe(verify.error ?? exportCsv.error ?? log.error)}</Alert>
      )}
      <div className="mb-3 mt-3 grid gap-3 sm:grid-cols-2">
        <SelectField
          label={t('audit.action')}
          value={action}
          onChange={(e) => {
            setAction(e.target.value)
            setOffset(0)
          }}
          options={[{ value: '', label: t('audit.all') }, ...(log.data?.actions ?? []).map((a) => ({ value: a, label: a }))]}
        />
        <TextField
          label={t('audit.entity')}
          value={entity}
          dir="ltr"
          onChange={(e) => {
            setEntity(e.target.value)
            setOffset(0)
          }}
        />
      </div>
      {log.data && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="audit-table">
              <thead className="text-xs text-muted">
                <tr>
                  <th className="py-1 text-start font-normal">{t('audit.at')}</th>
                  <th className="py-1 text-start font-normal">{t('audit.action')}</th>
                  <th className="py-1 text-start font-normal">{t('audit.entity')}</th>
                  <th className="py-1 text-start font-normal">{t('audit.details')}</th>
                </tr>
              </thead>
              <tbody>
                {log.data.items.map((e) => (
                  <tr key={e.id} className="border-t border-border align-top">
                    <td className="whitespace-nowrap py-1 text-xs" dir="ltr">{fmtDateTime(e.at)}</td>
                    <td className="py-1 font-mono text-xs" dir="ltr">{e.action}</td>
                    <td className="py-1 font-mono text-xs" dir="ltr">
                      {e.entity_type ? `${e.entity_type}:${shortId(e.entity_id ?? '')}` : '—'}
                    </td>
                    <td className="max-w-md truncate py-1 font-mono text-xs text-muted" dir="ltr" title={JSON.stringify(e.details)}>
                      {Object.keys(e.details).length ? JSON.stringify(e.details) : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex items-center justify-between text-xs text-muted">
            <span>{t('audit.count', { from: fmtNumber(log.data.total ? offset + 1 : 0), to: fmtNumber(Math.min(offset + PAGE, log.data.total)), total: fmtNumber(log.data.total) })}</span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                {t('audit.newer')}
              </Button>
              <Button variant="ghost" disabled={offset + PAGE >= log.data.total} onClick={() => setOffset(offset + PAGE)}>
                {t('audit.older')}
              </Button>
            </div>
          </div>
        </>
      )}
    </Card>
  )
}
