import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, FlaskConical } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { HashRouter, Route, Routes } from 'react-router-dom'
import { CommandPalette } from './components/CommandPalette'
import { Shell } from './components/Shell'
import { Button } from './components/ui/button'
import { I18nProvider, useI18n } from './i18n'
import { EngineClient, resolveConnection } from './lib/engine'
import { EngineProvider, useEngine } from './lib/engine-context'
import { useMe } from './lib/roles'
import { applyTheme, storedTheme, useSystemThemeListener } from './lib/theme'
import { NAV } from './nav'
import { CandidateDetailPage } from './pages/CandidateDetailPage'
import { CandidatesPage } from './pages/CandidatesPage'
import { ComparePage } from './pages/ComparePage'
import { InsightsPage } from './pages/InsightsPage'
import { AssistantPage } from './pages/AssistantPage'
import { PipelinePage } from './pages/PipelinePage'
import { PrivacyPage } from './pages/PrivacyPage'
import { Dashboard } from './pages/Dashboard'
import { EmptySection } from './pages/EmptySection'
import { ReviewItemPage, ReviewListPage } from './pages/ReviewPage'
import { SearchPage } from './pages/SearchPage'
import { JobsPage } from './pages/JobsPage'
import { JobStudioPage } from './pages/JobStudioPage'
import { MatchingPage } from './pages/MatchingPage'
import { SettingsPage } from './pages/SettingsPage'
import { VaultScreen } from './pages/VaultScreen'

applyTheme(storedTheme())

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <EngineGate />
      </I18nProvider>
    </QueryClientProvider>
  )
}

function EngineGate() {
  const { t } = useI18n()
  useSystemThemeListener()
  const conn = useQuery({
    queryKey: ['connection'],
    queryFn: async () => new EngineClient(await resolveConnection()),
    retry: 20,
    retryDelay: 500,
  })
  if (conn.data) {
    return (
      <EngineProvider client={conn.data}>
        <VaultGate />
      </EngineProvider>
    )
  }
  return (
    <div className="flex h-full flex-col items-center justify-center gap-4 text-sm text-muted">
      <p role="status">{conn.isError ? t('engine.unavailable') : t('engine.connecting')}</p>
      {conn.isError && <Button onClick={() => conn.refetch()}>{t('common.retry')}</Button>}
    </div>
  )
}

function VaultGate() {
  const engine = useEngine()
  const qc = useQueryClient()
  const { t, setLang } = useI18n()
  const health = useQuery({ queryKey: ['health'], queryFn: engine.health })

  const refresh = useCallback(() => qc.invalidateQueries(), [qc])

  // Once unlocked, the encrypted settings are authoritative for language and theme.
  useEffect(() => {
    if (!health.data?.vault.unlocked) return
    engine.getSettings().then((s) => {
      setLang(s.language)
      applyTheme(s.theme)
    }, () => undefined)
  }, [health.data?.vault.unlocked, engine, setLang])

  if (health.isError) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted">
        <Button onClick={() => health.refetch()}>{t('common.retry')}</Button>
      </div>
    )
  }
  if (!health.data) return null
  const { initialized, unlocked, keychain, demo, multi_user } = health.data.vault
  if (!unlocked)
    return <VaultScreen mode={initialized ? 'unlock' : 'setup'} keychain={keychain} multiUser={multi_user} onDone={refresh} />
  return (
    <HashRouter>
      <Workspace
        demo={demo}
        onLock={async (forget) => {
          await engine.vaultLock(forget)
          await qc.resetQueries()
        }}
      />
    </HashRouter>
  )
}

/** Locks the vault after `minutes` without keyboard, mouse or touch activity (0 = never). */
function useIdleLock(minutes: number, lock: () => void) {
  const lockRef = useRef(lock)
  useEffect(() => {
    lockRef.current = lock
  }, [lock])
  useEffect(() => {
    if (!minutes) return
    let last = Date.now()
    const touch = () => {
      last = Date.now()
    }
    const events = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'] as const
    for (const e of events) window.addEventListener(e, touch, { passive: true })
    const timer = window.setInterval(() => {
      if (Date.now() - last >= minutes * 60_000) lockRef.current()
    }, 15_000)
    return () => {
      window.clearInterval(timer)
      for (const e of events) window.removeEventListener(e, touch)
    }
  }, [minutes])
}

function Workspace({ demo, onLock }: { demo: boolean; onLock: (forget: boolean) => void }) {
  const { t } = useI18n()
  const engine = useEngine()
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => engine.getSettings() })
  useIdleLock(settings.data?.auto_lock_minutes ?? 0, () => onLock(false))
  const [paletteOpen, setPaletteOpen] = useState(false)
  const viewer = useMe()?.role === 'hiring_manager'
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <Shell onLock={() => onLock(false)} onOpenPalette={() => setPaletteOpen(true)}>
      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} />}
      {demo && (
        <div role="status" data-testid="demo-banner"
          className="flex flex-wrap items-center gap-3 border-b border-warn/40 bg-warn/10 px-8 py-2 text-sm">
          <FlaskConical className="size-4 text-warn" aria-hidden />
          <span className="font-medium">{t('demo.banner')}</span>
          <span className="text-muted">{t('demo.bannerHint')}</span>
          <Button variant="secondary" className="ms-auto" onClick={() => onLock(false)}>{t('demo.leave')}</Button>
        </div>
      )}
      {viewer && (
        <div role="status" data-testid="viewer-banner"
          className="flex items-center gap-3 border-b border-border bg-surface px-8 py-2 text-sm">
          <Eye className="size-4 text-muted" aria-hidden />
          <span>{t('roles.viewerBanner')}</span>
        </div>
      )}
      <Routes>
        <Route path="/" element={viewer ? <JobsPage /> : <Dashboard />} />
        <Route path="/settings" element={<SettingsPage onLock={onLock} />} />
        <Route path="/candidates" element={<CandidatesPage />} />
        <Route path="/candidates/:id" element={<CandidateDetailPage />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/jobs/:id" element={<JobStudioPage />} />
        <Route path="/matching" element={<MatchingPage />} />
        <Route path="/compare" element={<ComparePage />} />
        <Route path="/insights" element={<InsightsPage />} />
        <Route path="/pipeline" element={<PipelinePage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/assistant" element={<AssistantPage />} />
        <Route path="/review" element={<ReviewListPage />} />
        <Route path="/review/:id" element={<ReviewItemPage />} />
        {NAV.filter((n) => n.milestone).map((n) => (
          <Route key={n.key} path={n.path} element={<EmptySection item={n} />} />
        ))}
      </Routes>
    </Shell>
  )
}
