import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import { STAGES, type PipelineBoard, type PipelineCard, type Stage } from '../lib/types'
import { PipelinePage } from './PipelinePage'

// Fictional data only.
const card = (id: string, name: string, stage: Stage): PipelineCard => ({
  id, candidate_id: `c-${id}`, name, headline: 'Data engineer', experience_months: 60, stage, source: 'match',
  days_in_stage: 2, stale: false, score: 78, tier: 'strong', hidden_gem: false, notes: 0, rating: null,
  next_reminder: null, last_reason: null,
})

const board = (): PipelineBoard => {
  const columns = Object.fromEntries(STAGES.map((s) => [s, [] as PipelineCard[]])) as Record<Stage, PipelineCard[]>
  columns.new = [card('a1', 'Rana Khoury', 'new')]
  columns.shortlisted = [card('a2', 'Omar Najjar', 'shortlisted')]
  return { job: { id: 'j1', title: 'Data Engineer', status: 'open' }, stages: [...STAGES], columns, total: 2 }
}

function setup() {
  const engine = {
    jobs: vi.fn().mockResolvedValue({ items: [{ id: 'j1', title: 'Data Engineer', status: 'open', last_run_id: null }] }),
    pipeline: vi.fn().mockResolvedValue(board()),
    decisions: vi.fn().mockResolvedValue({ items: [] }),
    rediscovery: vi.fn().mockResolvedValue({ job_id: 'j1', items: [], considered: 0 }),
    moveApplication: vi.fn().mockResolvedValue({ id: 'a2', stage: 'interview' }),
    mailStatus: vi.fn().mockResolvedValue({ ready: false, missing: ['smtp_host'], password_set: false }),
    emailTemplates: vi.fn().mockResolvedValue({ items: [], variables: [] }),
  }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={['/pipeline?job=j1']}>
            <Routes><Route path="/pipeline" element={<PipelinePage />} /></Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
  return engine
}

describe('pipeline board', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('shows every stage as a column with its cards', async () => {
    setup()
    const kanban = await screen.findByTestId('kanban')
    for (const s of ['New', 'Screened', 'Shortlisted', 'Interview', 'Offer', 'Hired', 'Rejected', 'On hold'])
      expect(within(kanban).getByRole('region', { name: s })).toBeInTheDocument()
    expect(within(kanban).getAllByTestId('pipeline-card')).toHaveLength(2)
  })

  it('will not move a candidate without a reason, then logs the reason and offers an invitation draft', async () => {
    const engine = setup()
    await screen.findByText('Omar Najjar')
    await userEvent.click(screen.getByRole('button', { name: 'Move — Omar Najjar' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Interview' }))
    const confirm = within(dialog).getByRole('button', { name: 'Confirm decision' })
    expect(confirm).toBeDisabled()
    await userEvent.type(within(dialog).getByLabelText('Reason for this decision'), 'Strong SQL evidence; verify cloud')
    await userEvent.click(confirm)
    await waitFor(() =>
      expect(engine.moveApplication).toHaveBeenCalledWith('a2', 'interview', 'Strong SQL evidence; verify cloud'),
    )
    expect(await screen.findByRole('button', { name: 'Draft interview invitation' })).toBeInTheDocument()
  })
})
