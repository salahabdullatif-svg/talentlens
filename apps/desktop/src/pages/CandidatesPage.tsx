import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Search, ShieldAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ImportCard, QueueCard } from '../components/ImportPanel'
import { busy, useQueueStats } from '../lib/queue'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Card, CardHeader } from '../components/ui/card'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { confidenceTone, fmtDateTime, pct, shortId, STATUS_TONE } from '../lib/format'

export function CandidatesPage() {
  const { t } = useI18n()
  return (
    <div className="space-y-5 p-8">
      <PageHeader title={t('candidates.title')} subtitle={t('candidates.subtitle')} />
      <div className="grid gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <ImportCard />
        </div>
        <QueueCard />
      </div>
      <CandidateList />
      <RecentDocuments />
    </div>
  )
}

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms)
    return () => clearTimeout(id)
  }, [value, ms])
  return v
}

function CandidateList() {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const queue = useQueueStats()
  const [q, setQ] = useState('')
  const query = useDebounced(q)
  const list = useQuery({
    queryKey: ['candidates', query, queue.data?.jobs.done ?? 0],
    queryFn: () => engine.candidates(query),
    placeholderData: keepPreviousData,
  })
  const items = list.data?.items ?? []
  return (
    <Card>
      <CardHeader
        title={`${t('candidates.title')} ${list.data ? `(${fmtNumber(list.data.total)})` : ''}`}
        action={
          <label className="relative block w-72 max-w-full">
            <Search className="pointer-events-none absolute start-2.5 top-2.5 size-4 text-muted" aria-hidden />
            <input
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t('candidates.search')}
              aria-label={t('candidates.search')}
              className="w-full rounded-md border border-border bg-surface py-2 pe-3 ps-8 text-sm"
            />
          </label>
        }
      />
      {items.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted">{t('candidates.empty')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="candidate-table">
            <thead>
              <tr className="border-b border-border text-xs text-muted">
                <th className="py-2 text-start font-medium">{t('candidates.title')}</th>
                <th className="py-2 text-start font-medium">{t('candidates.experience')}</th>
                <th className="py-2 text-start font-medium">{t('documents.language')}</th>
                <th className="py-2 text-start font-medium">{t('candidates.confidence')}</th>
                <th className="py-2 text-start font-medium">{t('candidates.updated')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => (
                <tr key={c.id} className="border-b border-border/60 hover:bg-surface-2/60">
                  <td className="py-2.5 pe-3">
                    <Link to={`/candidates/${c.id}`} className="font-medium text-accent hover:underline" dir="auto">
                      {c.name ?? t('candidates.hidden', { id: shortId(c.id) })}
                    </Link>
                    <div className="text-xs text-muted" dir="auto">
                      {[c.headline, c.city].filter(Boolean).join(' · ')}
                    </div>
                  </td>
                  <td className="py-2.5 pe-3">
                    {c.experience_months != null
                      ? t('candidates.years', { n: fmtNumber(c.experience_months / 12, { maximumFractionDigits: 1 }) })
                      : '—'}
                  </td>
                  <td className="py-2.5 pe-3 uppercase">{c.primary_language ?? '—'}</td>
                  <td className="py-2.5 pe-3">
                    <div className="flex items-center gap-1.5">
                      <Badge tone={confidenceTone(c.confidence)}>{pct(c.confidence)}</Badge>
                      {c.open_reviews > 0 && <Badge tone="warn">{t('candidates.reviews')}</Badge>}
                    </div>
                  </td>
                  <td className="py-2.5 text-xs text-muted" dir="ltr">
                    {fmtDateTime(c.updated_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

function RecentDocuments() {
  const { t, errorText, fmtNumber } = useI18n()
  const engine = useEngine()
  const queue = useQueueStats()
  const docs = useQuery({
    queryKey: ['documents', queue.data?.jobs, queue.data?.documents],
    queryFn: () => engine.documents(),
    placeholderData: keepPreviousData,
    refetchInterval: busy(queue.data) ? 2000 : false,
  })
  const items = docs.data?.items ?? []
  return (
    <Card>
      <CardHeader title={t('documents.title')} />
      {items.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted">{t('documents.empty')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="document-table">
            <thead>
              <tr className="border-b border-border text-xs text-muted">
                <th className="py-2 text-start font-medium">{t('documents.file')}</th>
                <th className="py-2 text-start font-medium">{t('documents.status')}</th>
                <th className="py-2 text-start font-medium">{t('documents.pages')}</th>
                <th className="py-2 text-start font-medium">{t('documents.source')}</th>
                <th className="py-2 text-start font-medium">{t('documents.added')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id} className="border-b border-border/60 align-top">
                  <td className="py-2 pe-3">
                    <span dir="auto" className="break-all">
                      {d.filename}
                    </span>
                    {d.error_code && d.status !== 'done' && (
                      <p className="text-xs text-muted">{errorText(d.error_code, d.error_message ?? d.error_code)}</p>
                    )}
                  </td>
                  <td className="py-2 pe-3">
                    <div className="flex flex-wrap gap-1">
                      <Badge tone={STATUS_TONE[d.status]}>{t(`docStatus.${d.status}`)}</Badge>
                      {d.ocr_used > 0 && <Badge>{t('documents.ocr')}</Badge>}
                      {d.findings_count > 0 && (
                        <Badge tone="danger">
                          <ShieldAlert className="size-3" aria-hidden />
                          {t('documents.flags')}
                        </Badge>
                      )}
                    </div>
                  </td>
                  <td className="py-2 pe-3">{d.page_count != null ? fmtNumber(d.page_count) : '—'}</td>
                  <td className="py-2 pe-3 text-xs text-muted" dir="auto">
                    {d.source_name ?? t('documents.upload')}
                  </td>
                  <td className="py-2 text-xs text-muted" dir="ltr">
                    {fmtDateTime(d.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
