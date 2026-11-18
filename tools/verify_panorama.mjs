// Development acceptance through the real editor on an isolated backend. No mocked generation.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const registered = process.env.PANORAMA_RESULTS
const out = path.resolve(registered || `artifacts/panorama/${desktop ? 'desktop-check' : 'browser'}`)
const assets = registered ? path.join(out, 'fixtures') : path.resolve('artifacts/panorama/fixtures')
await fs.mkdir(out, { recursive: true })
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({ headless: false })
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (error) => errors.push(String(error)))
const actions = []
const requests = []
page.on('response', r => {
  const url = new URL(r.url())
  if (url.pathname.startsWith('/panoramas')) requests.push({method:r.request().method(), url:url.pathname, status:r.status()})
})
const click = async (name) => { await page.getByRole('button', { name, exact: true }).click(); actions.push(name) }
const fill = async (name, value) => { await page.getByLabel(name, { exact: true }).fill(String(value)); actions.push(`${name}=${value}`) }
const saved = async () => { await page.getByRole('status').filter({ hasText: '저장됨' }).waitFor({ timeout: 120000 }) }
const ready = async () => { await page.getByAltText('카메라 미리보기').waitFor({ timeout: 120000 }); await page.getByAltText('펼친 파노라마').waitFor({ timeout: 120000 }) }
try {
  await page.setViewportSize({ width: 1440, height: 1000 })
  if (!desktop) await page.goto('http://localhost:5173')
  else if (registered) await page.reload()
  const tab = page.getByRole('button', {name:'파노라마', exact:true})
  try {
    await tab.waitFor({timeout:90000})
  } catch (error) {
    throw new Error(`Editor unavailable at ${page.url()}: ${(await page.locator('body').innerText()).slice(0,500)}`, {cause:error})
  }
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === '/panoramas' && r.request().method() === 'GET'),
    click('파노라마'),
  ])
  const host = new URL(response.url()).origin
  const buildHead = await page.locator('meta[name="verification-head"]').getAttribute('content', { timeout: 1500 }).catch(e => {
    if (registered) throw e
    return null
  })
  let bundle
  if (registered) {
    assert.equal(buildHead, process.env.WIKI_VERIFICATION_HEAD)
    assert.deepEqual(await response.json(), [])
    assert.equal(await page.evaluate(() => '__TAURI_INTERNALS__' in window), desktop)
    const uri = await page.locator('script[type="module"][src]').first().getAttribute('src')
    bundle = createHash('sha256').update(await (await page.request.get(new URL(uri, page.url()).href)).body()).digest('hex')
    assert.equal(bundle, process.env.PANORAMA_BUNDLE)
  }
  await click('새 파노라마')
  await saved()
  await fill('파노라마 이름', 'Coastal station at dusk')
  const original = path.resolve('assets/panorama/samples/coastal-station.png')
  const [upload] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === '/panoramas/assets' && r.request().method() === 'POST'),
    page.getByLabel('배경 불러오기', { exact: true }).setInputFiles(original),
  ])
  assert.equal(upload.status(), 200)
  const background = (await upload.json()).id
  const sampleHash = createHash('sha256').update(await fs.readFile(original)).digest('hex')
  await page.getByRole('status').filter({ hasText: '저장 안 됨' }).waitFor()
  await fill('카메라 좌우', 179)
  await fill('카메라 회전', 20)
  await fill('카메라 너비', 1448)
  await fill('카메라 높이', 1448)
  await page.getByLabel('스티커 추가', { exact: true }).setInputFiles(path.join(assets, 'sticker.png'))
  await page.getByLabel('스티커 화각').waitFor()
  await fill('스티커 화각', 30)
  await fill('스티커 상하', 30)
  await click('저장'); await saved(); await ready()
  await click('마스크')
  await ready()
  const box = await page.getByAltText('펼친 파노라마').boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down(); await page.mouse.move(box.x + box.width / 2 + 30, box.y + box.height / 2, { steps: 10 }); await page.mouse.up()
  await click('저장'); await saved()
  await click('현재 뷰 캡처')
  await page.getByAltText('저장된 캡처').waitFor({ timeout: 120000 })
  const id = await page.getByLabel('파노라마 선택').inputValue()
  const before = await (await fetch(`${host}/panoramas/${id}`)).json()
  assert.equal(before.scene.background, background)
  const shots = await (await fetch(`${host}/panoramas/${id}/captures`)).json()
  assert.equal(shots.length, 1)
  await page.reload()
  await page.getByLabel('파노라마 선택').selectOption(id)
  await saved(); await ready()
  assert.equal(await page.getByLabel('카메라 회전').inputValue(), '20')
  assert.equal(await page.getByLabel('캡처 선택').inputValue(), shots[0].id)
  await fill('카메라 좌우', 50)
  await click('저장'); await saved()
  await click('원본 캡처 되넣기'); await saved()
  const after = await (await fetch(`${host}/panoramas/${id}`)).json()
  assert.deepEqual(after.scene.stickers.at(-1).camera, JSON.parse(shots[0].camera))
  assert.equal(after.scene.camera.yaw, 50)
  assert.deepEqual(after.scene.strokes, before.scene.strokes)
  await click('PNG 내보내기')
  await page.getByRole('link', { name: '파노라마 PNG', exact: true }).waitFor({ timeout: 120000 })
  const exported = await page.getByRole('link', { name: '파노라마 PNG', exact: true }).getAttribute('href')
  await fs.writeFile(path.join(out, 'composed.png'), Buffer.from(await (await fetch(exported)).arrayBuffer()))
  await click('이음새 준비')
  await page.getByRole('link', { name: '흐린 마스크 PNG', exact: true }).waitFor({ timeout: 120000 })
  await fill('카메라 좌우', 179); await click('저장'); await saved(); await ready()
  await page.screenshot({ path: path.join(out, 'editor-wide.png'), fullPage: true })
  const widths = []
  for (const width of [1280, 400]) {
    await page.setViewportSize({ width, height: 1000 })
    const measurement = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }))
    assert.ok(measurement.document <= measurement.viewport, JSON.stringify(measurement))
    widths.push(measurement)
    await page.screenshot({ path: path.join(out, `editor-${width}.png`), fullPage: true })
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await click('연결 복제'); await saved(); await ready()
  const child = await page.getByLabel('파노라마 선택').inputValue()
  assert.notEqual(child, id)
  const stickerId = after.scene.stickers[0].id
  await page.getByLabel('스티커 선택').selectOption(stickerId)
  await fill('스티커 회전', 35); await click('저장'); await saved()
  await page.getByLabel('파노라마 선택').selectOption(id); await saved()
  await page.getByLabel('스티커 선택').selectOption(stickerId)
  await fill('불투명도', .4); await click('저장'); await saved()
  await page.getByLabel('파노라마 선택').selectOption(child); await saved(); await ready()
  await page.getByLabel('스티커 선택').selectOption(stickerId)
  assert.equal(await page.getByLabel('불투명도').inputValue(), '0.4')
  assert.equal(await page.getByLabel('스티커 회전').inputValue(), '35')
  await page.screenshot({ path: path.join(out, 'linked-scene.png'), fullPage: true })
  await click('장면 복제'); await saved(); await ready()
  const detached = await page.getByLabel('파노라마 선택').inputValue()
  const snapshot = await (await fetch(`${host}/panoramas/${detached}`)).json()
  assert.equal(snapshot.scene.upstream, null)
  assert.equal(snapshot.scene.stickers.find(s => s.id === stickerId).opacity, .4)
  await page.getByLabel('파노라마 선택').selectOption(id); await saved()
  await page.getByLabel('스티커 선택').selectOption(stickerId)
  await fill('불투명도', .6); await click('저장'); await saved()
  await page.getByLabel('파노라마 선택').selectOption(detached); await saved(); await ready()
  await page.getByLabel('스티커 선택').selectOption(stickerId)
  assert.equal(await page.getByLabel('불투명도').inputValue(), '0.4')
  if (registered) {
    for (const next of ['create', 'select', 'import']) {
      await testLatestScene(page, id, detached, next, click, saved)
    }
    assert.ok(requests.some(r => r.method === 'POST' && r.url.endsWith('/capture') && r.status === 200))
    assert.ok(requests.some(r => r.method === 'POST' && r.url.endsWith('/reinsert') && r.status === 200))
    assert.deepEqual(requests.filter(r => r.status >= 400), [])
  }
  assert.deepEqual(errors, [])
  await fs.writeFile(path.join(out, registered ? 'editor.json' : 'receipt.json'), JSON.stringify({
    head:buildHead, bundle, environment:process.env.WIKI_VERIFICATION_ENVIRONMENT ?? null,
    browser:browser.version(), desktop, host, scene:id, linkedScene:child, capture:shots[0], background, sampleHash, widths, actions, requests, errors
  }, null, 2))
  console.log(JSON.stringify({ status: 'passed', scene: id, actions: actions.length, widths, errors }))
} finally { await browser.close() }

