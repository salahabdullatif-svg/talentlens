import { expect, test } from '@playwright/test'

// Runs after m6.spec: English UI, unlocked, fictional candidates (Lina Saab, Karim Aoun).
// Exercises encrypted backups, restore and Demo Mode end to end.
test.describe.configure({ mode: 'serial' })

const PASSWORD = 'correct-horse-42'

test('back up, change something, restore it back', async ({ page }) => {
  await page.goto('/#/settings')
  const card = page.locator('#backups')
  await card.getByRole('button', { name: 'Back up now' }).click()
  await expect(card.getByText(/^Backup saved: TalentLens-/)).toBeVisible()
  // the daily automatic backup already ran when the vault was unlocked
  const items = page.getByTestId('backup-list').getByRole('listitem')
  await expect(items).toHaveCount(2)
  await expect(items.first()).toContainText('Manual')
  await expect(items.last()).toContainText('Automatic')

  // a change made after the backup
  await page.getByLabel('Lock after inactivity (minutes)').fill('42')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByLabel('Lock after inactivity (minutes)')).toHaveValue('42')

  await items.first().getByRole('button', { name: 'Restore' }).click()
  await card.getByLabel('Master password of the backup').fill('not-the-password-1')
  await card.getByRole('button', { name: 'Check backup' }).click()
  await expect(card.getByRole('alert')).toBeVisible()
  await card.getByLabel('Master password of the backup').fill(PASSWORD)
  await card.getByRole('button', { name: 'Check backup' }).click()
  await expect(card.getByText(/Backup is intact and the password is right/)).toBeVisible()
  await expect(card.getByRole('button', { name: 'Restore', exact: true }).last()).toBeDisabled()
  await card.getByLabel('I understand that the current data will be replaced.').check()
  await card.getByRole('button', { name: 'Restore', exact: true }).last().click()
  await expect(card.getByText('Backup restored.')).toBeVisible()
  await expect(page.getByLabel('Lock after inactivity (minutes)')).toHaveValue('15')
})

test('demo mode: synthetic workspace from the lock screen, deleted on leave', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByRole('button', { name: 'Lock now' }).click()
  await page.getByRole('button', { name: 'Try the demo (synthetic data)' }).click()
  await expect(page.getByTestId('demo-banner')).toContainText('Demo mode')
  await page.goto('/#/jobs')
  await expect(page.getByText('Finance Manager').first()).toBeVisible()
  await page.goto('/#/candidates')
  await expect(page.getByRole('link', { name: 'Lina Saab', exact: true })).toHaveCount(0)
  await page.getByTestId('demo-banner').getByRole('button', { name: 'Leave demo' }).click()

  await page.getByLabel('Master password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByTestId('demo-banner')).toHaveCount(0)
  await page.goto('/#/candidates')
  await expect(page.getByRole('link', { name: 'Lina Saab' }).first()).toBeVisible()
})
