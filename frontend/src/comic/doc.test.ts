// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  addLine, addPanel, blankPage, craftLine, DEFAULT_POSE,bounds, clampBox, differences, dirty, draftHash, editLine, emptyHistory, grid, GUTTER, HISTORY, inOrder, land, lineLength,
  linesToRemoveFirst, moveLine, owners, panelState, rebase, rectangle, remember, removeLine, removePanel, removeScene, renderInputs, renumber, reorderPanel,
  step, TIER_GUTTER, withOwned, applyLayout, panelsBeyond, withFrame, setBleed, movePolygon, fitPolygon, insertVertex, type Doc, type Panel, type Point,
  type StageView, estimateText, seconds, KO, unlink, upscaleTargets, outdatedPlacement, artRect, onArt, ofArt, speakers, cast, W, H, staged, prune, previewBalloon, type Bubble,
} from './doc.ts'

const settings = { max_chars: 40, bubbles_per_panel: 3, colour_mode: 'colour' as const, expand: null, candidates: 2, detail_faces: true, detail_strength: 0.4 }
test('hybrid previews retire for edits anywhere on their page but keep dialogue and retired controls out of art inputs', () => {
  const base = doc('hello', 1)
  const settings = { ...base.settings, renderer: 'hybrid' as const }
  const saved = addPanel(base.pages[0], 'second')
  const panel = saved.panels[0]
  const inputs = { [panel.id]: renderInputs(panel, [], settings, [], saved) }
  const preview = { inputs, hashes: { [panel.id]: 'current-page' } }
  const edited = structuredClone(saved)
  edited.panels[1].prompt = 'another scene'
  assert.equal(draftHash(panel, panel, preview, [], [], settings, settings, [], [], edited, saved), '')
  assert.equal(draftHash(panel, panel, undefined, [], [], settings, settings, [], [], edited, saved), '')
  for (const patch of [{ outfits: { 'lead:1': 'blue sweater' } }, { prose: 'A different outfit.' }]) {
    const wardrobe = structuredClone(saved)
    Object.assign(wardrobe.panels[1], patch)
    assert.equal(draftHash(panel, panel, preview, [], [], settings, settings, [], [], wardrobe, saved), '')
  }
  const text = structuredClone(saved)
  text.panels[0].lines[0].text = 'edited dialogue'
  text.panels[1].pose = { ...DEFAULT_POSE, mode: 'off' }
  assert.equal(draftHash(panel, panel, preview, [], [], settings, settings, [], [], text, saved), 'current-page')
})

test('episode style edits invalidate the preview inputs and appear in conflicts', () => {
  const base = doc('hello', 1)
  const panel = base.pages[0].panels[0]
  for (const style of [{ style_tags: 'watercolor' }, { style_loras: [{ name: 'style.safetensors', strength_model: 0.6 }] }]) {
    const changed = { ...base, settings: { ...base.settings, ...style } }
    assert.notEqual(renderInputs(panel, [], base.settings), renderInputs(panel, [], changed.settings))
    assert.equal(draftHash(panel, panel, null, [], [], changed.settings, base.settings), '')
    assert.equal(differences(changed, base).length, 1)
  }
})

test('perimeter markings survive save conflicts without changing generation inputs', () => {
  const base = doc('hello', 1)
  const changed = structuredClone(base)
  const panel = changed.pages[0].panels[0]
  panel.edge_intent = 'scene'; panel.edge_source = 42
  assert.deepEqual(differences(changed, base).map(d => d.label).sort(),
    ['Page 1 · panel 1 · edge_intent', 'Page 1 · panel 1 · edge_source'].sort())
  assert.equal(renderInputs(panel, [], changed.settings), renderInputs(base.pages[0].panels[0], [], base.settings))
})

