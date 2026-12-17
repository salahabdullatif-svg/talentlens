import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import type { EngineClient } from '../lib/engine'
import { EngineProvider } from '../lib/engine-context'
import type { AssistantMessage } from '../lib/types'
import { AssistantPage } from './AssistantPage'

// Fictional data only.
const user = (q: string): AssistantMessage => ({ id: 'u1', thread_id: 't1', role: 'user', created_at: '2026-12-17T10:00:00Z', ai_run_id: null, text: q })

const answer: AssistantMessage = {
  id: 'm1', thread_id: 't1', role: 'assistant', created_at: '2026-12-17T10:00:01Z', ai_run_id: 'r1', mode: 'answer',
  answer: 'Rana leads on SQL [C1]; Omar is close [C2]. [C9]', refused: false, refusal: '',
  citations: [{ record: 'C1', quote: '6 years building SQL pipelines' }], cited: ['C1', 'C2'], invalid_citations: ['C9'],
  dropped_quotes: 0, uncited: false, confidence: 0.7,
  records: [
    { label: 'C1', kind: 'candidate', candidate_id: 'ca', name: 'Rana Khoury', headline: 'Data engineer' },
    { label: 'C2', kind: 'candidate', candidate_id: 'cb', name: 'Omar Najjar', headline: 'BI developer' },
    { label: 'J1', kind: 'job', job_id: 'j1', title: 'Data Engineer' },
  ],
  meta: { model: 'test-model', prompt: 'rag_assistant', prompt_version: 1, at: '2026-12-17T10:00:01Z', cached: false },
}

const refusal: AssistantMessage = {
  id: 'm2', thread_id: 't2', role: 'assistant', created_at: '2026-12-17T10:00:01Z', ai_run_id: null, mode: 'refused',
  answer: 'This is outside your candidate and job data.', refused: true, refusal: 'outside_data', records: [],
}

function setup(reply: AssistantMessage, q: string) {
  let asked = false
  const engine = {
    assistantThreads: vi.fn().mockResolvedValue({ items: [] }),
    assistantThread: vi.fn().mockImplementation(async () => ({ items: asked ? [user(q), reply] : [] })),
    ask: vi.fn().mockImplementation(async () => {
      asked = true
      return reply
    }),
    deleteThread: vi.fn(),
  }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <EngineProvider client={engine as unknown as EngineClient}>
          <MemoryRouter initialEntries={['/assistant']}>
            <Routes><Route path="/assistant" element={<AssistantPage />} /></Routes>
          </MemoryRouter>
        </EngineProvider>
      </I18nProvider>
    </QueryClientProvider>,
  )
  return engine
}

describe('talent assistant', () => {
  beforeEach(() => localStorage.setItem('talentlens.lang', 'en'))

  it('links each citation marker to the record and flags references it could not find', async () => {
    const engine = setup(answer, 'Who is best for Data Engineer?')
    await userEvent.type(screen.getByRole('textbox', { name: 'Ask' }), 'Who is best for Data Engineer?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
    await waitFor(() => expect(engine.ask).toHaveBeenCalledWith('Who is best for Data Engineer?', null, false))
    const c1 = await screen.findByRole('link', { name: 'C1' })
    expect(c1).toHaveAttribute('href', '/candidates/ca')
    expect(screen.getByRole('link', { name: 'C2' })).toHaveAttribute('href', '/candidates/cb')
    expect(screen.queryByRole('link', { name: 'C9' })).toBeNull()
    expect(screen.getByText(/References not found in your data were removed: C9/)).toBeInTheDocument()
    expect(screen.getByText(/test-model · prompt v1/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Regenerate' })).toBeInTheDocument()
    // only the cited records are listed as sources
    expect(screen.getByTestId('assistant-sources')).not.toHaveTextContent('Data Engineer')
  })

  it('shows a refusal as a refusal, without sources or regenerate', async () => {
    setup(refusal, 'What is the weather tomorrow?')
    await userEvent.type(screen.getByRole('textbox', { name: 'Ask' }), 'What is the weather tomorrow?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(await screen.findByText('Outside your data')).toBeInTheDocument()
    expect(screen.getByTestId('assistant-answer')).toHaveAttribute('data-mode', 'refused')
    expect(screen.queryByRole('button', { name: 'Regenerate' })).toBeNull()
  })
})
