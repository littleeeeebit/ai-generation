// Vite on 5173. Synthetic API responses exercise the real cast component.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chromium } from 'playwright'

async function open(page, intercept = async () => {}, cast = null, duplicate = true) {
  await page.routeWebSocket('ws://127.0.0.1:8765/events', () => {})
  let ep = { id: 'scratch-cast', revision: 1, cast, script: { beats_status: 'empty' }, run: null }
  const calls = []
  let nextSlot = 0
  await page.route('http://127.0.0.1:8765/**', async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname, body = req.postDataJSON()
    calls.push({ path, body })
    if (await intercept(route, path)) return
    if (req.method() === 'GET' && path === '/comics/scratch-cast') return route.fulfill({ json: structuredClone(ep) })
    if (path.endsWith('/poster')) return route.fulfill({ contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aG48AAAAASUVORK5CYII=', 'base64') })
    if (path.includes('/appearance')) return route.fulfill({ json: { tags: 'black hair, blue eyes, white shirt, tall' } })
    if (path === '/characters') {
      if (duplicate) { duplicate = false; return route.fulfill({ status: 409, json: { detail: '같은 이름의 캐릭터가 이미 있음' } }) }
      if (body.cast_slot) { ep.cast.find((s) => s.id === body.cast_slot.slot_id).sheet_id = 42; ep.revision++ }
      return route.fulfill({ status: 201, json: { id: 42 } })
    }
    assert.equal(body.expected_revision, ep.revision)
    if (path.endsWith('/cast')) {
      ep.cast ??= []
      for (const gender of ['male', 'female']) {
        while (ep.cast.filter((s) => s.gender === gender).length < body[gender]) ep.cast.push({ id: `slot-${++nextSlot}`, gender, name: '', candidate_count: 1, candidates: [], redraws: [], groups: { hair: '', eyes: '', outfit: '', body: '' } })
      }
    } else if (path.includes('/cast/')) {
      const [, id, action] = path.split('/cast/')[1].match(/^([^/]+)(?:\/(.*))?$/)
      const slot = ep.cast.find((s) => s.id === id)
      if (!action) { slot.name = body.name; slot.candidate_count = body.candidate_count }
      if (action === 'generate') slot.candidates = Array.from({ length: slot.candidate_count }, (_, i) => ({ id: `candidate-${i}`, job_id: i + 1, seed: 70 + i, status: 'done', artifact_id: 100 + i, tags: 'black hair' }))
      if (action === 'pick') {
        slot.chosen_id = body.candidate_id; slot.groups = body.groups
        for (const r of slot.redraws) r.retagged = true
      }
      if (action === 'redraw') {
        const chosen = slot.candidates.find((c) => c.id === slot.chosen_id)
        chosen.artifact_id = 200 + slot.redraws.length
        slot.redraws.push({ job_id: 20 + slot.redraws.length, candidate_id: chosen.id, artifact_id: chosen.artifact_id, status: 'done', retagged: false })
        slot.groups = body.groups
      }
      if (action === 'remove') ep.cast = ep.cast.filter((s) => s.id !== id)
    }
    ep.revision++
    return route.fulfill({ json: structuredClone(ep) })
  })
  await page.goto('http://localhost:5173/tests/cast-harness.html')
  await page.addScriptTag({ type: 'module', content: `import {mount} from '/tests/cast-harness.tsx'; mount(${JSON.stringify(ep)})` })
  await page.getByRole('spinbutton', { name: '남 인원' }).waitFor()
  return calls
}

test('cast creates slots, generates and picks, redraws and retags, shows name conflicts and saves', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    const calls = await open(page)
    await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
    await page.getByRole('article', { name: '인물 1', exact: true }).waitFor()
    await page.getByRole('spinbutton', { name: '여 인원' }).fill('1')
    await page.getByRole('article', { name: '인물 2', exact: true }).waitFor()
    const card = page.getByRole('article', { name: '인물 1', exact: true })
    await card.getByRole('textbox', { name: '인물 1 이름' }).fill('Hana')
    await card.getByRole('spinbutton', { name: '인물 1 후보 수' }).fill('2')
    await card.getByRole('button', { name: '후보 뽑기' }).click()
    const second = card.getByRole('button', { name: '후보 2 선택' })
    await second.click()
    await page.waitForFunction(() => document.querySelector('textarea[aria-label="머리 태그"]')?.value === 'black hair')
    assert.ok(calls.some((x) => x.path === '/artifacts/101/appearance'))
    assert.equal(await second.getAttribute('aria-pressed'), 'true')
    for (let i = 0; i < 4; i++) {
      await card.getByRole('textbox', { name: '옷 태그' }).fill(`blue sweater ${i}`)
      await card.getByRole('button', { name: '같은 시드로 다시 그리기' }).click()
      await page.waitForFunction((n) => document.querySelector('section[aria-label="등장인물"]').textContent.includes(`다시 그리기 ${n}/4`), i + 1)
      await page.waitForFunction(() => document.querySelector('textarea[aria-label="옷 태그"]')?.value === 'white shirt')
    }
    assert.equal(await card.getByRole('button', { name: '같은 시드로 다시 그리기' }).isDisabled(), true)
    assert.equal(calls.filter((x) => x.path.endsWith('/redraw')).length, 4)
    assert.equal(calls.filter((x) => x.path.includes('/appearance')).length, 5)
    await card.getByRole('button', { name: '시트로 저장' }).click()
    await card.locator('input[aria-invalid="true"]').waitFor()
    assert.ok(await card.getByRole('alert').isVisible())
    await card.getByRole('textbox', { name: '인물 1 이름' }).fill('New Hana')
    await card.getByRole('button', { name: '시트로 저장' }).click()
    await card.getByText('시트 #42 · 주연으로 연결됨').waitFor()
    const saved = calls.filter((x) => x.path === '/characters').at(-1).body
    assert.equal(saved.name, 'New Hana')
    assert.deepEqual(saved.references, [203])
    assert.equal(saved.tags, 'black hair, blue eyes, white shirt, tall')
    await card.getByRole('button', { name: '삭제', exact: true }).click()
    assert.equal(calls.filter((x) => x.path === '/characters' && x.body == null).length, 0)
    await page.waitForFunction(() => document.querySelectorAll('article').length === 1)
  } finally { await browser.close() }
})

