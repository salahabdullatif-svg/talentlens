import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Trash2 } from 'lucide-react'
import { useI18n } from '../i18n'
import { useEngine } from '../lib/engine-context'
import { useDescribeError } from '../lib/use-describe'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'

/** Local embedding model for meaning-based search. Downloaded only on the user's request;
 * candidate data never leaves the computer for this feature. */
export function SemanticModelCard() {
  const { t, fmtNumber, errorText } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const describe = useDescribeError()
  const status = useQuery({
    queryKey: ['search-status'],
    queryFn: engine.searchStatus,
    refetchInterval: (q) => (['downloading', 'verifying'].includes(q.state.data?.model.status ?? '') || q.state.data?.indexing ? 1000 : 10_000),
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['search-status'] })
  const install = useMutation({ mutationFn: engine.installModel, onSettled: refresh })
  const remove = useMutation({ mutationFn: engine.removeModel, onSettled: refresh })
  const s = status.data
  const m = s?.model
  const mb = (n: number) => fmtNumber(n / 1e6, { maximumFractionDigits: 0 })
  return (
    <Card>
      <CardHeader title={t('semantic.title')} />
      <div className="space-y-3 text-sm" data-testid="semantic-card">
        <p className="text-muted">{t('semantic.body')}</p>
        {s && (
          <p className="text-xs text-muted">
            {t('semantic.indexed', { n: fmtNumber(s.indexed), e: fmtNumber(s.embedded) })}
            {s.indexing && ` · ${t('semantic.indexing')}`}
          </p>
        )}
        {m && (
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={m.status === 'ready' ? 'ok' : m.status === 'failed' ? 'danger' : 'neutral'}>
              {t(`semantic.status.${m.status}`)}
            </Badge>
            {m.status === 'downloading' && m.total > 0 && (
              <span className="text-xs text-muted" dir="ltr">
                {mb(m.received)} / {mb(m.total)} MB
              </span>
            )}
            {m.error && <span className="text-xs text-danger">{errorText(m.error, m.error)}</span>}
          </div>
        )}
        {m && !m.available && <Alert tone="warn">{t('semantic.unavailable')}</Alert>}
        <div className="flex gap-2">
          {m?.status !== 'ready' ? (
            <Button
              onClick={() => install.mutate()}
              disabled={!m?.available || install.isPending || m?.status === 'downloading' || m?.status === 'verifying'}
            >
              <Download className="size-4" aria-hidden />
              {t('semantic.install')}
            </Button>
          ) : (
            <Button variant="secondary" onClick={() => window.confirm(t('semantic.removeConfirm')) && remove.mutate()}>
              <Trash2 className="size-4" aria-hidden />
              {t('semantic.remove')}
            </Button>
          )}
        </div>
        {(install.isError || remove.isError) && <Alert>{describe(install.error ?? remove.error)}</Alert>}
      </div>
    </Card>
  )
}
