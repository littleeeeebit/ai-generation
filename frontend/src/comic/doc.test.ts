// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  addPanel, blankPage, bounds, clampBox, differences, dirty, draftHash, emptyHistory, grid, HISTORY, inOrder, land, lineLength, renderInputs,
  linesToRemoveFirst, newBubble, panelState, rebase, rectangle, remember, removePanel, renumber, reorderPanel, step,
  withOwned, type Doc,
  type StageView,
} from './doc.ts'

const doc = (text: string, image: number | null, revision = 1, prompt = 'cafe'): Doc => ({
  title: 'Scratch',
  revision,
  pages: [{
    id: 'p1', index: 0, side: 'left',
    panels: [{ id: 'a', order: 0, polygon: rectangle({ x: 0, y: 0, w: 1, h: 1 }), crop: { mode: 'cover', focal: [0.5, 0.5] }, prompt, image_id: image, seed: image && 7 }],
    bubbles: [{ id: 'b', text, box: { x: 0, y: 0, w: 0.3, h: 0.1 }, tail: null }],
    sfx: [],
  }],
})

test('a finished render joins an edited draft on the new revision', () => {
  const base = doc('hi', null)
  const draft = doc('안녕', null)
  const server = doc('hi', 12, 2)
  const next = rebase(base, draft, server)!
  assert.equal(next.revision, 2)
  assert.equal(next.pages[0].bubbles[0].text, '안녕')
  assert.equal(next.pages[0].panels[0].image_id, 12)
  assert.equal(dirty(server, next), true)
})

test('a clean draft simply becomes the server document', () => {
  const base = doc('hi', null)
  const server = doc('hi', 12, 2)
  assert.deepEqual(rebase(base, base, server), server)
})

test('text another window saved is a conflict, not an overwrite', () => {
  assert.equal(rebase(doc('hi', null), doc('mine', null), doc('theirs', null, 2)), null)
  assert.equal(rebase(doc('hi', null), doc('hi', null), doc('hi', null, 2, 'rain')), null)
})

test('a save landing keeps what was typed while it was pending', () => {
  const sent = doc('hi', null)
  const typed = doc('hi there', null)
  const server = doc('hi', null, 2)
  const next = land(sent, typed, server)
  assert.equal(next.revision, 2)
  assert.equal(next.pages[0].bubbles[0].text, 'hi there')
  assert.equal(dirty(server, next), true)
  assert.deepEqual(land(sent, sent, server), server)
})

test('an image alone does not make a draft dirty', () => {
  assert.equal(dirty(doc('hi', null), doc('hi', 5)), false)
})

test('key order never makes a draft dirty', () => {
  const server = doc('hi', null)
  const reordered = structuredClone(server)
  const b = reordered.pages[0].bubbles[0]
  reordered.pages[0].bubbles[0] = { tail: b.tail, box: b.box, text: b.text, id: b.id }
  assert.equal(dirty(server, reordered), false)
})

test('the grid reads right to left, top to bottom, and stays on the page', () => {
  const cells = grid(3)
  assert.equal(cells.length, 3)
  assert.ok(cells[0].x > cells[1].x) // first row: the right cell is read first
  assert.equal(cells[0].y, cells[1].y)
  assert.ok(cells[2].y > cells[0].y && cells[2].w > cells[0].w) // the odd one alone below
  for (let n = 1; n <= 8; n++) {
    for (const c of grid(n)) for (const [x, y] of rectangle(c)) assert.ok(x >= 0 && x <= 1 && y >= 0 && y <= 1)
  }
})

test('boxes are clamped into the page with their corners at most 1', () => {
  const b = clampBox({ x: 0.95, y: -0.2, w: 0.3, h: 0.001 })
  assert.deepEqual(b, { x: 0.7, y: 0, w: 0.3, h: 0.02 })
  for (const [x] of rectangle(clampBox({ x: 0.9, y: 0, w: 0.1 + 0.2, h: 0.5 }))) assert.ok(x <= 1)
})

test('panels are added as a grid, removed and reordered without touching the others', () => {
  let page = addPanel(blankPage(0))
  assert.deepEqual(inOrder(page.panels).map((p) => p.order), [0, 1])
  page = addPanel(page)
  const [first, second, third] = inOrder(page.panels)
  page = reorderPanel(page, third.id, -1)
  assert.deepEqual(inOrder(page.panels).map((p) => p.id), [first.id, third.id, second.id])
  const kept = bounds(third.polygon)
  page = removePanel(page, first.id)
  assert.deepEqual(inOrder(page.panels).map((p) => [p.id, p.order]), [[third.id, 0], [second.id, 1]])
  assert.deepEqual(bounds(inOrder(page.panels)[0].polygon), kept)
})

