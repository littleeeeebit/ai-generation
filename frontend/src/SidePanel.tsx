import { X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Button } from './components/ui/button'

/** A docked right column (lg and up) beside the screen's content, never over it; below lg it
 *  covers the screen, since a stacked column would open far from the card that opened it. Esc
 *  inside it, or anywhere outside a field, closes it. `width` is a Tailwind lg width class. */
export function SidePanel({ title, description, onClose, width = 'lg:w-[420px]', children }: {
  title: React.ReactNode
  description?: React.ReactNode
  onClose: () => void
  width?: string
  children: React.ReactNode
}) {
  const ref = useRef<HTMLElement>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      const t = e.target as HTMLElement
      const field = t.closest('input, textarea, select, [role=combobox], [role=listbox]')
      if (ref.current?.contains(t) || !field) close.current()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <aside
      ref={ref}
      aria-label={typeof title === 'string' ? title : undefined}
      // lg:relative, not static: hidden native selects inside must not take the page as their box.
      className={`fixed inset-0 z-40 overflow-y-auto bg-background lg:relative lg:z-auto lg:h-full lg:shrink-0 lg:border-l lg:bg-card ${width}`}
    >
      <header className="sticky top-0 z-10 flex items-start gap-2 bg-inherit px-4 pt-3 pb-2">
        <div className="min-w-0 flex-1 space-y-0.5">
          <h2 className="text-base font-semibold break-words">{title}</h2>
          {description && <p className="text-xs font-medium text-muted-foreground tabular-nums">{description}</p>}
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="닫기" onClick={onClose}><X /></Button>
      </header>
      <div className="px-4 pb-4">{children}</div>
    </aside>
  )
}
