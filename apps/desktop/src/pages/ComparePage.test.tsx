import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import type { CompareCandidate, ComparisonView } from '../lib/types'
import { ComparePage } from './ComparePage'

// Fictional data only.
const criteria = [
  { id: 'python', kind: 'skill' as const, label: 'Python', description: '', indicators: [], must_have: true, weight: 50, trainable: false },
  { id: 'sql', kind: 'skill' as const, label: 'SQL', description: '', indicators: [], must_have: false, weight: 30, trainable: false },
  { id: 'cloud', kind: 'skill' as const, label: 'Cloud', description: '', indicators: [], must_have: false, weight: 20, trainable: true },
]

function person(id: string, name: string, score: number | null): CompareCandidate {
  const done = score != null
  return {
    candidate_id: id, name, headline: 'Data engineer', role: null, experience_months: 48, availability: '',
    expected_salary: '2,500 USD', status: done ? 'done' : 'not_evaluated', score, tier: done ? 'strong' : null,
    hidden_gem: false, confidence: 0.7, knockouts_failed: [], strengths: [],
    risks: done ? [] : [{ code: 'knockout', criterion_id: 'python', label: 'Python' }],
    result: done ? {
      criteria: Object.fromEntries(criteria.map((c) => [c.id, { score: 3, insufficient_evidence: false, rationale: 'ok', evidence: [] }])),
      score: score!, tier: 'strong', gaps: [], trainable_gaps: [], transferable_skills: [], hidden_gem: false,
      recommendation: '', confidence: 0.7, notes: [], evidence_total: 0, evidence_found: 0, verify: [],
    } : null,
  }
}

const view = (third: number | null): ComparisonView => ({
  job: { id: 'j1', title: 'Data Engineer', version: 1, version_id: 'v1', budget: '3,000 USD', criteria },
  candidates: [person('a', 'Rana Khoury', 80), person('b', 'Omar Najjar', 77), person('c', 'Ziad Farah', third)],
  close_pairs: [{ a: 'a', b: 'b', gap: 3 }],
  pairwise: [],
  tie_margin: 5,
})

function renderAt(engine: Record<string, unknown>) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={['/compare?job=j1&ids=a,b,c']}>
            <Routes><Route path="/compare" element={<ComparePage />} /></Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
}

const memo = {
  id: 'm1', job_id: 'j1', job: { title: 'Data Engineer', version: 1 }, budget: '', candidates: [],
  recommended: '#2', pick: '#2', headline: '#2 leads on SQL.', reasoning: ['#2 is stronger on SQL than #1.'],
  risks: [], next_steps: [], evidence: [], confidence: 0.6, model: 'test-model', prompt_version: 1,
  at: '2026-12-17T10:00:00Z', language: 'en', created_at: '2026-12-17T10:00:00Z', ai_run_id: 'r1',
  display: { '#1': 'Rana Khoury', '#2': 'Omar Najjar', '#3': 'Ziad Farah' },
}

const baseEngine = (v: ComparisonView, localOnly = false) => ({
  jobs: vi.fn().mockResolvedValue({ items: [{ id: 'j1', title: 'Data Engineer', status: 'open', last_run_id: null }] }),
  getSettings: vi.fn().mockResolvedValue({ local_only: localOnly }),
  compare: vi.fn().mockResolvedValue(v),
  memos: vi.fn().mockResolvedValue({ items: [] }),
  evaluateCompare: vi.fn().mockResolvedValue({ run: null }),
  startPairwise: vi.fn().mockResolvedValue({ id: 'p1', status: 'running' }),
  createMemo: vi.fn().mockResolvedValue(memo),
  memo: vi.fn().mockResolvedValue(memo),
})

describe('comparison room', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('offers to evaluate the missing candidate and blocks the memo until then', async () => {
    const engine = baseEngine(view(null))
    renderAt(engine)
    const evaluate = await screen.findByRole('button', { name: 'Evaluate with AI (1)' })
    expect(screen.getByRole('button', { name: 'Write memo' })).toBeDisabled()
    expect(screen.getByText('Misses a must-have filter: Python')).toBeInTheDocument()
    expect(screen.getByText('Job budget: 3,000 USD')).toBeInTheDocument()
    expect(screen.getByText(/Not evaluated yet, so not drawn: Ziad Farah/)).toBeInTheDocument()
    await userEvent.click(evaluate)
    expect(engine.evaluateCompare).toHaveBeenCalledWith('j1', ['a', 'b', 'c'])
  })

  it('runs the tie-breaker for a close pair and writes a memo with the team’s pick', async () => {
    const engine = baseEngine(view(60))
    renderAt(engine)
    expect(await screen.findByText('Rana Khoury and Omar Najjar: 3 points apart')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Run tie-breaker' }))
    expect(engine.startPairwise).toHaveBeenCalledWith('j1', 'a', 'b', false)
    await userEvent.selectOptions(screen.getByLabelText('The hiring team’s pick (optional)'), 'b')
    await userEvent.click(screen.getByRole('button', { name: 'Write memo' }))
    await waitFor(() => expect(engine.createMemo).toHaveBeenCalledWith('j1', ['a', 'b', 'c'], 'b', false))
    expect(await screen.findByText('Recommendation: Omar Najjar')).toBeInTheDocument()
    expect(screen.getByText('Omar Najjar is stronger on SQL than Rana Khoury.')).toBeInTheDocument()
  })

  it('keeps every AI action off in local-only mode', async () => {
    renderAt(baseEngine(view(null), true))
    expect(await screen.findByText('Local-only mode is on: AI evaluation, tie-breaker and memo are off.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Evaluate with AI (1)' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Run tie-breaker' })).toBeDisabled()
  })
})
