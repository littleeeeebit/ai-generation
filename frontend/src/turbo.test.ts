// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isTurbo, setTurbo, TURBO_LORA } from './turbo.ts'

const defaults = { steps: 30, cfg: 4.5 }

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

test('on twice keeps one Turbo LoRA', () => {
  const twice = setTurbo(setTurbo({}, true, defaults), true, defaults)
  assert.equal((twice.loras as unknown[]).length, 1)
})
