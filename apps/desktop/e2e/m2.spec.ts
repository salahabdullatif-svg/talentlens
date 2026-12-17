import { expect, test } from '@playwright/test'

// Runs after m1.spec: vault unlocked, Arabic UI, local-only mode on (AI reading falls back
// to the local rules; the card cannot be generated). All people below are fictional.
test.describe.configure({ mode: 'serial' })

const CSV =
  'Full name,E-mail,Job title,Employer,City,Country,Years of experience,Skills,Languages\n' +
  'Maya Haddad,maya.h@example.test,Senior Accountant,Gulf Ledger LLC,Dubai,United Arab Emirates,8,IFRS; SAP; Excel,English; Arabic\n' +
  'Karim Aoun,karim.a@example.test,Data Engineer,Cedar Data,Beirut,Lebanon,4,Python; SQL; Spark,English; French\n' +
  'Lina Saab,lina.s@example.test,Accountant,Harbor Trading,Riyadh,Saudi Arabia,2,Excel; QuickBooks,Arabic\n'

test('import synthetic candidates; Arabic natural-language search builds filters and ignores protected words', async ({ page }) => {
  await page.goto('/#/candidates')
  await page.getByRole('button', { name: 'استيراد جدول (CSV/Excel)' }).click()
  await page.getByTestId('table-input').setInputFiles({ name: 'm2.csv', mimeType: 'text/csv', buffer: Buffer.from(CSV) })
  await page.getByRole('button', { name: /استيراد 3/ }).click()
  await expect(page.getByTestId('table-result')).toContainText('3')
  await page.getByRole('button', { name: 'مكتمل' }).click()

  await page.getByRole('link', { name: 'البحث' }).click()
  await page.getByLabel('طلب البحث').fill('محاسبات متزوجات في الخليج')
  await page.getByRole('button', { name: 'ابحث', exact: true }).click()
  const chips = page.getByTestId('filter-chips')
  await expect(chips).toContainText('محاسب')
  await expect(chips).toContainText('الخليج')
  await expect(page.getByTestId('ignored')).toContainText('متزوجات')
  const results = page.getByTestId('search-results')
  await expect(results.getByTestId('result')).toHaveCount(2)
  await expect(results).toContainText('Maya Haddad')
  await expect(results).toContainText('Lina Saab')
  await page.screenshot({ path: 'test-results/search-ar.png', fullPage: true })

  await page.goto('/#/settings')
  await page.getByLabel('اللغة').first().selectOption('en')
  await page.getByRole('button', { name: 'حفظ', exact: true }).first().click()
  await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible()
})

test('keyword search, chip editing, tags, pools and saved searches', async ({ page }) => {
  await page.goto('/#/search')
  await page.getByRole('tab', { name: 'Keywords (Boolean)' }).click()
  await page.getByLabel('Search request').fill('excel -quickbooks')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  const results = page.getByTestId('search-results')
  await expect(results.getByTestId('result')).toHaveCount(1)
  await expect(results).toContainText('Maya Haddad')

  // A pool, a manual tag and a bulk action on the selection.
  await page.getByLabel('New pool').fill('Finance Q1')
  await page.getByLabel('Type', { exact: true }).selectOption('shortlist')
  await page.getByRole('button', { name: 'Add', exact: true }).nth(1).click()
  await expect(page.getByTestId('pools')).toContainText('Finance Q1')
  await page.getByLabel('New tag').fill('Call back')
  await page.getByRole('button', { name: 'Add', exact: true }).first().click()
  await expect(page.getByTestId('tags')).toContainText('Call back (0)')

  await results.getByRole('checkbox').first().check()
  await page.getByTestId('bulk-bar').getByLabel('Add to pool…').selectOption({ label: 'Finance Q1' })
  await expect(page.getByTestId('pools')).toContainText('1')
  // The bulk action clears the selection; select again only once it has.
  await expect(page.getByTestId('bulk-bar')).toBeHidden()
  await results.getByRole('checkbox').first().check()
  await page.getByTestId('bulk-bar').getByLabel('Add tag…').selectOption({ label: '#Call back' })
  await expect(page.getByTestId('tags')).toContainText('Call back (1)')
  await expect(results).toContainText('#Call back')

  // Saved search.
  page.once('dialog', (d) => d.accept('Excel, no QuickBooks'))
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByTestId('saved-searches')).toContainText('Excel, no QuickBooks')

  // Natural language in English: years and place, then remove a chip.
  await page.getByRole('tab', { name: 'Natural language' }).click()
  await page.getByLabel('Search request').fill('engineers in Lebanon with Python, 3+ years')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByTestId('filter-chips')).toContainText('3+ years')
  await expect(results.getByTestId('result')).toHaveCount(1)
  await expect(results).toContainText('Karim Aoun')
  await expect(results.getByTestId('why')).toContainText('Lebanon')
  await page.getByRole('button', { name: 'Remove 3+ years' }).click()
  await expect(page.getByTestId('filter-chips')).not.toContainText('3+ years')
})

test('candidate page: tags and pools, intelligence card tab and consistency flags', async ({ page }) => {
  await page.goto('/#/search?q=Maya&mode=keyword')
  await page.getByTestId('search-results').getByRole('link', { name: 'Maya Haddad' }).click()
  await expect(page.getByTestId('memberships')).toContainText('#Call back')
  await expect(page.getByTestId('memberships')).toContainText('Finance Q1')
  await page.getByRole('tab', { name: 'Intelligence card' }).click()
  await expect(page.getByTestId('flags')).toBeVisible()
  await page.getByRole('button', { name: 'Generate card' }).click()
  // Local-only mode: the card needs the cloud AI, and nothing is sent.
  await expect(page.getByText('Local-only mode is on.')).toBeVisible()
})

test('command palette searches candidates; settings show the local model card', async ({ page }) => {
  await page.goto('/#/')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await page.keyboard.press('Control+k')
  await page.getByRole('dialog').getByRole('textbox').fill('python')
  await page.keyboard.press('Enter')
  await expect(page.getByTestId('search-results')).toContainText('Karim Aoun')
  await page.goto('/#/settings')
  await expect(page.getByTestId('semantic-card')).toContainText('3 profiles indexed')
})
