// Mark every panel of a page "Raster frame — remove" in Perimeter artwork, then run saved-stage
// processing, in a visible maximized Chrome. Usage: node classify.mjs <page> <raster|scene ...per panel>
import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile, writeFile } from 'node:fs/promises'
const root = 'artifacts/assembled-style'
const ep = JSON.parse(await readFile(`${root}/${process.env.FIXTURE || 'episode'}.json`, 'utf8'))
const n = Number(process.argv[2]); const marks = Object.fromEntries(process.argv.slice(3).map(a => a.split(':')).map(([o, c]) => [Number(o), c])); const choices = marks
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
try {
  const page = await browser.newPage({ viewport: null })
  const errors = []; page.on('pageerror', e => errors.push(e.message))
  await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: /만화/ }).first().click()
  await page.getByText(ep.title, { exact: true }).first().click()
  await page.getByRole('list', { name: '쪽 목록' }).getByRole('button', { name: `${n}쪽`, exact: true }).click()
  const canvas = page.locator('.konvajs-content canvas').first()
  await canvas.waitFor()
  const panels = ep.pages[n - 1].panels.toSorted((a, b) => a.order - b.order)
  const click = async p => {
    const box = await canvas.boundingBox()
    const xs = p.polygon.map(q => q[0]), ys = p.polygon.map(q => q[1])
    await canvas.click({ position: { x: (Math.min(...xs) + Math.max(...xs)) / 2 * box.width, y: (Math.min(...ys) + Math.max(...ys)) / 2 * box.height } })
  }
  for (const [i, p] of panels.entries()) {
    if (!marks[i + 1]) continue
    await click(p)
    const select = page.locator(`#edge-intent-${p.id}`)
    await select.waitFor({ timeout: 30000 })
    // The draft is saved by the processing action below (EpisodeEditor save()).
    await select.selectOption(marks[i + 1])
    await page.waitForTimeout(300)
  }
  await click(panels[0])
  const button = page.getByRole('button', { name: '저장한 단계부터 검사·처리', exact: true })
  await button.waitFor({ timeout: 120000 }); for (let i = 0; i < 120 && await button.isDisabled(); i++) await page.waitForTimeout(1000)
  const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/runs') && r.request().method() === 'POST'), button.click()])
  const result = await response.json()
  await page.screenshot({ path: `${root}/fresh/${process.env.FIXTURE || 'episode'}-page-${n}-classified-ui.png` })
  await writeFile(`${root}/fresh/${process.env.FIXTURE || 'episode'}-page-${n}-classify-receipt.json`, JSON.stringify({ choices, status: response.status(), result, errors }, null, 2))
  console.log(JSON.stringify({ page: n, status: response.status(), result, errors }))
} finally { await browser.close() }
