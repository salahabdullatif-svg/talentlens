import { useMutation, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import type { TablePreview } from '../lib/types'
import { useDescribeError } from '../lib/use-describe'
import { Button } from './ui/button'
import { Alert } from './ui/field'

export function TableImportDialog({ onClose }: { onClose: () => void }) {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const dialog = useRef<HTMLDialogElement>(null)
  const [preview, setPreview] = useState<TablePreview | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  const load = useMutation({
    mutationFn: engine.tablePreview,
    onSuccess: (p) => {
      setPreview(p)
      setMapping(p.suggested)
    },
  })
  const commit = useMutation({
    mutationFn: () => engine.tableCommit(preview!.token, mapping),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['candidates'] })
      qc.invalidateQueries({ queryKey: ['queue'] })
    },
  })

  const used = new Set(Object.values(mapping))
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby="table-import-title"
      className="m-auto w-[min(900px,92vw)] rounded-lg border border-border bg-surface p-0 text-text backdrop:bg-black/40"
    >
      <div className="flex items-start justify-between gap-4 border-b border-border p-5">
        <div>
          <h2 id="table-import-title" className="text-lg font-semibold">
            {t('table.title')}
          </h2>
          <p className="mt-1 text-sm text-muted">{t('table.hint')}</p>
        </div>
        <button onClick={() => dialog.current?.close()} aria-label={t('common.cancel')} className="rounded p-1 hover:bg-surface-2">
          <X className="size-5" aria-hidden />
        </button>
      </div>
      <div className="max-h-[65vh] space-y-4 overflow-y-auto p-5">
        <label className="block text-sm font-medium">
          {t('table.choose')}
          <input
            type="file"
            accept=".csv,.xlsx"
            data-testid="table-input"
            className="mt-2 block text-sm"
            onChange={(e) => e.target.files?.[0] && load.mutate(e.target.files[0])}
          />
        </label>
        {load.isError && <Alert>{describe(load.error)}</Alert>}
        {preview && !commit.data && (
          <>
            <p className="text-sm text-muted">{t('table.rows', { n: fmtNumber(preview.total) })}</p>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-start text-xs text-muted">
                  <th className="py-2 text-start font-medium">{t('table.column')}</th>
                  <th className="py-2 text-start font-medium">{t('table.field')}</th>
                  <th className="py-2 text-start font-medium" />
                </tr>
              </thead>
              <tbody>
                {preview.columns.map((col, i) => (
                  <tr key={col} className="border-b border-border/60">
                    <td className="py-2 pe-3 font-medium" dir="auto">
                      {col}
                    </td>
                    <td className="py-2 pe-3">
                      <select
                        aria-label={col}
                        className="w-full rounded-md border border-border bg-surface px-2 py-1.5 text-sm"
                        value={mapping[col] ?? ''}
                        onChange={(e) => {
                          const next = { ...mapping }
                          if (e.target.value) next[col] = e.target.value
                          else delete next[col]
                          setMapping(next)
                        }}
                      >
                        <option value="">{t('table.ignore')}</option>
                        {preview.fields.map((f) => (
                          <option key={f} value={f} disabled={used.has(f) && mapping[col] !== f}>
                            {t(`table.fields.${f}`)}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="max-w-[260px] truncate py-2 text-xs text-muted" dir="auto">
                      {preview.rows
                        .slice(0, 3)
                        .map((r) => r[i])
                        .filter(Boolean)
                        .join(' · ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        {commit.isError && <Alert>{describe(commit.error)}</Alert>}
        {commit.data && (
          <Alert tone="ok">
            <span data-testid="table-result">
              {t('table.result', {
                created: commit.data.created,
                updated: commit.data.updated,
                skipped: commit.data.skipped,
                dups: commit.data.possible_duplicates,
              })}
            </span>
          </Alert>
        )}
      </div>
      <div className="flex justify-end gap-2 border-t border-border p-4">
        <Button variant="secondary" onClick={() => dialog.current?.close()}>
          {commit.data ? t('common.done') : t('common.cancel')}
        </Button>
        {preview && !commit.data && (
          <Button onClick={() => commit.mutate()} disabled={commit.isPending || used.size === 0}>
            {t('table.import', { n: fmtNumber(preview.total) })}
          </Button>
        )}
      </div>
    </dialog>
  )
}
