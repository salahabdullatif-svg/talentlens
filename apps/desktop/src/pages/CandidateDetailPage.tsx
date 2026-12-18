import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Eye, EyeOff, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { DocumentViewer } from '../components/DocumentViewer'
import { IntelligenceCardPanel } from '../components/IntelligenceCard'
import { CandidateJobs } from '../components/CandidateJobs'
import { CandidatePrivacyPanel } from '../components/CandidatePrivacy'
import { CandidateWorkflow } from '../components/CandidateWorkflow'
import { KitPanel } from '../components/KitPanel'
import { Memberships } from '../components/Memberships'
import { ProfileView } from '../components/ProfileView'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { confidenceTone, fmtDateTime, pct, shortId } from '../lib/format'
import type { SourceSpan } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

export function CandidateDetailPage() {
  const { id = '' } = useParams()
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const describe = useDescribeError()
  const detail = useQuery({ queryKey: ['candidate', id], queryFn: () => engine.candidate(id) })
  const [span, setSpan] = useState<SourceSpan | null>(null)
  const [docId, setDocId] = useState<string | null>(null)
  const [showProtected, setShowProtected] = useState(false)
  const [tab, setTab] = useState<'profile' | 'card' | 'workflow' | 'kit' | 'privacy'>('profile')

  const currentDoc = docId ?? detail.data?.versions[0]?.document_id ?? detail.data?.documents[0]?.id ?? null
  const doc = useQuery({
    queryKey: ['document', currentDoc],
    queryFn: () => engine.document(currentDoc!),
    enabled: !!currentDoc,
  })
  const erase = useMutation({
    mutationFn: () => engine.eraseCandidate(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['candidates'] })
      navigate('/candidates')
    },
  })

  if (detail.isError) return <div className="p-8"><Alert>{describe(detail.error)}</Alert></div>
  if (!detail.data) return <div className="p-8 text-sm text-muted">{t('common.loading')}</div>
  const { candidate, identity, profile, versions, documents, open_reviews } = detail.data
  const title = identity?.name ?? t('candidates.hidden', { id: shortId(candidate.id) })
  const fromCv = versions[0]?.origin !== 'manual'

  return (
    <div className="p-8">
      <Link to="/candidates" className="mb-4 inline-flex items-center gap-1 text-sm text-accent hover:underline">
        <ArrowLeft className="size-4 rtl:-scale-x-100" aria-hidden />
        {t('candidates.back')}
      </Link>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight" dir="auto">
            {title}
          </h1>
          <p className="mt-1 text-sm text-muted" dir="auto">
            {[profile?.headline, profile?.city, profile?.country].filter(Boolean).join(' · ')}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {fromCv ? (
              <Badge tone={confidenceTone(candidate.confidence)}>
                {t('candidates.confidence')} {pct(candidate.confidence)}
              </Badge>
            ) : (
              <Badge>{t('candidates.origin_manual')}</Badge>
            )}
            {open_reviews.map((r) => (
              <Link key={r.id} to={`/review/${r.id}`}>
                <Badge tone="warn">{r.reasons.map((x) => t(`reasons.${x}`)).join(' · ')}</Badge>
              </Link>
            ))}
          </div>
        </div>
        <Button
          variant="danger"
          onClick={() => window.confirm(t('candidates.eraseConfirm')) && erase.mutate()}
          disabled={erase.isPending}
        >
          <Trash2 className="size-4" aria-hidden />
          {t('candidates.erase')}
        </Button>
      </header>

      <div className="grid gap-5 xl:grid-cols-5">
        <div className="space-y-5 xl:col-span-3">
          <div className="flex gap-1 border-b border-border" role="tablist">
            {(['profile', 'card', 'workflow', 'kit', 'privacy'] as const).map((k) => (
              <button
                key={k}
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
                className={
                  tab === k
                    ? '-mb-px border-b-2 border-accent px-3 py-2 text-sm font-medium text-accent'
                    : 'px-3 py-2 text-sm text-muted hover:text-text'
                }
              >
                {t(`candidates.tabs.${k}`)}
              </button>
            ))}
          </div>
          {tab === 'privacy' ? (
            <CandidatePrivacyPanel candidateId={candidate.id} />
          ) : tab === 'workflow' ? (
            <CandidateWorkflow candidateId={candidate.id} name={title} />
          ) : tab === 'kit' ? (
            <KitPanel
              candidateId={candidate.id}
              onEvidence={(s) => {
                setDocId(versions[0]?.document_id ?? null)
                setSpan(s)
              }}
            />
          ) : tab === 'profile' ? (
            <Card>{profile ? <ProfileView profile={profile} fromCv={fromCv} onEvidence={(s) => setSpan(s)} /> : null}</Card>
          ) : (
            <Card>
              <IntelligenceCardPanel
                candidateId={candidate.id}
                onEvidence={(s) => {
                  setDocId(versions[0]?.document_id ?? null)
                  setSpan(s)
                }}
              />
            </Card>
          )}
          <Card>
            <CardHeader title={t('candidates.history')} />
            <ol className="space-y-3 text-sm" data-testid="versions">
              {versions.map((v) => (
                <li key={v.id} className="rounded-md border border-border p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">v{v.version}</span>
                    <Badge>{t(`candidates.origin_${v.origin}`)}</Badge>
                    {v.origin !== 'manual' && <Badge tone={confidenceTone(v.confidence)}>{pct(v.confidence)}</Badge>}
                    <span className="text-xs text-muted" dir="ltr">
                      {fmtDateTime(v.created_at)}
                      {v.model && ` · ${v.model} · prompt v${v.prompt_version}`}
                    </span>
                  </div>
                  {v.diff.length === 0 ? (
                    <p className="mt-1 text-xs text-muted">{t('candidates.noChanges')}</p>
                  ) : (
                    <ul className="mt-2 space-y-0.5 text-xs" dir="auto">
                      {v.diff.map((d, i) => (
                        <li key={i}>
                          <span className={d.change === 'added' ? 'text-ok' : d.change === 'removed' ? 'text-danger' : 'text-accent'}>
                            {d.change === 'added' ? '+' : d.change === 'removed' ? '−' : '~'}
                          </span>{' '}
                          {t(`profile.${d.field}`)}: {d.before && d.after ? `${d.before} → ${d.after}` : (d.after ?? d.before)}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          </Card>
        </div>
        <div className="space-y-5 xl:col-span-2">
          <Memberships candidateId={candidate.id} />
          <CandidateJobs candidateId={candidate.id} />
          <Card>
            <CardHeader title={t('candidates.contact')} />
            {identity ? (
              <dl className="space-y-1.5 text-sm" dir="auto">
                {[...identity.emails, ...identity.phones, ...identity.links].map((v) => (
                  <dd key={v} dir="ltr" className="text-start">
                    {v}
                  </dd>
                ))}
                {identity.address && <dd>{identity.address}</dd>}
                {Object.keys(identity.protected).length > 0 && (
                  <div className="mt-3 border-t border-border pt-3">
                    <button
                      onClick={() => setShowProtected((s) => !s)}
                      className="flex items-center gap-1.5 text-xs text-muted hover:text-text"
                    >
                      {showProtected ? <EyeOff className="size-3.5" aria-hidden /> : <Eye className="size-3.5" aria-hidden />}
                      {t('candidates.protected')} — {showProtected ? t('candidates.hideProtected') : t('candidates.showProtected')}
                    </button>
                    {showProtected && (
                      <ul className="mt-2 space-y-0.5 text-xs text-muted">
                        {Object.entries(identity.protected).map(([k, v]) => (
                          <li key={k}>
                            {t(`attrs.${k}`)}: {v}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </dl>
            ) : (
              <p className="text-sm text-muted">{t('candidates.blindOn')}</p>
            )}
          </Card>
          {documents.length > 0 && (
          <Card className="flex h-[70vh] flex-col">
            <CardHeader
              title={t('review.original')}
              action={
                documents.length > 1 ? (
                  <select
                    aria-label={t('candidates.files')}
                    value={currentDoc ?? ''}
                    onChange={(e) => {
                      setDocId(e.target.value)
                      setSpan(null)
                    }}
                    className="max-w-48 rounded border border-border bg-surface px-2 py-1 text-xs"
                  >
                    {documents.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.filename}
                      </option>
                    ))}
                  </select>
                ) : undefined
              }
            />
            {doc.data && <DocumentViewer doc={doc.data} highlight={span} />}
          </Card>
          )}
        </div>
      </div>
    </div>
  )
}
