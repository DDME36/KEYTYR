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

  const downloadFolder=fs.mkdtempSync(path.join(os.tmpdir(),'piano-audio-export-'));
  const blockedExternal=[];const previousMessage=ws.onmessage;
  ws.onmessage=event=>{const message=JSON.parse(event.data);if(message.method==='Fetch.requestPaused'){const request=message.params;if(new URL(request.request.url).origin===root)void call('Fetch.continueRequest',{requestId:request.requestId});else{blockedExternal.push(request.request.url);void call('Fetch.failRequest',{requestId:request.requestId,errorReason:'InternetDisconnected'});}return;}previousMessage(event);};
  await call('Fetch.enable',{patterns:[{urlPattern:'http*',requestStage:'Request'}]});
  await call('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloadFolder});
  await call('Page.addScriptToEvaluateOnNewDocument',{source:`{
    const Context=window.AudioContext;
    window.AudioContext=class extends Context{
      createGain(){const gain=super.createGain(),connect=gain.connect.bind(gain);gain.connect=(destination,...ports)=>{if(destination!==this.destination)return connect(destination,...ports);const analyser=this.createAnalyser();analyser.fftSize=2048;connect(analyser);analyser.connect(destination);window.pianoProbe={rms(){const values=new Float32Array(analyser.fftSize);analyser.getFloatTimeDomainData(values);return Math.sqrt(values.reduce((sum,v)=>sum+v*v,0)/values.length);}};return analyser;};return gain;}
    };
  }`});
  await call('Page.navigate',{url:root+'/handoff-bundle/hand-workshop/'});
  await until(()=>evaluate("window.pianoAudio?.state().ready || document.querySelector('#music-status')?.textContent.includes('เปิดเพลงไม่ได้')"),'local FLAC sample bank',40000);
  assert(await evaluate('window.pianoAudio.state().ready'),await evaluate("document.querySelector('#music-status').textContent"));
  assert.equal(await evaluate('window.pianoAudio.state().bank'),'salamander-v3-three-layer');
  assert(await evaluate('window.pianoAudio.state().decodedSamples')>3);
  await click('#music-play');
  const signal=await until(()=>evaluate('window.pianoProbe?.rms()>.0003 && window.pianoProbe.rms()'),'audible sample playback',10000);
  await until(()=>evaluate('window.pianoAudio.state().time>.85'),'clock advances');
  const sustained=await evaluate('window.pianoAudio.state()');
  assert(sustained.pedalChannels.includes(0));assert(!sustained.heldKeys.includes(48),'released bass key remains down under sustain');
  await click('#music-play');
  const paused=await evaluate('window.pianoAudio.state().time');await wait(180);
  assert.equal(await evaluate('window.pianoAudio.state().time'),paused);assert.equal(await evaluate('window.pianoProbe.rms()'),0);
  await evaluate("document.querySelector('#music-timeline').value='1.1';document.querySelector('#music-timeline').dispatchEvent(new Event('input'));document.querySelector('#music-timeline').dispatchEvent(new Event('change'))");
  await click('#music-play');await until(()=>evaluate('window.pianoProbe.rms()>.0003'),'seek resumes sustained samples');
  await click('#music-play');
  const rendered=await evaluate(`(async()=>{
    const {renderPerformance,wavBlob}=await import('/handoff-bundle/piano-audio/engine.mjs');
    const original=window.pianoAudio.bank();const bank=Object.create(original);bank.manifest={...original.manifest,noises:[]};
    const notes=[{t:0,dur:.18,pitch:60,vel:.54,channel:0},{t:0,dur:.18,pitch:64,vel:.54,channel:1}];
    const data={notes,pedals:[{t:.06,channel:0,value:127},{t:1.2,channel:0,value:0}]};
    const held=await renderPerformance(bank,data),dry=await renderPerformance(bank,{notes,pedals:[]}),fast=await renderPerformance(bank,data,{speed:1.5});
    const rms=(buffer,start,end)=>{const a=buffer.getChannelData(0).slice(Math.round(start*buffer.sampleRate),Math.round(end*buffer.sampleRate));return Math.sqrt(a.reduce((sum,v)=>sum+v*v,0)/a.length);};
    let error=0;for(let i=0;i<4000;i++)error=Math.max(error,Math.abs(held.getChannelData(0)[i]-fast.getChannelData(0)[i]));
    const credited=await wavBlob(held,'Alexander Holm / CC BY 3.0').arrayBuffer(),decoded=await new OfflineAudioContext(2,1,44100).decodeAudioData(credited);
    return {held:rms(held,.55,.65),dry:rms(dry,.405,.425),tail:rms(held,1.43,1.45),sampleRate:held.sampleRate,frames:held.length,fastFrames:fast.length,initialWaveformError:error,creditedFrames:decoded.length,wavBytes:(await wavBlob(held).arrayBuffer()).byteLength};
  })()`);
  console.log('render',JSON.stringify(rendered),'liveRms',signal);
  assert(rendered.held>.0001);assert.equal(rendered.dry,0);assert.equal(rendered.tail,0);
  assert.equal(rendered.sampleRate,44100);assert.equal(rendered.frames,63945);assert.equal(rendered.fastFrames,46305);
  assert.equal(rendered.creditedFrames,63945);
  assert(rendered.initialWaveformError<1e-6,'speed changed early note waveform/pitch');
  await click('#music-wav');
  await until(()=>evaluate("document.querySelector('#music-status').textContent.includes('สร้าง WAV แล้ว')"),'offline WAV export',30000);
  const output=path.join(downloadFolder,'piano-performance.wav');await until(()=>fs.existsSync(output)&&fs.statSync(output).size>44,'WAV file download',30000);
  const wav=fs.readFileSync(output);assert.equal(wav.toString('ascii',0,4),'RIFF');assert.equal(wav.readUInt32LE(24),44100);assert.equal(wav.readUInt16LE(22),2);
  const track=Buffer.from([0,0x90,60,80,0,0x91,64,80,96,0xb0,64,127,96,0x80,60,0,0,0x81,64,0,0x87,0x40,0xb0,64,0,0,0xff,0x2f,0]);
  const header=Buffer.from([77,84,104,100,0,0,0,6,0,0,0,1,1,224,77,84,114,107,0,0,0,0]);header.writeUInt32BE(track.length,18);
  const midi=path.join(downloadFolder,'channel-sustain.mid');fs.writeFileSync(midi,Buffer.concat([header,track]));
  const {root:documentRoot}=await call('DOM.getDocument');const {nodeId}=await call('DOM.querySelector',{nodeId:documentRoot.nodeId,selector:'#music-file'});
  await call('DOM.setFileInputFiles',{nodeId,files:[midi]});
  await until(()=>evaluate("document.querySelector('#music-status').textContent.includes('channel-sustain.mid')"),'native MIDI file import');
  const imported=await evaluate('window.pianoAudio.performance().notes');assert.equal(imported.length,2);assert.equal(imported[0].channel,0);assert.equal(imported[1].channel,1);
  assert(Math.abs(imported[0].soundEnd-1.2)<1e-9);assert.equal(imported[1].soundEnd,.2);assert.equal(imported[0].dur,.2);
  await click('#music-play');
  await evaluate("const timeline=document.querySelector('#music-timeline');timeline.value=timeline.max;timeline.dispatchEvent(new Event('input'));timeline.dispatchEvent(new Event('change'))");
  const ended=await evaluate('window.pianoAudio.state()');assert.equal(ended.running,false);assert(Math.abs(ended.time-ended.duration)<1e-9);
  await evaluate("document.querySelector('#music-speed').value='0.5';document.querySelector('#music-speed').dispatchEvent(new Event('change'))");
  const slowed=await evaluate('window.pianoAudio.state()');assert.equal(slowed.running,false);assert(Math.abs(slowed.time-slowed.duration)<1e-9);
  assert.deepEqual(errors,[],'browser errors: '+JSON.stringify(errors));
  assert.deepEqual(blockedExternal,[],'app attempted an external request with internet blocked');
  assert(![...responses.keys()].some(url=>url.startsWith('/piano-samples/')||url.startsWith('/extracted/')),'new audio/hand preview fetched original Concert Creator assets');
  await screenshot('piano-new-audio-workshop.png');
  console.log('PASS: internet-isolated FLAC playback, physical keys/sustain, pause, seek, native MIDI import, channels, speed, offline render and WAV download',wav.length);
  ws.close();
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>edge.kill());
setTimeout(()=>{edge.kill();process.exit(2)},150000).unref();
