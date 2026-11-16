// Download each listed page's PNG with the editor's export button, in a visible maximized Chrome.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile, writeFile } from 'node:fs/promises'
const root = 'artifacts/assembled-style'
const ep = JSON.parse(await readFile(`${root}/${process.env.FIXTURE || "episode"}.json`, 'utf8'))
const browser = await chromium.launch({ headless: false, args: ['--start-maximized'] })
const receipts = []
try {
  for (const n of process.argv.slice(2).map(Number)) {
    const page = await browser.newPage({ viewport: null, acceptDownloads: true })
    let anyway = false
    const errors = []; page.on('pageerror', e => errors.push(e.message))
    const previewReady = page.waitForResponse(r => r.url().endsWith('/preview') && r.status() === 200 && r.request().method() === 'POST' &&
      r.request().postDataJSON()?.page?.id === ep.pages[n - 1].id, { timeout: 45000 })
    await page.goto('http://localhost:5173', { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: /만화/ }).first().click()
    await page.getByText(ep.title, { exact: true }).first().click()
    await page.getByRole('list', { name: '쪽 목록' }).getByRole('button', { name: `${n}쪽`, exact: true }).click()
    const preview = await (await previewReady).json()
    if (!preview.svg.includes('data:image/png;base64')) throw new Error('Preview has no embedded artwork')
    await page.locator('.konvajs-content canvas').first().screenshot({ path: `${root}/fresh/${process.env.FIXTURE || "episode"}-page-${n}-preview.png` })
    await page.getByRole('tab', { name: '이 쪽', exact: true }).click()
    await page.locator('summary').filter({ hasText: /^고급$/ }).click()
    const section = page.getByRole('region', { name: '내보내기', exact: true }).last()
    await section.waitFor()
    const button = section.getByRole('button', { name: 'PNG 내보내기', exact: true })
    await button.waitFor()
    for (let i = 0; i < 5 && await button.isDisabled(); i++) await page.waitForTimeout(1000)
    if (process.env.ANYWAY && await button.isDisabled()) { await section.getByText(/그래도 내보내기/).click(); await page.waitForTimeout(500); anyway = true }
    if (await button.isDisabled()) { await page.screenshot({ path: `${root}/fresh/${process.env.FIXTURE || "episode"}-page-${n}-blocked.png` }); throw new Error(`page ${n}: export blocked: ` + (await section.innerText())) }
    const [download] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), button.click()])
    await download.saveAs(`${root}/fresh/${process.env.FIXTURE || "episode"}-page-${n}-export.png`)
    await page.screenshot({ path: `${root}/fresh/${process.env.FIXTURE || "episode"}-page-${n}-export-ui.png` })
    receipts.push({ page: n, export_anyway: anyway, file: `${root}/fresh/${process.env.FIXTURE || "episode"}-page-${n}-export.png`, errors })
    await page.close()
  }
} finally { await browser.close() }
await writeFile(`${root}/fresh/export-receipt-${process.env.FIXTURE || "episode"}.json`, JSON.stringify(receipts, null, 2))
console.log(JSON.stringify(receipts))
