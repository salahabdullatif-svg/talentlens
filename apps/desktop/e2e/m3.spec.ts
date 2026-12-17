import { expect, test } from '@playwright/test'

// Runs after m2.spec: English UI, local-only mode on, three fictional candidates imported
// (Maya Haddad, Karim Aoun, Lina Saab). With local-only on, matching ranks in code only
// and nothing is sent to the cloud.
test.describe.configure({ mode: 'serial' })

test('sample jobs, weight sliders, fairness warning and a new version', async ({ page }) => {
  await page.goto('/#/jobs')
  await page.getByRole('button', { name: 'Load 5 sample jobs' }).click()
  const list = page.getByRole('list', { name: 'Jobs' })
  await expect(list.getByRole('listitem')).toHaveCount(5)
  await list.getByRole('link', { name: 'Data Engineer' }).click()

  await expect(page.getByTestId('weight-total')).toHaveText('Total 100%')
  await page.getByLabel('Weight of Python').fill('30')
  await expect(page.getByTestId('weight-total')).toHaveText('Total 100%')
  await expect(page.getByText('Knock-out checked in code:').first()).toBeVisible()

  const english = page.getByRole('listitem', { name: 'Professional English' })
  await english.getByLabel('Criterion').fill('Native English speaker')
  await expect(page.getByText('"Native speaker" stands in for origin', { exact: false })).toBeVisible()
  await page.getByRole('listitem', { name: 'Native English speaker' }).getByLabel('Criterion').fill('Fluent English')

  await page.getByRole('button', { name: 'Save as new version' }).click()
  await expect(page.getByText('Version 2')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save as new version' })).toBeDisabled()
  await page.screenshot({ path: 'test-results/job-studio.png', fullPage: true })
})

test('market check, code ranking in local-only mode and reverse matching', async ({ page }) => {
  await page.goto('/#/jobs')
  await page.getByRole('list', { name: 'Jobs' }).getByRole('link', { name: 'Data Engineer' }).click()
  await page.getByRole('tab', { name: 'Market check' }).click()
  await expect(page.getByTestId('market-headline')).toHaveText('1 of 3 candidates meet all must-haves.')

  await page.getByRole('tab', { name: 'Matching' }).click()
  await expect(page.getByText('Local-only mode is on: ranking in code only.')).toBeVisible()
  await page.getByRole('button', { name: 'Start matching' }).click()
  const results = page.getByRole('region', { name: 'Ranked candidates' })
  await expect(results).toContainText('Karim Aoun')
  await expect(results).toContainText('Fit')
  await expect(results).not.toContainText('Match ')
  await page.screenshot({ path: 'test-results/matching.png', fullPage: true })

  await results.getByRole('link', { name: 'Karim Aoun' }).click()
  await expect(page.getByText('Best jobs for this candidate')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Data Engineer' })).toBeVisible()

  await page.goto('/#/matching')
  await expect(page.getByRole('link', { name: 'Data Engineer' })).toBeVisible()
  await expect(page.getByText('1 of 3 passed the knock-outs')).toBeVisible()
})

test('AI drafting is refused in local-only mode', async ({ page }) => {
  await page.goto('/#/jobs')
  await page.getByRole('tab', { name: 'Title only' }).click()
  await page.getByLabel('Job title').fill('Payroll specialist')
  await page.getByRole('button', { name: 'Draft with AI' }).click()
  await expect(page.getByText('Local-only mode is on.')).toBeVisible()
})
