const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const mode=['qp','qp-corpus','replay'].includes(process.env.HAND_SOLVER_VIEW_MODE)?process.env.HAND_SOLVER_VIEW_MODE:'safe';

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


  const initialFixture=mode==='safe'?'left-hand':'chord-white';
  const query=mode==='qp-corpus'?'qp=corpus':mode;
  await call('Page.navigate',{url:root+`/handoff-bundle/hand-solver/viewer.html?${query}&fixture=${initialFixture}`});
  try {
    await until(()=>evaluate('Boolean(window.handSolverViewer)'), 'replay viewer',60000);
  } catch(error) {
    console.error('Viewer startup errors:',JSON.stringify(errors));
    throw error;
  }
  await evaluate(`window.handSolverViewer.load('${initialFixture}')`);
  const state=await evaluate('window.handSolverViewer.state()');
  assert.equal(state.bones,34);
  for (const t of [1.44,1.473,1.5,1.52,1.72]) {
    await evaluate(`window.handSolverViewer.seek(${t})`);
    const slider=await evaluate("({value:+document.querySelector('#time').value,min:+document.querySelector('#time').min,max:+document.querySelector('#time').max})");
    assert(Math.abs(slider.value-Math.max(slider.min,Math.min(slider.max,t)))<=.00011,'seek slider differs from pose time');
    const before=await evaluate("window.handSolverViewer.boneWorld('Piano_L_Index_DIP')");
    assert(before.every(Number.isFinite));
    await evaluate('window.handSolverViewer.seek(0.7)');
    await evaluate(`window.handSolverViewer.seek(${t})`);
    assert.deepEqual(await evaluate("window.handSolverViewer.boneWorld('Piano_L_Index_DIP')"),before);
  }
  await evaluate('window.handSolverViewer.view(-.2,.04,-.04,.4,.1,1.2)');
  await screenshot('piano-replay-left-hand.png');
  assert((await evaluate("document.querySelector('#status').textContent")).includes('EXPERIMENT'));
  const quality=await evaluate("document.querySelector('#motion-quality').textContent");
  assert(quality.includes(mode==='safe'||mode==='replay'?'ผลทดลองเก่า':'ยังไม่ยืนยันความเป็นธรรมชาติ'));
  assert((await evaluate("document.querySelector('#latest-motion').getAttribute('href')")).includes('fixture='));
  assert.equal(await evaluate("document.querySelector('#motion-source').textContent"),
    'hand-solver/' + (mode==='qp'?'out-trajectory-qp-preview':mode==='qp-corpus'?'out-trajectory-qp-v6-all':mode==='replay'?'out-replay':'out-replay-safe'));
  const reportText=await evaluate("document.querySelector('#report').textContent");
  for(const label of ['angular acceleration max','angular jerk p95','original IK wall','trajectory refinement wall']){
    assert(reportText.includes(label),'missing report label '+label);
  }
  const fixtures=await evaluate("Array.from(document.querySelector('#fixture').options,o=>o.value)");
  if(mode==='safe')assert.equal(fixtures.length,14,'full replay fixture set');
  else assert(fixtures.includes('chord-white'),'verified QP chord fixture');
  for (const fixture of fixtures) {
    await evaluate(`window.handSolverViewer.load(${JSON.stringify(fixture)})`);
    assert.equal((await evaluate('window.handSolverViewer.state()')).fixture,fixture);
    const latestLink=new URL(await evaluate("document.querySelector('#latest-motion').getAttribute('href')"),root);
    assert(latestLink.searchParams.has('qp')&&latestLink.searchParams.get('fixture')===fixture,'latest link must preserve the selected case and leave the historical result');
    const sampled=await evaluate(`(() => {
      const min=+document.querySelector('#time').min,max=+document.querySelector('#time').max;
      for(let t=min;t<=max;t+=1/30){
        window.handSolverViewer.seek(t);
        for(const name of ['Piano_L_Index_DIP','Piano_R_Thumb_IP']){
          if(!window.handSolverViewer.boneWorld(name).every(Number.isFinite))return false;
        }
      }return true;
    })()`);
    assert(sampled,'nonfinite playback '+fixture);
  }
  for (const [fixture,time] of [['left-hand',1.52],['chord-white',.6],['chord-mixed',.6],['octave',.6],['chord-shapes',2.2],['locked-finger',1.0],['scale-thumb-under',2.6155]]) {
    if(!fixtures.includes(fixture))continue;
    await evaluate(`window.handSolverViewer.load('${fixture}');`);
    await evaluate(`window.handSolverViewer.seek(${time})`);
    if(fixture==='left-hand')await evaluate('window.handSolverViewer.view(-.2,.04,-.04,.4,.1,1.2)');
    else await evaluate('window.handSolverViewer.view(.12,.04,-.04,.42,.1,1.2)');
    await screenshot('piano-'+mode+'-'+fixture+'-top.png');
    if(fixture==='chord-mixed'||fixture==='chord-white'||fixture==='locked-finger'){
      await evaluate('window.handSolverViewer.view(.12,.04,-.04,.42,1.2,.25)');
      await screenshot('piano-'+mode+'-'+fixture+'-side.png');
    }
  }
  assert.deepEqual(errors,[]);
  console.log(`PASS: all ${fixtures.length} available ${mode} fixtures play with finite transforms, deterministic seek, experiment label and no browser errors`);
  ws.close();
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>edge.kill());
setTimeout(()=>{edge.kill();process.exit(2)},120000).unref();
