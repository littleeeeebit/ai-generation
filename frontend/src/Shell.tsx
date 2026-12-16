import { createContext, useContext, useEffect, useRef, type ReactNode } from 'react'
import { Icon, Sprite } from './ui/icons'
import { DEVELOPER_VIEWS, NORMAL_VIEWS, VIEW_LABEL, type DeveloperView, type NormalView } from './views'

/** What the chrome says about the machine; any screen that draws its own header reads it here. */
export const ShellStatus = createContext<{ ready: string; gpu: string }>({ ready: '연결 안 됨', gpu: '' })

/** The header row a screen draws when it carries header controls of its own. */
export function TopBar({ title, children }: { title?: string; children?: ReactNode }) {
  const { ready } = useContext(ShellStatus)
  return (
    <header className="top" data-ui-shell="header">
      <div className="brand"><Icon name="mark" /><span>studio</span></div>
      {title && <h1 className="pc-only">{title}</h1>}
      {title && <span className="mobile-name phone-only">{title}</span>}
      <div className="hardware phone-only"><Icon name="chip" /><span>{ready}</span></div>
      {children}
    </header>
  )
}

/** The icon each destination carries in the rail and in the menu. */
const VIEW_ICON: Record<NormalView | DeveloperView, string> = {
  Gallery: 'gallery', Freefield: 'free', Panorama: 'panorama', Comics: 'comic',
  Characters: 'person', LoRAs: 'mark', Models: 'install', Settings: 'sliders',
  PoseBenchmark: 'pose', LayoutChooser: 'compare',
}

type AnyView = NormalView | DeveloperView

const PHONE_ROUTES: readonly NormalView[] = ['Gallery', 'Freefield', 'Panorama', 'Comics']
/** The rail groups the creative sections, the assets, then the install-wide screens. */
const NAV_GROUPS: readonly (readonly AnyView[])[] = [
  ['Gallery', 'Freefield', 'Panorama', 'Comics'],
  ['Characters', 'LoRAs'],
  ['Models', 'Settings'],
]

/** The rail entries for a mode, with a divider between each group. */
function navEntries(views: readonly AnyView[]): (AnyView | 'divider')[] {
  if (views !== NORMAL_VIEWS) return views.flatMap((v, i) => (i === 0 ? [v] : ['divider', v]))
  return views.flatMap((v, i) => {
    const group = NAV_GROUPS.findIndex((g) => g.includes(v))
    const first = group === 0 || !NAV_GROUPS[group - 1].includes(views[i - 1])
    return first && i > 0 ? ['divider', v] : [v]
  })
}

type Props = {
  screen: string
  title?: string
  view: AnyView
  developer: boolean
  health?: { ready: boolean; gpu?: string | null; attention?: string | null; model?: string | null }
  header?: ReactNode
  /** False when the active screen draws its own header row (it uses TopBar). */
  top?: boolean
  onNavigate: (view: AnyView) => void
  onDeveloper: (on: boolean) => void
  children: ReactNode
}

/** The shared Studio shell: rail navigation on desktop, bottom navigation on phones, and the menu
 *  sheet both widths open for the destinations the narrower chrome leaves out. */
