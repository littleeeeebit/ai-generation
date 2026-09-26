/** The episode document as the backend stores it (studio/comic/models.py). Coordinates are
 * fractions of the page; the page is W × H output pixels. */
export const W = 1702
export const H = 2400
export const MAX_LINE = 40
export const MAX_PAGES = 16

export type Box = { x: number; y: number; w: number; h: number }
export type Bubble = { id: string; text: string; box: Box }
export type Sfx = { id: string; text: string; x: number; y: number; size: number; rotation: number }
/** `image_id` and `seed` are the server's: a render or an import sets them, never a save. */
export type Panel = { id: string; box: Box; prompt: string; image_id: number | null; seed: number | null }
export type Page = { id: string; index: number; side: 'left' | 'right'; panels: Panel[]; bubbles: Bubble[]; sfx: Sfx[] }
export type Doc = { title: string; revision: number; pages: Page[] }

/** What a client may change, as one comparable string. */
function editable(d: Pick<Doc, 'title' | 'pages'>): string {
  return JSON.stringify({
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
  if (editable(server) !== editable(base)) return null
  const owned = new Map(server.pages.flatMap((p) => p.panels).map((p) => [p.id, p]))
  return {
    ...server,
    title: draft.title,
    pages: draft.pages.map((page) => ({
      ...page,
      panels: page.panels.map((p) => {
        const s = owned.get(p.id)
        return s ? { ...p, image_id: s.image_id, seed: s.seed } : p
      }),
    })),
  }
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
