import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FolderSync, RefreshCw, UserPlus, Users } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useI18n } from '../i18n'
import { EngineApiError } from '../lib/engine'
import { useEngine } from '../lib/engine-context'
import { ROLES, useMe } from '../lib/roles'
import type { Role, UserItem } from '../lib/types'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert, SelectField, TextField } from './ui/field'

function useDescribe() {
  const { t, errorText } = useI18n()
  return (e: unknown) => (e instanceof EngineApiError ? errorText(e.code, e.message) : t('common.error'))
}

function when(iso: string | null | undefined, lang: string) {
  return iso ? new Date(iso).toLocaleString(lang === 'ar' ? 'ar' : 'en') : '—'
}

/** The signed-in person changes their own password (accounts on only). */
export function AccountCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const me = useMe()
  const describe = useDescribe()
  const [current, setCurrent] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [mismatch, setMismatch] = useState(false)
  const change = useMutation({
    mutationFn: () => engine.changeMyPassword(current, password),
    onSuccess: () => {
      setCurrent('')
      setPassword('')
      setConfirm('')
    },
  })
  if (!me?.user) return null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setMismatch(password !== confirm)
    if (password === confirm) change.mutate()
  }

  return (
    <Card>
      <CardHeader title={t('account.title')}
        description={`${me.user.display_name} · ${me.user.username} · ${t(`roles.${me.user.role}`)}`} />
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-3" data-testid="account-form">
        <TextField label={t('account.current')} type="password" autoComplete="current-password" dir="ltr"
          value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <TextField label={t('account.new')} type="password" autoComplete="new-password" dir="ltr"
          hint={t('vault.rules')} value={password} onChange={(e) => setPassword(e.target.value)} required />
        <TextField label={t('vault.confirm')} type="password" autoComplete="new-password" dir="ltr"
          value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
        <div className="sm:col-span-3 flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={change.isPending || !current || !password}>{t('account.change')}</Button>
          {mismatch && <span className="text-sm text-danger">{t('vault.mismatch')}</span>}
          {change.isSuccess && <span className="text-sm text-ok" role="status">{t('account.changed')}</span>}
        </div>
        {change.error && <div className="sm:col-span-3"><Alert>{describe(change.error)}</Alert></div>}
      </form>
    </Card>
  )
}

const roleOptions = (t: (k: string) => string) => ROLES.map((r) => ({ value: r, label: t(`roles.${r}`) }))

/** Admin: turn accounts on, add people, change roles, deactivate, reset passwords. */
export function UsersCard() {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribe()
  const list = useQuery({ queryKey: ['users'], queryFn: engine.listUsers })
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['users'] })
    void qc.invalidateQueries({ queryKey: ['me'] })
    void qc.invalidateQueries({ queryKey: ['health'] })
  }

  if (!list.data) return null
  return (
    <Card>
      <div id="users" />
      <CardHeader title={<span className="inline-flex items-center gap-2"><Users className="size-4" aria-hidden />{t('users.title')}</span>}
        description={t(list.data.enabled ? 'users.bodyOn' : 'users.bodyOff')} />
      {list.data.enabled ? (
        <div className="space-y-6">
          <ul className="divide-y divide-border rounded-md border border-border" data-testid="user-list">
            {list.data.items.map((u) => (
              <UserRow key={u.id} user={u} onChanged={refresh} />
            ))}
          </ul>
          <NewUserForm onCreated={refresh} />
        </div>
      ) : (
        <EnableForm onEnabled={refresh} describe={describe} />
      )}
    </Card>
  )
}

