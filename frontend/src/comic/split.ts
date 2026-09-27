// The page split's pure helpers (phase 6), apart from ScriptEditor so node --test can load them.
import type { components } from '../api/schema'

type Beat = components['schemas']['Beat']
export type Split = components['schemas']['PageSplit']
export type SplitPage = components['schemas']['SplitPage']

// Reading runs right to left and page 1 is a left page; a left page before the last ends before a turn.
export const sideOf = (i: number) => (i % 2 === 0 ? 'left' : 'right')
export const turns = (i: number, n: number) => i % 2 === 0 && i < n - 1

/** Each page's continued beat, derived: its first beat when that is the page before's last. */
export const carried = (pages: SplitPage[]) => pages.map((p, i) => {
  const prev = pages[i - 1]?.beat_ids.at(-1)
  return { ...p, continued_beat_ids: prev !== undefined && p.beat_ids[0] === prev ? [prev] : [] }
})

/** A split to start from by hand: `n` pages taking the beats in order, as evenly as they go, page
 *  i keeping the id of the episode's page i. With more pages than beats each page takes one beat,
 *  and a beat on consecutive pages carries over, so no page is left empty. */
export function handSplit(beats: Beat[], n: number, pageIds: string[]): Split {
  const ids = beats.map((b) => b.id!)
  const at = (i: number) => Math.floor((i * ids.length) / n)
  const pages = Array.from({ length: n }, (_, i): SplitPage => ({
    ...(pageIds[i] ? { id: pageIds[i] } : {}), index: i, side: sideOf(i),
    beat_ids: n > ids.length ? [ids[at(i)]] : ids.slice(at(i), at(i + 1)), continued_beat_ids: [],
    summary: '', target_panel_count: 4, emphasis_hint: '', turn_hook: null,
  }))
  return { version: 1, pages: carried(pages) }
}
