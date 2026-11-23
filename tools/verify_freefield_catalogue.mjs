import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'
const inv=JSON.parse(await fs.readFile('docs/lab/inventory.json','utf8'))
const entries=[...inv.freefield.apps,...inv.smoke.freefield]
const base = process.env.STUDIO_BENCHMARK_API
const identity=await fetch(base+'/comic-dependencies').then(r=>r.json())
assert.equal(await fs.realpath(identity.models_directory), await fs.realpath(path.join(process.env.STUDIO_BENCHMARK_DATA, 'models')))
const configs = new Set(['qwen2509-configs', 'z-image-configs', 'krea2-vae-config', 'moss-configs'])
const models = await fetch(base + '/models').then(r => r.json())
const bundles = Object.fromEntries(models.filter(m => configs.has(m.name)).map(m => {
  assert.ok(m.present && m.files.every(f => f.present), m.name)
  return [m.name, m.files.length]
}))
assert.equal(Object.keys(bundles).length, configs.size)
const browser=await chromium.launch({headless:false})
try {
 const page=await browser.newPage({viewport:{width:1440,height:960}})
 const errors=[],seen=[],stages=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.goto('http://localhost:5173')
 const head = await page.locator('meta[name="verification-head"]').getAttribute('content')
 assert.equal(head, process.env.WIKI_VERIFICATION_HEAD)
 const bundle = await page.evaluate(async () => {
   const script = document.querySelector('script[type="module"][src]')
   const bytes = await (await fetch(script.src)).arrayBuffer()
   return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('')
 })
 assert.equal(bundle, process.env.PANORAMA_BUNDLE)
 await page.getByRole('button',{name:'Freefield',exact:true}).click()
 const field=page.getByRole('combobox',{name:'분야',exact:true})
 const choice=page.getByRole('combobox',{name:'워크플로',exact:true})
 for(const owner of ['image','video','audio','smoke']){
   await field.selectOption(owner)
   const members=entries.filter(a=>a.owner===owner)
   const actual=await choice.locator('option').evaluateAll(options=>options.map(o=>o.value))
   assert.deepEqual([...new Set(actual)].sort(),members.map(a=>a.id).sort())
   for(const app of members){
     await choice.selectOption(app.id)
     assert.ok((await page.getByRole('heading',{level:2}).innerText()).startsWith(app.name),app.id)
     const inputs=await page.locator('form [id^="ff-"]').evaluateAll(elems=>elems.map(el=>el.id.slice(3)))
     assert.deepEqual(inputs,app.inputs.map(c=>c.id),app.id)
     if(app.presets) assert.deepEqual(await page.getByRole('combobox',{name:'프리셋',exact:true}).locator('option').evaluateAll(os=>os.map(o=>o.value).filter(Boolean)),app.presets.map(p=>p.id))
     if(owner==='audio'||owner==='video') assert.equal(await page.getByRole('button',{name:'실행',exact:true}).isEnabled(),false)
     if(app.prerequisite_image?.workflow){
       await page.getByRole('button',{name:'준비 이미지 만들기',exact:true}).click()
       assert.deepEqual(await page.locator('form [id^="ff-"]').evaluateAll(els=>els.map(el=>el.id.slice(3))),app.prerequisite_image.workflow.inputs.map(c=>c.id))
       stages.push(app.prerequisite_image.workflow.id)
       await page.getByRole('button',{name:'영상 워크플로',exact:true}).click()
     }
     seen.push(app.id)
   }
 }
 assert.equal(seen.length,120)
 assert.equal(stages.length,9)
 assert.deepEqual(errors,[])
 await fs.writeFile(path.join(process.env.STUDIO_BENCHMARK_OUTPUT, 'forms.json'),JSON.stringify({head,bundle,bundles,browser:browser.version(),instance:identity.instance_id,seen,stages,errors},null,2))
 console.log(seen.length,'catalogue forms and',stages.length,'prerequisite forms matched the pinned controls; zero page errors')
} finally {await browser.close()}
