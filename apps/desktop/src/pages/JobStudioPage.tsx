import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Download, FileText, Save, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { JobEditor } from '../components/JobEditor'
import { MatchPanel } from '../components/MatchPanel'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import { profileValid, STATUS_TONE } from '../lib/jobs'
import { taxIndex } from '../lib/search'
import type { JobDescription, JobDraft, JobProfile, JobStatus, ProxyWarning } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { atLeast, useMe } from '../lib/roles'
import { saveBlob } from '../lib/download'

type Tab = 'profile' | 'market' | 'matching' | 'description' | 'versions'

export function JobStudioPage() {
  const { id = 'new' } = useParams()
  const isNew = id === 'new'
  const { t, lang } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const describe = useDescribeError()
  const location = useLocation()
  const draft = (location.state as { draft?: JobDraft } | null)?.draft ?? null
  const [params, setParams] = useSearchParams()
  const tab = (isNew ? 'profile' : (params.get('tab') as Tab) ?? 'profile') as Tab
  const me = useMe()
  const viewer = me?.role === 'hiring_manager'

  const tax = useQuery({ queryKey: ['taxonomy'], queryFn: engine.taxonomy, staleTime: Infinity })
  const ix = useMemo(() => taxIndex(tax.data, lang), [tax.data, lang])
  const job = useQuery({ queryKey: ['job', id], queryFn: () => engine.job(id), enabled: !isNew })

  const [profile, setProfile] = useState<JobProfile | null>(draft?.profile ?? null)
  const [warnings, setWarnings] = useState<ProxyWarning[]>(draft?.warnings ?? [])
  // Load the saved version into the editor once per version (state derived during render).
  const [loaded, setLoaded] = useState<string | null>(null)
  if (job.data && loaded !== job.data.current_version_id) {
    setLoaded(job.data.current_version_id)
    setProfile(job.data.profile)
    setWarnings(job.data.warnings)
  }

  // Live proxy-bias warnings while editing (code only, nothing is stored).
  useEffect(() => {
    if (viewer || !profile || !profileValid(profile)) return
    const h = setTimeout(() => {
      engine.jobWarnings(profile).then((r) => setWarnings(r.warnings)).catch(() => {})
    }, 400)
    return () => clearTimeout(h)
  }, [profile, engine, viewer])

  const dirty = !!profile && (isNew || JSON.stringify(profile) !== JSON.stringify(job.data?.profile))
  const save = useMutation({
    mutationFn: () =>
      isNew ? engine.createJob(profile!, draft?.origin ?? 'manual', draft?.run_id ?? null) : engine.updateJob(id, profile!),
    onSuccess: (j) => {
      qc.invalidateQueries({ queryKey: ['jobs'] })
      qc.setQueryData(['job', j.id], j)
      qc.invalidateQueries({ queryKey: ['match-runs', j.id] })
      qc.invalidateQueries({ queryKey: ['market', j.id] })
      qc.invalidateQueries({ queryKey: ['job-versions', j.id] })
      if (isNew) navigate(`/jobs/${j.id}`, { replace: true })
    },
  })
  const status = useMutation({
    mutationFn: (s: JobStatus) => engine.setJobStatus(id, s),
    onSuccess: (j) => {
      qc.setQueryData(['job', id], j)
      qc.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
  const remove = useMutation({
    mutationFn: () => engine.deleteJob(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['jobs'] })
      navigate('/jobs')
    },
  })

  if (job.isError) return <div className="p-8"><Alert>{describe(job.error)}</Alert></div>
  if (!profile) {
    return (
      <div className="p-8 text-sm text-muted">
        {isNew ? <Link to="/jobs" className="text-accent">{t('jobs.back')}</Link> : t('common.loading')}
      </div>
    )
  }

  const tabs: Tab[] = ['profile', 'market', 'matching', 'description', 'versions']
  return (
    <div className="p-8">
      <Link to="/jobs" className="mb-4 inline-flex items-center gap-1 text-sm text-accent hover:underline">
        <ArrowLeft className="size-4 rtl:-scale-x-100" aria-hidden />
        {t('jobs.back')}
      </Link>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight" dir="auto">{profile.title || t('jobs.untitled')}</h1>
          <p className="mt-1 text-sm text-muted">
            {isNew ? t('jobs.unsaved') : t('jobs.version', { n: job.data?.version ?? 1 })}
          </p>
        </div>
        {!viewer && <div className="flex flex-wrap items-center gap-2">
          {!isNew && job.data && (
            <>
              <Badge tone={STATUS_TONE[job.data.status]}>{t(`jobs.status.${job.data.status}`)}</Badge>
              <select
                aria-label={t('jobs.statusLabel')}
                className="rounded-md border border-border bg-surface px-2 py-2 text-sm"
                value={job.data.status}
                onChange={(e) => status.mutate(e.target.value as JobStatus)}
              >
                {(['draft', 'open', 'closed'] as JobStatus[]).map((s) => <option key={s} value={s}>{t(`jobs.status.${s}`)}</option>)}
              </select>
              <Button variant="ghost" aria-label={t('jobs.delete')} onClick={() => window.confirm(t('jobs.deleteConfirm')) && remove.mutate()}>
                <Trash2 className="size-4" aria-hidden />
              </Button>
            </>
          )}
          <Button onClick={() => save.mutate()} disabled={!dirty || !profileValid(profile) || save.isPending}>
            <Save className="size-4" aria-hidden />
            {isNew ? t('jobs.create') : t('jobs.saveVersion')}
          </Button>
        </div>}
        {viewer && job.data && <Badge tone={STATUS_TONE[job.data.status]}>{t(`jobs.status.${job.data.status}`)}</Badge>}
      </header>

      {save.isError && <div className="mb-4"><Alert>{describe(save.error)}</Alert></div>}
      {save.data?.changed && <div className="mb-4"><Alert tone="ok">{t('jobs.savedRescore')}</Alert></div>}
      {draft && isNew && (draft.ignored.length > 0 || draft.unmapped.length > 0) && (
        <div className="mb-4 space-y-2">
          {draft.ignored.length > 0 && <Alert tone="warn">{t('jobs.ignored', { words: draft.ignored.join('، ') })}</Alert>}
          {draft.unmapped.length > 0 && <Alert tone="warn">{t('jobs.unmapped', { words: draft.unmapped.join('، ') })}</Alert>}
        </div>
      )}

      {!isNew && (
        <div role="tablist" className="mb-6 flex flex-wrap gap-1 border-b border-border">
          {tabs.map((k) => (
            <button
              key={k}
              role="tab"
              aria-selected={tab === k}
              onClick={() => setParams({ tab: k }, { replace: true })}
              className={cn('-mb-px border-b-2 px-4 py-2 text-sm', tab === k ? 'border-accent font-medium text-text' : 'border-transparent text-muted hover:text-text')}
            >
              {t(`jobs.tab.${k}`)}
            </button>
          ))}
        </div>
      )}

      {tab === 'profile' && !isNew && me?.accounts && atLeast(me.role, 'hr_manager') && <AssigneesCard jobId={id} />}
      {tab === 'profile' && <JobEditor profile={profile} onChange={setProfile} warnings={warnings} ix={ix} />}
      {tab === 'market' && !isNew && <MarketPanel jobId={id} dirty={dirty} />}
      {tab === 'matching' && !isNew && (
        dirty ? <Alert tone="warn">{t('jobs.saveFirst')}</Alert> : <MatchPanel jobId={id} profile={job.data!.profile} ix={ix} />
      )}
      {tab === 'description' && !isNew && <DescriptionPanel jobId={id} description={job.data?.description ?? null} />}
      {tab === 'versions' && !isNew && <VersionsPanel jobId={id} />}
    </div>
  )
}

function MarketPanel({ jobId, dirty }: { jobId: string; dirty: boolean }) {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribeError()
  const m = useQuery({ queryKey: ['market', jobId], queryFn: () => engine.market(jobId) })
  if (m.isError) return <Alert>{describe(m.error)}</Alert>
  if (!m.data) return <p className="text-sm text-muted">{t('common.loading')}</p>
  const d = m.data
  return (
    <Card>
      <CardHeader title={t('market.title')} description={t('market.hint')} />
      {dirty && <div className="mb-3"><Alert tone="warn">{t('market.savedOnly')}</Alert></div>}
      <p className="text-lg" data-testid="market-headline">
        {t('market.headline', { meet: d.meet_all, pool: d.pool })}
      </p>
      {d.suggestion && (
        <p className="mt-2 text-sm text-accent">
          {t('market.suggestion', { label: d.suggestion.label, total: d.suggestion.relaxed_total })}
        </p>
      )}
      {d.softer.map((s) => (
        <p key={s.criterion_id} className="mt-1 text-sm text-muted">
          {t('market.softerYears', { from: s.from, to: s.to, total: s.total })}
        </p>
      ))}
      <table className="mt-4 w-full text-sm">
        <thead>
          <tr className="text-xs text-muted">
            <th className="py-1 text-start font-medium">{t('market.mustHave')}</th>
            <th className="py-1 text-start font-medium">{t('market.meet')}</th>
            <th className="py-1 text-start font-medium">{t('market.ifRelaxed')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {d.must_haves.map((x) => (
            <tr key={x.criterion_id}>
              <td className="py-2" dir="auto">{x.label}</td>
              <td className="py-2 tabular-nums">{x.meet}</td>
              <td className="py-2 tabular-nums">{x.relaxed_total}{x.gain > 0 && <span className="ms-1 text-ok">(+{x.gain})</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {d.unchecked.length > 0 && (
        <p className="mt-3 text-xs text-muted">{t('market.unchecked', { labels: d.unchecked.map((u) => u.label).join('، ') })}</p>
      )}
    </Card>
  )
}

function DescriptionPanel({ jobId, description }: { jobId: string; description: JobDescription | null }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const gen = useMutation({
    mutationFn: () => engine.generateDescription(jobId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['job', jobId] }),
  })
  const download = useMutation({
    mutationFn: async () => {
      saveBlob(await engine.descriptionDocx(jobId), 'job-description.docx')
    },
  })
  return (
    <Card>
      <CardHeader
        title={t('jd.title')}
        description={t('jd.hint')}
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => gen.mutate()} disabled={gen.isPending}>
              <FileText className="size-4" aria-hidden />
              {description ? t('jd.regenerate') : t('jd.generate')}
            </Button>
            {description && (
              <Button onClick={() => download.mutate()}>
                <Download className="size-4" aria-hidden />
                {t('jd.download')}
              </Button>
            )}
          </div>
        }
      />
      {gen.isError && <Alert>{describe(gen.error)}</Alert>}
      {description && (
        <div className="grid gap-6 md:grid-cols-2">
          {(['ar', 'en'] as const).map((l) => {
            const d = description[l]
            return (
              <article key={l} dir={l === 'ar' ? 'rtl' : 'ltr'} lang={l} className="space-y-2 text-sm">
                <h3 className="text-lg font-semibold">{d.title}</h3>
                <p>{d.summary}</p>
                <ul className="list-disc ps-5">{d.responsibilities.map((x, i) => <li key={i}>{x}</li>)}</ul>
                <ul className="list-disc ps-5 font-medium">{d.requirements.map((x, i) => <li key={i}>{x}</li>)}</ul>
                <ul className="list-disc ps-5 text-muted">{d.nice_to_have.map((x, i) => <li key={i}>{x}</li>)}</ul>
                <p>{d.closing}</p>
              </article>
            )
          })}
        </div>
      )}
    </Card>
  )
}

function VersionsPanel({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const v = useQuery({ queryKey: ['job-versions', jobId], queryFn: () => engine.jobVersions(jobId) })
  return (
    <Card>
      <CardHeader title={t('jobs.tab.versions')} />
      <ul className="divide-y divide-border text-sm">
        {v.data?.items.map((x) => (
          <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span>{t('jobs.version', { n: x.version })} · {fmtDateTime(x.created_at)}</span>
            <span className="text-xs text-muted">
              {x.profile.criteria.map((c) => `${c.label} ${c.weight}%`).join(' · ')}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

/** Who may view this job (hiring managers, view-only; M8). HR Manager and Admin only. */
function AssigneesCard({ jobId }: { jobId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const users = useQuery({ queryKey: ['users'], queryFn: engine.listUsers })
  const assigned = useQuery({ queryKey: ['assignees', jobId], queryFn: () => engine.jobAssignees(jobId) })
  const [shown, setShown] = useState<Set<string> | null>(null) // the choice while it is being saved
  const save = useMutation({
    mutationFn: (ids: string[]) => engine.setJobAssignees(jobId, ids),
    onSuccess: (r) => qc.setQueryData(['assignees', jobId], r),
    onSettled: () => setShown(null),
  })
  if (!users.data || !assigned.data) return null
  const managers = users.data.items.filter((u) => u.role === 'hiring_manager' && u.active)
  const chosen = shown ?? new Set(assigned.data.items.map((u) => u.id))
  const toggle = (id: string) => {
    const next = new Set(chosen)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setShown(next)
    save.mutate([...next])
  }
  return (
    <div className="mb-6">
      <Card>
        <CardHeader title={t('users.assignees')} description={t('users.assigneesHint')} />
        {managers.length === 0 ? (
          <p className="text-sm text-muted">{t('users.noHiringManagers')}</p>
        ) : (
          <div className="flex flex-wrap gap-4" data-testid="assignees">
            {managers.map((u) => (
              <label key={u.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={chosen.has(u.id)} onChange={() => toggle(u.id)} />
                {u.display_name}
              </label>
            ))}
          </div>
        )}
        {save.error && <div className="mt-3"><Alert>{describe(save.error)}</Alert></div>}
      </Card>
    </div>
  )
}
