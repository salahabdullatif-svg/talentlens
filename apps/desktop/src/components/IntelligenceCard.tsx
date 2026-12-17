import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Flag, Quote, RefreshCw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct } from '../lib/format'
import type { CardPoint, ConsistencyFlag, EvidenceQuote, IntelligenceCard, SourceSpan } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Alert } from './ui/field'

const DIMENSIONS = [
  'career_progression', 'achievement_density', 'skill_depth_recency', 'education_fit', 'stability', 'cv_quality',
] as const

/**
 * Candidate Intelligence Card: AI reading with code-computed score, clickable evidence and
 * consistency flags (for review, never scored). The card informs; the recruiter decides.
 */
export function IntelligenceCardPanel({
  candidateId,
  onEvidence,
}: {
  candidateId: string
  onEvidence: (span: SourceSpan) => void
}) {
  const { t, errorText } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const view = useQuery({
    queryKey: ['card', candidateId],
    queryFn: () => engine.card(candidateId),
    refetchInterval: (q) => (q.state.data?.latest?.status === 'running' ? 1500 : false),
  })
  const generate = useMutation({
    mutationFn: (regenerate: boolean) => engine.generateCard(candidateId, regenerate),
    onSettled: () => qc.invalidateQueries({ queryKey: ['card', candidateId] }),
  })

  if (view.isError) return <Alert>{describe(view.error)}</Alert>
  if (!view.data) return <p className="text-sm text-muted">{t('common.loading')}</p>
  const { latest, flags } = view.data
  const card = latest?.status === 'done' ? latest.card : null

  return (
    <div className="space-y-5" data-testid="intelligence-card">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-xl text-xs text-muted">{t('card.disclaimer')}</p>
        <div className="flex gap-2">
          {!card ? (
            <Button onClick={() => generate.mutate(false)} disabled={generate.isPending || latest?.status === 'running'}>
              <Sparkles className="size-4" aria-hidden />
              {t('card.generate')}
            </Button>
          ) : (
            <Button variant="secondary" onClick={() => generate.mutate(true)} disabled={generate.isPending}>
              <RefreshCw className="size-4" aria-hidden />
              {t('card.regenerate')}
            </Button>
          )}
        </div>
      </div>
      {generate.isError && <Alert>{describe(generate.error)}</Alert>}
      {latest?.status === 'running' && (
        <p role="status" className="text-sm text-muted">
          {t('card.running')}
        </p>
      )}
      {latest?.status === 'failed' && (
        <Alert>{latest.error_code ? errorText(latest.error_code, latest.error_message ?? latest.error_code) : t('common.error')}</Alert>
      )}
      {card && latest && (
        <>
          {latest.stale && <Alert tone="warn">{t('card.stale')}</Alert>}
          <CardBody card={card} onEvidence={onEvidence} />
          <p className="text-xs text-muted" dir="ltr">
            {fmtDateTime(latest.updated_at)} · {latest.model} · prompt v{latest.prompt_version} · rubric v
            {latest.rubric_version}
            {latest.cached ? ` · ${t('search.cached')}` : ''}
          </p>
          <ReportError cardId={latest.id} />
        </>
      )}
      <FlagsList flags={flags} />
    </div>
  )
}

function CardBody({ card, onEvidence }: { card: IntelligenceCard; onEvidence: (s: SourceSpan) => void }) {
  const { t, fmtNumber } = useI18n()
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-4">
        <div className="text-center">
          <div className="text-4xl font-semibold tabular-nums" data-testid="card-score">
            {card.score != null ? fmtNumber(card.score, { maximumFractionDigits: 0 }) : '—'}
          </div>
          <div className="text-xs text-muted">{t('card.score')}</div>
        </div>
        <div className="space-y-1 text-xs text-muted">
          <p>
            {t('card.confidence')} <Badge tone={card.confidence >= 0.7 ? 'ok' : 'warn'}>{pct(card.confidence)}</Badge>
          </p>
          <p>{t('card.evidenceStats', { found: card.evidence_found, total: card.evidence_total })}</p>
          <p>{t('card.scoreHow')}</p>
        </div>
      </div>

      <section>
        <h3 className="mb-1.5 text-sm font-semibold">{t('card.summary')}</h3>
        <ul className="list-disc space-y-0.5 ps-5 text-sm" dir="auto">
          {card.executive_summary.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ul>
      </section>

      <section className="space-y-3" data-testid="ratings">
        {DIMENSIONS.map((d) => {
          const r = card.ratings[d]
          if (!r) return null
          return (
            <div key={d} className="rounded-md border border-border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{t(`card.dim.${d}`)}</span>
                <span className="text-xs text-muted">
                  {t('card.weight', { n: r.weight })}
                </span>
                <span className="ms-auto">
                  {r.insufficient_evidence ? (
                    <Badge>{t('card.insufficient')}</Badge>
                  ) : (
                    <span className="flex items-center gap-0.5" aria-label={t('card.of4', { n: r.score })}>
                      {[1, 2, 3, 4].map((n) => (
                        <span key={n} className={cn('h-2 w-6 rounded-sm', n <= r.score ? 'bg-accent' : 'bg-surface-2')} />
                      ))}
                      <span className="ms-1.5 text-xs tabular-nums">{r.score}/4</span>
                    </span>
                  )}
                </span>
              </div>
              <p className="mt-1.5 text-sm" dir="auto">
                {r.rationale}
              </p>
              <Evidence quotes={r.evidence} onEvidence={onEvidence} />
            </div>
          )
        })}
      </section>

      <section>
        <h3 className="mb-1.5 text-sm font-semibold">{t('card.narrative')}</h3>
        <p className="text-sm leading-relaxed" dir="auto">
          {card.narrative}
        </p>
      </section>
      <Points title={t('card.strengths')} points={card.strengths} onEvidence={onEvidence} />
      <Points title={t('card.development')} points={card.development_areas} onEvidence={onEvidence} />
      {card.notes.length > 0 && (
        <section className="text-xs text-muted" dir="auto">
          {card.notes.map((n, i) => (
            <p key={i}>• {n}</p>
          ))}
        </section>
      )}
    </div>
  )
}

