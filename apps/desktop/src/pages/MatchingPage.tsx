import { useQuery } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Card } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import { TIER_TONE, TIERS } from '../lib/jobs'
import type { JobRow } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

/** Every job with its latest match: a starting point for the matching work. */
export function MatchingPage() {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  return (
    <div className="p-8">
      <PageHeader title={t('nav.matching')} subtitle={t('match.pageSubtitle')} />
      {jobs.isError && <Alert>{describe(jobs.error)}</Alert>}
      {jobs.data?.items.length === 0 && (
        <Card className="flex flex-col items-center py-12 text-center text-sm text-muted">
          <Sparkles className="mb-3 size-8" aria-hidden />
          {t('match.noJobs')}
          <Link to="/jobs" className="mt-2 text-accent hover:underline">{t('nav.jobs')}</Link>
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {jobs.data?.items.filter((j) => j.status !== 'closed').map((j) => <JobMatchCard key={j.id} job={j} />)}
      </div>
    </div>
  )
}

function JobMatchCard({ job }: { job: JobRow }) {
  const { t } = useI18n()
  const engine = useEngine()
  const run = useQuery({
    queryKey: ['match-run', job.last_run_id],
    queryFn: () => engine.matchRun(job.last_run_id!),
    enabled: !!job.last_run_id,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 2000 : false),
  })
  const r = run.data
  return (
    <Card>
      <Link to={`/jobs/${job.id}?tab=matching`} className="font-medium text-accent hover:underline" dir="auto">{job.title}</Link>
      {!job.last_run_id && <p className="mt-2 text-sm text-muted">{t('match.never')}</p>}
      {r && (
        <>
          <p className="mt-1 text-xs text-muted">
            {fmtDateTime(r.started_at)} · {t('match.summary', { passed: r.passed_knockout, pool: r.pool_size })}
          </p>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <Badge tone={r.status === 'done' ? 'ok' : r.status === 'running' ? 'accent' : 'warn'}>{t(`match.status.${r.status}`)}</Badge>
            {TIERS.map((tier) => (r.tiers[tier] ? <Badge key={tier} tone={TIER_TONE[tier]}>{t(`match.tier.${tier}`)}: {r.tiers[tier]}</Badge> : null))}
          </div>
        </>
      )}
    </Card>
  )
}