test('a cast baseline edit is named in conflicts but leaves panel render inputs alone', () => {
  const base = doc('hello', 1)
  const panel = base.pages[0].panels[0]
  const changed = { ...base, settings: { ...base.settings, male_baseline: 'faceless male' } }
  assert.equal(renderInputs(panel, [], base.settings), renderInputs(panel, [], changed.settings))
  assert.deepEqual(differences(changed, base, KO).map((d) => d.label), ['남 기본 프롬프트'])
})
const doc = (text: string, image: number | null, revision = 1, prompt = 'cafe'): Doc => ({
  title: 'Scratch',
  revision,
  settings,
  scenes: [],
  pages: [{
    id: 'p1', index: 0, side: 'left',
    panels: [{
      id: 'a', order: 0, polygon: rectangle({ x: 0, y: 0, w: 1, h: 1 }), crop: { mode: 'cover', focal: [0.5, 0.5] }, prompt,
      lines: [{ id: 'l', emotion: 'normal', text }], leads: [], scene_id: null, shot: null, angle: null, extras: [], colour_mode: null,
      continues_from: null, continuation_strength: 0.45, continuation_focus: null, image_id: image, seed: image && 7,
      border: { enabled: true, width: 6 }, bleed_edges: [], render_size: null,
    }],
    bubbles: [{ id: 'b', line_id: 'l', mode: 'vector', box: { x: 0, y: 0, w: 0.3, h: 0.1 }, tail: null, rotation: 0, style_overrides: { font_id: null } }],
    sfx: [],
  }],
})
const text = (d: Doc) => d.pages[0].panels[0].lines[0].text
const generatedArtwork = (): NonNullable<Bubble['generated']> => ({
  source_id: 1, mask_id: 2, art_id: 3, roi: [0,0,100,100], crop: {rect:[0,0,125,125],scale:[1,1],crop_id:4,inpaint_id:5},
  interior_polygon: [[.01,.01],[.1,.01],[.1,.1],[.01,.1]], interior: [17,24,153,216], confidence: .8, seed: 7,
  detection: 'accepted', reason: null, hash: 'h', prompt: 'empty balloon', seconds: 1, peak_mib: null,
})

test('generated artwork lands as server data while local text and bubble mode stay editable', () => {
  const base = doc('안녕', 1)
  const draft = structuredClone(base)
  draft.pages[0].panels[0].lines[0].text = '안녕하세요'
  draft.pages[0].bubbles[0].mode = 'generated'
  const server = structuredClone(base)
  server.pages[0].bubbles[0].generated = generatedArtwork()
  const joined = rebase(base, draft, server)!
  assert.equal(text(joined), '안녕하세요')
  assert.equal(joined.pages[0].bubbles[0].mode, 'generated')
  assert.equal(joined.pages[0].bubbles[0].generated?.art_id, 3)
  assert.equal(dirty(base, server), false)
})

test('repair controls use current preview artwork while stale, missing and failed previews cannot expose the cache', () => {
  const bubble = { ...doc('x', 1).pages[0].bubbles[0], mode: 'generated' as const, generated: generatedArtwork() }
  const accepted = { key: 'original', balloon_art: { b: bubble.generated } }
  assert.equal(previewBalloon(bubble, 'original', accepted).generated?.art_id, 3)
  assert.equal(previewBalloon(bubble, 'edited', accepted).generated, null, 'pending draft or late result')
  assert.equal(previewBalloon(bubble, 'edited', null).generated, null, 'failed or absent preview')
  const invalidated = { key: 'edited', balloon_art: { b: null } }
  assert.equal(previewBalloon(bubble, 'edited', invalidated).generated, null)
  assert.equal(previewBalloon(bubble, 'edited', { key: 'edited', balloon_art: {} }).generated, null)
  assert.equal(previewBalloon(bubble, 'edited', { key: 'edited' }).generated, null, 'an older Vector-only preview has no artwork metadata')
  const fallback = { ...bubble.generated, detection: 'fallback_vector' as const, reason: 'minimum size' }
  assert.deepEqual(previewBalloon(bubble, 'text', { key: 'text', balloon_art: { b: fallback } }).generated, fallback)
  assert.equal(previewBalloon(bubble, 'original', accepted).generated, bubble.generated, 'undo reuses valid art')
  assert.equal(bubble.generated.detection, 'accepted', 'the cache itself stays untouched')
})

test('a library layout takes the panels in reading order and carries their balloons along', () => {
  const page = addPanel(blankPage(0)) // two panels; the first owns a line and its balloon
  const [first, second] = inOrder(page.panels)
  const frames = [
    { order: 1, polygon: rectangle({ x: 0.06, y: 0.5, w: 0.88, h: 0.45 }) },
    { order: 0, polygon: rectangle({ x: 0.5, y: 0.05, w: 0.44, h: 0.4 }) },
    { order: 2, polygon: rectangle({ x: 0.06, y: 0.05, w: 0.4, h: 0.4 }) },
  ]
  const next = applyLayout(page, { id: 'mz-000000000001', panels: frames })
  assert.equal(next.layout_id, 'mz-000000000001')
  const ordered = inOrder(next.panels)
  assert.deepEqual(ordered.map((p) => p.id).slice(0, 2), [first.id, second.id]) // story order kept
  assert.deepEqual(ordered[0].polygon, frames[1].polygon) // order 0 takes the frame read first
  assert.equal(ordered.length, 3)
  const was = bounds(first.polygon)
  const now = bounds(ordered[0].polygon)
  const [before, after] = [page.bubbles[0].box, next.bubbles[0].box]
  assert.equal(after.w, before.w)
  const rel = (b: typeof before, f: typeof was) => (b.y + b.h / 2 - f.y) / f.h
  assert.ok(Math.abs(rel(after, now) - rel(before, was)) < 0.02, 'the balloon keeps its place in its panel')
  assert.ok(after.x >= now.x && after.x + after.w <= now.x + now.w + 1e-9, 'and stays inside the frame it fits in')
})

