// Press the editor's Draw (그리기) button for each listed page, in a visible maximized Chrome.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile, writeFile } from 'node:fs/promises'
const root = 'artifacts/assembled-style'
const ep = JSON.parse(await readFile(`${root}/${process.env.FIXTURE||'episode'}.json`, 'utf8'))
const pages = process.argv.slice(2).map(Number)
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
const page = await browser.newPage({ viewport: null })
const errors = []; page.on('pageerror', e => errors.push(e.message))
await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
await page.getByRole('button', { name: /만화/ }).first().click()
await page.getByText(ep.title, { exact: true }).first().click()
const out = []
for (const n of pages) {
  await page.getByRole('list', { name: '쪽 목록' }).getByRole('button', { name: `${n}쪽`, exact: true }).click()
  const canvas = page.locator('.konvajs-content canvas').first()
  await canvas.waitFor()
  const box = await canvas.boundingBox()
  const p = ep.pages[n - 1].panels.toSorted((a, b) => a.order - b.order)[0]
  const xs = p.polygon.map(q => q[0]), ys = p.polygon.map(q => q[1])
  await canvas.click({ position: { x: (Math.min(...xs) + Math.max(...xs)) / 2 * box.width, y: (Math.min(...ys) + Math.max(...ys)) / 2 * box.height } })
  const draw = page.getByRole('button', { name: /^(다시 )?그리기$/ }).first()
  await draw.waitFor({ timeout: 30000 })
  const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/runs') && r.request().method() === 'POST', { timeout: 300000 }), draw.click({ timeout: 240000 })])
  const result = await response.json()
  out.push({ page: n, status: response.status(), result })
  await page.screenshot({ path: `${root}/${process.env.FIXTURE||'episode'}-page-${n}-fresh-queued.png` })
}
await writeFile(`${root}/draw-receipt-${process.env.FIXTURE||'episode'}-fresh.json`, JSON.stringify({ out, errors }, null, 2))
console.log(JSON.stringify({ out, errors }))
await browser.close()
