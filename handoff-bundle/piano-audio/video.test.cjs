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


  const downloadFolder=fs.mkdtempSync(path.join(os.tmpdir(),'piano-video-export-'));
  const blockedExternal=[];const previousMessage=ws.onmessage;
  ws.onmessage=event=>{const message=JSON.parse(event.data);if(message.method==='Fetch.requestPaused'){const request=message.params;if(new URL(request.request.url).origin===root)void call('Fetch.continueRequest',{requestId:request.requestId});else{blockedExternal.push(request.request.url);void call('Fetch.failRequest',{requestId:request.requestId,errorReason:'InternetDisconnected'});}return;}previousMessage(event);};
  await call('Fetch.enable',{patterns:[{urlPattern:'http*',requestStage:'Request'}]});
  await call('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloadFolder});
  await call('Page.navigate',{url:root+'/handoff-bundle/hand-workshop/'});
  await until(()=>evaluate('window.pianoAudio?.state().ready && window.handWorkshop?.state().bones.length===34'),'audio and hand model',40000);
  const result=await evaluate(`(async()=>{
    const {exportVideo}=await import('/handoff-bundle/piano-audio/video.mjs');
    const {Input,ALL_FORMATS,BlobSource,CanvasSink,AudioSampleSink}=await import('/handoff-bundle/piano-audio/vendor/mediabunny-1.65.2.mjs');
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');let restores=0,times=[];
    const view={canvas,ready:()=>true,begin(w,h){canvas.width=w;canvas.height=h;return()=>restores++;},render(t){times.push(t);ctx.fillStyle='rgb('+Math.round(t*100)+',60,150)';ctx.fillRect(0,0,canvas.width,canvas.height);}};
    const bank=window.pianoAudio.bank(),performance={notes:[{t:0,dur:.2,pitch:60,vel:.54,channel:0}],pedals:[{t:.05,value:127,channel:0},{t:1.4,value:0,channel:0}]};
    const exported=await exportVideo({bank,performance,view,from:.1,to:1.1,speed:1.25,width:320,height:180,fps:30,format:'webm'});
    const input=new Input({source:new BlobSource(exported.blob),formats:ALL_FORMATS});
    const video=await input.getPrimaryVideoTrack(),audio=await input.getPrimaryAudioTrack(),stats=await video.computePacketStats();
    const sink=new CanvasSink(video);const first=await sink.getCanvas(0);
    const red1=first.canvas.getContext('2d').getImageData(10,10,1,1).data[0];
    const last=await sink.getCanvas(.75),red2=last.canvas.getContext('2d').getImageData(10,10,1,1).data[0];
    const sample=await new AudioSampleSink(audio).getSample(.2),values=sample.toAudioBuffer().getChannelData(0);
    const audioRms=Math.sqrt(values.reduce((sum,v)=>sum+v*v,0)/values.length);sample.close();
    const info={frames:stats.packetCount,rate:stats.averagePacketRate,duration:await input.computeDuration(),audio:!!audio,audioRms,width:await video.getDisplayWidth(),height:await video.getDisplayHeight(),red1,red2,restores,timesFirst:times[0],timesLast:times.at(-1),extension:exported.extension};input.dispose();
    const controller=new AbortController();let writes=0,closed=false,aborted=false;
    const handle={async createWritable(){return{async write(){writes++;},async close(){closed=true;},async abort(){aborted=true;}};}};
    let cancelled=false;
    try{await exportVideo({bank,performance,view,from:0,to:1,width:320,height:180,fps:30,format:'webm',fileHandle:handle,signal:controller.signal,onProgress(p){if(p.phase==='video')controller.abort();}});}catch(error){cancelled=error.name==='AbortError';}
    let mp4={supported:false};const chunks=[];let committed=false;
    const streamHandle={async createWritable(){return{async write(part){chunks.push({position:part.position,data:Uint8Array.from(part.data)});},async close(){committed=true;},async abort(){}};}};
    try{
      const saved=await exportVideo({bank,performance,view,from:0,to:.5,width:320,height:180,fps:30,format:'mp4',fileHandle:streamHandle});
      const length=Math.max(...chunks.map(part=>part.position+part.data.length)),bytes=new Uint8Array(length);for(const part of chunks)bytes.set(part.data,part.position);
      const file=new Input({source:new BlobSource(new Blob([bytes])),formats:ALL_FORMATS});const track=await file.getPrimaryVideoTrack();
      mp4={supported:true,frames:(await track.computePacketStats()).packetCount,audio:!!await file.getPrimaryAudioTrack(),committed,bytes:length,extension:saved.extension};file.dispose();
    }catch(error){if(!error.message.includes('ไม่มีตัวเข้ารหัส'))throw error;}
    return {...info,cancelled,closed,aborted,restoresAfterCancel:restores-(mp4.supported?1:0),mp4};
  })()`);
  console.log('frame export',JSON.stringify(result));
  assert.equal(result.frames,24);assert.equal(result.width,320);assert.equal(result.height,180);assert.equal(result.audio,true);
  assert(Math.abs(result.duration-.8)<.05);assert(result.red2>result.red1+40,'encoded video did not preserve distinct rendered frames');
  assert(result.audioRms>.0001,'encoded audio track was silent');
  assert.equal(result.restores,1);assert.equal(result.cancelled,true);assert.equal(result.closed,false);assert.equal(result.aborted,true);assert.equal(result.restoresAfterCancel,2);
  if(result.mp4.supported){assert.equal(result.mp4.frames,15);assert.equal(result.mp4.audio,true);assert.equal(result.mp4.committed,true);}
  await evaluate("window.handWorkshop.loadPhrase('locked-finger')");
  assert.equal(await evaluate('window.handWorkshop.state().motion'),'locked-finger');
  await evaluate("document.querySelector('#video-format').value='webm';document.querySelector('#video-to').value='.8'");
  await click('#video-export');
  await until(()=>evaluate("document.querySelector('#video-status').textContent.includes('บันทึก WEBM แล้ว') || document.querySelector('#video-status').textContent.startsWith('ส่งออกไม่ได้')"),'real workshop render export',45000);
  const status=await evaluate("document.querySelector('#video-status').textContent");assert(status.includes('บันทึก WEBM แล้ว'),status);
  const state=await evaluate('window.pianoAudio.state()');assert.equal(state.lastExport.frameCount,24);assert.equal(state.exporting,false);
  assert.equal(await evaluate('window.handWorkshop.state().motion'),'locked-finger','export lost the matching hand motion');
  const file=path.join(downloadFolder,'piano-video.webm');await until(()=>fs.existsSync(file)&&fs.statSync(file).size>10000,'video download');
  assert.deepEqual(errors,[],'browser errors: '+JSON.stringify(errors));
  assert.deepEqual(blockedExternal,[],'video export attempted an external request with internet blocked');
  console.log('PASS: 24 exact-time frames, real video/audio tracks, decoded image changes, cancellation preserves file, renderer restore, 720p workshop export',fs.statSync(file).size);
  ws.close();
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>edge.kill());
setTimeout(()=>{edge.kill();process.exit(2)},150000).unref();
