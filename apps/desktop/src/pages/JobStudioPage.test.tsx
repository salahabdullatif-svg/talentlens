import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import { emptyFilters } from '../lib/search'
import type { Job, JobProfile, MatchItem, MatchRun, Taxonomy } from '../lib/types'
import { JobStudioPage } from './JobStudioPage'

// Fictional data only.
const taxonomy: Taxonomy = {
  version: 't', roles: [{ id: 'accountant', isco: '2411', en: 'Accountant' }], isco: [],
  skills: [{ id: 'ifrs', group: 'finance', en: 'IFRS' }], skill_groups: [], countries: [], regions: [],
  languages: [], industries: [], employer_groups: [],
}

const profile: JobProfile = {
  title: 'Senior Accountant', language: 'en', purpose: '', responsibilities: [], location: '', employment_type: '',
  min_years: 4, ideal_years: null, roles: ['accountant'],
  criteria: [
    { id: 'ifrs', kind: 'skill', label: 'IFRS', description: '', indicators: [], must_have: true, weight: 60, trainable: false,
      check: { ...emptyFilters(), skills_any: ['ifrs'] } },
    { id: 'lead', kind: 'competency', label: 'Leads a team', description: '', indicators: [], must_have: false, weight: 40, trainable: true, check: null },
  ],
}

const job: Job = {
  id: 'j1', title: 'Senior Accountant', status: 'open', origin: 'sample', current_version_id: 'v1', version: 1,
  profile, warnings: [], description: null, created_at: '', updated_at: '',
}

const run: MatchRun = {
  id: 'r1', job_id: 'j1', job_version_id: 'v1', job_version: 1, status: 'done', deep: true, top_n: 100, pool_id: null,
  pool_size: 1430, passed_knockout: 37, retrieved: 1, evaluated: 1, failed: 0, cost_usd: 0.04, error_code: null,
  error_message: null, started_at: '2026-12-01T00:00:00Z', finished_at: null,
  progress: { pending: 0, running: 0, done: 1, failed: 0, skipped: 0 }, tiers: { stretch: 1 }, hidden_gems: 1,
}

const item: MatchItem = {
  candidate_id: 'c1', retrieval_rank: 1, prescore: 80, prescore_detail: {}, status: 'done', score: 61, tier: 'stretch',
  hidden_gem: true, confidence: 0.7, cached: false, error_code: null, headline: 'Auditor', role: 'accountant',
  experience_months: 72, current_country: 'LB', name: null,
  result: {
    criteria: {
      ifrs: { score: 4, insufficient_evidence: false, rationale: 'Prepared IFRS statements.',
        evidence: [{ quote: 'Prepared IFRS financial statements', span: null, verified: true }] },
      lead: { score: 0, insufficient_evidence: true, rationale: '', evidence: [] },
    },
    score: 61, tier: 'stretch', gaps: ['lead'], trainable_gaps: ['lead'],
    transferable_skills: [{ skill: 'Audit planning', evidence: { quote: 'Planned audits', span: null, verified: true } }],
    hidden_gem: true, recommendation: 'The candidate has strong IFRS depth.', confidence: 0.7, notes: [],
    evidence_total: 2, evidence_found: 2, verify: [],
  },
}

function renderAt(path: string, engine: Record<string, unknown>) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/jobs/:id" element={<JobStudioPage />} />
            </Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

const baseEngine = () => ({
  taxonomy: vi.fn().mockResolvedValue(taxonomy),
  job: vi.fn().mockResolvedValue(job),
  jobWarnings: vi.fn().mockResolvedValue({ warnings: [] }),
  getSettings: vi.fn().mockResolvedValue({ local_only: false }),
  matchRuns: vi.fn().mockResolvedValue({ items: [run] }),
  matchResults: vi.fn().mockResolvedValue({ run, items: [item] }),
  updateJob: vi.fn().mockImplementation((_id: string, p: JobProfile) =>
    Promise.resolve({ ...job, profile: JSON.parse(JSON.stringify(p)), current_version_id: 'v2', version: 2, changed: true })),
})

describe('job studio', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('keeps weights at 100%, shows code-checked knock-outs and saves a new version', async () => {
    const engine = baseEngine()
    renderAt('/jobs/j1', engine)
    expect(await screen.findByText('Knock-out checked in code:')).toBeInTheDocument()
    expect(screen.getByText('Judged by the AI from the CV, with quotes.')).toBeInTheDocument()
    expect(screen.getByTestId('weight-total')).toHaveTextContent('Total 100%')
    fireEvent.change(screen.getByLabelText('Weight of IFRS'), { target: { value: '70' } })
    expect(screen.getByTestId('weight-total')).toHaveTextContent('Total 100%')
    const save = screen.getByRole('button', { name: 'Save as new version' })
    await userEvent.setup().click(save)
    await waitFor(() => expect(engine.updateJob).toHaveBeenCalled())
    const sent = engine.updateJob.mock.calls[0][1] as JobProfile
    expect(sent.criteria.map((c) => c.weight)).toEqual([70, 30])
    expect(await screen.findByText(/re-scored in the background/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save as new version' })).toBeDisabled()
  })

  it('shows tiers, hidden gems and per-criterion evidence; the human decides', async () => {
    renderAt('/jobs/j1?tab=matching', baseEngine())
    const results = await screen.findByRole('region', { name: 'Ranked candidates' })
    expect(screen.getByText('Tiers and scores are suggestions with evidence. You decide; nobody is rejected automatically.')).toBeInTheDocument()
    expect(within(results).getByTestId('match-score')).toHaveTextContent('Match 61')
    expect(within(results).getByText('Stretch candidate')).toBeInTheDocument()
    expect(within(results).getByText('Hidden gem')).toBeInTheDocument()
    await userEvent.setup().click(within(results).getByRole('button', { name: /Why/ }))
    expect(screen.getByText('The candidate has strong IFRS depth.')).toBeInTheDocument()
    expect(screen.getByText(/Prepared IFRS financial statements/)).toBeInTheDocument()
    expect(screen.getByLabelText('Quote found in the CV')).toBeInTheDocument()
    expect(screen.getByText('No evidence')).toBeInTheDocument()
    expect(screen.getByText('Audit planning')).toBeInTheDocument()
    expect(screen.getByText(/1430/)).toBeInTheDocument()
  })
})
