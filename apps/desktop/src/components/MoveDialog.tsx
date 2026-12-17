import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { STAGES, type Stage } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Button } from './ui/button'
import { Dialog } from './ui/dialog'
import { Alert } from './ui/field'

/** A stage change is a human decision: the reason is required and goes to the decision log. */
export function MoveDialog({
  appId,
  name,
  from,
  to: initial,
  jobId,
  candidateId,
  onClose,
  onMoved,
}: {
  appId: string
  name: string
  from: Stage
  to?: Stage
  jobId: string
  candidateId: string
  onClose: () => void
  onMoved?: (to: Stage) => void
}) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const [to, setTo] = useState<Stage>(initial ?? (STAGES[STAGES.indexOf(from) + 1] as Stage) ?? 'on_hold')
  const [reason, setReason] = useState('')
  const move = useMutation({
    mutationFn: () => engine.moveApplication(appId, to, reason.trim()),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pipeline', jobId] })
      qc.invalidateQueries({ queryKey: ['decisions', jobId] })
      qc.invalidateQueries({ queryKey: ['applications', candidateId] })
      qc.invalidateQueries({ queryKey: ['timeline', candidateId] })
      qc.invalidateQueries({ queryKey: ['pipeline-health'] })
      onMoved?.(to)
      onClose()
    },
  })
  const quick = t(`pipeline.quickReasons.${to}`)
  return (
    <Dialog title={t('pipeline.moveTo', { name })} onClose={onClose} closeLabel={t('pipeline.cancel')}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (reason.trim() && to !== from) move.mutate()
        }}
      >
        <fieldset>
          <legend className="sr-only">{t('pipeline.moveTo', { name })}</legend>
          <div className="flex flex-wrap gap-1.5" role="radiogroup">
            {STAGES.filter((s) => s !== from).map((s) => (
              <button
                key={s}
                type="button"
                role="radio"
                aria-checked={to === s}
                onClick={() => setTo(s)}
                className={
                  to === s
                    ? 'rounded-full border border-accent bg-accent/10 px-3 py-1 text-sm font-medium text-accent'
                    : 'rounded-full border border-border px-3 py-1 text-sm text-muted hover:text-text'
                }
              >
                {t(`pipeline.stages.${s}`)}
              </button>
            ))}
          </div>
        </fieldset>
        <div className="space-y-1.5">
          <label htmlFor="move-reason" className="block text-sm font-medium">
            {t('pipeline.reason')}
          </label>
          <textarea
            id="move-reason"
            required
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t('pipeline.reasonPlaceholder')}
            rows={3}
            dir="auto"
            className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm"
          />
          <p className="text-xs text-muted">{t('pipeline.reasonHint')}</p>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted">{t('pipeline.quick')}:</span>
            <button type="button" onClick={() => setReason(quick)} className="rounded border border-border px-2 py-0.5 hover:bg-surface-2">
              {quick}
            </button>
          </div>
        </div>
        {move.isError && <Alert>{describe(move.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('pipeline.cancel')}
          </Button>
          <Button type="submit" disabled={!reason.trim() || move.isPending}>
            {t('pipeline.confirm')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
