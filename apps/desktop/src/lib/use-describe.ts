import { useI18n } from '../i18n'
import { EngineApiError } from './engine'

/** Localized message for an engine error (falls back to the engine's English text). */
export function useDescribeError() {
  const { t, errorText } = useI18n()
  return (e: unknown) => (e instanceof EngineApiError ? errorText(e.code, e.message) : t('common.error'))
}
