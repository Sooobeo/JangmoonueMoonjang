const {chromium}=require(process.env.PLAYWRIGHT_PATH||'playwright')
const path=require('path'),fs=require('fs'),url=require('url')
;(async()=>{
 const bin=process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe'
 const b=await chromium.launch({headless:true,executablePath:bin})
 try{
 for(const width of [1360,390]){
   const page=await b.newPage({viewport:{width,height:900},offline:true})
   let errors=[];page.on('pageerror',e=>errors.push(e.message))
   await page.goto(url.pathToFileURL(path.resolve(__dirname,'../00_개정설계.html')).href)
   const check=async()=>page.evaluate(()=>({
    overflow:document.documentElement.scrollWidth-innerWidth,sections:document.querySelectorAll('article').length,
    anchors:[...document.querySelectorAll('a')].filter(a=>a.getAttribute('href').startsWith('#')&&!document.getElementById(a.hash.slice(1))).map(x=>x.hash),
    files:[...document.querySelectorAll('a')].filter(a=>a.protocol==='file:'&&!a.hash).map(a=>a.href),
    nav:[...document.querySelectorAll('nav a')].map(a=>a.hash.slice(1))}))
   let ret=await check()
   let missing=ret.files.filter(f=>!fs.existsSync(url.fileURLToPath(f)));ret.files=ret.files.length
   if(ret.overflow>0||ret.sections!==24||missing.length||ret.anchors.length)throw Error(JSON.stringify({ret,missing}))
   for (const [group,exp] of [['equal','+67.42%p'],['all','+72.97%p'],['yes','+80.00%p'],['no','+58.33%p']]){
     await page.locator('[data-group="'+group+'"]').click()
     if(await page.locator('#change').textContent()!==exp) throw Error('change '+group)
   }
   if (width===1360 && process.env.PREVIEW)await page.screenshot({path:process.env.PREVIEW})
   for(const item of ret.nav.slice(1).concat('home')){
     if(width>850)await page.locator('nav a[href="#'+item+'"]').click({timeout:1800})
     else await page.selectOption('#quick',item)
     await page.locator('article#'+item).waitFor({state:'visible',timeout:1500})
     if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('overflow '+width+' '+item)
   }
   console.log({width,sections:ret.sections,links:ret.files,missing,errors})
   if(errors.length)throw Error('runtime')
   await page.close()
 }
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
