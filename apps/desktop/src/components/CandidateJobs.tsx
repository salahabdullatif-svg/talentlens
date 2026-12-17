import { useMutation, useQuery } from '@tanstack/react-query'
import { Copy, Gem } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { scoreTone, TIER_TONE } from '../lib/jobs'
import { useDescribeError } from '../lib/use-describe'

/** Reverse matching: the open jobs this candidate fits best, and "find more like this". */
export function CandidateJobs({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const navigate = useNavigate()
  const describe = useDescribeError()
  const jobs = useQuery({ queryKey: ['candidate-jobs', candidateId], queryFn: () => engine.candidateJobs(candidateId) })
  const clone = useMutation({
    mutationFn: () => engine.jobFromCandidate(candidateId),
    onSuccess: (draft) => navigate('/jobs/new', { state: { draft } }),
  })
  return (
    <Card>
      <CardHeader
        title={t('reverse.title')}
        description={t('reverse.hint')}
        action={
          <Button variant="secondary" onClick={() => clone.mutate()} disabled={clone.isPending}>
            <Copy className="size-4" aria-hidden />
            {t('reverse.clone')}
          </Button>
        }
      />
      {(jobs.isError || clone.isError) && <Alert>{describe(jobs.error ?? clone.error)}</Alert>}
      {jobs.data?.items.length === 0 && <p className="text-sm text-muted">{t('reverse.none')}</p>}
      <ul className="divide-y divide-border">
        {jobs.data?.items.map((j) => (
          <li key={j.job_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <div>
              <Link to={`/jobs/${j.job_id}?tab=matching`} className="text-accent hover:underline" dir="auto">{j.title}</Link>
              {j.knockouts_failed.length > 0 && (
                <p className="text-xs text-muted">{t('reverse.missing', { labels: j.knockouts_failed.map((k) => k.label).join('، ') })}</p>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {j.hidden_gem && <Badge tone="accent"><Gem className="size-3" aria-hidden />{t('match.hiddenGem')}</Badge>}
              {j.tier && <Badge tone={TIER_TONE[j.tier]}>{t(`match.tier.${j.tier}`)}</Badge>}
              {j.score != null
                ? <Badge tone={scoreTone(j.score)}>{t('match.score', { n: Math.round(j.score) })}</Badge>
                : <Badge>{t('match.prescore', { n: Math.round(j.prescore) })}</Badge>}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  )
}
