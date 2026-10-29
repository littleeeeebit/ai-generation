// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isTurbo, setLoras, setTurbo, TURBO_LORA, turboFits } from './turbo.ts'

const defaults = { steps: 30, cfg: 4.5, maxLoras: 8 }

test('on adds the LoRA first and sets 10 steps at CFG 1; off restores the defaults and keeps the other LoRAs', () => {
  const plain = { prompt: '1girl', steps: 28, cfg: 5, loras: [{ name: 'style.safetensors' }] }
  const on = setTurbo(plain, true, defaults)
  assert.equal(isTurbo(on), true)
  assert.deepEqual(on, {
    prompt: '1girl', steps: 10, cfg: 1,
    loras: [{ name: TURBO_LORA, strength_model: 1, strength_te: 1 }, { name: 'style.safetensors' }],
  })
  const off = setTurbo(on, false, defaults)
  assert.equal(isTurbo(off), false)
  assert.deepEqual(off, { prompt: '1girl', steps: 30, cfg: 4.5, loras: [{ name: 'style.safetensors' }] })
})

test('removing the Turbo chip leaves Turbo as its button does; adding the LoRA as a chip enters it', () => {
  const on = setTurbo({ loras: [{ name: 'style.safetensors' }] }, true, defaults)
  const removed = setLoras(on, (on.loras as { name: string }[]).filter((r) => r.name !== TURBO_LORA), defaults)
  assert.deepEqual(removed, setTurbo(on, false, defaults))
  assert.deepEqual([removed.steps, removed.cfg], [30, 4.5])
  const added = setLoras({ steps: 30, cfg: 4.5, loras: [] }, [{ name: TURBO_LORA }], defaults)
  assert.deepEqual([added.steps, added.cfg, isTurbo(added)], [10, 1, true])
  const other = setLoras(on, [...(on.loras as object[]), { name: 'b.safetensors' }], defaults)
  assert.deepEqual([other.steps, other.cfg], [10, 1]) // another chip: Turbo stays as it is
})

test('with the LoRA limit reached Turbo does not fit, and turning it on keeps the selection', () => {
  const eight = { steps: 30, cfg: 4.5, loras: Array.from({ length: 8 }, (_, i) => ({ name: `l${i}.safetensors` })) }
  assert.equal(turboFits(eight, 8), false)
  assert.equal(setTurbo(eight, true, defaults), eight)
  assert.equal(turboFits({ loras: eight.loras.slice(1) }, 8), true)
})

test('on twice keeps one Turbo LoRA', () => {
  const twice = setTurbo(setTurbo({}, true, defaults), true, defaults)
  assert.equal((twice.loras as unknown[]).length, 1)
})
