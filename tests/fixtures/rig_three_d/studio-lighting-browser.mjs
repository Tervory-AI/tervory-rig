// Native Chromium proof of the shipped public mount and both shared runtimes.
// The only asset is the existing box fixture; the second variant is made in memory.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import http from 'node:http';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';
import {instrumentWebGL} from './webgl-proof.mjs';
const require = createRequire(import.meta.url);
const {chromium} = require(process.env.RIG_PLAYWRIGHT_PATH || '../../../scripts/browser-check/node_modules/playwright');
const root = process.cwd(), bundle = path.join(root, 'agents/rig/rigbox/three_d/widget');
const output = path.join(root, '.tmp/live-studio-proof');
await fs.mkdir(output, {recursive:true});
const box = await fs.readFile('tests/fixtures/rig_three_d/models/centre.glb');
const document = JSON.parse(box.subarray(20, 20 + box.readUInt32LE(12)));
document.materials[0].pbrMetallicRoughness = {baseColorFactor:[0.65,0.32,0.08,1], metallicFactor:0.85, roughnessFactor:0.28};
const json = Buffer.from(JSON.stringify(document).padEnd(Math.ceil(JSON.stringify(document).length/4)*4, ' '));
const tail = box.subarray(20 + box.readUInt32LE(12));
const second = Buffer.concat([box.subarray(0,20),json,tail]);
second.writeUInt32LE(second.length,8); second.writeUInt32LE(json.length,12);
const id = '00000000-0000-0000-0000-000000000001';
const model = {id,product_id:id,role:'centre',mount:null,url:`/v1/rig/3d/assets/${id}`,
  size_bytes:box.length,sha256:createHash('sha256').update(box).digest('hex')};
