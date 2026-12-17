import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, RefreshCw, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { saveBlob } from '../lib/download'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct } from '../lib/format'
import type { InterviewKit, KitQuestion, Recommendation, Scorecard, SourceSpan } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { ReportError } from './ReportError'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'

const FOCUS_TONE = { gap: 'warn', claim: 'accent', flag: 'danger', core: 'neutral' } as const
const RECS: Recommendation[] = ['strong_yes', 'yes', 'no', 'strong_no']

export function KitPanel({ candidateId, onEvidence }: { candidateId: string; onEvidence?: (s: SourceSpan) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const apps = useQuery({ queryKey: ['applications', candidateId], queryFn: () => engine.applications(candidateId) })
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  const options = [
    ...(apps.data?.items ?? []).map((a) => ({ id: a.job_id, title: a.title })),
    ...(jobs.data?.items ?? [])
      .filter((j) => j.status !== 'draft' && !(apps.data?.items ?? []).some((a) => a.job_id === j.id))
      .map((j) => ({ id: j.id, title: j.title })),
  ]
  const [jobId, setJobId] = useState('')
  const current = jobId || options[0]?.id || ''
  const kits = useQuery({
    queryKey: ['kits', candidateId, current],
    queryFn: () => engine.kits(candidateId, current),
    enabled: !!current,
  })
  const create = useMutation({
    mutationFn: (regenerate: boolean) => engine.createKit(candidateId, current, regenerate),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kits', candidateId, current] })
      qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
    },
  })
  const kit = kits.data?.items[0] ?? null

  return (
    <div className="space-y-5" data-testid="kit-panel">
      <Card>
        <CardHeader title={t('kit.title')} description={t('kit.description')} />
        {options.length === 0 ? (
          <p className="text-sm text-muted">{t('pipeline.noJobs')}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label={t('kit.job')}
              value={current}
              onChange={(e) => setJobId(e.target.value)}
              className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
              dir="auto"
            >
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.title}
                </option>
              ))}
            </select>
            <Button onClick={() => create.mutate(!!kit)} disabled={create.isPending}>
              {kit ? <RefreshCw className="size-4" aria-hidden /> : null}
              {kit ? t('kit.regenerate') : t('kit.create')}
            </Button>
            {kit && (
              <Button
                variant="secondary"
                onClick={async () => saveBlob(await engine.file(`/kits/${kit.id}/kit.docx`), `interview-kit-${kit.id.slice(0, 8)}.docx`)}
              >
                <Download className="size-4" aria-hidden />
                {t('kit.word')}
              </Button>
            )}
          </div>
        )}
        <p className="mt-3 flex items-center gap-1.5 text-xs text-muted">
          <ShieldAlert className="size-3.5" aria-hidden />
          {t('kit.legal')}
        </p>
        {create.isPending && <p className="mt-3 text-sm text-muted">{t('kit.preparing')}</p>}
        {create.isError && <Alert>{describe(create.error)}</Alert>}
        {!kit && !create.isPending && current && kits.isSuccess && <p className="mt-3 text-sm text-muted">{t('kit.none')}</p>}
      </Card>
      {kit && <KitView kit={kit} onEvidence={onEvidence} />}
    </div>
  )
}

