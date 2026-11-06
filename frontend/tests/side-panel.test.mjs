// Vite on 5173. The production side-panel screens against synthetic API responses, in a headless
// window of the given width (no emulated viewport; headless ignores a device scale factor).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'

const WIDE = 1920, NARROW = 980 // docked beside the content; covering the screen below 1024

const sheet = (id, name, screen) => ({ id, name, tags: `${name} tags`, note: '', references: [],
  loras: screen === 'locations' ? { anima: [] } : {}, warnings: [] })

/** Opens `screen` in the harness; `hold` delays the answer to PATCH of sheet 1 until released. */
async function open(width, screen, hold = null) {
  const browser = await chromium.launch({ args: [`--window-size=${width},1080`] })
  const page = await browser.newPage({ viewport: null })
  await page.routeWebSocket('ws://127.0.0.1:8765/events', () => {})
  const list = [sheet(1, 'sheet A', screen), sheet(2, 'sheet B', screen)]
  await page.route('http://127.0.0.1:8765/**', async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === 'PATCH') {
      if (hold && path.endsWith('/1')) await hold
      return route.fulfill({ json: { ...list.find((s) => path.endsWith(`/${s.id}`)), ...req.postDataJSON() } })
    }
    return route.fulfill({ json: path === `/${screen}` ? list : [] })
  })
  await page.goto('http://localhost:5173/tests/panels-harness.html')
  await page.addScriptTag({ type: 'module', content: `import {mount} from '/tests/panels-harness.tsx'; mount(${JSON.stringify(screen)})` })
  // A real window resize, as a user dragging the window edge; the page lays out at the new width.
  const cdp = await page.context().newCDPSession(page)
  const { windowId } = await cdp.send('Browser.getWindowForTarget')
  const resize = async (to) => {
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { width: to, height: 1080 } })
    await page.waitForFunction((w) => innerWidth === w, to)
  }
  return { browser, page, resize }
}

const opener = (page, screen) => screen === 'bare'
  ? page.getByRole('button', { name: 'opener', exact: true })
  : page.locator('ul button').first()
const focusInPanel = (page) => page.evaluate(() => !!document.activeElement?.closest('aside'))

for (const screen of ['bare', 'characters', 'locations']) {
  test(`a panel that covers the screen keeps focus inside and returns it on close: ${screen}`, async () => {
    const { browser, page } = await open(NARROW, screen)
    try {
      assert.ok(await page.evaluate(() => innerWidth < 1024))
      const from = opener(page, screen)
      await from.focus()
      await page.keyboard.press('Enter')
      await page.getByRole('complementary').waitFor()
      assert.ok(await focusInPanel(page), 'focus moved into the panel')
      for (const key of [...Array(12).fill('Tab'), ...Array(12).fill('Shift+Tab')]) {
        await page.keyboard.press(key)
        assert.ok(await focusInPanel(page), `${key} kept focus inside the panel`)
      }
      await page.keyboard.press('Escape')
      await page.getByRole('complementary').waitFor({ state: 'detached' })
      assert.ok(await from.evaluate((el) => el === document.activeElement), 'focus returned to the opener')
    } finally {
      await browser.close()
    }
  })
}

for (const screen of ['bare', 'characters', 'locations']) {
  test(`an open docked panel that comes to cover the screen takes focus and gives it back: ${screen}`, async () => {
    const { browser, page, resize } = await open(WIDE, screen)
    try {
      const from = opener(page, screen)
      await from.focus()
      await page.keyboard.press('Enter')
      const panel = page.getByRole('complementary')
      await panel.waitFor()
      const title = await panel.getAttribute('aria-label')
      // Focus left on a background control, as on a gallery tile after opening its drawer; Enter
      // there would open the other sheet.
      const behind = screen === 'bare' ? page.getByRole('button', { name: 'behind 1' }) : page.locator('ul button').nth(1)
      await behind.focus()
      await resize(NARROW)
      await page.waitForFunction(() => !!document.activeElement?.closest('aside'))
      await page.keyboard.press('Enter')
      assert.equal(await panel.getAttribute('aria-label'), title, 'Enter reached no control behind the panel')
      await behind.evaluate((el) => el.focus())
      assert.ok(await focusInPanel(page), 'focus sent behind the panel came back into it')
      await page.keyboard.press('Escape')
      await panel.waitFor({ state: 'detached' })
      assert.ok(await behind.evaluate((el) => el === document.activeElement), 'focus returned to where it was before the panel covered it')
    } finally {
      await browser.close()
    }
  })

  test(`a full-screen panel that becomes docked still returns focus on close: ${screen}`, async () => {
    const { browser, page, resize } = await open(NARROW, screen)
    try {
      const from = opener(page, screen)
      await from.focus()
      await page.keyboard.press('Enter')
      const panel = page.getByRole('complementary')
      await panel.waitFor()
      await resize(WIDE)
      assert.ok(await focusInPanel(page))
      await page.keyboard.press('Escape')
      await panel.waitFor({ state: 'detached' })
      assert.ok(await from.evaluate((el) => el === document.activeElement), 'focus returned to the opener')
    } finally {
      await browser.close()
    }
  })
}

test('a docked panel beside the content does not take or hold focus', async () => {
  const { browser, page } = await open(WIDE, 'bare')
  try {
    assert.ok(await page.evaluate(() => innerWidth >= 1024))
    const from = opener(page, 'bare')
    await from.focus()
    await page.keyboard.press('Enter')
    await page.getByRole('complementary').waitFor()
    assert.ok(await from.evaluate((el) => el === document.activeElement))
    await page.keyboard.press('Tab')
    assert.equal(await page.evaluate(() => document.activeElement?.textContent), 'behind 2')
  } finally {
    await browser.close()
  }
})

for (const screen of ['characters', 'locations']) {
  test(`a late save answer closes only the editor that saved: ${screen}`, async () => {
    let release
    const { browser, page } = await open(WIDE, screen, new Promise((r) => { release = r }))
    try {
      const cards = page.locator('ul button')
      await cards.nth(0).click()
      await page.getByRole('complementary', { name: 'sheet A' }).waitFor()
      const sent = page.waitForRequest((r) => r.method() === 'PATCH')
      await page.getByRole('button', { name: '저장', exact: true }).click()
      await sent
      await cards.nth(1).click()
      const b = page.getByRole('complementary', { name: 'sheet B' })
      await b.waitFor()
      await b.getByRole('textbox', { name: '태그' }).fill('unsaved edit')
      const refetched = page.waitForRequest((r) => r.method() === 'GET' && new URL(r.url()).pathname === `/${screen}`)
      release()
      await refetched
      await page.waitForTimeout(300)
      assert.ok(await b.isVisible(), "A's answer left B's editor open")
      assert.equal(await b.getByRole('textbox', { name: '태그' }).inputValue(), 'unsaved edit')
      await page.getByRole('button', { name: '저장', exact: true }).click()
      await b.waitFor({ state: 'detached' })
    } finally {
      await browser.close()
    }
  })
}
