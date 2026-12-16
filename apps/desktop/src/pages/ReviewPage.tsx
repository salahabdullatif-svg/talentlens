import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Plus, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { DocumentViewer } from '../components/DocumentViewer'
import { EvidenceButton as Evidence, ProfileView } from '../components/ProfileView'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { confidenceTone, fmtDateTime, pct, shortId } from '../lib/format'
import type { CandidateDetail, CandidateProfile, ReviewDetail, SourceSpan } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

export function ReviewListPage() {
  const { t } = useI18n()
  const engine = useEngine()
  const list = useQuery({ queryKey: ['reviews'], queryFn: engine.reviews })
  const items = list.data?.items ?? []
  return (
    <div className="p-8">
      <PageHeader title={t('review.title')} subtitle={t('review.subtitle')} />
      <Card>
        {items.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted">{t('review.empty')}</p>
        ) : (
          <ul className="divide-y divide-border" data-testid="review-list">
            {items.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="font-medium" dir="auto">
                    {r.kind === 'possible_duplicate' && <span className="text-warn">{t('review.duplicateTitle')} · </span>}
                    {r.name ?? t('candidates.hidden', { id: shortId(r.candidate_id) })}
                    {r.headline && <span className="font-normal text-muted"> · {r.headline}</span>}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    {r.reasons.map((x) => (
                      <Badge key={x} tone={x === 'injection_suspected' ? 'danger' : 'warn'}>
                        {t(`reasons.${x}`)}
                      </Badge>
                    ))}
                    {r.confidence != null && <Badge tone={confidenceTone(r.confidence)}>{pct(r.confidence)}</Badge>}
                    {r.filename && (
                      <span className="text-xs text-muted" dir="auto">
                        {r.filename}
                      </span>
                    )}
                    <span className="text-xs text-muted" dir="ltr">
                      {fmtDateTime(r.created_at)}
                    </span>
                  </div>
                </div>
                <Link to={`/review/${r.id}`}>
                  <Button variant="secondary">{t('review.open')}</Button>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

export function ReviewItemPage() {
  const { id = '' } = useParams()
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const detail = useQuery({ queryKey: ['review', id], queryFn: () => engine.review(id) })
  if (detail.isError) return <div className="p-8"><Alert>{describe(detail.error)}</Alert></div>
  if (!detail.data) return <div className="p-8 text-sm text-muted">{t('common.loading')}</div>
  return (
    <div className="flex h-full flex-col p-6">
      <Link to="/review" className="mb-3 inline-flex items-center gap-1 text-sm text-accent hover:underline">
        <ArrowLeft className="size-4 rtl:-scale-x-100" aria-hidden />
        {t('review.title')}
      </Link>
      {detail.data.item.kind === 'possible_duplicate' ? (
        <DuplicateReview data={detail.data} />
      ) : (
        <ExtractionReview key={id} data={detail.data} />
      )}
    </div>
  )
}

function useAfterResolve() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const engine = useEngine()
  return async () => {
    qc.invalidateQueries({ queryKey: ['candidates'] })
    qc.invalidateQueries({ queryKey: ['queue'] })
    const next = await engine.reviews()
    qc.setQueryData(['reviews'], next)
    navigate(next.items.length ? `/review/${next.items[0].id}` : '/review')
  }
}

function ExtractionReview({ data }: { data: ReviewDetail }) {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const done = useAfterResolve()
  const [draft, setDraft] = useState<CandidateProfile | null>(null)
  const [span, setSpan] = useState<SourceSpan | null>(null)
  const profile = draft ?? data.profile!
  const edited = draft !== null && JSON.stringify(draft) !== JSON.stringify(data.profile)

  const approve = useMutation({
    mutationFn: () =>
      engine.approveReview(
        data.item.id,
        edited && draft ? { ...draft, skills: draft.skills.filter((s) => s.name.trim()) } : null,
      ),
    onSuccess: done,
  })
  const dismiss = useMutation({ mutationFn: () => engine.dismissReview(data.item.id), onSuccess: done })
  const update = (fn: (p: CandidateProfile) => void) => {
    const next = structuredClone(profile)
    fn(next)
    setDraft(next)
  }

  return (
    <div className="grid min-h-0 flex-1 gap-5 xl:grid-cols-2">
      <Card className="flex min-h-[60vh] flex-col">
        <CardHeader title={t('review.original')} description={data.document?.filename} />
        {data.document && <DocumentViewer doc={data.document} highlight={span} />}
      </Card>
      <Card className="flex min-h-0 flex-col">
        <CardHeader
          title={data.identity?.name ?? t('candidates.hidden', { id: shortId(data.item.candidate_id) })}
          description={
            data.version
              ? t('review.evidenceFound', {
                  found: fmtNumber(data.version.evidence_found),
                  total: fmtNumber(data.version.evidence_total),
                })
              : undefined
          }
          action={
            <div className="flex flex-wrap justify-end gap-1.5">
              {data.item.reasons.map((x) => (
                <Badge key={x} tone={x === 'injection_suspected' ? 'danger' : 'warn'}>
                  {t(`reasons.${x}`)}
                </Badge>
              ))}
            </div>
          }
        />
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto pe-1" data-testid="review-editor">
          <Field label={t('profile.headline')} value={profile.headline ?? ''} onChange={(v) => update((p) => void (p.headline = v || null))} />
          <EditSection title={t('profile.experiences')}>
            {profile.experiences.map((e, i) => (
              <div key={i} className="grid grid-cols-2 gap-2 rounded-md border border-border p-3">
                <Field label={t('profile.title')} value={e.title} onChange={(v) => update((p) => void (p.experiences[i].title = v))} />
                <Field label={t('profile.employer')} value={e.employer ?? ''} onChange={(v) => update((p) => void (p.experiences[i].employer = v || null))} />
                <Field label={t('profile.start')} value={e.start ?? ''} ltr onChange={(v) => update((p) => void (p.experiences[i].start = v || null))} />
                <Field
                  label={t('profile.end')}
                  value={e.is_current ? '' : (e.end ?? '')}
                  ltr
                  disabled={e.is_current}
                  onChange={(v) => update((p) => void (p.experiences[i].end = v || null))}
                />
                <div className="col-span-2 flex items-center justify-between">
                  <label className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={e.is_current}
                      onChange={(ev) => update((p) => void (p.experiences[i].is_current = ev.target.checked))}
                    />
                    {t('profile.current')}
                  </label>
                  <div className="flex items-center gap-1">
                    <Evidence span={e.span} quote={e.evidence} onEvidence={setSpan} />
                    <RemoveButton onClick={() => update((p) => void p.experiences.splice(i, 1))} />
                  </div>
                </div>
              </div>
            ))}
          </EditSection>
          <EditSection title={t('profile.education')}>
            {profile.education.map((e, i) => (
              <div key={i} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
                <Field label={t('profile.degree')} value={e.degree} onChange={(v) => update((p) => void (p.education[i].degree = v))} />
                <Field label={t('profile.institution')} value={e.institution ?? ''} onChange={(v) => update((p) => void (p.education[i].institution = v || null))} />
                <div className="flex pb-1.5">
                  <Evidence span={e.span} quote={e.evidence} onEvidence={setSpan} />
                  <RemoveButton onClick={() => update((p) => void p.education.splice(i, 1))} />
                </div>
              </div>
            ))}
          </EditSection>
          <EditSection title={t('profile.skills')}>
            <ul className="flex flex-wrap gap-2">
              {profile.skills.map((s, i) => (
                <li key={i} className="flex items-center gap-1 rounded-full border border-border bg-surface-2 py-0.5 pe-1 ps-1">
                  <input
                    aria-label={t('profile.skill')}
                    value={s.name}
                    size={Math.max(4, s.name.length)}
                    onChange={(ev) => update((p) => void (p.skills[i].name = ev.target.value))}
                    className="bg-transparent px-1 text-xs"
                    dir="auto"
                  />
                  <Evidence span={s.span} quote={s.evidence} onEvidence={setSpan} />
                  <RemoveButton onClick={() => update((p) => void p.skills.splice(i, 1))} />
                </li>
              ))}
              <li>
                <button
                  type="button"
                  onClick={() =>
                    update((p) => void p.skills.push({ name: '', category: 'hard', evidence: '', span: null, last_used_year: null }))
                  }
                  className="inline-flex items-center gap-1 rounded-full border border-dashed border-border px-2.5 py-1 text-xs text-muted"
                >
                  <Plus className="size-3" aria-hidden />
                  {t('profile.skill')}
                </button>
              </li>
            </ul>
          </EditSection>
          <EditSection title={t('profile.languages')}>
            {profile.languages.map((l, i) => (
              <div key={i} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
                <Field label={t('profile.language')} value={l.language} onChange={(v) => update((p) => void (p.languages[i].language = v))} />
                <Field label={t('profile.level')} value={l.level_as_written ?? ''} onChange={(v) => update((p) => void (p.languages[i].level_as_written = v || null))} />
                <div className="flex pb-1.5">
                  <Evidence span={l.span} quote={l.evidence} onEvidence={setSpan} />
                  <RemoveButton onClick={() => update((p) => void p.languages.splice(i, 1))} />
                </div>
              </div>
            ))}
          </EditSection>
        </div>
        <div className="mt-4 space-y-2 border-t border-border pt-4">
          {edited && <p className="text-xs text-muted">{t('review.edited')}</p>}
          {(approve.isError || dismiss.isError) && <Alert>{describe(approve.error ?? dismiss.error)}</Alert>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => dismiss.mutate()} disabled={dismiss.isPending}>
              {t('review.dismiss')}
            </Button>
            <Button onClick={() => approve.mutate()} disabled={approve.isPending}>
              {edited ? t('review.saveEdits') : t('review.approve')}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  )
}

function DuplicateReview({ data }: { data: ReviewDetail }) {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const done = useAfterResolve()
  const resolve = useMutation({
    mutationFn: (action: 'merge' | 'keep_separate') => engine.resolveDuplicate(data.item.id, action),
    onSuccess: done,
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{t('review.duplicateTitle')}</h1>
          <div className="mt-1 flex gap-1.5">
            {data.item.reasons.map((x) => (
              <Badge key={x} tone="warn">
                {t(`reasons.${x}`)}
              </Badge>
            ))}
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => resolve.mutate('keep_separate')} disabled={resolve.isPending}>
            {t('review.keep')}
          </Button>
          <Button onClick={() => resolve.mutate('merge')} disabled={resolve.isPending}>
            {t('review.merge')}
          </Button>
        </div>
      </div>
      {resolve.isError && <Alert>{describe(resolve.error)}</Alert>}
      <div className="grid gap-5 xl:grid-cols-2">
        {[
          [t('review.thisOne'), data.this],
          [t('review.otherOne'), data.other],
        ].map(([label, c]) => (
          <CandidateColumn key={label as string} label={label as string} c={c as CandidateDetail | undefined} />
        ))}
      </div>
    </div>
  )
}

function CandidateColumn({ label, c }: { label: string; c?: CandidateDetail }) {
  const { t } = useI18n()
  if (!c) return null
  return (
    <Card>
      <CardHeader
        title={c.identity?.name ?? t('candidates.hidden', { id: shortId(c.candidate.id) })}
        description={label}
      />
      {c.identity && (
        <p className="mb-4 text-xs text-muted" dir="ltr">
          {[...c.identity.emails, ...c.identity.phones].join(' · ')}
        </p>
      )}
      {c.profile && <ProfileView profile={c.profile} fromCv={c.versions[0]?.origin !== 'manual'} />}
    </Card>
  )
}

function EditSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Field({
  label,
  value,
  onChange,
  ltr,
  disabled,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  ltr?: boolean
  disabled?: boolean
}) {
  return (
    <label className="block space-y-1 text-xs">
      <span className="text-muted">{label}</span>
      <input
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        dir={ltr ? 'ltr' : 'auto'}
        className="w-full rounded-md border border-border bg-surface px-2.5 py-1.5 text-sm disabled:opacity-50"
      />
    </label>
  )
}

function RemoveButton({ onClick }: { onClick: () => void }) {
  const { t } = useI18n()
  return (
    <button type="button" onClick={onClick} aria-label={t('common.remove')} className="rounded p-0.5 text-muted hover:bg-surface-2 hover:text-danger">
      <X className="size-3.5" aria-hidden />
    </button>
  )
}
