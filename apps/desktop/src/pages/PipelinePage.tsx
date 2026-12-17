import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlarmClock, Gem, History, MessageSquare, MoveRight, Star, UserPlus } from 'lucide-react'
import { useState, type DragEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { EmailComposer } from '../components/EmailComposer'
import { MoveDialog } from '../components/MoveDialog'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, shortId } from '../lib/format'
import { scoreTone, TIER_TONE } from '../lib/jobs'
import type { EmailKind, PipelineCard, Stage } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

const MAIL_AFTER: Partial<Record<Stage, EmailKind>> = { interview: 'interview_invite', rejected: 'regret' }

export function PipelinePage() {
  const { t } = useI18n()
  const engine = useEngine()
  const [params, setParams] = useSearchParams()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  const open = (jobs.data?.items ?? []).filter((j) => j.status !== 'closed')
  const jobId = params.get('job') ?? open[0]?.id ?? ''

  return (
    <div className="p-8">
      <PageHeader title={t('pipeline.title')} subtitle={t('pipeline.subtitle')} />
      {jobs.data && open.length === 0 ? (
        <Alert tone="warn">
          {t('pipeline.noJobs')}{' '}
          <Link to="/jobs" className="underline">
            {t('nav.jobs')}
          </Link>
        </Alert>
      ) : (
        <>
          <label className="mb-5 flex items-center gap-2 text-sm">
            <span className="font-medium">{t('pipeline.job')}</span>
            <select
              value={jobId}
              onChange={(e) => setParams({ job: e.target.value })}
              className="rounded-md border border-border bg-surface px-3 py-1.5 text-sm"
              dir="auto"
            >
              {open.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title}
                </option>
              ))}
            </select>
          </label>
          {jobId && <Board key={jobId} jobId={jobId} />}
        </>
      )}
    </div>
  )
}

