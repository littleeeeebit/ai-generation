// Real browser recovery against an isolated backend on 8765; no provider calls or fake renders.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile, rename, writeFile, unlink } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const mode = process.argv[2] ?? 'moss'
assert.ok(['moss', 'moss_page'].includes(mode))
const root = new URL('../artifacts/moss-readiness/', import.meta.url)
const out = new URL(`results/${mode}/`, root)
const data = new URL(mode === 'moss' ? 'data/' : 'data-page/', root)
const dest = new URL('models/loras/moss_image_charref_v2.safetensors', data)
await mkdir(out, { recursive: true })
const resume = process.argv.includes('--resume')
const report = resume ? JSON.parse(await readFile(new URL('report.json', out), 'utf8'))
  : { mode, title: `MOSS recovery ${mode} ${Date.now()}`, pageErrors: [], steps: [], jobs: [], exports: [], measurements: [] }
const step = async (name, values = {}) => {
  report.steps.push({ name, at: new Date().toISOString(), ...values })
  await writeFile(new URL('report.json', out), JSON.stringify(report, null, 2) + '\n')
  console.log(name)
}
const browser = await chromium.launch({ headless: false })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, acceptDownloads: true })
  page.on('pageerror', (e) => report.pageErrors.push(e.message))
  page.on('request', (r) => {
    assert.ok(!/generativelanguage|api.deepseek|typesafe/.test(r.url()), 'paid provider request')
  })
  const api = async (path, method = 'GET', body) => {
    const r = await page.request.fetch(`http://127.0.0.1:8765${path}`, { method, data: body })
    assert.ok(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`)
    return r.json()
  }
  const waitUntil = async (fn, timeout = 60_000) => {
    const end = Date.now() + timeout
    while (Date.now() < end) {
      const value = await fn()
      if (value) return value
      await page.waitForTimeout(500)
    }
    throw new Error('state did not arrive before timeout')
  }
  const clickReply = async (locator, suffix) => {
    const response = page.waitForResponse((r) => r.url().endsWith(suffix) && r.request().method() === 'POST')
    await locator.click()
    const r = await response
    assert.ok(r.ok(), await r.text())
    return r.json()
  }
  const waitJob = async (id) => {
    const job = await waitUntil(async () => {
      const j = await api(`/jobs/${id}`)
      return ['done', 'failed', 'cancelled'].includes(j.status) && j
    }, 15 * 60_000)
    assert.equal(job.status, 'done', job.error)
    const request = JSON.parse(job.request_json)
    const image = request.image ?? request
    assert.equal(image.variant, 'base')
    if (job.pipeline === 'comic.render') assert.equal(request.renderer, 'moss')
    if (job.pipeline.startsWith('comic.')) {
      const slot = (await read()).cast[0]
      assert.equal(image.reference, slot.candidates.find((c) => c.id === slot.chosen_id).artifact_id)
    } else assert.equal(job.pipeline, 't2i.moss')
    report.jobs.push({ id, pipeline: job.pipeline, timings: job.timings })
    await step(`GPU job ${id} done`, { pipeline: job.pipeline })
  }
  // Check the nonsecret destination before opening any gallery or episode screen.
  const backend = await api('/comic-dependencies')
  assert.equal(backend.models_directory, fileURLToPath(new URL('models', data)))
  report.backend = { instance_id: backend.instance_id, models_directory: backend.models_directory }
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '만화', exact: true }).click()
  let created
  if (resume) {
    created = await api(`/comics/${report.episode}`)
    await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  } else {
  await page.getByRole('textbox', { name: '제목', exact: true }).fill(report.title)
  await page.getByRole('spinbutton', { name: '쪽 수 (1–16)', exact: true }).fill('1')
  created = await clickReply(page.getByRole('button', { name: '새 에피소드', exact: true }), '/comics')
  report.episode = created.id
  }
  const read = () => api(`/comics/${created.id}`)
  const details = page.locator('details[aria-label="세부 설정"]')
  const panel = page.getByRole('region', { name: 'MOSS 모델 준비', exact: true })
  const card = page.getByRole('article', { name: '인물 1', exact: true })
  let current
  if (!resume) {
  await details.locator(':scope > summary').click()
  const settings = details.locator('details').filter({ has: page.locator('summary', { hasText: /^에피소드$/ }) })
  await settings.locator(':scope > summary').click()
  await page.getByRole('group', { name: '렌더러', exact: true }).getByRole('button', { name: mode === 'moss' ? 'MOSS + CharRef' : 'MOSS 페이지', exact: true }).click()
  await details.locator(':scope > summary').click()
  await panel.getByRole('button', { name: 'CharRef 설치', exact: true }).waitFor()
  await page.getByRole('spinbutton', { name: '여 인원' }).fill('1')
  await card.waitFor()
  await card.getByRole('textbox', { name: '인물 1 이름' }).fill(`Recovery ${mode}`)
  assert.ok(await card.getByRole('button', { name: '후보 뽑기' }).isDisabled())
  assert.ok(await page.getByRole('button', { name: '끝까지 실행', exact: true }).isDisabled())
  const readiness = await api('/comic-dependencies')
  assert.equal(readiness.models_directory, fileURLToPath(new URL('models', data)))
  assert.equal(readiness.ready, false)
  await step('missing dependency blocks candidate and run', { readiness })
  // An agent-owned file makes the real filesystem download fail; retry removes only this fixture.
  const blocker = new URL('models/.downloads', data)
  await writeFile(blocker, 'installation failure fixture')
  await panel.getByRole('button', { name: 'CharRef 설치', exact: true }).click()
  await panel.getByRole('button', { name: 'CharRef 설치 재시도', exact: true }).waitFor({ timeout: 90_000 })
  assert.ok(await card.getByRole('button', { name: '후보 뽑기' }).isDisabled())
  await step('installation failure visible', { installation: (await api('/comic-dependencies')).installation })
  await unlink(blocker)
  await panel.getByRole('button', { name: 'CharRef 설치 재시도', exact: true }).click()
  await waitUntil(async () => (await panel.getByRole('heading').innerText()).includes('준비됨'), 10 * 60_000)
  await step('in-app installation recovered without an episode edit', { readiness: await api('/comic-dependencies') })
  const ep = await clickReply(card.getByRole('button', { name: '후보 뽑기' }), '/generate')
  await waitJob(ep.cast[0].candidates[0].job_id)
  await card.getByRole('button', { name: '후보 1 선택' }).waitFor()
  await waitUntil(async () => !(await card.getByRole('button', { name: '후보 1 선택' }).isDisabled()))
  await rename(dest, new URL('externally-removed-charref.safetensors', out))
  await panel.getByRole('button', { name: '모델 다시 확인' }).click()
  await panel.getByRole('button', { name: 'CharRef 설치', exact: true }).waitFor()
  const before = await api('/jobs')
  current = await read()
  const blocked = await page.request.post(`http://127.0.0.1:8765/comics/${created.id}/cast/${current.cast[0].id}/generate`, {
    data: { expected_revision: current.revision, request_id: crypto.randomUUID() },
  })
  assert.equal(blocked.status(), 422)
  assert.deepEqual(await api('/jobs'), before)
  assert.ok(await card.getByRole('button', { name: '후보 뽑기' }).isDisabled())
  await card.getByRole('button', { name: '후보 1 선택' }).click()
  await card.getByRole('img', { name: '고른 인물' }).waitFor()
  const pre = await api(`/comics/${created.id}/run-to-end/preflight`, 'POST', { formats: ['png'] })
  assert.ok(pre.blocking.some((b) => b.includes('moss-charref')))
  assert.ok(pre.blocking.some((b) => b.includes('시트로 저장')))
  await clickReply(card.getByRole('button', { name: '시트로 저장' }), '/characters')
  await card.getByText(/주연으로 연결됨/).waitFor()
  const savedPre = await api(`/comics/${created.id}/run-to-end/preflight`, 'POST', { formats: ['png'] })
  assert.ok(savedPre.blocking.some((b) => b.includes('moss-charref')))
  assert.ok(!savedPre.blocking.some((b) => b.includes('시트로 저장') || b.includes('후보를 고르고')))
  await step('existing candidate picked and sheet saved while dependency missing; no blocked job queued')
  await panel.getByRole('button', { name: 'CharRef 설치', exact: true }).click()
  await waitUntil(async () => (await panel.getByRole('heading').innerText()).includes('준비됨'), 10 * 60_000)
  const sheet = (await read()).cast[0].sheet_id
  await page.reload()
  // The app returns to the comic list after a full reload.
  await page.getByRole('button', { name: '만화', exact: true }).first().click()
  await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  await page.getByText(/주연으로 연결됨/).waitFor()
  assert.equal((await read()).cast[0].sheet_id, sheet)
  await step('sheet binding persists after reload')
  } else {
    await card.getByText(/주연으로 연결됨/).waitFor()
    await panel.getByRole('button', { name: '모델 다시 확인' }).click()
    await waitUntil(async () => (await panel.getByRole('heading').innerText()).includes('준비됨'))
    await step('resumed persisted sheet and readiness after an interrupted check')
  }
  // Agent-authored manual script/layout fixture. One establishing panel: no provider is called.
  current = await read()
  const sheet = current.cast[0].sheet_id
  if (!resume || !current.pages[0].panels[0].image_id) {
  const scene = crypto.randomUUID()
  const p = current.pages[0].panels[0]
  p.prompt = 'solo, adult woman, standing beside a park bench, holding a small brass key, green trees, warm afternoon sunlight, anime illustration, one scene, no inner panels'
  p.leads = [sheet]
  p.scene_id = scene
  p.shot = 'full_body'
  p.polygon = [[0.05, 0.05], [0.95, 0.05], [0.95, 0.95], [0.05, 0.95]]
  p.lines = []
  current.pages[0].bubbles = []
  const authored = await api(`/comics/${created.id}`, 'PATCH', {
    expected_revision: current.revision, pages: current.pages, scenes: [{ id: scene, lighting_tags: 'sunlight', time_tags: 'day' }],
    settings: { ...current.settings, candidates: 1, expand: null, colour_match: false, detail_faces: false, unify: { ...current.settings.unify, enabled: false } },
  })
  await writeFile(new URL('manual-fixture.json', out), JSON.stringify(authored, null, 2))
  await page.getByRole('button', { name: '만화', exact: true }).last().click()
  await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  await details.locator(':scope > summary').click()
  const pageSettings = details.locator('details').filter({ has: page.locator('summary', { hasText: /^이 쪽 · 1쪽$/ }) })
  await pageSettings.locator(':scope > summary').click()
  await page.getByRole('navigation', { name: '1쪽의 개체', exact: true }).getByRole('button', { name: /^1 · solo/ }).click()
  await details.locator(':scope > summary').click()
  const render = page.getByRole('button', { name: /^(그리기|다시 그리기)$/ })
  await render.waitFor()
  const drawn = await clickReply(render, '/runs')
  await waitJob(drawn.job_id)
  await waitUntil(async () => (await read()).pages[0].panels[0].image_id)
  }
  // Reopen after GPU work as well: the desktop browser may reload under VRAM pressure.
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '만화', exact: true }).click()
  await page.getByRole('button').filter({ has: page.getByText(report.title, { exact: true }) }).click()
  await details.locator(':scope > summary').click()
  const selection = details.locator('details').filter({ has: page.locator('summary', { hasText: /^이 쪽 · 1쪽$/ }) })
  await selection.locator(':scope > summary').click()
  await page.getByRole('navigation', { name: '1쪽의 개체', exact: true }).getByRole('button', { name: /^1 · solo/ }).click()
  await details.locator(':scope > summary').click()
  await page.getByRole('button', { name: '확정', exact: true }).click()
  await step('real MOSS rendering accepted')
  const now = await read()
  for (const id of [now.cast[0].candidates[0].artifact_id, now.pages[0].panels[0].image_id]) {
    const r = await page.request.get(`http://127.0.0.1:8765/artifacts/${id}/file`)
    assert.ok(r.ok())
    await writeFile(new URL(`artifact-${id}.png`, out), await r.body())
  }
  await details.locator(':scope > summary').click()
  const exports = details.locator('details').filter({ has: page.locator('summary', { hasText: /^내보내기$/ }) })
  await exports.locator(':scope > summary').click()
  const exportPanel = page.getByRole('region', { name: '내보내기', exact: true })
  for (const format of ['PNG', 'PDF', 'CBZ']) {
    await exportPanel.getByRole('group', { name: '내보낼 형식' }).getByRole('button', { name: format, exact: true }).click()
    const override = exportPanel.getByRole('checkbox', { name: /그래도 내보내기/ })
    if (await override.count()) await override.check()
    const exported = await clickReply(exportPanel.getByRole('button', { name: `${format} 내보내기`, exact: true }), '/exports')
    const result = await waitUntil(async () => {
      const s = await api(`/comics/${created.id}/exports/${exported.export_id}`)
      return s.status !== 'running' && s
    })
    assert.equal(result.status, 'ready', result.error)
    for (const f of result.files) {
      const r = await page.request.get(`http://127.0.0.1:8765${f.download_url}`)
      assert.ok(r.ok())
      await writeFile(new URL(`export-${format.toLowerCase()}-${f.name}`, out), await r.body())
    }
    report.exports.push(result)
    await step(`${format} exported through app`)
  }
  for (const width of [1440, 400]) {
    await page.setViewportSize({ width, height: 1100 })
    report.measurements.push(await panel.evaluate((el) => {
      const s = getComputedStyle(el)
      return { viewport: innerWidth, document: document.documentElement.scrollWidth, width: el.getBoundingClientRect().width,
        scroll: el.scrollWidth, padding: s.padding, gap: s.gap, font: s.fontSize, lineHeight: s.lineHeight }
    }))
    const measure = report.measurements.at(-1)
    assert.equal(measure.document, width)
    assert.ok(measure.scroll <= Math.ceil(measure.width))
    await panel.screenshot({ path: fileURLToPath(new URL(`readiness-${width}.png`, out)) })
  }
  assert.deepEqual(report.pageErrors, [])
  await step(`PASS ${mode}: install failure/retry, real candidate, save/persistence, render, PNG/PDF/CBZ`)
} catch (error) {
  await step('FAILED', { error: String(error), stack: error.stack })
  throw error
} finally {
  await browser.close()
}
