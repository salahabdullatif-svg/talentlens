import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FolderOpen, Mail, RefreshCw, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { fmtDateTime } from '../lib/format'
import type { Source, SourceInput } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, TextField, Toggle } from './ui/field'

export function SourcesCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const sources = useQuery({ queryKey: ['sources'], queryFn: engine.sources })
  const [adding, setAdding] = useState<'folder' | 'imap' | null>(null)

  return (
    <Card id="sources">
      <CardHeader
        title={t('sources.title')}
        description={t('sources.hint')}
        action={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setAdding('folder')}>
              <FolderOpen className="size-4" aria-hidden />
              {t('sources.addFolder')}
            </Button>
            <Button variant="secondary" onClick={() => setAdding('imap')}>
              <Mail className="size-4" aria-hidden />
              {t('sources.addImap')}
            </Button>
          </div>
        }
      />
      {adding && (
        <SourceForm
          kind={adding}
          suggestedFolder={sources.data?.suggested_folder ?? ''}
          onDone={() => setAdding(null)}
        />
      )}
      {sources.data && sources.data.items.length === 0 && !adding && (
        <p className="py-4 text-sm text-muted">{t('sources.empty')}</p>
      )}
      <ul className="space-y-3" data-testid="sources">
        {sources.data?.items.map((s) => (
          <SourceRow key={s.id} source={s} />
        ))}
      </ul>
    </Card>
  )
}

function SourceRow({ source }: { source: Source }) {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['sources'] })
    qc.invalidateQueries({ queryKey: ['queue'] })
  }
  const check = useMutation({ mutationFn: () => engine.checkSource(source.id), onSuccess: refresh })
  const remove = useMutation({ mutationFn: () => engine.deleteSource(source.id), onSuccess: refresh })
  const toggle = useMutation({
    mutationFn: (enabled: boolean) =>
      engine.updateSource(source.id, { kind: source.kind, name: source.name, enabled, config: source.config }),
    onSuccess: refresh,
  })
  const Icon = source.kind === 'folder' ? FolderOpen : Mail
  const where = source.kind === 'folder' ? String(source.config.path) : `${source.config.username} @ ${source.config.host}`

  return (
    <li className="rounded-md border border-border p-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-center gap-2 font-medium">
            <Icon className="size-4 text-muted" aria-hidden />
            <span dir="auto">{source.name}</span>
            <Badge>{t('sources.files', { n: fmtNumber(source.documents) })}</Badge>
          </p>
          <p className="mt-0.5 truncate text-xs text-muted" dir="ltr">
            {where}
          </p>
          <p className="mt-0.5 text-xs text-muted">
            {t('sources.lastChecked')}: <span dir="ltr">{source.last_checked_at ? fmtDateTime(source.last_checked_at) : t('sources.never')}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Toggle label={t('sources.enabled')} checked={source.enabled} onChange={(v) => toggle.mutate(v)} />
          <Button variant="secondary" onClick={() => check.mutate()} disabled={check.isPending}>
            <RefreshCw className={check.isPending ? 'size-4 animate-spin' : 'size-4'} aria-hidden />
            {t('sources.check')}
          </Button>
          <Button variant="ghost" onClick={() => remove.mutate()} aria-label={t('sources.remove')}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      {check.data && !check.data.error && (
        <p className="mt-2 text-xs text-ok">{t('sources.added', { n: fmtNumber(check.data.added) })}</p>
      )}
      {source.last_error && <p className="mt-2 text-xs text-danger" dir="auto">{source.last_error}</p>}
      {check.isError && <Alert>{describe(check.error)}</Alert>}
    </li>
  )
}

function SourceForm({ kind, suggestedFolder, onDone }: { kind: 'folder' | 'imap'; suggestedFolder: string; onDone: () => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [name, setName] = useState(kind === 'folder' ? 'CV inbox' : 'Jobs mailbox')
  const [path, setPath] = useState(suggestedFolder)
  const [recursive, setRecursive] = useState(true)
  const [host, setHost] = useState('')
  const [port, setPort] = useState('993')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [folder, setFolder] = useState('INBOX')
  const [days, setDays] = useState('30')

  const create = useMutation({
    mutationFn: (input: SourceInput) => engine.createSource(input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['sources'] })
      onDone()
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate(
      kind === 'folder'
        ? { kind, name, enabled: true, config: { path, recursive } }
        : {
            kind,
            name,
            enabled: true,
            password,
            config: { host, port: Number(port), username, folder, since_days: Number(days) },
          },
    )
  }
  return (
    <form onSubmit={submit} className="mb-4 space-y-3 rounded-md border border-accent/40 bg-accent/5 p-4">
      <TextField label={t('sources.name')} value={name} onChange={(e) => setName(e.target.value)} required />
      {kind === 'folder' ? (
        <>
          <TextField label={t('sources.path')} value={path} onChange={(e) => setPath(e.target.value)} dir="ltr" required />
          <Toggle label={t('sources.recursive')} checked={recursive} onChange={setRecursive} />
        </>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <TextField label={t('sources.host')} value={host} onChange={(e) => setHost(e.target.value)} dir="ltr" placeholder="imap.example.com" required />
          <TextField label={t('sources.port')} value={port} onChange={(e) => setPort(e.target.value)} dir="ltr" inputMode="numeric" />
          <TextField label={t('sources.username')} value={username} onChange={(e) => setUsername(e.target.value)} dir="ltr" required />
          <TextField
            label={t('sources.password')}
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <TextField label={t('sources.folder')} value={folder} onChange={(e) => setFolder(e.target.value)} dir="ltr" />
          <TextField label={t('sources.sinceDays')} value={days} onChange={(e) => setDays(e.target.value)} dir="ltr" inputMode="numeric" />
        </div>
      )}
      {create.isError && <Alert>{describe(create.error)}</Alert>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onDone}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={create.isPending}>
          {t('common.save')}
        </Button>
      </div>
    </form>
  )
}
