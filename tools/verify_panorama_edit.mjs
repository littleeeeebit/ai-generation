// A real queued edit, initiated and reinserted through the production Panorama controls.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const out = path.resolve('artifacts/panorama/browser')
const previous = JSON.parse(await fs.readFile(path.join(out, 'receipt.json'), 'utf8'))
const browser = await chromium.launch({ headless: false })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (error) => errors.push(String(error)))
const api = async (route) => {
  const response = await fetch(`http://127.0.0.1:8765${route}`)
  assert.equal(response.status, 200)
  return response.json()
}
let job
try {
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '파노라마', exact: true }).click()
  await page.getByLabel('파노라마 선택').selectOption(previous.scene)
  await page.getByLabel('수정 프롬프트').fill('Change the red roofs of the houses to blue. Keep the houses, sky, ground and yellow circular sticker in exactly the same positions. Preserve the simple flat illustration style.')
  const response = page.waitForResponse((r) => r.url().endsWith(`/panoramas/${previous.scene}/generate`) && r.request().method() === 'POST', { timeout: 600000 })
  await page.getByRole('button', { name: '수정 생성', exact: true }).click()
  const submitted = await response
  assert.equal(submitted.status(), 200, await submitted.text())
  job = await submitted.json()
  await fs.writeFile(path.join(out, 'edit-running.json'), JSON.stringify({ job: job.id, scene: previous.scene }))
  const deadline = Date.now() + 30 * 60 * 1000
  while (['queued', 'running'].includes(job.status) && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 10000))
    job = await api(`/jobs/${job.id}`)
    console.log(JSON.stringify({ id: job.id, status: job.status, progress: job.progress, error: job.error }))
  }
  assert.equal(job.status, 'done', job.error || 'native edit exceeded its bounded check')
  const artifacts = await api(`/jobs/${job.id}/artifacts`)
  assert.equal(artifacts.length, 1)
  await page.getByAltText(`수정 결과 ${job.id}`).waitFor({ timeout: 30000 })
  await page.getByAltText(`수정 결과 ${job.id}`).scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(out, 'native-edit.png') })
  await page.getByRole('button', { name: '수정 결과 되넣기', exact: true }).last().click()
  await page.getByRole('status').filter({ hasText: '저장됨' }).waitFor()
  const scene = await api(`/panoramas/${previous.scene}`)
  assert.equal(scene.scene.stickers.at(-1).asset, artifacts[0].id)
  assert.deepEqual(scene.scene.stickers.at(-1).camera, JSON.parse(previous.capture.camera))
  await page.getByRole('button', { name: 'PNG 내보내기', exact: true }).click()
  const link = page.getByRole('link', { name: '파노라마 PNG', exact: true })
  await link.waitFor({ timeout: 600000 })
  await fs.writeFile(path.join(out, 'native-roundtrip.png'), Buffer.from(await (await fetch(await link.getAttribute('href'))).arrayBuffer()))
  assert.deepEqual(errors, [])
  await fs.writeFile(path.join(out, 'native-edit.json'), JSON.stringify({ job, artifacts, scene, errors }, null, 2))
  for (const name of ['native-edit.json', 'native-edit.png', 'native-roundtrip.png']) {
    const extension = path.extname(name)
    await fs.copyFile(path.join(out, name), path.join(out, `${name.slice(0, -extension.length)}-${job.id}${extension}`))
  }
  console.log(JSON.stringify({ status: 'passed', job: job.id, scene: scene.id }))
} catch (error) {
  if (job && ['queued', 'running'].includes(job.status)) await fetch(`http://127.0.0.1:8765/jobs/${job.id}`, { method: 'DELETE' })
  await page.screenshot({ path: path.join(out, 'native-edit-failed.png') })
  await fs.writeFile(path.join(out, `native-edit-failed-${job?.id ?? 'submit'}.json`), JSON.stringify({ job, errors, failure: String(error) }, null, 2))
  throw error
} finally { await browser.close() }
