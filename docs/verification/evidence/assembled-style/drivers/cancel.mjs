// Press the selected panel's "그리기 취소" (cancel drawing) in a visible maximized Chrome. FIXTURE=<episode json name>.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile } from 'node:fs/promises'
const root = 'artifacts/assembled-style', fx = process.env.FIXTURE || 'episode'
const ep = JSON.parse(await readFile(`${root}/${fx}.json`, 'utf8')); const n = Number(process.argv[2] || 1)
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
try {
  const page = await browser.newPage({ viewport: null })
  await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: /만화/ }).first().click()
  await page.getByText(ep.title, { exact: true }).first().click()
  await page.getByRole('list', { name: '쪽 목록' }).getByRole('button', { name: `${n}쪽`, exact: true }).click()
  const canvas = page.locator('.konvajs-content canvas').first(); await canvas.waitFor()
  const box = await canvas.boundingBox(); const p = ep.pages[n - 1].panels.toSorted((a, b) => a.order - b.order)[0]
  const xs = p.polygon.map(q => q[0]), ys = p.polygon.map(q => q[1])
  await canvas.click({ position: { x: (Math.min(...xs) + Math.max(...xs)) / 2 * box.width, y: (Math.min(...ys) + Math.max(...ys)) / 2 * box.height } })
  const button = page.getByRole('button', { name: '그리기 취소', exact: true }); await button.waitFor()
  const [response] = await Promise.all([page.waitForResponse(r => r.request().method() !== 'GET' && /cancel/.test(r.url())), button.click()])
  console.log(JSON.stringify({ page: n, status: response.status(), url: response.url() }))
} finally { await browser.close() }
