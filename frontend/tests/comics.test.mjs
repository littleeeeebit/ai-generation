// Run with Vite on port 5173: npm run dev, then npm run test:browser.
// Each browser context uses synthetic API responses; no stored episodes are touched.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'

test('Comics confirms a title, cancels without a request, removes on success and keeps a refused episode', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    await page.routeWebSocket('ws://127.0.0.1:8765/events', () => {})
    const summary = (id, title) => ({ id, title, revision: 1, page_count: 1, updated_at: '2026-11-02T00:00:00Z' })
    let episodes = [summary('idle', 'Idle episode'), summary('running', 'Running episode')]
    const deleted = []
    const refusal = '실행 중인 작업이 있어 에피소드를 삭제할 수 없습니다. 작업이 끝나거나 취소된 후 다시 시도하세요.'
    let releaseDelete
    const pendingDelete = new Promise((resolve) => { releaseDelete = resolve })
    await page.route('http://127.0.0.1:8765/**', async (route) => {
      const { pathname } = new URL(route.request().url())
      if (route.request().method() === 'DELETE') {
        deleted.push(pathname)
        if (pathname === '/comics/running') return route.fulfill({ status: 409, json: { detail: refusal } })
        await pendingDelete
        episodes = episodes.filter((e) => e.id !== 'idle')
        return route.fulfill({ status: 204 })
      }
      const json = pathname === '/comics' ? episodes : pathname === '/artifacts' ? { items: [], next_cursor: null } : pathname === '/health' ? {} : []
      return route.fulfill({ json })
    })
    await page.goto('http://localhost:5173')
    await page.getByRole('button', { name: '만화', exact: true }).click()
    const idle = page.getByRole('button', { name: 'Idle episode 삭제', exact: true })
    const running = page.getByRole('button', { name: 'Running episode 삭제', exact: true })
    await idle.waitFor()
    let navigations = 0
    page.on('framenavigated', (frame) => { if (frame === page.mainFrame()) navigations++ })

    const cancelled = page.waitForEvent('dialog')
    const cancelClick = idle.click()
    const cancel = await cancelled
    assert.equal(cancel.type(), 'confirm')
    assert.ok(cancel.message().includes('Idle episode'))
    await cancel.dismiss()
    await cancelClick
    await running.focus() // A rendered, usable list after cancellation.
    assert.deepEqual(deleted, [])
    assert.ok(await idle.isVisible())

    const confirmed = page.waitForEvent('dialog')
    const confirmClick = idle.click()
    const confirm = await confirmed
    assert.ok(confirm.message().includes('Idle episode'))
    await confirm.accept()
    await confirmClick
    await page.getByRole('button', { name: 'Idle episode 삭제', disabled: true }).waitFor()
    releaseDelete()
    await idle.waitFor({ state: 'detached' })
    assert.deepEqual(deleted, ['/comics/idle'])
    assert.ok(await running.isVisible())
    assert.equal(navigations, 0)

    const refused = page.waitForEvent('dialog')
    const refuseClick = running.click()
    const refusalDialog = await refused
    assert.ok(refusalDialog.message().includes('Running episode'))
    await refusalDialog.accept()
    await refuseClick
    await page.getByRole('alert').waitFor()
    assert.equal(await page.getByRole('alert').innerText(), refusal)
    assert.ok(await running.isVisible())
    assert.ok(await running.isEnabled())
    assert.deepEqual(deleted, ['/comics/idle', '/comics/running'])
    assert.equal(navigations, 0)
  } finally {
    await browser.close()
  }
})
