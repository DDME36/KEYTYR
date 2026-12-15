// Usage: set BRAVE_EXE and make Playwright available, then pass the review directory.
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const {join,resolve}=require('node:path');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const dir=resolve(process.argv[2]);
const viewer=JSON.parse(fs.readFileSync(join(dir,'viewer.json')));
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.BRAVE_EXE,headless:true});
  const errors=[];
  try {
    const page=await browser.newPage({viewport:{width:1280,height:820}});
    page.on('pageerror',e=>errors.push(e.message.slice(0,300)));
    page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('Network request '+r.url())});
    await page.goto(pathToFileURL(join(dir,'KEYTYR-Hand-Lab.html')).href,{timeout:90000});
    async function loaded(){
      await page.waitForFunction(()=>document.getElementById('busy').hidden ||
        document.getElementById('busy').textContent.includes('เปิดตัวอย่างไม่ได้'),null,{timeout:60000});
      assert(await page.locator('#busy').isHidden(),await page.locator('#busy').textContent());
    }
    await loaded();
    assert.equal(await page.locator('#speed').inputValue(),'1');
    const count=await page.locator('#songs button').count();
    assert(count>=4);
    await page.click('#audio');
    await page.waitForFunction(()=>sound&&Object.keys(buffers).length===30);
    const reports=[];
    for(let i=0;i<count;i++){
      await page.locator('#songs button').nth(i).click();
      await loaded();
      await page.waitForFunction(()=>t>clip.start+.12);
      await page.click('#play');
      const key=await page.evaluate(()=>clip.key);
      const row=viewer.results.find(r=>r.mode==='library'&&key==='viewer-'+r.id);
      let worst=0;
      for(const slot of ['a','b']){
        const before=await page.evaluate(()=>t);
        await page.click('#'+slot);
        await loaded();
        assert.equal(await page.evaluate(()=>t),before);
        assert.equal(await page.locator('#answer').textContent(),'');
        if(row){
          const tests=row.probes.concat(row.rows.filter(r=>r.lead===1||r.lead==='guarded')
            .map(r=>({...r.max,t:r.max.time,lead:r.lead})));
          const delta=await page.evaluate(points=>{
            const relevant=points.filter(p=>p.lead===opts.fingerLead);
            if(!relevant.length)throw Error('No matching samples');
            return relevant.map(p=>{
              t=p.t;draw();
              const point=engine.fingerPad(p.side,p.f);
              return Math.hypot(...point.world.map((x,j)=>x*1000-p.worldMm[j]));
            });
          },tests);
          worst=Math.max(worst,...delta);
        }
        await page.evaluate(()=>{t=clip.start+(clip.end-clip.start)*.47;draw()});
        if(slot==='a')await page.screenshot({path:join(dir,key+'.png')});
      }
      await page.locator('[data-vote="tie"]').click();
      assert((await page.locator('#answer').textContent()).length>10);
      reports.push({key,worstPadErrorMm:row?worst:null});
      console.log(key,worst);
    }
    const [download]=await Promise.all([page.waitForEvent('download'),page.click('#save')]);
    const votes=JSON.parse(fs.readFileSync(await download.path()));
    assert.equal(votes.length,count);
    assert(votes.every(r=>r.preferred==='tie'));
    await page.selectOption('#view','side');
    await page.selectOption('#speed','.5');
    await page.click('#again');
    await page.waitForFunction(()=>playing&&t>clip.start+.1);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(join(dir,'brave-check.json'),JSON.stringify({version:browser.version(),reports},null,2));
    assert(reports.every(r=>r.worstPadErrorMm===null||r.worstPadErrorMm<.01),'Check FK against the actual stage');
    console.log('Passed local A/B playback, seek, pitch bank, camera, vote export and sampled FK');
  } finally {await browser.close();}
})().catch(e=>{console.error(e.message.slice(0,650));process.exitCode=1});