async function testLatestScene(page, previous, detached, next, click, saved) {
  // Hold the three real scene reads at the browser, then let their results arrive after creation.
  if (next === 'import') {
    await page.getByText('레거시 state_json 가져오기', {exact:true}).click()
    await page.getByLabel('레거시 상태 파일').setInputFiles({
      name:'test-scene.json', mimeType:'application/json', buffer:Buffer.from('{"version":1,"stickers":[]}'),
    })
    await page.getByRole('button', {name:'상태 가져오기', exact:true}).waitFor()
  }
  await page.evaluate(id => {
    const fetchOriginal = window.fetch.bind(window)
    const urls = new Set(['', '/captures', '/history'].map(s => '/panoramas/' + id + s))
    let resume
    const hold = new Promise(resolve => { resume = resolve })
    const delayed = window.panoramaReads = { arrived:0, returned:0, resume, restore:() => { window.fetch = fetchOriginal } }
    window.fetch = async (...args) => {
      const response = await fetchOriginal(...args)
      if (urls.has(new URL(response.url).pathname) && (args[1]?.method ?? 'GET') === 'GET') {
        delayed.arrived++
        await hold
        delayed.returned++
      }
      return response
    }
  }, previous)
  const select = page.getByLabel('파노라마 선택')
  await select.selectOption(previous)
  await page.waitForFunction(() => window.panoramaReads.arrived === 3)
  if (next === 'select') await select.selectOption(detached)
  else await click(next === 'create' ? '새 파노라마' : '상태 가져오기')
  await saved()
  const created = await select.inputValue()
  assert.ok(created && created !== previous)
  const revisions = await page.getByLabel('저장 기록').locator('option').allTextContents()
  await page.evaluate(() => window.panoramaReads.resume())
  await page.waitForFunction(() => window.panoramaReads.returned === 3)
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  assert.equal(await select.inputValue(), created, `Late scene reads replaced the result of ${next}`)
  assert.deepEqual(await page.getByLabel('저장 기록').locator('option').allTextContents(), revisions)
  await page.evaluate(() => window.panoramaReads.restore())
}
