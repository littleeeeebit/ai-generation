// Synthetic legacy import through production controls, on the isolated Studio backend.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const out = path.resolve(`artifacts/panorama/legacy-import-${desktop ? 'desktop' : 'browser'}`)
await fs.mkdir(out, { recursive: true })
const state = { version: 1, coverage: 180, output_preset: 512,
  assets: { synthetic: { filename: 'sticker.png', subfolder: 'unresolved-external-location' } },
  stickers: [{ id: 'legacy-sticker', asset_id: 'synthetic', yaw_deg: 40, pitch_deg: 15, rot_deg: 30, hFOV_deg: 60, vFOV_deg: 35,
    crop: { x0: .1, y0: .1, x1: .9, y1: .9 }, z_index: 2 }],
  shots: [{ yaw_deg: 179, pitch_deg: 80, roll_deg: 37, hFOV_deg: 90, vFOV_deg: 60 }, { yaw_deg: 40, hFOV_deg: 60, vFOV_deg: 80 }],
  painting: { groups: [{ id: 'group', actionGroupId: 'paint', z_index: 1 }], paint: { strokes: [{
    id: 'stroke', actionGroupId: 'paint', targetSpace: { kind: 'ERP_GLOBAL' }, layerKind: 'paint', toolKind: 'pen', size: 8, opacity: .7,
    color: { r: 1, g: .1, b: .1, a: 1 }, geometry: { geometryKind: 'freehand_open', points: [{ u: .45, v: .5 }, { u: .65, v: .4 }] },
  }] }, mask: { strokes: [] } },
}
const file = path.join(out, 'synthetic-state.json')
await fs.writeFile(file, JSON.stringify(state))
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({ headless: false })
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({ viewport: { width: 1280, height: 1000 } })
const errors = [], actions = []
page.on('pageerror', (error) => errors.push(String(error)))
page.on('console', (message) => {
  if (message.type() === 'error' && message.text().includes('unique "key"')) errors.push(message.text())
})
const click = async (name) => { await page.getByRole('button', { name, exact: true }).click(); actions.push(name) }
const saved = () => page.getByRole('status').filter({ hasText: '저장됨' }).waitFor()
try {
  if (desktop) await page.reload()
  else await page.goto('http://127.0.0.1:5173')
  await click('파노라마')
  await page.getByText('레거시 state_json 가져오기', { exact: true }).click()
  await page.getByLabel('레거시 상태 파일').setInputFiles(file)
  await page.getByLabel('레거시 소재 synthetic').setInputFiles(path.resolve('artifacts/panorama/fixtures/sticker.png'))
  await page.getByText('연결됨', { exact: true }).waitFor()
  await page.getByLabel('레거시 배경 이미지').setInputFiles(path.resolve('artifacts/panorama/fixtures/village.png'))
  await page.getByRole('button', { name: '상태 가져오기', exact: true }).waitFor()
  await page.getByLabel('가져올 캡처 MP').fill('.03')
  await click('상태 가져오기'); await saved()
  const id = await page.getByLabel('파노라마 선택').inputValue()
  const host = await page.evaluate(async () => (await import('/src/api.ts')).baseUrl)
  await page.getByAltText('펼친 파노라마').waitFor()
  assert.equal(await page.getByLabel('카메라 세로 화각').inputValue(), '60')
  await page.getByLabel('스티커 선택').selectOption('legacy-sticker')
  assert.equal(await page.getByLabel('자르기 x0').inputValue(), '0.1')
  await click('현재 뷰 캡처'); await page.getByAltText('저장된 캡처').waitFor()
  const captures = await (await fetch(`${host}/panoramas/${id}/captures`)).json()
  await page.getByLabel('가져온 카메라').selectOption({ value: '1' })
  assert.equal(await page.getByLabel('카메라 세로 화각').inputValue(), '80')
  await click('저장'); await saved()
  await click('원본 캡처 되넣기'); await saved()
  await click('PNG 내보내기')
  await page.getByRole('link', { name: '파노라마 PNG', exact: true }).waitFor()
  const href = await page.getByRole('link', { name: '파노라마 PNG', exact: true }).getAttribute('href')
  await fs.writeFile(path.join(out, 'export.png'), Buffer.from(await (await fetch(href)).arrayBuffer()))
  await page.reload(); await page.getByRole('button', { name: '파노라마', exact: true }).click()
  await page.getByLabel('파노라마 선택').selectOption(id); await saved()
  assert.equal(await page.getByLabel('카메라 세로 화각').inputValue(), '80')
  const reopened = await (await fetch(`${host}/panoramas/${id}`)).json()
  assert.deepEqual(reopened.scene.legacy.source, state)
  assert.deepEqual(reopened.scene.stickers.at(-1).camera, JSON.parse(captures[0].camera))
  assert.equal(reopened.scene.stickers.at(-1).order, 3)
  await page.getByAltText('카메라 미리보기').waitFor()
  await page.getByAltText('펼친 파노라마').waitFor()
  await page.waitForFunction(() => [...document.querySelectorAll('img')].every((image) => image.complete && image.naturalWidth > 0))
  for (const width of [1280, 400]) {
    await page.setViewportSize({ width, height: 1000 })
    const size = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }))
    assert.ok(size.document <= size.viewport, JSON.stringify(size))
    await page.screenshot({ path: path.join(out, `editor-${width}.png`), fullPage: true })
  }
  await page.getByAltText('카메라 미리보기').screenshot({ path: path.join(out, 'frame.png') })
  await page.setViewportSize({ width: 1280, height: 1000 })
  const variants = []
  async function importVariant(name, payload, uploads) {
    const details = page.locator('details').filter({ has: page.getByText('레거시 state_json 가져오기', { exact: true }) })
    if (await details.getAttribute('open') === null) await details.locator('summary').click()
    const input = path.join(out, `${name}.json`)
    await fs.writeFile(input, JSON.stringify(payload))
    await page.getByLabel('레거시 상태 파일').setInputFiles(input)
    for (const [index, [key, filename]] of Object.entries(uploads).entries()) {
      await page.getByLabel(`레거시 소재 ${key}`).setInputFiles(path.resolve(`artifacts/panorama/fixtures/${filename}`))
      await page.getByText('연결됨', { exact: true }).nth(index).waitFor()
    }
    await page.getByLabel('가져올 너비').fill('512')
    await page.getByLabel('가져올 캡처 MP').fill('.03')
    const response = page.waitForResponse((r) => r.url() === `${host}/panoramas/import` && r.request().method() === 'POST')
    await click('상태 가져오기')
    const created = await (await response).json()
    await page.getByLabel('파노라마 선택').selectOption(created.id); await saved()
    await click('PNG 내보내기')
    const link = page.getByRole('link', { name: '파노라마 PNG', exact: true })
    await link.waitFor()
    await fs.writeFile(path.join(out, `${name}.png`), Buffer.from(await (await fetch(await link.getAttribute('href'))).arrayBuffer()))
    await page.reload(); await click('파노라마')
    await page.getByLabel('파노라마 선택').selectOption(created.id); await saved()
    const restored = await (await fetch(`${host}/panoramas/${created.id}`)).json()
    assert.deepEqual(restored.scene.legacy.source, payload)
    variants.push({ name, restored })
    return restored
  }
  const cached = await importVariant('cached-paint', {
    version: 1, painting: { groups: [{ id: 'cached', actionGroupId: 'cached', z_index: 1 }] },
    painting_layer: { paint: { filename: 'unread-paint.png' }, mask: { filename: 'unread-mask.png' },
      groups: [{ actionGroupId: 'cached', image: { filename: 'unread-group.png' } }] },
  }, { 'painting:paint': 'sticker.png', 'painting:mask': 'sticker.png', 'painting:group:cached': 'village.png' })
  assert.deepEqual(Object.keys(cached.scene.legacy.layers).sort(), ['group:cached', 'mask', 'paint'])
  await click('현재 뷰 캡처'); await page.getByAltText('저장된 캡처').waitFor()
  const cachedCaptures = await (await fetch(`${host}/panoramas/${cached.id}/captures`)).json()
  await fs.writeFile(path.join(out, 'cached-mask.png'), Buffer.from(await (await fetch(`${host}/artifacts/${cachedCaptures[0].mask}/file`)).arrayBuffer()))
  const handoff = await importVariant('capture-state', {
    version: 1, kind: 'pano_sticker_state', source_aspect: 2,
    pose: { yaw_deg: 179, pitch_deg: 85, roll_deg: 31, hFOV_deg: 100 },
  }, { sticker_image: 'sticker.png' })
  const geometry = handoff.scene.stickers[0].camera
  assert.equal(geometry.roll, 31)
  assert.ok(Math.abs(geometry.vfov - 2 * Math.atan(Math.tan(50 * Math.PI / 180) / 2) * 180 / Math.PI) < 1e-8)
  const slot = await importVariant('external-slot', {
    version: 1, stickers: [{ id: 'external', source_kind: 'external_image', slot_key: ' ',
      yaw_deg: 178, rot_deg: 25, hFOV_deg: 90, vFOV_deg: 10 }],
  }, { sticker_image_1: 'village.png' })
  const source = await fs.readFile(path.resolve('artifacts/panorama/fixtures/village.png'))
  const vfov = 2 * Math.atan(source.readUInt32BE(20) / source.readUInt32BE(16)) * 180 / Math.PI
  assert.ok(Math.abs(slot.scene.stickers[0].camera.vfov - vfov) < 1e-8)
  assert.equal(slot.scene.stickers[0].camera.roll, 25)
  assert.deepEqual(errors, [])
  await fs.writeFile(path.join(out, 'receipt.json'), JSON.stringify({ id, actions, captures, reopened, variants, errors }, null, 2))
  console.log(JSON.stringify({ status: 'passed', id, actions, errors }))
} catch (error) {
  console.error('Last completed actions', actions)
  await page.screenshot({ path: path.join(out, 'failure.png'), fullPage: true, timeout: 5000 }).catch(() => {})
  throw error
} finally { await browser.close() }
