import { ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { RestoreForm } from '../components/BackupsCard'
import { Button } from '../components/ui/button'
import { Alert, TextField } from '../components/ui/field'
import { useI18n } from '../i18n'
import { EngineApiError } from '../lib/engine'
import { useEngine } from '../lib/engine-context'

export function VaultScreen({
  mode,
  keychain,
  onDone,
}: {
  mode: 'setup' | 'unlock'
  keychain: boolean
  onDone: () => void
}) {
  const { t, errorText, lang, setLang } = useI18n()
  const engine = useEngine()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [remember, setRemember] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [restoring, setRestoring] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (mode === 'setup' && password !== confirm) {
      setError(t('vault.mismatch'))
      return
    }
    setBusy(true)
    try {
      if (mode === 'setup') await engine.vaultSetup(password, remember)
      else await engine.vaultUnlock(password, remember)
      onDone()
    } catch (err) {
      setError(err instanceof EngineApiError ? errorText(err.code, err.message) : t('common.error'))
    } finally {
      setBusy(false)
    }
  }

  async function tryDemo() {
    setError(null)
    setBusy(true)
    try {
      await engine.startDemo(lang)
      onDone()
    } catch (err) {
      setError(err instanceof EngineApiError ? errorText(err.code, err.message) : t('common.error'))
    } finally {
      setBusy(false)
    }
  }

  if (restoring)
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="w-full max-w-md space-y-5 rounded-xl border border-border bg-surface p-8 shadow-sm">
          <div>
            <h1 className="text-xl font-semibold">{t('backup.restoreTitle')}</h1>
            <p className="mt-1.5 text-sm text-muted">{t('backup.restoreBody')}</p>
          </div>
          <RestoreForm onRestored={onDone} />
          <button type="button" className="text-sm text-muted underline-offset-4 hover:underline"
            onClick={() => setRestoring(false)}>
            {t('backup.back')}
          </button>
        </div>
      </div>
    )

  return (
    <div className="flex h-full items-center justify-center p-6">
      <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-xl border border-border bg-surface p-8 shadow-sm">
        <div className="flex items-center justify-between">
          <ShieldCheck className="size-8 text-accent" aria-hidden />
          <button
            type="button"
            className="text-sm text-muted underline-offset-4 hover:underline"
            onClick={() => setLang(lang === 'ar' ? 'en' : 'ar')}
          >
            {lang === 'ar' ? 'English' : 'العربية'}
          </button>
        </div>
        <div>
          <h1 className="text-xl font-semibold">{t(mode === 'setup' ? 'vault.setupTitle' : 'vault.unlockTitle')}</h1>
          <p className="mt-1.5 text-sm text-muted">{t(mode === 'setup' ? 'vault.setupBody' : 'vault.unlockBody')}</p>
        </div>
        <TextField
          label={t('vault.password')}
          type="password"
          autoComplete={mode === 'setup' ? 'new-password' : 'current-password'}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint={mode === 'setup' ? t('vault.rules') : undefined}
          required
          autoFocus
          dir="ltr"
        />
        {mode === 'setup' && (
          <TextField
            label={t('vault.confirm')}
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
            dir="ltr"
          />
        )}
        {keychain && (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="mt-0.5" />
            <span>{t('vault.remember')}</span>
          </label>
        )}
        {error && <Alert>{error}</Alert>}
        <Button type="submit" className="w-full" disabled={busy || !password}>
          {busy ? t('common.loading') : t(mode === 'setup' ? 'vault.create' : 'vault.unlock')}
        </Button>
        <div className="flex flex-wrap justify-between gap-2 border-t border-border pt-4 text-sm">
          <button type="button" className="text-muted underline-offset-4 hover:underline" disabled={busy}
            onClick={() => void tryDemo()}>
            {t('demo.try')}
          </button>
          <button type="button" className="text-muted underline-offset-4 hover:underline"
            onClick={() => setRestoring(true)}>
            {t('backup.openRestore')}
          </button>
        </div>
      </form>
    </div>
  )
}
