import { expect, test } from '@playwright/test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

// Runs after m7.spec: English UI, unlocked single-user workspace with the jobs from m3
// (Data Engineer, Payroll specialist). Turns on user accounts, gives a hiring manager one
// job, checks what that role sees, then starts syncing to a shared folder.
test.describe.configure({ mode: 'serial' })

const PASSWORD = 'correct-horse-42'
const HM_PASSWORD = 'hiring-manager-77'

async function signIn(page: import('@playwright/test').Page, username: string, password: string) {
  await expect(page.getByRole('heading', { name: 'Unlock TalentLens' })).toBeVisible()
  await page.getByLabel('User name').fill(username)
  await page.getByLabel('Your password').fill(password)
  await page.getByRole('button', { name: 'Unlock' }).click()
}

test('turn on accounts and add a hiring manager', async ({ page }) => {
  await page.goto('/#/settings')
  const enable = page.getByTestId('enable-accounts')
  await enable.getByLabel('User name').fill('nadia')
  await enable.getByLabel('Display name').fill('Nadia Khoury')
  await enable.getByLabel('Master password').fill(PASSWORD)
  await enable.getByRole('button', { name: 'Turn on user accounts' }).click()
  await expect(page.getByTestId('user-nadia')).toContainText('Nadia Khoury')
  await expect(page.getByTestId('signed-in-user')).toContainText('Admin')

  const form = page.getByTestId('new-user')
  await form.getByLabel('User name').fill('omar')
  await form.getByLabel('Display name').fill('Omar Haddad')
  await form.getByLabel('Role').selectOption('hiring_manager')
  await form.getByLabel('First password').fill(HM_PASSWORD)
  await form.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByTestId('user-omar')).toContainText('Omar Haddad')

  await page.goto('/#/jobs')
  await page.getByRole('link', { name: 'Data Engineer' }).first().click()
  await page.getByTestId('assignees').getByLabel('Omar Haddad').check()
  await expect(page.getByTestId('assignees').getByLabel('Omar Haddad')).toBeChecked()
})

test('a hiring manager sees only the assigned job, read-only', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByRole('button', { name: 'Lock now' }).click()
  await signIn(page, 'omar', 'wrong-password-1')
  await expect(page.getByRole('alert')).toBeVisible()
  await signIn(page, 'omar', HM_PASSWORD)
  await expect(page.getByTestId('viewer-banner')).toBeVisible()
  await page.goto('/#/') // the home page of a hiring manager is the job list
  await expect(page.getByTestId('signed-in-user')).toContainText('Hiring Manager')
  const nav = page.getByRole('navigation')
  await expect(nav.getByRole('link')).toHaveText(['Jobs', 'Pipeline', 'Settings'])
  await expect(page.getByRole('link', { name: 'Data Engineer' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Payroll specialist' })).toHaveCount(0)

  await page.getByRole('link', { name: 'Data Engineer' }).first().click()
  await expect(page.getByRole('button', { name: 'Save as new version' })).toHaveCount(0)

  await page.goto('/#/settings')
  await expect(page.getByTestId('account-form')).toBeVisible()
  await expect(page.getByText('Users and roles')).toHaveCount(0)
  await page.getByRole('button', { name: 'Lock now' }).click()
  await expect(page.getByRole('heading', { name: 'Unlock TalentLens' })).toBeVisible()
})

test('the admin starts syncing to a shared folder', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'English' }).click() // a new page starts in Arabic
  await signIn(page, 'nadia', PASSWORD)
  await page.goto('/#/settings')
  const folder = mkdtempSync(join(tmpdir(), 'talentlens-sync-e2e-'))
  const card = page.getByTestId('sync-off')
  await card.getByLabel('Shared folder').fill(folder)
  await card.getByRole('button', { name: 'Start syncing' }).click()
  const on = page.getByTestId('sync-on')
  await expect(on).toContainText(folder)
  await on.getByRole('button', { name: 'Sync now' }).click()
  await expect(on.getByText(/\d+ sent, \d+ received/)).toBeVisible()
  await expect(page.getByTestId('sync-last-ok')).not.toHaveText('—')
})

test('the admin adds the built-in AI and data jobs', async ({ page }) => {
  await page.goto('/#/jobs') // still signed in as the admin from the previous test
  await page.getByTestId('load-ai-jobs').click()
  await expect(page.getByRole('status').filter({ hasText: '14 jobs added.' })).toBeVisible()
  const list = page.getByRole('list', { name: 'Jobs' })
  await expect(list.getByRole('link', { name: /^AI Application Developer/ })).toBeVisible()
  await expect(list.getByRole('link', { name: /^Data Scientist/ })).toBeVisible()
  await page.getByTestId('load-ai-jobs').click()
  await expect(page.getByRole('status').filter({ hasText: '0 jobs added.' })).toBeVisible()
})

test('one click sets the lowest-cost AI setup', async ({ page }) => {
  await page.goto('/#/settings') // still signed in as the admin
  await page.getByTestId('lowest-cost').click()
  await expect(page.getByLabel('Fast model (bulk extraction)')).toHaveValue('claude-haiku-5-5')
  await expect(page.getByLabel('Deep model (evaluation and comparison)')).toHaveValue('claude-haiku-5-5')
  await page.reload()
  await expect(page.getByLabel('Deep model (evaluation and comparison)')).toHaveValue('claude-haiku-5-5')
  await expect(page.getByLabel('Monthly spending cap (USD)')).toHaveValue('5')
})
