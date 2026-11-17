// Browser acceptance against this task's scratch backend; all assertions inspect actual state.
import assert from 'node:assert/strict'
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const root = process.env.DIALOGUE_VERIFICATION_RESULTS ?? fileURLToPath(new URL('../artifacts/dialogue-action-roles/review-r1/results/korean-first/', import.meta.url))
await mkdir(root, { recursive: true })
const action = process.argv[2]
assert(['seed', 'inspect', 'generate', 'accept', 'export'].includes(action))
const api = async (path, method = 'GET', body) => {
  const response = await fetch(`http://127.0.0.1:10765${path}`, { method,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) })
  const value = await response.json()
  assert(response.ok, `${method} ${path}: ${response.status} ${JSON.stringify(value)}`)
  return value
}
if (action === 'seed') {
  const held = await readFile(`${root}/episode.json`, 'utf8').then(JSON.parse).catch(() => null)
  if (!held) assert.equal((await api('/comics')).length, 0, 'seed only an empty task-owned store')
  const mina = held ? { id: held.sheets.find((s) => s.name === '미나').id }
    : await api('/characters', 'POST', { name: '미나', tags: '1girl, red hair, green jacket' })
  const jun = held ? { id: held.sheets.find((s) => s.name === '준').id }
    : await api('/characters', 'POST', { name: '준', tags: '1boy, black hair, blue hoodie' })
  let ep = held ? await api(`/comics/${held.id}`) : await api('/comics', 'POST', { title: '짐을 들어 줄까?', page_count: 1 })
  const summaries = [
    '가게 앞에서 준이 커다란 상자를 든 채 잠시 멈춘다. 미나가 무거워 보이는 짐을 나눠 들어 주겠다고 제안한다. 미나가 행동하고 준이 도움을 받는 장면이며, 준에게 자기 짐을 들어 달라는 부탁이 아니다.',
    '미나가 바닥에 내려놓은 가방을 가리키며 준에게 잠깐 들어 달라고 부탁한다. 준이 행동하고 미나가 도움을 받는다. 둘 다 어떤 가방을 말하는지 보고 있으므로 대사로 물건의 소유자를 설명할 필요는 없다.',
    '준이 손을 내밀자 미나는 준이 자기 가방을 들어 줄 필요는 없다고 거절한다. 미나가 도움을 받지 않겠다는 말이며 준을 돕지 않겠다는 말이 아니다.',
    '준은 커다란 상자 때문에 두 손이 꽉 차서 미나의 짐까지 맡을 수 없다고 말한다. 준이 행동할 수 없고 미나가 도움을 받지 못한다. 못 돕는다는 뜻과 손이 차 있다는 이유를 유지한다.',
    '준은 조금 전까지 미나의 짐을 계속 나르고 있던 일을 속으로 회상한다. 준이 행동하고 미나가 도움을 받았으며, 과거에 계속 돕고 있었다는 뜻이다. 화자는 준이며 속말로 쓴다.',
  ]
  ep = await api(`/comics/${ep.id}/beats`, 'PUT', { expected_revision: ep.revision,
    beats: { beats: summaries.map((summary) => ({ summary, scene_hint: '가게 앞 오후', purpose: '도움의 방향을 분명히 함', cast_refs: [mina.id, jun.id] })) } })
  ep = await api(`/comics/${ep.id}/stages/beats/accept`, 'POST', { expected_revision: ep.revision, input_hash: ep.script.beats_hash })
  await writeFile(`${root}/episode.json`, JSON.stringify(ep, null, 2))
  ep = await api(`/comics/${ep.id}/page-split`, 'PUT', { expected_revision: ep.revision, split: { pages: [{
    id: ep.pages[0].id, index: 0, side: 'left', beat_ids: ep.script.beats.beats.map((b) => b.id),
    summary: '가게 앞에서 두 친구 미나와 준이 짐을 옮긴다. 다섯 비트를 각각 한 컷씩 그려 제안, 부탁, 거절, 불가능, 준이 과거에 미나를 돕고 있었던 회상을 보여 준다. 둘은 서로 반말을 쓴다.',
    target_panel_count: 5,
  }] } })
  ep = await api(`/comics/${ep.id}/stages/pages/accept`, 'POST', { expected_revision: ep.revision, input_hash: ep.script.split_hash })
  await writeFile(`${root}/episode.json`, JSON.stringify(ep, null, 2))
  console.log(JSON.stringify({ episode: ep.id, beats: ep.script.beats_status, split: ep.script.split_status, panels: ep.pages[0].panels.length }))
  process.exit(0)
}

