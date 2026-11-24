const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'piano-edge-'));
const edge = spawn('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', [
  '--headless=new', '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
  '--no-first-run', '--disable-extensions', '--disable-background-timer-throttling',
  '--disable-renderer-backgrounding', '--remote-debugging-port=0', '--window-size=1280,820',
  '--user-data-dir=' + profile, 'about:blank',
], {windowsHide:true, stdio:'ignore'});
const root = 'http://127.0.0.1:8000';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(fn, label, ms = 10000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const value = await fn(); if (value) return value; await wait(50); }
  throw Error('Timed out: ' + label);
}

(async () => {
  const port = await until(() => {
    const file = path.join(profile, 'DevToolsActivePort');
    return fs.existsSync(file) && fs.readFileSync(file, 'utf8').split(/\r?\n/)[0];
  }, 'Edge CDP port');
  const pages = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
  const ws = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  const errors = [], responses = new Map(), pending = new Map();
  let id = 0;
  ws.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (msg.id) {
      const {resolve, reject} = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(Error(JSON.stringify(msg.error))); else resolve(msg.result);
    }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails);
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') errors.push(msg.params);
    if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') errors.push(msg.params.entry.text);
    if (msg.method === 'Network.responseReceived') responses.set(new URL(msg.params.response.url).pathname, msg.params.response.status);
  };
  const call = (method, params = {}) => new Promise((resolve, reject) => {
    pending.set(++id, {resolve, reject});
    ws.send(JSON.stringify({id,method,params}));
  });
  async function evaluate(expression) {
    const res = await call('Runtime.evaluate', {expression,returnByValue:true,awaitPromise:true});
    if (res.exceptionDetails) throw Error(JSON.stringify(res.exceptionDetails));
    return res.result.value;
  }
  async function click(selector) {
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block:'center'})`);
    const {x,y} = await evaluate(`(() => {const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);
    for (const type of ['mousePressed', 'mouseReleased']) await call('Input.dispatchMouseEvent', {type,x,y,button:'left',clickCount:1});
  }
  async function screenshot(name) {
    const {data} = await call('Page.captureScreenshot', {format:'png'});
    fs.writeFileSync(path.join(os.tmpdir(), name), Buffer.from(data,'base64'));
    return data;
  }
  await Promise.all(['Page.enable','Runtime.enable','Log.enable','Network.enable','DOM.enable'].map(method => call(method)));

  await call('Page.navigate',{url:root+'/handoff-bundle/hand-workshop/'});
  await until(()=>evaluate("Boolean(window.handWorkshop?.state().status.includes('มือ Blender 07'))"),'Blender hand model',60000);
  const state=await evaluate('window.handWorkshop.state()');
  assert.equal(state.bones.length,34);assert.equal(state.meshCount,2);
  assert.equal(state.keyCount,88);assert.equal(state.keyboardRevision,'workshop-keyboard-v2');
  const thumb = "window.handWorkshop.model().getObjectByName('Piano_R_Thumb_CMC')";
  const restThumb = await evaluate(thumb+'.quaternion.toArray()');
  for (const degrees of [-35, 35, 0]) {
    await evaluate(`document.querySelector('#thumb-roll').value=${degrees};document.querySelector('#thumb-roll').dispatchEvent(new Event('input'))`);
    const q = await evaluate(thumb+'.quaternion.toArray()');
    const dot = q.reduce((sum, value, i) => sum + value * restThumb[i], 0);
    assert(Math.abs(dot-Math.cos(degrees*Math.PI/360)) < .00001,'thumb roll did not compose with the flex pose');
  }
  console.log('authored',JSON.stringify(state));
  await screenshot('piano-authored-hands-overview.png');
  await click('#nail-close');
  await screenshot('piano-nail-v7-detail.png');
  await click('#joint-close');
  await screenshot('piano-joint-v7-detail.png');
  await click('#zoom');
  await screenshot('piano-authored-hand-detail.png');
  const before=await evaluate("window.handWorkshop.model().getObjectByName('Piano_R_Index_PIP').getWorldPosition(window.handWorkshop.model().position.clone()).toArray()");
  await evaluate("document.querySelector('#pose').value='closed';document.querySelector('#pose').dispatchEvent(new Event('change'))");
  const after=await evaluate("window.handWorkshop.model().getObjectByName('Piano_R_Index_PIP').getWorldPosition(window.handWorkshop.model().position.clone()).toArray()");
  assert(Math.hypot(...before.map((v,i)=>v-after[i]))>.006,'finger controls did not move child joints');
  const targets = await evaluate(`(() => {
    const mesh=window.handWorkshop.model().getObjectByName('Blender_R_Hand');
    return {names:Object.keys(mesh.morphTargetDictionary),weights:mesh.morphTargetInfluences,
            normal:Boolean(mesh.material.normalMap),wrinkle:Boolean(mesh.material.jointDetailTexture0)};
  })()`);
  assert.equal(targets.names.length,14);
  assert(targets.weights.every(value=>value>0 && value<=1),'closed pose should activate every corrective');
  assert(targets.normal && targets.wrinkle,'joint normal textures were not loaded');
  await evaluate("document.querySelector('#pose').value='flat';document.querySelector('#pose').dispatchEvent(new Event('change'))");
  assert((await evaluate("window.handWorkshop.model().getObjectByName('Blender_R_Hand').morphTargetInfluences")).every(value=>value===0));
  const formula = await evaluate(`(async()=>{
    const {flexWeight}=await import('./correctives.mjs');
    const q=a=>({x:Math.sin(a*Math.PI/360),y:0,z:0,w:Math.cos(a*Math.PI/360)});
    return [flexWeight(q(-10),[1,0,0],[8,80]),flexWeight(q(44),[1,0,0],[8,80]),
            flexWeight(q(90),[1,0,0],[8,80]),flexWeight({x:-q(44).x,y:0,z:0,w:-q(44).w},[1,0,0],[8,80])];
  })()`);
  formula.forEach((value,i)=>assert(Math.abs(value-[0,.5,1,.5][i])<1e-6));
  await evaluate("document.querySelector('#pose').value='closed';document.querySelector('#pose').dispatchEvent(new Event('change'))");
  await screenshot('piano-authored-hand-flex.png');
  await evaluate("document.querySelector('#pose').value='piano';document.querySelector('#pose').dispatchEvent(new Event('change'))");
  await click('#top');
  await screenshot('piano-authored-hands-piano.png');
  await click('#palm');
  await screenshot('piano-authored-hand-palm.png');
  assert.deepEqual(errors,[],'browser errors: '+JSON.stringify(errors));
  await evaluate("document.querySelector('#keyboard').checked=true;document.querySelector('#keyboard').dispatchEvent(new Event('change'))");
  for(const phrase of ['chord-white','chord-mixed','left-hand','octave','locked-finger','chord-shapes']){
    const targetTime=phrase==='chord-shapes'?6.2:.6;
    await evaluate(`window.handWorkshop.loadPhrase(${JSON.stringify(phrase)})`);
    assert.equal((await evaluate('window.handWorkshop.state()')).motion,phrase,'cached phrase did not activate');
    assert(await evaluate("document.querySelector('#pose').disabled"),'manual pose must not override cached bones');
    await evaluate(`document.querySelector('#music-timeline').value='${targetTime}';document.querySelector('#music-timeline').dispatchEvent(new Event('input'));window.pianoAudio.update()`);
    const before=await evaluate("window.handWorkshop.model().getObjectByName('Piano_R_Index_DIP').quaternion.toArray()");
    const poseError=await evaluate(`(async()=>{
      const {sampleMotion}=await import('../hand-solver/motion-player.mjs');
      const motion=await (await fetch('../hand-solver/out-trajectory-qp-preview/${phrase}.motion.json')).json();
      const pose=sampleMotion(motion,window.pianoAudio.state().time),model=window.handWorkshop.model();
      let error=0;
      for(const side of ['L','R'])for(const [index,name] of motion.hands[side].bones.entries()){
        const q=model.getObjectByName(name).quaternion.toArray();
        error=Math.max(error,...q.map((value,c)=>Math.abs(value-pose[side].q[index*4+c])));
      }
      for(const id of motion.keys.ids){
        const matrix=window.handWorkshop.keyMatrix(+id.slice(3));
        error=Math.max(error,Math.abs(Math.atan2(matrix[6],matrix[5])-pose.keys[id]));
      }
      return error;
    })()`);
    assert(poseError<1e-10,'workshop bones differ from saved motion');
    await evaluate("document.querySelector('#music-timeline').value='1';document.querySelector('#music-timeline').dispatchEvent(new Event('input'));window.pianoAudio.update()");
    await evaluate(`document.querySelector('#music-timeline').value='${targetTime}';document.querySelector('#music-timeline').dispatchEvent(new Event('input'));window.pianoAudio.update()`);
    assert.deepEqual(await evaluate("window.handWorkshop.model().getObjectByName('Piano_R_Index_DIP').quaternion.toArray()"),before,'cached seek depends on history');
    assert((await evaluate('window.pianoAudio.performance().notes.length'))>0);
  }
  await click('#top');
  await screenshot('piano-workshop-cached-top.png');
  await click('#side');
  await screenshot('piano-workshop-cached-side.png');
  await click('#music-demo');
  await until(()=>evaluate('window.handWorkshop.state().motion===null'),'demo clears cached hands');
  assert(!(await evaluate("document.querySelector('#pose').disabled")),'manual pose must return after replacing the song');
  await evaluate(`(async()=>{
    const originalFetch=window.fetch;
    window.fetch=async(...args)=>{
      const response=await originalFetch(...args);
      if(String(args[0]).endsWith('locked-finger.motion.json')){
        const motion=await response.json();motion.metadata.calibrationSources.glbSha256='stale-model';
        return new Response(JSON.stringify(motion),{status:200,headers:{'Content-Type':'application/json'}});
      }
      return response;
    };
    try{await window.handWorkshop.loadPhrase('locked-finger');}finally{window.fetch=originalFetch;}
  })()`);
  assert.equal((await evaluate('window.handWorkshop.state()')).motion,null);
  assert((await evaluate('window.handWorkshop.state().status')).includes('ต้องคำนวณท่ามือใหม่'),'stale model hash must reject cached motion');
  assert.deepEqual(errors,[],'cached playback browser errors: '+JSON.stringify(errors));
  await evaluate("document.querySelector('#source').value='reference';document.querySelector('#source').dispatchEvent(new Event('change'))");
  await until(()=>evaluate("window.handWorkshop.state().status.includes('มือเดิมอ้างอิง')"),'original reference',25000);
  await screenshot('piano-hand-reference-workshop.png');
  assert.deepEqual(errors,[],'reference browser errors: '+JSON.stringify(errors));
  console.log('PASS: authored rig/morphs, six cached phrases with audio and deterministic seek, song replacement clears cached pose, reference model, no browser errors');
  ws.close();
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>edge.kill());
setTimeout(()=>{edge.kill();process.exit(2)},120000).unref();
