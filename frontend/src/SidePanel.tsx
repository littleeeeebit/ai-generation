import { X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Button } from './components/ui/button'

/** Below Tailwind's lg the panel covers the screen and behaves as a modal. */
const COVERS = '(max-width: 1023.98px)'
const TABBABLE = 'a[href], button, input, select, textarea, [tabindex]'

/** What Tab can reach inside `root`, in document order. */
function tabbable(root: HTMLElement) {
  return Array.from(root.querySelectorAll<HTMLElement>(TABBABLE)).filter((el) =>
    el.tabIndex >= 0 && !(el as HTMLButtonElement).disabled && !el.closest('[aria-hidden=true], [inert]') && el.getClientRects().length > 0)
}

/** A docked right column (lg and up) beside the screen's content, never over it; below lg it
 *  covers the screen, since a stacked column would open far from the card that opened it. While
 *  it covers the screen it is modal: focus moves in when it opens or when the window narrows
 *  under it, and Tab stays inside. Closing it at any width puts focus back on what opened it.
 *  Esc inside it, or anywhere outside a field, closes it. `width` is a Tailwind lg width class. */
export function SidePanel({ title, description, onClose, width = 'lg:w-[420px]', flush = false, children }: {
  title: React.ReactNode
  description?: React.ReactNode
  onClose: () => void
  width?: string
  /** True when the content brings its own padding and columns (a whole sheet). */
  flush?: boolean
  children: React.ReactNode
}) {
  const ref = useRef<HTMLElement>(null)
  const close = useRef(onClose)
  useLayoutEffect(() => { close.current = onClose })
  // Read while rendering, before a field inside takes focus with autoFocus at commit.
  const [opener] = useState(() => document.activeElement as HTMLElement | null)
  useEffect(() => {
    const panel = ref.current!
    const covers = matchMedia(COVERS)
    // Popovers and selects opened from the panel render in a portal outside it; they are its own.
    const ours = (el: EventTarget | null) => el instanceof Element && (panel.contains(el) || !!el.closest('[data-radix-popper-content-wrapper]'))
    // Where focus goes on close: the opener, or what held focus when the panel came to cover it.
    let back = opener
    // Whenever the panel covers the screen (on open, or when the window narrows past lg while it
    // is open), focus is inside it; nothing behind it can be reached by Tab, Enter or a click.
    const enter = () => {
      const active = document.activeElement
      if (!covers.matches || ours(active)) return
      if (active instanceof HTMLElement && active !== document.body) back = active
      panel.focus()
    }
    const onFocus = (e: FocusEvent) => { if (covers.matches && !ours(e.target)) panel.focus() }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Tab' && covers.matches) {
        const items = tabbable(panel)
        const active = document.activeElement
        if (!items.length) return e.preventDefault()
        if (!ours(active)) { e.preventDefault(); return items[0].focus() }
        if (!panel.contains(active)) return
        const edge = e.shiftKey ? items[0] : items[items.length - 1]
        if (active === edge || active === panel) { e.preventDefault(); (e.shiftKey ? items[items.length - 1] : items[0]).focus() }
        return
      }
      if (e.key !== 'Escape' || e.defaultPrevented) return
      const t = e.target as HTMLElement
      const field = t.closest('input, textarea, select, [role=combobox], [role=listbox]')
      if (panel.contains(t) || !field) close.current()
    }
    window.addEventListener('keydown', onKey)
    document.addEventListener('focusin', onFocus)
    covers.addEventListener('change', enter)
    enter()
    return () => {
      window.removeEventListener('keydown', onKey)
      document.removeEventListener('focusin', onFocus)
      covers.removeEventListener('change', enter)
      // At either width: focus inside the closing panel (or dropped with it) goes back; focus the
      // user already moved elsewhere, such as to another card, stays where it is.
      const active = document.activeElement
      if ((!active || active === document.body || ours(active)) && back?.isConnected) back.focus()
    }
  }, [opener])
  return (
    <aside
      ref={ref}
      tabIndex={-1}
      aria-label={typeof title === 'string' ? title : undefined}
      // lg:relative, not static: hidden native selects inside must not take the page as their box.
      className={`fixed inset-0 z-40 overflow-y-auto bg-background outline-none lg:relative lg:z-auto lg:h-full lg:shrink-0 lg:border-l lg:bg-card ${width}`}
    >
      <header className="sticky top-0 z-10 flex items-start gap-2 bg-inherit px-4 pt-3 pb-2">
        <div className="min-w-0 flex-1 space-y-0.5">
          <h2 className="text-base font-semibold break-words">{title}</h2>
          {description && <p className="text-xs font-medium text-muted-foreground tabular-nums">{description}</p>}
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="닫기" onClick={onClose}><X /></Button>
      </header>
      {flush ? children : <div className="px-4 pb-4">{children}</div>}
    </aside>
  )
}
