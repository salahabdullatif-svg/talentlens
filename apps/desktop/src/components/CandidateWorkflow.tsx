import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlarmClock, Check, Mail, MoveRight, Pencil, Star, Trash2, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import type { Application, Note, TimelineEvent } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { EmailComposer } from './EmailComposer'
import { MoveDialog } from './MoveDialog'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'

export function CandidateWorkflow({ candidateId, name }: { candidateId: string; name: string }) {
  return (
    <div className="space-y-5">
      <Applications candidateId={candidateId} name={name} />
      <Notes candidateId={candidateId} />
      <Reminders candidateId={candidateId} />
      <Emails candidateId={candidateId} />
      <Timeline candidateId={candidateId} />
    </div>
  )
}

function useApplications(candidateId: string) {
  const engine = useEngine()
  return useQuery({ queryKey: ['applications', candidateId], queryFn: () => engine.applications(candidateId) })
}

function Applications({ candidateId, name }: { candidateId: string; name: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const apps = useApplications(candidateId)
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: engine.jobs })
  const [moving, setMoving] = useState<Application | null>(null)
  const [jobId, setJobId] = useState('')
  const inIds = new Set((apps.data?.items ?? []).map((a) => a.job_id))
  const choices = (jobs.data?.items ?? []).filter((j) => j.status === 'open' && !inIds.has(j.id))
  const add = useMutation({
    mutationFn: () => engine.addToPipeline(jobId || choices[0].id, [candidateId], 'manual'),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['applications', candidateId] })
      qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
      setJobId('')
    },
  })
  return (
    <Card>
      <CardHeader title={t('workflow.applications')} />
      {(apps.data?.items ?? []).length === 0 ? (
        <p className="text-sm text-muted">{t('workflow.noApplications')}</p>
      ) : (
        <ul className="space-y-2 text-sm" data-testid="applications">
          {apps.data!.items.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2.5">
              <Link to={`/pipeline?job=${a.job_id}`} className="font-medium hover:underline" dir="auto">
                {a.title}
              </Link>
              <Badge tone="accent">{t(`pipeline.stages.${a.stage}`)}</Badge>
              <span className="text-xs text-muted" dir="ltr">
                {fmtDateTime(a.updated_at)}
              </span>
              <button onClick={() => setMoving(a)} className="ms-auto inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
                <MoveRight className="size-3.5 rtl:-scale-x-100" aria-hidden />
                {t('pipeline.move')}
              </button>
            </li>
          ))}
        </ul>
      )}
      {choices.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select
            aria-label={t('workflow.addTo')}
            value={jobId || choices[0].id}
            onChange={(e) => setJobId(e.target.value)}
            className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
            dir="auto"
          >
            {choices.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>
          <Button variant="secondary" onClick={() => add.mutate()} disabled={add.isPending}>
            {t('workflow.addTo')}
          </Button>
        </div>
      )}
      {add.isError && <Alert>{describe(add.error)}</Alert>}
      {moving && (
        <MoveDialog
          appId={moving.id}
          name={name}
          from={moving.stage}
          jobId={moving.job_id}
          candidateId={candidateId}
          onClose={() => setMoving(null)}
        />
      )}
    </Card>
  )
}

function Stars({ value }: { value: number | null }) {
  if (value == null) return null
  return (
    <span className="inline-flex items-center gap-0.5 text-warn" aria-label={`${value}/5`}>
      {Array.from({ length: value }, (_, i) => (
        <Star key={i} className="size-3 fill-current" aria-hidden />
      ))}
    </span>
  )
}

