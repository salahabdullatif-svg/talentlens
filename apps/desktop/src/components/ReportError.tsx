import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { Button } from './ui/button'

export type FeedbackTarget = 'card' | 'extraction' | 'search_interpretation' | 'match' | 'pairwise' | 'memo' | 'kit' | 'assistant'

/** "Report error" on an AI output: stored locally with the run it refers to. */
export function ReportError({ targetType, targetId }: { targetType: FeedbackTarget; targetId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const send = useMutation({
    mutationFn: () => engine.reportError(targetType, targetId, note.trim()),
    onSuccess: () => {
      setOpen(false)
      setNote('')
    },
  })
  if (!open)
    return (
      <div className="flex items-center gap-3">
        <button onClick={() => setOpen(true)} className="text-xs text-accent hover:underline">
          {targetType === 'card' ? t('card.report') : t('common.report')}
        </button>
        {send.isSuccess && <span className="text-xs text-ok">{t('card.reported')}</span>}
      </div>
    )
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (note.trim()) send.mutate()
      }}
    >
      <textarea
        value={note}
        onChange={(e) => setNote(e.target.value)}
        aria-label={t('card.reportNote')}
        placeholder={t('card.reportNote')}
        dir="auto"
        rows={3}
        className="w-full rounded-md border border-border bg-surface p-2 text-sm"
      />
      <div className="flex gap-2">
        <Button type="submit" className="px-2.5 py-1 text-xs" disabled={!note.trim() || send.isPending}>
          {t('card.reportSend')}
        </Button>
        <Button type="button" variant="ghost" className="px-2.5 py-1 text-xs" onClick={() => setOpen(false)}>
          {t('common.cancel')}
        </Button>
      </div>
    </form>
  )
}
