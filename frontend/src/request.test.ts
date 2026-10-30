// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { detailValues, familyOf, h3Frames,h3Minutes, h3Size, H3_MAX_SIZE, ownRequest, pick,ratioSize, retarget, split, switchValues, t2vRequest, t2vSchema, toRequest } from './request.ts'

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

const anima = { properties: { ...schema.properties, expand: {} } }
const empty = { idea: '', provider: 'deepseek', model: null }

test('the prompt box alone sends no expand', () => {
  assert.deepEqual(toRequest(anima, { prompt: '1girl, rain', expand: empty }), { prompt: '1girl, rain' })
  assert.deepEqual(toRequest(anima, { prompt: '1girl', expand: { ...empty, idea: '  ' } }), { prompt: '1girl' })
})

test('prompt and expansion send expand, the prompt box as the locked tags', () => {
  const req = toRequest(anima, { prompt: '1girl, @artist', expand: { ...empty, idea: 'waiting for the bus at night' } })
  assert.deepEqual(req, { prompt: '1girl, @artist', expand: { idea: 'waiting for the bus at night', provider: 'deepseek' } })
  // a chosen model goes with it; a draft's switch from before the two boxes does not
  const old = { on: false, idea: 'rain', provider: 'gemini', model: 'm' }
  assert.deepEqual(toRequest(anima, { prompt: 'x', expand: old }).expand, { idea: 'rain', provider: 'gemini', model: 'm' })
})

test('the expansion box alone sends expand with empty locked tags', () => {
  const req = toRequest(anima, { prompt: '', expand: { ...empty, idea: 'rain' } })
  assert.deepEqual(req, { expand: { idea: 'rain', provider: 'deepseek' } }) // the backend's prompt default is ''
})

test('a schema without expand never gets one', () => {
  assert.deepEqual(toRequest(schema, { prompt: 'x', expand: { ...empty, idea: 'rain' } }), { prompt: 'x' }) // MOSS
})

test('a copied null goes as null where the schema allows it, and is left to the default elsewhere', () => {
  const moss = { properties: { ...schema.properties, uncond_skip_layer: { anyOf: [{ type: 'integer' }, { type: 'null' }], default: 22 } } }
  const copied = { prompt: 'x', steps: null, uncond_skip_layer: null } // a stored request, as Copy parameters sets it
  assert.deepEqual(toRequest(moss, copied), { prompt: 'x', uncond_skip_layer: null })
  assert.deepEqual(toRequest(moss, { prompt: 'x', uncond_skip_layer: '' }), { prompt: 'x' })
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
    cfg_end: { type: 'number', default: 0.7 },
  },
}

const face = { properties: { prompt: { type: 'string' }, cfg: { type: 'number', default: 4.5 }, cfg_end: { type: 'number', default: 0.6 }, source: { type: 'integer' } } }

test('a face redraw keeps its source\'s CFG end; an Anima image stored without one ran CFG to the end', () => {
  assert.deepEqual(detailValues(face, 't2i.anima', { prompt: 'a', cfg: 5, cfg_end: 0.7 }, 9), { prompt: 'a', cfg: 5, cfg_end: 0.7, source: 9 })
  assert.deepEqual(detailValues(face, 'i2i.anima', { prompt: 'a', cfg: 5 }, 9), { prompt: 'a', cfg: 5, cfg_end: 1, source: 9 })
  // an upload has no settings of its own: the defaults
  assert.deepEqual(detailValues(face, 'upload', { prompt: 'x', cfg: 2 }, 9), { prompt: '', cfg: 4.5, cfg_end: 0.6, source: 9 })
})

test('copying a stored request fills CFG end only for an Anima request without one', () => {
  assert.deepEqual(ownRequest('t2i.anima', { prompt: 'a' }), { prompt: 'a', cfg_end: 1 })
  assert.deepEqual(ownRequest('inpaint.anima', { prompt: 'a', cfg_end: 0.8 }), { prompt: 'a', cfg_end: 0.8 })
  for (const other of ['t2i.moss', 'i2v.wan', 'upload']) assert.deepEqual(ownRequest(other, { prompt: 'a' }), { prompt: 'a' })
})

test('a nullable number is parsed through its non-null branch', () => {
  assert.deepEqual(toRequest(i2i, { prompt: 'x', source: 3, megapixels: '1.5' }), { prompt: 'x', source: 3, megapixels: 1.5 })
})

