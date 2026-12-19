import { useQuery } from '@tanstack/react-query'
import { Download, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { checkForUpdate, installRelease, installUpdate, type UpdateCheck } from '../lib/updates'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'

export function UpdatesCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const health = useQuery({ queryKey: ['health'], queryFn: engine.health })
  const [result, setResult] = useState<UpdateCheck | null>(null)
  const [busy, setBusy] = useState<'check' | 'install' | null>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState(false)

  const check = async () => {
    setBusy('check')
    setError(false)
    try {
      setResult(await checkForUpdate())
    } catch {
      setError(true)
    } finally {
      setBusy(null)
    }
  }
  const install = async () => {
    if (result?.state !== 'available') return
    setBusy('install')
    setError(false)
    try {
      if (result.channel === 'signed') await installUpdate(result.update, setProgress)
      else await installRelease(result.version)
    } catch {
      setError(true)
      setBusy(null)
    }
  }

  return (
    <Card id="updates">
      <CardHeader title={t('updates.title')}
        description={t('updates.version', { version: health.data?.version ?? '…' })}
        action={
          <Button variant="secondary" onClick={() => void check()} disabled={busy !== null}>
            <RefreshCw className="size-4" aria-hidden />
            {busy === 'check' ? t('updates.checking') : t('updates.check')}
          </Button>
        } />
      <div className="space-y-3 text-sm" data-testid="update-status">
        {result?.state === 'unsupported' && <p className="text-muted">{t('updates.unsupported')}</p>}
        {result?.state === 'not_configured' && <p className="text-muted">{t('updates.notConfigured')}</p>}
        {result?.state === 'current' && <Alert tone="ok">{t('updates.current')}</Alert>}
        {result?.state === 'available' && (
          <div className="space-y-2">
            <Alert tone="warn">{t('updates.available', { version: result.version })}</Alert>
            {result.notes && <p className="whitespace-pre-line text-muted">{result.notes}</p>}
            <p className="text-muted">
              {t(result.channel === 'signed' ? 'updates.backupFirst' : 'updates.backupFirstRelease')}
            </p>
            <Button onClick={() => void install()} disabled={busy !== null}>
              <Download className="size-4" aria-hidden />
              {busy === 'install'
                ? progress == null ? t('updates.installing') : `${t('updates.installing')} ${Math.round(progress * 100)}%`
                : t('updates.install')}
            </Button>
          </div>
        )}
        {error && <Alert>{t('updates.failed')}</Alert>}
      </div>
    </Card>
  )
}
