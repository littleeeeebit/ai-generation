// Run with Vite on port 5173: npm run dev, then npm run test:browser.
// The episode editor's settings column against a one-page fixture episode; every API response is
// synthetic, so no stored episode is touched.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { chromium } from 'playwright'

const episode = JSON.parse(await readFile(new URL('./fixtures/episode-settings.json', import.meta.url), 'utf8'))
const API = 'http://127.0.0.1:8765'

async function openEditor(width) {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width, height: 900 } })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.routeWebSocket('ws://127.0.0.1:8765/events', () => {})
  await page.route(`${API}/**`, (route) => {
    const { pathname } = new URL(route.request().url())
    const get = route.request().method() === 'GET'
    if (get && pathname === '/comics') return route.fulfill({ json: [{ id: episode.id, title: episode.title, revision: episode.revision, page_count: 1, updated_at: episode.updated_at }] })
    if (get && pathname === `/comics/${episode.id}`) return route.fulfill({ json: episode })
    if (get && pathname === '/artifacts') return route.fulfill({ json: { items: [], next_cursor: null } })
    if (get && pathname === `/comics/${episode.id}/stamp`) return route.fulfill({ json: { stamp: String(episode.revision) } })
    if (get && pathname === '/comic-dependencies') return route.fulfill({ json: { instance_id: 'fixture', models_directory: 'C:/scratch/models', ready: true, dependencies: [], installation: { status: 'idle', downloaded: 0, total: null, error: null } } })
    if (get && pathname === '/health') return route.fulfill({ json: {} })
    if (get && ['/loras', '/locations', '/comic-poses', '/characters'].includes(pathname)) return route.fulfill({ json: [] })
    return route.fulfill({ status: get ? 404 : 422, json: { detail: 'not part of this check' } })
  })
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '만화', exact: true }).click()
  await page.getByText(episode.title).first().click()
  await page.getByRole('heading', { name: episode.title }).waitFor()
  return { browser, page, errors }
}

const column = (page) => page.getByRole('complementary', { name: '설정' })
const activeTab = (page) => page.locator('[role=tab][aria-selected=true]').innerText()
// Where the active tab's controls start, against the column's visible top (0 = at the top, < 0 = hidden above).
const startOffset = (page) => column(page).evaluate((box) => {
  const panel = box.querySelector('[role=tabpanel]:not([hidden])')
  const bar = box.querySelector('[role=tablist]').getBoundingClientRect()
  return Math.round(panel.getBoundingClientRect().top - bar.bottom)
})
const scrollToEnd = (page) => column(page).evaluate((box) => { box.scrollTop = box.scrollHeight })
// A point inside the first panel's frame, on the page canvas: centre across, 70 % down.
async function firstFrame(page) {
  const [first] = [...episode.pages[0].panels].sort((a, b) => a.order - b.order)
  const xs = first.polygon.map(([x]) => x), ys = first.polygon.map(([, y]) => y)
  const canvas = page.locator(`div[aria-label^="1쪽,"] canvas`).first()
  await canvas.scrollIntoViewIfNeeded()
  const box = await canvas.boundingBox()
  return {
    x: box.x + box.width * (Math.min(...xs) + Math.max(...xs)) / 2,
    y: box.y + box.height * (Math.min(...ys) + 0.7 * (Math.max(...ys) - Math.min(...ys))),
  }
}

test('every tab change shows the tab from its start after scrolling deep into 고급', async () => {
  const { browser, page, errors } = await openEditor(1440)
  try {
    const tab = (name) => page.getByRole('tab', { name, exact: true })
    await page.locator('aside summary', { hasText: '고급' }).click()
    // [the way the tab changes, the tab shown before it, the tab it should show]
    const forms = [
      ['a click on the 대본 tab', '고른 것', '대본', () => tab('대본').click()],
      ['a click on the 이 쪽 tab', '대본', '이 쪽', () => tab('이 쪽').click()],
      ['a click on the 고른 것 tab', '이 쪽', '고른 것', () => tab('고른 것').click()],
      ['the arrow key on the tabs', '고른 것', '이 쪽', async () => { await tab('고른 것').focus(); await page.keyboard.press('ArrowRight') }],
      ['a row of the object list', '이 쪽', '고른 것', () => page.getByRole('navigation', { name: '1쪽의 개체' }).getByRole('button', { name: /^1 · / }).first().click()],
      ['a frame on the page canvas', '대본', '고른 것', async () => { const at = await firstFrame(page); await page.mouse.click(at.x, at.y) }],
    ]
    for (const [form, from, to, act] of forms) {
      await tab(from).click()
      await page.waitForTimeout(800) // the switch's own scroll settles first
      await scrollToEnd(page)
      await page.waitForTimeout(300)
      const deep = await startOffset(page)
      assert.ok(deep < -200, `${form}: the column starts deep in 고급 (${deep})`)
      await act()
      await page.waitForFunction(() => {
        const box = document.querySelector('aside[aria-label="설정"]')
        const panel = box.querySelector('[role=tabpanel]:not([hidden])')
        return panel.getBoundingClientRect().top >= box.querySelector('[role=tablist]').getBoundingClientRect().bottom - 1
      }, null, { timeout: 3000 }).catch(() => {})
      assert.equal(await activeTab(page), to, form)
      assert.ok(await startOffset(page) >= -1, `${form}: the ${to} tab's controls start in view`)
    }
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})

test('below lg, selecting a frame on the page keeps the editor where it is', async () => {
  const { browser, page, errors } = await openEditor(900)
  try {
    const scroller = page.locator('aside[aria-label="설정"]').locator('xpath=..')
    const at = await firstFrame(page)
    await page.waitForTimeout(300)
    const before = await scroller.evaluate((el) => el.scrollTop)
    await page.mouse.click(at.x, at.y)
    await page.getByText('1컷 프롬프트').waitFor({ state: 'attached' })
    await page.waitForTimeout(800)
    assert.equal(await activeTab(page), '고른 것')
    assert.equal(await scroller.evaluate((el) => el.scrollTop), before)
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})
