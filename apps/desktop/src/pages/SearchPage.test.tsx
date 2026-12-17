import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { IntelligenceCardPanel } from '../components/IntelligenceCard'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import { emptyFilters, emptyQuery } from '../lib/search'
import type { CardView, Interpretation, SearchResult, Taxonomy } from '../lib/types'
import { SearchPage } from './SearchPage'

// Fictional data only.
const taxonomy: Taxonomy = {
  version: 't',
  roles: [{ id: 'accountant', isco: '2411', en: 'Accountant', ar: 'محاسب' }],
  isco: [],
  skills: [{ id: 'ifrs', group: 'finance', en: 'IFRS' }, { id: 'sap', group: 'erp', en: 'SAP' }],
  skill_groups: [],
  countries: [{ code: 'AE', en: 'United Arab Emirates' }],
  regions: [{ id: 'GCC', countries: ['AE'], en: 'Gulf (GCC)' }],
  languages: [{ code: 'en', en: 'English' }],
  industries: [],
  employer_groups: [],
}

const interpretation: Interpretation = {
  query: {
    ...emptyQuery(),
    semantic: '',
    filters: { ...emptyFilters(), roles: ['accountant'], skills_all: ['ifrs'], countries: ['GCC'], min_years: 5 },
  },
  chips: [],
  remainder: '',
  method: 'rules',
  ignored: ['female'],
  model: null,
  cached: false,
  fallback: null,
}

const result: SearchResult = {
  items: [
    {
      id: 'c1', name: null, role: 'accountant', isco: '2411', seniority: 3, experience_months: 96, education: 4,
      current_country: 'AE', headline: 'Senior Accountant', city: null, updated_at: '2026-12-01T00:00:00Z',
      confidence: 0.9, open_reviews: 0, skills: ['ifrs', 'sap'], languages: {}, countries: ['AE'], tags: [],
      match: {
        roles: ['accountant'], skills: ['ifrs'], countries: ['AE'], languages: [], industries: [], employer_groups: [],
        years: true, keyword: false, similarity: null, semantic_rank: null,
      },
      score: 0,
    },
  ],
  total: 1, took_ms: 4.2, semantic: false, terms: [], blind: true,
}

function renderWith(node: React.ReactNode, engine: Record<string, unknown>) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={['/search']}>
            <Routes>
              <Route path="/search" element={node} />
            </Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

describe('search page', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('turns a sentence into editable chips, shows ignored words and why each result matched', async () => {
    const engine = {
      taxonomy: vi.fn().mockResolvedValue(taxonomy),
      searchStatus: vi.fn().mockResolvedValue({ indexed: 1, embedded: 0, pending_embeddings: 0, indexing: false, taxonomy_version: 't', model: {}, semantic_ready: false }),
      getSettings: vi.fn().mockResolvedValue({ local_only: true }),
      tags: vi.fn().mockResolvedValue([]),
      pools: vi.fn().mockResolvedValue([{ id: 'p1', name: 'Finance Q1', description: null, kind: 'shortlist', count: 0, created_at: '', updated_at: '' }]),
      savedSearches: vi.fn().mockResolvedValue([]),
      interpret: vi.fn().mockResolvedValue(interpretation),
      search: vi.fn().mockResolvedValue(result),
      addToPool: vi.fn().mockResolvedValue({ added: 1 }),
    }
    const user = userEvent.setup()
    renderWith(<SearchPage />, engine)
    await user.type(screen.getByLabelText('Search request'), 'female accountants in the Gulf with IFRS, 5+ years')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    await waitFor(() => expect(engine.interpret).toHaveBeenCalledWith('female accountants in the Gulf with IFRS, 5+ years', false))
    const chips = await screen.findByTestId('filter-chips')
    await waitFor(() => expect(chips).toHaveTextContent('Accountant'))
    expect(chips).toHaveTextContent('IFRS')
    expect(chips).toHaveTextContent('Gulf (GCC)')
    expect(chips).toHaveTextContent('5+ years')
    expect(screen.getByTestId('ignored')).toHaveTextContent('female')
    expect(screen.getByText('AI reading is off (local-only mode)')).toBeInTheDocument()

    const row = await screen.findByTestId('result')
    expect(within(row).getByText('Candidate c1', { exact: false })).toBeInTheDocument()
    expect(within(row).getByTestId('why')).toHaveTextContent('Why: Accountant · United Arab Emirates · experience')

    // Removing a chip re-runs the search without that filter.
    await user.click(screen.getByRole('button', { name: 'Remove IFRS' }))
    await waitFor(() => {
      const last = engine.search.mock.calls.at(-1)![0]
      expect(last.filters.skills_all).toEqual([])
      expect(last.filters.roles).toEqual(['accountant'])
    })

    // Bulk add to a shortlist.
    await user.click(within(row).getByRole('checkbox'))
    await user.selectOptions(screen.getByLabelText('Add to pool…'), 'p1')
    await waitFor(() => expect(engine.addToPool).toHaveBeenCalledWith('p1', ['c1']))
  })
})

