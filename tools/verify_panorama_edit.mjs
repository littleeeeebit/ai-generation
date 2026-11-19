import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const registered = process.env.PANORAMA_RESULTS
const out = path.resolve(registered || 'artifacts/panorama/browser')
const previous = JSON.parse(await fs.readFile(path.join(out, registered ? 'editor.json' : 'receipt.json'), 'utf8'))
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({ headless: false })
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = [], actions = [], requests = []
const hash = bytes => createHash('sha256').update(bytes).digest('hex')
const click = async name => { await page.getByRole('button', {name, exact:true}).click(); actions.push(name) }
const fill = (name, value) => page.getByLabel(name, {exact:true}).fill(String(value))
const saved = () => page.getByRole('status').filter({hasText:'저장됨'}).waitFor()
const post = (route, name) => Promise.all([
  page.waitForResponse(r => new URL(r.url()).pathname.endsWith(route) && r.request().method() === 'POST', {timeout:240000}), click(name),
]).then(async ([r]) => { assert.equal(r.status(), 200, await r.text()); return r.json() })
page.on('pageerror', e => errors.push(String(e)))
page.on('response', r => {
  const url = new URL(r.url())
  if (url.origin === previous.host) requests.push({method:r.request().method(), url:url.pathname, status:r.status()})
})
const get = async route => {
  const response = await page.request.get(new URL(route, previous.host).href)
  requests.push({method:'GET', url:route, status:response.status()})
  assert.equal(response.status(), 200)
  return response.json()
}
const bytesAt = async uri => {
  const response = await page.request.get(new URL(uri, page.url()).href)
  assert.equal(response.status(), 200)
  return response.body()
}
let job
try {
  if (desktop) await page.reload()
  else await page.goto('http://localhost:5173')
  const tab = page.getByRole('button', {name:'파노라마', exact:true})
  await tab.waitFor()
  await tab.click()
  assert.equal(await page.evaluate(() => '__TAURI_INTERNALS__' in window), desktop)
  let head, bundle
  if (registered) {
    head = await page.locator('meta[name="verification-head"]').getAttribute('content')
    const src = await page.locator('script[type="module"][src]').first().getAttribute('src')
    bundle = hash(await bytesAt(src))
    assert.equal(head, process.env.WIKI_VERIFICATION_HEAD)
    assert.equal(bundle, process.env.PANORAMA_BUNDLE)
  }
  await page.getByLabel('파노라마 선택').selectOption(previous.scene)
  await saved()
  let capture = previous.capture
  if (registered) {
    await fill('카메라 좌우', 179); await fill('카메라 회전', 20)
    await fill('카메라 너비', 384); await fill('카메라 높이', 256)
    await click('저장'); await saved()
    capture = await post('/capture', '현재 뷰 캡처')
    assert.equal(capture.scene_id, previous.scene)
  }
  await fill('카메라 좌우', 50); await click('저장'); await saved()
  const source = await get('/artifacts/' + capture.image)
  const background = JSON.parse(source.request_json).resolved_scene.background
  assert.equal(background, previous.background)
  assert.ok(JSON.parse(source.parent_ids).includes(background))
  await fill('수정 프롬프트', 'Change the coastal station lighting from cool blue dusk to warm amber evening light. Preserve the platform, tracks and horizon.')
  await fill('단계', 25)
  job = await post('/generate', '수정 생성')
  const deadline = Date.now() + 25 * 60 * 1000
  while (['queued', 'running'].includes(job.status) && Date.now() < deadline) {
    await page.waitForTimeout(3000)
    job = await get('/jobs/' + job.id)
  }
  assert.equal(job.status, 'done', job.error || 'Native edit timed out')
  const artifacts = await get('/jobs/' + job.id + '/artifacts')
  assert.equal(artifacts.length, 1)
  const result = page.getByAltText('수정 결과 ' + job.id, {exact:true})
  await result.waitFor()
  const resultHash = hash(await bytesAt(await result.getAttribute('src')))
  const sourceHash = hash(await bytesAt(await page.getByAltText('저장된 캡처').getAttribute('src')))
  await page.screenshot({path:path.join(out, 'native-edit.png')})
  const returned = await post('/reinsert', '수정 결과 되넣기')
  await saved()
  const scene = await get('/panoramas/' + previous.scene)
  assert.equal(scene.revision, returned.revision)
  const sticker = scene.scene.stickers.at(-1)
  assert.equal(sticker.asset, artifacts[0].id)
  assert.deepEqual(sticker.camera, JSON.parse(capture.camera))
  await post('/export', 'PNG 내보내기')
  const link = page.getByRole('link', {name:'파노라마 PNG', exact:true})
  const png = await bytesAt(await link.getAttribute('href'))
  await fs.writeFile(path.join(out, 'native-roundtrip.png'), png)
  assert.deepEqual(errors, [])
  const evidence = {head, bundle, environment:process.env.WIKI_VERIFICATION_ENVIRONMENT, desktop, host:previous.host,
    scene:scene.id, capture, job, artifact:artifacts[0], sticker, editor_yaw:scene.scene.camera.yaw, source_sha256:sourceHash,
    sample:{sha256:previous.sampleHash, background, capture_parents:JSON.parse(source.parent_ids)},
    result_sha256:resultHash, export_sha256:hash(png), actions, requests, errors}
  await fs.writeFile(path.join(out, 'native-edit.json'), JSON.stringify(evidence, null, 2))
  if (!registered) {
    for (const name of ['native-edit.json', 'native-edit.png', 'native-roundtrip.png']) {
      const ext = path.extname(name)
      await fs.copyFile(path.join(out, name), path.join(out, name.slice(0, -ext.length) + '-' + job.id + ext))
    }
  }
  console.log(JSON.stringify({status:'passed', job:job.id, asset:sticker.asset, export:hash(png)}))
} catch (error) {
  if (job && ['queued', 'running'].includes(job.status)) await page.request.delete(previous.host + '/jobs/' + job.id)
  throw error
} finally { await browser.close() }
