/** The episode document as the backend stores it (studio/comic/models.py). Coordinates are
 * fractions of the page; the page is W × H output pixels. */
export const W = 1702
export const H = 2400
export const MAX_LINE = 40
export const MAX_PAGES = 16
export const MAX_PANELS = 8
export const LINES_PER_PANEL = 3
export const MAX_SFX = 8
export const MIN_SIDE = 0.02 // of the page, a frame's narrowest side

export type Point = [number, number]
export type Box = { x: number; y: number; w: number; h: number }
export type Bubble = { id: string; text: string; box: Box; tail: Point | null }
export type Sfx = { id: string; text: string; x: number; y: number; size: number; rotation: number }
export type Crop = { mode: 'cover' | 'contain'; focal: Point }
/** `polygon` is a rectangle until phase 10, corners clockwise from the top left; `order` is the
 * reading order. `image_id` and `seed` are the server's: a render or an import sets them. */
export type Panel = { id: string; order: number; polygon: Point[]; crop: Crop; prompt: string; image_id: number | null; seed: number | null }
export type Page = { id: string; index: number; side: 'left' | 'right'; panels: Panel[]; bubbles: Bubble[]; sfx: Sfx[] }
export type Doc = { title: string; revision: number; pages: Page[] }

/** JSON with sorted keys: objects the client makes and the server's dumps compare equal. */
function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(',')}]`
  if (v && typeof v === 'object') {
    const entries = Object.entries(v).filter(([, x]) => x !== undefined).sort(([a], [b]) => (a < b ? -1 : 1))
    return `{${entries.map(([k, x]) => `${JSON.stringify(k)}:${canonical(x)}`).join(',')}}`
  }
  return JSON.stringify(v)
}

/** What a client may change, as one comparable string. */
function editable(d: Pick<Doc, 'title' | 'pages'>): string {
  return canonical({
    title: d.title,
    pages: d.pages.map((p) => ({ ...p, panels: p.panels.map(({ image_id: _i, seed: _s, ...rest }) => rest) })),
  })
}

export const dirty = (base: Doc, draft: Doc) => editable(base) !== editable(draft)

/**
 * Move a local draft (edited from `base`) onto a newer `server` document. When the server changed
 * only what it owns (a render or import set a panel's image), the draft keeps its edits on the new
 * revision with the server's images; when something a client edits changed too (another window
 * saved), null: the caller reports the conflict instead of overwriting it.
 */
export function rebase<D extends Doc>(base: Doc, draft: D, server: D): D | null {
  return editable(server) === editable(base) ? withOwned(draft, server) : null
}

/**
 * A save's or an import's response (`server`) landing while the form kept changing: edits made
 * after `sent` went out stay on top of the new revision; with none, the server's document.
 */
export function land<D extends Doc>(sent: Doc, current: D, server: D): D {
  return editable(current) === editable(sent) ? server : rebase(server, current, server)!
}

/** Characters a bubble counts against MAX_LINE: NFC code points, line breaks aside. */
export const lineLength = (text: string) => [...text.normalize('NFC').replace(/\n/g, '')].length

// --- geometry ---------------------------------------------------------------------------------

/** 4 decimals (a quarter of an output pixel): a corner computed as x + w never lands a hair past 1. */
const r4 = (v: number) => Math.round(v * 1e4) / 1e4
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi)

export function bounds(polygon: Point[]): Box {
  const xs = polygon.map((p) => p[0])
  const ys = polygon.map((p) => p[1])
  const x = Math.min(...xs)
  const y = Math.min(...ys)
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y }
}

export function rectangle({ x, y, w, h }: Box): Point[] {
  const [x0, y0, x1, y1] = [r4(x), r4(y), r4(x + w), r4(y + h)]
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
}

/** A box moved and sized back inside the trim rectangle: size first, then position. */
export function clampBox(b: Box, min = MIN_SIDE): Box {
  const w = r4(clamp(b.w, min, 1))
  const h = r4(clamp(b.h, min, 1))
  return { x: r4(clamp(b.x, 0, 1 - w)), y: r4(clamp(b.y, 0, 1 - h)), w, h }
}

export const clampPoint = ([x, y]: Point): Point => [r4(clamp(x, 0, 1)), r4(clamp(y, 0, 1))]

export const inOrder = (panels: Panel[]) => [...panels].sort((a, b) => a.order - b.order)

/** `n` frames as equal rows, read right to left and top to bottom: the frames in reading order.
 * One or two panels get a row each; from three, two cells a row, the last alone when `n` is odd. */
export function grid(n: number): Box[] {
  const [left, top, width, height, gutter] = [0.06, 0.05, 0.88, 0.9, 0.02]
  const perRow = n <= 2 ? 1 : 2
  const rows = Math.ceil(n / perRow)
  const rowH = (height - gutter * (rows - 1)) / rows
  const out: Box[] = []
  for (let r = 0; r < rows; r++) {
    const cells = r === rows - 1 && n % perRow === 1 && perRow === 2 ? 1 : perRow
    const cellW = (width - gutter * (cells - 1)) / cells
    for (let c = 0; c < cells; c++) {
      out.push({ x: r4(left + width - (c + 1) * cellW - c * gutter), y: r4(top + r * (rowH + gutter)), w: r4(cellW), h: r4(rowH) })
    }
  }
  return out
}

const uuid = () => crypto.randomUUID()

export const newBubble = (): Bubble => ({ id: uuid(), text: '', box: { x: 0.58, y: 0.08, w: 0.3, h: 0.14 }, tail: null })
export const newSfx = (): Sfx => ({ id: uuid(), text: '', x: 0.3, y: 0.82, size: 120, rotation: -12 })

/** A new page as the backend makes one (models.blank_page): one frame, an empty line and SFX. */
export function blankPage(index: number): Page {
  return {
    id: uuid(),
    index,
    side: index % 2 === 0 ? 'left' : 'right',
    panels: [{ id: uuid(), order: 0, polygon: rectangle({ x: 0.06, y: 0.05, w: 0.88, h: 0.9 }), crop: { mode: 'cover', focal: [0.5, 0.5] }, prompt: '', image_id: null, seed: null }],
    bubbles: [newBubble()],
    sfx: [newSfx()],
  }
}

/** Reading order after pages were added, moved or deleted: the first page is a left page. */
export const renumber = (pages: Page[]): Page[] =>
  pages.map((p, i) => ({ ...p, index: i, side: i % 2 === 0 ? 'left' : 'right' }))

/** Add a panel: the page becomes the equal-row grid with the new panel read last. */
export function addPanel(page: Page, id = uuid()): Page {
  const panels = [...inOrder(page.panels), { id, order: page.panels.length, polygon: [], crop: { mode: 'cover', focal: [0.5, 0.5] }, prompt: '', image_id: null, seed: null } satisfies Panel]
  const cells = grid(panels.length)
  return { ...page, panels: panels.map((p, i) => ({ ...p, order: i, polygon: rectangle(cells[i]) })) }
}

/** Remove a panel; the others keep their frames and close up their reading order. A page holds
 * LINES_PER_PANEL lines per panel: empty lines past that go with it, last first. Written lines
 * never do (linesToRemoveFirst blocks the delete instead). */
export function removePanel(page: Page, id: string): Page {
  const panels = inOrder(page.panels.filter((p) => p.id !== id)).map((p, i) => ({ ...p, order: i }))
  const over = page.bubbles.length - LINES_PER_PANEL * panels.length
  const drop = new Set<string>()
  for (const b of [...page.bubbles].reverse()) {
    if (drop.size >= over) break
    if (!b.text.trim()) drop.add(b.id)
  }
  return { ...page, panels, bubbles: page.bubbles.filter((b) => !drop.has(b.id)) }
}

/** Written lines to delete before a panel of `page` can go (0: it can). */
export const linesToRemoveFirst = (page: Page) =>
  Math.max(0, page.bubbles.filter((b) => b.text.trim()).length - LINES_PER_PANEL * (page.panels.length - 1))

/** Swap a panel's reading order with its neighbour's (`by` -1: read earlier). */
export function reorderPanel(page: Page, id: string, by: -1 | 1): Page {
  const panels = inOrder(page.panels)
  const i = panels.findIndex((p) => p.id === id)
  const j = i + by
  if (i < 0 || j < 0 || j >= panels.length) return page
  ;[panels[i], panels[j]] = [panels[j], panels[i]]
  return { ...page, panels: panels.map((p, k) => ({ ...p, order: k })) }
}

// --- undo ----------------------------------------------------------------------------------------

export const HISTORY = 50
/** What undo restores: the parts of the document a client edits. */
export type Snapshot = Pick<Doc, 'title' | 'pages'>
export type History = { past: Snapshot[]; future: Snapshot[]; key: string | null; at: number }
export const emptyHistory: History = { past: [], future: [], key: null, at: 0 }

/**
 * Record the state before an edit. Edits with the same `key` within a second are one command
 * (typing into one field); a drag commits once at its end, so it is one command anyway.
 */
export function remember(h: History, before: Snapshot, key: string | null, now: number): History {
  if (key !== null && key === h.key && now - h.at < 1000) return { ...h, at: now }
  return { past: [...h.past, before].slice(-HISTORY), future: [], key, at: now }
}

/** Undo (`from` past) or redo (`from` future): the snapshot to show and the new history. */
export function step(h: History, current: Snapshot, from: 'past' | 'future'): [History, Snapshot] | null {
  const stack = h[from]
  if (!stack.length) return null
  const to = stack[stack.length - 1]
  const other = from === 'past' ? 'future' : 'past'
  return [{ ...h, [from]: stack.slice(0, -1), [other]: [...h[other], current], key: null }, to]
}

/** A snapshot shown again keeps the images the server set since: they are not the client's to undo. */
export function withOwned<D extends Doc>(snapshot: Snapshot, current: D): D {
  const owned = new Map(current.pages.flatMap((p) => p.panels).map((p) => [p.id, p]))
  return {
    ...current,
    title: snapshot.title,
    pages: snapshot.pages.map((page) => ({
      ...page,
      panels: page.panels.map((p) => {
        const s = owned.get(p.id)
        return s ? { ...p, image_id: s.image_id, seed: s.seed } : p
      }),
    })),
  }
}

// --- stage state ---------------------------------------------------------------------------------

/** The server's view of a panel's current run (EpisodeDoc.panels), as far as the editor reads it. */
export type StageView = {
  status: string; run_status: string; input_hash: string; image_hash: string | null; image_stale: boolean; cancelling: boolean
}
export type PanelState = { status: string; imageStale: boolean }

/** What a panel's render depends on in the draft: its prompt and its frame (the size t2i makes).
 *  The backend hashes these with its own settings; this only says whether they changed. */
export const renderInputs = (p: Panel) => JSON.stringify([p.prompt, p.polygon])

/**
 * The hash to read a panel's stage against. The preview's, when it was made from exactly these
 * inputs; none when the panel is as saved (the server's view holds); otherwise '' — changed and
 * not yet hashed (the preview is pending or failed), which no run matches, so an edited panel is
 * never shown current before the backend has hashed what it now is.
 */
export function draftHash(
  panel: Panel, saved: Panel | undefined, preview: { inputs: Record<string, string>; hashes: Record<string, string> } | undefined,
): string | undefined {
  const now = renderInputs(panel)
  if (preview && preview.inputs[panel.id] === now) return preview.hashes[panel.id]
  return saved && renderInputs(saved) === now ? undefined : ''
}

/**
 * A panel's state as the editor shows it. `draftHash` is the draft panel's input hash from the
 * preview (the backend's own hash, never recomputed here; see draftHash): with it an unsaved edit
 * already shows what it makes stale, and undoing the edit shows it current again. Without it,
 * the saved state.
 */
export function panelState(s: StageView, draftHash?: string): PanelState {
  if (draftHash === undefined) return { status: s.cancelling ? 'cancelling' : s.status, imageStale: s.image_stale }
  const settled = s.run_status === 'review' || s.run_status === 'accepted'
  return {
    status: s.cancelling ? 'cancelling' : settled ? (draftHash === s.input_hash ? s.run_status : 'stale') : s.status,
    imageStale: s.image_hash !== null && s.image_hash !== draftHash,
  }
}

// --- conflicts -----------------------------------------------------------------------------------

export type Difference = { label: string; mine: string; theirs: string }

function entries(d: Snapshot): Map<string, [string, string]> {
  const out = new Map<string, [string, string]>([['title', ['Title', d.title]]])
  const show = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))
  d.pages.forEach((page, i) => {
    const at = `Page ${i + 1}`
    out.set(`page:${page.id}`, [`${at} · position`, `page ${i + 1}`])
    for (const p of page.panels) {
      for (const f of ['order', 'polygon', 'crop', 'prompt'] as const) {
        out.set(`panel:${p.id}:${f}`, [`${at} · panel ${p.order + 1} · ${f === 'polygon' ? 'frame' : f}`, show(p[f])])
      }
    }
    page.bubbles.forEach((b, n) => {
      for (const f of ['text', 'box', 'tail'] as const) out.set(`bubble:${b.id}:${f}`, [`${at} · line ${n + 1} · ${f}`, show(b[f])])
    })
    page.sfx.forEach((s, n) => {
      for (const f of ['text', 'x', 'y', 'size', 'rotation'] as const) out.set(`sfx:${s.id}:${f}`, [`${at} · sound ${n + 1} · ${f}`, show(s[f])])
    })
  })
  return out
}

/** What differs between a local draft and the server's document, field by field. */
export function differences(mine: Snapshot, theirs: Snapshot): Difference[] {
  const a = entries(mine)
  const b = entries(theirs)
  const out: Difference[] = []
  for (const key of new Set([...a.keys(), ...b.keys()])) {
    const [x, y] = [a.get(key), b.get(key)]
    if (x?.[1] !== y?.[1]) out.push({ label: (x ?? y)![0], mine: x ? x[1] : '(not there)', theirs: y ? y[1] : '(not there)' })
  }
  return out
}