test('deleting a panel takes empty lines past the limit with it, never written ones', () => {
  // Two panels, four lines (review round 1): one panel may hold three.
  const two = addPanel(blankPage(0))
  const line = (text: string) => ({ ...newBubble(), text })
  let page = { ...two, bubbles: [line('a'), line(''), line('b'), line('')] }
  const [first] = inOrder(page.panels)
  assert.equal(linesToRemoveFirst(page), 0)
  const left = removePanel(page, first.id)
  assert.deepEqual(left.bubbles.map((b) => b.text), ['a', '', 'b']) // the last empty line went
  page = { ...two, bubbles: [line('a'), line('b'), line('c'), line('d')] }
  assert.equal(linesToRemoveFirst(page), 1) // four written lines: one must go first
})

test('renumbering after a move keeps ids and alternates sides from a left page', () => {
  const pages = [blankPage(0), blankPage(1), blankPage(2)]
  const moved = renumber([pages[2], pages[0]])
  assert.deepEqual(moved.map((p) => [p.id, p.index, p.side]), [[pages[2].id, 0, 'left'], [pages[0].id, 1, 'right']])
})

test('typing coalesces into one command, a new field starts another, and history is bounded', () => {
  const a = { title: 'a', pages: [] }
  let h = remember(emptyHistory, a, 'field-1', 0)
  h = remember(h, { title: 'ab', pages: [] }, 'field-1', 500)
  assert.equal(h.past.length, 1)
  h = remember(h, { title: 'abc', pages: [] }, 'field-2', 600)
  assert.equal(h.past.length, 2)
  const [back, shown] = step(h, { title: 'abcd', pages: [] }, 'past')!
  assert.equal(shown.title, 'abc')
  assert.equal(step(back, shown, 'future')![1].title, 'abcd')
  for (let i = 0; i < 70; i++) h = remember(h, a, null, i)
  assert.equal(h.past.length, HISTORY)
})

test('undo keeps the image a render set meanwhile', () => {
  const before = doc('hi', null)
  const current = doc('hi there', 12, 2)
  const shown = withOwned(before, current)
  assert.equal(shown.pages[0].bubbles[0].text, 'hi')
  assert.equal(shown.pages[0].panels[0].image_id, 12)
  assert.equal(shown.revision, 2)
})

test('a conflict lists what differs, field by field', () => {
  const diff = differences(doc('mine', null), doc('theirs', null, 2, 'rain'))
  assert.deepEqual(diff.map((d) => d.label), ['Page 1 · panel 1 · prompt', 'Page 1 · line 1 · text'])
  assert.deepEqual([diff[1].mine, diff[1].theirs], ['mine', 'theirs'])
})

test('a panel state follows the draft hash, not only the saved one', () => {
  const accepted: StageView = { status: 'accepted', run_status: 'accepted', input_hash: 'a', image_hash: 'a', image_stale: false, cancelling: false }
  assert.deepEqual(panelState(accepted), { status: 'accepted', imageStale: false }) // no preview yet: as saved
  assert.deepEqual(panelState(accepted, 'b'), { status: 'stale', imageStale: true }) // an unsaved prompt edit
  const savedStale = { ...accepted, status: 'stale', image_stale: true }
  assert.deepEqual(panelState(savedStale, 'a'), { status: 'accepted', imageStale: false }) // the edit undone, unsaved
})

test('a preview hash counts only for the inputs it was made from', () => {
  const saved = blankPage(0).panels[0]
  const accepted: StageView = { status: 'accepted', run_status: 'accepted', input_hash: 'h1', image_hash: 'h1', image_stale: false, cancelling: false }
  const preview = { inputs: { [saved.id]: renderInputs(saved) }, hashes: { [saved.id]: 'h1' } }
  assert.equal(draftHash(saved, saved, preview), 'h1')
  assert.equal(draftHash(saved, saved, undefined), undefined) // as saved, no preview yet: the server's view
  // The prompt changed after that preview (review round 2): its hash no longer counts, and the
  // panel is never shown current before the backend hashes the new inputs.
  const edited = { ...saved, prompt: 'rain' }
  const h = draftHash(edited, saved, preview)
  assert.notEqual(h, 'h1')
  assert.deepEqual(panelState(accepted, h), { status: 'stale', imageStale: true })
  assert.equal(draftHash(edited, saved, undefined), h) // a failed preview keeps it unconfirmed
})

test('a failed or cancelling rerun keeps saying the old image is stale', () => {
  const failed: StageView = { status: 'failed', run_status: 'failed', input_hash: 'b', image_hash: 'a', image_stale: true, cancelling: false }
  assert.deepEqual(panelState(failed, 'b'), { status: 'failed', imageStale: true })
  assert.deepEqual(panelState(failed, 'a'), { status: 'failed', imageStale: false }) // the frame put back
  const cancelling = { ...failed, status: 'running', run_status: 'running', cancelling: true }
  assert.equal(panelState(cancelling).status, 'cancelling')
  assert.equal(panelState(cancelling, 'b').status, 'cancelling')
  const imported = { ...failed, image_hash: null, image_stale: false }
  assert.equal(panelState(imported, 'z').imageStale, false) // an import is never stale
})

test('line length counts composed syllables and skips line breaks', () => {
  assert.equal(lineLength('커피 한 잔\n주세요!'), 10) // spaces count
  assert.equal(lineLength('가'), 1) // conjoining jamo compose to 가
})
