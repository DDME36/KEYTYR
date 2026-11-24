import {SampleBank,PianoTransport,compilePerformance,renderPerformance,wavBlob,RELEASE_SECONDS} from './engine.mjs';
import {exportVideo} from './video.mjs';

function demo(){
  const notes=[],pedals=[];
  for(let bar=0;bar<4;bar++){
    const t=bar*3,root=[48,45,53,43][bar];
    [root,root+7,root+12].forEach(pitch=>notes.push({t,dur:.35,pitch,vel:[.25,.54,.87,.54][bar],channel:0}));
    [60,64,67,72,71,67].forEach((pitch,i)=>notes.push({t:t+.5+i*.35,dur:.24,pitch:pitch+[0,0,0,-2][bar],vel:[.23,.52,.88][i%3],channel:1}));
    pedals.push({t:t+.18,channel:0,value:127},{t:t+2.55,channel:0,value:0});
  }
  return {notes,pedals};
}

const smooth=(x,a,b)=>{const t=Math.max(0,Math.min(1,(x-a)/(b-a)));return t*t*(3-2*t);};

export function setupWorkshopAudio(onFrame,view){
  const section=document.createElement('section');section.id='music-controls';
  section.innerHTML=`<hr><label for="music-file">เปิดเพลง MIDI</label><input id="music-file" type="file" accept=".mid,.midi" style="width:100%;font-size:12px"><div class="row"><button id="music-play" disabled>เล่นเพลง</button><button id="music-restart" disabled>เริ่มใหม่</button></div><div class="row"><button id="music-demo">เพลงทดลอง</button><button id="music-wav" disabled>บันทึก WAV</button></div><label for="music-timeline" id="music-time">0.00 / 0.00 วิ</label><input id="music-timeline" type="range" min="0" max="0" value="0" step=".01" disabled><div class="row"><label for="music-speed" style="margin:0">ความเร็ว<select id="music-speed"><option value="0.5">0.5×</option><option value="0.75">0.75×</option><option value="1" selected>1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option></select></label><label for="music-volume" style="margin:0">เสียง<input id="music-volume" type="range" min="0" max="1" step=".01" value=".8"></label></div><p id="music-status" class="muted" role="status">กำลังโหลดเสียงเปียโน…</p><p id="pedal-state" class="muted">Sustain: ปล่อย</p><p class="muted">เสียงและคีย์เล่นตามเพลง มือยังเป็นท่าทดลอง<br>Salamander Grand Piano · Alexander Holm<br><a href="../piano-audio/salamander/ATTRIBUTION.txt" target="_blank" rel="noopener">เครดิตเสียง · CC BY 3.0</a></p>`;
  document.querySelector('aside').append(section);
  section.insertAdjacentHTML('beforeend',`<hr><label for="video-size">ส่งออกวิดีโอบนเครื่อง</label><select id="video-size"><option value="1280,720">1280 × 720</option><option value="1920,1080">1920 × 1080</option></select><div class="row"><select id="video-fps" aria-label="เฟรมต่อวินาที"><option value="30">30 fps</option><option value="60">60 fps</option></select><select id="video-format" aria-label="รูปแบบวิดีโอ"><option value="auto">อัตโนมัติ</option><option value="mp4">MP4</option><option value="webm">WebM</option></select></div><div class="row"><label for="video-from">จากวินาที<input id="video-from" type="number" min="0" step=".1" value="0" style="width:100%"></label><label for="video-to">ถึงวินาที<input id="video-to" type="number" min="0" step=".1" placeholder="จบเพลง" style="width:100%"></label></div><label class="check"><input id="video-disk" type="checkbox">บันทึกตรงลงดิสก์</label><div class="row"><button id="video-export" disabled>สร้างวิดีโอ</button><button id="video-cancel" disabled>ยกเลิก</button></div><p id="video-status" class="muted" role="status">สร้างครบทีละเฟรม ภาพและเสียงตามเวลาเดียวกัน</p>`);
  const $=id=>document.getElementById(id),status=text=>$('music-status').textContent=text;
  const bankReady=SampleBank.open();bankReady.catch(error=>status(error.message));
  let bank,transport,context,input,compiled,offset=0,speed=1,generation=0,busy=false,resumeAfterSeek=null,url,lastFrame,exporting=false,exportAbort,lastExport;
  const duration=()=>compiled?compiled.endTime+(RELEASE_SECONDS+.03)*speed:0;
  function controls(){const disabled=busy||!compiled?.notes.length;$('music-play').disabled=$('music-restart').disabled=$('music-wav').disabled=$('music-timeline').disabled=$('video-export').disabled=disabled;$('music-file').disabled=$('music-demo').disabled=busy;$('music-play').textContent=transport?.running?'พักเพลง':'เล่นเพลง';}
  async function load(read,title){
    const token=++generation;transport?.pause();busy=true;controls();status('กำลังเตรียมเสียง…');
    try{
      const nextInput=await read(),next=compilePerformance(nextInput);if(!next.notes.length)throw Error('ไม่พบโน้ตเปียโน');
      const nextBank=await bankReady;await nextBank.prepare(next);if(token!==generation)return;
      input=nextInput;compiled=next;bank=nextBank;offset=0;
      if(transport){transport.performance=compiled;transport.offset=0;}
      $('music-timeline').max=String(duration());$('music-timeline').value='0';status(`${title} · ${compiled.notes.length} โน้ต · เสียง 3 ระดับความแรง`);
      return compiled;
    }catch(error){if(token===generation)status('เปิดเพลงไม่ได้ · '+error.message);}
    finally{if(token===generation){busy=false;controls();}}
  }
  async function ensureContext(){
    context??=new AudioContext();await context.resume();
    if(!transport){transport=new PianoTransport(context,bank);transport.performance=compiled;transport.offset=offset;transport.speed=speed;}
    transport.instrument.output.gain.setTargetAtTime(+$('music-volume').value,context.currentTime,.015);
  }
  $('music-play').onclick=async()=>{try{if(transport?.running)transport.pause();else{await ensureContext();transport.play();}controls();}catch(error){status('เปิดเสียงไม่ได้ · '+error.message);}};
  $('music-restart').onclick=()=>{offset=0;transport?.seek(0);$('music-timeline').value='0';};
  $('music-demo').onclick=()=>load(async()=>demo(),'เพลงทดลอง');
  $('music-file').onchange=()=>{const file=$('music-file').files[0];if(file)load(async()=>window.Midi.parseMidiPerformance(new Uint8Array(await file.arrayBuffer())),file.name);};
  $('music-speed').onchange=()=>{speed=+$('music-speed').value;transport?.setSpeed(speed);$('music-timeline').max=String(duration());};
  $('music-volume').oninput=()=>{if(context&&transport)transport.instrument.output.gain.setTargetAtTime(+$('music-volume').value,context.currentTime,.015);};
  $('music-timeline').oninput=()=>{if(resumeAfterSeek===null){resumeAfterSeek=!!transport?.running;transport?.pause();}offset=+$('music-timeline').value;transport?.seek(offset);};
  $('music-timeline').onchange=()=>{if(resumeAfterSeek&&transport&&transport.time<transport.duration)transport.play();resumeAfterSeek=null;controls();};
  $('music-wav').onclick=async()=>{
    if(busy||!input)return;transport?.pause();busy=true;controls();status('กำลังสร้าง WAV บนเครื่อง…');
    try{
      const buffer=await renderPerformance(bank,input,{speed,volume:+$('music-volume').value}),blob=wavBlob(buffer,`${bank.manifest.title}, by ${bank.manifest.author}. ${bank.manifest.license}. ${bank.manifest.licenseUrl} Source: ${bank.manifest.sourceUrl}. Selected layers; custom playback.`);
      if(url)URL.revokeObjectURL(url);url=URL.createObjectURL(blob);
      const link=document.createElement('a');link.href=url;link.download='piano-performance.wav';link.click();
      status(`สร้าง WAV แล้ว · ${(buffer.length/buffer.sampleRate).toFixed(2)} วิ · ${(blob.size/1e6).toFixed(1)} MB`);
    }catch(error){status('ส่งออกไม่ได้ · '+error.message);}finally{busy=false;controls();}
  };
  $('video-disk').disabled=typeof window.showSaveFilePicker!=='function';
  $('video-cancel').onclick=()=>{exportAbort?.abort();$('video-status').textContent='กำลังยกเลิก…';};
  $('video-export').onclick=async()=>{
    if(busy||!input)return;
    const from=+$('video-from').value,to=$('video-to').value===''?duration():+$('video-to').value;
    if(!Number.isFinite(from)||!Number.isFinite(to)||from<0||to<=from||to>duration()+.0001){$('video-status').textContent='ตรวจช่วงเวลาภายในเพลงก่อนส่งออก';return;}
    const [width,height]=$('video-size').value.split(',').map(Number),fps=+$('video-fps').value;
    let format=$('video-format').value,fileHandle,locked=[];
    try{
      if($('video-disk').checked){
        if(format==='auto')format='mp4';
        fileHandle=await window.showSaveFilePicker({suggestedName:'piano-video.'+format,types:[{description:format==='mp4'?'MP4 video':'WebM video',accept:{[format==='mp4'?'video/mp4':'video/webm']:['.'+format]}}]});
      }
      transport?.pause();busy=true;exporting=true;exportAbort=new AbortController();lastExport=null;
      locked=[...document.querySelectorAll('aside button,aside input,aside select')].map(element=>[element,element.disabled]);
      for(const [element] of locked)element.disabled=true;$('video-cancel').disabled=false;
      const result=await exportVideo({bank,performance:input,view:{...view,render:time=>{onFrame(frameAt(time));view.render(time);}},from,to,speed,volume:+$('music-volume').value,width,height,fps,format,fileHandle,signal:exportAbort.signal,onProgress:progress=>{
        $('video-status').textContent=progress.phase==='audio'?'กำลังสร้างเสียง…':progress.phase==='finalize'?'กำลังรวมไฟล์…':`สร้างภาพ ${progress.frame} / ${progress.frameCount} · ${Math.round(progress.fraction*100)}%`;
      }});
      if(result.blob){if(url)URL.revokeObjectURL(url);url=URL.createObjectURL(result.blob);const link=document.createElement('a');link.href=url;link.download='piano-video.'+result.extension;link.click();}
      lastExport={...result,blob:undefined};$('video-status').textContent=`บันทึก ${result.extension.toUpperCase()} แล้ว · ${result.frameCount} เฟรม · ${result.duration.toFixed(2)} วิ`;
    }catch(error){$('video-status').textContent=error.name==='AbortError'?'ยกเลิกแล้ว':'ส่งออกไม่ได้ · '+error.message;}
    finally{exporting=false;busy=false;exportAbort=null;for(const [element,disabled] of locked)element.disabled=disabled;$('video-cancel').disabled=true;controls();}
  };
  function frameAt(time){
    const amounts=new Map(),pedals=new Set();
    if(compiled){
      for(const note of compiled.notes){if(note.t-.035>time)break;if(time>=note.off+.05)continue;const amount=smooth(time,note.t-.035,note.t)*(1-smooth(time,note.off,note.off+.05));amounts.set(note.pitch,Math.max(amounts.get(note.pitch)??0,amount));}
      for(const event of compiled.pedals){if(event.t>time)break;if(event.down)pedals.add(event.channel);else pedals.delete(event.channel);}
    }
    return{time,amounts,pedals};
  }
  const api={
    loadPerformance:(performance,title)=>load(async()=>performance,title),
    get exporting(){return exporting;},
    update(){
      if(exporting)return;
      const time=transport?.time??offset;if(resumeAfterSeek===null)$('music-timeline').value=String(time);
      $('music-time').textContent=`${time.toFixed(2)} / ${duration().toFixed(2)} วิ`;
      const {amounts,pedals}=frameAt(time);
      $('pedal-state').textContent=pedals.size?`Sustain: กด · channel ${[...pedals].map(value=>value+1).join(', ')}`:'Sustain: ปล่อย';
      lastFrame={time,amounts,pedals};onFrame(lastFrame);controls();
    },
    state:()=>({ready:!!compiled,bank:bank?.manifest.id,time:transport?.time??offset,running:!!transport?.running,duration:duration(),voices:transport?.instrument.voices.size??0,decodedSamples:bank?.buffers.size??0,heldKeys:[...(lastFrame?.amounts??[])].filter(([,amount])=>amount>.5).map(([pitch])=>pitch),pedalChannels:[...(lastFrame?.pedals??[])],exporting,lastExport}),
    performance:()=>compiled,
    bank:()=>bank,
    context:()=>context,
    instrument:()=>transport?.instrument,
  };
  load(async()=>demo(),'เพลงทดลอง');
  return api;
}
