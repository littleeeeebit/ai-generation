// Run with tools/image_benchmark.py so every image-input case uses the same three Studio redraws.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const [entry, map = 'depth_colored', detail = '6'] = process.argv.slice(2).filter(a => a !== '--desktop')
const desktop = process.argv.includes('--desktop')
assert.ok(['depth-map', 'smoke', 'smoke-invert'].includes(entry))
const api = process.env.STUDIO_BENCHMARK_API
const data = path.resolve(process.env.STUDIO_BENCHMARK_DATA)
const out = path.resolve(process.env.STUDIO_BENCHMARK_OUTPUT)
assert.equal(new URL(api).hostname, '127.0.0.1')
assert.ok(data.startsWith(path.resolve('artifacts') + path.sep))
const identity = await fetch(api + '/comic-dependencies').then(r => r.json())
assert.equal(path.resolve(identity.models_directory), path.join(data, 'models'))
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch()
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({ viewport: { width: 1440, height: 960 } })
const errors = []
page.on('pageerror', e => errors.push(e.message))
page.setDefaultTimeout(120000)
try {
  await page.route('**/*', route => {
    const u = new URL(route.request().url())
    return !u.protocol.startsWith('http') || [api, desktop ? 'http://tauri.localhost' : 'http://localhost:5173'].includes(u.origin)
      ? route.continue() : route.abort()
  })
  if (desktop) await page.reload()
  else await page.goto('http://localhost:5173')
  assert.equal(await page.evaluate(() => '__TAURI_INTERNALS__' in window), desktop)
  const button = name => page.getByRole('button', { name, exact: true })
  await button('Freefield').click()
  await page.getByRole('combobox', { name: '분야', exact: true }).selectOption(entry === 'depth-map' ? 'image' : 'smoke')
  const workflows = page.getByRole('combobox', { name: '워크플로', exact: true })
  await workflows.selectOption(entry)
  if (entry !== 'smoke') {
    await page.getByLabel('이미지 업로드', { exact: true }).setInputFiles(process.env.STUDIO_BENCHMARK_IMAGE)
    await page.waitForFunction(() => Number(document.getElementById('ff-image')?.value) > 0)
  }
  if (entry === 'depth-map') {
    await page.getByLabel('지도 종류', { exact: true }).selectOption(map)
    await page.getByLabel('세밀함', { exact: true }).fill(detail)
  }
  else if (entry === 'smoke') await page.getByLabel('너비').fill('128')
  const submitted = page.waitForResponse(r => r.url() === api + '/jobs' && r.request().method() === 'POST')
  await button('실행').click()
  const response = await submitted
  const job = await response.json()
  assert.ok(response.ok(), JSON.stringify(job))
  const output = page.getByRole('button', { name: /결과 열기/ }).first()
  await output.or(page.getByRole('alert')).first().waitFor({ timeout: 600000 })
  if (!await output.isVisible()) throw Error(await page.getByRole('alert').first().innerText())
  const artifact = await fetch(api + '/jobs/' + job.id + '/artifacts').then(r => r.json()).then(a => a[0])
  const request = JSON.parse(artifact.request_json)
  assert.equal(artifact.pipeline, 'freefield.' + entry)
  if (entry === 'depth-map') assert.deepEqual([request.map, request.detail], [map, Number(detail)])
  if (entry !== 'smoke') assert.deepEqual(JSON.parse(artifact.parent_ids), [request.image])
  await output.click()
  await button('이 설정 불러오기').click()
  assert.equal(await workflows.inputValue(), entry)
  if (entry !== 'smoke') assert.equal(await page.locator('#ff-image').inputValue(), String(request.image))
  if (entry === 'depth-map') assert.equal(await page.locator('#ff-map').inputValue(), map)
  const bytes = Buffer.from(await fetch(api + '/artifacts/' + artifact.id + '/file').then(r => r.arrayBuffer()))
  await fs.mkdir(out, { recursive: true })
  await fs.writeFile(path.join(out, 'output.png'), bytes)
  for (const width of [1440, 400]) {
    await page.setViewportSize({ width, height: 960 })
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.screenshot({ path: path.join(out, 'catalogue-' + width + '.png') })
  }
  assert.deepEqual(errors, [])
  const receipt = { entry, desktop, job: job.id, instance: identity.instance_id, artifact: artifact.id, request,
    parents: JSON.parse(artifact.parent_ids), sha256: createHash('sha256').update(bytes).digest('hex') }
  await fs.writeFile(path.join(out, 'receipt.json'), JSON.stringify(receipt, null, 2))
  console.log(entry, job.id, artifact.id, receipt.sha256)
} finally { await browser.close() }
