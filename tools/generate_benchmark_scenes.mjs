import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import { createHash } from 'node:crypto'
import os from 'node:os'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const base = process.env.STUDIO_BENCHMARK_API
const dir = path.resolve(process.env.STUDIO_BENCHMARK_RESULTS)
const expectedData = path.resolve(process.env.STUDIO_BENCHMARK_DATA)
assert.equal(new URL(base).hostname, '127.0.0.1')
assert.ok(expectedData.startsWith(path.resolve('artifacts')+path.sep))
await fs.mkdir(dir, {recursive:true})
const receipt = path.join(dir, 'jobs.json')
const jobs = await fs.readFile(receipt, 'utf8').then(JSON.parse).catch(e => {if(e.code === 'ENOENT') return {}; throw e})
const save = async () => {
  await fs.writeFile(receipt+'.tmp',JSON.stringify(jobs,null,2)+'\n')
  await fs.rename(receipt+'.tmp',receipt)
}
const recipes = JSON.parse(await fs.readFile(process.env.STUDIO_BENCHMARK_SCENES ?? 'docs/lab/character-scenes.json','utf8'))
if (process.argv.includes('--video')) {
  assert.deepEqual(recipes, JSON.parse(await fs.readFile('docs/lab/video-character-scenes.json','utf8')),
    'Panorama video requires the three approved walking scenes')
}
const scenes = recipes.map(({name,prompt,tags,motion}) => [name,prompt,tags,motion])
assert.equal(scenes.length,3)
assert.equal(new Set(scenes.map(([name]) => name)).size,3)
assert.ok(scenes.every(([name,prompt,tags]) => /^[a-z][a-z0-9-]*$/.test(name) && prompt.trim() && tags.trim()))
const browser = await chromium.launch({headless:false})
const page = await browser.newPage({viewport:{width:1440,height:960}})
await page.route('**/*', route => {
  const url = new URL(route.request().url())
  if (url.protocol.startsWith('http') && ![base,'http://localhost:5173'].includes(url.origin)) return route.abort()
  return route.continue()
})
page.setDefaultTimeout(60000)
async function read(route) {
  // The model can keep the event loop busy past the HTTP keep-alive timeout.
  const r = await fetch(base+route, {headers:{connection:'close'}})
  if (!r.ok) throw Error(route+' '+r.status)
  return r.json()
}
async function run(name, pipeline, prompt, parent) {
  const video = pipeline === 'i2va.h3'
  const suffix = video ? '-i2v.mp4' : parent ? '-anima.png' : '-moss.png'
  const key = name+'-'+pipeline
  let record = jobs[key]
  if (record && (record.prompt !== prompt || record.parent !== parent)) throw Error('Run inputs changed: '+key)
  if (record?.artifact) {
    const file = await fs.readFile(path.join(dir,name+suffix))
    if (video) {
      const artifact = await read('/artifacts/'+record.artifact)
      const request = JSON.parse(artifact.request_json)
      assert.deepEqual([artifact.job_id, artifact.pipeline, request.source, request.prompt, request.seed],
        [record.job, pipeline, parent, prompt, record.seed])
      assert.deepEqual(JSON.parse(artifact.parent_ids), [parent])
      const stored = await fetch(base+'/artifacts/'+record.artifact+'/file')
      assert.ok(stored.ok)
      assert.ok(file.equals(Buffer.from(await stored.arrayBuffer())), 'Saved video differs from its Studio artifact')
      record.sha256 = createHash('sha256').update(file).digest('hex')
      await save()
    }
    return record.artifact
  }
  if (record && process.argv.includes('--retry-failed')) {
    const last = await read('/jobs/'+record.job)
    if (['failed','cancelled'].includes(last.status)) {
      jobs.failed ??= []
      jobs.failed.push({...record,key,error:last.error})
      delete jobs[key]
      await save()
      record = null
    }
  }
  if (!record) {
    await page.goto('http://localhost:5173')
    if (parent) {
      // Gallery tiles can appear before the generation schemas are ready.
      await page.getByRole('button',{name:'생성',exact:true}).waitFor()
      await page.getByRole('button',{name:'그림 '+parent+' 열기',exact:true}).click()
      await page.getByRole('button',{name:video?'움직이기':'다시 그리기',exact:true}).click()
      if (video) await page.getByRole('radio',{name:'H3',exact:true}).click()
      await page.locator('form').getByText((video?'첫 프레임 ':'')+'#'+parent,{exact:true}).waitFor()
    } else {
      await page.getByRole('radio',{name:'MOSS Base',exact:true}).click()
    }
    await page.getByLabel(video?'움직임 프롬프트':'프롬프트',{exact:true}).fill(prompt)
    const response = page.waitForResponse(r=>r.url()===base+'/jobs' && r.request().method()==='POST')
    await page.getByRole('button',{name:'생성',exact:true}).click()
    const r = await response
    const j = await r.json()
    if (!r.ok()) throw Error(JSON.stringify(j))
    assert.equal(j.pipeline,pipeline)
    if (parent) assert.equal(JSON.parse(j.request_json).source,parent)
    jobs[key]=record={job:j.id, prompt,parent}
    await save()
    console.log('submitted',key,j.id)
  }
  for (;;) {
    const j = await read('/jobs/'+record.job)
    if(j.status==='done') break
    if(!['queued','running'].includes(j.status)) throw Error(key+' '+j.status+' '+j.error)
    if(os.freemem()<8*1024**3) {
      await fetch(base+'/jobs/'+record.job,{method:'DELETE'})
      throw Error('Available RAM below 8 GiB during '+key)
    }
    await new Promise(resolve=>setTimeout(resolve,2500))
  }
  const [art] = await read('/jobs/'+record.job+'/artifacts')
  assert.equal(art.pipeline,pipeline)
  assert.equal(JSON.parse(art.request_json).prompt,prompt)
  if(parent) assert.deepEqual(JSON.parse(art.parent_ids),[parent])
  record.timings=(await read('/jobs/'+record.job)).timings; record.artifact=art.id; record.seed=art.seed; record.size=[art.width,art.height]; record.request=JSON.parse(art.request_json)
  const response = await fetch(base+'/artifacts/'+art.id+'/file')
  assert.ok(response.ok)
  const file = Buffer.from(await response.arrayBuffer())
  await fs.writeFile(path.join(dir,name+suffix),file)
  record.sha256 = createHash('sha256').update(file).digest('hex')
  await save()
  console.log('saved',key,art.id)
  return art.id
}
try {
  const settings = await read('/settings')
  assert.equal(path.resolve(settings.find(s=>s.name==='STUDIO_DATA_DIR').running),expectedData)
  if (process.argv.includes('--video')) {
    for (const [name,prompt,tags,motion] of scenes) {
      assert.ok(motion?.trim())
      const original = jobs[name+'-t2i.moss'].artifact
      const source = jobs[name+'-i2i.anima'].artifact
      const moss = await read('/artifacts/'+original)
      const redraw = await read('/artifacts/'+source)
      const origin = JSON.parse(moss.request_json), edit = JSON.parse(redraw.request_json)
      assert.deepEqual([moss.pipeline,origin.variant,origin.steps,origin.prompt],['t2i.moss','base',50,prompt])
      assert.deepEqual([redraw.pipeline,edit.source,edit.steps,edit.strength,edit.prompt],
        ['i2i.anima',original,30,0.6,String.raw`@wagashi \(dagashiya\), `+tags])
      assert.deepEqual(JSON.parse(redraw.parent_ids),[original])
      const remote = await fetch(base+'/artifacts/'+source+'/file')
      assert.ok(remote.ok)
      const digest = bytes => createHash('sha256').update(bytes).digest('hex')
      assert.equal(digest(Buffer.from(await remote.arrayBuffer())),digest(await fs.readFile(path.join(dir,name+'-anima.png'))))
      await run(name,'i2va.h3',motion,source)
    }
  } else {
    for(const [name,prompt] of scenes) await run(name,'t2i.moss',prompt,null)
    for(const [name,,tags] of scenes) await run(name,'i2i.anima',String.raw`@wagashi \(dagashiya\), `+tags,jobs[name+'-t2i.moss'].artifact)
  }
} finally {await browser.close()}
