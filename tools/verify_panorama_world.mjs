// Drive a scratch Studio, retaining the exact frames and requests used in the check.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const root = path.resolve('artifacts/panorama-world')
const fixtures = path.resolve('assets/panorama/world-fixtures')
const scratch = path.resolve(process.env.STUDIO_BENCHMARK_DATA ?? path.join(root,'app-check'))
assert.ok(scratch.startsWith(path.resolve('artifacts') + path.sep))
const input = path.resolve(process.env.STUDIO_BENCHMARK_IMAGE)
const sceneName = process.env.STUDIO_BENCHMARK_SCENE
const out = path.resolve(process.env.STUDIO_BENCHMARK_OUTPUT)
await fs.mkdir(out,{recursive:true})
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({headless:false})
const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage({viewport:{width:1440,height:960}})
const pageErrors = []
page.on('pageerror', error => pageErrors.push(String(error)))
page.setDefaultTimeout(120000)
const button = name => page.getByRole('button',{name,exact:true})
const label = name => page.getByLabel(name,{exact:true})
const previous = process.argv.includes('--resume')
  ? await fs.readFile(path.join(out,'receipt.json'),'utf8').then(JSON.parse).catch(e => {if(e.code!=='ENOENT') throw e})
  : null
const receipt = previous ?? {desktop, actions:[], requests:[]}
const submitted = previous?.actions.at(-1) === '월드 복원'
const click = async name => { await button(name).click(); receipt.actions.push(name) }
const upload = async (name,file) => { await label(name).setInputFiles(path.join(fixtures,file)); receipt.actions.push([name,file]) }
const saved = () => page.getByRole('status').filter({hasText:'저장됨'}).waitFor()
try {
  if (desktop) await page.reload()
  else await page.goto('http://localhost:5173')
  const [listing] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname === '/panoramas'), click('파노라마')])
  const host = new URL(listing.url()).origin
  if (process.env.PANORAMA_BUNDLE) {
    assert.equal(host, process.env.STUDIO_BENCHMARK_API)
    const head = await page.locator('meta[name="verification-head"]').getAttribute('content')
    assert.equal(head, process.env.WIKI_VERIFICATION_HEAD)
    const src = await page.locator('script[type="module"][src]').first().getAttribute('src')
    const script = await page.request.get(new URL(src, page.url()).href)
    const bundle = createHash('sha256').update(await script.body()).digest('hex')
    assert.equal(bundle, process.env.PANORAMA_BUNDLE)
    assert.equal(await page.evaluate(() => '__TAURI_INTERNALS__' in window), desktop)
    receipt.build = {head, bundle, browser:browser.version(), desktop}
  }
  const settings = await (await page.request.get(host+'/settings')).json()
  assert.equal(path.resolve(settings.find(s => s.name === 'STUDIO_DATA_DIR').running), scratch)
  if (previous) {
    assert.equal(previous.host,host)
    assert.equal(previous.desktop,desktop)
    assert.equal(previous.source.file,input)
    assert.equal(previous.source.name,sceneName)
  }
  receipt.host = host
  receipt.source = {name:sceneName, file:input, original:process.env.STUDIO_BENCHMARK_ORIGINAL}
  page.on('response', r => { if (r.request().method() === 'POST') receipt.requests.push([new URL(r.url()).pathname,r.status()]) })
  if (!previous?.['panorama.edit']) {
    const title = sceneName+' · '+(desktop?'desktop':'browser')
    if (submitted) {
      const id = receipt.scene ?? receipt.requests.findLast(([url]) => url.endsWith('/preview'))?.[0].split('/')[2]
      assert.ok(id)
      await label('파노라마 선택').selectOption(id); await saved()
      assert.equal(await label('파노라마 이름').inputValue(), title)
    } else {
      await click('새 파노라마')
      await saved()
      await label('파노라마 이름').fill(title)
      await label('배경색').fill('#949494')
      assert.equal(await label('해상도 단계').inputValue(),'9')
      await label('원본 사진').setInputFiles(input)
      receipt.actions.push(['원본 사진',path.basename(input)])
      receipt.scene = await label('파노라마 선택').inputValue()
      const [queued] = await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === '/jobs' && r.request().method() === 'POST', {timeout:180000}),
        click('월드 복원'),
      ])
      assert.ok(queued.ok(), 'Reconstruction submission returned '+queued.status())
    }
    const sceneId = await label('파노라마 선택').inputValue()
    receipt.scene = sceneId
    const waitJob = async (pipeline) => {
      for (let i=0;i<480;i++) {
        const rows = await (await page.request.get(host+'/panoramas/'+sceneId+'/edits',{maxRetries:3,timeout:120000})).json()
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
    await fs.writeFile(path.join(out,'before-mask.png'),await (await page.request.get(host+'/artifacts/'+before.mask+'/file')).body())
    await page.getByAltText('저장된 캡처').waitFor()
    const preview = page.getByAltText('카메라 미리보기')
    await preview.waitFor()
    await preview.evaluate(img => img.decode())
    const previousFrame = await preview.elementHandle()
    const previousUrl = await preview.getAttribute('src')
    await label('카메라 좌우').fill('12')
    assert.ok(await previousFrame.evaluate(img => img.isConnected && img.naturalWidth > 0))
    await page.waitForFunction(({url,alt}) => {
      const img = Array.from(document.images).find(i => i.alt === alt)
      return img && img.currentSrc !== url && img.complete && img.naturalWidth > 0
    }, {url:previousUrl,alt:'카메라 미리보기'})
    const displayed = await preview.evaluate(img => {
      const canvas = document.createElement('canvas')
      canvas.width = img.naturalWidth; canvas.height = img.naturalHeight
      canvas.getContext('2d').drawImage(img,0,0)
      return canvas.toDataURL('image/png').split(',')[1]
    })
    await fs.writeFile(path.join(out,'yaw-preview.png'),Buffer.from(displayed,'base64'))
    await click('저장'); await saved()
    const [rotated] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/capture')),click('현재 뷰 캡처')])
    const turn = await rotated.json()
    for (const key of ['image','mask']) {
      await fs.writeFile(path.join(out,'yaw-'+key+'.png'),await (await page.request.get(host+'/artifacts/'+turn[key]+'/file')).body())
    }
    await label('카메라 좌우').fill('0')
    await label('카메라 위치 X').fill('.35')
    await click('저장'); await saved()
    const [capture] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/capture')),click('현재 뷰 캡처')])
    const shot = await capture.json()
    for (const key of ['image','mask']) {
      const r = await page.request.get(host+'/artifacts/'+shot[key]+'/file')
      assert.ok(r.ok())
      await fs.writeFile(path.join(out,key+'.png'),await r.body())
    }
    if (desktop) {
      // Keep the new subjects in frame at the example workflow's output resolution and lens.
      for (const [field,value] of [['좌우','-8'],['상하','3'],['렌즈 곡률','.23'],['화각','86.9'],['너비','1888'],['높이','1056']]) {
        await label('카메라 '+field).fill(value)
      }
      await click('저장'); await saved()
      const [framed] = await Promise.all([page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/capture')),click('현재 뷰 캡처')])
      const conditioning = await framed.json()
      for (const key of ['image','mask']) {
        const r = await page.request.get(host+'/artifacts/'+conditioning[key]+'/file')
        assert.ok(r.ok())
        await fs.writeFile(path.join(out,'conditioning-'+key+'.png'),await r.body())
      }
      receipt.conditioning = conditioning.id
    }
    await label('수정 방식').selectOption('anyangle')
    await label('시드').fill('1234')
    await label('단계').fill('25')
    assert.equal(await label('빈 영역과 마스크만 채우기').isChecked(),false)
    await click('수정 생성')
    const art = await waitJob('panorama.edit')
    assert.equal(receipt['panorama.edit'].params.mask ?? null,null)
    await fs.writeFile(path.join(out,'completed.png'),await (await page.request.get(host+'/artifacts/'+art.id+'/file')).body())
    await page.getByAltText('수정 결과 '+receipt['panorama.edit'].job).scrollIntoViewIfNeeded()
    await page.screenshot({path:path.join(out,'completion.png')})
  } else {
    await label('파노라마 선택').selectOption(receipt.scene)
    await saved()
  }
  const sceneId = receipt.scene
  const geometry = receipt['panorama.reconstruct'].params.geometry
  assert.match(geometry,/^[0-9a-f]{64}\.npz$/)
  const options = label('월드 개체').locator('option')
  const initialCount = await options.count()
  for (const [index,file] of ['triangle.obj','amber.splat'].entries()) {
    if (initialCount >= index+3) continue
    await upload('3D 파일 추가',file)
    await click('저장'); await saved()
  }
  if (initialCount < 5) {
    await page.waitForFunction(() => !document.querySelector('input[aria-label="3D 파일 추가"]').disabled)
    const grid = await fs.readFile(path.join(scratch,'panorama-world',geometry))
    const [imported] = await Promise.all([
      page.waitForResponse(r => new URL(r.url()).pathname === '/panoramas/world-assets'),
      label('3D 파일 추가').setInputFiles({name:'point-map.npz',mimeType:'application/octet-stream',buffer:grid}),
    ])
    assert.equal((await imported.json()).geometry,geometry)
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
  assert.deepEqual(pageErrors, [])
  delete receipt.error
  delete receipt.alerts
  receipt.reopened = true
} catch (error) {
  receipt.error = String(error)
  receipt.alerts = await page.getByRole('alert').allTextContents()
  throw error
} finally {
  await fs.writeFile(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2)+'\n')
  await browser.close()
}
