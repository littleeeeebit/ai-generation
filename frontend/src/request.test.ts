// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { toRequest } from './request.ts'

const schema = {
  properties: {
    prompt: { type: 'string' },
    steps: { type: 'integer', default: 30 },
    megapixels: { type: 'number', default: 1 },
    ratios: { type: 'array' },
  },
}

test('keys the schema does not list are sent unchanged', () => {
  const req = toRequest(schema, { prompt: 'a cat', width: 896, height: 1152 })
  assert.deepEqual(req, { prompt: 'a cat', width: 896, height: 1152 })
})

test('expand goes as an object while its switch is on, and not at all while off', () => {
  const expand = { on: true, idea: 'rain', provider: 'gemini', model: null }
  assert.deepEqual(toRequest(schema, { prompt: '', expand }), { expand: { idea: 'rain', provider: 'gemini' } })
  assert.deepEqual(toRequest(schema, { prompt: '', expand: { ...expand, model: 'm' } }).expand, { idea: 'rain', provider: 'gemini', model: 'm' })
  assert.deepEqual(toRequest(schema, { prompt: 'x', expand: { ...expand, on: false } }), { prompt: 'x' })
})

test('typed numbers are parsed, blanks are left to the backend, arrays pass through', () => {
  const req = toRequest(schema, { prompt: 'x', steps: '20', megapixels: '1.5', seed: '', ratios: ['2:3', '3:2'] })
  assert.deepEqual(req, { prompt: 'x', steps: 20, megapixels: 1.5, ratios: ['2:3', '3:2'] })
})
