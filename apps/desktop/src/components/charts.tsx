import { useState, type ReactNode } from 'react'
import { seriesColour } from '../lib/charts'
import { cn } from '../lib/cn'

/* Small SVG/HTML charts for the comparison room and insights. Colours come from the validated
   tokens in index.css; text always uses text inks, never the series colour. */

export interface RadarSeries {
  id: string
  name: string
  values: (number | null)[] // per axis, 0..max; null = insufficient evidence
}

function truncate(s: string, n: number) {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s
}

/** Per-criterion profile of 2–5 candidates. The table next to it is its table view. */
export function RadarChart({
  axes, series, max = 4, focus, onFocus, insufficientLabel, size = 340,
}: {
  axes: string[]
  series: RadarSeries[]
  max?: number
  focus: string | null
  onFocus: (id: string | null) => void
  insufficientLabel: string
  size?: number
}) {
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null)
  const pad = 118
  const r = size / 2
  const c = r + pad
  const n = axes.length
  const angle = (i: number) => -Math.PI / 2 + (2 * Math.PI * i) / n
  const pt = (i: number, v: number) => [c + Math.cos(angle(i)) * (r * v) / max, c + Math.sin(angle(i)) * (r * v) / max]
  const order = [...series.keys()].sort((a, b) => Number(series[a].id === focus) - Number(series[b].id === focus))
  return (
    <div className="relative" onMouseLeave={() => setTip(null)}>
      <svg viewBox={`0 0 ${2 * c} ${2 * c}`} className="mx-auto block w-full max-w-[560px]" role="img" direction="ltr" style={{ direction: 'ltr' }}
        aria-label={series.map((s) => s.name).join(', ')}>
        {[1, 2, 3, 4].filter((k) => k <= max).map((k) => (
          <polygon key={k} fill="none" stroke="var(--grid)" strokeWidth={1}
            points={axes.map((_, i) => pt(i, k).join(',')).join(' ')} />
        ))}
        {axes.map((a, i) => {
          const [x, y] = pt(i, max)
          const [lx, ly] = pt(i, max + 0.35)
          const cos = Math.cos(angle(i))
          return (
            <g key={i}>
              <line x1={c} y1={c} x2={x} y2={y} stroke="var(--grid)" strokeWidth={1} />
              <text x={lx} y={ly} fontSize={11} fill="var(--muted)" dominantBaseline="middle" style={{ unicodeBidi: 'plaintext' }}
                textAnchor={Math.abs(cos) < 0.2 ? 'middle' : cos > 0 ? 'start' : 'end'}>
                <title>{a}</title>
                {truncate(a, 20)}
              </text>
            </g>
          )
        })}
        {[1, 2, 3, 4].filter((k) => k <= max).map((k) => (
          <text key={k} x={c + 3} y={c - (r * k) / max} fontSize={9} fill="var(--muted)" dominantBaseline="middle">{k}</text>
        ))}
        {order.map((si) => {
          const s = series[si]
          const colour = seriesColour(si, series.length, focus, s.id)
          const muted = colour === 'var(--deemph)'
          const pts = s.values.map((v, i) => pt(i, v ?? 0))
          return (
            <g key={s.id} data-testid={`radar-${s.id}`}>
              <polygon points={pts.map((p) => p.join(',')).join(' ')} fill={colour} fillOpacity={muted ? 0.04 : 0.12}
                stroke={colour} strokeWidth={muted ? 1.5 : 2} strokeLinejoin="round" />
              {pts.map(([x, y], i) => (
                <g key={i}>
                  <circle cx={x} cy={y} r={4} fill={s.values[i] == null ? 'var(--surface)' : colour}
                    stroke={s.values[i] == null ? colour : 'var(--surface)'} strokeWidth={2} />
                  <circle cx={x} cy={y} r={12} fill="transparent"
                    onMouseEnter={() => setTip({ x, y, text: `${s.name} · ${axes[i]}: ${s.values[i] ?? insufficientLabel}${s.values[i] != null ? ` / ${max}` : ''}` })}
                    onClick={() => onFocus(focus === s.id ? null : s.id)} />
                </g>
              ))}
            </g>
          )
        })}
      </svg>
      {tip && (
        <div role="tooltip" className="pointer-events-none absolute z-10 rounded-md border border-border bg-surface px-2 py-1 text-xs shadow-sm"
          style={{ left: `${(tip.x / (2 * c)) * 100}%`, top: `${(tip.y / (2 * c)) * 100}%`, transform: 'translate(-50%, -130%)' }}
          dir="auto">
          {tip.text}
        </div>
      )}
    </div>
  )
}

