import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, MessageSquarePlus, RefreshCw, Send, Trash2 } from 'lucide-react'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ReportError } from '../components/ReportError'
import { PageHeader } from '../components/Shell'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { Alert } from '../components/ui/field'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime, pct } from '../lib/format'
import type { AssistantMessage, AssistantRecord } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'

const MARKER = /\[([CJS]\d+)\]/g

function recordLink(r: AssistantRecord): string | null {
  if (r.kind === 'candidate' && r.candidate_id) return `/candidates/${r.candidate_id}`
  if (r.kind === 'job' && r.job_id) return `/jobs/${r.job_id}`
  return null
}

function recordName(r: AssistantRecord, t: (k: string) => string): string {
  return r.name ?? r.title ?? r.headline ?? t(`assistant.${r.kind}`)
}

/** The answer with each [C1]-style marker turned into a link to the record it cites. */
export function CitedText({ text, records }: { text: string; records: AssistantRecord[] }) {
  const { t } = useI18n()
  const byLabel = new Map(records.map((r) => [r.label, r]))
  const parts: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(MARKER)) {
    parts.push(text.slice(last, m.index))
    const rec = byLabel.get(m[1])
    const href = rec && recordLink(rec)
    parts.push(
      href ? (
        <Link
          key={m.index}
          to={href}
          title={recordName(rec!, t)}
          className="mx-0.5 rounded bg-accent/10 px-1 text-xs font-medium text-accent hover:underline"
          dir="ltr"
        >
          {m[1]}
        </Link>
      ) : (
        <span key={m.index} className="mx-0.5 rounded bg-surface-2 px-1 text-xs text-muted" dir="ltr">
          {m[1]}
        </span>
      ),
    )
    last = (m.index ?? 0) + m[0].length
  }
  parts.push(text.slice(last))
  return <>{parts.map((p, i) => <Fragment key={i}>{p}</Fragment>)}</>
}

