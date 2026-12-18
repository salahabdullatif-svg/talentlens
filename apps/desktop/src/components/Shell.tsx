import { Lock, Search, UserRound } from 'lucide-react'
import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useMe } from '../lib/roles'
import { visibleNav } from '../nav'

export function Shell({
  children,
  onLock,
  onOpenPalette,
}: {
  children: ReactNode
  onLock: () => void
  onOpenPalette: () => void
}) {
  const { t } = useI18n()
  const me = useMe()
  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-e border-border bg-surface">
        <div className="px-5 pb-4 pt-5">
          <div className="text-lg font-semibold tracking-tight">{t('app.name')}</div>
          <div className="text-xs text-muted">{t('app.tagline')}</div>
        </div>
        <button
          onClick={onOpenPalette}
          className="mx-3 mb-3 flex items-center gap-2 rounded-md border border-border bg-surface-2 px-3 py-1.5 text-sm text-muted"
        >
          <Search className="size-4" aria-hidden />
          <span className="flex-1 text-start">{t('palette.placeholder')}</span>
          <kbd className="text-xs" dir="ltr">
            {t('palette.hint')}
          </kbd>
        </button>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto px-3">
          {visibleNav(me?.role).map((item) => (
            <NavLink
              key={item.key}
              to={item.path}
              end={item.path === '/'}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-3 py-2 text-sm',
                  isActive ? 'bg-accent/10 font-medium text-accent' : 'text-text hover:bg-surface-2',
                )
              }
            >
              <item.icon className="size-4 shrink-0 rtl:-scale-x-100" aria-hidden />
              <span className="flex-1">{t(`nav.${item.key}`)}</span>
              {item.milestone && <span className="text-[10px] text-muted">{item.milestone}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-border p-3">
          {me?.user && (
            <div className="mb-1 flex items-center gap-3 px-3 py-1.5 text-sm" data-testid="signed-in-user">
              <UserRound className="size-4 text-muted" aria-hidden />
              <div className="min-w-0">
                <div className="truncate font-medium">{me.user.display_name}</div>
                <div className="text-xs text-muted">{t(`roles.${me.user.role}`)}</div>
              </div>
            </div>
          )}
          <button
            onClick={onLock}
            className="flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm text-muted hover:bg-surface-2"
          >
            <Lock className="size-4" aria-hidden />
            {t('common.lock')}
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
    </div>
  )
}

export function PageHeader({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <header className="mb-6">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
    </header>
  )
}