test('a layout with fewer frames drops trailing empty panels, and counts panels holding work it would drop', () => {
  let page = addPanel(addPanel(blankPage(0)))
  const last = inOrder(page.panels)[2]
  const one = { id: 'mz-000000000002', panels: [{ order: 0, polygon: rectangle({ x: 0.1, y: 0.1, w: 0.8, h: 0.8 }) }] }
  assert.equal(panelsBeyond(page, 1), 0)
  assert.equal(applyLayout(page, one).panels.length, 1)
  ;[page] = addLine(page, last.id)
  page = editLine(page, inOrder(page.panels)[2].lines[0].id, { text: '안녕' })
  assert.equal(panelsBeyond(page, 1), 1)
  assert.equal(panelsBeyond(page, 3), 0)
  const work: Partial<Panel>[] = [{ prompt: 'rain' }, { image_id: 4 }, { scene_id: 's' }, { leads: [3] }, { extras: ['e'] }, { shot: 'close-up' },
    { angle: 'low' }, { colour_mode: 'monochrome' }, { crop: { mode: 'contain', focal: [0.5, 0.5] } }, { crop: { mode: 'cover', focal: [0.2, 0.5] } },
    { edge_intent: 'raster', edge_source: 42 }, { edge_intent: 'scene', edge_source: 42 }]
  for (const w of work) {
    const two = addPanel(blankPage(0))
    const held = { ...two, panels: two.panels.map((p) => (p.order === 1 ? { ...p, ...w } : p)) }
    assert.equal(panelsBeyond(held, 1), 1, `a panel with ${JSON.stringify(w)} is not dropped`)
  }
  const two = addPanel(blankPage(0))
  const [lined, id] = addLine(two, inOrder(two.panels)[1].id) // unwritten, with a balloon
  assert.equal(panelsBeyond(lined, 1), 1, 'an unwritten line and its balloon are not dropped')
  const lineId = lined.bubbles.find((b) => b.id === id)!.line_id
  assert.equal(panelsBeyond(editLine(lined, lineId, { emotion: 'shout' }), 1), 1)
  const loaded = JSON.parse(JSON.stringify({ ...two, panels: two.panels.map((p) => ({ seed: p.seed, ...p,
    edge_intent: 'unclassified', edge_source: null, crop: { focal: p.crop.focal, mode: p.crop.mode } })) }))
  assert.equal(panelsBeyond(loaded, 1), 0, 'a blank panel from the server, keys in its order, still goes')
})

test('a finished render joins an edited draft on the new revision', () => {
  const base = doc('hi', null)
  const draft = doc('안녕', null)
  const server = doc('hi', 12, 2)
  const next = rebase(base, draft, server)!
  assert.equal(next.revision, 2)
  assert.equal(text(next), '안녕')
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
  assert.equal(rebase(doc('hi', null), doc('mine', null), doc('hi', null, 2, 'rain')), null)
})

test('a draft with no edits takes pages the server rewrote (an accepted page split)', () => {
  const server = doc('hi', null, 2, 'rain')
  assert.deepEqual(rebase(doc('hi', null), doc('hi', null), server), server)
})

