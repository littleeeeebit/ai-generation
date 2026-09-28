// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { failed, toEditable, toGT, toMap, toPerson, type GT, type RunSample } from './pose.ts'

test('an annotation survives the editor, visible joints held inside the image', () => {
  const g: GT = { id: 'p1', box: [0.1, 0.1, 0.9, 0.9], joints: Array.from({ length: 18 }, (_, i) => [i / 20, 0.5, i % 2 === 0] as [number, number, boolean]) }
  assert.deepEqual(toGT(toPerson(g)), g)
  const p = toPerson(g)
  p.body[0] = [1.2, -0.1, 1] // dragged past the edge while visible
  p.body[1] = [2.5, -3, 0] // hidden, far out
  const back = toGT(p)
  assert.deepEqual(back.joints[0], [1, 0, true])
  assert.deepEqual(back.joints[1], [2, -1, false])
})

test('a prediction opens with the joints at the run threshold shown', () => {
  const [p] = toEditable([{ box: [0, 0, 1, 1], body: [[0.5, 0.5, 0.2], [0.4, 0.4, 0.19]] }], 0.2)
  assert.deepEqual(p.body, [[0.5, 0.5, 1], [0.4, 0.4, 0]])
  assert.deepEqual([p.face, p.hands], [[], []])
  const added = { id: 'p2', box: [0, 0, 1, 1] as [number, number, number, number], body: [[2.4, 0.5, 1] as [number, number, number]], face: [], hands: [] }
  assert.deepEqual(toMap([added]), [{ body: [[2, 0.5, 1]], face: [], hands: [] }]) // control.extract forbids id and box
})

test('a failure is an unusable person or a false one', () => {
  const s = (usable: boolean, extra: number[]): RunSample => {
    const e = { persons: [{ id: 'p1', pred: 0, visible: 10, correct: 9, usable }], false: extra, false_joints: extra.length * 5 }
    return { people: [], given: [], seconds: 0.1, eval: e, eval_given: e }
  }
  assert.equal(failed(s(true, [])), false)
  assert.equal(failed(s(false, [])), true)
  assert.equal(failed(s(true, [1])), true)
})
