// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ratioSize, retarget, split, t2vRequest, t2vSchema, toRequest } from './request.ts'

test('a batch becomes one request per image, seeds stepping by one', () => {
  assert.deepEqual(split({ prompt: 'a', batch: 3, seed: 2 ** 32 - 1 }), [
    { prompt: 'a', batch: 1, seed: 2 ** 32 - 1 },
    { prompt: 'a', batch: 1, seed: 0 },
    { prompt: 'a', batch: 1, seed: 1 },
  ])
  assert.deepEqual(split({ prompt: 'a', batch: 2 }), [{ prompt: 'a', batch: 1 }, { prompt: 'a', batch: 1 }])
  const one = { source: 4 }
  assert.deepEqual(split(one), [one])
})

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

const i2i = {
  properties: {
    prompt: { type: 'string', default: '' },
    source: { type: 'integer' },
    megapixels: { anyOf: [{ type: 'number', minimum: 0.25 }, { type: 'null' }], default: null },
    strength: { type: 'number', default: 0.6 },
  },
}

test('a nullable number is parsed through its non-null branch', () => {
  assert.deepEqual(toRequest(i2i, { prompt: 'x', source: 3, megapixels: '1.5' }), { prompt: 'x', source: 3, megapixels: 1.5 })
})

test('switching modes keeps shared fields and resets the rest to the new defaults', () => {
  const t2i = { prompt: 'a cat', megapixels: 2, ratios: ['2:3'], width: 896, source: 4 }
  assert.deepEqual(retarget(i2i, t2i), { prompt: 'a cat', source: 4, megapixels: '', strength: 0.6 })
})

test('text to video sends the image and the video apart, the hold and upscale at the top', () => {
  const t2i = { properties: { ...schema.properties, batch: { type: 'integer', default: 1 } } }
  assert.deepEqual(Object.keys(t2vSchema(t2i).properties), ['prompt', 'steps', 'megapixels', 'ratios', 'upscale'])
  const i2v = { properties: { prompt: { type: 'string' }, frames: { type: 'integer', default: 81 }, source: { type: 'integer' } } }
  const req = t2vRequest(t2i, i2v, { prompt: 'a cat', steps: '20', upscale: true }, { prompt: 'it jumps', frames: '41', source: 3, last: 5, hold: 'twos' })
  assert.deepEqual(req, { image: { prompt: 'a cat', steps: 20 }, video: { prompt: 'it jumps', frames: 41 }, upscale: true, hold: 'twos' })
  assert.equal(t2vRequest(t2i, i2v, {}, { hold: '' }).hold, 'none')
})

test("a ratio's size matches the backend's t2i size", () => {
  assert.deepEqual(ratioSize('3:4', 1), { w: 880, h: 1184 }) // phase 5's live run: 880×1184
  assert.deepEqual(ratioSize('1:1', 0.25), { w: 512, h: 512 })
})
