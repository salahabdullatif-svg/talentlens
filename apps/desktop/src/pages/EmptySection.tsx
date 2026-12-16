import { PageHeader } from '../components/Shell'
import { Card } from '../components/ui/card'
import { useI18n } from '../i18n'
import type { NavItem } from '../nav'

export function EmptySection({ item }: { item: NavItem }) {
  const { t } = useI18n()
  return (
    <div className="p-8">
      <PageHeader title={t(`nav.${item.key}`)} />
      <Card className="flex flex-col items-center py-16 text-center">
        <item.icon className="mb-4 size-10 text-muted" aria-hidden />
        <h2 className="font-semibold">{t('empty.title')}</h2>
        <p className="mt-1 max-w-sm text-sm text-muted">{t('empty.body', { m: item.milestone ?? '' })}</p>
      </Card>
    </div>
  )
}
