import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useMe } from '../lib/roles'
import { visibleNav } from '../nav'

/** Ctrl/Cmd+K palette (mounted only while open): navigation, and a candidate search for the typed text. */
export function CommandPalette({ onClose }: { onClose: () => void }) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const role = useMe()?.role

  const items = useMemo(() => {
    const q = query.trim().toLowerCase()
    const nav = visibleNav(role).filter((n) => !q || t(`nav.${n.key}`).toLowerCase().includes(q) || n.key.includes(q)).map((n) => ({
      key: n.key,
      icon: n.icon,
      label: t(`nav.${n.key}`),
      path: n.path,
    }))
    if (!q) return nav
    const search = {
      key: '__search',
      icon: Search,
      label: t('palette.searchFor', { q: query.trim() }),
      path: `/search?q=${encodeURIComponent(query.trim())}&mode=nl`,
    }
    return [...nav, search] // a matching section stays first, so Enter still navigates
  }, [query, t, role])

  const go = (i: number) => {
    const item = items[i]
    if (!item) return
    navigate(item.path)
    onClose()
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 pt-[15vh]" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('palette.placeholder')}
        className="w-full max-w-lg overflow-hidden rounded-lg border border-border bg-surface shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <input
          autoFocus
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActive(0)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') onClose()
            else if (e.key === 'ArrowDown') setActive((a) => Math.min(a + 1, items.length - 1))
            else if (e.key === 'ArrowUp') setActive((a) => Math.max(a - 1, 0))
            else if (e.key === 'Enter') go(active)
          }}
          placeholder={t('palette.placeholder')}
          aria-label={t('palette.placeholder')}
          className="w-full border-b border-border bg-transparent px-4 py-3 text-sm outline-none"
        />
        <ul role="listbox" className="max-h-80 overflow-y-auto p-1">
          {items.length === 0 && <li className="px-3 py-2 text-sm text-muted">{t('palette.none')}</li>}
          {items.map((item, i) => (
            <li
              key={item.key}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              onClick={() => go(i)}
              className={cn('flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm', i === active && 'bg-surface-2')}
            >
              <item.icon className="size-4 text-muted" aria-hidden />
              <span dir="auto">{item.label}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
