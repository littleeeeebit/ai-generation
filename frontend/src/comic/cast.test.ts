import assert from 'node:assert/strict'
import { test } from 'node:test'
import { appearanceGroups, castActive, castLeads, groupTags, type CastSlot } from './cast.ts'

test('appearance groups retain every tag, and sheets join the groups in their displayed order', () => {
  const groups = appearanceGroups('black_hair, blue eyes, white shirt, tall, bob cut, unusual trait')
  assert.deepEqual(groups, { hair: 'black_hair, bob cut', eyes: 'blue eyes', outfit: 'white shirt', body: 'tall, unusual trait' })
  assert.equal(groupTags(groups), 'black_hair, bob cut, blue eyes, white shirt, tall, unusual trait')
})

test('cast leads follow slot order, clear removed slots and preserve legacy sheet selection', () => {
  const slots = [{ id: 'a', sheet_id: 7 }, { id: 'b', sheet_id: null }, { id: 'c', sheet_id: 2 }] as CastSlot[]
  assert.deepEqual(castLeads(slots, [99]), [7, 2])
  assert.deepEqual(castLeads([], [99]), [])
  assert.deepEqual(castLeads(null, [99]), [99])
  assert.equal(castActive({ candidates: [{ status: 'done' }], redraws: [{ status: 'running' }] } as CastSlot), true)
  assert.equal(castActive({ candidates: [{ status: 'failed' }], redraws: [] } as unknown as CastSlot), false)
})
