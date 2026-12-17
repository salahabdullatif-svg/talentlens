import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import { HashRouter, Route, Routes } from 'react-router-dom'
import { CommandPalette } from './components/CommandPalette'
import { Shell } from './components/Shell'
import { Button } from './components/ui/button'
import { I18nProvider, useI18n } from './i18n'
import { EngineClient, resolveConnection } from './lib/engine'
import { EngineProvider, useEngine } from './lib/engine-context'
import { applyTheme, storedTheme, useSystemThemeListener } from './lib/theme'
import { NAV } from './nav'
import { CandidateDetailPage } from './pages/CandidateDetailPage'
import { CandidatesPage } from './pages/CandidatesPage'
import { ComparePage } from './pages/ComparePage'
import { InsightsPage } from './pages/InsightsPage'
import { AssistantPage } from './pages/AssistantPage'
import { PipelinePage } from './pages/PipelinePage'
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
  const { initialized, unlocked, keychain } = health.data.vault
  if (!unlocked) return <VaultScreen mode={initialized ? 'unlock' : 'setup'} keychain={keychain} onDone={refresh} />
  return (
    <HashRouter>
      <Workspace
        onLock={async (forget) => {
          await engine.vaultLock(forget)
          await qc.resetQueries()
        }}
      />
    </HashRouter>
  )
}

function Workspace({ onLock }: { onLock: (forget: boolean) => void }) {
  const [paletteOpen, setPaletteOpen] = useState(false)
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
      <Routes>
        <Route path="/" element={<Dashboard />} />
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
