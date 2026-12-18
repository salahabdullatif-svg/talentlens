import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CandidatePrivacyPanel } from '../components/CandidatePrivacy'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import type { CandidatePrivacy, FairnessReport } from '../lib/types'
import { PrivacyPage } from './PrivacyPage'

// Fictional data only.
const gender: FairnessReport = {
  job_id: 'j1', attribute: 'gender', outcome: 'advanced', population: 24, declared: 24, undeclared: 0,
  groups: [
    { group: 'woman', n: 10, selected: 2, rate: 0.2, mean_score: null, comparable: true, impact_ratio: 0.333, below_four_fifths: true },
    { group: 'man', n: 10, selected: 6, rate: 0.6, mean_score: null, comparable: true, impact_ratio: 1, below_four_fifths: false },
    { group: 'other', n: 4, selected: 1, rate: 0.25, mean_score: null, comparable: false, impact_ratio: null, below_four_fifths: false },
  ],
  flagged: ['woman'], status: 'warning', threshold: 0.8, min_group: 5,
}
const insufficient = (attribute: FairnessReport['attribute']): FairnessReport => ({
  ...gender, attribute, groups: [], flagged: [], status: 'insufficient',
})

function wrap(engine: object, ui: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter>{ui}</MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

function pageEngine() {
  return {
    retention: vi.fn().mockResolvedValue({
      cutoff: '2024-12-17', action: 'anonymize', months: 24, auto: true, last_run: null,
      items: [{ candidate_id: 'c1', headline: 'Accountant', last_activity: '2023-01-02T00:00:00Z', reason: 'retention_expired' }],
      kept: { in_process: 3, hold: 1 },
      counts: { total: 40, anonymized: 2, consent_given: 30, consent_withdrawn: 1, on_hold: 1 },
    }),
    applyRetention: vi.fn().mockResolvedValue({ processed: 1, items: [], kept: { in_process: 3, hold: 1 } }),
    fairness: vi.fn().mockResolvedValue({
      items: [{ job_id: 'j1', title: 'Data Engineer', status: 'warning', population: 24, declared: 24, flags: [] }],
      threshold: 0.8, min_group: 5,
    }),
    jobFairness: vi.fn().mockResolvedValue({
      items: [gender, insufficient('age_band'), insufficient('nationality'), insufficient('disability')],
      snapshots: [],
    }),
    fairnessSnapshot: vi.fn(),
    auditLog: vi.fn().mockResolvedValue({
      items: [{ id: 'a1', at: '2026-12-17T10:00:00Z', actor: 'local-user', action: 'candidate.viewed',
                entity_type: 'candidate', entity_id: 'c1abcdef', details: { blind: true }, hash: 'x' }],
      total: 1, actions: ['candidate.viewed', 'vault.created'],
    }),
    verifyAudit: vi.fn().mockResolvedValue({ ok: false, entries: 9, broken_at: 'a1b2c3d4e5', reason: 'altered' }),
  }
}

describe('privacy centre', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('shows the four-fifths warning and leaves small groups uncompared', async () => {
    wrap(pageEngine(), <PrivacyPage />)
    const table = await screen.findByTestId('fairness-gender')
    expect(within(table).getByText('Warning')).toBeInTheDocument()
    expect(within(table).getByText(/0\.33 · below four-fifths/)).toBeInTheDocument()
    expect(within(table).getByText('too few')).toBeInTheDocument()
    expect(screen.getByTestId('fairness-age_band')).toHaveTextContent('Not enough data')
  })

  it('applies retention only after confirmation and reports a broken audit chain', async () => {
    const engine = pageEngine()
    wrap(engine, <PrivacyPage />)
    expect(await screen.findByText(/Kept: 3 in an open hiring process, 1 on legal hold/)).toBeInTheDocument()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    await userEvent.click(screen.getByRole('button', { name: 'Apply now' }))
    expect(engine.applyRetention).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Apply now' }))
    await waitFor(() => expect(engine.applyRetention).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('1 candidates processed.')).toBeInTheDocument()
    confirm.mockRestore()

    await userEvent.click(screen.getByRole('button', { name: 'Verify integrity' }))
    expect(await screen.findByText(/The log was altered \(an entry was changed\)/)).toBeInTheDocument()
    expect(screen.getByTestId('audit-table')).toHaveTextContent('candidate.viewed')
  })
})

describe('candidate privacy tab', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  const privacy: CandidatePrivacy = {
    id: 'c1', consent_status: 'unknown', consent_at: null, consent_note: null, hold_until: null,
    anonymized_at: null, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', self_id: null,
    sources: [{ id: 'd1', filename: 'cv.pdf', created_at: '2026-01-01T00:00:00Z', source_ref: null, source_name: null, channel: 'upload' }],
    retention_months: 24, retention_action: 'anonymize',
  }

  it('sends self-identification only when it was touched, and warns on withdrawn consent', async () => {
    const engine = {
      privacy: vi.fn().mockResolvedValue(privacy),
      savePrivacy: vi.fn().mockImplementation((_id, body) => Promise.resolve({ ...privacy, ...body, updated_at: 'x' })),
    }
    wrap(engine, <CandidatePrivacyPanel candidateId="c1" />)
    await userEvent.selectOptions(await screen.findByLabelText('Consent'), 'given')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(engine.savePrivacy).toHaveBeenCalledTimes(1))
    expect(engine.savePrivacy.mock.calls[0][1]).not.toHaveProperty('self_id')

    await userEvent.selectOptions(await screen.findByLabelText('Gender'), 'woman')
    await userEvent.selectOptions(screen.getByLabelText('Consent'), 'withdrawn')
    expect(screen.getByText(/will be erased completely/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(engine.savePrivacy).toHaveBeenCalledTimes(2))
    expect(engine.savePrivacy.mock.calls[1][1].self_id).toEqual({ gender: 'woman', age_band: null, nationality: null, disability: null })
    expect(screen.getByTestId('sources')).toHaveTextContent('Upload')
  })
})