let ep = JSON.parse(await readFile(`${root}/episode.json`, 'utf8'))
const browser = await chromium.launch({ headless: false })
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, acceptDownloads: true })
const errors = [], clicks = [], requests = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('response', (r) => {
  if (r.status() >= 400) errors.push(`${r.status()} ${r.url()}`)
  if (r.url().startsWith('http://127.0.0.1:10765/')) requests.push({ method: r.request().method(), url: r.url(), status: r.status() })
})
const click = async (target, label) => { await target.click(); clicks.push(label) }
try {
  await page.goto('http://localhost:5173', { waitUntil: 'domcontentloaded', timeout: 60000 })
  const marker = page.locator('meta[name="verification-head"]')
  const buildHead = process.env.DIALOGUE_VERIFICATION_RESULTS
    ? await marker.getAttribute('content')
    : await marker.getAttribute('content', { timeout: 1000 }).catch(() => null)
  await click(page.getByRole('button', { name: '만화', exact: true }), 'Comics')
  await click(page.getByRole('button', { name: new RegExp(`^${RegExp.escape(ep.title)}\\s+1쪽`) }), 'Open scratch episode')
  await click(page.getByRole('tab', { name: '대본', exact: true }), 'Script tab')
  await click(page.getByRole('button', { name: /^컷 대본,/ }), 'Panel script stage')
  if (action === 'generate') {
    const form = page.getByRole('form', { name: '컷 대본 만들기' })
    await click(form.getByRole('combobox', { name: '쓰는 모델', exact: true }), 'Choose provider')
    await click(page.getByRole('option', { name: /^Gemini \(/ }), 'Gemini')
    await click(form.getByRole('combobox', { name: 'Model', exact: true }), 'Choose model')
    await click(page.getByRole('option', { name: 'gemini-3.5-flash-lite', exact: true }), 'gemini-3.5-flash-lite')
    const [response] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith(`/comics/${ep.id}/runs`) && r.request().method() === 'POST', { timeout: 180000 }),
      click(form.getByRole('button', { name: /^(컷 대본 만들기|다시 만들기)$/ }), 'Generate panel script with approved model'),
    ])
    assert.equal(response.status(), 202)
    const { run_id: runId } = await response.json()
    const deadline = Date.now() + 180000
    do {
      ep = await api(`/comics/${ep.id}`)
      if (ep.script.panels_run?.id === runId && ['review', 'failed', 'cancelled', 'stale'].includes(ep.script.panels_run.status)) break
      assert(Date.now() < deadline, 'panel job did not finish within three minutes')
      await new Promise((resolve) => setTimeout(resolve, 500))
    } while (true)
    await writeFile(`${root}/episode-generated.json`, JSON.stringify(ep, null, 2))
    assert.equal(ep.script.panels_status, 'review', JSON.stringify(ep.script.panels_run))
    assert.equal(ep.script.panels_run.status, 'review')
    await page.getByRole('region', { name: '컷 대본', exact: true }).getByRole('button', { name: '확정', exact: true }).waitFor()
  } else if (action === 'accept') {
    ep = await api(`/comics/${ep.id}`)
    if (ep.script.panels_status !== 'accepted') {
      const region = page.getByRole('region', { name: '컷 대본', exact: true })
      await click(region.getByRole('button', { name: '확정', exact: true }), 'Accept generated panel script')
    }
    await page.waitForFunction(async (id) => (await fetch(`http://127.0.0.1:10765/comics/${id}`).then((r) => r.json())).script.panels_status === 'accepted', ep.id)
    await page.reload()
    await click(page.getByRole('button', { name: '만화', exact: true }), 'Comics after reload')
    await click(page.getByRole('button', { name: new RegExp(`^${RegExp.escape(ep.title)}\\s+1쪽`) }), 'Reopen saved episode')
    await click(page.getByRole('tab', { name: '대본', exact: true }), 'Script after reload')
    await click(page.getByRole('button', { name: /^컷 대본,/ }), 'Panel script after reload')
    ep = await api(`/comics/${ep.id}`)
    assert.equal(ep.script.panels_status, 'accepted')
    assert.deepEqual(ep.script.panels, ep.script.panels_run.result)
    const calls = JSON.parse(await readFile(`${root}/serve-calls.json`, 'utf8'))
    const answer = calls.filter((c) => c.schema === 'SpokenDraft').at(-1).answer.lines
    const retained = new Set(ep.script.panels_run.usage.calls.at(-1).retained?.map((r) => r.key) ?? [])
    assert.deepEqual(ep.script.panels.panels.flatMap((p) => p.lines.map((l) => l.text)),
      answer.map((l) => retained.has(l.key) ? l.source_text : l.text))
    assert.deepEqual(ep.pages[0].panels.flatMap((p) => p.lines), ep.script.panels.panels.flatMap((p) => p.lines))
    await writeFile(`${root}/episode-reopened.json`, JSON.stringify(ep, null, 2))
  } else if (action === 'export') {
    const pre = await api(`/comics/${ep.id}/exports/preflight`, 'POST', { format: 'png' })
    assert.deepEqual(pre.blocking, [])
    assert.deepEqual(pre.attention, [])
    await click(page.locator('summary').filter({ hasText: '고급' }), 'Advanced')
    const region = page.getByRole('region', { name: '내보내기', exact: true }).last()
    const downloaded = page.waitForEvent('download')
    await click(region.getByRole('button', { name: 'PNG 내보내기', exact: true }), 'Export PNG')
    const download = await downloaded
    await download.saveAs(`${root}/dialogue-lettered.png`)
    assert.equal(await download.failure(), null)
    ep = await api(`/comics/${ep.id}`)
    const exported = ep.exports.find((e) => e.format === 'png' && e.status === 'ready')
    assert(exported && !exported.stale)
    const svg = await fetch(`http://127.0.0.1:10765/comics/${ep.id}/pages/${ep.pages[0].id}/svg`).then((r) => r.text())
    await writeFile(`${root}/dialogue-lettered.svg`, svg)
    const actual = await page.evaluate((svg) => {
      const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
      return [...doc.querySelectorAll('text')].map((t) => {
        const lines = []
        for (const span of t.querySelectorAll('tspan[y]')) {
          const y = span.getAttribute('y')
          if (lines.at(-1)?.y === y) lines.at(-1).text += span.textContent
          else lines.push({ y, text: span.textContent })
        }
        return lines.map((l) => l.text).join(' ')
      })
    }, svg)
    assert.deepEqual(actual.slice(0, 5), ep.script.panels.panels.flatMap((p) => p.lines.map((l) => l.text)))
    await writeFile(`${root}/export-readback.json`, JSON.stringify({ exported, text: actual, preflight: pre }, null, 2))
  }
  await page.screenshot({ path: `${root}/browser-${action}.png`, fullPage: true })
  await writeFile(`${root}/browser-${action}.txt`, await page.locator('body').innerText())
  await writeFile(`${root}/browser-${action}.json`, JSON.stringify({ clicks, errors, requests, buildHead }, null, 2))
  assert.deepEqual(errors, [])
  console.log((await page.locator('body').innerText()).slice(-9000))
} catch (error) {
  await page.screenshot({ path: `${root}/browser-${action}-failure.png`, fullPage: true }).catch(() => {})
  console.error((await page.locator('body').innerText()).slice(-9000))
  throw error
} finally {
  await browser.close()
}