describe('intelligence card', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('shows the computed score, clickable verified evidence, unverified quotes and flags', async () => {
    const span = { page: 1, start: 0, end: 20, exact: true }
    const rating = (score: number, verified = true) => ({
      score, insufficient_evidence: false, weight: 20, rationale: 'Shown by two promotions.',
      evidence: [{ quote: verified ? 'Senior Accountant - Cedar' : 'Invented line', span: verified ? span : null, verified }],
    })
    const view: CardView = {
      latest: {
        id: 'k1', version_id: 'v1', status: 'done', prompt_version: 1, rubric_version: 1, model: 'test-model', cached: 0,
        score: 68.2, confidence: 0.8, error_code: null, error_message: null, created_at: '', updated_at: '2026-12-01T00:00:00Z',
        stale: false,
        card: {
          ratings: {
            career_progression: rating(3), achievement_density: rating(2, false), skill_depth_recency: rating(3),
            education_fit: { ...rating(2), weight: 10 }, stability: { ...rating(3), weight: 15 },
            cv_quality: { ...rating(0), weight: 15, insufficient_evidence: true },
          },
          executive_summary: ['The candidate is an accountant.'], narrative: 'A finance career.',
          strengths: [], development_areas: [], notes: [], model_confidence: 0.8, evidence_total: 6, evidence_found: 5,
          weights: {}, rubric_version: 1, language: 'en', score: 68.2, confidence: 0.8, flags: [], source: 'document',
        },
      },
      history: [],
      flags: [{ kind: 'gap', months: 24, start_ym: '2017-01', end_ym: '2018-12', items: [], evidence: [] }],
      weights: {},
    }
    const engine = { card: vi.fn().mockResolvedValue(view), reportError: vi.fn().mockResolvedValue({ id: 'f1' }) }
    const onEvidence = vi.fn()
    const user = userEvent.setup()
    renderWith(<IntelligenceCardPanel candidateId="c1" onEvidence={onEvidence} />, engine)

    expect(await screen.findByTestId('card-score')).toHaveTextContent('68')
    expect(screen.getByText('5 of 6 quotes found in the CV')).toBeInTheDocument()
    expect(screen.getByText('Not enough information')).toBeInTheDocument()
    expect(screen.getByText(/Not found in the CV: Invented line/)).toBeInTheDocument()
    await user.click(screen.getAllByTestId('evidence')[0])
    expect(onEvidence).toHaveBeenCalledWith(span)
    expect(screen.getByTestId('flags')).toHaveTextContent('24-month gap (2017-01 – 2018-12)')

    await user.click(screen.getByRole('button', { name: 'Report an error in this card' }))
    await user.type(screen.getByLabelText('What is wrong?'), 'Stability is overstated')
    await user.click(screen.getByRole('button', { name: 'Send report' }))
    await waitFor(() => expect(engine.reportError).toHaveBeenCalledWith('card', 'k1', 'Stability is overstated'))
  })
})
