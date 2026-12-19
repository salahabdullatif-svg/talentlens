import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, PlugZap } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useLocation } from 'react-router-dom'
import { AccountCard, SyncCard, UsersCard } from '../components/AccountCards'
import { BackupsCard } from '../components/BackupsCard'
import { MailCard, TemplatesCard } from '../components/MailSettings'
import { SemanticModelCard } from '../components/SemanticModelCard'
import { SourcesCard } from '../components/SourcesCard'
import { UpdatesCard } from '../components/UpdatesCard'
import { PageHeader } from '../components/Shell'
import { Button } from '../components/ui/button'
import { Card, CardHeader } from '../components/ui/card'
import { Alert, SelectField, TextField, Toggle } from '../components/ui/field'
import { useI18n } from '../i18n'
import { EngineApiError } from '../lib/engine'
import { useEngine } from '../lib/engine-context'
import { useMe } from '../lib/roles'
import { applyTheme, storedTheme } from '../lib/theme'
import type { AppSettings, Effort } from '../lib/types'

const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh', 'max']

/** One click to the cheapest setup: Claude Haiku for both tasks, low effort, a small monthly cap
 * (kept if the user already set a lower one). */
const LOWEST_COST = (cap: number): Partial<AppSettings['llm']> => ({
  fast_model: 'claude-haiku-5-5',
  deep_model: 'claude-haiku-5-5',
  fast_effort: 'low',
  deep_effort: 'low',
  monthly_cap_usd: cap > 0 && cap < 5 ? cap : 5,
})

export function SettingsPage({ onLock }: { onLock: (forget: boolean) => void }) {
  const me = useMe()
  if (!me) return null
  if (me.role !== 'admin') return <PersonalSettings onLock={onLock} />
  return <AdminSettings onLock={onLock} />
}

/** Non-admins (M8): their own password, and language/theme for this session on this computer. */
function PersonalSettings({ onLock }: { onLock: (forget: boolean) => void }) {
  const { t, lang, setLang } = useI18n()
  const [theme, setTheme] = useState<AppSettings['theme']>(storedTheme)
  return (
    <div className="p-8 pb-28">
      <PageHeader title={t('settings.title')} />
      <div className="grid max-w-4xl gap-5">
        <AccountCard />
        <Card>
          <CardHeader title={t('settings.general')} description={t('account.sharedNote')} />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField label={t('settings.language')} value={lang}
              onChange={(e) => setLang(e.target.value as AppSettings['language'])}
              options={[
                { value: 'ar', label: 'العربية' },
                { value: 'en', label: 'English' },
              ]} />
            <SelectField label={t('settings.theme')} value={theme}
              onChange={(e) => {
                const v = e.target.value as AppSettings['theme']
                setTheme(v)
                applyTheme(v)
              }}
              options={[
                { value: 'system', label: t('settings.themeSystem') },
                { value: 'light', label: t('settings.themeLight') },
                { value: 'dark', label: t('settings.themeDark') },
              ]} />
          </div>
        </Card>
        <Card>
          <CardHeader title={t('settings.security')} />
          <Button variant="secondary" onClick={() => onLock(false)}>{t('settings.lockNow')}</Button>
        </Card>
      </div>
    </div>
  )
}

