// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { dirty, land, lineLength, rebase, type Doc } from './doc.ts'

const doc = (text: string, image: number | null, revision = 1, prompt = 'cafe'): Doc => ({
  title: 'Scratch',
  revision,
  pages: [{
    id: 'p1', index: 0, side: 'left',
    panels: [{ id: 'a', box: { x: 0, y: 0, w: 1, h: 1 }, prompt, image_id: image, seed: image && 7 }],
    bubbles: [{ id: 'b', text, box: { x: 0, y: 0, w: 0.3, h: 0.1 } }],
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

test('line length counts composed syllables and skips line breaks', () => {
  assert.equal(lineLength('커피 한 잔\n주세요!'), 10) // spaces count
  assert.equal(lineLength('가'), 1) // conjoining jamo compose to 가
})
