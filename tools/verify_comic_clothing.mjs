// Credential-free data-contract acceptance; synthetic imported art is not model-quality evidence.
import assert from 'node:assert/strict'
import { randomUUID, createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const root=process.env.DIALOGUE_VERIFICATION_RESULTS
assert(root)
const requests=[],clicks=[],errors=[],checks=[]
const api=async(path,method='GET',body)=>{
  const response=await fetch(`http://127.0.0.1:10765${path}`,{method,...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})})
  requests.push({method,url:path,status:response.status});assert(response.ok,`${method} ${path}: ${response.status}`)
  return response.json()
}
const browser=await chromium.launch({headless:false})
let page
try {
  page=await browser.newPage({viewport:{width:1440,height:1100},acceptDownloads:true})
  page.on('pageerror',e=>errors.push(e.message))
  page.on('response',r=>{if(r.status()>=400)errors.push(`${r.status()} ${r.url()}`)})
  const click=async(target,label)=>{await target.click();clicks.push(label)}
  assert.equal((await api('/comics')).length,0,'An empty disposable store is required')
  await page.goto('http://localhost:5173',{waitUntil:'networkidle'})
  const buildHead=await page.locator('meta[name="verification-head"]').getAttribute('content')
  assert.equal(buildHead,process.env.WIKI_VERIFICATION_HEAD)
  const png=await page.evaluate(()=>{
    const c=document.createElement('canvas');c.width=320;c.height=450
    const ctx=c.getContext('2d');ctx.fillStyle='#8298ad';ctx.fillRect(0,0,320,450)
    return c.toDataURL('image/png').split(',')[1]
  })
  const upload=async(path,fields={})=>{
    const form=new FormData();form.set('file',new Blob([Buffer.from(png,'base64')],{type:'image/png'}),'fixture.png')
    for(const [k,v] of Object.entries(fields))form.set(k,String(v))
    const r=await fetch(`http://127.0.0.1:10765${path}`,{method:'POST',body:form})
    requests.push({method:'POST',url:path,status:r.status});assert(r.ok,await r.clone().text());return r.json()
  }
  const reference=await upload('/uploads')
  const lead=await api('/characters','POST',{name:'Contract lead',tags:'short hair, blue sweater, black pants',references:[reference.artifact.id]})
  let ep=await api('/comics','POST',{title:'Clothing contract verification',page_count:1})
  const panel=ep.pages[0].panels[0],key=`lead:${lead.id}`
  panel.leads=[lead.id];panel.prompt='standing, warm lighting';panel.outfits={[key]:'red jacket, black pants'}
  ep=await api(`/comics/${ep.id}`,'PATCH',{expected_revision:ep.revision,pages:ep.pages})
  ep=await upload(`/comics/${ep.id}/imports`,{panel_id:panel.id,expected_revision:ep.revision})
  for(const whole of [false,true])for(const mode of ['omitted','replacement','cleared']){
    ep.pages[0].panels[0].outfits={[key]:'red jacket, black pants'}
    ep=await api(`/comics/${ep.id}`,'PATCH',{expected_revision:ep.revision,pages:ep.pages})
    const draft=structuredClone(ep.pages)
    const expected=mode==='omitted'?'red jacket':mode==='replacement'?'green cardigan':'blue sweater'
    if(mode==='omitted')delete draft[0].panels[0].outfits
    else draft[0].panels[0].outfits=mode==='replacement'?{[key]:'green cardigan, black pants'}:{}
    const before=await api(`/comics/${ep.id}/preview`,'POST',{page:draft[0],...(whole?{pages:draft}:{})})
    assert(before.resolved[panel.id].hybrid.corrections[0].prompt.includes(expected))
    ep=await api(`/comics/${ep.id}`,'PATCH',{expected_revision:ep.revision,pages:draft})
    const after=await api(`/comics/${ep.id}/preview`,'POST',{page:ep.pages[0]})
    assert.deepEqual(before.input_hashes,after.input_hashes);assert.deepEqual(before.resolved,after.resolved)
    checks.push({whole,mode,expected,hash:after.input_hashes[panel.id]})
  }
  ep.pages[0].panels[0].outfits={[key]:'red jacket, black pants'}
  ep=await api(`/comics/${ep.id}`,'PATCH',{expected_revision:ep.revision,pages:ep.pages})
  await page.reload({waitUntil:'networkidle'})
  const open=async()=>{
    await click(page.getByRole('button',{name:'만화',exact:true}),'Comics')
    await click(page.getByText(ep.title,{exact:true}).first(),'Open owned episode')
    const canvas=page.locator('.konvajs-content canvas').first();await canvas.waitFor()
    const box=await canvas.boundingBox();await canvas.click({position:{x:box.width*.5,y:box.height*.5}})
    clicks.push('Select imported panel')
    const summary=page.locator('summary').filter({hasText:'Contract lead · Anima 인물 보정 프롬프트'})
    // Cold catalogue/preview responses exceeded the default 30s during concurrent offline checks.
    await summary.waitFor({state:'visible',timeout:90000})
    await click(summary,'Inspect scoped correction prompt')
    const text=await summary.locator('..').innerText();assert(text.includes('red jacket'));assert(!text.includes('blue sweater'))
  }
  await open()
  await page.getByLabel('1컷 프롬프트',{exact:true}).fill('standing, cool lighting')
  const saved=page.waitForResponse(r=>r.url().endsWith(`/comics/${ep.id}`)&&r.request().method()==='PATCH')
  await click(page.getByRole('button',{name:'저장',exact:true}),'Save lighting edit');assert.equal((await saved).status(),200)
  await page.reload({waitUntil:'networkidle'});await open()
  ep=await api(`/comics/${ep.id}`);assert.equal(ep.pages[0].panels[0].outfits[key],'red jacket, black pants')
  const layered=await api(`/comics/${ep.id}/exports`,'POST',{expected_revision:ep.revision,request_id:randomUUID(),format:'layered',override_attention:true})
  let archive
  for(let i=0;i<120;i++){
    archive=await api(`/comics/${ep.id}/exports/${layered.export_id}`)
    if(archive.status==='ready')break
    assert.equal(archive.status,'running');await page.waitForTimeout(500)
  }
  assert.equal(archive.status,'ready');assert.equal(archive.manifest.schema_version,2)
  const bytes=await fetch(`http://127.0.0.1:10765${archive.files[0].download_url}`).then(r=>r.arrayBuffer())
  await writeFile(`${root}/wardrobe-layered.zip`,Buffer.from(bytes))
  const form=new FormData();form.set('file',new Blob([bytes],{type:'application/zip'}),'wardrobe.zip')
  const imported=await fetch('http://127.0.0.1:10765/comics/import',{method:'POST',body:form})
  assert.equal(imported.status,201);requests.push({method:'POST',url:'/comics/import',status:201})
  const restored=await api(`/comics/${(await imported.json()).episode_id}`)
  assert.deepEqual(restored.pages[0].panels[0].outfits,ep.pages[0].panels[0].outfits)
  await click(page.getByRole('tab',{name:'이 쪽',exact:true}),'This page')
  await click(page.locator('summary').filter({hasText:/^고급$/}),'Advanced')
  const section=page.getByRole('region',{name:'내보내기',exact:true}).last()
  const downloaded=page.waitForEvent('download',{timeout:60000})
  await click(section.getByRole('button',{name:'PNG 내보내기',exact:true}),'Export final PNG')
  const download=await downloaded;await download.saveAs(`${root}/wardrobe.png`);assert.equal(await download.failure(),null)
  await page.screenshot({path:`${root}/clothing-editor.png`,fullPage:true})
  assert.deepEqual(errors,[])
  const sha=createHash('sha256').update(await readFile(`${root}/wardrobe.png`)).digest('hex')
  await writeFile(`${root}/browser-clothing.json`,JSON.stringify({buildHead,browser_version:browser.version(),clicks,errors,requests,checks,export_sha256:sha,
    observations:{'preview-save':'All six omitted/replacement/clear cases matched preview and saved prompts and hashes',
      'saved-readback':'Lighting edit saved and reopened in the production editor with red jacket retained',
      'versioned-export':'Version-2 layered archive imported with wardrobe intact; editor PNG download completed'},fixture:'synthetic imported art; no provider or generation calls'},null,2))
} catch(error) {
  if(page){
    await page.screenshot({path:`${root}/clothing-failure.png`,fullPage:true}).catch(()=>{})
    await writeFile(`${root}/clothing-failure.txt`,await page.locator('body').innerText()).catch(()=>{})
  }
  throw error
} finally {await browser.close()}
