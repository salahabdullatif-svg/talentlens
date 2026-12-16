import { AlertTriangle, Quote } from 'lucide-react'
import type { ReactNode } from 'react'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import type { CandidateProfile, SourceSpan } from '../lib/types'
import { Badge } from './ui/badge'

type OnEvidence = (span: SourceSpan | null, quote: string) => void

/** Read-only structured profile. Every item can reveal the CV line it came from.
 * `fromCv` is false for spreadsheet imports: there is no CV to locate evidence in. */
export function ProfileView({
  profile,
  onEvidence,
  fromCv = true,
}: {
  profile: CandidateProfile
  onEvidence?: OnEvidence
  fromCv?: boolean
}) {
  const { t } = useI18n()
  const p = profile
  const Evidence = fromCv ? EvidenceButton : NoEvidence
  return (
    <div className="space-y-6">
      <Metrics profile={p} />
      <Section title={t('profile.experiences')} count={p.experiences.length}>
        <ol className="space-y-3">
          {p.experiences.map((e, i) => (
            <li key={i} className="rounded-md border border-border p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-medium" dir="auto">
                    {e.title}
                  </p>
                  <p className="text-sm text-muted" dir="auto">
                    {[e.employer, e.city, e.country].filter(Boolean).join(' · ')}
                  </p>
                </div>
                <div className="flex items-center gap-2 text-xs text-muted">
                  <span dir="ltr">
                    {e.start_ym ?? e.start ?? '?'} – {e.is_current ? t('profile.present') : (e.end_ym ?? e.end ?? '?')}
                  </span>
                  {e.duration_months != null && <Badge>{t('profile.months', { n: e.duration_months })}</Badge>}
                  <Evidence span={e.span} quote={e.evidence} onEvidence={onEvidence} />
                </div>
              </div>
              {e.achievements.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 ps-5 text-sm" dir="auto">
                  {e.achievements.map((a, j) => (
                    <li key={j}>{a}</li>
                  ))}
                </ul>
              )}
              {e.responsibilities.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 ps-5 text-sm text-muted" dir="auto">
                  {e.responsibilities.map((a, j) => (
                    <li key={j}>{a}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </Section>
      <Section title={t('profile.education')} count={p.education.length}>
        <ul className="space-y-2">
          {p.education.map((e, i) => (
            <li key={i} className="flex items-start justify-between gap-2 text-sm">
              <span dir="auto">
                <span className="font-medium">{e.degree}</span>
                {e.institution && <span className="text-muted"> · {e.institution}</span>}
                {e.end && <span className="text-muted"> · {e.end}</span>}
              </span>
              <Evidence span={e.span} quote={e.evidence} onEvidence={onEvidence} />
            </li>
          ))}
        </ul>
      </Section>
      <Section title={t('profile.skills')} count={p.skills.length}>
        <ul className="flex flex-wrap gap-2">
          {p.skills.map((s, i) => (
            <li key={i}>
              <button
                type="button"
                onClick={() => onEvidence?.(s.span, s.evidence)}
                title={s.evidence}
                className={cn(
                  'inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs',
                  s.span || !fromCv ? 'border-border bg-surface-2' : 'border-warn/50 bg-warn/10 text-warn',
                )}
              >
                <span dir="auto">{s.name}</span>
                <span className="text-muted">· {t(`profile.${s.category}`)}</span>
                {s.last_used_year && <span className="text-muted">· {t('profile.lastUsed', { y: s.last_used_year })}</span>}
                {!s.span && fromCv && <AlertTriangle className="size-3" aria-label={t('profile.unverified')} />}
              </button>
            </li>
          ))}
        </ul>
      </Section>
      <Section title={t('profile.languages')} count={p.languages.length}>
        <ul className="flex flex-wrap gap-2 text-sm">
          {p.languages.map((l, i) => (
            <li key={i} className="flex items-center gap-1.5 rounded-md bg-surface-2 px-2.5 py-1">
              <span dir="auto">{l.language}</span>
              {(l.cefr || l.level_as_written) && <span className="text-muted">· {l.cefr ?? l.level_as_written}</span>}
              <Evidence span={l.span} quote={l.evidence} onEvidence={onEvidence} />
            </li>
          ))}
        </ul>
      </Section>
      {(['certifications', 'projects', 'awards', 'publications', 'volunteering'] as const).map((key) =>
        p[key].length ? (
          <Section key={key} title={t(`profile.${key}`)} count={p[key].length}>
            <ul className="space-y-1.5 text-sm">
              {p[key].map((x, i) => (
                <li key={i} className="flex items-start justify-between gap-2">
                  <span dir="auto">{'name' in x ? x.name : x.title}</span>
                  <Evidence span={x.span} quote={x.evidence} onEvidence={onEvidence} />
                </li>
              ))}
            </ul>
          </Section>
        ) : null,
      )}
      {p.notes.length > 0 && (
        <Section title={t('profile.notes')}>
          <ul className="list-disc space-y-0.5 ps-5 text-sm text-muted" dir="auto">
            {p.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  )
}

function Metrics({ profile }: { profile: CandidateProfile }) {
  const { t, fmtNumber } = useI18n()
  const d = profile.derived
  const years = (m: number) => t('candidates.years', { n: fmtNumber(m / 12, { maximumFractionDigits: 1 }) })
  return (
    <div className="rounded-md border border-border bg-surface-2 p-4" data-testid="metrics">
      <p className="mb-3 text-xs text-muted">{t('profile.metrics')}</p>
      <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
        <Metric label={t('profile.total')} value={years(d.total_experience_months)} />
        <Metric label={t('profile.roles')} value={fmtNumber(d.roles_count)} />
        <Metric label={t('profile.avgTenure')} value={d.average_tenure_months != null ? years(d.average_tenure_months) : '—'} />
        <Metric
          label={t('profile.progression')}
          value={d.progression_slope != null ? `${d.progression_slope > 0 ? '+' : ''}${fmtNumber(d.progression_slope, { maximumFractionDigits: 2 })}` : '—'}
        />
      </dl>
      {(d.gaps.length > 0 || d.overlaps > 0) && (
        <div className="mt-3 space-y-1 text-xs text-muted">
          {d.gaps.length > 0 && (
            <p>
              {t('profile.gaps')}:{' '}
              <span dir="ltr">{d.gaps.map((g) => `${g.start_ym} → ${g.end_ym} (${g.months})`).join(', ')}</span>
            </p>
          )}
          {d.overlaps > 0 && (
            <p>
              {t('profile.overlaps')}: {fmtNumber(d.overlaps)}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="font-semibold">{value}</dd>
    </div>
  )
}

function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
        {title}
        {count != null && <span className="text-xs font-normal text-muted">{count}</span>}
      </h3>
      {children}
    </section>
  )
}

function NoEvidence(): null {
  return null
}

export function EvidenceButton({ span, quote, onEvidence }: { span: SourceSpan | null; quote: string; onEvidence?: OnEvidence }) {
  const { t } = useI18n()
  return (
    <button
      type="button"
      onClick={() => onEvidence?.(span, quote)}
      title={span ? quote : `${t('profile.unverified')}: ${quote}`}
      aria-label={span ? t('profile.evidence') : t('profile.unverified')}
      className={cn('shrink-0 rounded p-0.5 hover:bg-surface-2', span ? 'text-muted' : 'text-warn')}
    >
      {span ? <Quote className="size-3.5" aria-hidden /> : <AlertTriangle className="size-3.5" aria-hidden />}
    </button>
  )
}
