// Real scratch app: delay a real save response, then delete stale completed cast work from the list.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const data = fileURLToPath(new URL('../artifacts/cast-stage/data/', import.meta.url))
const out = new URL('../artifacts/cast-stage/results/review-1/', import.meta.url)
await mkdir(out, { recursive: true })
const previous = JSON.parse(await readFile(new URL('../artifacts/cast-stage/results/live/report.json', import.meta.url), 'utf8'))
const report = { pageErrors: [], checks: [] }
const browser = await chromium.launch({ headless: false })
let release
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } })
  page.on('pageerror', (e) => report.pageErrors.push(e.message))
  const get = async (path) => {
    const response = await page.request.get(`http://127.0.0.1:8765${path}`)
    assert.ok(response.ok(), await response.text())
    return response.json()
  }
  const source = (await get(`/comics/${previous.episode}`)).cast[0]
  const candidate = source.candidates.find((c) => c.id === source.chosen_id)
  // Only newly created repair episodes are changed; portraits come from this session's earlier check.
  const seed = async (ep, fields) => {
    const script = new URL('seed.py', out), fixture = new URL('seed.json', out)
    await writeFile(fixture, JSON.stringify(fields), 'utf8')
    await writeFile(script, `
import json, sys
from pathlib import Path
from studio.jobs.store import Store, Episode
from studio.comic import cast_stage
store = Store(Path(sys.argv[1]) / 'studio.db')
try:
    ep = store.get(Episode, sys.argv[2])
    assert ep.title.startswith('Cast repair ')
    slots = cast_stage.read(ep)
    slots[0] = cast_stage.Slot.model_validate({**slots[0].model_dump(mode='json'), **json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))})
    cast_stage.write(store, ep, ep.revision, slots)
finally:
    store.close()
`, 'utf8')
    execFileSync(join(process.env.USERPROFILE, 'anaconda3/Scripts/conda.exe'), [
      'run', '--no-capture-output', '-n', 'ai-generation', 'python', fileURLToPath(script),
      data, ep.id, fileURLToPath(fixture),
    ], { encoding: 'utf8' })
  }
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '만화', exact: true }).click()
  const create = async (suffix) => {
    const title = `Cast repair ${suffix} ${Date.now()}`
    await page.getByRole('textbox', { name: '제목', exact: true }).fill(title)
    await page.getByRole('spinbutton', { name: '쪽 수 (1–16)', exact: true }).fill('1')
    const created = page.waitForResponse((r) => r.url().endsWith('/comics') && r.request().method() === 'POST')
    await page.getByRole('button', { name: '새 에피소드', exact: true }).click()
    const ep = await (await created).json()
    const counted = page.waitForResponse((r) => r.url().endsWith('/cast') && r.request().method() === 'PATCH')
    await page.getByRole('spinbutton', { name: '여 인원' }).fill('1')
    await counted
    return { ...ep, title }
  }
  const back = () => page.getByRole('main').getByRole('button', { name: '만화', exact: true }).click()
  const open = (title) => page.getByRole('button').filter({ has: page.getByText(title, { exact: true }) }).click()
  const ep = await create('save')
  await page.getByRole('textbox', { name: '인물 1 이름' }).fill(ep.title)
  const named = page.waitForResponse((r) => r.request().method() === 'PATCH' && /\/cast\/[^/]+$/.test(new URL(r.url()).pathname))
  await page.getByRole('textbox', { name: '인물 1 이름' }).press('Tab')
  await named
  await back()
  await seed(ep, { candidates: [candidate], chosen_id: candidate.id, groups: source.groups })
  await open(ep.title)
  let committed
  const reached = new Promise((resolve) => { committed = resolve })
  const held = new Promise((resolve) => { release = resolve })
  let sheet
  await page.route('http://127.0.0.1:8765/characters', async (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    const response = await route.fetch()
    assert.equal(response.status(), 201)
    sheet = await response.json()
    committed()
    await held
    await route.fulfill({ response })
  })
  await page.getByRole('button', { name: '시트로 저장', exact: true }).click()
  await reached
  await back()
  const returned = page.waitForResponse((r) => r.url().endsWith('/characters') && r.request().method() === 'POST')
  release()
  await returned
  await open(ep.title)
  await page.getByText(`시트 #${sheet.id} · 주연으로 연결됨`).waitFor()
  assert.equal((await get(`/comics/${ep.id}`)).cast[0].sheet_id, sheet.id)
  await page.screenshot({ path: fileURLToPath(new URL('saved-after-navigation.png', out)) })
  report.checks.push({ finding: 'F1', episode: ep.id, sheet: sheet.id, savedAfterNavigation: true })
  await back()

  const idle = await create('delete')
  await back()
  let opens = 0
  const watch = (request) => { if (request.method() === 'GET' && new URL(request.url()).pathname === `/comics/${idle.id}`) opens++ }
  page.on('request', watch)
  await seed(idle, { candidates: [{ ...candidate, status: 'running' }] })
  const dialog = page.waitForEvent('dialog')
  const clicking = page.getByRole('button', { name: `${idle.title} 삭제`, exact: true }).click()
  const confirmation = await dialog
  const deleted = page.waitForResponse((r) => r.url().endsWith(`/comics/${idle.id}`) && r.request().method() === 'DELETE')
  await confirmation.accept()
  await clicking
  assert.equal((await deleted).status(), 204)
  await page.getByRole('button', { name: `${idle.title} 삭제`, exact: true }).waitFor({ state: 'detached' })
  assert.equal(opens, 0)
  report.checks.push({ finding: 'F2', episode: idle.id, deleted: true, openedBeforeDelete: opens })
  await page.screenshot({ path: fileURLToPath(new URL('deleted-from-list.png', out)) })
  assert.deepEqual(report.pageErrors, [])
  await writeFile(new URL('report.json', out), JSON.stringify(report, null, 2) + '\n', 'utf8')
  console.log('PASS: save survives navigation; stale completed cast job deletes from the list without opening; no page errors')
} finally { release?.(); await browser.close() }
