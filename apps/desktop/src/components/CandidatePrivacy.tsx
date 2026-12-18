import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { saveBlob } from '../lib/download'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import type { CandidatePrivacy, ConsentStatus, SelfId } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, SelectField, TextField } from './ui/field'

const CONSENT: ConsentStatus[] = ['unknown', 'given', 'refused', 'withdrawn']
const SELF_ID: { key: keyof SelfId; values: string[] }[] = [
  { key: 'gender', values: ['woman', 'man', 'other', 'undisclosed'] },
  { key: 'age_band', values: ['under_30', '30_44', '45_plus', 'undisclosed'] },
  { key: 'nationality', values: ['local', 'other', 'undisclosed'] },
  { key: 'disability', values: ['yes', 'no', 'undisclosed'] },
]
const EMPTY: SelfId = { gender: null, age_band: null, nationality: null, disability: null }

/** Consent, provenance, voluntary self-identification and the person's data rights. */
export function CandidatePrivacyPanel({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const q = useQuery({ queryKey: ['privacy', candidateId], queryFn: () => engine.privacy(candidateId) })
  if (q.isError) return <Alert>{t('common.error')}</Alert>
  if (!q.data) return <p className="text-sm text-muted">{t('common.loading')}</p>
  return <PrivacyForm key={q.data.id} data={q.data} />
}

function PrivacyForm({ data }: { data: CandidatePrivacy }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [consent, setConsent] = useState<ConsentStatus>(data.consent_status)
  const [note, setNote] = useState(data.consent_note ?? '')
  const [hold, setHold] = useState(data.hold_until ?? '')
  const [selfId, setSelfId] = useState<SelfId>(data.self_id ?? EMPTY)
  const [selfIdTouched, setSelfIdTouched] = useState(false)

  const save = useMutation({
    mutationFn: () =>
      engine.savePrivacy(data.id, {
        consent_status: consent,
        consent_note: note,
        hold_until: hold || null,
        ...(selfIdTouched ? { self_id: selfId } : {}),
      }),
    onSuccess: (v) => {
      qc.setQueryData(['privacy', data.id], v)
      setSelfIdTouched(false)
    },
  })
  const exportZip = useMutation({
    mutationFn: async () => saveBlob(await engine.file(`/candidates/${data.id}/export.zip`), `candidate-${data.id.slice(0, 8)}-data.zip`),
  })

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader
          title={t('privacy.consentTitle')}
          description={t('privacy.consentHint', { months: data.retention_months })}
          action={data.anonymized_at ? <Badge tone="warn">{t('privacy.anonymized')}</Badge> : undefined}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            label={t('privacy.consent')}
            value={consent}
            onChange={(e) => setConsent(e.target.value as ConsentStatus)}
            options={CONSENT.map((c) => ({ value: c, label: t(`privacy.consent_${c}`) }))}
          />
          <TextField
            label={t('privacy.holdUntil')}
            hint={t('privacy.holdHint')}
            type="date"
            value={hold}
            onChange={(e) => setHold(e.target.value)}
          />
          <TextField
            className="sm:col-span-2"
            label={t('privacy.consentNote')}
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        {consent === 'withdrawn' && <div className="mt-3"><Alert tone="warn">{t('privacy.withdrawnWarning')}</Alert></div>}
        {data.consent_at && (
          <p className="mt-3 text-xs text-muted">{t('privacy.consentAt', { at: fmtDateTime(data.consent_at) })}</p>
        )}
      </Card>

      <Card>
        <CardHeader title={t('privacy.selfIdTitle')} description={t('privacy.selfIdHint')} />
        <div className="grid gap-4 sm:grid-cols-2" data-testid="self-id">
          {SELF_ID.map(({ key, values }) => (
            <SelectField
              key={key}
              label={t(`fairness.attr_${key}`)}
              value={selfId[key] ?? ''}
              onChange={(e) => {
                setSelfId({ ...selfId, [key]: e.target.value || null })
                setSelfIdTouched(true)
              }}
              options={[
                { value: '', label: t('privacy.notAnswered') },
                ...values.map((v) => ({ value: v, label: t(`fairness.group_${v}`) })),
              ]}
            />
          ))}
        </div>
      </Card>

      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          <ShieldCheck className="size-4" aria-hidden />
          {t('common.save')}
        </Button>
        {save.isSuccess && <span className="text-sm text-ok">{t('common.saved')}</span>}
        {save.isError && <Alert>{describe(save.error)}</Alert>}
      </div>

      <Card>
        <CardHeader
          title={t('privacy.sourcesTitle')}
          description={t('privacy.sourcesHint')}
          action={
            <Button variant="secondary" onClick={() => exportZip.mutate()} disabled={exportZip.isPending}>
              <Download className="size-4" aria-hidden />
              {t('privacy.export')}
            </Button>
          }
        />
        {exportZip.isError && <Alert>{describe(exportZip.error)}</Alert>}
        {data.sources.length === 0 ? (
          <p className="text-sm text-muted">{t('privacy.noSources')}</p>
        ) : (
          <ul className="space-y-1.5 text-sm" data-testid="sources">
            {data.sources.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-2">
                <Badge>{t(`privacy.channel_${s.channel}`)}</Badge>
                <span dir="auto">{s.source_name ?? s.filename}</span>
                <span className="text-xs text-muted" dir="ltr">{fmtDateTime(s.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}
