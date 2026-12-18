import { useQuery } from '@tanstack/react-query'
import { AlarmClock, BellRing, CheckCircle2, Circle, CloudOff, KanbanSquare } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { QueueCard } from '../components/ImportPanel'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Card, CardHeader } from '../components/ui/card'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'

export function Dashboard() {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const health = useQuery({ queryKey: ['health'], queryFn: engine.health })
  const key = useQuery({ queryKey: ['key'], queryFn: engine.keyStatus })
  const usage = useQuery({ queryKey: ['usage'], queryFn: engine.usage })

  const tested = !!usage.data?.last_successful_test_at
  const usd = (n: number) => fmtNumber(n, { style: 'currency', currency: 'USD', maximumFractionDigits: 2 })
  const db = health.data?.database

  const steps = [
    { label: t('dashboard.stepVault'), done: !!health.data?.vault.unlocked },
    { label: t('dashboard.stepKey'), done: !!key.data?.configured },
    { label: t('dashboard.stepTest'), done: tested },
  ]

  return (
    <div className="p-8">
      <PageHeader title={t('dashboard.title')} subtitle={t('dashboard.subtitle')} />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title={t('dashboard.setup')}
            action={
              <Link to="/settings" className="text-sm text-accent hover:underline">
                {t('dashboard.goSettings')}
              </Link>
            }
          />
          <ul className="space-y-3" data-testid="setup-steps">
            {steps.map((s) => (
              <li key={s.label} className="flex items-center gap-3 text-sm">
                {s.done ? (
                  <CheckCircle2 className="size-5 text-ok" aria-label={t('common.done')} />
                ) : (
                  <Circle className="size-5 text-muted" aria-label={t('common.pending')} />
                )}
                {s.label}
              </li>
            ))}
            {usage.data?.local_only && (
              <li className="flex items-center gap-3 text-sm text-warn">
                <CloudOff className="size-5" aria-hidden />
                {t('dashboard.stepLocal')}
              </li>
            )}
          </ul>
        </Card>
        <Card>
          <CardHeader title={t('dashboard.aiUsage')} />
          {usage.data && (
            <dl className="space-y-3 text-sm">
              <Stat label={t('dashboard.spent')} value={usd(usage.data.month_to_date_usd)} />
              <Stat label={t('dashboard.cap')} value={usd(usage.data.monthly_cap_usd)} />
              <Stat label={t('dashboard.runs')} value={fmtNumber(usage.data.runs_this_month)} />
              <div className="h-2 overflow-hidden rounded-full bg-surface-2" aria-hidden>
                <div
                  className="h-full bg-accent"
                  style={{
                    width: `${Math.min(100, (usage.data.month_to_date_usd / Math.max(usage.data.monthly_cap_usd, 0.01)) * 100)}%`,
                  }}
                />
              </div>
            </dl>
          )}
        </Card>
        <AlertsCard />
        <QueueCard />
        <PipelineHealthCard />
        <RemindersCard />
        <Card className="lg:col-span-2">
          <CardHeader title={t('dashboard.database')} />
          {db && (
            <dl className="grid gap-4 text-sm sm:grid-cols-2">
              <Stat label={t('dashboard.encryption')} value={`SQLCipher ${db.sqlcipher}`} />
              <Stat label={t('dashboard.schema')} value={db.schema} />
              <Stat label={t('dashboard.vectors')} value={`sqlite-vec ${db.sqlite_vec}`} />
              <Stat label={t('dashboard.ocr')} value={health.data?.tools?.ocr ? 'Tesseract ✓' : '—'} />
            </dl>
          )}
        </Card>
      </div>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-muted">{label}</dt>
      <dd className="font-medium" dir="ltr">
        {value}
      </dd>
    </div>
  )
}

function AlertsCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const alerts = useQuery({ queryKey: ['alerts'], queryFn: engine.alerts, refetchInterval: 60_000 })
  const items = alerts.data?.items ?? []
  const tone = { info: 'text-muted', warn: 'text-warn', danger: 'text-danger' } as const
  return (
    <Card className="lg:col-span-3">
      <CardHeader title={t('alerts.title')} />
      {items.length === 0 ? (
        <p className="text-sm text-muted">{t('alerts.none')}</p>
      ) : (
        <ul className="space-y-2" data-testid="alerts">
          {items.map((a) => (
            <li key={a.kind} className="flex items-center gap-3 text-sm">
              <BellRing className={`size-4 shrink-0 ${tone[a.severity]}`} aria-hidden />
              <span className="flex-1">
                {t(`alerts.${a.kind}`, { count: a.count ?? 0, days: a.days ?? 0, percent: a.percent ?? 0 })}
              </span>
              <Link to={a.link} className="text-accent hover:underline">{t('alerts.open')}</Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

const OPEN = ['new', 'screened', 'shortlisted', 'interview', 'offer'] as const

function PipelineHealthCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const health = useQuery({ queryKey: ['pipeline-health'], queryFn: engine.pipelineHealth })
  const jobs = health.data?.jobs ?? []
  return (
    <Card className="lg:col-span-2" data-testid="pipeline-health">
      <CardHeader
        title={t('pipeline.health')}
        action={
          <Link to="/pipeline" className="text-sm text-accent hover:underline">
            {t('pipeline.open')}
          </Link>
        }
      />
      {jobs.length === 0 ? (
        <p className="text-sm text-muted">{t('pipeline.healthEmpty')}</p>
      ) : (
        <ul className="space-y-3 text-sm">
          {jobs.map((j) => (
            <li key={j.job_id} className="flex flex-wrap items-center gap-2">
              <KanbanSquare className="size-4 text-muted" aria-hidden />
              <Link to={`/pipeline?job=${j.job_id}`} className="font-medium hover:underline" dir="auto">
                {j.title}
              </Link>
              <Badge tone="accent">{t('pipeline.active', { n: j.active })}</Badge>
              {j.stale > 0 && <Badge tone="warn">{t('pipeline.staleN', { n: j.stale, d: health.data!.stale_days })}</Badge>}
              <span className="ms-auto flex flex-wrap gap-1 text-xs text-muted">
                {OPEN.filter((s) => j.counts[s]).map((s) => (
                  <span key={s}>
                    {t(`pipeline.stages.${s}`)} {j.counts[s]}
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function RemindersCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const list = useQuery({ queryKey: ['reminders'], queryFn: engine.reminders })
  const [now] = useState(() => new Date().toISOString().slice(0, 16))
  const open = (list.data?.items ?? []).filter((r) => !r.done_at).slice(0, 8)
  return (
    <Card data-testid="reminders-due">
      <CardHeader title={t('pipeline.remindersDue')} />
      {open.length === 0 ? (
        <p className="text-sm text-muted">{t('workflow.noReminders')}</p>
      ) : (
        <ul className="space-y-2 text-sm">
          {open.map((r) => (
            <li key={r.id} className="flex items-start gap-2">
              <AlarmClock className={`mt-0.5 size-4 ${r.due_at < now ? 'text-warn' : 'text-muted'}`} aria-hidden />
              <div className="min-w-0">
                <Link to={`/candidates/${r.candidate_id}`} className="font-medium hover:underline" dir="auto">
                  {r.name ?? r.headline ?? r.candidate_id.slice(0, 8)}
                </Link>
                <p className="text-muted" dir="auto">
                  {r.text}
                </p>
                <p className="text-xs text-muted" dir="ltr">
                  {r.due_at.replace('T', ' ').slice(0, 16)}
                  {r.due_at < now && ` · ${t('workflow.overdue')}`}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