test('a save landing keeps what was typed while it was pending', () => {
  const sent = doc('hi', null)
  const typed = doc('hi there', null)
  const server = doc('hi', null, 2)
  const next = land(sent, typed, server)
  assert.equal(next.revision, 2)
  assert.equal(text(next), 'hi there')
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
  reordered.pages[0].bubbles[0] = { style_overrides: b.style_overrides, tail: b.tail, rotation: b.rotation, mode: b.mode, box: b.box, line_id: b.line_id, id: b.id }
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
  // The page's gutters: TIER_GUTTER between rows, GUTTER between the cells of a row (2:1 in pixels).
  const four = grid(4)
  assert.ok(Math.abs(four[2].y - (four[0].y + four[0].h) - TIER_GUTTER) < 2e-4)
  assert.ok(Math.abs(four[0].x - (four[1].x + four[1].w) - GUTTER) < 2e-4)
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

test('a panel owns its lines: added, moved, deleted with their balloons', () => {
  let page = addPanel(blankPage(0))
  const [first, second] = inOrder(page.panels)
  let bubble: string
  ;[page, bubble] = addLine(page, second.id)
  const line = page.bubbles.find((b) => b.id === bubble)!.line_id
  assert.equal(owners(page).get(line)!.panel.id, second.id)
  const f = bounds(second.polygon)
  const box = page.bubbles.find((b) => b.id === bubble)!.box
  assert.ok(box.x >= f.x && box.x + box.w <= f.x + f.w && box.y >= f.y) // placed in its panel
  let crowded = page
  for (let i = 0; i < 4; i++) crowded = addLine(crowded, second.id)[0]
  assert.ok(crowded.bubbles.every((b) => owners(crowded).get(b.line_id)!.panel.id !== second.id || b.box.y + b.box.h <= f.y + f.h))
  // A panel narrower than the inset allows (review round 2): still inside it.
  const narrow = { ...page, panels: page.panels.map((p) => (p.id === second.id ? { ...p, polygon: rectangle({ x: 0.3, y: 0.1, w: 0.1, h: 0.3 }) } : p)) }
  const [slim, id] = addLine(narrow, second.id)
  const sb = slim.bubbles.find((b) => b.id === id)!.box
  assert.ok(sb.x >= 0.3 && sb.x + sb.w <= 0.4 + 1e-9, JSON.stringify(sb))
  page = moveLine(editLine(page, line, { text: '안녕', emotion: 'shout' }), line, first.id)
  assert.equal(owners(page).get(line)!.panel.id, first.id)
  assert.deepEqual(owners(page).get(line)!.line, { id: line, emotion: 'shout', text: '안녕' })
  assert.equal(linesToRemoveFirst(inOrder(page.panels)[0]), 1) // a written line blocks deleting its panel
  assert.equal(linesToRemoveFirst(inOrder(page.panels)[1]), 0)
  const firstLine = inOrder(page.panels)[0].lines[0].id // blank_page's empty line
  const gone = removePanel(page, first.id)
  assert.ok(!gone.bubbles.some((b) => b.line_id === firstLine || b.line_id === line)) // its balloons went with it
  page = removeLine(page, line)
  assert.ok(!owners(page).has(line) && !page.bubbles.some((b) => b.line_id === line))
})

test('a continuation to a deleted panel or page goes with it; the others stay', () => {
  const one = addPanel(blankPage(0))
  const [a, b] = inOrder(one.panels)
  const two = blankPage(1)
  const linked = [
    { ...one, panels: one.panels.map((p) => (p.id === b.id ? { ...p, continues_from: a.id } : p)) },
    { ...two, panels: two.panels.map((p) => ({ ...p, continues_from: b.id })) },
  ]
  assert.equal(unlink(linked), linked) // nothing dangles: the same pages
  const [first, second] = unlink([{ ...linked[0], panels: linked[0].panels.filter((p) => p.id !== a.id) }, linked[1]])
  assert.equal(first.panels[0].continues_from, null)
  assert.equal(second.panels[0].continues_from, b.id)
  assert.equal(unlink([linked[1]])[0].panels[0].continues_from, null) // its page deleted
  // The link, its strength and its crop's focus are render inputs.
  assert.notEqual(renderInputs(linked[0].panels[1]), renderInputs(b))
  assert.notEqual(renderInputs({ ...b, continuation_strength: 0.6 }), renderInputs(b))
  assert.notEqual(renderInputs({ ...b, continuation_focus: [0.5, 0.2] }), renderInputs(b))
  // So are the pose and the picked maps; a panel made here has the server's defaults.
  assert.equal(renderInputs({ ...b, pose: { ...DEFAULT_POSE }, controls: [] }), renderInputs(b))
  assert.notEqual(renderInputs({ ...b, pose: { ...DEFAULT_POSE, mode: 'off' } }), renderInputs(b))
  assert.notEqual(renderInputs({ ...b, controls: [{ type: 'depth', map: 3, strength: 1, start: 0, end: 1 }] }), renderInputs(b))
})

test('renumbering after a move keeps ids and alternates sides from a left page', () => {
  const pages = [blankPage(0), blankPage(1), blankPage(2)]
  const moved = renumber([pages[2], pages[0]])
  assert.deepEqual(moved.map((p) => [p.id, p.index, p.side]), [[pages[2].id, 0, 'left'], [pages[0].id, 1, 'right']])
})

test('typing coalesces into one command, a new field starts another, and history is bounded', () => {
  const a = { title: 'a', settings, pages: [] }
  let h = remember(emptyHistory, a, 'field-1', 0)
  h = remember(h, { ...a, title: 'ab' }, 'field-1', 500)
  assert.equal(h.past.length, 1)
  h = remember(h, { ...a, title: 'abc' }, 'field-2', 600)
  assert.equal(h.past.length, 2)
  const [back, shown] = step(h, { ...a, title: 'abcd' }, 'past')!
  assert.equal(shown.title, 'abc')
  assert.equal(step(back, shown, 'future')![1].title, 'abcd')
  for (let i = 0; i < 70; i++) h = remember(h, a, null, i)
  assert.equal(h.past.length, HISTORY)
})

test('undo keeps the image a render set meanwhile', () => {
  const before = doc('hi', null)
  const current = doc('hi there', 12, 2)
  const shown = withOwned(before, current)
  assert.equal(text(shown), 'hi')
  assert.equal(shown.pages[0].panels[0].image_id, 12)
  assert.equal(shown.revision, 2)
})

test('undo across a mirror keeps the fractions on the art as it is now shown', () => {
  // Panel b continues from a: its focus is a fraction of a's art.
  const with_ = (d: Doc, patch: Partial<Panel>): Doc => {
    const a = { ...d.pages[0].panels[0], ...patch }
    return { ...d, pages: [{ ...d.pages[0], panels: [a, { ...d.pages[0].panels[0], id: 'b', order: 1, lines: [], continues_from: 'a', continuation_focus: [0.25, 0.5] }] }] }
  }
  const art: Partial<Panel> = {
    anchors: [{ speaker_ref: 'lead:1', point: [0.3, 0.2], source: 'manual', confirmed: true }],
    protected: [{ id: 'r', x: 0.1, y: 0.1, w: 0.2, h: 0.2 }], crop: { mode: 'cover', focal: [0.4, 0.5] },
  }
  const before = with_(doc('hi', 12), art)
  const current = with_(doc('hi there', 12, 2), { mirror: true, anchors: [{ ...art.anchors![0], point: [0.7, 0.2] }] })
  const p = withOwned(before, current).pages[0].panels[0]
  assert.equal(p.mirror, true)
  assert.deepEqual(p.anchors![0].point, [0.7, 0.2])
  assert.equal(p.protected![0].x, 0.7)
  assert.deepEqual(p.crop.focal, [0.6, 0.5])
  assert.deepEqual(withOwned(before, current).pages[0].panels[1].continuation_focus, [0.75, 0.5])
  assert.deepEqual(withOwned(before, with_(current, { mirror: false })).pages[0].panels[0].anchors![0].point, [0.3, 0.2])
})

test('a conflict lists what differs, field by field', () => {
  const theirs = doc('theirs', null, 2, 'rain')
  theirs.settings = { ...settings, max_chars: 50 }
  const diff = differences(doc('mine', null), theirs)
  assert.deepEqual(diff.map((d) => d.label), ['Characters per line', 'Page 1 · panel 1 · prompt', 'Page 1 · panel 1 · line 1 · text'])
  assert.deepEqual([diff[2].mine, diff[2].theirs], ['mine', 'theirs'])
  assert.equal(dirty(doc('x', null), { ...doc('x', null), settings: { ...settings, bubbles_per_panel: 4 } }), true)
})

test('a panel state follows the draft hash, not only the saved one', () => {
  const accepted: StageView = { status: 'accepted', run_status: 'accepted', input_hash: 'a', image_hash: 'a', image_stale: false, cancelling: false }
  assert.deepEqual(panelState(accepted), { status: 'accepted', imageStale: false }) // no preview yet: as saved
  assert.deepEqual(panelState(accepted, 'b'), { status: 'stale', imageStale: true }) // an unsaved prompt edit
  const savedStale = { ...accepted, status: 'stale', image_stale: true }
  assert.deepEqual(panelState(savedStale, 'a'), { status: 'accepted', imageStale: false }) // the edit undone, unsaved
  // Its source is to be detailed again: stale though the draft hashes as the run did.
  assert.equal(panelState({ ...accepted, status: 'stale', source_stale: true }, 'a').status, 'stale')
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

test('a colour mode or expansion change makes the preview hash stop counting', () => {
  const saved = blankPage(0).panels[0]
  const preview = { inputs: { [saved.id]: renderInputs(saved, [], settings) }, hashes: { [saved.id]: 'h1' } }
  assert.equal(draftHash(saved, saved, preview, [], [], settings, settings), 'h1')
  const mono = { ...settings, colour_mode: 'monochrome' as const }
  assert.equal(draftHash(saved, saved, preview, [], [], mono, settings), '') // the episode's mode, not yet hashed
  assert.equal(draftHash({ ...saved, colour_mode: 'monochrome' }, saved, preview, [], [], settings, settings), '')
  // an override that says what the episode says renders the same
  assert.equal(draftHash({ ...saved, colour_mode: 'colour' }, saved, preview, [], [], settings, settings), 'h1')
  assert.equal(draftHash(saved, saved, preview, [], [], { ...settings, expand: { provider: 'gemini', model: null } }, settings), '')
  assert.equal(draftHash(saved, saved, undefined, [], [], settings, settings), undefined)
})

test('switching the renderer makes the preview hash stop counting; no renderer reads as Anima', () => {
  const saved = blankPage(0).panels[0]
  const preview = { inputs: { [saved.id]: renderInputs(saved, [], settings) }, hashes: { [saved.id]: 'h1' } }
  assert.equal(draftHash(saved, saved, preview, [], [], { ...settings, renderer: 'anima' as const }, settings), 'h1')
  assert.equal(draftHash(saved, saved, preview, [], [], { ...settings, renderer: 'moss' as const }, settings), '')
})

test('changing an Anima episode\'s CFG end makes the preview hash stop counting; MOSS ignores it', () => {
  const saved = blankPage(0).panels[0]
  const at = (s: object) => ({ inputs: { [saved.id]: renderInputs(saved, [], s as typeof settings) }, hashes: { [saved.id]: 'h1' } })
  const anima = { ...settings, cfg_end: 0.6 }
  assert.equal(draftHash(saved, saved, at(anima), [], [], anima, anima), 'h1')
  assert.equal(draftHash(saved, saved, at(anima), [], [], { ...anima, cfg_end: 0.85 }, anima), '') // the backend hashes it: stale
  // an episode without the value renders at 1, as the backend reads it
  assert.equal(draftHash(saved, saved, at(settings), [], [], { ...settings, cfg_end: 1 }, settings), 'h1')
  const moss = { ...anima, renderer: 'moss' as const }
  assert.equal(draftHash(saved, saved, at(moss), [], [], { ...moss, cfg_end: 0.85 }, moss), 'h1') // MOSS panels do not take it
})

test('a scene or lead edit makes the preview hash stop counting; removing a scene unbinds its panels', () => {
  const scene = { id: 's', location_id: 3, lighting_tags: 'dusk', time_tags: '' }
  const saved = { ...blankPage(0).panels[0], scene_id: 's' }
  const preview = { inputs: { [saved.id]: renderInputs(saved, [scene]) }, hashes: { [saved.id]: 'h1' } }
  assert.equal(draftHash(saved, saved, preview, [scene], [scene]), 'h1')
  const relit = [{ ...scene, lighting_tags: 'noon' }]
  assert.equal(draftHash(saved, saved, preview, relit, [scene]), '') // the scene changed, not yet hashed
  assert.equal(draftHash({ ...saved, leads: [4] }, saved, undefined, [scene], [scene]), '')
  assert.equal(draftHash(saved, saved, undefined, [scene], [scene]), undefined)
  const d = { ...doc('hi', null), scenes: [scene] }
  d.pages[0].panels[0].scene_id = 's'
  const gone = removeScene(d, 's')
  assert.deepEqual(gone.scenes, [])
  assert.equal(gone.pages[0].panels[0].scene_id, null)
  assert.ok(dirty(d, gone))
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

// --- phase 10: frames as polygons, border and bleed ----------------------------------------------

test('a new frame runs clockwise inside the page and keeps only the bleed sides it still touches', () => {
  const p = blankPage(0).panels[0]
  const ccw: Point[] = [[0.1, 0.1], [0.1, 0.9], [0.9, 0.9], [1.2, 0.1]]
  assert.deepEqual(withFrame(p, ccw).polygon, [[1, 0.1], [0.9, 0.9], [0.1, 0.9], [0.1, 0.1]])
  const top = setBleed(p, 'top', true)
  assert.deepEqual(top.bleed_edges, ['top'])
  assert.deepEqual(top.polygon, [[0.06, 0], [0.94, 0], [0.94, 0.95], [0.06, 0.95]]) // the top edge went to the page's top
  assert.deepEqual(setBleed(setBleed(top, 'left', true), 'top', true).bleed_edges, ['top', 'left']) // in side order, once
  assert.deepEqual(withFrame(top, movePolygon(top.polygon, 0, 0.02)).bleed_edges, [], 'moved off the edge: no longer bleeds')
  assert.deepEqual(setBleed(top, 'top', false).polygon, top.polygon, 'bleed off keeps the frame')
})

test('a frame moves whole within the page, scales into a box and gains corners mid-edge', () => {
  const tri: Point[] = [[0.2, 0.2], [0.6, 0.2], [0.4, 0.6]]
  assert.deepEqual(bounds(movePolygon(tri, 0.9, -0.5)), { x: 0.6, y: 0, w: 0.4, h: 0.4 }) // stopped at the edges, shape kept
  assert.deepEqual(fitPolygon(tri, { x: 0, y: 0, w: 0.2, h: 0.2 }), [[0, 0], [0.2, 0], [0.1, 0.2]])
  assert.deepEqual(insertVertex(tri, 2), [[0.2, 0.2], [0.6, 0.2], [0.4, 0.6], [0.3, 0.4]])
})

test('a layout clears bleed, and border or bleed alone is frame, not work a layout must keep', () => {
  const two = addPanel(blankPage(0))
  const styled = { ...two, panels: two.panels.map((p) => (p.order === 1 ? { ...setBleed(p, 'bottom', true), border: { enabled: false, width: 6 } } : p)) }
  assert.equal(panelsBeyond(styled, 1), 0)
  const laid = applyLayout(styled, { id: 'gen-000000000001', panels: [0, 1].map((i) => ({ order: i, polygon: rectangle({ x: 0.06, y: 0.05 + i * 0.46, w: 0.88, h: 0.44 }) })) })
  assert.ok(laid.panels.every((p) => p.bleed_edges.length === 0) && laid.layout_id === 'gen-000000000001')
  assert.equal(inOrder(laid.panels)[1].border.enabled, false, 'the border choice stays with the panel')
})

test('a render estimate multiplies the measured range by the candidates', () => {
  assert.equal(estimateText(2, null), null) // nothing measured yet
  assert.equal(estimateText(2, { low: 20, high: 50, samples: 3 }), 'about 40 s–1 min 40 s (from 3 renders)')
  assert.equal(estimateText(1, { low: 30, high: 30.2, samples: 1 }), 'about 30 s (from 1 render)') // no range when it rounds the same
  assert.equal(seconds(120), '2 min')
})

test('Upscale runs the required panels not done, a failed one again, and holds those waiting on a stage', () => {
  const unify = 'its unifying pass is not current'
  const views = { a: { required: true, status: null, waits: null }, b: { required: true, status: 'done', waits: null },
    c: { required: false, status: 'skipped_sufficient', waits: null }, d: { required: true, status: 'failed', waits: null },
    e: { required: true, status: null, waits: unify }, f: { required: true, status: 'failed', waits: unify } }
  // f failed before its pass went stale: it waits on the pass like e, never retried on the pre-unify image
  assert.deepEqual(upscaleTargets(['a', 'b', 'c', 'd', 'e', 'f', 'x'], views), { wanted: ['a', 'd'], waiting: ['e', 'f'] })
})

test('the art is placed in its frame as render.placement places it, and points map both ways', () => {
  const p: Panel = { ...doc('x', 1).pages[0].panels[0], polygon: rectangle({ x: 0.06, y: 0.05, w: 0.88, h: 0.4 }) }
  const frame = { x: 0.06 * W, y: 0.05 * H, w: 0.88 * W, h: 0.4 * H }
  const cover = artRect(p, [1344, 768]) // wider than the frame: fills its height, cut at the sides, centred
  assert.ok(Math.abs(cover.h - frame.h) < 1e-6 && cover.w > frame.w)
  assert.ok(Math.abs(cover.x + cover.w / 2 - (frame.x + frame.w / 2)) < 1e-6)
  const left = artRect({ ...p, crop: { mode: 'cover', focal: [0, 0.5] } }, [1344, 768])
  assert.ok(Math.abs(left.x - frame.x) < 1e-6) // focal 0: the art's left end at the frame's left
  const fit = artRect({ ...p, crop: { mode: 'contain', focal: [0.5, 0.5] } }, [1344, 768])
  assert.ok(Math.abs(fit.w - frame.w) < 1e-6 && fit.h < frame.h)
  assert.deepEqual(artRect(p, [2688, 1536]), cover) // a larger copy of the same art lands in the same place
  const at: Point = [0.25, 0.75]
  assert.deepEqual(ofArt(onArt(at, cover), cover), at)
})

test("speakers are the written, non-narration lines' speakers, each once, and the cast names the panel's people", () => {
  const p: Panel = {
    ...doc('x', 1).pages[0].panels[0], leads: [3], extras: ['e1'],
    lines: [{ id: '1', emotion: 'normal', text: '안녕', speaker_ref: 'lead:3' }, { id: '2', emotion: 'narration', text: '그날', speaker_ref: 'lead:9' },
      { id: '3', emotion: 'shout', text: '', speaker_ref: 'extra:e1' }, { id: '4', emotion: 'normal', text: '응', speaker_ref: 'lead:3' }],
  }
  assert.deepEqual(speakers(p), ['lead:3'])
  assert.deepEqual(cast(p), ['lead:3', 'extra:e1'])
})

test('a conflict names a lock, a speaker and an anchor that differ', () => {
  const a = doc('x', 1)
  const b = structuredClone(a)
  b.pages[0].bubbles[0].position_locked = true
  b.pages[0].panels[0].lines[0].speaker_ref = 'lead:1'
  b.pages[0].panels[0].anchors = [{ speaker_ref: 'lead:1', point: [0.5, 0.5], source: 'manual', confirmed: true }]
  const labels = differences(a, b).map((d) => d.label)
  assert.ok(labels.some((l) => l.endsWith('placed by hand')) && labels.some((l) => l.endsWith('speaker')) && labels.some((l) => l.endsWith('speakers')), labels.join())
})

test("a scene's staging: its own list, else the speaking order; pruned of people no longer drawn, and never a render input", () => {
  const d = doc('x', 1)
  const p: Panel = {
    ...d.pages[0].panels[0], scene_id: 's', leads: [1, 2, 3], extras: ['e'],
    lines: [{ id: '1', emotion: 'normal', text: '응', speaker_ref: 'lead:2' }, { id: '2', emotion: 'normal', text: '왜', speaker_ref: 'lead:1' }],
  }
  const scene = { id: 's', location_id: null, lighting_tags: '', time_tags: '' }
  assert.deepEqual(staged(scene, [p]), ['lead:2', 'lead:1', 'lead:3']) // the first to speak stands right; an extra never speaking is left out
  assert.deepEqual(staged({ ...scene, staging: ['lead:3', 'lead:1'] }, [p]), ['lead:3', 'lead:1'])
  const set: Doc = { ...d, scenes: [{ ...scene, staging: ['lead:3', 'lead:1'] }], pages: [{ ...d.pages[0], panels: [{ ...p, leads: [1, 2] }] }] }
  assert.deepEqual(prune(set).scenes[0].staging, ['lead:1'])
  assert.equal(prune(d), d) // nothing to prune: the same doc
  assert.equal(renderInputs(p, [scene]), renderInputs(p, [{ ...scene, staging: ['lead:1'] }]))
})

test('removing a cast member removes only that members outfit before preview and save', () => {
  const d = doc('x', 1)
  const p = d.pages[0].panels[0]
  p.leads = [1]
  p.outfits = { 'lead:1': 'red jacket', 'lead:2': 'blue sweater' }
  assert.deepEqual(prune(d).pages[0].panels[0].outfits, { 'lead:1': 'red jacket' })
  assert.deepEqual(p.outfits, { 'lead:1': 'red jacket', 'lead:2': 'blue sweater' })
})

test('line length counts composed syllables and skips line breaks', () => {
  assert.equal(lineLength('커피 한 잔\n주세요!'), 10) // spaces count
  assert.equal(lineLength('가'), 1) // conjoining jamo compose to 가
})

test('outdated pages are sent once each, not while a placement runs, and again only when they change', () => {
  const ep = (outdated: string[], running = false) => ({
    id: 'e', bubbles: Object.fromEntries(['p1', 'p2'].map((p) => [p, { outdated: outdated.includes(p) }])),
    bubbles_run: running ? { status: 'running' } : { status: 'review' },
  })
  const sent = new Set<string>()
  assert.equal(outdatedPlacement(ep(['p1', 'p2'], true), sent), null) // another window is placing: wait for its end
  const due = outdatedPlacement(ep(['p2']), sent) // it placed p1 only: p2 still goes
  assert.deepEqual(due, { key: 'e:p2', pages: ['p2'] })
  assert.deepEqual(outdatedPlacement(ep(['p2']), sent), due) // a conflict leaves it unsent: asked again
  sent.add(due!.key)
  assert.equal(outdatedPlacement(ep(['p2']), sent), null) // sent: a failed run is not resent in a loop
  assert.equal(outdatedPlacement(ep([]), sent), null)
})

test('a craft row reads as one Korean line; only a refused failure is destructive, the rest are notices', () => {
  const row = (rule: string, status: 'pass' | 'fail' | 'na', value: number | string[] | null, refuses = true) =>
    craftLine({ rule, status, value, limit: rule === 'dominant' ? 0.3 : null, refuses })
  assert.deepEqual(row('shots', 'fail', 3), { label: '샷 변화', text: '같은 샷·앵글 최대 3연속 (2까지)', tone: 'refused' })
  assert.deepEqual(row('panels', 'fail', 2, false), { label: '컷 수', text: '2개 (4–6개가 보통)', tone: 'notice' })
  assert.equal(row('opens_wide', 'pass', ['wide', 'bust']).text, '원경, 가슴 위 (원경이나 전신)')
  assert.equal(row('dominant', 'pass', 0.4).text, '가장 높은 강조가 가운데값보다 0.4 높음 (0.3 이상)')
  assert.deepEqual(row('dominant', 'na', null), { label: '주인공 컷', text: '컷이 3개 미만이라 크고 작은 컷의 위계를 만들 수 없음', tone: 'na' })
  assert.equal(row('order', 'fail', 1, false).text, '읽히는 순서와 다름')
})
