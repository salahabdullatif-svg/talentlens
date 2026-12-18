import { useQuery } from '@tanstack/react-query'
import { ShieldAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { cn } from '../lib/cn'
import { useEngine } from '../lib/engine-context'
import type { DocumentDetail, SourceSpan } from '../lib/types'
import { Badge } from './ui/badge'

/** Original CV beside the extraction: page image (PDF/images) or extracted text with the
 * selected evidence highlighted. */
export function DocumentViewer({ doc, highlight }: { doc: DocumentDetail; highlight: SourceSpan | null }) {
  const { t, fmtNumber } = useI18n()
  const engine = useEngine()
  // Blind review: the page image would show the name and photo, so only masked text is shown.
  const hasImage = !doc.blind && ['pdf', 'png', 'jpg', 'tiff', 'webp', 'bmp'].includes(doc.file_type ?? '')
  const [mode, setMode] = useState<'text' | 'image'>('text')
  const [page, setPage] = useState(1)
  const [ignored, setIgnored] = useState<SourceSpan | null>(null) // evidence the user paged away from
  const mark = useRef<HTMLElement>(null)
  // Follow the selected evidence to its page until the user picks another page.
  const shownPage = highlight && highlight !== ignored ? highlight.page : page

  useEffect(() => {
    mark.current?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [highlight])

  const image = useQuery({
    queryKey: ['page-image', doc.id, shownPage],
    queryFn: () => engine.pageImage(doc.id, shownPage),
    enabled: hasImage && mode === 'image',
    staleTime: Infinity,
  })
  useEffect(() => {
    const url = image.data
    return () => {
      if (url) URL.revokeObjectURL(url)
    }
  }, [image.data])

  const current = doc.pages.find((p) => p.number === shownPage)
  const text = current?.text ?? ''
  const hl = highlight && highlight.page === shownPage ? highlight : null

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-2">
        <div role="tablist" className="flex rounded-md bg-surface-2 p-0.5 text-xs">
          <TabButton active={mode === 'text'} onClick={() => setMode('text')}>
            {t('review.text')}
          </TabButton>
          {hasImage && (
            <TabButton active={mode === 'image'} onClick={() => setMode('image')}>
              {t('review.image')}
            </TabButton>
          )}
        </div>
        {doc.blind && (
          <Badge tone="accent" className="gap-1">
            <ShieldAlert className="size-3" aria-hidden />
            {t('privacy.blindDoc')}
          </Badge>
        )}
        {doc.pages.length > 1 && (
          <select
            aria-label={t('documents.pages')}
            value={shownPage}
            onChange={(e) => {
              setPage(Number(e.target.value))
              setIgnored(highlight)
            }}
            className="rounded border border-border bg-surface px-2 py-1 text-xs"
          >
            {doc.pages.map((p) => (
              <option key={p.number} value={p.number}>
                {t('review.page', { n: p.number })}
              </option>
            ))}
          </select>
        )}
        {current?.method === 'ocr' && (
          <Badge tone="warn">
            {t('documents.ocr')} {current.ocr_confidence != null && fmtNumber(current.ocr_confidence * 100, { maximumFractionDigits: 0 }) + '%'}
          </Badge>
        )}
      </div>
      {doc.findings.length > 0 && (
        <div className="mt-2 rounded-md border border-danger/40 bg-danger/5 p-2 text-xs" data-testid="findings">
          <p className="mb-1 flex items-center gap-1 font-medium text-danger">
            <ShieldAlert className="size-4" aria-hidden />
            {t('review.findings')}
          </p>
          <ul className="space-y-0.5">
            {doc.findings.map((f, i) => (
              <li key={i}>
                {t(`findings.${f.kind}`)}
                {f.excerpt && (
                  <span className="text-muted" dir="auto">
                    {' '}
                    — “{f.excerpt.slice(0, 120)}”
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mt-2 min-h-0 flex-1 overflow-auto rounded-md border border-border bg-surface">
        {mode === 'image' && hasImage ? (
          image.data ? (
            <img src={image.data} alt={t('review.page', { n: shownPage })} className="w-full" />
          ) : (
            <p className="p-4 text-sm text-muted">{t('common.loading')}</p>
          )
        ) : (
          <pre className="whitespace-pre-wrap break-words p-4 font-sans text-sm leading-relaxed" dir="auto" data-testid="doc-text">
            {hl ? (
              <>
                {text.slice(0, hl.start)}
                <mark ref={mark} className="rounded bg-warn/30 px-0.5 text-text">
                  {text.slice(hl.start, hl.end)}
                </mark>
                {text.slice(hl.end)}
              </>
            ) : (
              text
            )}
          </pre>
        )}
      </div>
    </div>
  )
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) {
  return (
    <button
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn('rounded px-2.5 py-1', active ? 'bg-surface font-medium shadow-sm' : 'text-muted')}
    >
      {children}
    </button>
  )
}
