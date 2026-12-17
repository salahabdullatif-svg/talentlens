import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import { TAG_TONE } from '../lib/search'
import { Card, CardHeader } from './ui/card'

/** Manual tags and pools of one candidate, editable in place. */
export function Memberships({ candidateId }: { candidateId: string }) {
  const { t } = useI18n()
  const engine = useEngine()
  const qc = useQueryClient()
  const mine = useQuery({ queryKey: ['memberships', candidateId], queryFn: () => engine.memberships(candidateId) })
  const tags = useQuery({ queryKey: ['tags'], queryFn: engine.tags })
  const pools = useQuery({ queryKey: ['pools'], queryFn: engine.pools })
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['memberships', candidateId] })
    qc.invalidateQueries({ queryKey: ['tags'] })
    qc.invalidateQueries({ queryKey: ['pools'] })
  }
  const change = useMutation({
    mutationFn: async (op: { kind: 'tag' | 'pool'; id: string; add: boolean }) => {
      const ids = [candidateId]
      if (op.kind === 'tag') return op.add ? engine.tagCandidates(op.id, ids) : engine.untagCandidates(op.id, ids)
      return op.add ? engine.addToPool(op.id, ids) : engine.removeFromPool(op.id, ids)
    },
    onSuccess: refresh,
  })
  const myTags = new Set(mine.data?.tags ?? [])
  const myPools = new Set((mine.data?.pools ?? []).map((p) => p.id))
  const manualTags = (tags.data ?? []).filter((x) => !x.smart)

  return (
    <Card>
      <CardHeader title={t('candidates.organize')} />
      <div className="space-y-3 text-sm" data-testid="memberships">
        <div className="flex flex-wrap items-center gap-1.5">
          {manualTags.filter((x) => myTags.has(x.id)).map((x) => (
            <span key={x.id} className={cn('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs', TAG_TONE[x.color])}>
              #{x.name}
              <button onClick={() => change.mutate({ kind: 'tag', id: x.id, add: false })} aria-label={t('tags.untag', { name: x.name })}>
                <X className="size-3" aria-hidden />
              </button>
            </span>
          ))}
          <select
            aria-label={t('search.addTag')}
            value=""
            onChange={(e) => e.target.value && change.mutate({ kind: 'tag', id: e.target.value, add: true })}
            className="rounded border border-border bg-surface px-2 py-0.5 text-xs"
          >
            <option value="">+ {t('search.addTag')}</option>
            {manualTags.filter((x) => !myTags.has(x.id)).map((x) => (
              <option key={x.id} value={x.id}>
                #{x.name}
              </option>
            ))}
          </select>
        </div>
        <ul className="space-y-1">
          {(mine.data?.pools ?? []).map((p) => (
            <li key={p.id} className="flex items-center gap-2">
              <span className="flex-1" dir="auto">
                {p.name} <span className="text-xs text-muted">· {t(`pools.kinds.${p.kind}`)}</span>
              </span>
              <button
                onClick={() => change.mutate({ kind: 'pool', id: p.id, add: false })}
                aria-label={t('pools.removeFrom', { name: p.name })}
                className="text-muted hover:text-danger"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
        <select
          aria-label={t('search.addToPool')}
          value=""
          onChange={(e) => e.target.value && change.mutate({ kind: 'pool', id: e.target.value, add: true })}
          className="rounded border border-border bg-surface px-2 py-0.5 text-xs"
        >
          <option value="">+ {t('search.addToPool')}</option>
          {(pools.data ?? []).filter((p) => !myPools.has(p.id)).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>
    </Card>
  )
}