function Board({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const board = useQuery({ queryKey: ['pipeline', jobId], queryFn: () => engine.pipeline(jobId) })
  const [moving, setMoving] = useState<{ card: PipelineCard; to?: Stage } | null>(null)
  const [afterMove, setAfterMove] = useState<{ card: PipelineCard; kind: EmailKind } | null>(null)
  const [composing, setComposing] = useState<{ card: PipelineCard; kind: EmailKind } | null>(null)
  const [dragId, setDragId] = useState<string | null>(null)
  const reorder = useMutation({
    mutationFn: ({ id, stage, before }: { id: string; stage: Stage; before: string | null }) =>
      engine.moveApplication(id, stage, '', before),
    onSettled: () => qc.invalidateQueries({ queryKey: ['pipeline', jobId] }),
  })

  if (board.isError) return <Alert>{describe(board.error)}</Alert>
  if (!board.data) return <p className="text-sm text-muted">{t('common.loading')}</p>
  const b = board.data
  const label = (c: PipelineCard) => c.name ?? t('candidates.hidden', { id: shortId(c.candidate_id) })
  const all = Object.values(b.columns).flat()

  const onDrop = (e: DragEvent, stage: Stage, before: string | null) => {
    e.preventDefault()
    e.stopPropagation()
    const card = all.find((c) => c.id === (e.dataTransfer.getData('text/plain') || dragId))
    setDragId(null)
    if (!card || card.id === before) return
    if (card.stage === stage) reorder.mutate({ id: card.id, stage, before })
    else setMoving({ card, to: stage })
  }

  return (
    <div className="space-y-5">
      <p className="text-xs text-muted">
        {t('pipeline.total', { n: b.total })} · {t('pipeline.dragHint')}
      </p>
      {b.total === 0 && <Alert tone="warn">{t('pipeline.empty')}</Alert>}
      {afterMove && (
        <div role="status" className="flex flex-wrap items-center gap-3 rounded-md border border-accent/40 bg-accent/5 px-3 py-2 text-sm">
          <span>{t('pipeline.afterMove', { name: label(afterMove.card) })}</span>
          <Button onClick={() => { setComposing(afterMove); setAfterMove(null) }}>
            {afterMove.kind === 'interview_invite' ? t('pipeline.draftInvite') : t('pipeline.draftRegret')}
          </Button>
          <Button variant="ghost" onClick={() => setAfterMove(null)}>
            {t('pipeline.notNow')}
          </Button>
        </div>
      )}
      <div className="overflow-x-auto pb-2" data-testid="kanban">
        <div className="grid min-w-max auto-cols-[15rem] grid-flow-col gap-3">
          {b.stages.map((s) => (
            <section
              key={s}
              aria-label={t(`pipeline.stages.${s}`)}
              data-stage={s}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => onDrop(e, s, null)}
              className="flex min-h-64 flex-col rounded-lg border border-border bg-surface-2/50 p-2"
            >
              <h2 className="mb-2 flex items-center justify-between px-1 text-sm font-semibold">
                {t(`pipeline.stages.${s}`)}
                <span className="rounded-full bg-surface px-2 text-xs font-normal text-muted">{b.columns[s].length}</span>
              </h2>
              <ol className="flex flex-1 flex-col gap-2">
                {b.columns[s].map((c) => (
                  <li
                    key={c.id}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.setData('text/plain', c.id)
                      setDragId(c.id)
                    }}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => onDrop(e, s, c.id)}
                    className="cursor-grab rounded-md border border-border bg-surface p-2.5 text-sm shadow-sm active:cursor-grabbing"
                    data-testid="pipeline-card"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <Link to={`/candidates/${c.candidate_id}`} className="font-medium hover:underline" dir="auto">
                        {label(c)}
                      </Link>
                      {c.score != null && <Badge tone={scoreTone(c.score)}>{Math.round(c.score)}</Badge>}
                    </div>
                    {c.headline && (
                      <p className="mt-0.5 line-clamp-2 text-xs text-muted" dir="auto">
                        {c.headline}
                      </p>
                    )}
                    <div className="mt-2 flex flex-wrap gap-1">
                      {c.tier && <Badge tone={TIER_TONE[c.tier]}>{t(`match.tier.${c.tier}`)}</Badge>}
                      {c.hidden_gem && (
                        <Badge tone="accent">
                          <Gem className="size-3" aria-hidden />
                        </Badge>
                      )}
                      {c.source === 'rediscovery' && <Badge>{t('pipeline.sources.rediscovery')}</Badge>}
                      {c.stale && <Badge tone="warn">{t('pipeline.stale', { n: 14 })}</Badge>}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                      <span>{t('pipeline.daysInStage', { n: c.days_in_stage })}</span>
                      {c.notes > 0 && (
                        <span className="inline-flex items-center gap-1">
                          <MessageSquare className="size-3" aria-hidden />
                          {c.notes}
                        </span>
                      )}
                      {c.rating != null && (
                        <span className="inline-flex items-center gap-1">
                          <Star className="size-3" aria-hidden />
                          {c.rating}
                        </span>
                      )}
                      {c.next_reminder && (
                        <span className="inline-flex items-center gap-1" dir="ltr">
                          <AlarmClock className="size-3" aria-hidden />
                          {c.next_reminder.slice(0, 10)}
                        </span>
                      )}
                    </div>
                    {c.last_reason && !c.last_reason.startsWith('source:') && (
                      <p className="mt-1.5 line-clamp-2 text-xs italic text-muted" dir="auto">
                        “{c.last_reason}”
                      </p>
                    )}
                    <button
                      onClick={() => setMoving({ card: c })}
                      className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline"
                      aria-label={`${t('pipeline.move')} — ${label(c)}`}
                    >
                      <MoveRight className="size-3.5 rtl:-scale-x-100" aria-hidden />
                      {t('pipeline.move')}
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          ))}
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <Rediscovery jobId={jobId} />
        <DecisionLog jobId={jobId} />
      </div>
      {moving && (
        <MoveDialog
          appId={moving.card.id}
          name={label(moving.card)}
          from={moving.card.stage}
          to={moving.to}
          jobId={jobId}
          candidateId={moving.card.candidate_id}
          onClose={() => setMoving(null)}
          onMoved={(to) => {
            const kind = MAIL_AFTER[to]
            if (kind) setAfterMove({ card: moving.card, kind })
          }}
        />
      )}
      {composing && (
        <EmailComposer
          candidateId={composing.card.candidate_id}
          jobId={jobId}
          kind={composing.kind}
          onClose={() => setComposing(null)}
        />
      )}
    </div>
  )
}

