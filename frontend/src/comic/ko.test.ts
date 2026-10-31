// npm test: the comics screens' Korean formatting (doc.ts 초, estimateKo, KO)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { differences, estimateKo, KO, 초, type Snapshot } from './doc.ts'

test('seconds read in Korean minutes and seconds', () => {
  assert.deepEqual([초(40.4), 초(60), 초(72), 초(59.6)], ['40초', '1분', '1분 12초', '1분'])
})

test('an estimate scales by count and shows a range only when it is one', () => {
  assert.equal(estimateKo(2, { low: 20, high: 50, samples: 3 }), '약 40초–1분 40초 (3회 측정)')
  assert.equal(estimateKo(1, { low: 30, high: 30.2, samples: 1 }), '약 30초 (1회 측정)')
  assert.equal(estimateKo(1, null), null)
})

test('a conflict labels its fields in the words it is given', () => {
  const doc = (title: string) => ({ title, settings: {}, pages: [], scenes: [] }) as unknown as Snapshot
  assert.deepEqual(differences(doc('a'), doc('b'), KO).map((d) => d.label), ['제목'])
})
