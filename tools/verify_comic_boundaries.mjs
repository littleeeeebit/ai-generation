// Deterministic scratch pages, operated and downloaded through the production editor.
import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const root = process.env.DIALOGUE_VERIFICATION_RESULTS
assert(root, 'An owned attempt directory is required')
const api = async (path, method = 'GET', body) => {
  const response = await fetch(`http://127.0.0.1:10765${path}`, { method,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) })
  assert(response.ok, `${method} ${path}: ${response.status}`)
  return response.json()
}
assert.equal((await api('/comics')).length, 0, 'Only an empty disposable store may be seeded')
const browser = await chromium.launch({ headless: false })
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 }, acceptDownloads: true })
const errors = [], clicks = [], requests = [], rows = []
page.on('pageerror', error => errors.push(error.message))
page.on('response', response => {
  if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`)
  if (response.url().startsWith('http://127.0.0.1:10765/')) requests.push({ method: response.request().method(), url: response.url(), status: response.status() })
})
const click = async (target, label) => { await target.click(); clicks.push(label) }
let buildHead
try {
  for (const route of ['composition', 'frame-redraw', 'assembled']) {
    let ep = await api('/comics', 'POST', { title: `Boundary verification ${route}`, page_count: 1 })
    const template = ep.pages[0].panels[0]
    const boxes = route === 'assembled' ? [[.09, .07, .91, .24], [.09, .36, .82, .24], [.09, .65, .82, .28]]
      : route === 'frame-redraw' ? [[.09, 0, .82, .93]] : [[.06, .05, .88, .9]]
    ep.pages[0].panels = boxes.map(([x, y, w, h], order) => ({ ...structuredClone(template), id: randomUUID(), order,
      polygon: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], prompt: `empty street, sunlight, boundary-${route}`, lines: [] }))
    if (route === 'composition') ep.pages[0].panels[0].border.enabled = false
    if (route === 'frame-redraw') ep.pages[0].panels[0].bleed_edges = ['top']
    if (route === 'assembled') {
      ep.pages[0].panels[0].bleed_edges = ['right']
      ep.pages[0].panels[1].border.enabled = false
    }
    ep.pages[0].bubbles = []
    ep = await api(`/comics/${ep.id}`, 'PATCH', { expected_revision: ep.revision, pages: ep.pages })
    rows.push({ route, id: ep.id, requested: structuredClone(ep.pages[0]) })
    await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
    const marker = await page.locator('meta[name="verification-head"]').getAttribute('content')
    assert.equal(marker, process.env.WIKI_VERIFICATION_HEAD)
    buildHead = marker
    await click(page.getByRole('button', { name: '만화', exact: true }), 'Comics')
    await click(page.getByText(ep.title, { exact: true }).first(), `Open ${route}`)
    const canvas = page.locator('.konvajs-content canvas').first()
    await canvas.waitFor()
    const bounds = await canvas.boundingBox()
    const [x, y, w, h] = boxes[0]
    await canvas.click({ position: { x: (x + w / 2) * bounds.width, y: (y + h / 2) * bounds.height } })
    clicks.push('Select first panel')
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith(`/comics/${ep.id}/runs`) && r.request().method() === 'POST'),
      click(page.getByRole('button', { name: '그리기', exact: true }), `Draw ${route}`),
    ])
    assert.equal(response.status(), 202)
    const ticket = await response.json()
    const deadline = Date.now() + 150000
    let job
    do {
      job = await api(`/jobs/${ticket.job_id}`)
      if (['done', 'failed', 'cancelled'].includes(job.status)) break
      assert(Date.now() < deadline, `${route} exceeded the bounded wait`)
      await new Promise(resolve => setTimeout(resolve, 250))
    } while (true)
    assert.equal(job.status, 'done', job.error)
    ep = await api(`/comics/${ep.id}`)
    if (ep.pages[0].panels.some(p => !p.image_id)) {
      assert(Object.values(ep.panels).some(p => p.snapshot?.hybrid?.review?.includes('perimeter artwork is unclassified')),
        'Ambiguous unclassified artwork must pause before cuts')
      const [correction] = await Promise.all([
        page.waitForEvent('popup'),
        click(page.getByRole('link', { name: /Anima.*#/ }), `Inspect ${route} correction before marking`),
      ])
      await correction.waitForLoadState('load')
      await correction.screenshot({ path: `${root}/${route}-unclassified-source.png` })
      await correction.close()
      for (const [index, panel] of ep.pages[0].panels.entries()) {
        const [px, py, pw, ph] = boxes[index]
        await canvas.click({ position: { x: (px + pw / 2) * bounds.width, y: (py + ph / 2) * bounds.height } })
        const intent = route.startsWith('scene-') ? 'scene' : 'raster'
        await page.getByLabel('Perimeter artwork', { exact: true }).selectOption(intent)
        clicks.push(`Mark ${route} panel ${panel.order + 1}: ${intent}`)
      }
      const [resumed] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith(`/comics/${ep.id}/runs`) && r.request().method() === 'POST'),
        click(page.getByRole('button', { name: '저장한 단계부터 검사·처리', exact: true }), `Process marked ${route} from saved stages`),
      ])
      assert.equal(resumed.status(), 202)
      const retry = await resumed.json()
      const retryDeadline = Date.now() + 150000
      do {
        job = await api(`/jobs/${retry.job_id}`)
        if (['done', 'failed', 'cancelled'].includes(job.status)) break
        assert(Date.now() < retryDeadline, `${route} saved-stage processing exceeded the bounded wait`)
        await new Promise(resolve => setTimeout(resolve, 250))
      } while (true)
      assert.equal(job.status, 'done', job.error)
      ep = await api(`/comics/${ep.id}`)
      for (const panel of ep.pages[0].panels) {
        assert.equal(panel.edge_intent, route.startsWith('scene-') ? 'scene' : 'raster')
        assert.equal(panel.edge_source, ep.panels[panel.id].snapshot.hybrid.composite)
      }
    }
    assert(ep.pages[0].panels.every(p => p.image_id), 'Every panel has artwork')
    await page.goto('about:blank')
    const previewReady = page.waitForResponse(r => r.url().endsWith('/preview') && r.request().method() === 'POST'
      && r.request().postDataJSON()?.page?.id === ep.pages[0].id && r.status() === 200).then(response => response.json())
    await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
    await click(page.getByRole('button', { name: '만화', exact: true }), 'Comics after reload')
    await click(page.getByText(ep.title, { exact: true }).first(), `Reopen ${route}`)
    const preview = await previewReady
    assert(preview.svg.includes('data:image/png;base64'), 'Preview embeds generated artwork')
    await writeFile(`${root}/${route}.svg`, preview.svg)
    await page.waitForFunction(() => {
      const canvas = document.querySelector('.konvajs-content canvas')
      if (!canvas) return false
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
      let colored = 0
      for (let i = 0; i < pixels.length; i += 4) if (Math.max(pixels[i], pixels[i + 1], pixels[i + 2]) < 220) colored++
      return colored > 1000
    })
    await page.locator('.konvajs-content canvas').first().screenshot({ path: `${root}/${route}-preview.png` })
    await click(page.getByRole('tab', { name: '이 쪽', exact: true }), 'Page tab')
    await click(page.locator('summary').filter({ hasText: /^고급$/ }), 'Advanced')
    const section = page.getByRole('region', { name: '내보내기', exact: true }).last()
    const [download] = await Promise.all([
      page.waitForEvent('download', { timeout: 60000 }),
      click(section.getByRole('button', { name: 'PNG 내보내기', exact: true }), `Export ${route} PNG`),
    ])
    await download.saveAs(`${root}/${route}.png`)
    assert.equal(await download.failure(), null)
    await page.screenshot({ path: `${root}/${route}-editor.png`, fullPage: true })
  }
  assert.deepEqual(errors, [])
  await writeFile(`${root}/boundary-pages.json`, JSON.stringify(rows, null, 2))
  await writeFile(`${root}/browser-boundaries.json`, JSON.stringify({ clicks, errors, requests, buildHead }, null, 2))
} catch (error) {
  await page.screenshot({ path: `${root}/boundaries-failure.png`, fullPage: true }).catch(() => {})
  console.error((await page.locator('body').innerText()).slice(-6000))
  throw error
} finally {
  await browser.close()
}
