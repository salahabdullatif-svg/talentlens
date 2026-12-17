import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

// Runs after m3.spec: English UI, local-only mode on, three fictional candidates and five
// sample jobs. Local-only mode keeps every AI step off, so the real flow covers the parts
// computed in code; the AI parts of the room are drawn from a stubbed engine response.
test.describe.configure({ mode: 'serial' })

async function candidateId(page: Page, name: string): Promise<string> {
  await page.goto('/#/candidates')
  await page.getByRole('link', { name }).first().click()
  await expect(page).toHaveURL(/#\/candidates\/[^/?]+/)
  return page.url().split('/candidates/')[1].split(/[?#]/)[0]
}

async function jobId(page: Page, title: string): Promise<string> {
  await page.goto('/#/jobs')
  await page.getByRole('list', { name: 'Jobs' }).getByRole('link', { name: title }).click()
  await expect(page).toHaveURL(/#\/jobs\/[^/?]+/)
  return page.url().split('/jobs/')[1].split(/[?#]/)[0]
}

test('comparison room in local-only mode: side by side, notices and Excel export', async ({ page }) => {
  const karim = await candidateId(page, 'Karim Aoun')
  const lina = await candidateId(page, 'Lina Saab')
  const job = await jobId(page, 'Data Engineer')

  // Picking from the matching tab: only one candidate passed the knock-outs there.
  await page.goto('/#/compare')
  await page.getByLabel('Job').selectOption(job)
  await expect(page.getByLabel('Compare Karim Aoun')).toBeVisible()

  await page.goto(`/#/compare?job=${job}&ids=${karim},${lina}`)
  await expect(page.getByText('Local-only mode is on: AI evaluation, tie-breaker and memo are off.')).toBeVisible()
  await expect(page.getByRole('columnheader', { name: /Karim Aoun/ }).first()).toBeVisible()
  await expect(page.getByRole('columnheader', { name: /Lina Saab/ }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: /Evaluate with AI \(\d\)/ })).toBeDisabled()
  await expect(page.getByText('Misses a must-have filter').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Write memo' })).toBeDisabled()

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Comparison (Excel)' }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe('comparison.xlsx')
  const bytes = readFileSync((await file.path())!)
  expect(bytes.subarray(0, 2).toString()).toBe('PK') // a zip container (xlsx)
})

test('insights: heatmap, strategic options, pool analytics and report export', async ({ page }) => {
  await page.goto('/#/insights')
  await expect(page.getByRole('heading', { name: 'Insights' })).toBeVisible()
  const heat = page.getByRole('region', { name: 'Data Engineer' })
  await expect(heat).toBeVisible()
  await expect(heat.locator('[data-level]').first()).toBeVisible()
  await expect(heat.getByText('Strategic options')).toBeVisible()
  await expect(page.getByText('3 candidates')).toBeVisible()
  await expect(page.getByText('Skills inventory')).toBeVisible()
  await expect(page.getByText('Table or manual entry')).toBeVisible()
  await expect(page.getByText('Not enough CVs on both sides of the window yet.')).toBeVisible()
  await page.screenshot({ path: 'test-results/insights.png', fullPage: true })

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Report (Excel)' }).click()
  expect((await download).suggestedFilename()).toBe('talent-insights.xlsx')
})

// --- the AI parts, from a stubbed comparison (test double; synthetic names) -------------------

const CRITERIA = [
  { id: 'python', label: 'Python', weight: 30, must_have: true },
  { id: 'sql', label: 'SQL', weight: 20, must_have: true },
  { id: 'pipelines', label: 'Data pipelines', weight: 25, must_have: false },
  { id: 'cloud', label: 'Cloud platforms', weight: 15, must_have: false },
  { id: 'english', label: 'Professional English', weight: 10, must_have: false },
]

function person(id: string, name: string, scores: (number | null)[], score: number) {
  const criteria = Object.fromEntries(CRITERIA.map((c, i) => [c.id, {
    score: scores[i] ?? 0, insufficient_evidence: scores[i] == null, rationale: `Evidence for ${c.label}.`,
    evidence: [{ quote: `Worked with ${c.label}`, span: null, verified: true }],
  }]))
  return {
    candidate_id: id, name, headline: 'Data engineer', role: 'data_engineer', experience_months: 60,
    availability: 'One month', expected_salary: '', status: 'done', score, tier: score >= 75 ? 'strong' : 'potential',
    hidden_gem: false, confidence: 0.7, knockouts_failed: [],
    result: { criteria, score, tier: 'strong', gaps: [], trainable_gaps: [], transferable_skills: [], hidden_gem: false,
      recommendation: '', confidence: 0.7, notes: [], evidence_total: 5, evidence_found: 5, verify: [] },
    strengths: [{ code: 'strong_criterion', criterion_id: 'python', label: 'Python', score: scores[0] ?? 0 }],
    risks: scores.includes(null) ? [{ code: 'unverified_must_have', criterion_id: 'sql', label: 'SQL' }] : [],
  }
}

test('radar, tie-breaker verdict and memo render from AI results', async ({ page }) => {
  const people = [
    person('c1', 'Rana Khoury', [4, 3, 3, 2, 3], 82),
    person('c2', 'Omar Najjar', [3, 3, 4, 3, 2], 79),
    person('c3', 'Sara Haddad', [3, null, 2, 4, 4], 66),
    person('c4', 'Ziad Farah', [2, 2, 3, 1, 3], 58),
  ]
  const view = {
    job: { id: 'j1', title: 'Data Engineer', version: 1, version_id: 'v1', budget: '3,000-3,500 USD', criteria: CRITERIA },
    candidates: people,
    close_pairs: [{ a: 'c1', b: 'c2', gap: 3 }],
    pairwise: [{
      id: 'p1', a_id: 'c1', b_id: 'c2', status: 'done', cost_usd: 0, error_code: null, created_at: '2026-12-17T10:00:00Z',
      result: {
        winner: 'A', separator: 'python', position_consistent: true, confidence: 0.6,
        summary: 'Candidate A has deeper Python work; verify pipeline scale in interview.',
        criteria: CRITERIA.map((c) => ({ criterion_id: c.id, label: c.label, weight: c.weight,
          better: c.id === 'python' ? 'A' : c.id === 'cloud' ? 'unclear' : 'equal', consistent: c.id !== 'cloud',
          rationale: 'Compared.', evidence_a: [], evidence_b: [] })),
      },
    }],
    tie_margin: 5,
  }
  await stub(page, view)
  await page.goto('/#/compare?job=j1&ids=c1,c2,c3,c4')

  await expect(page.getByText('With more than three candidates, one is highlighted at a time')).toBeVisible()
  await expect(page.getByTestId('radar-c1')).toBeVisible()
  await page.getByRole('button', { name: 'Omar Najjar' }).click()
  await expect(page.getByRole('button', { name: 'Omar Najjar' })).toHaveAttribute('aria-pressed', 'true')
  const tie = page.getByTestId('pairwise-result')
  await expect(tie).toContainText('Stronger on the evidence: Rana Khoury')
  await expect(tie).toContainText('Separating criterion: Python')
  await expect(tie).toContainText('Runs disagree')
  await expect(page.getByText('Job budget: 3,000-3,500 USD')).toBeVisible()
  const memo = page.getByTestId('memo')
  await expect(memo).toContainText('Recommendation: Rana Khoury')
  await expect(memo).toContainText('Rana Khoury leads on Python')
  await expect(memo).toContainText('Model test-model · prompt v1')
  await expect(memo.getByRole('button', { name: 'Report an error' })).toBeVisible()
  await shots(page, 'en')
})

test('Arabic: the comparison room and insights read right to left', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByLabel('Language').selectOption('ar')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await stub(page, VIEW)
  await page.goto('/#/compare?job=j1&ids=c1,c2,c3,c4')
  await expect(page.getByTestId('pairwise-result')).toContainText('الأقوى بحسب الأدلة: Rana Khoury')
  await shots(page, 'ar')
  await page.goto('/#/insights')
  await expect(page.getByRole('heading', { name: 'خريطة الفجوات' })).toBeVisible()
  await page.screenshot({ path: 'test-results/insights-ar.png' })
})

const MEMO = {
  id: 'm1', job_id: 'j1', job: { title: 'Data Engineer', version: 1 }, budget: '3,000-3,500 USD',
  candidates: [], recommended: '#1', pick: '#2',
  headline: '#1 leads on Python and pipelines; #2 is close.',
  reasoning: ['#1 leads on Python (4 vs 3), the heaviest criterion.', 'The tie-breaker agreed in both orders.'],
  risks: ['#3 has no SQL evidence.'], next_steps: ['Work sample for #1 on pipeline scale.'],
  evidence: [{ label: '#1', criterion: 'Python', score: 4, quote: 'Worked with Python', page: 1 }],
  confidence: 0.7, model: 'test-model', prompt_version: 1, at: '2026-12-17T10:05:00Z', language: 'en',
  created_at: '2026-12-17T10:05:00Z', ai_run_id: 'r1',
  display: { '#1': 'Rana Khoury', '#2': 'Omar Najjar', '#3': 'Sara Haddad', '#4': 'Ziad Farah' },
}

let VIEW: unknown = null

async function stub(page: Page, view: unknown) {
  VIEW = view
  await page.route('**/jobs/j1/compare', (route) => route.fulfill({ json: view }))
  await page.route('**/jobs/j1/memos', (route) =>
    route.fulfill({ json: { items: [{ id: 'm1', created_at: MEMO.created_at, language: 'en', candidate_ids: ['c1', 'c2', 'c3', 'c4'] }] } }))
  await page.route('**/memos/m1', (route) => route.fulfill({ json: MEMO }))
}

async function shots(page: Page, lang: string) {
  for (const [name, loc] of [
    ['radar', page.getByRole('heading', { name: /Criteria profile|ملف المعايير/ }).locator('xpath=ancestor::section[1]')],
    ['side', page.getByRole('heading', { name: /Side by side|جنباً إلى جنب/ }).locator('xpath=ancestor::section[1]')],
    ['tie', page.getByTestId('pairwise-result')],
    ['memo', page.getByTestId('memo')],
  ] as const) {
    await loc.scrollIntoViewIfNeeded()
    await loc.screenshot({ path: `test-results/compare-${name}-${lang}.png` })
  }
}
