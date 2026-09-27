// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { handSplit, sideOf } from './split.ts'

test('a hand split places every beat once, in order, on every page count, no page empty', () => {
  for (let b = 1; b <= 15; b++) {
    for (let n = 1; n <= 16; n++) {
      const beats = Array.from({ length: b }, (_, i) => ({ id: `b${i}`, summary: '', scene_hint: '', purpose: '', cast_refs: [] }))
      const { pages } = handSplit(beats, n, ['p0', 'p1'])
      const where = `${b} beats, ${n} pages`
      assert.equal(pages.length, n, where)
      assert.deepEqual(pages.slice(0, 2).map((p) => p.id), ['p0', 'p1'].slice(0, n), where)
      assert.deepEqual(pages.map((p) => p.side), pages.map((_, i) => sideOf(i)), where)
      // The server's partition rules (script.check): a page's first beat is continued only when
      // it ends the page before; counting each beat where it is not continued gives the beats once, in order.
      const own = pages.flatMap((p, i) => {
        assert.ok(p.beat_ids.length > 0, `${where}: page ${i + 1} is empty`)
        const prev = pages[i - 1]?.beat_ids.at(-1)
        assert.deepEqual(p.continued_beat_ids, prev !== undefined && p.beat_ids[0] === prev ? [prev] : [], where)
        return p.beat_ids.filter((id) => !p.continued_beat_ids!.includes(id))
      })
      assert.deepEqual(own, beats.map((x) => x.id), where)
    }
  }
})