export function Shell({ screen, title, view, developer, health, header, top = true, onNavigate, onDeveloper, children }: Props) {
  const menu = useRef<HTMLDialogElement>(null)
  const ready = health ? (health.ready ? '준비됨' : '시작 중') : '연결 안 됨'
  const gpu = health?.gpu ?? ''
  const views: readonly AnyView[] = developer ? DEVELOPER_VIEWS : NORMAL_VIEWS

  useEffect(() => {
    document.documentElement.dataset.screen = screen
    return () => { delete document.documentElement.dataset.screen }
  }, [screen])

  // The menu sheet closes on Escape by itself; a click on the backdrop closes it too.
  useEffect(() => {
    const dialog = menu.current
    if (!dialog) return
    const onClick = (event: MouseEvent) => {
      if (event.target !== dialog) return
      const box = dialog.getBoundingClientRect()
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close()
    }
    dialog.addEventListener('click', onClick)
    return () => dialog.removeEventListener('click', onClick)
  }, [])

  const openMenu = () => { menu.current?.showModal() }

  const destination = (v: AnyView) => (
    <button
      key={v}
      type="button"
      aria-label={VIEW_LABEL[v]}
      title={VIEW_LABEL[v]}
      aria-current={view === v ? 'page' : undefined}
      onClick={() => { menu.current?.close(); onNavigate(v) }}
    >
      <Icon name={VIEW_ICON[v]} />
      <span>{VIEW_LABEL[v]}</span>
    </button>
  )

  return (
    <>
      <Sprite />
      <ShellStatus.Provider value={{ ready, gpu }}>
      <div className="app">
        <aside className="rail" aria-label="Studio">
          <div className="brand"><Icon name="mark" /><span>studio</span></div>
          <nav className="destinations desktop-nav" id="desktop-nav" data-ui-shell="nav" aria-label="Studio">
            {navEntries(views).map((entry, i) => (entry === 'divider'
              ? <div key={`d${i}`} className="divider" aria-hidden="true" />
              : destination(entry)))}
          </nav>
          <div className="rail-foot">
            <button
              className="dev"
              type="button"
              role="switch"
              aria-checked={developer}
              aria-label="개발자"
              title="개발자"
              onClick={() => onDeveloper(!developer)}
            >
              <span>개발자</span><span className="switch" aria-hidden="true" />
            </button>
            <button
              className="system"
              type="button"
              aria-label="전체 메뉴"
              aria-haspopup="dialog"
              aria-controls="menu"
              title="전체 메뉴"
              onClick={openMenu}
            >
              <span className="hardware"><Icon name="chip" /><span>{ready}</span></span>
              <span className="gpu">{gpu}</span>
            </button>
          </div>
        </aside>
        <main className="workspace" data-ui-shell="main">
          {top && <TopBar title={title}>{header}</TopBar>}
          {children}
        </main>
        <nav className="bottom" data-ui-shell="bottom-nav" id="bottom-nav" aria-label="Studio">
          {developer
            ? (
                <>
                  {DEVELOPER_VIEWS.map((v) => (
                    <button key={v} type="button" aria-current={view === v ? 'page' : undefined} onClick={() => onNavigate(v)}>
                      <Icon name={VIEW_ICON[v]} /><span>{VIEW_LABEL[v]}</span>
                    </button>
                  ))}
                  <button type="button" role="switch" aria-checked onClick={() => onDeveloper(false)}>
                    <Icon name="code" /><span>개발자</span>
                  </button>
                </>
              )
            : (
                <>
                  {PHONE_ROUTES.map((v) => (
                    <button key={v} type="button" aria-current={view === v ? 'page' : undefined} onClick={() => onNavigate(v)}>
                      <Icon name={VIEW_ICON[v]} /><span>{VIEW_LABEL[v]}</span>
                    </button>
                  ))}
                  <button type="button" aria-label="전체 메뉴" aria-haspopup="dialog" aria-controls="menu" onClick={openMenu}>
                    <Icon name="menu" /><span>메뉴</span>
                  </button>
                </>
              )}
        </nav>
      </div>
      <dialog id="menu" aria-labelledby="menu-title" ref={menu}>
        <div className="dialog-title">
          <h2 id="menu-title">메뉴</h2>
          <button className="icon" type="button" aria-label="닫기" onClick={() => menu.current?.close()}><Icon name="close" /></button>
        </div>
        <div className="dialog-body">
          <nav className="destinations" aria-label="Studio">
            {navEntries(views).map((entry, i) => (entry === 'divider'
              ? <div key={`d${i}`} className="divider" aria-hidden="true" />
              : destination(entry)))}
          </nav>
          <button
            className="dev"
            type="button"
            role="switch"
            aria-checked={developer}
            onClick={() => onDeveloper(!developer)}
          >
            <Icon name="code" /><span>개발자</span><span className="switch" aria-hidden="true" />
          </button>
          <div className="system">
            <div className="hardware"><Icon name="chip" /><span>{ready}</span></div>
            <div className="gpu">{gpu}</div>
          </div>
        </div>
      </dialog>
      </ShellStatus.Provider>
    </>
  )
}
