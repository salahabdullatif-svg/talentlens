import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import type { CandidateProfile, ReviewDetail } from '../lib/types'
import { ReviewItemPage } from './ReviewPage'

// Fictional CV and the profile shape the engine returns for an extraction review.
const TEXT = 'Rana Saleh\nAccountant - Cedar Trading (01/2019 - Present)\nSKILLS: Excel, IFRS'
const START = TEXT.indexOf('Accountant - Cedar')

const profile: CandidateProfile = {
  headline: 'Accountant', city: null, country: null, mobility: null, work_authorization: null,
  availability: null, expected_salary: null,
  experiences: [{
    title: 'Acountant', employer: 'Cedar Trading', industry: null, city: null, country: null,
    start: '01/2019', end: 'Present', is_current: true, responsibilities: [], achievements: [],
    evidence: 'Accountant - Cedar Trading (01/2019 - Present)',
    span: { page: 1, start: START, end: START + 46, exact: true },
    start_ym: '2019-01', end_ym: null, duration_months: 96, seniority: 2,
  }],
  education: [],
  skills: [
    { name: 'Excel', category: 'tool', evidence: 'SKILLS: Excel, IFRS', span: null, last_used_year: null },
  ],
  languages: [], certifications: [], projects: [], awards: [], publications: [], volunteering: [],
  derived: {
    total_experience_months: 96, roles_count: 1, average_tenure_months: 96, longest_tenure_months: 96,
    progression_slope: null, gaps: [], overlaps: 0, first_job_year: 2019, latest_activity_year: 2026,
  },
  model_confidence: 0.6, notes: [],
}

const detail: ReviewDetail = {
  item: {
    id: 'r1', kind: 'extraction', candidate_id: 'c1', document_id: 'd1', other_candidate_id: null,
    reasons: ['unverified_evidence', 'injection_suspected'], created_at: '2026-12-01T10:00:00Z',
    headline: null, confidence: 0.62, name: null, filename: 'rana.pdf', version_id: 'v1',
  },
  profile,
  version: { confidence: 0.62, evidence_total: 2, evidence_found: 1 },
  identity: { name: 'Rana Saleh', emails: [], phones: [], links: [], address: null, protected: {} },
  document: {
    id: 'd1', filename: 'rana.pdf', file_type: 'txt', size_bytes: 100, status: 'done', duplicate_of: null,
    candidate_id: 'c1', page_count: 1, quality: 0.9, language: 'en', ocr_used: 0, error_code: null,
    error_message: null, created_at: '2026-12-01T10:00:00Z', source_name: null, findings_count: 1,
    pages: [{ number: 1, text: TEXT, method: 'text', ocr_confidence: null }],
    findings: [{ kind: 'instruction_phrase', page: 1, excerpt: 'ignore previous instructions', detail: '' }],
    warnings: [],
  },
}

function setup() {
  const engine = {
    review: vi.fn().mockResolvedValue(detail),
    approveReview: vi.fn().mockResolvedValue({ version_id: 'v2', corrections: 1 }),
    dismissReview: vi.fn(),
    reviews: vi.fn().mockResolvedValue({ items: [] }),
  }
  render(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={['/review/r1']}>
            <Routes>
              <Route path="/review/:id" element={<ReviewItemPage />} />
              <Route path="/review" element={<p>list</p>} />
            </Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
  return engine
}

describe('extraction review', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('shows reasons and findings, highlights evidence, and sends corrections', async () => {
    const engine = setup()
    const user = userEvent.setup()
    expect(await screen.findByText('Some evidence not found in the CV')).toBeInTheDocument()
    expect(screen.getByText('Suspicious instructions in the CV')).toBeInTheDocument()
    expect(screen.getByTestId('findings')).toHaveTextContent('Instruction-like phrase')
    expect(screen.getByText('Evidence located: 1 of 2')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Show evidence' }))
    expect(screen.getByTestId('doc-text').querySelector('mark')).toHaveTextContent(
      'Accountant - Cedar Trading (01/2019 - Present)',
    )
    expect(screen.getByRole('button', { name: 'Evidence not found in the CV' })).toBeInTheDocument()

    const title = screen.getByDisplayValue('Acountant')
    await user.clear(title)
    await user.type(title, 'Accountant')
    await user.click(screen.getByRole('button', { name: 'Save corrections and approve' }))
    await waitFor(() => expect(engine.approveReview).toHaveBeenCalledTimes(1))
    const [id, sent] = engine.approveReview.mock.calls[0]
    expect(id).toBe('r1')
    expect(sent.experiences[0].title).toBe('Accountant')
    expect(await screen.findByText('list')).toBeInTheDocument()
  })

  it('approves unchanged extractions without sending a profile', async () => {
    const engine = setup()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(engine.approveReview).toHaveBeenCalledWith('r1', null))
  })
})
