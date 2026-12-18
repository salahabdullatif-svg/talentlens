import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, RotateCcw, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useI18n } from '../i18n'
import { EngineApiError } from '../lib/engine'
import { useEngine } from '../lib/engine-context'
import { fmtBytes, fmtDateTime } from '../lib/format'
import type { AppSettings, BackupVerify } from '../lib/types'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, TextField, Toggle } from './ui/field'

/** Verify or restore a `.tlbackup` file. Restoring replaces the current data (kept aside in a
 * pre-restore folder) and the master password becomes the one used when the backup was made. */
export function RestoreForm({ initialPath = '', onRestored }: { initialPath?: string; onRestored: () => void }) {
  const { t, errorText } = useI18n()
  const engine = useEngine()
  const [path, setPath] = useState(initialPath)
  const [password, setPassword] = useState('')
  const [username, setUsername] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [checked, setChecked] = useState<BackupVerify | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'verify' | 'restore' | null>(null)

  const run = async (kind: 'verify' | 'restore') => {
    setError(null)
    setBusy(kind)
    try {
      if (kind === 'verify') setChecked(await engine.verifyBackup(path.trim(), password, username.trim()))
      else {
        await engine.restoreBackup(path.trim(), password, username.trim())
        onRestored()
      }
    } catch (err) {
      setChecked(null)
      setError(err instanceof EngineApiError ? errorText(err.code, err.message) : t('common.error'))
    } finally {
      setBusy(null)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run('restore')
  }

  return (
    <form onSubmit={submit} className="space-y-3" aria-label={t('backup.restoreTitle')}>
      <TextField label={t('backup.file')} hint={t('backup.fileHint')} value={path} dir="ltr"
        onChange={(e) => { setPath(e.target.value); setChecked(null) }} required />
      <TextField label={t('backup.username')} hint={t('backup.usernameHint')} value={username} dir="ltr"
        autoComplete="off" onChange={(e) => { setUsername(e.target.value); setChecked(null) }} />
      <TextField label={t('backup.password')} hint={t('backup.passwordHint')} type="password"
        autoComplete="off" value={password} dir="ltr"
        onChange={(e) => { setPassword(e.target.value); setChecked(null) }} required />
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" />
        <span>{t('backup.confirm')}</span>
      </label>
      {checked && (
        <Alert tone="ok">
          {t('backup.verified', { date: fmtDateTime(checked.created_at), version: checked.app_version })}
        </Alert>
      )}
      {error && <Alert>{error}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="secondary" disabled={!path.trim() || !password || busy !== null}
          onClick={() => void run('verify')}>
          <ShieldCheck className="size-4" aria-hidden />
          {busy === 'verify' ? t('common.loading') : t('backup.verify')}
        </Button>
        <Button type="submit" variant="danger" disabled={!path.trim() || !password || !confirmed || busy !== null}>
          <RotateCcw className="size-4" aria-hidden />
          {busy === 'restore' ? t('backup.restoring') : t('backup.restore')}
        </Button>
      </div>
    </form>
  )
}

export function BackupsCard({ draft, set }: { draft: AppSettings; set: (p: Partial<AppSettings>) => void }) {
  const { t, errorText } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['backups'], queryFn: engine.listBackups })
  const [restoreFrom, setRestoreFrom] = useState<string | null>(null)
  const [restored, setRestored] = useState(false)
  const now = useMutation({
    mutationFn: engine.createBackup,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['backups'] }),
  })
  const describe = (e: unknown) => (e instanceof EngineApiError ? errorText(e.code, e.message) : t('common.error'))

  if (list.data?.demo)
    return (
      <Card id="backups">
        <CardHeader title={t('backup.title')} />
        <Alert tone="warn">{errorText('demo_mode', '')}</Alert>
      </Card>
    )

  return (
    <Card id="backups">
      <CardHeader title={t('backup.title')} description={t('backup.body')}
        action={
          <Button variant="secondary" onClick={() => now.mutate()} disabled={now.isPending}>
            <Archive className="size-4" aria-hidden />
            {now.isPending ? t('backup.running') : t('backup.now')}
          </Button>
        } />
      <div className="space-y-4">
        <Toggle label={t('backup.auto')} hint={t('backup.autoHint')} checked={draft.backup_auto}
          onChange={(v) => set({ backup_auto: v })} />
        <div className="grid gap-4 sm:grid-cols-[1fr_10rem]">
          <TextField label={t('backup.dir')} hint={t('backup.dirHint', { dir: list.data?.dir ?? '' })}
            value={draft.backup_dir} dir="ltr" onChange={(e) => set({ backup_dir: e.target.value })} />
          <TextField label={t('backup.keep')} type="number" min={1} max={90} value={draft.backup_keep}
            onChange={(e) => set({ backup_keep: Number(e.target.value) })} />
        </div>
        {now.error && <Alert>{describe(now.error)}</Alert>}
        {now.data && <Alert tone="ok">{t('backup.done', { file: now.data.file })}</Alert>}
        {restored && <Alert tone="ok">{t('backup.restored')}</Alert>}

        <div>
          <h3 className="mb-2 text-sm font-medium">{t('backup.list')}</h3>
          {list.data && list.data.items.length === 0 && <p className="text-sm text-muted">{t('backup.none')}</p>}
          <ul className="divide-y divide-border rounded-md border border-border" data-testid="backup-list">
            {list.data?.items.map((b) => (
              <li key={b.path} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
                <span className="font-medium" dir="ltr">{fmtDateTime(b.created_at)}</span>
                <span className="text-muted">{t(b.reason === 'auto' ? 'backup.reasonAuto' : 'backup.reasonManual')}</span>
                <span className="text-muted" dir="ltr">{fmtBytes(b.size)} · v{b.app_version}</span>
                <Button variant="ghost" className="ms-auto" onClick={() => setRestoreFrom(b.path)}>
                  {t('backup.restore')}
                </Button>
              </li>
            ))}
          </ul>
        </div>

        <div className="border-t border-border pt-4">
          <h3 className="mb-1 text-sm font-medium">{t('backup.restoreTitle')}</h3>
          <p className="mb-3 text-sm text-muted">{t('backup.restoreBody')}</p>
          <RestoreForm key={restoreFrom ?? ''} initialPath={restoreFrom ?? ''}
            onRestored={() => {
              setRestored(true)
              setRestoreFrom(null)
              void qc.invalidateQueries()
            }} />
        </div>
      </div>
    </Card>
  )
}
