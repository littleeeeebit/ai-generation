// Development acceptance through the real editor on an isolated backend. No mocked generation.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const out = path.resolve(`artifacts/panorama/${desktop ? 'desktop-check' : 'browser'}`)
const assets = path.resolve('artifacts/panorama/fixtures')
await fs.mkdir(out, { recursive: true })
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({ headless: false })
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (error) => errors.push(String(error)))
const actions = []
const click = async (name) => { await page.getByRole('button', { name, exact: true }).click(); actions.push(name) }
const fill = async (name, value) => { await page.getByLabel(name, { exact: true }).fill(String(value)); actions.push(`${name}=${value}`) }
const saved = async () => { await page.getByRole('status').filter({ hasText: '저장됨' }).waitFor({ timeout: 120000 }) }
const ready = async () => { await page.getByAltText('카메라 미리보기').waitFor({ timeout: 120000 }); await page.getByAltText('펼친 파노라마').waitFor({ timeout: 120000 }) }
try {
  await page.setViewportSize({ width: 1440, height: 1000 })
  if (!desktop) await page.goto('http://127.0.0.1:5173')
  await click('파노라마')
  const host = await page.evaluate(async () => (await import('/src/api.ts')).baseUrl)
  await click('새 파노라마')
  await saved()
  await fill('파노라마 이름', 'Synthetic panorama round trip')
  await page.getByLabel('배경 불러오기', { exact: true }).setInputFiles(path.join(assets, 'village.png'))
  await page.getByRole('status').filter({ hasText: '저장 안 됨' }).waitFor()
  await fill('카메라 좌우', 179)
  await fill('카메라 회전', 20)
  await fill('카메라 너비', 1024)
  await fill('카메라 높이', 1024)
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
  assert.deepEqual(errors, [])
  await fs.writeFile(path.join(out, 'receipt.json'), JSON.stringify({ desktop, host, scene: id, capture: shots[0], widths, actions, errors }, null, 2))
  console.log(JSON.stringify({ status: 'passed', scene: id, actions: actions.length, widths, errors }))
} finally { await browser.close() }
