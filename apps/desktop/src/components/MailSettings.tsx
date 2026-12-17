import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Mail, PlugZap, RotateCcw, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import type { EmailTemplate, MailSettings } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, SelectField, TextField } from './ui/field'

/** Outgoing mail: the fields are part of the settings draft (saved with the page); the password goes to the keychain. */
export function MailCard({ mail, onChange, dirty }: { mail: MailSettings; onChange: (m: MailSettings) => void; dirty: boolean }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const status = useQuery({ queryKey: ['mail-status'], queryFn: engine.mailStatus })
  const [password, setPassword] = useState('')
  const set = (patch: Partial<MailSettings>) => onChange({ ...mail, ...patch })
  const savePw = useMutation({
    mutationFn: () => engine.setSmtpPassword(password),
    onSuccess: (s) => {
      qc.setQueryData(['mail-status'], s)
      setPassword('')
    },
  })
  const removePw = useMutation({ mutationFn: engine.deleteSmtpPassword, onSuccess: (s) => qc.setQueryData(['mail-status'], s) })
  const test = useMutation({ mutationFn: engine.testMail })
  return (
    <Card id="mail" data-testid="mail-card">
      <CardHeader
        title={t('mail.title')}
        description={t('mail.description')}
        action={
          status.data &&
          (status.data.ready ? (
            <Badge tone="ok">{t('mail.ready')}</Badge>
          ) : (
            <Badge tone="warn">{t('mail.missing', { list: status.data.missing.join(', ') })}</Badge>
          ))
        }
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label={t('mail.company')} value={mail.company_name} dir="auto" onChange={(e) => set({ company_name: e.target.value })} />
        <TextField label={t('mail.sender')} value={mail.sender_name} dir="auto" onChange={(e) => set({ sender_name: e.target.value })} />
        <TextField label={t('mail.from')} type="email" value={mail.from_address} dir="ltr" onChange={(e) => set({ from_address: e.target.value })} />
        <TextField label={t('mail.username')} value={mail.smtp_username} dir="ltr" autoComplete="off" onChange={(e) => set({ smtp_username: e.target.value })} />
        <TextField label={t('mail.host')} value={mail.smtp_host} dir="ltr" onChange={(e) => set({ smtp_host: e.target.value })} />
        <div className="grid grid-cols-2 gap-3">
          <TextField label={t('mail.port')} type="number" min={1} max={65535} value={mail.smtp_port} dir="ltr"
            onChange={(e) => set({ smtp_port: Number(e.target.value) })} />
          <SelectField label={t('mail.security')} value={mail.smtp_security}
            onChange={(e) => set({ smtp_security: e.target.value as MailSettings['smtp_security'] })}
            options={(['starttls', 'ssl', 'none'] as const).map((v) => ({ value: v, label: t(`mail.securities.${v}`) }))} />
        </div>
      </div>
      <form
        className="mt-5 space-y-2 border-t border-border pt-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (password) savePw.mutate()
        }}
      >
        <p className="text-sm">
          <span className="font-medium">{t('mail.password')}: </span>
          <span className={status.data?.password_set ? 'text-ok' : 'text-muted'}>
            {status.data?.password_set ? t('mail.passwordSet') : t('mail.passwordMissing')}
          </span>
        </p>
        <div className="flex flex-wrap gap-2">
          <input
            type="password"
            aria-label={t('mail.password')}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="off"
            dir="ltr"
            className="min-w-56 flex-1 rounded-md border border-border bg-surface px-3 py-2 text-sm"
          />
          <Button type="submit" disabled={!password || savePw.isPending}>{t('mail.savePassword')}</Button>
          {status.data?.password_set && (
            <Button type="button" variant="secondary" onClick={() => removePw.mutate()}>{t('mail.removePassword')}</Button>
          )}
          <Button type="button" variant="secondary" onClick={() => test.mutate()} disabled={dirty || test.isPending}>
            <PlugZap className="size-4" aria-hidden />
            {t('mail.test')}
          </Button>
        </div>
        {(savePw.error || removePw.error) && <Alert>{describe(savePw.error ?? removePw.error)}</Alert>}
        {test.error && <Alert>{describe(test.error)}</Alert>}
        {test.isSuccess && <Alert tone="ok">{t('mail.testOk')}</Alert>}
      </form>
    </Card>
  )
}

