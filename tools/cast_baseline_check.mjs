// Normal scratch app on 8765 and Vite on 5173; a visible browser, no mocked routes or paid providers.
// Edits the male baseline in the cast header, draws a candidate and a same-seed redraw, and reads
// each finished image's stored prompt in the gallery drawer.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const out = new URL('../artifacts/cast-baseline-prompt/results/live/', import.meta.url)
await mkdir(out, { recursive: true })
const disk = (name) => new URL(name, out).pathname.replace(/^\/(\w:)/, '$1')
const BASELINE = 'faceless male, solo, full body, standing, white background'
const report = { title: `Cast baseline ${Date.now()}`, pageErrors: [], prompts: {} }
// A maximized window with no emulated viewport: the layout is checked at the size the person sees.
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
try {
  const page = await browser.newPage({ viewport: null })
  page.on('pageerror', (e) => report.pageErrors.push(e.message))
  const api = async (path) => {
    const r = await page.request.get(`http://127.0.0.1:8765${path}`)
    assert.ok(r.ok(), `GET ${path}: ${r.status()}`)
    return r.json()
  }
  const waitJob = async (job) => {
    const end = Date.now() + 15 * 60_000
    let row
    while (Date.now() < end && !['done', 'failed', 'cancelled'].includes((row = await api(`/jobs/${job}`)).status)) await page.waitForTimeout(1000)
    assert.equal(row.status, 'done', row.error ?? 'job timeout')
    return JSON.parse(row.request_json).prompt
  }
  const nav = (name) => page.getByRole('button', { name, exact: true }).first().click()
  const openEpisode = async () => {
    await nav('만화')
    await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  }
  // The drawer lists the stored request; its prompt row must carry the baseline verbatim.
  const drawer = async (artifact, name) => {
    await nav('갤러리')
    await page.getByRole('button', { name: `그림 ${artifact} 열기` }).click()
    const sheet = page.getByRole('complementary', { name: `그림 #${artifact}` })
    const row = sheet.locator('dl > div').filter({ has: page.locator('dt', { hasText: /^프롬프트$/ }) })
    const shown = await row.locator('dd').innerText()
    await row.scrollIntoViewIfNeeded()
    await sheet.screenshot({ path: disk(`${name}-drawer.png`) })
    await page.keyboard.press('Escape')
    return shown
  }

  await page.goto('http://localhost:5173')
  await nav('만화')
  await page.getByRole('textbox', { name: '제목', exact: true }).fill(report.title)
  await page.getByRole('spinbutton', { name: '쪽 수 (1–16)', exact: true }).fill('1')
  const created = page.waitForResponse((r) => r.url().endsWith('/comics') && r.request().method() === 'POST')
  await page.getByRole('button', { name: '새 에피소드', exact: true }).click()
  const ep = await (await created).json()
  report.episode = ep.id
  const header = page.locator('section[aria-label="등장인물"]')
  const male = header.getByRole('textbox', { name: '남 기본 프롬프트', exact: true })
  const female = header.getByRole('textbox', { name: '여 기본 프롬프트', exact: true })
  report.defaults = [await male.inputValue(), await female.inputValue()]
  assert.deepEqual(report.defaults, [ep.settings.male_baseline, ep.settings.female_baseline])
  await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
  const card = page.getByRole('article', { name: '인물 1', exact: true })
  await card.waitFor()
  await male.fill(BASELINE)
  await header.screenshot({ path: disk('header.png') })
  report.header = await header.evaluate((el) => [...el.querySelectorAll('input:not([type=number])')].slice(0, 2)
    .map((i) => ({ label: i.getAttribute('aria-label'), width: i.getBoundingClientRect().width, height: i.getBoundingClientRect().height, font: getComputedStyle(i).fontSize })))
  report.window = await page.evaluate(() => ({ inner: innerWidth, screen: screen.availWidth, document: document.documentElement.scrollWidth }))
  assert.equal(report.window.document, report.window.inner)
  assert.ok(report.window.inner >= report.window.screen - 32, 'window is not maximized')

  await card.getByRole('textbox', { name: '인물 1 이름' }).fill(report.title)
  const generated = page.waitForResponse((r) => r.url().endsWith('/generate') && r.request().method() === 'POST')
  await card.getByRole('button', { name: '후보 뽑기' }).click()
  const g = await generated
  assert.ok(g.ok(), await g.text())
  const candidate = (await g.json()).cast[0].candidates[0]
  report.prompts.candidate = await waitJob(candidate.job_id)
  assert.ok(report.prompts.candidate.startsWith(`1boy, male focus, ${BASELINE}, `), report.prompts.candidate)
  assert.equal((await api(`/comics/${ep.id}`)).settings.male_baseline, BASELINE)
  await card.getByRole('button', { name: '후보 1 선택' }).waitFor()
  await page.waitForFunction(async (id) => (await (await fetch(`http://127.0.0.1:8765/comics/${id}`)).json()).cast[0].candidates[0].artifact_id != null, ep.id)
  const first = (await api(`/comics/${ep.id}`)).cast[0].candidates[0]
  report.drawer = { candidate: await drawer(first.artifact_id, 'candidate') }
  assert.equal(report.drawer.candidate, report.prompts.candidate)

  await openEpisode()
  await card.getByRole('button', { name: '후보 1 선택' }).click()
  await card.getByRole('img', { name: '고른 인물' }).waitFor()
  await card.getByRole('textbox', { name: '머리 태그', exact: true }).fill('silver hair, short hair')
  const redrawn = page.waitForResponse((r) => r.url().endsWith('/redraw') && r.request().method() === 'POST')
  await card.getByRole('button', { name: '같은 시드로 다시 그리기' }).click()
  const rr = await redrawn
  assert.ok(rr.ok(), await rr.text())
  const redraw = (await rr.json()).cast[0].redraws.at(-1)
  assert.equal(redraw.seed, first.seed)
  report.prompts.redraw = await waitJob(redraw.job_id)
  assert.ok(report.prompts.redraw.startsWith(`1boy, male focus, ${BASELINE}, `), report.prompts.redraw)
  await page.waitForFunction(async (id) => (await (await fetch(`http://127.0.0.1:8765/comics/${id}`)).json()).cast[0].redraws.at(-1)?.retagged, ep.id, { timeout: 60000 })
  const done = (await api(`/comics/${ep.id}`)).cast[0].redraws.at(-1)
  report.drawer.redraw = await drawer(done.artifact_id, 'redraw')
  assert.equal(report.drawer.redraw, report.prompts.redraw)
  assert.deepEqual(report.pageErrors, [])
  console.log(`PASS: ${ep.id}; candidate and same-seed redraw prompts carry the edited male baseline, shown in the drawer`)
} finally {
  await browser.close()
  await writeFile(new URL('report.json', out), JSON.stringify(report, null, 2) + '\n')
}
