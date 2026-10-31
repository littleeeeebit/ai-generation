// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DEVELOPER_VIEWS, NORMAL_VIEWS } from './views.ts'

test('the normal and developer navigation lists share no screen', () => {
  const normal = new Set<string>(NORMAL_VIEWS)
  assert.deepEqual(DEVELOPER_VIEWS.filter((v) => normal.has(v)), [])
})
