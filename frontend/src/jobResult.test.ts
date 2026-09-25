// npm test (node --test; Node strips the types itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { artifactOf, type JobSource } from './jobResult.ts'

/** A job that reports these statuses in turn (the last one repeats) and these artifacts. */
function job(statuses: string[], artifacts: number[], event?: () => number | undefined): JobSource & { polls: number } {
  const j = {
    polls: 0,
    fromEvent: event ?? (() => undefined),
    status: async () => ({ status: statuses[Math.min(j.polls++, statuses.length - 1)], error: null }),
    artifacts: async () => artifacts,
    // A wait that never ends is the bug under test: fail it instead of hanging the suite.
    sleep: async () => { if (j.polls > 20) throw new Error('never ended') },
  }
  return j
}

test('the event is used when it came, without asking the server', async () => {
  const j = job(['running'], [], () => 7)
  assert.equal(await artifactOf(j), 7)
  assert.equal(j.polls, 0)
})

test('a done job whose event was lost is read back from the server', async () => {
  assert.equal(await artifactOf(job(['queued', 'running', 'done'], [12])), 12)
})

test('an event arriving while the job runs ends the wait', async () => {
  let seen: number | undefined
  const j = job(['running'], [], () => seen)
  const wait = artifactOf({ ...j, sleep: async () => { seen = 5; await j.sleep() } })
  assert.equal(await wait, 5)
})

test('failed, cancelled, and done without a result all end the wait with an error', async () => {
  await assert.rejects(artifactOf(job(['failed'], [])), /job failed/)
  await assert.rejects(artifactOf(job(['cancelled'], [])), /job cancelled/)
  await assert.rejects(artifactOf(job(['done'], [])), /without a result/)
})
