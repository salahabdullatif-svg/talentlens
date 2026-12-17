import { expect, test, type Page } from '@playwright/test'

const PASSWORD = 'correct-horse-42'
test.describe.configure({ mode: 'serial' })

async function sidebarIsOnThe(page: Page): Promise<'left' | 'right'> {
  const aside = await page.locator('aside').boundingBox()
  const main = await page.locator('main').boundingBox()
  return aside!.x > main!.x ? 'right' : 'left'
}

test('first run: create the encrypted vault in Arabic (RTL)', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'حماية بيانات المرشحين' })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')

  await page.getByLabel('كلمة المرور الرئيسية').fill('short')
  await page.getByLabel('تأكيد كلمة المرور').fill('short')
  await page.getByRole('button', { name: 'إنشاء قاعدة البيانات المشفّرة' }).click()
  await expect(page.getByRole('alert')).toContainText('كلمة المرور ضعيفة')

  await page.getByLabel('كلمة المرور الرئيسية').fill(PASSWORD)
  await page.getByLabel('تأكيد كلمة المرور').fill(PASSWORD)
  await page.getByRole('button', { name: 'إنشاء قاعدة البيانات المشفّرة' }).click()

  await expect(page.getByRole('heading', { name: 'لوحة التحكم' })).toBeVisible()
  expect(await sidebarIsOnThe(page)).toBe('right')
  const steps = page.getByTestId('setup-steps')
  await expect(steps.getByRole('listitem').nth(0).getByLabel('مكتمل')).toBeVisible()
  await expect(steps.getByRole('listitem').nth(1).getByLabel('قيد الانتظار')).toBeVisible()
  await expect(page.getByText(/SQLCipher \d/)).toBeVisible()
  await expect(page.getByText(/sqlite-vec v/)).toBeVisible()
  await page.screenshot({ path: 'test-results/dashboard-ar.png', fullPage: true })
})

test('command palette navigates; empty pipeline says what to do first', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'لوحة التحكم' })).toBeVisible()
  await page.keyboard.press('Control+k')
  await page.getByRole('dialog').getByRole('textbox').fill('مسار التوظيف')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'مسار التوظيف' })).toBeVisible()
  await expect(page.getByText('أنشئ وظيفة أو حمّل الوظائف النموذجية أولاً.')).toBeVisible()
})

test('API key goes to the keychain; local-only mode blocks cloud AI', async ({ page }) => {
  await page.goto('/#/settings')
  await expect(page.getByTestId('key-status')).toHaveText('لا يوجد مفتاح محفوظ')
  await page.getByLabel('مفتاح Anthropic API').fill('sk-ant-e2e-test-key-0000WXYZ')
  await page.getByRole('button', { name: 'حفظ المفتاح' }).click()
  await expect(page.getByTestId('key-status')).toContainText('…WXYZ')

  await page.getByRole('switch', { name: 'الوضع المحلي فقط' }).click()
  await page.getByRole('button', { name: 'حفظ', exact: true }).click()
  await page.getByRole('button', { name: 'اختبار الاتصال' }).click()
  await expect(page.getByRole('alert')).toHaveText('الوضع المحلي فقط مفعّل.')
})

test('switching to English mirrors the layout to LTR and persists', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByLabel('اللغة').selectOption('en')
  await page.getByRole('button', { name: 'حفظ', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')
  expect(await sidebarIsOnThe(page)).toBe('left')
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  await page.getByRole('link', { name: 'Dashboard' }).click()
  await expect(page.getByText('Local-only mode is on: cloud AI is disabled')).toBeVisible()
  await page.screenshot({ path: 'test-results/dashboard-en.png', fullPage: true })
})

test('lock, reject a wrong password, unlock again', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Lock', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Unlock TalentLens' })).toBeVisible()
  await page.getByLabel('Master password').fill('not-the-password-1')
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByRole('alert')).toHaveText('The master password is not correct.')
  await page.getByLabel('Master password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
})