/** Legend that doubles as the focus control (a series' identity never rests on colour alone). */
export function Legend({ items, focus, onFocus }: {
  items: { id: string; name: string }[]
  focus: string | null
  onFocus: (id: string | null) => void
}) {
  return (
    <ul className="flex flex-wrap gap-2">
      {items.map((it, i) => {
        const colour = seriesColour(i, items.length, focus, it.id)
        return (
          <li key={it.id}>
            <button
              type="button"
              aria-pressed={focus === it.id}
              onClick={() => onFocus(focus === it.id ? null : it.id)}
              className={cn('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs',
                focus === it.id ? 'border-accent' : 'border-border')}
            >
              <span aria-hidden className="inline-block size-2.5 rounded-full" style={{ background: colour }} />
              <span dir="auto">{it.name}</span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

/** Ranked or ordered bars in one hue, a name and a figure per row (meter list). */
export function BarList({ rows, total, format }: {
  rows: { key: string; label: ReactNode; value: number; hint?: string }[]
  total?: number
  format?: (v: number) => string
}) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="space-y-1.5">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[minmax(6rem,11rem)_1fr_auto] items-center gap-3 text-sm" title={r.hint}>
          <span className="truncate" dir="auto">{r.label}</span>
          <span className="h-2.5 rounded-e bg-surface-2" aria-hidden>
            <span className="block h-full rounded-e-[4px]" style={{ width: `${(r.value / max) * 100}%`, background: 'var(--series-1)' }} />
          </span>
          <span className="tabular-nums text-xs text-muted">
            {format ? format(r.value) : r.value}
            {total ? ` · ${Math.round((r.value / total) * 100)}%` : ''}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** Before → after per item: earlier share (light) to recent share (dark), same hue. */
export function Dumbbell({ rows, labels }: {
  rows: { key: string; label: string; before: number; after: number; extra?: ReactNode }[]
  labels: { before: string; after: string }
}) {
  const max = Math.max(0.01, ...rows.flatMap((r) => [r.before, r.after]))
  const pct = (v: number) => `${Math.round(v * 1000) / 10}%`
  return (
    <div>
      <div className="mb-2 flex gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full" style={{ background: 'var(--seq-lo)' }} />{labels.before}</span>
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-full" style={{ background: 'var(--seq-hi)' }} />{labels.after}</span>
      </div>
      <ul className="space-y-2">
        {rows.map((r) => {
          const a = (r.before / max) * 100
          const b = (r.after / max) * 100
          return (
            <li key={r.key} className="grid grid-cols-[minmax(6rem,10rem)_1fr_auto] items-center gap-3 text-sm"
              title={`${r.label}: ${pct(r.before)} → ${pct(r.after)}`}>
              <span className="truncate" dir="auto">{r.label}</span>
              <span className="relative h-3" aria-hidden>
                <span className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-border"
                  style={{ insetInlineStart: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }} />
                <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full rtl:translate-x-1/2"
                  style={{ insetInlineStart: `${a}%`, background: 'var(--seq-lo)' }} />
                <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full rtl:translate-x-1/2"
                  style={{ insetInlineStart: `${b}%`, background: 'var(--seq-hi)' }} />
              </span>
              <span className="flex items-center gap-2 text-xs tabular-nums text-muted">
                {pct(r.before)} → <span className="text-text">{pct(r.after)}</span>
                {r.extra}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

const LEVEL_STYLE: Record<string, { background: string; color: string }> = {
  well_covered: { background: 'var(--seq-hi)', color: 'var(--seq-hi-fg)' },
  scarce: { background: 'var(--seq-lo)', color: 'var(--seq-lo-fg)' },
  absent: { background: 'var(--surface-2)', color: 'var(--text)' },
  unknown: { background: 'transparent', color: 'var(--muted)' },
}

/** One coverage cell: ordinal colour plus the count printed in it, so colour is never alone. */
export function HeatCellView({ level, text, title }: { level: string; text: string; title: string }) {
  const st = LEVEL_STYLE[level] ?? LEVEL_STYLE.unknown
  return (
    <span title={title} data-level={level}
      className={cn('flex h-9 min-w-14 items-center justify-center rounded-[4px] px-2 text-xs tabular-nums',
        level === 'unknown' && 'border border-dashed border-border', level === 'absent' && 'border border-border')}
      style={st}>
      {text}
    </span>
  )
}

export function HeatLegend({ labels }: { labels: Record<'well_covered' | 'scarce' | 'absent' | 'unknown', string> }) {
  return (
    <ul className="flex flex-wrap gap-3 text-xs text-muted">
      {(Object.keys(labels) as (keyof typeof labels)[]).map((k) => (
        <li key={k} className="inline-flex items-center gap-1.5">
          <span aria-hidden className={cn('inline-block size-3 rounded-[3px]', k === 'unknown' && 'border border-dashed border-border',
            k === 'absent' && 'border border-border')} style={{ background: LEVEL_STYLE[k].background }} />
          {labels[k]}
        </li>
      ))}
    </ul>
  )
}