function Notes({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const notes = useQuery({ queryKey: ['notes', candidateId], queryFn: () => engine.notes(candidateId) })
  const apps = useApplications(candidateId)
  const [body, setBody] = useState('')
  const [rating, setRating] = useState<number | null>(null)
  const [jobId, setJobId] = useState<string>('')
  const [editing, setEditing] = useState<Note | null>(null)
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['notes', candidateId] })
    qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
  }
  const save = useMutation({
    mutationFn: () =>
      editing
        ? engine.editNote(editing.id, body.trim(), rating)
        : engine.addNote(candidateId, body.trim(), rating, jobId || null),
    onSuccess: () => {
      setBody('')
      setRating(null)
      setEditing(null)
      refresh()
    },
  })
  const remove = useMutation({ mutationFn: (id: string) => engine.deleteNote(id), onSuccess: refresh })
  return (
    <Card>
      <CardHeader title={t('workflow.notes')} />
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (body.trim()) save.mutate()
        }}
      >
        <textarea
          aria-label={t('workflow.notes')}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder={t('workflow.notePlaceholder')}
          rows={3}
          dir="auto"
          className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
        />
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('workflow.rating')}
            value={rating ?? ''}
            onChange={(e) => setRating(e.target.value ? Number(e.target.value) : null)}
            className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
          >
            <option value="">{t('workflow.noRating')}</option>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {'★'.repeat(n)}
              </option>
            ))}
          </select>
          {!editing && (
            <select
              aria-label={t('workflow.forJob')}
              value={jobId}
              onChange={(e) => setJobId(e.target.value)}
              className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
              dir="auto"
            >
              <option value="">{t('workflow.anyJob')}</option>
              {(apps.data?.items ?? []).map((a) => (
                <option key={a.job_id} value={a.job_id}>
                  {a.title}
                </option>
              ))}
            </select>
          )}
          <Button type="submit" disabled={!body.trim() || save.isPending}>
            {editing ? t('common.save') : t('workflow.addNote')}
          </Button>
        </div>
      </form>
      {save.isError && <Alert>{describe(save.error)}</Alert>}
      <ul className="mt-4 space-y-2 text-sm" data-testid="notes">
        {(notes.data?.items ?? []).length === 0 && <li className="text-muted">{t('workflow.noNotes')}</li>}
        {(notes.data?.items ?? []).map((n) => (
          <li key={n.id} className="rounded-md border border-border p-2.5">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <Stars value={n.rating} />
              {n.title && <Badge>{n.title}</Badge>}
              <span dir="ltr">{fmtDateTime(n.created_at)}</span>
              <span className="ms-auto flex gap-1">
                <button
                  aria-label={t('workflow.edit')}
                  onClick={() => {
                    setEditing(n)
                    setBody(n.body)
                    setRating(n.rating)
                  }}
                  className="rounded p-1 hover:bg-surface-2"
                >
                  <Pencil className="size-3.5" aria-hidden />
                </button>
                <button aria-label={t('workflow.delete')} onClick={() => remove.mutate(n.id)} className="rounded p-1 hover:bg-surface-2">
                  <Trash2 className="size-3.5" aria-hidden />
                </button>
              </span>
            </div>
            <p className="mt-1 whitespace-pre-wrap" dir="auto">
              {n.body}
            </p>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Reminders({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const list = useQuery({ queryKey: ['reminders', candidateId], queryFn: () => engine.candidateReminders(candidateId) })
  const [due, setDue] = useState('')
  const [text, setText] = useState('')
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['reminders', candidateId] })
    qc.invalidateQueries({ queryKey: ['reminders'] })
    qc.invalidateQueries({ queryKey: ['pipeline-health'] })
    qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
  }
  const add = useMutation({
    mutationFn: () => engine.addReminder(candidateId, due, text.trim(), null),
    onSuccess: () => {
      setText('')
      setDue('')
      refresh()
    },
  })
  const done = useMutation({ mutationFn: (r: { id: string; done: boolean }) => engine.reminderDone(r.id, r.done), onSuccess: refresh })
  const remove = useMutation({ mutationFn: (id: string) => engine.deleteReminder(id), onSuccess: refresh })
  const [now] = useState(() => new Date().toISOString().slice(0, 16))
  return (
    <Card>
      <CardHeader title={t('workflow.reminders')} />
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (due && text.trim()) add.mutate()
        }}
      >
        <label className="space-y-1 text-sm">
          <span className="block font-medium">{t('workflow.due')}</span>
          <input
            type="datetime-local"
            value={due}
            onChange={(e) => setDue(e.target.value)}
            className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
            dir="ltr"
          />
        </label>
        <label className="min-w-48 flex-1 space-y-1 text-sm">
          <span className="block font-medium">{t('workflow.reminderText')}</span>
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="w-full rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
            dir="auto"
          />
        </label>
        <Button type="submit" disabled={!due || !text.trim() || add.isPending}>
          <AlarmClock className="size-4" aria-hidden />
          {t('workflow.addReminder')}
        </Button>
      </form>
      {add.isError && <Alert>{describe(add.error)}</Alert>}
      <ul className="mt-4 space-y-2 text-sm" data-testid="reminders">
        {(list.data?.items ?? []).length === 0 && <li className="text-muted">{t('workflow.noReminders')}</li>}
        {(list.data?.items ?? []).map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2.5">
            <span className={r.done_at ? 'text-muted line-through' : ''} dir="auto">
              {r.text}
            </span>
            <span className="text-xs text-muted" dir="ltr">
              {r.due_at.replace('T', ' ').slice(0, 16)}
            </span>
            {!r.done_at && r.due_at < now && <Badge tone="warn">{t('workflow.overdue')}</Badge>}
            <span className="ms-auto flex gap-1">
              <button
                onClick={() => done.mutate({ id: r.id, done: !r.done_at })}
                aria-label={r.done_at ? t('workflow.reopen') : t('workflow.done')}
                className="rounded p-1 hover:bg-surface-2"
              >
                {r.done_at ? <Undo2 className="size-3.5" aria-hidden /> : <Check className="size-3.5" aria-hidden />}
              </button>
              <button aria-label={t('workflow.delete')} onClick={() => remove.mutate(r.id)} className="rounded p-1 hover:bg-surface-2">
                <Trash2 className="size-3.5" aria-hidden />
              </button>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Emails({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const emails = useQuery({ queryKey: ['emails', candidateId], queryFn: () => engine.emails(candidateId) })
  const apps = useApplications(candidateId)
  const [open, setOpen] = useState(false)
  return (
    <Card>
      <CardHeader
        title={t('workflow.emails')}
        action={
          <Button variant="secondary" onClick={() => setOpen(true)}>
            <Mail className="size-4" aria-hidden />
            {t('workflow.compose')}
          </Button>
        }
      />
      <ul className="space-y-2 text-sm" data-testid="emails">
        {(emails.data?.items ?? []).length === 0 && <li className="text-muted">{t('workflow.noEmails')}</li>}
        {(emails.data?.items ?? []).map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2.5">
            <span dir="auto">{m.subject}</span>
            <Badge tone={m.status === 'sent' || m.status === 'copied' ? 'ok' : m.status === 'failed' ? 'danger' : 'neutral'}>
              {t(`workflow.emailStatus.${m.status}`)}
            </Badge>
            <span className="ms-auto text-xs text-muted" dir="ltr">
              {fmtDateTime(m.sent_at ?? m.created_at)}
            </span>
          </li>
        ))}
      </ul>
      {open && (
        <EmailComposer candidateId={candidateId} jobId={apps.data?.items[0]?.job_id ?? null} onClose={() => setOpen(false)} />
      )}
    </Card>
  )
}

function eventText(e: TimelineEvent, t: (k: string, v?: Record<string, string | number>) => string): string {
  const job = e.job ?? '—'
  switch (e.kind) {
    case 'stage':
      return e.from
        ? `${t('workflow.events.stage', { job, from: t(`pipeline.stages.${e.from}`), to: t(`pipeline.stages.${e.to}`) })}${
            e.reason && !e.reason.startsWith('source:') ? ` — ${e.reason}` : ''
          }`
        : t('workflow.events.stageNew', { job })
    case 'match':
      return t('workflow.events.match', { job, score: Math.round(e.score ?? 0), tier: t(`match.tier.${e.tier}`) })
    case 'kit':
      return t('workflow.events.kit', { job })
    case 'note':
      return `${t('workflow.events.note')}: ${e.detail ?? ''}`
    case 'reminder':
      return t('workflow.events.reminder', { detail: e.detail ?? '' })
    case 'email':
      return `${t('workflow.events.email', { detail: e.detail ?? '' })} · ${t(`workflow.emailStatus.${e.status}`)}`
    case 'document':
      return t('workflow.events.document', { detail: e.detail ?? '' })
    default:
      return t('workflow.events.created')
  }
}

function Timeline({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const tl = useQuery({ queryKey: ['timeline', candidateId], queryFn: () => engine.timeline(candidateId) })
  return (
    <Card>
      <CardHeader title={t('workflow.timeline')} />
      <ol className="relative space-y-3 border-s border-border ps-4 text-sm" data-testid="timeline">
        {(tl.data?.items ?? []).map((e, i) => (
          <li key={i}>
            <span className="absolute -start-1.5 mt-1.5 size-3 rounded-full border border-border bg-surface" aria-hidden />
            <p dir="auto">{eventText(e, t)}</p>
            <p className="text-xs text-muted" dir="ltr">
              {fmtDateTime(e.at)}
            </p>
          </li>
        ))}
      </ol>
    </Card>
  )
}
