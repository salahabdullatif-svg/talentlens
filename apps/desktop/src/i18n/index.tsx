import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ar } from './ar'
import { en, type Dictionary } from './en'

export type Lang = 'ar' | 'en'
const dictionaries: Record<Lang, Dictionary> = { ar, en }
const STORAGE_KEY = 'talentlens.lang'

interface I18n {
  lang: Lang
  dir: 'rtl' | 'ltr'
  setLang: (l: Lang) => void
  t: (key: string, vars?: Record<string, string | number>) => string
  errorText: (code: string, fallback: string) => string
  fmtNumber: (n: number, opts?: Intl.NumberFormatOptions) => string
}

const Ctx = createContext<I18n | null>(null)

function lookup(dict: Dictionary, key: string): string | undefined {
  let node: unknown = dict
  for (const part of key.split('.')) {
    if (node && typeof node === 'object' && part in node) node = (node as Record<string, unknown>)[part]
    else return undefined
  }
  return typeof node === 'string' ? node : undefined
}

export function initialLang(): Lang {
  const stored = localStorage.getItem(STORAGE_KEY)
  return stored === 'en' || stored === 'ar' ? stored : 'ar'
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang)
  const dir = lang === 'ar' ? 'rtl' : 'ltr'

  useEffect(() => {
    document.documentElement.lang = lang
    document.documentElement.dir = dir
  }, [lang, dir])

  const setLang = useCallback((l: Lang) => {
    localStorage.setItem(STORAGE_KEY, l)
    setLangState(l)
  }, [])

  const value = useMemo<I18n>(() => {
    const dict = dictionaries[lang]
    const t = (key: string, vars?: Record<string, string | number>) => {
      let s = lookup(dict, key) ?? lookup(en, key) ?? key
      for (const [k, v] of Object.entries(vars ?? {})) s = s.replace(`{${k}}`, String(v))
      return s
    }
    return {
      lang,
      dir,
      setLang,
      t,
      errorText: (code, fallback) => lookup(dict, `errors.${code}`) ?? fallback,
      // Latin digits and "." decimals in both languages (ADR-014): amounts sit next to
      // Latin model names and match how USD prices appear on invoices.
      fmtNumber: (n, opts) => new Intl.NumberFormat('en-US', opts).format(n),
    }
  }, [lang, dir, setLang])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useI18n(): I18n {
  const v = useContext(Ctx)
  if (!v) throw new Error('useI18n outside I18nProvider')
  return v
}
