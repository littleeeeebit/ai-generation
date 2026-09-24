// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { advance, type JobState } from './jobState.ts'

const tracked = (state: JobState) => new Map([[7, state]])

test('a stale running read cannot undo a failure', () => {
  const failed = advance(tracked({ status: 'running', progress: 0.3 }), 7, { status: 'failed', progress: 0.3, error: 'boom' })
  const late = advance(failed, 7, { status: 'running', progress: 0.3 })
  assert.equal(late, failed)
  assert.deepEqual(late.get(7), { status: 'failed', progress: 0.3, error: 'boom' })
})

test('a stale queued read cannot undo running, and progress never goes back', () => {
  const running = tracked({ status: 'running', progress: 0.5 })
  assert.equal(advance(running, 7, { status: 'queued', progress: 0 }), running)
  assert.equal(advance(running, 7, { status: 'running', progress: 0.2 }).get(7)?.progress, 0.5)
})

test('done and cancelled remove the chip; untracked ids are ignored', () => {
  assert.equal(advance(tracked({ status: 'running', progress: 0.9 }), 7, { status: 'done', progress: 1 }).size, 0)
  assert.equal(advance(tracked({ status: 'queued', progress: 0 }), 7, { status: 'cancelled', progress: 0 }).size, 0)
  const jobs = tracked({ status: 'queued', progress: 0 })
  assert.equal(advance(jobs, 8, { status: 'running', progress: 0.1 }), jobs)
})

test('a later refresh adds the error to a failure the event reported', () => {
  const failed = advance(tracked({ status: 'running', progress: 0.3 }), 7, { status: 'failed', progress: 0.3 })
  assert.equal(advance(failed, 7, { status: 'failed', progress: 0.3, error: 'interrupted' }).get(7)?.error, 'interrupted')
})
