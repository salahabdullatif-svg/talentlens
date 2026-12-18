import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import { EngineApiError, type EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import { RestoreForm } from './BackupsCard'

function wrap(engine: object, ui: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>{ui}</EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

describe('RestoreForm', () => {
  it('verifies, then restores only after the replacement is confirmed', async () => {
    const engine = {
      verifyBackup: vi.fn().mockResolvedValue({ format: 'talentlens-backup/1', created_at: '2026-12-01T10:00:00+00:00', app_version: '0.8.0', integrity: 'ok' }),
      restoreBackup: vi.fn().mockResolvedValue({ status: 'restored', previous_data: 'pre-restore-x' }),
    }
    const done = vi.fn()
    wrap(engine, <RestoreForm initialPath="/media/usb/TalentLens-20261201-100000.tlbackup" onRestored={done} />)
    const user = userEvent.setup()
    const inputs = document.querySelectorAll('input')
    await user.type(inputs[2], 'correct-horse-42')
    const buttons = screen.getAllByRole('button')
    await user.click(buttons[0])
    await waitFor(() => expect(engine.verifyBackup).toHaveBeenCalledWith('/media/usb/TalentLens-20261201-100000.tlbackup', 'correct-horse-42', ''))
    expect(await screen.findByText(/0\.8\.0/)).toBeTruthy()
    expect(buttons[1]).toHaveProperty('disabled', true)
    await user.click(screen.getByRole('checkbox'))
    await user.click(buttons[1])
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(engine.restoreBackup).toHaveBeenCalledTimes(1)
  })

  it('shows the engine error for a wrong password', async () => {
    const engine = {
      verifyBackup: vi.fn().mockRejectedValue(new EngineApiError('invalid_password', 'Wrong password', 401)),
      restoreBackup: vi.fn(),
    }
    wrap(engine, <RestoreForm initialPath="/x/b.tlbackup" onRestored={vi.fn()} />)
    const user = userEvent.setup()
    await user.type(document.querySelectorAll('input')[2], 'nope-nope-1')
    await user.click(screen.getAllByRole('button')[0])
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(engine.restoreBackup).not.toHaveBeenCalled()
  })
})
