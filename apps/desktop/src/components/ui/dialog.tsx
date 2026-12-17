import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '../../lib/cn'

/** A modal dialog: Escape and the close button dismiss it, focus moves inside on open and
 *  returns to where it was on close. */
export function Dialog({
  title,
  onClose,
  children,
  className,
  closeLabel,
}: {
  title: ReactNode
  onClose: () => void
  children: ReactNode
  className?: string
  closeLabel: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const first = ref.current?.querySelector<HTMLElement>(
      'textarea, input, select, button:not([data-close])',
    )
    first?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      previous?.focus?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4 pt-[8vh]" onMouseDown={onClose}>
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : undefined}
        onMouseDown={(e) => e.stopPropagation()}
        className={cn('w-full max-w-lg rounded-lg border border-border bg-surface p-5 shadow-2xl', className)}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-base font-semibold" dir="auto">
            {title}
          </h2>
          <button data-close onClick={onClose} aria-label={closeLabel} className="rounded p-1 text-muted hover:bg-surface-2">
            <X className="size-4" aria-hidden />
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}
