import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FileSpreadsheet, Pause, Play, RotateCcw, ScanText, Upload } from 'lucide-react'
import { useRef, useState, type DragEvent } from 'react'
import { Link } from 'react-router-dom'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { busy, useQueueStats } from '../lib/queue'
import type { QueueStats, UploadResult } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { TableImportDialog } from './TableImportDialog'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'

export function ImportCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [tableOpen, setTableOpen] = useState(false)
  const [result, setResult] = useState<UploadResult | null>(null)

  const upload = useMutation({
    mutationFn: engine.upload,
    onSuccess: (r) => {
      setResult(r)
      qc.invalidateQueries({ queryKey: ['queue'] })
      qc.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const send = (files: FileList | null) => {
    if (files && files.length) upload.mutate(Array.from(files))
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    send(e.dataTransfer.files)
  }
  const duplicates = result?.added.filter((a) => a.status === 'duplicate').length ?? 0

  return (
    <Card>
      <CardHeader
        title={t('imports.title')}
        action={
          <Link to="/settings#sources" className="text-sm text-accent hover:underline">
            {t('imports.sourcesLink')}
          </Link>
        }
      />
      <div
        data-testid="dropzone"
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={cn(
          'flex flex-col items-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition',
          over ? 'border-accent bg-accent/5' : 'border-border',
        )}
      >
        <Upload className="mb-3 size-8 text-muted" aria-hidden />
        <p className="font-medium">{t('imports.drop')}</p>
        <p className="mt-1 max-w-md text-xs text-muted">{t('imports.dropHint')}</p>
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <Button onClick={() => input.current?.click()} disabled={upload.isPending}>
            {upload.isPending ? t('imports.uploading') : t('imports.choose')}
          </Button>
          <Button variant="secondary" onClick={() => setTableOpen(true)}>
            <FileSpreadsheet className="size-4" aria-hidden />
            {t('imports.spreadsheet')}
          </Button>
        </div>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          data-testid="file-input"
          accept=".pdf,.doc,.docx,.odt,.rtf,.txt,.png,.jpg,.jpeg,.tif,.tiff,.webp,.bmp,.zip"
          onChange={(e) => {
            send(e.target.files)
            e.target.value = ''
          }}
        />
      </div>
      <div className="mt-3 space-y-2" aria-live="polite">
        {upload.isError && <Alert>{describe(upload.error)}</Alert>}
        {result && (
          <Alert tone={result.rejected.length ? 'warn' : 'ok'}>
            <p data-testid="upload-result">
              {t('imports.result', {
                added: result.added.length - duplicates,
                duplicates,
                rejected: result.rejected.length,
              })}
            </p>
            {result.rejected.length > 0 && <RejectedList items={result.rejected} />}
          </Alert>
        )}
      </div>
      {tableOpen && <TableImportDialog onClose={() => setTableOpen(false)} />}
    </Card>
  )
}

function RejectedList({ items }: { items: { filename: string; code: string }[] }) {
  const { errorText } = useI18n()
  return (
    <ul className="mt-1 space-y-0.5 text-xs">
      {items.slice(0, 8).map((r, i) => (
        <li key={i}>
          <span dir="auto" className="font-medium">
            {r.filename}
          </span>
          : {errorText(r.code, r.code)}
        </li>
      ))}
      {items.length > 8 && <li>…</li>}
    </ul>
  )
}

export function QueueCard() {
  const { t, fmtNumber, errorText } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const stats = useQueueStats()
  const set = (s: QueueStats) => {
    qc.setQueryData(['queue'], s)
    qc.invalidateQueries({ queryKey: ['documents'] })
  }
  const pause = useMutation({ mutationFn: engine.pauseQueue, onSuccess: set })
  const resume = useMutation({ mutationFn: engine.resumeQueue, onSuccess: set })
  const retry = useMutation({ mutationFn: engine.retryQueue, onSuccess: set })
  const q = stats.data
  if (!q) return <Card className="text-sm text-muted">{t('common.loading')}</Card>

  const state = q.paused ? t('queue.paused') : busy(q) ? t('queue.working') : t('queue.idle')
  const rows: [string, number, string][] = [
    [t('queue.pending'), (q.jobs.pending ?? 0) + (q.jobs.running ?? 0), 'text-accent'],
    [t('queue.blocked'), q.jobs.blocked ?? 0, 'text-warn'],
    [t('queue.failed'), q.jobs.failed ?? 0, 'text-danger'],
    [t('queue.done'), q.jobs.done ?? 0, 'text-ok'],
  ]
  return (
    <Card data-testid="queue-card">
      <CardHeader
        title={t('queue.title')}
        description={state}
        action={
          <div className="flex gap-1.5">
            {q.paused ? (
              <Button variant="secondary" onClick={() => resume.mutate()} aria-label={t('queue.resume')}>
                <Play className="size-4" aria-hidden />
                {t('queue.resume')}
              </Button>
            ) : (
              <Button variant="secondary" onClick={() => pause.mutate()} aria-label={t('queue.pause')}>
                <Pause className="size-4" aria-hidden />
              </Button>
            )}
            {(q.jobs.failed ?? 0) > 0 && (
              <Button variant="secondary" onClick={() => retry.mutate()}>
                <RotateCcw className="size-4" aria-hidden />
                {t('queue.retry')}
              </Button>
            )}
          </div>
        }
      />
      <dl className="grid grid-cols-2 gap-3 text-sm">
        {rows.map(([label, n, color]) => (
          <div key={label} className="rounded-md bg-surface-2 px-3 py-2">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className={cn('text-xl font-semibold', n ? color : '')}>{fmtNumber(n)}</dd>
          </div>
        ))}
      </dl>
      {q.open_reviews > 0 && (
        <Link to="/review" className="mt-3 block text-sm text-accent hover:underline">
          {t('queue.reviews')}: {fmtNumber(q.open_reviews)}
        </Link>
      )}
      {q.blocked_reason && (q.jobs.blocked ?? 0) > 0 && (
        <div className="mt-3">
          <Alert tone="warn">
            <p className="font-medium">{errorText(q.blocked_reason, q.blocked_reason)}</p>
            <p className="mt-0.5 text-xs">{t('queue.blockedHint')}</p>
            <Link to="/settings" className="mt-1 inline-block text-xs underline">
              {t('dashboard.goSettings')}
            </Link>
          </Alert>
        </div>
      )}
      {!q.ocr_available && (
        <p className="mt-3 flex items-start gap-2 text-xs text-warn">
          <ScanText className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t('queue.noOcr')}
        </p>
      )}
    </Card>
  )
}
