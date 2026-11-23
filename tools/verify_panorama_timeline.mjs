// Drive both Studio hosts using receipt-bound footage from an isolated generation run.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import path from 'node:path'
import fs from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const desktop = process.argv.includes('--desktop')
const scratch = path.resolve(process.env.STUDIO_DATA_DIR)
assert.ok(scratch.startsWith(path.resolve('artifacts') + path.sep))
const video = path.resolve(process.argv[2])
const folder = await fs.realpath(path.dirname(video))
assert.ok((await fs.realpath(video)).startsWith(await fs.realpath('artifacts/panorama/character-scenes/results') + path.sep))
const name = path.basename(video, '-i2v.mp4')
const recipe = JSON.parse(await fs.readFile('docs/lab/video-character-scenes.json','utf8')).find(r=>r.name===name)
assert.ok(recipe,'Select a clip from the requested walking scenes')
const jobs = JSON.parse(await fs.readFile(path.join(folder,'jobs.json'),'utf8'))
const source = {...jobs[name+'-i2va.h3'], pipeline:'i2va.h3'}
assert.ok(source.artifact && source.parent === jobs[name+'-i2i.anima']?.artifact)
assert.equal(source.prompt,recipe.motion)
assert.equal(jobs[name+'-t2i.moss'].prompt,recipe.prompt)
const redraw = jobs[name+'-i2i.anima']
assert.equal(redraw.parent,jobs[name+'-t2i.moss'].artifact)
assert.deepEqual([redraw.request.source,redraw.request.steps,redraw.request.strength,redraw.request.prompt],
  [redraw.parent,30,0.6,String.raw`@wagashi \(dagashiya\), `+recipe.tags])
