import { expect, test } from '@playwright/test'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

// Runs after m0.spec: vault unlocked, English UI, local-only mode on (so AI structuring
// waits — no AI is simulated). All people below are fictional.
test.describe.configure({ mode: 'serial' })

const CV = Buffer.from(
  ['Rana Saleh', 'Email: rana.saleh@example.test', 'EXPERIENCE', 'Accountant - Cedar Trading (01/2019 - Present)', 'SKILLS: Excel, IFRS'].join('\n'),
)

test('upload CVs: queued, duplicates detected, unsupported files rejected', async ({ page }) => {
  await page.goto('/#/candidates')
  await expect(page.getByRole('heading', { name: 'Candidates', exact: true })).toBeVisible()
  await page.getByTestId('file-input').setInputFiles({ name: 'rana.txt', mimeType: 'text/plain', buffer: CV })
  await expect(page.getByTestId('upload-result')).toHaveText('1 added, 0 already imported, 0 rejected')

  await page.getByTestId('file-input').setInputFiles([
    { name: 'rana-copy.txt', mimeType: 'text/plain', buffer: CV },
    { name: 'setup.exe', mimeType: 'application/octet-stream', buffer: Buffer.from([0x4d, 0x5a, 0x90, 0, 3]) },
  ])
  await expect(page.getByTestId('upload-result')).toHaveText('0 added, 1 already imported, 1 rejected')
  await expect(page.getByText('setup.exe: Unsupported file type.')).toBeVisible()

  // Text is extracted locally; structuring waits because local-only mode is on.
  const docs = page.getByTestId('document-table')
  await expect(docs.getByRole('row', { name: /rana\.txt/ })).toContainText('Waiting for AI', { timeout: 30_000 })
  await expect(docs.getByRole('row', { name: /rana-copy\.txt/ })).toContainText('Duplicate file')
  await expect(page.getByTestId('queue-card')).toContainText('Local-only mode is on.')
})

test('spreadsheet import with column mapping, then a duplicate review merge', async ({ page }) => {
  await page.goto('/#/candidates')
  await page.getByRole('button', { name: 'Import a spreadsheet (CSV/Excel)' }).click()
  const csv = 'Full name,E-mail,Job title,Years of experience,Skills\n' +
    'Nour Khalil,nour.k@example.test,Financial Analyst,6,Excel; IFRS\n' +
    'Nour Khaleel,n.khaleel@example.test,Auditor,4,Audit\n'
  await page.getByTestId('table-input').setInputFiles({ name: 'list.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
  await expect(page.getByLabel('Full name')).toHaveValue('name')
  await expect(page.getByLabel('Job title')).toHaveValue('current_title')
  await page.getByRole('button', { name: 'Import 2 rows' }).click()
  await expect(page.getByTestId('table-result')).toHaveText('2 created, 0 updated, 0 skipped, 1 possible duplicates')
  await page.getByRole('button', { name: 'Done' }).click()

  const table = page.getByTestId('candidate-table')
  await expect(table.getByRole('row')).toHaveCount(3)
  await page.getByRole('link', { name: 'Review Queue' }).click()
  await page.getByTestId('review-list').getByRole('button', { name: 'Open' }).first().click()
  await expect(page.getByRole('heading', { name: 'Possible duplicate' })).toBeVisible()
  await expect(page.getByText('Similar name')).toBeVisible()
  await page.getByRole('button', { name: 'Same person: merge' }).click()
  await expect(page.getByText('Nothing to review.')).toBeVisible()

  await page.getByRole('link', { name: 'Candidates' }).click()
  await expect(page.getByTestId('candidate-table').getByRole('row')).toHaveCount(2)
})

test('candidate detail shows code-computed metrics and versions; erasure removes it', async ({ page }) => {
  await page.goto('/#/candidates')
  await page.getByTestId('candidate-table').getByRole('link').first().click()
  await expect(page.getByTestId('metrics')).toContainText('Computed by TalentLens')
  await expect(page.getByTestId('versions').getByRole('listitem')).toHaveCount(2)
  await page.screenshot({ path: 'test-results/candidate-en.png', fullPage: true })
  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Erase candidate' }).click()
  await expect(page.getByText('No candidates yet. Import CVs to start.')).toBeVisible()
})

test('watched folder picks up new CVs', async ({ page }) => {
  const dir = mkdtempSync(join(tmpdir(), 'tl-inbox-'))
  writeFileSync(join(dir, 'sami.txt'), 'Sami Haddad\nData Analyst - Gulf Retail (06/2020 - Present)\nSKILLS: SQL')
  await page.goto('/#/settings#sources')
  await page.getByRole('button', { name: 'Add watched folder' }).click()
  await page.getByLabel('Folder path').fill(dir)
  await page.getByRole('button', { name: 'Save', exact: true }).last().click()
  const row = page.getByTestId('sources').getByRole('listitem')
  await expect(row).toContainText('CV inbox')
  await row.getByRole('button', { name: 'Check now' }).click()
  await expect(row).toContainText('1 new files')
  await expect(row).toContainText('1 files')
})

test('Arabic: candidates hub renders right-to-left', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByLabel('Language').selectOption('ar')
  await page.getByRole('button', { name: 'Save', exact: true }).first().click()
  await page.getByRole('link', { name: 'المرشحون' }).click()
  await expect(page.getByRole('heading', { name: 'استيراد السير الذاتية' })).toBeVisible()
  await expect(page.getByTestId('document-table')).toContainText('بانتظار الذكاء الاصطناعي')
  await page.screenshot({ path: 'test-results/candidates-ar.png', fullPage: true })
})
