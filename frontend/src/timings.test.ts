// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { timingLines } from './timings.ts'

test('phases in run order, sampling with its s/step, then the rest and the peak', () => {
  const lines = timingLines({
    phases: { 'model move': 1.52, 'text encode': 0.31, sampling: 27.51, 'VAE decode': 1.4, tagging: 2.0, 'new phase': 0.5 },
    steps: 30, total: 34, other: 0.76, peak_vram_gib: 7.153,
  })
  assert.deepEqual(lines, [
    '모델 옮기기 1.5초', '텍스트 인코딩 0.3초', '샘플링 27.5초 · 30 × 0.917초/스텝', 'VAE 디코딩 1.4초', '태깅 2.0초',
    'new phase 0.5초', // a phase the backend adds later shows under its own name
    '기타 0.8초', '최대 VRAM 7.15 GiB',
  ])
})

test('no CUDA and no remainder: neither line', () => {
  assert.deepEqual(timingLines({ phases: { sampling: 2 }, steps: 0, total: 2, other: 0, peak_vram_gib: null }), ['샘플링 2.0초'])
})