assert.equal(source.request.source,redraw.artifact)
assert.equal(createHash('sha256').update(await fs.readFile(video)).digest('hex'),source.sha256)
assert.equal(source.size[0],source.size[1], 'Use the original square walking clip')
const height = source.size[1]
const browser = desktop ? await chromium.connectOverCDP('http://127.0.0.1:9223') : await chromium.launch({headless:false})
try {
  const page = desktop ? browser.contexts()[0].pages()[0] : await browser.newPage()
  if (desktop) await page.reload()
  else await page.goto('http://localhost:5173')
  const errors=[]
  const requests=[]
  page.on('response', response => {
    const url = new URL(response.url())
    if (url.origin === process.env.STUDIO_BENCHMARK_API && response.request().method() !== 'GET')
      requests.push({method:response.request().method(), url:url.pathname, status:response.status()})
  })
  page.on('pageerror', e=>errors.push(e.message))
  page.setDefaultTimeout(60000)
  const click = name=>page.getByRole('button',{name,exact:true}).click()
  const label = name=>page.getByLabel(name,{exact:true})
  const upload = async control => {
    const [r] = await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/uploads',{timeout:300000}),control.setInputFiles(video)])
    assert.ok(r.ok(),await r.text())
    const data = (await r.json()).artifact
    assert.deepEqual([data.width,data.height],source.size)
    return JSON.parse(data.request_json)
  }
  const [r] = await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/panoramas'),click('파노라마')])
  const host=new URL(r.url()).origin
  assert.equal(host,process.env.STUDIO_BENCHMARK_API)
  const head=await page.locator('meta[name="verification-head"]').getAttribute('content')
  assert.equal(head,process.env.WIKI_VERIFICATION_HEAD)
  const script=await page.locator('script[type="module"][src]').first().getAttribute('src')
  const bundle=createHash('sha256').update(await (await page.request.get(new URL(script,page.url()).href)).body()).digest('hex')
  assert.equal(bundle,process.env.PANORAMA_BUNDLE)
  const build={head,bundle,desktop,browser:browser.version()}
  const settings=await (await page.request.get(host+'/settings')).json()
  assert.equal(path.resolve(settings.find(s=>s.name==='STUDIO_DATA_DIR').running),scratch)
  assert.equal(await page.evaluate(()=> '__TAURI_INTERNALS__' in window),desktop)
  const get = async route => {
    const reply=await page.request.get(host+route)
    requests.push({method:'GET',url:route,status:reply.status()})
    assert.ok(reply.ok(),route)
    return reply.json()
  }
  const record = async (stage, actual) => {
    assert.deepEqual(errors,[])
    await fs.writeFile(path.join(scratch,stage+'.json'),JSON.stringify({
      ...actual,head,build,environment_id:process.env.WIKI_VERIFICATION_ENVIRONMENT,host,requests,errors,
    },null,2))
  }
  const outputInfo = async job => {
    const [art] = await get('/jobs/'+job+'/artifacts')
    const file=await fs.realpath(path.resolve(scratch,art.path))
    assert.ok(file.startsWith(path.join(scratch,'outputs')+path.sep))
    const {streams}=JSON.parse(execFileSync(process.env.TIMELINE_FFPROBE,[
      '-v','error','-count_frames','-show_entries','stream=codec_type,codec_name,width,height,r_frame_rate,nb_read_frames,channels','-of','json',file
    ],{encoding:'utf8'}))
    return {artifact:art.id,parents:JSON.parse(art.parent_ids),sha256:createHash('sha256').update(await fs.readFile(file)).digest('hex'),streams}
  }
  const playJob = async (id, timeout=600000) => {
    const row = page.locator('div.rounded-md.border').filter({has:page.locator('span').filter({hasText:new RegExp('^#'+id+' ·')})})
    const media = row.getByLabel('렌더링한 동영상',{exact:true})
    await media.waitFor({timeout})
    const [art] = await get('/jobs/'+id+'/artifacts')
    assert.equal(art.job_id,id)
    return media.evaluate(async (el,artifact) => {
      if (!new URL(el.currentSrc || el.src).pathname.endsWith('/artifacts/'+artifact+'/file')) throw Error('Wrong job output opened')
      el.muted=true
      await el.play()
      const info=[el.videoWidth,el.videoHeight,el.duration]
      el.pause()
      return info
    },art.id)
  }
  const submit = async () => {
    const [response] = await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/video')),click('동영상 내보내기')])
    assert.ok(response.ok(),await response.text())
    return response.json()
  }
  const statePath = path.join(scratch,'timeline-interruption.json')
  if (process.argv.includes('--preview')) {
    const {scene} = JSON.parse(await fs.readFile(path.join(scratch,'timeline-check.json'),'utf8'))
    await label('파노라마 선택').selectOption(scene)
    const [popup] = await Promise.all([page.context().waitForEvent('page',{timeout:20000}),click('미리보기 창 열기')])
    await popup.getByLabel('미리보기 프레임').fill('3')
    await page.waitForFunction(()=>document.querySelector('input[aria-label="타임라인 탐색"]').value==='3')
    await popup.getByRole('img',{name:'카메라 미리보기'}).waitFor()
    await popup.waitForFunction(()=>document.querySelector('img')?.naturalWidth>0)
    assert.equal(await popup.title(),'파노라마 미리보기')
    await record('preview',{scene,detachedFrame:3})
    console.log(JSON.stringify({desktop,scene,detachedFrame:3,errors}))
    await popup.close()
    assert.deepEqual(errors,[])
  } else if (process.argv.includes('--recover')) {
    const {id,job} = JSON.parse(await fs.readFile(statePath,'utf8'))
    await label('파노라마 선택').selectOption(id)
    const failed = await get('/jobs/'+job)
    assert.equal(failed.error,'interrupted')
    assert.deepEqual(await get('/jobs/'+job+'/artifacts'),[])
    const [response] = await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/jobs' && r.request().method()==='POST'),click(`작업 ${job} 다시 렌더링`)])
    const retried = await response.json()
    assert.equal(retried.request_json,failed.request_json)
    await playJob(retried.id)
    assert.equal((await get('/jobs/'+retried.id)).status,'done')
    assert.equal((await get('/jobs/'+retried.id+'/artifacts')).length,1)
    await record('recovery',{scene:id,interrupted:job,interruptedArtifacts:0,retried:retried.id,identicalRequest:true,
      output:await outputInfo(retried.id)})
    console.log(JSON.stringify({id,interrupted:job,recovered:retried.id,errors}))
    assert.deepEqual(errors,[])
  } else if (process.argv.includes('--depth')) {
    await click('새 파노라마')
    const {source_frames:count,source_fps:fps} = await upload(label('원본 사진'))
    await label('해상도 단계').fill('1')
    await click('월드 복원')
    await page.getByRole('button',{name:'복원한 월드 배치'}).waitFor({timeout:300000})
    await click('복원한 월드 배치')
    await label('현재 프레임').fill('7')
    await click('저장')
    await page.getByRole('status').filter({hasText:'저장됨'}).waitFor()
    const id = await label('파노라마 선택').inputValue()
    const {scene} = await get('/panoramas/'+id)
    assert.deepEqual([scene.timeline.fps,scene.timeline.length,scene.timeline.frame],[fps,count,7])
    assert.equal(scene.world[0].depth_times.length,count)
    scene.world[0].depth_times.forEach((time,i)=>assert.ok(Math.abs(time-i/fps)<1e-5))
    assert.equal(scene.world[0].depth_frames.length,count-1)
    const job = await submit()
    await playJob(job.id)
    await record('depth',{scene:id,depthFrames:count,fps,job:job.id,source:source.sha256,output:await outputInfo(job.id)})
    if (process.argv.includes('--crossview')) {
      const graphBytes=await fs.readFile('artifacts/lab/upstream/panorama-stickers@6db991a7ef07/example_workflows/pika-h3-flex-moge3-crossview.json')
      assert.equal(createHash('sha256').update(graphBytes).digest('hex'),'9d7844564a9aa87dfb15e4c9fd47d64dd981f45ec29c1355ee415ec7aad54e1e')
      const [color,coverage,megapixels,,raw]=JSON.parse(graphBytes).nodes.find(n=>n.id===156).widgets_values
      const world=scene.world[0]
      const imported=await page.request.post(host+'/panoramas/import',{data:{
        state:JSON.parse(raw),megapixels,coverage:Number(coverage),title:'Promenade walking camera',
        geometry_bindings:{scene:world.geometry},depth_bindings:{scene:world.depth_frames},
      }})
      requests.push({method:'POST',url:'/panoramas/import',status:imported.status()})
      assert.ok(imported.ok(),await imported.text())
      const importedScene=await imported.json()
      await page.reload(); await click('파노라마'); await label('파노라마 선택').selectOption(importedScene.id)
      await label('배경색').fill(color)
      await label('길이 · 프레임').fill(String(count))
      const guide=await submit()
      await playJob(guide.id)
      const row=page.locator('div.rounded-md.border').filter({has:page.locator('span').filter({hasText:new RegExp('^#'+guide.id+' ·')})})
      // Studio uploads the footage before submitting the CrossView job.
      const [submitted]=await Promise.all([
        page.waitForResponse(r=>new URL(r.url()).pathname==='/jobs' && r.request().method()==='POST', {timeout:360000}),
        upload(row.getByLabel('CrossView 원본 동영상',{exact:true})),
      ])
      assert.ok(submitted.ok(),await submitted.text())
      const cross=await submitted.json()
      const media=await playJob(cross.id,2400000)
      const request=JSON.parse(cross.request_json)
      const result=await outputInfo(cross.id)
      const guideOutput=await outputInfo(guide.id)
      assert.equal(request.guide,guideOutput.artifact)
      assert.deepEqual(result.parents,[request.source,request.guide])
      assert.deepEqual([request.width,request.height,request.frames],[960,544,count])
      await record('crossview',{scene:importedScene.id,source:source.sha256,guide:guideOutput,request,job:cross.id,media,output:result})
    }
    console.log(JSON.stringify({id,depthFrames:count,job:job.id,source:source.sha256,errors}))
    assert.deepEqual(errors,[])
  } else {
  await click('새 파노라마')
  const {source_frames:count,source_fps:fps} = await upload(label('배경 불러오기'))
  await page.waitForFunction(last=>document.querySelector('input[aria-label="타임라인 탐색"]')?.max===last,String(count-1))
  await upload(label('스티커 추가'))
  await label('스티커 선택').locator('option').nth(1).waitFor({state:'attached'})
  await label('카메라 너비').fill(String(2*height)); await label('카메라 높이').fill(String(height))
  await label('파노라마 너비').fill(String(2*height))
  await label('키프레임 속성').selectOption('rotation')
  await click('현재 설정으로 키 저장')
  await label('현재 프레임').fill(String(count-1))
  await label('카메라 좌우').fill('45')
  await click('현재 설정으로 키 저장')
  await label('현재 프레임').fill('7')
  await click('저장')
  await page.getByRole('status').filter({hasText:'저장됨'}).waitFor()
  const id=await label('파노라마 선택').inputValue()
  await page.reload(); await click('파노라마'); await label('파노라마 선택').selectOption(id)
  assert.equal(await label('현재 프레임').inputValue(),'7')
  await page.getByRole('button',{name:'재생',exact:true}).evaluate((button,last) => {
    button.addEventListener('click', () => {
      const start=performance.now(), slider=document.querySelector('input[aria-label="타임라인 탐색"]')
      window.playbackCheck = new Promise(resolve => {
        const frames = []
        function sample() {
          const frame = Number(slider.value)
          if (frames.at(-1) !== frame) frames.push(frame)
          if (frame === last) resolve({displayed:frames,playbackSeconds:(performance.now()-start)/1000})
          else requestAnimationFrame(sample)
        }
        sample()
      })
    }, {once:true})
  }, count-1)
  await click('재생')
  await page.waitForFunction(last=>document.querySelector('input[aria-label="타임라인 탐색"]')?.value===last,String(count-1),{timeout:600000})
  const {displayed,playbackSeconds} = await page.evaluate(()=>window.playbackCheck)
  assert.ok(displayed.length >= 3 && displayed.every((frame,i) => !i || frame > displayed[i-1]))
  const requestedSeconds = (count-1 - displayed[0]) / fps
  assert.ok(playbackSeconds >= requestedSeconds-1/fps && playbackSeconds < requestedSeconds+5,
    `Playback took ${playbackSeconds}s for ${requestedSeconds}s of video`)
  const outputs=[]
  for(const projection of ['perspective',180,360]) {
    await label('카메라 투영').selectOption(projection==='perspective'?'perspective':'erp')
    if (projection!=='perspective') await label('카메라 파노라마 범위').selectOption(String(projection))
    const width = projection===180 ? height : 2*height
    await label('카메라 너비').fill(String(width))
    const [submitted]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/video')),click('동영상 내보내기')])
    assert.ok(submitted.ok(),await submitted.text())
    const job=await submitted.json()
    const result=await playJob(job.id)
    assert.deepEqual(result.slice(0,2),[width,height])
    assert.ok(Math.abs(result[2]-count/fps)<1/fps)
    outputs.push({projection,job:job.id,media:result,output:await outputInfo(job.id)})
  }
  assert.deepEqual(errors,[])
  const receipt={desktop,scene:id,outputs,errors,playbackSeconds,displayed,source:{sha256:source.sha256,job:source.job,artifact:source.artifact,
    seed:source.seed,parents:source.parents ?? [source.parent],pipeline:source.pipeline,frames:count,fps}}
  await record('timeline-check',receipt)
  console.log(JSON.stringify(receipt))
  if (process.argv.includes('--interrupt')) {
    const cancel = await submit()
    await click(`작업 ${cancel.id} 취소`)
    await page.getByRole('button',{name:`작업 ${cancel.id} 다시 렌더링`}).waitFor()
    assert.equal((await get('/jobs/'+cancel.id)).status,'cancelled')
    assert.deepEqual(await get('/jobs/'+cancel.id+'/artifacts'),[])
    const pending = await submit()
    while ((await get('/jobs/'+pending.id)).status === 'queued') await page.waitForTimeout(100)
    assert.equal((await get('/jobs/'+pending.id)).status,'running')
    await record('timeline-interruption',{id,job:pending.id,cancelled:cancel.id,cancelledArtifacts:0})
    console.log(JSON.stringify({id,cancelled:cancel.id,running:pending.id}))
  }
  }
} finally { await browser.close() }
