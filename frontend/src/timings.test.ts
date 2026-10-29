// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { timingLines } from './timings.ts'

test('phases in run order, sampling with its s/step, then the rest and the peak', () => {
  const lines = timingLines({
    phases: { 'model move': 1.52, 'text encode': 0.31, sampling: 27.51, 'VAE decode': 1.4, tagging: 2.0 },
    steps: 30, total: 33.5, other: 0.76, peak_vram_gib: 7.153,
  })
  assert.deepEqual(lines, [
    'model move 1.5 s', 'text encode 0.3 s', 'sampling 27.5 s · 30 × 0.917 s/step', 'VAE decode 1.4 s', 'tagging 2.0 s',
    'other 0.8 s', 'peak VRAM 7.15 GiB',
  ])
})

test('no CUDA and no remainder: neither line', () => {
  assert.deepEqual(timingLines({ phases: { sampling: 2 }, steps: 0, total: 2, other: 0, peak_vram_gib: null }), ['sampling 2.0 s'])
})
