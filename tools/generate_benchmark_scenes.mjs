import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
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
const scenes = JSON.parse(await fs.readFile(process.env.STUDIO_BENCHMARK_SCENES ?? 'docs/lab/character-scenes.json','utf8')).map(({name,prompt,tags}) => [name,prompt,tags])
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
  const r = await fetch(base+route)
  if (!r.ok) throw Error(route+' '+r.status)
  return r.json()
}
async function run(name, pipeline, prompt, parent) {
  const key = name+'-'+pipeline
  let record = jobs[key]
  if (record && (record.prompt !== prompt || record.parent !== parent)) throw Error('Run inputs changed: '+key)
  if (record?.artifact) {
    await fs.access(path.join(dir,name+(parent?'-anima':'-moss')+'.png'))
    return record.artifact
  }
  if (record && process.argv.includes('--retry-failed')) {
    const last = await read('/jobs/'+record.job)
    if (last.status === 'failed') {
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
      await page.getByRole('button',{name:'그림 '+parent+' 열기',exact:true}).click()
      await page.getByRole('button',{name:'다시 그리기',exact:true}).click()
    } else {
      await page.getByRole('radio',{name:'MOSS Base',exact:true}).click()
    }
    await page.getByLabel('프롬프트',{exact:true}).fill(prompt)
    const response = page.waitForResponse(r=>r.url()===base+'/jobs' && r.request().method()==='POST')
    await page.getByRole('button',{name:'생성',exact:true}).click()
    const r = await response
    const j = await r.json()
    if (!r.ok()) throw Error(JSON.stringify(j))
    assert.equal(j.pipeline,pipeline)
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
  if(parent) assert.ok(JSON.parse(art.parent_ids).includes(parent))
  record.timings=(await read('/jobs/'+record.job)).timings; record.artifact=art.id; record.seed=art.seed; record.size=[art.width,art.height]; record.request=JSON.parse(art.request_json)
  await fs.writeFile(path.join(dir,name+(parent?'-anima':'-moss')+'.png'),Buffer.from(await (await fetch(base+'/artifacts/'+art.id+'/file')).arrayBuffer()))
  await save()
  console.log('saved',key,art.id)
  return art.id
}
try {
  const settings = await read('/settings')
  assert.equal(path.resolve(settings.find(s=>s.name==='STUDIO_DATA_DIR').running),expectedData)
  for(const [name,prompt] of scenes) await run(name,'t2i.moss',prompt,null)
  for(const [name,,tags] of scenes) await run(name,'i2i.anima',String.raw`@wagashi \(dagashiya\), `+tags,jobs[name+'-t2i.moss'].artifact)
} finally {await browser.close()}