function Points({ title, points, onEvidence }: { title: string; points: CardPoint[]; onEvidence: (s: SourceSpan) => void }) {
  if (points.length === 0) return null
  return (
    <section>
      <h3 className="mb-1.5 text-sm font-semibold">{title}</h3>
      <ul className="space-y-2 text-sm">
        {points.map((p, i) => (
          <li key={i}>
            <span dir="auto">{p.point}</span>
            <Evidence quotes={p.evidence} onEvidence={onEvidence} />
          </li>
        ))}
      </ul>
    </section>
  )
}

function Evidence({ quotes, onEvidence }: { quotes: EvidenceQuote[]; onEvidence: (s: SourceSpan) => void }) {
  const { t } = useI18n()
  if (quotes.length === 0) return null
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {quotes.map((q, i) =>
        q.verified && q.span ? (
          <button
            key={i}
            onClick={() => onEvidence(q.span!)}
            className="inline-flex max-w-full items-start gap-1 rounded border border-border bg-surface-2 px-1.5 py-0.5 text-start text-xs hover:border-accent"
            title={t('card.showInCv')}
            data-testid="evidence"
          >
            <Quote className="mt-0.5 size-3 shrink-0 text-muted" aria-hidden />
            <span className="truncate" dir="auto">
              {q.quote}
            </span>
          </button>
        ) : (
          <span
            key={i}
            className="inline-flex max-w-full items-start gap-1 rounded border border-warn/40 px-1.5 py-0.5 text-xs text-warn"
            title={t('card.unverifiedHint')}
          >
            <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
            <span className="truncate" dir="auto">
              {t('card.unverified')}: {q.quote}
            </span>
          </span>
        ),
      )}
    </div>
  )
}

function FlagsList({ flags }: { flags: ConsistencyFlag[] }) {
  const { t } = useI18n()
  return (
    <section data-testid="flags">
      <h3 className="mb-1 text-sm font-semibold">{t('card.flags')}</h3>
      <p className="mb-2 text-xs text-muted">{t('card.flagsHint')}</p>
      {flags.length === 0 ? (
        <p className="text-sm text-muted">{t('card.noFlags')}</p>
      ) : (
        <ul className="space-y-1.5 text-sm">
          {flags.map((f, i) => (
            <li key={i} className="flex items-start gap-2">
              <Flag className="mt-0.5 size-3.5 shrink-0 text-warn" aria-hidden />
              <span dir="auto">
                {t(`card.flag.${f.kind}`, {
                  months: f.months ?? 0,
                  from: f.start_ym ?? '',
                  to: f.end_ym ?? '',
                  a: f.items[0] ?? '',
                  b: f.items[1] ?? '',
                  items: f.items.join('، '),
                })}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function ReportError({ cardId }: { cardId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const send = useMutation({
    mutationFn: () => engine.reportError('card', cardId, note.trim()),
    onSuccess: () => {
      setOpen(false)
      setNote('')
    },
  })
  if (!open)
    return (
      <div className="flex items-center gap-3">
        <button onClick={() => setOpen(true)} className="text-xs text-accent hover:underline">
          {t('card.report')}
        </button>
        {send.isSuccess && <span className="text-xs text-ok">{t('card.reported')}</span>}
      </div>
    )
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (note.trim()) send.mutate()
      }}
    >
      <textarea
        value={note}
        onChange={(e) => setNote(e.target.value)}
        aria-label={t('card.reportNote')}
        placeholder={t('card.reportNote')}
        dir="auto"
        rows={3}
        className="w-full rounded-md border border-border bg-surface p-2 text-sm"
      />
      <div className="flex gap-2">
        <Button type="submit" className="px-2.5 py-1 text-xs" disabled={!note.trim() || send.isPending}>
          {t('card.reportSend')}
        </Button>
        <Button type="button" variant="ghost" className="px-2.5 py-1 text-xs" onClick={() => setOpen(false)}>
          {t('common.cancel')}
        </Button>
      </div>
    </form>
  )
}