export function TemplatesCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const list = useQuery({ queryKey: ['email-templates'], queryFn: engine.emailTemplates })
  const [edit, setEdit] = useState<(Partial<EmailTemplate> & { language: 'ar' | 'en' }) | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ['email-templates'] })
  const save = useMutation({
    mutationFn: () =>
      engine.saveTemplate({ name: edit!.name ?? '', subject: edit!.subject ?? '', body: edit!.body ?? '', language: edit!.language }, edit!.id),
    onSuccess: () => {
      setEdit(null)
      refresh()
    },
  })
  const reset = useMutation({ mutationFn: (id: string) => engine.resetTemplate(id), onSuccess: () => { setEdit(null); refresh() } })
  const remove = useMutation({ mutationFn: (id: string) => engine.deleteTemplate(id), onSuccess: () => { setEdit(null); refresh() } })
  return (
    <Card data-testid="templates-card">
      <CardHeader
        title={t('email.templates')}
        description={t('email.templatesHint')}
        action={
          <Button variant="secondary" onClick={() => setEdit({ language: 'ar', name: '', subject: '', body: '' })}>
            <Mail className="size-4" aria-hidden />
            {t('email.newTemplate')}
          </Button>
        }
      />
      <ul className="space-y-1.5 text-sm">
        {(list.data?.items ?? []).map((tp) => (
          <li key={tp.id} className="flex flex-wrap items-center gap-2">
            <button className="font-medium text-accent hover:underline" onClick={() => setEdit(tp)} dir="auto">
              {tp.name}
            </button>
            <Badge>{tp.language === 'ar' ? 'العربية' : 'English'}</Badge>
            {tp.builtin && <Badge tone="accent">{t('email.builtin')}</Badge>}
          </li>
        ))}
      </ul>
      {list.data && (
        <p className="mt-3 text-xs text-muted" dir="ltr">
          {t('email.variables')}: {list.data.variables.map((v) => `{{${v}}}`).join('  ')}
        </p>
      )}
      {edit && (
        <form
          className="mt-4 space-y-3 border-t border-border pt-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
            <TextField label={t('email.name')} value={edit.name ?? ''} dir="auto" required onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
            <SelectField label={t('email.language')} value={edit.language} disabled={!!edit.id}
              onChange={(e) => setEdit({ ...edit, language: e.target.value as 'ar' | 'en' })}
              options={[{ value: 'ar', label: 'العربية' }, { value: 'en', label: 'English' }]} />
          </div>
          <TextField label={t('email.subject')} value={edit.subject ?? ''} dir={edit.language === 'ar' ? 'rtl' : 'ltr'} required
            onChange={(e) => setEdit({ ...edit, subject: e.target.value })} />
          <label className="block space-y-1.5 text-sm">
            <span className="block font-medium">{t('email.body')}</span>
            <textarea value={edit.body ?? ''} rows={8} dir={edit.language === 'ar' ? 'rtl' : 'ltr'} required
              onChange={(e) => setEdit({ ...edit, body: e.target.value })}
              className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm" />
          </label>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={save.isPending}>{t('common.save')}</Button>
            <Button type="button" variant="ghost" onClick={() => setEdit(null)}>{t('common.cancel')}</Button>
            {edit.id && edit.builtin && (
              <Button type="button" variant="secondary" onClick={() => reset.mutate(edit.id!)}>
                <RotateCcw className="size-4" aria-hidden />
                {t('email.reset')}
              </Button>
            )}
            {edit.id && !edit.builtin && (
              <Button type="button" variant="danger" onClick={() => remove.mutate(edit.id!)}>
                <Trash2 className="size-4" aria-hidden />
                {t('common.remove')}
              </Button>
            )}
          </div>
          {save.error && <Alert>{describe(save.error)}</Alert>}
        </form>
      )}
    </Card>
  )
}