test('switching modes keeps shared fields and resets the rest to the new defaults', () => {
  const t2i = { prompt: 'a cat', megapixels: 2, ratios: ['2:3'], width: 896, source: 4, cfg_end: 0.8 }
  assert.deepEqual(retarget(i2i, t2i), { prompt: 'a cat', source: 4, megapixels: '', strength: 0.6, cfg_end: 0.8 })
})

test('switching between Anima and MOSS keeps the prompt and ratios, each model its own knobs', () => {
  const moss = { properties: { prompt: {}, negative_prompt: { default: '' }, ratios: {}, steps: { default: 50 }, cfg: { default: 3 }, variant: { default: 'base' } } }
  const anima = { prompt: 'a cat', negative_prompt: 'worst quality', ratios: ['2:3'], steps: 30, cfg: 4.5, loras: [{ name: 'x' }] }
  assert.deepEqual(switchValues(moss, 't2i.anima', 't2i.moss', anima),
    { prompt: 'a cat', negative_prompt: '', ratios: ['2:3'], steps: 50, cfg: 3, variant: 'base' })
  // Base to SFT is one pipeline: everything set stays (the caller then sets the variant)
  const base = { prompt: 'a cat', ratios: ['13:19'], megapixels: 0.5, uncond_skip_layer: 10, steps: 20, variant: 'base' }
  assert.deepEqual(switchValues(moss, 't2i.moss', 't2i.moss', base), base)
  assert.equal(familyOf('i2i.anima'), 'anima')
})

test('text to video sends the image and the video apart, the hold and upscale at the top', () => {
  const t2i = { properties: { ...schema.properties, batch: { type: 'integer', default: 1 } } }
  assert.deepEqual(Object.keys(t2vSchema(t2i).properties), ['prompt', 'steps', 'megapixels', 'ratios', 'upscale'])
  const i2v = { properties: { prompt: { type: 'string' }, frames: { type: 'integer', default: 81 }, source: { type: 'integer' } } }
  const req = t2vRequest(t2i, i2v, { prompt: 'a cat', steps: '20', upscale: true }, { prompt: 'it jumps', frames: '41', source: 3, last: 5, hold: 'twos' })
  assert.deepEqual(req, { image: { prompt: 'a cat', steps: 20 }, video: { prompt: 'it jumps', frames: 41 }, upscale: true, hold: 'twos' })
  assert.equal(t2vRequest(t2i, i2v, {}, { hold: '' }).hold, 'none')
  // The image's characters are the clip's, whatever the Animate form last held.
  const withCast = { properties: { ...i2v.properties, characters: { type: 'array' } } }
  const cast = t2vRequest(t2i, withCast, { prompt: 'a', characters: [2, 1] }, { prompt: 'b', characters: [7] })
  assert.deepEqual(cast.video, { prompt: 'b', characters: [2, 1] })
})

test("H3's frames match the backend's, and the estimate grows with the clip", () => {
  assert.deepEqual([5, 6, 14].map(h3Frames), [124, 158, 345]) // pipelines/h3.frames
  assert.equal(h3Minutes({ megapixels: 0.4, seconds: 5, steps: 4 }), 2.3) // the measured job: 139 s
  assert.equal(h3Minutes({ megapixels: 0.4, seconds: 14, steps: 4 }), 5) // the measured job: 296 s
  assert.ok(h3Minutes({ megapixels: 0.4, seconds: 10 }) > h3Minutes({ megapixels: 0.4, seconds: 5, mute: true }))
})

test("H3's size limit matches the backend's measured fit", () => {
  const fits = (v: Record<string, unknown>) => h3Size(v) <= H3_MAX_SIZE
  assert.ok(fits({ megapixels: 0.4, seconds: 14 })) // sampled with 6.9 GiB reserved
  assert.ok(fits({ megapixels: 1.03, seconds: 5 }))
  assert.ok(!fits({ megapixels: 0.6, seconds: 14 })) // spilled into system RAM
  assert.ok(!fits({ megapixels: 0.4, seconds: 14, references: [1, 2, 3, 4, 5, 6, 7, 8, 9] }))
})

test('one H3 form feeds each pipeline only its own fields', () => {
  const t2va = { properties: { prompt: { type: 'string' }, ratio: { type: 'string' } } }
  assert.deepEqual(pick(t2va, { prompt: 'x', ratio: '1:1', source: 3, references: [1] }), { prompt: 'x', ratio: '1:1' })
})

test("a ratio's size matches the backend's t2i size", () => {
  assert.deepEqual(ratioSize('3:4', 1), { w: 880, h: 1184 }) // phase 5's live run: 880×1184
  assert.deepEqual(ratioSize('1:1', 0.25), { w: 512, h: 512 })
})