function EnableForm({ onEnabled, describe }: { onEnabled: () => void; describe: (e: unknown) => string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const enable = useMutation({
    mutationFn: () => engine.enableAccounts({ username: username.trim(), display_name: displayName.trim(), password }),
    onSuccess: onEnabled,
  })
  return (
    <form className="space-y-4" data-testid="enable-accounts"
      onSubmit={(e) => {
        e.preventDefault()
        enable.mutate()
      }}>
      <Alert tone="warn">{t('users.enableWarn')}</Alert>
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField label={t('vault.username')} autoComplete="off" dir="ltr" value={username}
          onChange={(e) => setUsername(e.target.value)} required />
        <TextField label={t('users.displayName')} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        <TextField label={t('vault.password')} type="password" autoComplete="new-password" dir="ltr"
          hint={t('users.vaultPasswordHint')} value={password} onChange={(e) => setPassword(e.target.value)} required />
      </div>
      {enable.error && <Alert>{describe(enable.error)}</Alert>}
      <Button type="submit" disabled={enable.isPending || !username.trim() || !password}>{t('users.enable')}</Button>
    </form>
  )
}

function UserRow({ user, onChanged }: { user: UserItem; onChanged: () => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribe()
  const [resetting, setResetting] = useState(false)
  const [password, setPassword] = useState('')
  const update = useMutation({
    mutationFn: (body: { role?: Role; active?: boolean }) => engine.updateUser(user.id, body),
    onSuccess: onChanged,
  })
  const reset = useMutation({
    mutationFn: () => engine.resetPassword(user.id, password),
    onSuccess: () => {
      setPassword('')
      setResetting(false)
    },
  })
  return (
    <li className="space-y-2 px-4 py-3" data-testid={`user-${user.username}`}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-40 flex-1">
          <div className={user.active ? 'font-medium' : 'font-medium text-muted line-through'}>{user.display_name}</div>
          <div className="text-xs text-muted" dir="ltr">{user.username}</div>
        </div>
        <select aria-label={t('users.role')} value={user.role} disabled={update.isPending || !user.active}
          onChange={(e) => update.mutate({ role: e.target.value as Role })}
          className="rounded-md border border-border bg-surface px-2 py-1.5 text-sm">
          {roleOptions(t).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        <Button variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ active: !user.active })}>
          {t(user.active ? 'users.deactivate' : 'users.activate')}
        </Button>
        {user.active && (
          <Button variant="ghost" onClick={() => setResetting((r) => !r)}>{t('users.reset')}</Button>
        )}
      </div>
      {resetting && (
        <form className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            reset.mutate()
          }}>
          <TextField label={t('account.new')} type="password" autoComplete="new-password" dir="ltr"
            value={password} onChange={(e) => setPassword(e.target.value)} required />
          <Button type="submit" disabled={reset.isPending || !password}>{t('users.resetSave')}</Button>
        </form>
      )}
      {reset.isSuccess && <div className="text-sm text-ok" role="status">{t('account.changed')}</div>}
      {(update.error || reset.error) && <Alert>{describe(update.error ?? reset.error)}</Alert>}
    </li>
  )
}