const assembly = {available:true,sample:true,product_id:id,photo:'',valid_until:4102444800,models:[model],options:{},total:{amount:1,currency:'USD',indicative:true}};
const server = http.createServer(async (req,res) => {
  try {
    if(req.url === '/') {res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta name="viewport" content="width=device-width"><style>body{margin:0}#direct{width:100%;height:300px;display:block}</style><main id="host"></main>');return;}
    if(req.url === model.url || req.url === '/second.glb') {res.end(req.url === model.url ? box : second);return;}
    if(req.url === '/v1/rig/3d/capabilities' || req.url === '/v1/rig/3d/assembly') {
      res.setHeader('Content-Type','application/json');res.end(JSON.stringify(req.url.endsWith('capabilities')?{rig_3d:true}:assembly));return;
    }
    const filename = path.resolve(bundle,req.url.replace(/^\/3d\//,''));
    if(!filename.startsWith(bundle+path.sep)) throw Error('Unknown route');
    res.setHeader('Content-Type',filename.endsWith('.js')?'text/javascript':'application/octet-stream');res.end(await fs.readFile(filename));
  } catch {res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const base = `http://127.0.0.1:${server.address().port}`;
const report = {manifest:JSON.parse(await fs.readFile(path.join(bundle,'manifest.json'),'utf8')),viewports:[]};
const browser = await chromium.launch({executablePath:process.env.READ1_CHROMIUM_EXECUTABLE || '/usr/bin/chromium',
  args:['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
report.browser=browser.version();
try {
  for(const width of [1440,320]) {
    const page = await browser.newPage({viewport:{width,height:1000},deviceScaleFactor:3,reducedMotion:'reduce'});
    const errors=[], requests=[], failed=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>requests.push(r.url()));
    page.on('response',r=>{if(r.status()>=400) failed.push(r.url());});
    await page.route('**/*',route=>route.request().url().startsWith(base+'/')?route.continue():route.abort());
    await page.addInitScript(instrumentWebGL);
    await page.goto(base);
    await page.evaluate(async ({id})=>{
      const {mount}=await import('/3d/widget-entry.js');
      window.closeViewer=await mount(document.querySelector('#host'),location.origin,'rk_pub_offline',{product_id:id,tier:'fixture',choices:{}},null,{productName:'Ordinary box fixture'});
      await window.settleFrames();
    },{id});
    await page.locator('[data-state=ready]').waitFor();
    const canvas=page.locator('canvas');
    assert(await canvas.getAttribute('aria-label'));
    assert(await canvas.evaluate(c=>c.width <= Math.ceil(c.getBoundingClientRect().width*2)),'Widget DPR cap');
    const before=await canvas.screenshot();
    await canvas.focus(); await page.keyboard.press('ArrowRight');
    await page.evaluate(()=>window.settleFrames());
    assert(!before.equals(await canvas.screenshot()),'Keyboard rotation changes pixels');
    const idle=await page.evaluate(()=>window.proof().draws);
    await page.waitForTimeout(250);
    assert.equal(await page.evaluate(()=>window.proof().draws),idle,'Static viewer must stop drawing');
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Narrow layout');
    await page.screenshot({path:path.join(output,`widget-${width}.png`),fullPage:true});
    await page.evaluate(()=>{window.closeViewer();window.closeViewer();});
    await page.waitForTimeout(100);
    assert.deepEqual(await page.evaluate(()=>window.proof().resources),[],'Public unmount releases context');
    assert.equal(await page.evaluate(()=>window.proof().activeObservers),0);
    // Both runtime exports retain their public API and recover the same canvas.
    for(const runtime of ['preview/runtime.js','terminal-runtime.js']) {
      await page.goto(base);
      await page.evaluate(async ({runtime,model})=>{
        const canvas=document.createElement('canvas');canvas.id='direct';canvas.tabIndex=0;document.querySelector('#host').append(canvas);
        window.runtime=await import('/3d/'+runtime);window.fixtureModel=model;
        window.payloads=await Promise.all([model.url,'/second.glb'].map(async url=>(await fetch(url)).arrayBuffer()));
        window.makeStage=async index=>runtime.startsWith('preview')?window.runtime.createStage(canvas,[model],[window.payloads[index]],true):window.runtime.createStage(canvas,window.payloads[index],true);
        window.stage=await window.makeStage(0);await window.settleFrames();
      },{runtime,model});
      const first=await page.locator('canvas').screenshot();
      for(let i=0;i<4;i++) {
        const residue=await page.evaluate(async i=>{window.stage.dispose(false);const left=window.proof().resources;window.stage=await window.makeStage((i+1)%2);await window.settleFrames();return left;},i);
        assert.deepEqual(residue,[],'Every GPU resource must be deleted on replace without losing the context');
        if(i===0) assert(!first.equals(await page.locator('canvas').screenshot()),'Second box changes pixels');
      }
      const idle=await page.evaluate(()=>window.proof().draws);await page.waitForTimeout(250);
      assert.equal(await page.evaluate(()=>window.proof().draws),idle,'Reduced-motion runtime must stop drawing');
      if(runtime === 'terminal-runtime.js') {
        const position=await page.evaluate(()=>window.stage.stats().position);
        await page.locator('canvas').focus();await page.keyboard.press('ArrowRight');
        assert.notDeepEqual(await page.evaluate(()=>window.stage.stats().position),position,'Terminal keyboard rotation');
        const rotated=await page.evaluate(()=>window.stage.stats().position);
        await page.keyboard.press('Control+ArrowRight');
        assert.deepEqual(await page.evaluate(()=>window.stage.stats().position),rotated,'Modifier chords retain their browser meaning');
        await page.keyboard.press('Home');
        assert((await page.evaluate(()=>window.stage.stats().position)).every((n,i)=>Math.abs(n-position[i])<1e-10),'Home restores the terminal camera');
      }
      await page.evaluate(()=>{window.stage.attract?.(true);window.stage.reduced(false);});
      await page.waitForTimeout(200);
      assert((await page.evaluate(()=>window.proof().draws))>idle,'Motion opt-in resumes animation');
      await page.evaluate(()=>{window.stage.reduced(true);});
      await page.evaluate(()=>window.settleFrames());
      const stopped=await page.evaluate(()=>window.proof().draws);await page.waitForTimeout(100);
      assert.equal(await page.evaluate(()=>window.proof().draws),stopped,'Changing reduced-motion preference stops animation');
      await page.evaluate(()=>{
        const canvas=document.querySelector('canvas');window.loss=canvas.getContext('webgl2').getExtension('WEBGL_lose_context');
        window.recovered=false;canvas.addEventListener('webglcontextrestored',()=>window.recovered=true,{once:true});window.loss.loseContext();
      });
      await page.waitForTimeout(100);
      const lost=await page.evaluate(()=>window.proof().draws);await page.waitForTimeout(100);
      assert.equal(await page.evaluate(()=>window.proof().draws),lost,'Lost contexts must not draw');
      await page.evaluate(()=>window.loss.restoreContext());
      await page.waitForFunction(()=>window.recovered);
      await page.evaluate(()=>window.settleFrames());
      assert((await page.evaluate(()=>window.proof().draws))>lost,'Restored context draws again');
      const restored=await page.locator('canvas').screenshot();assert(restored.length>1000);
      await page.evaluate(()=>{window.stage.rotate(0.25);});await page.evaluate(()=>window.settleFrames());
      assert(!restored.equals(await page.locator('canvas').screenshot()),'Recovered model remains interactive');
      await page.evaluate(()=>{window.stage.dispose();window.stage.dispose();});
      assert.equal(await page.evaluate(()=>window.proof().activeObservers),0);
      assert.deepEqual(await page.evaluate(()=>window.proof().resources),[],'Restored runtime must release every GPU allocation');
      const closed=await page.evaluate(()=>window.proof().draws);await page.waitForTimeout(100);
      assert.equal(await page.evaluate(()=>window.proof().draws),closed,'Disposed runtimes must stop drawing');
    }
    assert.deepEqual(errors,[]);assert.deepEqual(failed,[]);
    assert(requests.every(url=>url.startsWith(base+'/')),'No external runtime dependencies');
    report.viewports.push({width,mount:true,keyboard:true,idle:true,replacement:true,contextRecovery:true,cleanup:true,errors,requests:[...new Set(requests)].map(url=>url.slice(base.length))});
    console.log(`PASS: shipped widget ${width}px; mount, keyboard, idle, two fixtures, context recovery and cleanup`);
    await page.close();
  }
  await fs.writeFile(path.join(output,'report.json'),JSON.stringify(report,null,2)+'\n');
} finally {await browser.close();server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
