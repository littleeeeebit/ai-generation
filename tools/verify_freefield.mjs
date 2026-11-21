// Run with tools/image_benchmark.py so every image-input case uses the same three Studio redraws.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { createReadStream } from 'node:fs'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const [entry, map = 'depth_colored', detail = '6'] = process.argv.slice(2).filter(a => a !== '--desktop')
const desktop = process.argv.includes('--desktop')
const inventory = JSON.parse(await fs.readFile('docs/lab/inventory.json', 'utf8'))
const catalogueEntry = [...inventory.freefield.apps, ...inventory.smoke.freefield].find(a =>
  a.id === entry || a.prerequisite_image?.workflow?.id === entry)
const stage = catalogueEntry?.id !== entry
const workflow = stage ? catalogueEntry?.prerequisite_image.workflow : catalogueEntry
assert.ok(workflow && (workflow.reference_edit || ['depth-map', 'remove-bg', 'smoke', 'smoke-invert'].includes(entry)))
const caseId = process.env.STUDIO_FREEFIELD_CASE
const program = JSON.parse(await fs.readFile('docs/lab/freefield.manifest.json', 'utf8'))
const baseline = program.cases.find(c => c.role === 'baseline' && program.workloads[c.workload].pipeline === 'freefield.' + entry)
const sceneImages = program.workloads[baseline?.workload]?.scene_images ?? {}
let overrides = {}
if (caseId) {
  const trial = program.cases.find(c => c.id === caseId)
  assert.equal(program.workloads[trial?.workload]?.pipeline, 'freefield.' + entry, 'Lab case must belong to this workflow')
  assert.ok(!trial.env, 'Run process-environment comparisons with tools/lab.py so the lab starts Studio with the selected allocator')
  overrides = trial.request ?? {}
}
const api = process.env.STUDIO_BENCHMARK_API
const data = path.resolve(process.env.STUDIO_BENCHMARK_DATA)
const out = path.resolve(process.env.STUDIO_BENCHMARK_OUTPUT)
assert.equal(new URL(api).hostname, '127.0.0.1')
assert.ok(data.startsWith(path.resolve('artifacts') + path.sep))
const identity = await fetch(api + '/comic-dependencies').then(r => r.json())
assert.equal(await fs.realpath(identity.models_directory), await fs.realpath(path.join(data, 'models')))
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({ headless: false })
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
  await page.getByRole('combobox', { name: '분야', exact: true }).selectOption(catalogueEntry.owner)
  const workflows = page.getByRole('combobox', { name: '워크플로', exact: true })
  await workflows.selectOption(catalogueEntry.id)
  if (stage) await button('준비 이미지 만들기').click()
  const inputs = workflow.inputs.filter(c => ['image', 'video'].includes(c.type))
  const parents = []
  const sources = {}
  const inputFiles = {}
  for (const [i, input] of inputs.entries()) {
    let file = process.env.STUDIO_BENCHMARK_IMAGE
    if (input.type === 'video') {
      assert.ok(process.env.STUDIO_BENCHMARK_VIDEO, 'The stage requires a verified Studio video')
      file = process.env.STUDIO_BENCHMARK_VIDEO
    } else if (sceneImages[input.id]) {
      file = path.join(path.dirname(file), process.env.STUDIO_BENCHMARK_SCENE + '-' + sceneImages[input.id] + '.png')
    } else if (i) {
      const scenes = JSON.parse(await fs.readFile(path.join(path.dirname(file), 'scenes.json'), 'utf8'))
      const current = scenes.findIndex(s => s.name === process.env.STUDIO_BENCHMARK_SCENE)
      assert.ok(current >= 0)
      file = path.join(path.dirname(file), scenes[(current + i) % scenes.length].name + '-anima.png')
    }
    const field = page.locator('#ff-' + input.id)
    const [upload] = await Promise.all([
      page.waitForResponse(r => r.url() === api + '/uploads' && r.request().method() === 'POST', { timeout: 600000 }),
      field.locator('..').locator('input[type=file]').setInputFiles(file),
    ])
    const body = await upload.json()
    assert.ok(upload.ok(), JSON.stringify(body))
    const id = body.artifact.id
    await page.waitForFunction(([field, id]) => Number(document.getElementById('ff-' + field)?.value) === id, [input.id, id])
    parents.push(id)
    inputFiles[input.id] = file
    const hash = createHash('sha256')
    for await (const chunk of createReadStream(file)) hash.update(chunk)
    sources[input.id] = { artifact: id, sha256: hash.digest('hex') }
  }
  if (workflow.reference_edit) {
    if (workflow.inputs.some(c => c.id === 'seed')) await page.locator('#ff-seed').fill(String(overrides.seed ?? 1))
    const sceneField = entry === 'ai-influencer' ? 'details' : entry === 'meme' ? 'scene' : 'prompt'
    for (const c of workflow.inputs.filter(c => !['image', 'video', 'seed'].includes(c.type))) {
      let value = catalogueEntry.acceptance.inputs[c.id]
      if (c.id === sceneField && !inputs.length && process.env.STUDIO_BENCHMARK_ORIGINAL) {
        const scenes = JSON.parse(await fs.readFile(path.join(path.dirname(process.env.STUDIO_BENCHMARK_ORIGINAL), 'scenes.json'), 'utf8'))
        const scene = scenes.find(s => s.name === process.env.STUDIO_BENCHMARK_SCENE)
        value = sceneField === 'prompt' ? scene.prompt : scene.tags
      }
      value = overrides[c.id] ?? value
      if (value === undefined) continue
      const field = page.locator('#ff-' + c.id)
      if (c.multiple) {
        for (const option of c.options) {
          const choice = field.getByRole('button', { name: option.label, exact: false })
          if ((await choice.getAttribute('aria-pressed') === 'true') !== value.includes(option.value)) await choice.click()
        }
      } else if (c.type === 'select') await field.selectOption(String(value))
      else if (c.type === 'toggle') await field.setChecked(value)
      else await field.fill(String(value))
    }
  }
  if (entry === 'depth-map') {
    await page.getByLabel('지도 종류', { exact: true }).selectOption(overrides.map ?? map)
    await page.getByLabel('세밀함', { exact: true }).fill(String(overrides.detail ?? detail))
  }
  else if (entry === 'smoke') await page.getByLabel('너비').fill('128')
  const submitted = page.waitForResponse(r => r.url() === api + '/jobs' && r.request().method() === 'POST', { timeout: 1800000 })
  await button('실행').click()
  const response = await submitted
  const job = await response.json()
  assert.ok(response.ok(), JSON.stringify(job))
  const output = page.getByRole('button', { name: /결과 열기/ }).first()
  // A cold integrity check on the D-drive checkpoints can exceed half an hour.
  await output.or(page.getByRole('alert')).first().waitFor({ timeout: 7200000 })
  if (!await output.isVisible()) throw Error(await page.getByRole('alert').first().innerText())
  const artifacts = await fetch(api + '/jobs/' + job.id + '/artifacts').then(r => r.json())
  const finished = await fetch(api + '/jobs/' + job.id).then(r => r.json())
  assert.equal(finished.status, 'done')
  assert.equal(artifacts.length, entry === 'photodump' ? 4 : 1)
  const artifact = artifacts[0]
  const request = JSON.parse(artifact.request_json)
  assert.deepEqual(JSON.parse(finished.request_json), request)
  assert.equal(artifact.pipeline, 'freefield.' + entry)
  if (entry === 'depth-map') assert.deepEqual([request.map, request.detail], [overrides.map ?? map, Number(overrides.detail ?? detail)])
  for (const [field, value] of Object.entries(overrides)) assert.deepEqual(request[field], value)
  if (parents.length) assert.deepEqual(JSON.parse(artifact.parent_ids), parents)
  // Reopening the first result's request clears the job row. Inspect its siblings first.
  for (const item of [...artifacts.slice(1), artifact]) {
    await page.getByRole('button', { name: new RegExp('결과 열기 #' + item.id + '$') }).click()
    const displayed = await page.getByAltText('그림 ' + item.id, { exact: true }).evaluate(async img => {
      await img.decode()
      return [img.currentSrc, img.naturalWidth, img.naturalHeight]
    })
    assert.deepEqual(displayed, [api + '/artifacts/' + item.id + '/file', item.width, item.height])
    if (item.id !== artifact.id) {
      await button('닫기').click()
      await button('Freefield').click()
    }
  }
  await button('이 설정 불러오기').click()
  assert.equal(await workflows.inputValue(), catalogueEntry.id)
  if (stage) assert.ok(await button('영상 워크플로').isVisible())
  for (const input of inputs) assert.equal(await page.locator('#ff-' + input.id).inputValue(), String(request[input.id]))
  for (const control of workflow.inputs.filter(c => !['image', 'video'].includes(c.type))) {
    const field = page.locator('#ff-' + control.id)
    const expected = request[control.id]
    if (control.multiple) {
      for (const option of control.options) {
        const choice = field.getByRole('button', { name: option.label, exact: false })
        assert.equal(await choice.getAttribute('aria-pressed'), String(expected.includes(option.value)))
      }
    } else if (control.type === 'toggle') assert.equal(await field.isChecked(), expected)
    else assert.equal(await field.inputValue(), String(expected))
  }
  await fs.mkdir(out, { recursive: true })
  const outputs = []
  for (const [i, item] of artifacts.entries()) {
    assert.equal(item.pipeline, 'freefield.' + entry)
    assert.deepEqual(JSON.parse(item.parent_ids), parents)
    assert.deepEqual(JSON.parse(item.request_json), request)
    const result = await fetch(api + '/artifacts/' + item.id + '/file')
    assert.ok(result.ok)
    const bytes = Buffer.from(await result.arrayBuffer())
    assert.equal(bytes.toString('hex', 0, 8), '89504e470d0a1a0a')
    const file = i === 0 ? 'output.png' : 'output-' + (i + 1) + '.png'
    await fs.writeFile(path.join(out, file), bytes)
    outputs.push({ id: item.id, file, width: item.width, height: item.height, sha256: createHash('sha256').update(bytes).digest('hex') })
  }
  for (const width of [1440, 400]) {
    await page.setViewportSize({ width, height: 960 })
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.screenshot({ path: path.join(out, 'catalogue-' + width + '.png') })
  }
  assert.deepEqual(errors, [])
  const receipt = { entry, desktop, job: job.id, instance: identity.instance_id, artifact: artifact.id, request,
    parents: JSON.parse(artifact.parent_ids), sources, sha256: outputs[0].sha256, outputs, timings: finished.timings, caseId }
  await fs.writeFile(path.join(out, 'receipt.json'), JSON.stringify(receipt, null, 2))
  if (!['smoke', 'smoke-invert'].includes(entry)) {
    assert.ok(baseline, 'Expected a lab baseline for ' + entry)
    const files = outputs.map(item => path.join(out, item.file))
    execFileSync(process.env.STUDIO_BENCHMARK_PYTHON ?? 'python', ['-X', 'utf8', 'tools/lab.py',
      '--manifest', 'docs/lab/freefield.manifest.json', 'inspect', '--case', caseId ?? baseline.id,
      ...(inputFiles.image ? ['--source', inputFiles.image] : []),
      ...(inputFiles.mask ? ['--mask', inputFiles.mask] : []), ...files], { stdio: 'inherit' })
  }
  console.log(entry, job.id, artifact.id, receipt.sha256)
} finally { await browser.close() }
