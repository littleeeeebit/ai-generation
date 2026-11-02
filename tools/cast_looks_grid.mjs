// Run from the repository root with the scratch backend on 8765 and Vite on 5173.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, readFile, writeFile } from 'node:fs/promises'

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright')
const out = new URL('../artifacts/cast-stage/results/looks-v2/', import.meta.url)
await mkdir(out, { recursive: true })
const seed = 20261102
const common = 'anime screencap, cel shading, flat color, solo, young adult, age 25, portrait, upper body, front view, looking at viewer, standing, neutral expression, white background, simple background, black hair, short hair, brown eyes, white shirt'
const levels = [
  ['plain', 'small eyes, thick eyebrows'],
  ['ordinary', ''],
  ['attractive', { male: 'bishounen', female: 'bishoujo' }],
]
const browser = await chromium.launch({ headless: false })
const records = []
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } })
  const response = await page.request.get('http://127.0.0.1:8765/health')
  assert.ok(response.ok())
  await page.goto('http://localhost:5173')
  await page.getByRole('button', { name: '생성', exact: true }).waitFor()
  await page.getByRole('button', { name: '2:3', exact: true }).click()
  await page.getByRole('spinbutton', { name: '시드', exact: true }).fill(String(seed))
  await page.getByRole('spinbutton', { name: 'CFG 끝', exact: true }).fill('1')
  for (const [gender, genderTags] of [['male', '1boy, male focus'], ['female', '1girl']]) {
    for (const [level, additional] of levels) {
      const tags = typeof additional === 'string' ? additional : additional[gender]
      const prompt = [common, genderTags, tags].filter(Boolean).join(', ')
      await page.getByRole('textbox', { name: '프롬프트', exact: true }).fill(prompt)
      const submitted = page.waitForResponse((r) => r.url().endsWith('/jobs') && r.request().method() === 'POST')
      await page.getByRole('button', { name: '생성', exact: true }).click()
      const submittedResponse = await submitted
      assert.ok(submittedResponse.ok(), await submittedResponse.text())
      const job = await submittedResponse.json()
      const request = JSON.parse(job.request_json)
      assert.equal(request.seed, seed)
      assert.equal(request.prompt, prompt)
      assert.equal(request.expand, null)
      assert.equal(request.batch, 1)
      assert.deepEqual(request.loras, [])
      const deadline = Date.now() + 15 * 60_000
      let done
      while (Date.now() < deadline) {
        done = await (await page.request.get(`http://127.0.0.1:8765/jobs/${job.id}`)).json()
        if (['done', 'failed', 'cancelled'].includes(done.status)) break
        await page.waitForTimeout(2000)
      }
      assert.equal(done.status, 'done', done.error ?? 'render timed out')
      const artifacts = await (await page.request.get(`http://127.0.0.1:8765/jobs/${job.id}/artifacts`)).json()
      assert.equal(artifacts.length, 1)
      const art = artifacts[0]
      const file = `${gender}-${level}.png`
      await writeFile(new URL(file, out), await (await page.request.get(`http://127.0.0.1:8765/artifacts/${art.id}/file`)).body())
      records.push({ gender, level, tags, prompt, seed, job: job.id, artifact: art.id, width: art.width, height: art.height, timings: done.timings, file })
      await writeFile(new URL('looks.json', out), JSON.stringify(records, null, 2) + '\n')
      console.log(`${gender}/${level}: artifact ${art.id}, ${art.width} x ${art.height}`)
    }
  }
  const cards = []
  for (const r of records) {
    const image = (await readFile(new URL(r.file, out))).toString('base64')
    cards.push(`<article><h2>${r.gender} / ${r.level}</h2><img src="data:image/png;base64,${image}"><p>${r.tags || '(no additional looks tags)'}</p><small>Artifact ${r.artifact} / seed ${r.seed}</small></article>`)
  }
  const html = `<!doctype html><meta charset="utf-8"><style>body{font:16px/1.45 Arial;background:#171717;color:#fafafa;padding:20px;margin:0}h1{font-size:22px}h2{font-size:18px;margin:0 0 10px}main{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}article{background:#222;padding:14px}img{width:100%;height:440px;object-fit:contain;background:#fff}p{min-height:48px}small{color:#bbb}header p{min-height:0}</style><header><h1>Revised looks levels — same seed, Anima, 1 MP, 30 steps, CFG 4.5, CFG end 1</h1><p>Shared tags: ${common}</p><p>Male: 1boy, male focus. Female: 1girl. No LoRAs or prompt expansion.</p></header><main>${cards.join('')}</main>`
  await writeFile(new URL('looks.html', out), html)
  await page.setContent(html)
  await page.screenshot({ path: new URL('looks-grid.png', out).pathname.replace(/^\/(\w:)/, '$1'), fullPage: true })
  console.log('PASS: six app-generated images; tagged comparison at artifacts/cast-stage/results/looks-v2/looks-grid.png')
} finally {
  await browser.close()
}
