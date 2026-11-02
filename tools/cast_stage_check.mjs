// Normal scratch app on 8765 and Vite on 5173; no mocked routes or paid providers.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile, writeFile } from 'node:fs/promises'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const out = new URL('../artifacts/cast-stage/results/live/', import.meta.url)
await mkdir(out, { recursive: true })
const disk = (name) => new URL(name, out).pathname.replace(/^\/(\w:)/, '$1')
const browser = await chromium.launch({ headless: false })
const resume = process.argv.includes('--resume')
const report = resume ? JSON.parse(await readFile(new URL('report.json', out), 'utf8')) : { title: `Cast stage ${Date.now()}`, pageErrors: [], measurements: [], candidates: [], timings: [] }
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } })
  page.on('pageerror', (e) => report.pageErrors.push(e.message))
  const api = async (path) => {
    const r = await page.request.get(`http://127.0.0.1:8765${path}`)
    assert.ok(r.ok(), `GET ${path}: ${r.status()}`)
    return r.json()
  }
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '만화', exact: true }).click()
  let ep
  if (resume) {
    ep = await api(`/comics/${report.episode}`)
    await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  } else {
  await page.getByRole('textbox', { name: '제목', exact: true }).fill(report.title)
  await page.getByRole('spinbutton', { name: '쪽 수 (1–16)', exact: true }).fill('1')
  const created = page.waitForResponse((r) => r.url().endsWith('/comics') && r.request().method() === 'POST')
  await page.getByRole('button', { name: '새 에피소드', exact: true }).click()
  ep = await (await created).json()
  report.episode = ep.id
  }
  const read = () => api(`/comics/${ep.id}`)
  const details = page.locator('details[aria-label="세부 설정"]')
  if (!resume) {
  await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
  await page.getByRole('article', { name: '인물 1', exact: true }).waitFor()
  await page.getByRole('spinbutton', { name: '여 인원' }).fill('1')
  await page.getByRole('article', { name: '인물 2', exact: true }).waitFor()
  assert.equal(await page.getByText('외모', { exact: true }).count(), 0)
  await details.locator(':scope > summary').click()
  const episodeSettings = details.locator('details').filter({ has: page.locator('summary', { hasText: /^에피소드$/ }) })
  await episodeSettings.locator(':scope > summary').click()
  await page.getByRole('textbox', { name: '화풍 태그', exact: true }).fill('watercolor, soft pastel colors')
  await details.locator(':scope > summary').click()
  const waitJob = async (job) => {
    const end = Date.now() + 15 * 60_000
    let row
    while (Date.now() < end) {
      row = await api(`/jobs/${job}`)
      if (['done', 'failed', 'cancelled'].includes(row.status)) break
      await page.waitForTimeout(1000)
    }
    assert.equal(row.status, 'done', row.error ?? 'job timeout')
    report.timings.push({ job, ...row.timings })
  }
  for (let index = 0; index < 2; index++) {
    const card = page.getByRole('article', { name: `인물 ${index + 1}`, exact: true })
    await card.getByRole('textbox', { name: `인물 ${index + 1} 이름` }).fill(`${report.title} ${index + 1}`)
    await card.getByRole('spinbutton', { name: `인물 ${index + 1} 후보 수` }).fill(index === 0 ? '2' : '1')
    const generated = page.waitForResponse((r) => r.url().endsWith('/generate') && r.request().method() === 'POST')
    await card.getByRole('button', { name: '후보 뽑기' }).click()
    const r = await generated
    assert.ok(r.ok(), await r.text())
    const queued = await r.json()
    for (const c of queued.cast[index].candidates) await waitJob(c.job_id)
    const current = await read()
    report.candidates.push(...current.cast[index].candidates)
    for (const c of current.cast[index].candidates) {
      const request = JSON.parse((await api(`/jobs/${c.job_id}`)).request_json)
      assert.ok(request.prompt.startsWith('watercolor, soft pastel colors'))
    }
    await card.getByRole('button', { name: '후보 1 선택' }).click()
    await card.getByRole('img', { name: '고른 인물' }).waitFor()
    if (index === 0) {
      report.before = (await read()).cast[0]
      await card.screenshot({ path: disk('before.png') })
      const outfit = card.getByRole('textbox', { name: '옷 태그', exact: true })
      await outfit.fill('red jacket, white shirt')
      const redrawn = page.waitForResponse((r) => r.url().endsWith('/redraw') && r.request().method() === 'POST')
      await card.getByRole('button', { name: '같은 시드로 다시 그리기' }).click()
      const response = await redrawn
      assert.ok(response.ok(), await response.text())
      const redraw = (await response.json()).cast[0].redraws.at(-1)
      await waitJob(redraw.job_id)
      await page.waitForFunction(async (id) => {
        const e = await (await fetch(`http://127.0.0.1:8765/comics/${id}`)).json()
        return e.cast[0].redraws.at(-1)?.retagged
      }, ep.id, { timeout: 30000 })
      report.after = (await read()).cast[0]
      const original = report.before.candidates.find((c) => c.id === report.before.chosen_id)
      const adjusted = report.after.candidates.find((c) => c.id === report.after.chosen_id)
      assert.equal(original.seed, adjusted.seed)
      assert.notEqual(original.artifact_id, adjusted.artifact_id)
      await card.screenshot({ path: disk('after.png') })
    }
    const saved = page.waitForResponse((r) => r.url().endsWith('/characters') && r.request().method() === 'POST')
    await card.getByRole('button', { name: '시트로 저장' }).click()
    const response = await saved
    assert.ok(response.ok(), await response.text())
    await card.getByText(/주연으로 연결됨/).waitFor()
  }
  }
  let current = await read()
  const sheets = await api('/characters')
  for (const slot of current.cast) {
    const selected = slot.candidates.find((c) => c.id === slot.chosen_id)
    assert.equal(sheets.find((s) => s.id === slot.sheet_id).references[0], selected.artifact_id)
  }
  // Reopen the same episode through the list; both cast slots and sheets must persist.
  await page.getByRole('button', { name: '만화', exact: true }).last().click()
  await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  await page.getByText(/주연으로 연결됨/).first().waitFor()
  assert.equal(await page.getByText(/주연으로 연결됨/).count(), 2)
  for (const width of [1440, 400]) {
    await page.setViewportSize({ width, height: 1100 })
    report.measurements.push(await page.locator('section[aria-label="등장인물"]').evaluate((el) => {
      const inputs = [...el.querySelectorAll('input')].map((i) => ({ label: i.getAttribute('aria-label'), width: i.getBoundingClientRect().width, font: getComputedStyle(i).fontSize, lineHeight: getComputedStyle(i).lineHeight }))
      const cards = [...el.querySelectorAll('article')].map((c) => ({ width: c.getBoundingClientRect().width, padding: getComputedStyle(c).padding, gap: getComputedStyle(c).gap }))
      const context = document.createElement('canvas').getContext('2d')
      const rgb = (color) => { context.fillStyle = color; context.fillRect(0, 0, 1, 1); return [...context.getImageData(0, 0, 1, 1).data].slice(0, 3) }
      const lum = (color) => rgb(color).map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }).reduce((v, x, i) => v + x * [0.2126, 0.7152, 0.0722][i], 0)
      const label = el.querySelector('article label'), card = el.querySelector('article')
      const foreground = getComputedStyle(label).color, background = getComputedStyle(card).backgroundColor
      const a = lum(foreground), b = lum(background)
      return { viewport: innerWidth, document: document.documentElement.scrollWidth, scroll: el.scrollWidth, width: el.getBoundingClientRect().width, inputs, cards,
        labels: { foreground, background, contrast: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) } }
    }))
    await page.screenshot({ path: disk(`width-${width}.png`) })
    assert.equal(report.measurements.at(-1).document, width)
    assert.ok(report.measurements.at(-1).scroll <= Math.ceil(report.measurements.at(-1).width))
    assert.ok(report.measurements.at(-1).labels.contrast >= 4.5)
  }
  await page.setViewportSize({ width: 1440, height: 1100 })
  await page.getByRole('textbox', { name: '상황', exact: true }).fill('Two adult friends meet in a quiet cafe and return a lost book.')
  await details.locator(':scope > summary').click()
  const script = details.locator('details').filter({ has: page.locator('summary', { hasText: /^대본$/ }) })
  await script.locator(':scope > summary').click()
  await page.getByRole('combobox', { name: '쓰는 모델', exact: true }).click()
  await page.getByRole('option', { name: '로컬 (이 PC 안에서)', exact: true }).click()
  await details.locator(':scope > summary').click()
  const runButton = page.getByRole('button', { name: '끝까지 실행', exact: true })
  await runButton.waitFor()
  await page.waitForFunction(() => ![...document.querySelectorAll('button')].find((b) => b.textContent.trim() === '끝까지 실행')?.disabled)
  const started = page.waitForResponse((r) => r.url().endsWith('/run-to-end') && r.request().method() === 'POST')
  await runButton.click()
  const response = await started
  assert.ok(response.ok(), await response.text())
  report.run = await response.json()
  assert.equal(report.run.status, 'running')
  // The acceptance asks that Run to end starts. Stop at local script work before any layout call.
  const cancelled = page.waitForResponse((r) => r.url().endsWith('/cancel') && r.request().method() === 'POST')
  await page.getByRole('region', { name: '끝까지 실행', exact: true }).getByRole('button', { name: '취소', exact: true }).click()
  assert.ok((await cancelled).ok())
  current = await read()
  report.finalCast = current.cast
  assert.equal(current.run.input.provider, 'local')
  assert.deepEqual(current.run.input.lead_ids, current.cast.map((s) => s.sheet_id))
  assert.ok(!current.run.attention.some((a) => a.message.includes('인물을 하나 이상')))
  const stopDeadline = Date.now() + 180_000
  while (current.run.status === 'running' && Date.now() < stopDeadline) {
    await page.waitForTimeout(1000)
    current = await read()
  }
  assert.equal(current.run.status, 'cancelled')
  report.finalRun = current.run
  assert.deepEqual(report.pageErrors, [])
  await writeFile(new URL('report.json', out), JSON.stringify(report, null, 2) + '\n')
  console.log(`PASS: ${ep.id}; two persisted slots, three candidates, one same-seed redraw and re-tag, two sheets, local run started then cancelled`)
} finally {
  // Keep a failed check bounded at script work too; never leave a run advancing into hosted layout.
  if (report.episode) {
    const ep = await (await fetch(`http://127.0.0.1:8765/comics/${report.episode}`)).json()
    if (ep.run?.status === 'running') await fetch(`http://127.0.0.1:8765/comics/${report.episode}/runs/${ep.run.id}/cancel`, { method: 'POST' })
  }
  await browser.close()
  await writeFile(new URL('report.json', out), JSON.stringify(report, null, 2) + '\n')
}
