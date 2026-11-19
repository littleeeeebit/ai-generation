// Drive a scratch Studio, retaining the exact frames and requests used in the check.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const root = path.resolve('artifacts/panorama-world')
const fixtures = path.join(root,'fixtures')
const out = path.join(root, desktop ? 'desktop' : 'browser')
await fs.mkdir(out,{recursive:true})
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({headless:false})
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({viewport:{width:1440,height:960}})
const button = name => page.getByRole('button',{name,exact:true})
const label = name => page.getByLabel(name,{exact:true})
const receipt = {desktop, actions:[], requests:[]}
const click = async name => { await button(name).click(); receipt.actions.push(name) }
const upload = async (name,file) => { await label(name).setInputFiles(path.join(fixtures,file)); receipt.actions.push([name,file]) }
const saved = () => page.getByRole('status').filter({hasText:'저장됨'}).waitFor()
try {
  if (!desktop) await page.goto('http://localhost:5173')
  const [listing] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname === '/panoramas'), click('파노라마')])
  const host = new URL(listing.url()).origin
  const settings = await (await page.request.get(host+'/settings')).json()
  assert.equal(path.resolve(settings.find(s => s.name === 'STUDIO_DATA_DIR').running), path.join(root,'app-check'))
  receipt.host = host
  receipt.source = {pipeline:'t2i.moss', run:'20261117-gpu1', artifact:6, seed:1, size:[1024,1024], inputSize:[512,512]}
  page.on('response', r => { if (r.request().method() === 'POST') receipt.requests.push([new URL(r.url()).pathname,r.status()]) })
  await click('새 파노라마')
  await saved()
  await label('파노라마 이름').fill('Red bicycle · '+(desktop?'desktop':'browser'))
  await upload('원본 사진','bicycle.png')
  await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname === '/jobs' && r.request().method() === 'POST'), click('월드 복원')])
  const sceneId = await label('파노라마 선택').inputValue()
  receipt.scene = sceneId
  const waitJob = async (pipeline) => {
    for (let i=0;i<480;i++) {
      const rows = await (await page.request.get(host+'/panoramas/'+sceneId+'/edits')).json()
      const job = rows.filter(row => row.pipeline === pipeline).at(-1)
      if (job?.status === 'failed' || job?.status === 'cancelled') throw Error(JSON.stringify([job.id,job.error]))
      if (job?.status === 'done') {
        const arts = await (await page.request.get(host+'/jobs/'+job.id+'/artifacts')).json()
        receipt[pipeline] = {job:job.id, timings:job.timings, artifact:arts[0].id, params:JSON.parse(arts[0].request_json)}
        return arts[0]
      }
      await new Promise(resolve => setTimeout(resolve,2500))
    }
    throw Error('Timed out: '+pipeline)
  }
  await waitJob('panorama.reconstruct')
  await click('복원한 월드 배치')
  await click('저장'); await saved()
  const [original] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/capture')), click('현재 뷰 캡처')])
  const before = await original.json()
  await fs.writeFile(path.join(out,'before.png'),await (await page.request.get(host+'/artifacts/'+before.image+'/file')).body())
  await page.getByAltText('저장된 캡처').waitFor()
  await label('카메라 위치 X').fill('.35')
  await click('저장'); await saved()
  const [capture] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/capture')),click('현재 뷰 캡처')])
  const shot = await capture.json()
  for (const key of ['image','mask']) {
    const r = await page.request.get(host+'/artifacts/'+shot[key]+'/file')
    assert.ok(r.ok())
    await fs.writeFile(path.join(out,key+'.png'),await r.body())
  }
  await label('수정 방식').selectOption('anyangle')
  await label('시드').fill('1234')
  await label('단계').fill('25')
  await label('빈 영역과 마스크만 채우기').check()
  await click('수정 생성')
  const art = await waitJob('panorama.edit')
  await fs.writeFile(path.join(out,'completed.png'),await (await page.request.get(host+'/artifacts/'+art.id+'/file')).body())
  await page.getByAltText('수정 결과 '+receipt['panorama.edit'].job).scrollIntoViewIfNeeded()
  await page.screenshot({path:path.join(out,'completion.png')})
  for (const file of ['triangle.obj','amber.splat','bicycle.npz']) {
    await upload('3D 파일 추가',file)
    await click('저장'); await saved()
  }
  await page.reload()
  await click('파노라마')
  await label('파노라마 선택').selectOption(sceneId)
  await saved()
  await page.getByAltText('카메라 미리보기').waitFor()
  assert.equal(await label('카메라 위치 X').inputValue(),'0.35')
  assert.equal(await label('월드 개체').locator('option').count(),5)
  await upload('3D 파일 추가','unsupported.fbx')
  await page.getByRole('alert').filter({hasText:'GLB'}).waitFor()
  receipt.unsupported = await page.getByRole('alert').filter({hasText:'GLB'}).innerText()
  const missing = await page.request.post(host+'/panoramas', {data:{world:[{id:'missing',geometry:'0'.repeat(64)+'.glb'}]}})
  assert.equal(missing.status(),422)
  receipt.missing = await missing.json()
  assert.match(receipt.missing.detail,/Missing World asset/)
  await page.screenshot({path:path.join(out,'reopened.png')})
  receipt.reopened = true
} finally {
  await fs.writeFile(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2)+'\n')
  await browser.close()
}
