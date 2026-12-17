import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Send } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import type { EmailKind, EmailMessage } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Button } from './ui/button'
import { Dialog } from './ui/dialog'
import { Alert, SelectField, TextField } from './ui/field'

/** Draft from a template (filled in locally), edit, then approve: nothing leaves the app
 *  without the approval box ticked for this very message. */
export function EmailComposer({
  candidateId,
  jobId,
  kind,
  onClose,
}: {
  candidateId: string
  jobId: string | null
  kind?: EmailKind
  onClose: () => void
}) {
  const { t, lang } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const templates = useQuery({ queryKey: ['email-templates'], queryFn: engine.emailTemplates })
  const status = useQuery({ queryKey: ['mail-status'], queryFn: engine.mailStatus })
  const [language, setLanguage] = useState<'ar' | 'en'>(lang === 'ar' ? 'ar' : 'en')
  const choices = (templates.data?.items ?? []).filter((x) => x.language === language)
  const [templateId, setTemplateId] = useState<string>('')
  const template =
    choices.find((x) => x.id === templateId) ?? choices.find((x) => x.kind === kind) ?? choices[0]
  const [values, setValues] = useState<Record<string, string>>({})
  const [msg, setMsg] = useState<EmailMessage | null>(null)
  const [edit, setEdit] = useState({ to_addr: '', subject: '', body: '' })
  const [approved, setApproved] = useState(false)
  const [copied, setCopied] = useState<boolean | null>(null)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['emails', candidateId] })
    qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
  }
  const load = (m: EmailMessage) => {
    setMsg(m)
    setEdit({ to_addr: m.to_addr, subject: m.subject, body: m.body })
    setApproved(false)
    refresh()
  }
  const draft = useMutation({
    mutationFn: () =>
      engine.draftEmail({ candidate_id: candidateId, template_id: template!.id, job_id: jobId, values }),
    onSuccess: load,
  })
  const dirty = msg && (edit.to_addr !== msg.to_addr || edit.subject !== msg.subject || edit.body !== msg.body)
  const save = useMutation({ mutationFn: () => engine.editEmail(msg!.id, edit), onSuccess: load })
  const send = useMutation({
    mutationFn: async () => {
      const m = dirty ? await engine.editEmail(msg!.id, edit) : msg!
      return engine.sendEmail(m.id, approved)
    },
    onSuccess: (m) => {
      setMsg(m)
      refresh()
    },
  })
  const copy = useMutation({
    mutationFn: async () => {
      const m = dirty ? await engine.editEmail(msg!.id, edit) : msg!
      const done = await engine.copiedEmail(m.id, approved)
      const text = `${t('email.to')}: ${done.to_addr}\n${t('email.subject')}: ${done.subject}\n\n${done.body}`
      setCopied(await navigator.clipboard?.writeText(text).then(() => true, () => false) ?? false)
      return done
    },
    onSuccess: (m) => {
      setMsg(m)
      refresh()
    },
  })
  const discard = useMutation({
    mutationFn: () => engine.discardEmail(msg!.id),
    onSuccess: () => {
      refresh()
      onClose()
    },
  })
  const final = msg && !['draft', 'failed'].includes(msg.status)
  const unresolved = msg?.unresolved ?? []
  const needs = (v: string) => template?.variables.includes(v)

  return (
    <Dialog title={t('email.title')} onClose={onClose} closeLabel={t('pipeline.cancel')} className="max-w-2xl">
      {!msg ? (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (template) draft.mutate()
          }}
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <SelectField
              label={t('email.language')}
              value={language}
              onChange={(e) => {
                setLanguage(e.target.value as 'ar' | 'en')
                setTemplateId('')
              }}
              options={[
                { value: 'ar', label: 'العربية' },
                { value: 'en', label: 'English' },
              ]}
            />
            <SelectField
              className="sm:col-span-2"
              label={t('email.template')}
              value={template?.id ?? ''}
              onChange={(e) => setTemplateId(e.target.value)}
              options={choices.map((x) => ({
                value: x.id,
                label: x.kind === 'custom' ? x.name : t(`email.kinds.${x.kind}`),
              }))}
            />
          </div>
          {needs('interview_date') && (
            <TextField
              label={t('email.interviewDate')}
              value={values.interview_date ?? ''}
              onChange={(e) => setValues((v) => ({ ...v, interview_date: e.target.value }))}
            />
          )}
          {needs('interview_place') && (
            <TextField
              label={t('email.interviewPlace')}
              value={values.interview_place ?? ''}
              onChange={(e) => setValues((v) => ({ ...v, interview_place: e.target.value }))}
            />
          )}
          {draft.isError && <Alert>{describe(draft.error)}</Alert>}
          <p className="text-xs text-muted">{t('email.nothingSent')}</p>
          <div className="flex justify-end">
            <Button type="submit" disabled={!template || draft.isPending}>
              {t('email.createDraft')}
            </Button>
          </div>
        </form>
      ) : (
        <div className="space-y-3" dir={msg.language === 'ar' ? 'rtl' : 'ltr'}>
          <TextField
            label={t('email.to')}
            value={edit.to_addr}
            dir="ltr"
            disabled={!!final}
            onChange={(e) => setEdit((x) => ({ ...x, to_addr: e.target.value }))}
          />
          <TextField
            label={t('email.subject')}
            value={edit.subject}
            disabled={!!final}
            onChange={(e) => setEdit((x) => ({ ...x, subject: e.target.value }))}
          />
          <div className="space-y-1.5">
            <label htmlFor="email-body" className="block text-sm font-medium">
              {t('email.body')}
            </label>
            <textarea
              id="email-body"
              value={edit.body}
              disabled={!!final}
              onChange={(e) => setEdit((x) => ({ ...x, body: e.target.value }))}
              rows={10}
              className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm leading-relaxed"
            />
          </div>
          {final ? (
            <Alert tone={msg.status === 'failed' ? 'danger' : 'ok'}>
              {t(`workflow.emailStatus.${msg.status}`)}
              {msg.sent_at && ` · ${fmtDateTime(msg.sent_at)}`}
              {msg.status === 'copied' && copied !== null && ` · ${copied ? t('email.copied') : ''}`}
            </Alert>
          ) : (
            <>
              {unresolved.length > 0 && (
                <Alert tone="warn">{t('email.unresolved', { list: unresolved.map((u) => `{{${u}}}`).join(', ') })}</Alert>
              )}
              {dirty && (
                <Button variant="secondary" onClick={() => save.mutate()} disabled={save.isPending}>
                  {t('email.saveDraft')}
                </Button>
              )}
              {msg.status === 'failed' && <Alert>{t('errors.send_failed')}</Alert>}
              <label className="flex items-start gap-2 rounded-md border border-border bg-surface-2 p-3 text-sm">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={approved}
                  onChange={(e) => setApproved(e.target.checked)}
                />
                <span>{t('email.approve', { to: edit.to_addr || '—' })}</span>
              </label>
              {status.data && !status.data.ready && <p className="text-xs text-muted">{t('email.notConfigured')}</p>}
              {(send.isError || copy.isError || save.isError) && (
                <Alert>{describe(send.error ?? copy.error ?? save.error)}</Alert>
              )}
              <div className="flex flex-wrap justify-end gap-2">
                <Button variant="ghost" onClick={() => discard.mutate()} disabled={discard.isPending}>
                  {t('email.discard')}
                </Button>
                <Button
                  variant="secondary"
                  title={t('email.copyHint')}
                  disabled={!approved || unresolved.length > 0 || copy.isPending}
                  onClick={() => copy.mutate()}
                >
                  <Copy className="size-4" aria-hidden />
                  {t('email.copy')}
                </Button>
                <Button
                  disabled={!approved || unresolved.length > 0 || !status.data?.ready || send.isPending}
                  onClick={() => send.mutate()}
                >
                  <Send className="size-4 rtl:-scale-x-100" aria-hidden />
                  {t('email.send')}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </Dialog>
  )
}
