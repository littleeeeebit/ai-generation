// Controls the real Studio WebView; only this agent-created episode may be read.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const out = new URL('../artifacts/moss-readiness/results/', import.meta.url)
const owned = JSON.parse(await readFile(new URL('normal-agent-episode.json', out), 'utf8'))
const active = JSON.parse(await readFile(new URL('normal-active-backend.json', out), 'utf8'))
const base = `http://127.0.0.1:${active.port}`
const report = { episode: owned.id, backend: active, steps: [], jobs: [], saved: [], pageErrors: [] }
const step = async (name, values = {}) => {
  report.steps.push({ name, ...values })
  await writeFile(new URL('normal-desktop-report.json', out), JSON.stringify(report, null, 2) + '\n')
  console.log(name)
}
const browser = await chromium.connectOverCDP('http://127.0.0.1:9222')
const [context] = browser.contexts()
const pages = context.pages()
assert.equal(pages.length, 1, 'exactly one normal Studio WebView must be present')
const [page] = pages
assert.ok(page.url() === 'http://localhost:5173/' || page.url() === 'chrome-error://chromewebdata/' || page.url().startsWith('http://localhost:5173/tests/normal-moss.html?episode='))
await page.goto(`http://localhost:5173/tests/normal-moss.html?episode=${owned.id}`)
await page.getByText('Agent-owned normal-app verification', { exact: true }).waitFor()
const marker = await page.evaluate(() => window.normalMossEvidence && ({ id: window.normalMossEvidence.id, backend: window.normalMossEvidence.backend }))
assert.deepEqual(marker, { id: owned.id, backend: base }, 'do not inspect a view outside the agent-owned editor')
page.on('pageerror', (e) => report.pageErrors.push(e.message))
const api = async (suffix = '') => {
  assert.ok(suffix === '' || /^\/jobs\/\d+$/.test(suffix))
  const r = await page.request.get(`${base}${suffix || `/comics/${owned.id}`}`)
  assert.ok(r.ok())
  return r.json()
}
const wait = async (fn, ms = 60_000) => {
  const end = Date.now() + ms
  while (Date.now() < end) { const r = await fn(); if (r) return r; await page.waitForTimeout(500) }
  throw new Error('verification state timed out')
}
const clickReply = async (button, suffix) => {
  const response = page.waitForResponse((r) => r.url().endsWith(suffix) && r.request().method() === 'POST')
  await button.click()
  const r = await response
  assert.ok(r.ok(), await r.text())
  return r.json()
}
const details = page.locator('details[aria-label="세부 설정"]')
const choose = async (name) => {
  if (!(await details.getAttribute('open'))) await details.locator(':scope > summary').click()
  const settings = details.locator('details').filter({ has: page.locator('summary', { hasText: /^에피소드$/ }) })
  if ((await settings.getAttribute('open')) === null) await settings.locator(':scope > summary').click()
  await page.getByRole('group', { name: '렌더러', exact: true }).getByRole('button', { name, exact: true }).click()
  await details.locator(':scope > summary').click()
}
const latestPreflight = async () => {
  let ep = await api()
  const r = await page.request.post(`${base}/comics/${owned.id}/run-to-end/preflight`, { data: {
    formats: ['png'], input: { situation: 'An adult courier returns a lost key in a sunlit park.', page_count: 1, lead_ids: ep.cast.filter((s) => s.sheet_id).map((s) => s.sheet_id) },
  } })
  assert.ok(r.ok())
  return r.json()
}
const slotBlockers = (p) => p.blocking.filter((b) => /인물 \d|시트로 저장|후보를 고르고/.test(b))
await page.getByText('Agent-owned normal-app verification', { exact: true }).waitFor()
assert.ok(await page.evaluate(() => '__TAURI_INTERNALS__' in window), 'must be the native desktop host')
await choose('MOSS + CharRef')
const dependency = page.getByRole('region', { name: 'MOSS 모델 준비', exact: true })
await wait(async () => (await dependency.getByRole('heading').innerText()).includes('준비됨'))
const refreshed = page.waitForResponse((r) => r.url() === `${base}/comic-dependencies`)
await dependency.getByRole('button', { name: '모델 다시 확인' }).click()
const ready = await (await refreshed).json()
assert.equal(ready.instance_id, active.instance_id)
assert.equal(ready.ready, true)
assert.equal(ready.models_directory, active.models_directory)
await step('normal desktop Recheck reports the real backend and model directory', { readiness: ready })
await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
await page.getByRole('article', { name: '인물 1', exact: true }).waitFor()
await page.getByRole('spinbutton', { name: '여 인원' }).fill('1')
await page.getByRole('article', { name: '인물 2', exact: true }).waitFor()
await page.getByRole('textbox', { name: '상황', exact: true }).fill('An adult courier returns a lost key in a sunlit park.')
assert.match(slotBlockers(await latestPreflight()).join(' '), /인물 1.*인물 2/)
for (let i = 0; i < 2; i++) {
  if (i === 1) await choose('MOSS 페이지')
  const card = page.getByRole('article', { name: `인물 ${i + 1}`, exact: true })
  await card.getByRole('textbox', { name: `인물 ${i + 1} 이름` }).fill(`Agent MOSS ${owned.id.slice(0, 8)} lead ${i + 1}`)
  const sent = await clickReply(card.getByRole('button', { name: '후보 뽑기', exact: true }), '/generate')
  const jobId = sent.cast[i].candidates[0].job_id
  const job = await wait(async () => { const j = await api(`/jobs/${jobId}`); return ['done', 'failed', 'cancelled'].includes(j.status) && j }, 20 * 60_000)
  assert.equal(job.status, 'done', job.error)
  assert.equal(job.pipeline, 't2i.moss')
  assert.equal(JSON.parse(job.request_json).variant, 'base')
  report.jobs.push({ id: job.id, timings: job.timings })
  await step(`normal desktop real MOSS candidate ${i + 1} completed`)
  await wait(async () => !(await card.getByRole('button', { name: '후보 1 선택', exact: true }).isDisabled()))
  await clickReply(card.getByRole('button', { name: '후보 1 선택', exact: true }), '/pick')
  await card.getByRole('img', { name: '고른 인물', exact: true }).waitFor()
  const selected = slotBlockers(await latestPreflight()).join(' ')
  assert.ok(selected.includes(`인물 ${i + 1}`) && selected.includes('시트로 저장'))
  const sheet = await clickReply(card.getByRole('button', { name: '시트로 저장', exact: true }), '/characters')
  await card.getByText(/주연으로 연결됨/).waitFor()
  const ep = await api(), candidate = ep.cast[i].candidates.find((c) => c.id === ep.cast[i].chosen_id)
  assert.equal(ep.cast[i].sheet_id, sheet.id)
  assert.deepEqual(sheet.references, [candidate.artifact_id])
  report.saved.push({ slot: ep.cast[i].id, sheet: sheet.id, reference: candidate.artifact_id })
  const blockers = slotBlockers(await latestPreflight()).join(' ')
  assert.ok(!blockers.includes(`인물 ${i + 1}`))
  if (i === 0) assert.ok(blockers.includes('인물 2'))
  else assert.equal(blockers, '')
  await step(`normal desktop sheet ${i + 1} save clears only its slot blocker`, { blockers })
}
await page.getByRole('button', { name: 'Reopen verification episode', exact: true }).click()
await wait(async () => (await page.getByText(/주연으로 연결됨/).count()) === 2)
assert.deepEqual((await api()).cast.map((s) => s.sheet_id), report.saved.map((s) => s.sheet))
await dependency.getByRole('button', { name: '모델 다시 확인' }).click()
await wait(async () => (await dependency.getByRole('heading').innerText()).includes('준비됨'))
const pf = await latestPreflight()
assert.equal(slotBlockers(pf).length, 0)
assert.ok(!pf.blocking.some((b) => b.includes('인물을 하나 이상')))
await page.screenshot({ path: fileURLToPath(new URL('normal-desktop-saved.png', out)), fullPage: true })
report.transport = await page.evaluate(() => window.normalMossEvidence)
assert.deepEqual(report.transport.blocked, [])
assert.deepEqual(report.pageErrors, [])
await step('PASS: normal native app readiness refresh and two durable sheet saves verified by agent', { remainingBlockers: pf.blocking })
// Keep the desktop on its agent-owned view when the ordinary entry point is restored.
await page.goto(`http://localhost:5173/tests/normal-moss.html?episode=${owned.id}`)
await page.getByText('Agent-owned normal-app verification', { exact: true }).waitFor()
await browser.close()
