import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Briefcase, FileUp, PenLine, Sparkles, Wand2 } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import { blankProfile, STATUS_TONE } from '../lib/jobs'
import type { JobDraft } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

type Mode = 'text' | 'title' | 'file' | 'blank'

export function JobsPage() {
  const { t, lang } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const describe = useDescribeError()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  const [mode, setMode] = useState<Mode>('text')
  const [text, setText] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
  const language = lang === 'ar' ? 'ar' : 'en'

  const openDraft = (d: JobDraft) => navigate('/jobs/new', { state: { draft: d } })
  const draft = useMutation({
    mutationFn: async () => {
      if (mode === 'file') {
        const f = fileRef.current?.files?.[0]
        if (!f) throw new Error('no file')
        return engine.draftJobFile(f, language)
      }
      return engine.draftJob(text, mode === 'title' ? 'title' : 'text', language)
    },
    onSuccess: openDraft,
  })
  const samples = useMutation({
    mutationFn: engine.loadSampleJobs,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['jobs'] }),
  })

  const aiJobs = useMutation({
    mutationFn: engine.loadAiJobTemplates,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['jobs'] }),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (mode === 'blank') {
      openDraft({ profile: { ...blankProfile(text.trim()), language }, warnings: [], ignored: [], unmapped: [], origin: 'manual' })
      return
    }
    draft.mutate()
  }

  const modes: { key: Mode; icon: typeof Wand2 }[] = [
    { key: 'text', icon: Wand2 },
    { key: 'title', icon: Sparkles },
    { key: 'file', icon: FileUp },
    { key: 'blank', icon: PenLine },
  ]

  return (
    <div className="p-8">
      <PageHeader title={t('nav.jobs')} subtitle={t('jobs.subtitle')} />
      <div className="grid gap-6 lg:grid-cols-[1fr_24rem]">
        <Card>
          <CardHeader
            title={t('jobs.list')}
            action={
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="secondary"
                  onClick={() => aiJobs.mutate()}
                  disabled={aiJobs.isPending}
                  title={t('jobs.loadAiTemplatesHint')}
                  data-testid="load-ai-jobs"
                >
                  {t('jobs.loadAiTemplates')}
                </Button>
                <Button variant="secondary" onClick={() => samples.mutate()} disabled={samples.isPending}>
                  {t('jobs.loadSamples')}
                </Button>
              </div>
            }
          />
          {samples.isError && <Alert>{describe(samples.error)}</Alert>}
          {aiJobs.isError && <Alert>{describe(aiJobs.error)}</Alert>}
          {aiJobs.isSuccess && (
            <p className="mb-2 text-sm text-muted" role="status">
              {t('jobs.templatesAdded', { n: aiJobs.data.created.length })}
            </p>
          )}
          {jobs.isError && <Alert>{describe(jobs.error)}</Alert>}
          {jobs.data && jobs.data.items.length === 0 && (
            <div className="flex flex-col items-center py-12 text-center text-sm text-muted">
              <Briefcase className="mb-3 size-8" aria-hidden />
              {t('jobs.none')}
            </div>
          )}
          <ul className="divide-y divide-border" aria-label={t('jobs.list')}>
            {jobs.data?.items.map((j) => (
              <li key={j.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <Link to={`/jobs/${j.id}`} className="font-medium text-accent hover:underline" dir="auto">
                    {j.title}
                  </Link>
                  <p className="text-xs text-muted">
                    {t('jobs.version', { n: j.version })} · {t(`jobs.origin.${j.origin}`)} · {fmtDateTime(j.updated_at)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {j.warnings > 0 && (
                    <Badge tone="warn">
                      <AlertTriangle className="size-3" aria-hidden />
                      {t('jobs.warningsCount', { n: j.warnings })}
                    </Badge>
                  )}
                  <Badge tone={STATUS_TONE[j.status]}>{t(`jobs.status.${j.status}`)}</Badge>
                  <Link to={`/jobs/${j.id}?tab=matching`} className="text-sm text-accent hover:underline">
                    {t('jobs.match')}
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <CardHeader title={t('jobs.new')} description={t('jobs.newHint')} />
          <div role="tablist" className="mb-4 grid grid-cols-2 gap-1 rounded-md bg-surface-2 p-1 text-sm">
            {modes.map((m) => (
              <button
                key={m.key}
                role="tab"
                type="button"
                aria-selected={mode === m.key}
                onClick={() => setMode(m.key)}
                className={cn('flex items-center justify-center gap-1.5 rounded px-2 py-1.5', mode === m.key ? 'bg-surface font-medium shadow-sm' : 'text-muted')}
              >
                <m.icon className="size-4" aria-hidden />
                {t(`jobs.mode.${m.key}`)}
              </button>
            ))}
          </div>
          <form onSubmit={submit} className="space-y-3">
            {mode === 'file' ? (
              <input ref={fileRef} type="file" accept=".pdf,.docx,.doc,.txt,.rtf,.odt" aria-label={t('jobs.mode.file')} className="block w-full text-sm" />
            ) : mode === 'text' ? (
              <textarea
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={8}
                dir="auto"
                aria-label={t('jobs.mode.text')}
                placeholder={t('jobs.textPlaceholder')}
                className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
              />
            ) : (
              <input
                value={text}
                onChange={(e) => setText(e.target.value)}
                dir="auto"
                aria-label={t('jobs.titleLabel')}
                placeholder={t('jobs.titlePlaceholder')}
                className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
              />
            )}
            <p className="text-xs text-muted">{mode === 'blank' ? t('jobs.blankHint') : t('jobs.aiHint')}</p>
            {draft.isError && <Alert>{describe(draft.error)}</Alert>}
            <Button type="submit" className="w-full" disabled={draft.isPending || (mode !== 'file' && mode !== 'blank' && text.trim().length < 2)}>
              {draft.isPending ? t('jobs.drafting') : mode === 'blank' ? t('jobs.startBlank') : t('jobs.draft')}
            </Button>
          </form>
        </Card>
      </div>
    </div>
  )
}
