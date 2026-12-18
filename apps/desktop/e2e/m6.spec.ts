import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

// Runs after m5.spec: English UI, local-only mode on, fictional candidates (Lina Saab, Karim
// Aoun) and a Data Engineer pipeline. Exercises the responsible-AI layer end to end.
test.describe.configure({ mode: 'serial' })

async function candidatePage(page: Page, name: string): Promise<string> {
  await page.goto('/#/candidates')
  await page.getByRole('link', { name }).first().click()
  await expect(page).toHaveURL(/#\/candidates\/[^/?]+/)
  return page.url().split('/candidates/')[1].split(/[?#]/)[0]
}

let karimId = ''

test('candidate privacy: consent, voluntary self-identification and personal-data export', async ({ page }) => {
  await candidatePage(page, 'Lina Saab')
  await page.getByRole('tab', { name: 'Privacy' }).click()
  await page.getByLabel('Consent', { exact: true }).selectOption('given')
  await page.getByLabel('Note (how and when consent was given)').fill('Applied through the careers page')
  await page.getByTestId('self-id').getByLabel('Gender').selectOption('woman')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Saved', { exact: true })).toBeVisible()
  await expect(page.getByText(/Consent status changed/)).toBeVisible()

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export personal data (ZIP)' }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.zip$/)
  const zip = readFileSync((await file.path())!)
  expect(zip.subarray(0, 2).toString()).toBe('PK')
})

test('privacy centre: retention plan, fairness monitor and a verified audit log', async ({ page }) => {
  await page.goto('/#/privacy')
  await expect(page.getByRole('heading', { name: 'Privacy & fairness', level: 1 })).toBeVisible()
  await expect(page.getByTestId('retention-counts')).toContainText('Consent given')
  await expect(page.getByText(/^Due now: 0\./)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Apply now' })).toBeDisabled()

  const jobs = page.getByTestId('fairness-jobs')
  await jobs.getByRole('button', { name: /Data Engineer/ }).click()
  await expect(page.getByTestId('fairness-gender')).toContainText('Not enough data')
  await page.getByRole('button', { name: 'Save snapshot' }).click()
  await expect(page.getByText('Saved snapshots')).toBeVisible()

  await page.getByLabel('Action', { exact: true }).selectOption('candidate.exported')
  await expect(page.getByTestId('audit-table')).toContainText('candidate.exported')
  await expect(page.getByTestId('audit-table')).not.toContainText('candidate.viewed')
  await page.getByRole('button', { name: 'Verify integrity' }).click()
  await expect(page.getByText(/The log is intact: \d+ entries verified\./)).toBeVisible()

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export CSV' }).click()
  const csv = readFileSync((await (await download).path())!, 'utf8')
  expect(csv).toContain('candidate.exported')
  await page.screenshot({ path: 'test-results/privacy.png', fullPage: true })
})

test('blind review hides the name and contact details and is logged', async ({ page }) => {
  karimId = await candidatePage(page, 'Karim Aoun')
  await page.goto('/#/settings')
  await page.getByRole('switch', { name: 'Blind review mode' }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()

  await page.goto(`/#/candidates/${karimId}`)
  await expect(page.getByRole('heading', { level: 1 })).not.toContainText('Karim')
  await expect(page.getByText('karim.a@example.test')).toHaveCount(0)

  await page.goto('/#/privacy')
  await page.getByLabel('Record ID').fill(karimId)
  await expect(page.getByTestId('audit-table')).toContainText('{"blind":true}')

  await page.goto('/#/settings')
  await page.getByRole('switch', { name: 'Blind review mode' }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.goto(`/#/candidates/${karimId}`)
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Karim Aoun')
})