function Answer({ m, onRegenerate, busy }: { m: AssistantMessage; onRegenerate: () => void; busy: boolean }) {
  const { t } = useI18n()
  const records = m.records ?? []
  const cited = new Set(m.cited ?? [])
  const shown = m.mode === 'retrieval_only' ? records : records.filter((r) => cited.has(r.label))
  return (
    <div className="space-y-3" data-testid="assistant-answer" data-mode={m.mode}>
      {m.mode === 'refused' && m.refusal && (
        <Badge tone="warn">{t(`assistant.refused.${m.refusal}`)}</Badge>
      )}
      {m.mode === 'retrieval_only' && (
        <Alert tone="warn">{t('assistant.retrievalOnly', { reason: t(`assistant.reasons.${m.reason ?? 'no_api_key'}`) })}</Alert>
      )}
      {m.answer && (
        <p className="whitespace-pre-wrap text-sm leading-relaxed" dir="auto">
          <CitedText text={m.answer} records={records} />
        </p>
      )}
      {m.uncited && m.mode === 'answer' && <Alert tone="warn">{t('assistant.uncited')}</Alert>}
      {(m.invalid_citations ?? []).length > 0 && (
        <p className="text-xs text-warn">{t('assistant.invalid', { list: m.invalid_citations!.join(', ') })}</p>
      )}
      {(m.dropped_quotes ?? 0) > 0 && <p className="text-xs text-warn">{t('assistant.dropped', { n: m.dropped_quotes! })}</p>}
      {(m.ignored ?? []).length > 0 && (
        <p className="text-xs text-muted">{t('assistant.ignored', { list: m.ignored!.join('، ') })}</p>
      )}
      {(m.citations ?? []).length > 0 && (
        <ul className="space-y-1 text-xs">
          {m.citations!.map((c, i) => (
            <li key={i} className="border-s-2 border-accent ps-2" dir="auto">
              <span className="font-medium" dir="ltr">
                [{c.record}]
              </span>{' '}
              “{c.quote}”
            </li>
          ))}
        </ul>
      )}
      {shown.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-muted">{t('assistant.sources')}</p>
          <ul className="flex flex-wrap gap-1.5" data-testid="assistant-sources">
            {shown.map((r) => {
              const href = recordLink(r)
              const body = (
                <>
                  <span dir="ltr">{r.label}</span> · <span dir="auto">{recordName(r, t)}</span>
                </>
              )
              return (
                <li key={r.label}>
                  {href ? (
                    <Link to={href} className="inline-flex rounded-full border border-border px-2 py-0.5 text-xs hover:border-accent">
                      {body}
                    </Link>
                  ) : (
                    <span className="inline-flex rounded-full border border-border px-2 py-0.5 text-xs text-muted">{body}</span>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3 border-t border-border pt-2 text-xs text-muted">
        {m.meta && (
          <span dir="ltr">
            {m.meta.model} · prompt v{m.meta.prompt_version} · {fmtDateTime(m.meta.at)}
          </span>
        )}
        {m.confidence != null && m.mode === 'answer' && <span>{t('assistant.confidence', { n: pct(m.confidence) })}</span>}
        {m.mode === 'answer' && (
          <button onClick={onRegenerate} disabled={busy} className="inline-flex items-center gap-1 text-accent hover:underline">
            <RefreshCw className="size-3" aria-hidden />
            {t('assistant.regenerate')}
          </button>
        )}
        {m.ai_run_id && <ReportError targetType="assistant" targetId={m.id} />}
      </div>
    </div>
  )
}

export function AssistantPage() {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [threadId, setThreadId] = useState<string | null>(null)
  const [question, setQuestion] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const threads = useQuery({ queryKey: ['assistant-threads'], queryFn: engine.assistantThreads })
  const thread = useQuery({
    queryKey: ['assistant-thread', threadId],
    queryFn: () => engine.assistantThread(threadId!),
    enabled: !!threadId,
  })
  const ask = useMutation({
    mutationFn: (v: { q: string; regenerate?: boolean }) => engine.ask(v.q, threadId, v.regenerate ?? false),
    onSuccess: (m) => {
      setQuestion('')
      setThreadId(m.thread_id)
      qc.invalidateQueries({ queryKey: ['assistant-thread', m.thread_id] })
      qc.invalidateQueries({ queryKey: ['assistant-threads'] })
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => engine.deleteThread(id),
    onSuccess: (_, id) => {
      if (id === threadId) setThreadId(null)
      qc.invalidateQueries({ queryKey: ['assistant-threads'] })
    },
  })
  const messages = threadId ? (thread.data?.items ?? []) : []
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [messages.length])
  const submit = (q: string) => {
    if (q.trim() && !ask.isPending) ask.mutate({ q: q.trim() })
  }

  return (
    <div className="p-8">
      <PageHeader title={t('assistant.title')} subtitle={t('assistant.subtitle')} />
      <div className="grid gap-5 lg:grid-cols-4">
        <Card className="lg:col-span-1">
          <Button variant="secondary" className="mb-3 w-full" onClick={() => setThreadId(null)}>
            <MessageSquarePlus className="size-4" aria-hidden />
            {t('assistant.newChat')}
          </Button>
          <p className="mb-2 text-xs font-medium text-muted">{t('assistant.history')}</p>
          <ul className="space-y-1 text-sm" data-testid="threads">
            {(threads.data?.items ?? []).length === 0 && <li className="text-xs text-muted">{t('assistant.noHistory')}</li>}
            {(threads.data?.items ?? []).map((th) => (
              <li key={th.thread_id} className="group flex items-center gap-1">
                <button
                  onClick={() => setThreadId(th.thread_id)}
                  className={`flex-1 truncate rounded px-2 py-1 text-start ${th.thread_id === threadId ? 'bg-accent/10 text-accent' : 'hover:bg-surface-2'}`}
                  dir="auto"
                >
                  {th.title ?? fmtDateTime(th.started_at)}
                </button>
                <button
                  aria-label={t('assistant.delete')}
                  onClick={() => remove.mutate(th.thread_id)}
                  className="rounded p-1 text-muted opacity-0 group-hover:opacity-100 focus:opacity-100"
                >
                  <Trash2 className="size-3.5" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <div className="space-y-4 lg:col-span-3">
          {messages.length === 0 && !ask.isPending && (
            <Card className="text-sm">
              <div className="mb-3 flex items-center gap-2 text-muted">
                <Bot className="size-5" aria-hidden />
                {t('assistant.examples')}
              </div>
              <ul className="space-y-2">
                {(['example1', 'example2', 'example3'] as const).map((k) => (
                  <li key={k}>
                    <button className="text-start text-accent hover:underline" onClick={() => submit(t(`assistant.${k}`))}>
                      {t(`assistant.${k}`)}
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <div className="space-y-4" data-testid="assistant-messages">
            {messages.map((m, i) =>
              m.role === 'user' ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[80%] rounded-lg bg-accent px-3 py-2 text-sm text-white" dir="auto">
                    {m.text}
                  </p>
                </div>
              ) : (
                <Card key={m.id}>
                  <Answer
                    m={m}
                    busy={ask.isPending}
                    onRegenerate={() => {
                      const q = [...messages.slice(0, i)].reverse().find((x) => x.role === 'user')?.text
                      if (q) ask.mutate({ q, regenerate: true })
                    }}
                  />
                </Card>
              ),
            )}
            {ask.isPending && <p className="text-sm text-muted" role="status">{t('assistant.thinking')}</p>}
            {ask.isError && <Alert>{describe(ask.error)}</Alert>}
            <div ref={end} />
          </div>
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              submit(question)
            }}
          >
            <textarea
              aria-label={t('assistant.ask')}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  submit(question)
                }
              }}
              placeholder={t('assistant.placeholder')}
              rows={2}
              dir="auto"
              className="flex-1 rounded-md border border-border bg-surface px-3 py-2 text-sm"
            />
            <Button type="submit" disabled={!question.trim() || ask.isPending}>
              <Send className="size-4 rtl:-scale-x-100" aria-hidden />
              {t('assistant.ask')}
            </Button>
          </form>
        </div>
      </div>
    </div>
  )
}
