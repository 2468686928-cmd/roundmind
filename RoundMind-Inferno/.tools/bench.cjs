const { pathToFileURL } = require('node:url');
const path = require('node:path');
const { chromium } = require(process.env.RM_DEP + '/node/node_modules/playwright');
(async () => {
 const browser = await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',args:['--enable-unsafe-swiftshader']});
 try {
  const root=path.resolve('RoundMind-Inferno');
  const page=await browser.newPage({viewport:{width:1200,height:800}});
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',msg=>{if(msg.type()==='error') errors.push(msg.text());});
  await page.addInitScript(()=>{
   let calls=0, faces=0, last=0;
   const stats=[];
   for (const name of ['drawElements','drawArrays','drawElementsInstanced','drawArraysInstanced']){
    const source=WebGL2RenderingContext.prototype[name];
    WebGL2RenderingContext.prototype[name]=function(...args){
     calls++;
     if (args[0]===4) faces+=(name.includes('Arrays')?args[2]:args[1])/3*(name.endsWith('Instanced')?args.at(-1):1);
     return source.apply(this,args);
    };
   }
   const raf=window.requestAnimationFrame.bind(window);
   window.requestAnimationFrame=fn=>raf(now=>{
    if(last && calls){stats.push([now-last,calls,faces]);if(stats.length>700)stats.shift();}
    last=now;calls=0;faces=0;
    return fn(now);
   });
   window.rmStats=stats;
  });
  const begin=Date.now();
  await page.goto(pathToFileURL(path.join(root,'Inferno.html')).href);
  await page.locator('#map-file:enabled').waitFor({timeout:25000});
  await page.locator('#map-file').setInputFiles(path.join(root,'assets/Inferno.rmin'));
  await page.getByText(/竞技 5v5 · 官方地图/).waitFor({timeout:50000});
  const loadMs=Date.now()-begin;
  const result={loadMs};
  for (const side of ['T','CT']) {
    await page.locator('[data-spawn='+side+']').click();
    await page.waitForTimeout(14000);
    result[side]=await page.evaluate(async()=>{
     const samples=window.rmStats;
     samples.length=0;
     await new Promise(resolve=>setTimeout(resolve,3600));
     const median=i=>[...samples].sort((a,b)=>a[i]-b[i])[Math.floor(samples.length/2)]?.[i];
     return {frames:samples.length,ms:median(0)?.toFixed(1),draws:median(1),faces:median(2)};
    });
    if(process.env.RM_SHOTS) await page.screenshot({path:process.env.RM_SHOTS+'/inferno-refined-'+side+'.jpg',timeout:25000});
  }
  console.log(JSON.stringify({result,errors}));
  if(errors.length) process.exitCode=1;
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
