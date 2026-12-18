import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { I18nProvider } from './i18n'
import type { EngineClient } from './lib/engine'
import { EngineProvider } from './lib/engine-context'
import { atLeast } from './lib/roles'
import { visibleNav } from './nav'
import { JoinForm, VaultScreen } from './pages/VaultScreen'

function wrap(engine: object, ui: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>{ui}</EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

describe('roles and navigation', () => {
  it('shows each role only what it can use', () => {
    const keys = (role?: Parameters<typeof visibleNav>[0]) => visibleNav(role).map((n) => n.key)
    expect(keys('hiring_manager')).toEqual(['jobs', 'pipeline', 'settings'])
    expect(keys('recruiter')).not.toContain('privacy')
    expect(keys('hr_manager')).toContain('privacy')
    expect(keys(undefined)).toEqual(keys('admin'))
    expect(atLeast('recruiter', 'hr_manager')).toBe(false)
    expect(atLeast('admin', 'hr_manager')).toBe(true)
  })
})

describe('sign-in with accounts', () => {
  it('asks for the user name and never offers to remember the device', async () => {
    const engine = { vaultUnlock: vi.fn().mockResolvedValue({}), startDemo: vi.fn() }
    const done = vi.fn()
    wrap(engine, <VaultScreen mode="unlock" keychain multiUser onDone={done} />)
    expect(screen.queryByRole('checkbox')).toBeNull()
    const user = userEvent.setup()
    const [name, password] = document.querySelectorAll('input')
    await user.type(name, 'lina')
    await user.type(password, 'correct-horse-42')
    await user.click(screen.getByRole('button', { name: /unlock|فتح/i }))
    await waitFor(() => expect(engine.vaultUnlock).toHaveBeenCalledWith('correct-horse-42', false, 'lina'))
    expect(done).toHaveBeenCalled()
  })

  it('joins a workspace from a sync folder', async () => {
    const engine = { syncJoin: vi.fn().mockResolvedValue({ enabled: true }) }
    const done = vi.fn()
    wrap(engine, <JoinForm onJoined={done} />)
    const user = userEvent.setup()
    const [folder, , password] = document.querySelectorAll('input')
    await user.type(folder, '/mnt/shared/talentlens ')
    await user.type(password, 'correct-horse-42')
    await user.click(screen.getByRole('button'))
    await waitFor(() => expect(engine.syncJoin).toHaveBeenCalledWith('/mnt/shared/talentlens', 'correct-horse-42', undefined))
    expect(done).toHaveBeenCalled()
  })
})
