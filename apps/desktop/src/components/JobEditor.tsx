import { AlertTriangle, Plus, Scale, Trash2 } from 'lucide-react'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardHeader } from './ui/card'
import { Alert } from './ui/field'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { KINDS, newCriterion, rebalance, setWeight, totalWeight } from '../lib/jobs'
import { filterChips, type TaxIndex } from '../lib/search'
import type { Criterion, JobProfile, ProxyWarning } from '../lib/types'

const input = 'w-full rounded-md border border-border bg-surface px-3 py-2 text-sm'

export function JobEditor({
  profile,
  onChange,
  warnings,
  ix,
}: {
  profile: JobProfile
  onChange: (p: JobProfile) => void
  warnings: ProxyWarning[]
  ix: TaxIndex
}) {
  const { t } = useI18n()
  const total = totalWeight(profile.criteria)
  const set = <K extends keyof JobProfile>(k: K, v: JobProfile[K]) => onChange({ ...profile, [k]: v })
  const setCrit = (i: number, patch: Partial<Criterion>) =>
    set('criteria', profile.criteria.map((c, j) => (j === i ? { ...c, ...patch } : c)))
  const general = warnings.filter((w) => !w.criterion_id)

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title={t('jobs.editor.about')} />
        <div className="grid gap-4 md:grid-cols-2">
          <label className="space-y-1.5 text-sm font-medium md:col-span-2">
            {t('jobs.editor.title')}
            <input className={input} dir="auto" value={profile.title} onChange={(e) => set('title', e.target.value)} />
          </label>
          <label className="space-y-1.5 text-sm font-medium md:col-span-2">
            {t('jobs.editor.purpose')}
            <textarea className={input} rows={2} dir="auto" value={profile.purpose} onChange={(e) => set('purpose', e.target.value)} />
          </label>
          <label className="space-y-1.5 text-sm font-medium md:col-span-2">
            {t('jobs.editor.responsibilities')}
            <textarea
              className={input}
              rows={4}
              dir="auto"
              value={profile.responsibilities.join('\n')}
              onChange={(e) => set('responsibilities', e.target.value.split('\n').filter((x, i, a) => x.trim() || i === a.length - 1))}
            />
          </label>
          <label className="space-y-1.5 text-sm font-medium">
            {t('jobs.editor.location')}
            <input className={input} dir="auto" value={profile.location} onChange={(e) => set('location', e.target.value)} />
          </label>
          <label className="space-y-1.5 text-sm font-medium">
            {t('jobs.editor.budget')}
            <input className={input} dir="auto" value={profile.budget ?? ''} onChange={(e) => set('budget', e.target.value)} />
            <span className="block text-xs font-normal text-muted">{t('jobs.editor.budgetHint')}</span>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1.5 text-sm font-medium">
              {t('jobs.editor.minYears')}
              <input
                className={input}
                type="number"
                min={0}
                max={50}
                value={profile.min_years ?? ''}
                onChange={(e) => set('min_years', e.target.value === '' ? null : Number(e.target.value))}
              />
            </label>
            <label className="space-y-1.5 text-sm font-medium">
              {t('jobs.editor.idealYears')}
              <input
                className={input}
                type="number"
                min={0}
                max={50}
                value={profile.ideal_years ?? ''}
                onChange={(e) => set('ideal_years', e.target.value === '' ? null : Number(e.target.value))}
              />
            </label>
          </div>
        </div>
        {profile.roles.length > 0 && (
          <p className="mt-3 text-xs text-muted">
            {t('jobs.editor.roles')}: {profile.roles.map(ix.role).join('، ')}
          </p>
        )}
      </Card>

      {general.length > 0 && (
        <Alert tone="warn">
          {general.map((w, i) => (
            <p key={i}>
              <AlertTriangle className="me-1 inline size-4" aria-hidden />
              {t(`jobs.proxy.${w.code}`)} — “{w.excerpt}”
            </p>
          ))}
        </Alert>
      )}

      <Card>
        <CardHeader
          title={t('jobs.editor.criteria')}
          description={t('jobs.editor.criteriaHint')}
          action={
            <div className="flex items-center gap-2">
              <Badge tone={total === 100 ? 'ok' : 'danger'}>
                <span data-testid="weight-total">{t('jobs.editor.total', { n: total })}</span>
              </Badge>
              <Button
                variant="secondary"
                onClick={() => {
                  const w = rebalance(profile.criteria.map((c) => c.weight))
                  set('criteria', profile.criteria.map((c, i) => ({ ...c, weight: w[i] })))
                }}
                disabled={total === 100}
              >
                <Scale className="size-4" aria-hidden />
                {t('jobs.editor.balance')}
              </Button>
            </div>
          }
        />
        <ul className="space-y-3">
          {profile.criteria.map((c, i) => {
            const mine = warnings.filter((w) => w.criterion_id === c.id)
            const chips = c.check ? filterChips(c.check, ix, t) : []
            return (
              <li key={c.id} className={cn('rounded-md border p-3', mine.length ? 'border-warn/50' : 'border-border')} aria-label={c.label || c.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    className={cn(input, 'min-w-48 flex-1 font-medium')}
                    dir="auto"
                    aria-label={t('jobs.editor.label')}
                    value={c.label}
                    onChange={(e) => setCrit(i, { label: e.target.value })}
                  />
                  <select
                    className="rounded-md border border-border bg-surface px-2 py-2 text-sm"
                    aria-label={t('jobs.editor.kind')}
                    value={c.kind}
                    onChange={(e) => setCrit(i, { kind: e.target.value as Criterion['kind'] })}
                  >
                    {KINDS.map((k) => (
                      <option key={k} value={k}>{t(`jobs.kind.${k}`)}</option>
                    ))}
                  </select>
                  <label className="flex items-center gap-1.5 text-sm">
                    <input type="checkbox" checked={c.must_have} onChange={(e) => setCrit(i, { must_have: e.target.checked })} />
                    {t('jobs.editor.mustHave')}
                  </label>
                  <label className="flex items-center gap-1.5 text-sm">
                    <input type="checkbox" checked={c.trainable} onChange={(e) => setCrit(i, { trainable: e.target.checked })} />
                    {t('jobs.editor.trainable')}
                  </label>
                  <Button
                    variant="ghost"
                    aria-label={t('common.remove')}
                    disabled={profile.criteria.length === 1}
                    onClick={() => {
                      const rest = profile.criteria.filter((_, j) => j !== i)
                      const w = rebalance(rest.map((x) => x.weight))
                      set('criteria', rest.map((x, j) => ({ ...x, weight: w[j] })))
                    }}
                  >
                    <Trash2 className="size-4" aria-hidden />
                  </Button>
                </div>
                <div className="mt-2 flex items-center gap-3">
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={c.weight}
                    aria-label={t('jobs.editor.weightOf', { label: c.label || c.id })}
                    onChange={(e) => set('criteria', setWeight(profile.criteria, i, Number(e.target.value)))}
                    className="flex-1 accent-[var(--color-accent)]"
                  />
                  <span className="w-12 text-end text-sm tabular-nums">{c.weight}%</span>
                </div>
                {c.description && <p className="mt-1 text-xs text-muted" dir="auto">{c.description}</p>}
                {c.indicators.length > 0 && (
                  <ul className="mt-1 list-disc ps-5 text-xs text-muted">
                    {c.indicators.map((x, k) => <li key={k} dir="auto">{x}</li>)}
                  </ul>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
                  {chips.length > 0 ? (
                    <>
                      <span className="text-muted">{c.must_have ? t('jobs.editor.checkedKnockout') : t('jobs.editor.checked')}</span>
                      {chips.map((ch) => <Badge key={ch.key}>{ch.label}</Badge>)}
                    </>
                  ) : (
                    <span className="text-muted">{t('jobs.editor.aiJudged')}</span>
                  )}
                </div>
                {mine.map((w, k) => (
                  <p key={k} className="mt-2 text-xs text-warn">
                    <AlertTriangle className="me-1 inline size-3" aria-hidden />
                    {t(`jobs.proxy.${w.code}`)}{w.excerpt ? ` — “${w.excerpt}”` : ''}
                  </p>
                ))}
              </li>
            )
          })}
        </ul>
        <Button
          variant="secondary"
          className="mt-3"
          onClick={() => set('criteria', [...profile.criteria, newCriterion(profile.criteria, t('jobs.editor.newCriterion'))])}
          disabled={profile.criteria.length >= 30}
        >
          <Plus className="size-4" aria-hidden />
          {t('jobs.editor.add')}
        </Button>
      </Card>
    </div>
  )
}
