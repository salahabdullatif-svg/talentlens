import { act, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { ar } from './ar'
import { en } from './en'
import { I18nProvider, useI18n } from './index'

function keys(obj: object, prefix = ''): string[] {
  return Object.entries(obj).flatMap(([k, v]) =>
    typeof v === 'string' ? [`${prefix}${k}`] : keys(v as object, `${prefix}${k}.`),
  )
}

function Probe() {
  const { t, setLang, errorText } = useI18n()
  return (
    <div>
      <span data-testid="label">{t('nav.dashboard')}</span>
      <span data-testid="vars">{t('empty.body', { m: 'M2' })}</span>
      <span data-testid="err">{errorText('invalid_password', 'x')}</span>
      <span data-testid="unknown">{errorText('nope', 'fallback')}</span>
      <button onClick={() => setLang('en')}>en</button>
    </div>
  )
}

describe('i18n', () => {
  beforeEach(() => localStorage.clear())

  it('has the same keys in Arabic and English', () => {
    expect(keys(ar).sort()).toEqual(keys(en).sort())
  })

  it('defaults to Arabic RTL and switches to English LTR', () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    )
    expect(document.documentElement.dir).toBe('rtl')
    expect(document.documentElement.lang).toBe('ar')
    expect(screen.getByTestId('label').textContent).toBe('لوحة التحكم')
    expect(screen.getByTestId('vars').textContent).toContain('M2')
    expect(screen.getByTestId('err').textContent).toBe('كلمة المرور الرئيسية غير صحيحة.')
    expect(screen.getByTestId('unknown').textContent).toBe('fallback')
    act(() => screen.getByText('en').click())
    expect(document.documentElement.dir).toBe('ltr')
    expect(screen.getByTestId('label').textContent).toBe('Dashboard')
    expect(localStorage.getItem('talentlens.lang')).toBe('en')
  })
})
