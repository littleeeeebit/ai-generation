import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const out = path.resolve('artifacts/panorama/browser')
const edited = JSON.parse(await fs.readFile(path.join(out, 'native-edit.json'), 'utf8'))
const browser = await chromium.launch({ headless: false })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', (error) => errors.push(String(error)))
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const saved = () => page.getByRole('status').filter({ hasText: '저장됨' }).waitFor()
async function exportPng(name) {
  await click('PNG 내보내기')
  const link = page.getByRole('link', { name: '파노라마 PNG', exact: true })
  await link.waitFor({ timeout: 120000 })
  await fs.writeFile(path.join(out, name), Buffer.from(await (await fetch(await link.getAttribute('href'))).arrayBuffer()))
}
try {
  await page.goto('http://127.0.0.1:5173')
  await click('파노라마')
  await page.getByLabel('파노라마 선택').selectOption(edited.scene.id)
  await saved()
  await exportPng('native-roundtrip.png')
  await page.getByAltText('펼친 파노라마').scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(out, 'native-roundtrip-editor.png') })
  await click('새 파노라마'); await saved()
  await page.getByLabel('배경 불러오기', { exact: true }).setInputFiles(path.resolve('artifacts/panorama/fixtures/half.png'))
  await page.getByRole('status').filter({ hasText: '저장 안 됨' }).waitFor()
  assert.equal(await page.getByLabel('파노라마 범위').inputValue(), '180')
  await page.getByLabel('카메라 상하').fill('80')
  await page.getByLabel('카메라 회전').fill('-30')
  await page.getByLabel('카메라 너비').fill('768')
  await page.getByLabel('카메라 높이').fill('1024')
  await click('저장'); await saved()
  await click('현재 뷰 캡처')
  await page.getByAltText('저장된 캡처').waitFor({ timeout: 120000 })
  await click('원본 캡처 되넣기'); await saved()
  await exportPng('half-roundtrip.png')
  await page.getByAltText('카메라 미리보기').scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(out, 'half-pole-roll.png') })
  assert.deepEqual(errors, [])
} finally { await browser.close() }

const desktop = await chromium.connectOverCDP('http://127.0.0.1:9223')
const native = desktop.contexts()[0].pages()[0]
try {
  await native.reload()
  await native.setViewportSize({ width: 1440, height: 1000 })
  await native.getByRole('button', { name: '파노라마', exact: true }).click()
  const previous = JSON.parse(await fs.readFile('artifacts/panorama/desktop-check/receipt.json', 'utf8'))
  await native.getByLabel('파노라마 선택').selectOption(previous.scene)
  await native.getByLabel('수정 프롬프트').fill('Change the roofs to blue.')
  const rejected = native.waitForResponse((r) => r.url().endsWith('/generate') && r.request().method() === 'POST')
  await native.getByRole('button', { name: '수정 생성', exact: true }).click()
  const response = await rejected
  assert.equal(response.status(), 422)
  const reason = await response.text()
  assert.match(reason, /Missing pinned Qwen models/)
  await native.getByRole('alert').waitFor()
  await native.getByRole('button', { name: '모델 관리', exact: true }).click()
  await native.getByRole('heading', { name: 'Qwen-Image 2.1 (INT8 ConvRot)', exact: true }).waitFor()
  const command = native.getByText('python tools/fetch_models.py qwen21-transformer', { exact: true })
  await command.scrollIntoViewIfNeeded()
  await native.screenshot({ path: 'artifacts/panorama/desktop-check/missing-model-recovery.png' })
  await fs.writeFile(path.join(out, 'saved-check.json'), JSON.stringify({ nativeEdit: edited.job.id, halfSphere: true,
    pole: 80, roll: -30, aspect: [768, 1024], missingModelStatus: response.status(), reason, errors }, null, 2))
  console.log('passed: generated reinsertion export, 180-degree pole/roll capture, native missing-model recovery')
} finally { await desktop.close() }