function DecisionLog({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const log = useQuery({ queryKey: ['decisions', jobId], queryFn: () => engine.decisions(jobId) })
  const items = log.data?.items ?? []
  return (
    <Card>
      <CardHeader title={<span className="inline-flex items-center gap-2"><History className="size-4" aria-hidden />{t('pipeline.log')}</span>} />
      {items.length === 0 ? (
        <p className="text-sm text-muted">{t('pipeline.logEmpty')}</p>
      ) : (
        <ol className="max-h-96 space-y-2 overflow-y-auto text-sm" data-testid="decision-log">
          {items.map((e) => (
            <li key={e.id} className="rounded-md border border-border p-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <Link to={`/candidates/${e.candidate_id}`} className="font-medium hover:underline" dir="auto">
                  {e.name ?? t('candidates.hidden', { id: shortId(e.candidate_id) })}
                </Link>
                {e.from_stage ? (
                  <span className="text-xs">
                    {t(`pipeline.stages.${e.from_stage}`)} → <strong>{t(`pipeline.stages.${e.to_stage}`)}</strong>
                  </span>
                ) : (
                  <span className="text-xs">{t('pipeline.added')}</span>
                )}
                <span className="ms-auto text-xs text-muted" dir="ltr">
                  {fmtDateTime(e.created_at)}
                </span>
              </div>
              <p className="mt-1 text-xs text-muted" dir="auto">
                {e.reason.startsWith('source:') ? t(`pipeline.sources.${e.reason.slice(7)}`) : e.reason}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  )
}

function Rediscovery({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const res = useQuery({ queryKey: ['rediscovery', jobId], queryFn: () => engine.rediscovery(jobId) })
  const add = useMutation({
    mutationFn: (id: string) => engine.addToPipeline(jobId, [id], 'rediscovery'),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pipeline', jobId] })
      qc.invalidateQueries({ queryKey: ['rediscovery', jobId] })
      qc.invalidateQueries({ queryKey: ['decisions', jobId] })
    },
  })
  const items = res.data?.items ?? []
  return (
    <Card>
      <CardHeader title={t('pipeline.rediscovery')} description={t('pipeline.rediscoveryHint')} />
      {add.isError && <Alert>{describe(add.error)}</Alert>}
      {items.length === 0 ? (
        <p className="text-sm text-muted">{t('pipeline.rediscoveryEmpty')}</p>
      ) : (
        <ul className="space-y-2 text-sm" data-testid="rediscovery">
          {items.map((it) => (
            <li key={it.candidate_id} className="flex items-start justify-between gap-3 rounded-md border border-border p-2.5">
              <div>
                <Link to={`/candidates/${it.candidate_id}`} className="font-medium hover:underline" dir="auto">
                  {it.name ?? t('candidates.hidden', { id: shortId(it.candidate_id) })}
                </Link>
                <p className="text-xs text-muted" dir="auto">
                  {[
                    it.past_stage &&
                      t('pipeline.pastStage', { stage: t(`pipeline.stages.${it.past_stage.stage}`), job: it.past_stage.job }),
                    it.past_tier && t('pipeline.pastTier', { tier: t(`match.tier.${it.past_tier.tier}`), job: it.past_tier.job }),
                    t('pipeline.fit', { n: Math.round(it.prescore) }),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              </div>
              <Button variant="secondary" onClick={() => add.mutate(it.candidate_id)} disabled={add.isPending}>
                <UserPlus className="size-4" aria-hidden />
                {t('pipeline.add')}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