function AdminSettings({ onLock }: { onLock: (forget: boolean) => void }) {
  const { t, setLang, errorText, fmtNumber } = useI18n()
  const me = useMe()
  const engine = useEngine()
  const qc = useQueryClient()
  const settings = useQuery({ queryKey: ['settings'], queryFn: engine.getSettings })
  const key = useQuery({ queryKey: ['key'], queryFn: engine.keyStatus })
  const [edits, setEdits] = useState<AppSettings | null>(null) // null = no unsaved changes
  const [apiKey, setApiKey] = useState('')
  const draft = edits ?? settings.data ?? null
  const location = useLocation()
  const loaded = !!settings.data
  useEffect(() => {
    if (loaded && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView()
  }, [loaded, location.hash])

  const describe = (e: unknown) =>
    e instanceof EngineApiError ? errorText(e.code, e.message) : t('common.error')

  const save = useMutation({
    mutationFn: engine.putSettings,
    onSuccess: (s) => {
      qc.setQueryData(['settings'], s)
      setEdits(null)
      qc.invalidateQueries({ queryKey: ['usage'] })
      qc.invalidateQueries({ queryKey: ['mail-status'] })
      setLang(s.language)
      applyTheme(s.theme)
    },
  })
  const storeKey = useMutation({
    mutationFn: engine.setKey,
    onSuccess: (k) => {
      qc.setQueryData(['key'], k)
      setApiKey('')
    },
  })
  const removeKey = useMutation({ mutationFn: engine.deleteKey, onSuccess: (k) => qc.setQueryData(['key'], k) })
  const test = useMutation({
    mutationFn: engine.testLLM,
    onSettled: () => qc.invalidateQueries({ queryKey: ['usage'] }),
  })

  if (!draft) return <div className="p-8 text-sm text-muted">{t('common.loading')}</div>

  const set = (patch: Partial<AppSettings>) => setEdits({ ...draft, ...patch })
  const setLLM = (patch: Partial<AppSettings['llm']>) => setEdits({ ...draft, llm: { ...draft.llm, ...patch } })
  const dirty = edits !== null && JSON.stringify(edits) !== JSON.stringify(settings.data)
  const effortOptions = EFFORTS.map((e) => ({ value: e, label: e }))

  const submitKey = (e: FormEvent) => {
    e.preventDefault()
    storeKey.mutate(apiKey.trim())
  }

  return (
    <div className="p-8 pb-28">
      <PageHeader title={t('settings.title')} />
      <div className="grid max-w-4xl gap-5">
        <Card>
          <CardHeader title={t('settings.general')} />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label={t('settings.language')}
              value={draft.language}
              onChange={(e) => set({ language: e.target.value as AppSettings['language'] })}
              options={[
                { value: 'ar', label: 'العربية' },
                { value: 'en', label: 'English' },
              ]}
            />
            <SelectField
              label={t('settings.theme')}
              value={draft.theme}
              onChange={(e) => set({ theme: e.target.value as AppSettings['theme'] })}
              options={[
                { value: 'system', label: t('settings.themeSystem') },
                { value: 'light', label: t('settings.themeLight') },
                { value: 'dark', label: t('settings.themeDark') },
              ]}
            />
          </div>
        </Card>

        <Card>
          <CardHeader title={t('settings.privacy')} />
          <div className="space-y-5">
            <Toggle
              label={t('settings.localOnly')}
              hint={t('settings.localOnlyHint')}
              checked={draft.local_only}
              onChange={(v) => set({ local_only: v })}
            />
            <Toggle
              label={t('settings.blindMode')}
              hint={t('settings.blindModeHint')}
              checked={draft.blind_mode}
              onChange={(v) => set({ blind_mode: v })}
            />
            <TextField
              label={t('settings.retention')}
              type="number"
              min={1}
              max={120}
              value={draft.retention_months}
              onChange={(e) => set({ retention_months: Number(e.target.value) })}
              className="max-w-48"
            />
            <SelectField
              label={t('settings.retentionAction')}
              value={draft.retention_action}
              onChange={(e) => set({ retention_action: e.target.value as 'anonymize' | 'delete' })}
              options={[
                { value: 'anonymize', label: t('privacy.action_anonymize') },
                { value: 'delete', label: t('privacy.action_delete') },
              ]}
              className="max-w-72"
            />
            <Toggle
              label={t('settings.retentionAuto')}
              hint={t('settings.retentionAutoHint')}
              checked={draft.retention_auto}
              onChange={(v) => set({ retention_auto: v })}
            />
            <TextField
              label={t('settings.autoLock')}
              hint={t('settings.autoLockHint')}
              type="number"
              min={0}
              max={480}
              value={draft.auto_lock_minutes}
              onChange={(e) => set({ auto_lock_minutes: Number(e.target.value) })}
              className="max-w-48"
            />
            <Toggle
              label={t('settings.blindInstitutions')}
              hint={t('settings.blindInstitutionsHint')}
              checked={draft.blind_hide_institutions}
              onChange={(v) => set({ blind_hide_institutions: v })}
            />
          </div>
        </Card>

        <Card>
          <CardHeader title={t('settings.ai')} />
          <form onSubmit={submitKey} className="mb-6 space-y-3">
            <div className="flex items-center gap-2 text-sm">
              <KeyRound className="size-4 text-muted" aria-hidden />
              <span className="font-medium">{t('settings.apiKey')}:</span>
              <span className={key.data?.configured ? 'text-ok' : 'text-muted'} data-testid="key-status">
                {key.data?.configured ? `${t('settings.apiKeyStored')} (${key.data.hint})` : t('settings.apiKeyMissing')}
              </span>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <input
                type="password"
                aria-label={t('settings.apiKey')}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={t('settings.apiKeyPlaceholder')}
                autoComplete="off"
                dir="ltr"
                className="min-w-64 flex-1 rounded-md border border-border bg-surface px-3 py-2 text-sm"
              />
              <Button type="submit" disabled={apiKey.trim().length < 20 || storeKey.isPending}>
                {t('settings.saveKey')}
              </Button>
              {key.data?.configured && (
                <Button type="button" variant="secondary" onClick={() => removeKey.mutate()}>
                  {t('common.remove')}
                </Button>
              )}
            </div>
            {storeKey.error && <Alert>{describe(storeKey.error)}</Alert>}
          </form>

          <div className="mb-5 flex flex-wrap items-center gap-3 rounded-md border border-border p-3 text-sm">
            <Button type="button" variant="secondary" data-testid="lowest-cost"
              onClick={() => save.mutate({ ...draft, llm: { ...draft.llm, ...LOWEST_COST(draft.llm.monthly_cap_usd) } })}
              disabled={save.isPending}>
              {t('settings.lowestCost')}
            </Button>
            <span className="text-muted">{t('settings.lowestCostHint')}</span>
          </div>
          <div className="grid gap-4 sm:grid-cols-[1fr_10rem]">
            <TextField label={t('settings.fastModel')} value={draft.llm.fast_model} dir="ltr"
              onChange={(e) => setLLM({ fast_model: e.target.value })} />
            <SelectField label={t('settings.effort')} value={draft.llm.fast_effort} options={effortOptions}
              onChange={(e) => setLLM({ fast_effort: e.target.value as Effort })} />
            <TextField label={t('settings.deepModel')} value={draft.llm.deep_model} dir="ltr"
              onChange={(e) => setLLM({ deep_model: e.target.value })} />
            <SelectField label={t('settings.effort')} value={draft.llm.deep_effort} options={effortOptions}
              onChange={(e) => setLLM({ deep_effort: e.target.value as Effort })} />
          </div>
          <div className="mt-4 space-y-4">
            <TextField label={t('settings.cap')} type="number" min={0} step="1" className="max-w-48"
              value={draft.llm.monthly_cap_usd} onChange={(e) => setLLM({ monthly_cap_usd: Number(e.target.value) })} />
            <Toggle label={t('settings.fallback')} checked={draft.llm.refusal_fallback}
              onChange={(v) => setLLM({ refusal_fallback: v })} />
          </div>

          <div className="mt-6 border-t border-border pt-5">
            <Button variant="secondary" onClick={() => test.mutate()} disabled={test.isPending || dirty}>
              <PlugZap className="size-4" aria-hidden />
              {test.isPending ? t('settings.testing') : t('settings.test')}
            </Button>
            {test.error && <div className="mt-3"><Alert>{describe(test.error)}</Alert></div>}
            {test.data && (
              <div className="mt-3">
                <Alert tone="ok">
                  <div className="font-medium">{t('settings.testOk')}</div>
                  <dl className="mt-1 grid grid-cols-2 gap-x-4 text-xs text-text sm:grid-cols-5" dir="ltr">
                    <div><dt className="text-muted">{t('settings.model')}</dt><dd>{test.data.model}</dd></div>
                    <div><dt className="text-muted">{t('settings.prompt')}</dt><dd>{test.data.prompt}</dd></div>
                    <div><dt className="text-muted">{t('settings.latency')}</dt><dd>{fmtNumber(test.data.latency_ms)} ms</dd></div>
                    <div><dt className="text-muted">{t('settings.cost')}</dt><dd>${test.data.cost_usd.toFixed(5)}</dd></div>
                    <div><dt className="text-muted">{t('settings.at')}</dt><dd>{new Date(test.data.at).toLocaleString()}</dd></div>
                  </dl>
                </Alert>
              </div>
            )}
          </div>
        </Card>

        <AccountCard />
        <UsersCard />
        <SyncCard />
        <BackupsCard draft={draft} set={set} />
        <SemanticModelCard />
        <MailCard mail={draft.mail} onChange={(mail) => set({ mail })} dirty={dirty} />
        <TemplatesCard />
        <SourcesCard />
        <UpdatesCard />
        <Card>
          <CardHeader title={t('settings.security')} />
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => onLock(false)}>{t('settings.lockNow')}</Button>
            {!me?.accounts && (
              <Button variant="danger" onClick={() => onLock(true)}>{t('settings.forget')}</Button>
            )}
          </div>
        </Card>
      </div>

      {dirty && (
        <div className="fixed bottom-0 end-0 start-60 flex items-center justify-end gap-3 border-t border-border bg-surface px-8 py-3">
          {save.error && <span className="text-sm text-danger">{describe(save.error)}</span>}
          <Button variant="ghost" onClick={() => setEdits(null)}>{t('common.cancel')}</Button>
          <Button onClick={() => save.mutate(draft)} disabled={save.isPending}>{t('common.save')}</Button>
        </div>
      )}
    </div>
  )
}
