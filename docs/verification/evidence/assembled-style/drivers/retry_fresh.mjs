// Press "저장한 단계부터 검사·처리" (saved-stage processing) for a page, in a visible maximized Chrome.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile, writeFile } from 'node:fs/promises'
const root = 'artifacts/assembled-style'
const ep = JSON.parse(await readFile(`${root}/${process.env.FIXTURE || "episode"}.json`, 'utf8'))
const n = Number(process.argv[2])
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
try {
  const page = await browser.newPage({ viewport: null })
  const errors = []; page.on('pageerror', e => errors.push(e.message))
  await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: /만화/ }).first().click()
  await page.getByText(ep.title, { exact: true }).first().click()
  await page.getByRole('list', { name: '쪽 목록' }).getByRole('button', { name: `${n}쪽`, exact: true }).click()
  const canvas = page.locator('.konvajs-content canvas').first(); await canvas.waitFor()
  const box = await canvas.boundingBox(); const p = ep.pages[n - 1].panels.toSorted((a, b) => a.order - b.order)[0]
  const xs = p.polygon.map(q => q[0]), ys = p.polygon.map(q => q[1])
  await canvas.click({ position: { x: (Math.min(...xs) + Math.max(...xs)) / 2 * box.width, y: (Math.min(...ys) + Math.max(...ys)) / 2 * box.height } })
  const button = page.getByRole('button', { name: '저장한 단계부터 검사·처리', exact: true }); await button.waitFor({ timeout: 240000 }); for (let i = 0; i < 120 && await button.isDisabled(); i++) await page.waitForTimeout(1000)
  const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/runs') && r.request().method() === 'POST'), button.click()])
  const result = await response.json()
  await writeFile(`${root}/fresh/page-${n}-retry-${Date.now()}.json`, JSON.stringify({ status: response.status(), result, errors }, null, 2))
  console.log(JSON.stringify({ page: n, status: response.status(), result, errors }))
} finally { await browser.close() }
