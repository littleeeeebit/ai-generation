// Synthetic transport responses test the production readiness hook's ownership, not rendering.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'

const readiness = (ready, instance = 'backend-a') => ({
  instance_id: instance, models_directory: 'C:/scratch/models', ready,
  dependencies: [{ name: 'moss-charref', ready, destination: 'C:/scratch/models/loras/charref.safetensors', installable: true }],
  installation: { status: 'idle', downloaded: 0, total: null, error: null },
})
async function open(page, handler, preflight = (route) => route.fulfill({ json: { blocking: [] } })) {
  await page.routeWebSocket(/ws:\/\/127.0.0.1:876[56]\/events/, () => {})
  await page.route(/http:\/\/127.0.0.1:876[56]\//, (route) => route.request().url().includes('/preflight') ? preflight(route) : handler(route))
  await page.goto('http://localhost:5173/tests/dependencies-harness.html')
  await page.addScriptTag({ type: 'module', content: "import {mount} from '/tests/dependencies-harness.tsx'; mount()" })
  await page.getByRole('button', { name: 'Generate', exact: true }).waitFor()
}
async function enabled(page, expected) {
  await page.waitForFunction((want) => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Generate').disabled === !want, expected)
}

for (const target of ['episode', 'backend']) test(`late readiness cannot overwrite a new ${target}`, async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let release, entered
    const started = new Promise((resolve) => { entered = resolve })
    let calls = 0
    await open(page, async (route) => {
      if (++calls === 1) {
        entered()
        await new Promise((resolve) => { release = resolve })
        return route.fulfill({ json: readiness(true) })
      }
      return route.fulfill({ json: readiness(false, 'backend-b') })
    })
    await started
    await page.getByRole('button', { name: target === 'episode' ? 'Change episode' : 'Change backend', exact: true }).click()
    await page.getByRole('button', { name: 'CharRef 설치', exact: true }).waitFor()
    release()
    await page.waitForTimeout(150)
    await enabled(page, false)
    assert.ok(await page.getByRole('button', { name: 'Generate', exact: true }).isDisabled())
  } finally { await browser.close() }
})

test('failed recheck clears prior ready state and a later external-install recheck recovers', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let calls = 0
    await open(page, async (route) => {
      calls++
      if (calls === 2) return route.fulfill({ status: 503, json: { detail: 'unavailable' } })
      return route.fulfill({ json: readiness(calls !== 3) })
    })
    await enabled(page, true)
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await page.getByRole('alert').waitFor()
    await enabled(page, false)
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await page.getByRole('button', { name: 'CharRef 설치', exact: true }).waitFor()
    await enabled(page, false)
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await enabled(page, true)
  } finally { await browser.close() }
})

test('install failure offers retry and readiness refresh adopts successful installation', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let posts = 0
    await open(page, async (route) => {
      const r = readiness(false)
      if (route.request().method() === 'POST') {
        assert.deepEqual(route.request().postDataJSON(), { instance_id: 'backend-a' })
        posts++
        r.installation.status = posts === 1 ? 'failed' : 'downloading'
        r.installation.error = posts === 1 ? 'download failed' : null
      } else if (posts === 2) return route.fulfill({ json: readiness(true) })
      return route.fulfill({ json: r })
    })
    await page.getByRole('button', { name: 'CharRef 설치', exact: true }).click()
    await page.getByRole('button', { name: 'CharRef 설치 재시도', exact: true }).click()
    await enabled(page, true)
    assert.equal(posts, 2)
  } finally { await browser.close() }
})

test('a late preflight cannot replace refreshed blockers; a failed preflight keeps Run disabled', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let release, entered, calls = 0
    const started = new Promise((resolve) => { entered = resolve })
    await open(page, (route) => route.fulfill({ json: readiness(true) }), async (route) => {
      calls++
      if (calls === 1) {
        entered()
        await new Promise((resolve) => { release = resolve })
        return route.fulfill({ json: { blocking: [] } })
      }
      if (calls === 3) return route.fulfill({ status: 503, json: { detail: 'preflight unavailable' } })
      return route.fulfill({ json: { blocking: calls === 2 ? ['unsaved slot'] : [] } })
    })
    await started
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await page.waitForResponse((r) => r.url().includes('/preflight'))
    release()
    await page.waitForTimeout(100)
    assert.ok(await page.getByRole('button', { name: 'Run', exact: true }).isDisabled())
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await page.waitForResponse((r) => r.url().includes('/preflight') && r.status() === 503)
    assert.ok(await page.getByRole('button', { name: 'Run', exact: true }).isDisabled())
    await page.getByRole('button', { name: '모델 다시 확인' }).click()
    await page.waitForFunction(() => ![...document.querySelectorAll('button')].find((b) => b.textContent === 'Run').disabled)
  } finally { await browser.close() }
})
