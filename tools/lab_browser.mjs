// The lab's browser check (tools/lab.py): open the app in a visible, maximised Chrome driven over
// CDP, find the running job's chip, reload the page mid-job and confirm the chip comes back from the
// server's queue, then that the finished result appears in the gallery. Prints one JSON line.
// node tools/lab_browser.mjs <job id> <output dir>
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'
import { apiReader } from './lab_api.mjs'

const [job, out] = process.argv.slice(2)
const result = { ok: false, job: Number(job), steps: [], errors: [], api_misses: [] }
const api = apiReader('http://127.0.0.1:10765', result.api_misses)
const step = (what, extra = {}) => result.steps.push({ what, t: Date.now(), ...extra })
// Visible, but off the GPU: the trial's device-memory readings are not to include Chrome's.
const browser = await chromium.launch({ headless: false, args: ['--start-maximized', '--disable-gpu'] })
try {
  const page = await (await browser.newContext({ viewport: null })).newPage()
  page.on('pageerror', (e) => result.errors.push(e.message))
  page.on('response', (r) => { if (r.status() >= 500) result.errors.push(`${r.status()} ${r.url()}`) })
  const chip = page.locator('ul[aria-label="작업"] li', { hasText: `#${job} ` })
  await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
  await chip.first().waitFor({ timeout: 60_000 })
  step('chip before reload', { label: await chip.first().innerText() })
  await page.screenshot({ path: join(out, 'before.png') })
  await page.reload({ waitUntil: 'networkidle' })
  step('reloaded', { status: (await api(`/jobs/${job}`)).status })
  // Still running: the chip is rebuilt from GET /jobs. Already done: nothing to rebuild.
  if ((await api(`/jobs/${job}`)).status === 'running') {
    await chip.first().waitFor({ timeout: 30_000 })
    step('chip after reload', { label: await chip.first().innerText() })
    result.reattached = true
  }
  await page.screenshot({ path: join(out, 'after-reload.png') })
  let j
  for (;;) {
    j = await api(`/jobs/${job}`)
    if (['done', 'failed', 'cancelled'].includes(j.status)) break
    await page.waitForTimeout(1000)
  }
  step('job ended', { status: j.status })
  if (j.status === 'done') {
    const [art] = await api(`/jobs/${job}/artifacts`)
    const tile = page.locator(`[aria-label$=" ${art.id} 열기"]`)
    await tile.first().waitFor({ timeout: 30_000 })
    step('result in gallery', { artifact: art.id })
    await page.screenshot({ path: join(out, 'done.png') })
    // A job that ended before the reload landed proves nothing about reattaching.
    result.ok = result.reattached === true && result.errors.length === 0
  }
} catch (e) {
  result.errors.push(String(e))
} finally {
  await browser.close()
  await writeFile(join(out, 'browser.json'), JSON.stringify(result, null, 1))
  console.log(JSON.stringify(result))
}