test('leaving during sheet creation reopens a bound slot without creating a second sheet', async () => {
  const browser = await chromium.launch()
  let release
  try {
    const page = await browser.newPage()
    let entered
    const held = new Promise((resolve) => { release = resolve })
    const started = new Promise((resolve) => { entered = resolve })
    const calls = await open(page, async (_route, path) => {
      if (path === '/characters') { entered(); await held }
      return false
    }, [{ id: 'slot-1', gender: 'female', name: 'Hana', candidate_count: 1,
      chosen_id: 'c', groups: { hair: 'black hair', eyes: '', outfit: '', body: '' },
      candidates: [{ id: 'c', job_id: 1, seed: 70, artifact_id: 100, status: 'done' }], redraws: [] }], false)
    await page.getByRole('button', { name: '시트로 저장' }).click()
    await started
    await page.getByRole('button', { name: 'Leave cast', exact: true }).click()
    const returned = page.waitForResponse((r) => new URL(r.url()).pathname === '/characters')
    release()
    await returned
    await page.getByRole('button', { name: 'Reopen cast', exact: true }).click()
    await page.getByText('시트 #42 · 주연으로 연결됨').waitFor({ timeout: 3000 })
    assert.equal(calls.filter((x) => x.path === '/characters').length, 1)
  } finally { release?.(); await browser.close() }
})

test('leaving the cast while appearance is read cannot submit a late pick', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let release
    const pending = new Promise((resolve) => { release = resolve })
    const calls = await open(page, async (route, path) => {
      if (!path.includes('/appearance')) return false
      await pending
      await route.fulfill({ json: { tags: 'black hair' } })
      return true
    })
    await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
    await page.getByRole('button', { name: '후보 뽑기' }).click()
    await page.getByRole('button', { name: '후보 1 선택' }).click()
    await page.getByRole('button', { name: 'Leave cast' }).click()
    const returned = page.waitForResponse((r) => r.url().includes('/appearance'))
    release()
    await returned
    await page.waitForLoadState('networkidle')
    assert.equal(calls.filter((x) => x.path.endsWith('/pick')).length, 0)
  } finally { await browser.close() }
})

test('reopening a completed redraw retags it once under Strict Mode', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    const calls = await open(page, async () => {}, [{ id: 's', gender: 'male', name: 'Hana', candidate_count: 1,
      chosen_id: 'c', groups: { hair: 'requested hair', eyes: '', outfit: '', body: '' },
      candidates: [{ id: 'c', job_id: 1, seed: 70, artifact_id: 200, status: 'done' }],
      redraws: [{ job_id: 2, candidate_id: 'c', artifact_id: 200, status: 'done', retagged: false }],
    }])
    await page.waitForFunction(() => document.querySelector('textarea[aria-label="머리 태그"]')?.value === 'black hair')
    assert.equal(calls.filter((x) => x.path.endsWith('/pick')).length, 1)
    assert.equal(calls.filter((x) => x.path.endsWith('/appearance')).length, 1)
  } finally { await browser.close() }
})

test('a late name save preserves further typing and generation persists the displayed name', async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    let release, entered
    const held = new Promise((resolve) => { release = resolve })
    const started = new Promise((resolve) => { entered = resolve })
    let first = true
    const calls = await open(page, async (route, path) => {
      if (path.endsWith('/slot-1') && first) { first = false; entered(); await held }
      return false
    })
    await page.getByRole('spinbutton', { name: '남 인원' }).fill('1')
    const name = page.getByRole('textbox', { name: '인물 1 이름' })
    await name.fill('First name')
    await name.press('Tab')
    await started
    await name.fill('Second name')
    const returned = page.waitForResponse((r) => r.url().endsWith('/slot-1'))
    release()
    await returned
    await page.getByRole('button', { name: '후보 뽑기' }).click()
    await page.getByRole('button', { name: '후보 1 선택' }).waitFor()
    assert.equal(await name.inputValue(), 'Second name')
    assert.equal(calls.filter((c) => c.path.endsWith('/slot-1')).at(-1).body.name, 'Second name')
  } finally { await browser.close() }
})