function NewUserForm({ onCreated }: { onCreated: () => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const describe = useDescribe()
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [role, setRole] = useState<Role>('recruiter')
  const [password, setPassword] = useState('')
  const create = useMutation({
    mutationFn: () => engine.createUser({ username: username.trim(), display_name: displayName.trim(), role, password }),
    onSuccess: () => {
      setUsername('')
      setDisplayName('')
      setPassword('')
      onCreated()
    },
  })
  return (
    <form className="space-y-3 border-t border-border pt-5" data-testid="new-user"
      onSubmit={(e) => {
        e.preventDefault()
        create.mutate()
      }}>
      <h3 className="flex items-center gap-2 text-sm font-semibold"><UserPlus className="size-4" aria-hidden />{t('users.add')}</h3>
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label={t('vault.username')} autoComplete="off" dir="ltr" value={username}
          onChange={(e) => setUsername(e.target.value)} required />
        <TextField label={t('users.displayName')} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        <SelectField label={t('users.role')} value={role} options={roleOptions(t)}
          onChange={(e) => setRole(e.target.value as Role)} />
        <TextField label={t('users.initialPassword')} type="password" autoComplete="new-password" dir="ltr"
          hint={t('vault.rules')} value={password} onChange={(e) => setPassword(e.target.value)} required />
      </div>
      <p className="text-xs text-muted">{t(`roles.${role}Hint`)}</p>
      {create.error && <Alert>{describe(create.error)}</Alert>}
      <Button type="submit" disabled={create.isPending || !username.trim() || !password}>{t('users.create')}</Button>
    </form>
  )
}

/** Admin: share this workspace with other computers through an encrypted shared folder. */
export function SyncCard() {
  const { t, lang } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribe()
  const status = useQuery({ queryKey: ['sync'], queryFn: engine.syncStatus, refetchInterval: 15_000 })
  const [folder, setFolder] = useState('')
  const done = (s: unknown) => {
    qc.setQueryData(['sync'], s)
    void qc.invalidateQueries({ queryKey: ['settings'] })
  }
  const enable = useMutation({ mutationFn: () => engine.syncEnable(folder.trim()), onSuccess: done })
  const disable = useMutation({ mutationFn: engine.syncDisable, onSuccess: done })
  const now = useMutation({
    mutationFn: engine.syncNow,
    onSuccess: (s) => {
      done(s)
      if (s.result.received) void qc.invalidateQueries()
    },
  })
  const s = status.data
  if (!s) return null
  const error = enable.error ?? disable.error ?? now.error

  return (
    <Card>
      <div id="sync" />
      <CardHeader title={<span className="inline-flex items-center gap-2"><FolderSync className="size-4" aria-hidden />{t('sync.title')}</span>}
        description={t('sync.body')} />
      {s.enabled ? (
        <div className="space-y-4" data-testid="sync-on">
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
            <div><dt className="text-muted">{t('sync.folder')}</dt><dd dir="ltr" className="break-all">{s.folder}</dd></div>
            <div><dt className="text-muted">{t('sync.device')}</dt><dd dir="ltr">{s.device ?? '—'}</dd></div>
            <div><dt className="text-muted">{t('sync.lastOk')}</dt><dd data-testid="sync-last-ok">{when(s.last_ok, lang)}</dd></div>
            <div><dt className="text-muted">{t('sync.pending')}</dt><dd>{s.pending ?? 0}</dd></div>
            <div><dt className="text-muted">{t('sync.snapshot')}</dt><dd>{when(s.snapshot_at, lang)}</dd></div>
            <div>
              <dt className="text-muted">{t('sync.peers')}</dt>
              <dd>
                {s.peers?.length ? (
                  <ul>
                    {s.peers.map((p) => (
                      <li key={p.device}><span dir="ltr">{p.device}</span> · {when(p.last_seen, lang)}</li>
                    ))}
                  </ul>
                ) : t('sync.noPeers')}
              </dd>
            </div>
          </dl>
          {s.last_error && <Alert tone="warn">{describe(new EngineApiError(s.last_error.code, s.last_error.message, 409))}</Alert>}
          {now.data && (
            <div className="text-sm text-ok" role="status">
              {t('sync.result', { sent: now.data.result.sent, received: now.data.result.received })}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => now.mutate()} disabled={now.isPending}>
              <RefreshCw className="size-4" aria-hidden />{now.isPending ? t('sync.running') : t('sync.now')}
            </Button>
            <Button variant="secondary" onClick={() => disable.mutate()} disabled={disable.isPending}>{t('sync.disable')}</Button>
          </div>
        </div>
      ) : (
        <form className="space-y-4" data-testid="sync-off"
          onSubmit={(e) => {
            e.preventDefault()
            enable.mutate()
          }}>
          <TextField label={t('sync.folder')} hint={t('sync.folderHint')} dir="ltr" value={folder}
            onChange={(e) => setFolder(e.target.value)} required />
          <Alert tone="warn">{t('sync.enableWarn')}</Alert>
          <Button type="submit" disabled={enable.isPending || !folder.trim()}>{t('sync.enable')}</Button>
        </form>
      )}
      {error && <div className="mt-3"><Alert>{describe(error)}</Alert></div>}
    </Card>
  )
}