function KitView({ kit, onEvidence }: { kit: InterviewKit; onEvidence?: (s: SourceSpan) => void }) {
  const { t } = useI18n()
  return (
    <>
      <Card>
        <CardHeader title={kit.title} />
        {kit.stale && <Alert tone="warn">{t('kit.stale')}</Alert>}
        {kit.removed_questions.length > 0 && (
          <Alert tone="warn">{t('kit.removed', { n: kit.removed_questions.length })}</Alert>
        )}
        <ol className="space-y-4" data-testid="kit-questions">
          {kit.questions.map((q, i) => (
            <QuestionItem key={i} n={i + 1} q={q} label={kit.scorecard.find((r) => r.criterion_id === q.criterion_id)?.label} onEvidence={onEvidence} />
          ))}
        </ol>
        {kit.interviewer_notes && (
          <div className="mt-4 rounded-md bg-surface-2 p-3 text-sm">
            <p className="font-medium">{t('kit.notes')}</p>
            <p className="mt-1 whitespace-pre-wrap" dir="auto">
              {kit.interviewer_notes}
            </p>
          </div>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
          <p className="text-xs text-muted" dir="ltr">
            {t('compare.meta', {
              model: kit.meta.model,
              version: kit.meta.prompt_version,
              at: fmtDateTime(kit.meta.at),
              confidence: pct(kit.confidence),
            })}
          </p>
          {kit.ai_run_id && <ReportError targetType="kit" targetId={kit.id} />}
        </div>
      </Card>
      <ScorecardForm key={kit.id} kit={kit} />
    </>
  )
}

function QuestionItem({
  n,
  q,
  label,
  onEvidence,
}: {
  n: number
  q: KitQuestion
  label?: string
  onEvidence?: (s: SourceSpan) => void
}) {
  const { t } = useI18n()
  return (
    <li className="rounded-md border border-border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{n}.</span>
        <Badge tone={FOCUS_TONE[q.focus]}>{t(`kit.focus.${q.focus}`)}</Badge>
        {label && (
          <span className="text-xs text-muted" dir="auto">
            {label}
          </span>
        )}
      </div>
      <p className="mt-2 font-medium" dir="auto">
        {q.question}
      </p>
      <p className="mt-1 text-muted" dir="auto">
        <span className="font-medium">{t('kit.why')}: </span>
        {q.why}
      </p>
      {q.quote && (
        <blockquote className="mt-2 border-s-2 border-accent ps-3 text-xs" dir="auto">
          <span className="text-muted">{t('kit.fromCv')}: </span>
          {q.quote_span && onEvidence ? (
            <button className="text-accent hover:underline" onClick={() => onEvidence(q.quote_span!)}>
              “{q.quote}”
            </button>
          ) : (
            <>“{q.quote}”</>
          )}
        </blockquote>
      )}
      {q.quote_dropped && <p className="mt-1 text-xs text-warn">{t('kit.quoteDropped')}</p>}
      <div className="mt-2 grid gap-2 md:grid-cols-3">
        <div>
          <p className="text-xs font-medium text-ok">{t('kit.strong')}</p>
          <p className="text-xs" dir="auto">
            {q.strong_answer}
          </p>
        </div>
        <List title={t('kit.redFlags')} items={q.red_flags} className="text-danger" />
        <List title={t('kit.followUps')} items={q.follow_ups} />
      </div>
    </li>
  )
}

function List({ title, items, className = '' }: { title: string; items: string[]; className?: string }) {
  if (items.length === 0) return null
  return (
    <div>
      <p className={`text-xs font-medium ${className}`}>{title}</p>
      <ul className="list-disc ps-4 text-xs" dir="auto">
        {items.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
    </div>
  )
}

type Ratings = Scorecard['ratings']

function emptyRatings(kit: InterviewKit): Ratings {
  return Object.fromEntries(kit.scorecard.map((r) => [r.criterion_id, { level: null, comment: '' }]))
}

function ScorecardForm({ kit }: { kit: InterviewKit }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [editing, setEditing] = useState<string | undefined>(undefined)
  const [interviewer, setInterviewer] = useState('')
  const [ratings, setRatings] = useState<Ratings>(() => emptyRatings(kit))
  const [rec, setRec] = useState<Recommendation | null>(null)
  const [summary, setSummary] = useState('')
  const save = useMutation({
    mutationFn: () => engine.saveScorecard(kit.id, { interviewer: interviewer.trim(), ratings, recommendation: rec, summary }, editing),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kits', kit.candidate_id, kit.job_id] })
      setEditing(undefined)
      setInterviewer('')
      setRatings(emptyRatings(kit))
      setRec(null)
      setSummary('')
    },
  })
  const load = (s: Scorecard) => {
    setEditing(s.id)
    setInterviewer(s.interviewer)
    setRatings({ ...emptyRatings(kit), ...s.ratings })
    setRec(s.recommendation)
    setSummary(s.summary)
  }
  return (
    <Card>
      <CardHeader title={t('kit.scorecard')} description={t('kit.scorecardHint')} />
      <form
        className="space-y-4"
        data-testid="scorecard-form"
        onSubmit={(e) => {
          e.preventDefault()
          if (interviewer.trim()) save.mutate()
        }}
      >
        <label className="block space-y-1 text-sm">
          <span className="font-medium">{t('kit.interviewer')}</span>
          <input
            value={interviewer}
            onChange={(e) => setInterviewer(e.target.value)}
            className="w-full max-w-sm rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
            dir="auto"
            required
          />
        </label>
        {kit.scorecard.map((row) => {
          const r = ratings[row.criterion_id] ?? { level: null, comment: '' }
          const set = (patch: Partial<typeof r>) => setRatings((x) => ({ ...x, [row.criterion_id]: { ...r, ...patch } }))
          return (
            <fieldset key={row.criterion_id} className="rounded-md border border-border p-3 text-sm">
              <legend className="px-1 font-medium" dir="auto">
                {row.label}
                {row.must_have && <Badge tone="warn" className="ms-2">must</Badge>}
              </legend>
              <div className="grid gap-2 md:grid-cols-4">
                {(['1', '2', '3', '4'] as const).map((lvl) => (
                  <label
                    key={lvl}
                    className={`cursor-pointer rounded-md border p-2 text-xs ${
                      r.level === Number(lvl) ? 'border-accent bg-accent/10' : 'border-border'
                    }`}
                  >
                    <input
                      type="radio"
                      name={`lvl-${row.criterion_id}`}
                      className="sr-only"
                      checked={r.level === Number(lvl)}
                      onChange={() => set({ level: Number(lvl) })}
                    />
                    <span className="font-semibold">
                      {t('kit.level')} {lvl}
                    </span>
                    <span className="mt-0.5 block text-muted" dir="auto">
                      {row.anchors?.[lvl] ?? t('kit.noAnchors')}
                    </span>
                  </label>
                ))}
              </div>
              <input
                aria-label={`${t('kit.comment')} — ${row.label}`}
                placeholder={t('kit.comment')}
                value={r.comment}
                onChange={(e) => set({ comment: e.target.value })}
                className="mt-2 w-full rounded-md border border-border bg-surface px-2 py-1.5 text-xs"
                dir="auto"
              />
            </fieldset>
          )
        })}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{t('kit.recommendation')}</span>
          {RECS.map((k) => (
            <button
              type="button"
              key={k}
              onClick={() => setRec(rec === k ? null : k)}
              aria-pressed={rec === k}
              className={`rounded-full border px-3 py-1 text-xs ${rec === k ? 'border-accent bg-accent text-white' : 'border-border'}`}
            >
              {t(`kit.recs.${k}`)}
            </button>
          ))}
        </div>
        <textarea
          aria-label={t('kit.summary')}
          placeholder={t('kit.summary')}
          value={summary}
          onChange={(e) => setSummary(e.target.value)}
          rows={3}
          className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
          dir="auto"
        />
        <Button type="submit" disabled={!interviewer.trim() || save.isPending}>
          {t('kit.saveCard')}
        </Button>
        {save.isError && <Alert>{describe(save.error)}</Alert>}
      </form>
      {kit.scorecards.length > 0 && (
        <div className="mt-5">
          <p className="mb-2 text-sm font-medium">{t('kit.saved')}</p>
          <ul className="space-y-2 text-sm" data-testid="scorecards">
            {kit.scorecards.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2.5">
                <button className="font-medium text-accent hover:underline" onClick={() => load(s)} dir="auto">
                  {s.interviewer}
                </button>
                {s.score != null && <Badge tone="accent">{t('kit.score', { n: Math.round(s.score) })}</Badge>}
                {s.recommendation && <Badge>{t(`kit.recs.${s.recommendation}`)}</Badge>}
                <span className="ms-auto text-xs text-muted" dir="ltr">
                  {fmtDateTime(s.updated_at)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}
