import { chromium } from '../../frontend/node_modules/playwright/index.mjs'
import { readFile } from 'node:fs/promises'
const root='artifacts/assembled-style'
const ep=JSON.parse(await readFile(`${root}/episode.json`,'utf8'))
const browser=await chromium.launch({headless:false,args:['--start-maximized']})
const page=await browser.newPage({viewport:null})
await page.goto('http://localhost:5173',{waitUntil:'networkidle'})
await page.getByRole('button',{name:/만화/}).first().click()
await page.getByText(ep.title,{exact:true}).first().click()
await page.getByRole('list',{name:'쪽 목록'}).getByRole('button',{name:'1쪽',exact:true}).click()
const canvas=page.locator('.konvajs-content canvas').first();await canvas.waitFor()
const box=await canvas.boundingBox()
await canvas.click({position:{x:box.width*.5,y:box.height*.25}})
const draw=page.getByRole('button',{name:'그리기',exact:true})
await draw.waitFor()
console.log('count',await draw.count(),'disabled',await draw.isDisabled(),'title',await draw.getAttribute('title'))
await page.screenshot({path:`${root}/probe.png`})
await browser.close()
