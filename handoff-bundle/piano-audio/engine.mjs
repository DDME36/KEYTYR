// Local sample playback. Physical key duration stays separate from sustain sound duration.
const finite = (value, label) => { if (!Number.isFinite(value)) throw Error(`${label} ต้องเป็นตัวเลข`); return value; };
const channelOf = value => { const channel=value??0;if(!Number.isInteger(channel)||channel<0||channel>15)throw Error('MIDI channel ต้องอยู่ระหว่าง 0–15');return channel; };
export const RELEASE_SECONDS=.22;

/** Lift unusually quiet MIDI performances so soft uploads still trigger balanced tone and gain without altering normal songs. */
export function normalizeNoteVelocities(notes, { targetP90 = 0.72, lowTriggerP90 = 0.65, maxGain = 3.0 } = {}) {
  const vels = (notes || []).map(n => n?.vel).filter(v => Number.isFinite(v) && v > 0).sort((a, b) => a - b);
  if (!vels.length) return notes;
  const p90 = vels[Math.min(vels.length - 1, Math.floor(0.9 * vels.length))];
  if (p90 >= lowTriggerP90) return notes;
  const scale = Math.min(maxGain, targetP90 / p90);
  return notes.map(n => ({ ...n, vel: Math.min(0.98, Math.max(0.04, (n?.vel ?? 0.7) * scale)) }));
}

export function compilePerformance(input) {
  if(!Array.isArray(input?.notes)||!Array.isArray(input.pedals??[]))throw Error('รูปแบบข้อมูลเพลงไม่ถูกต้อง');
  const ids=new Set();
  const notes=input.notes.map((source,index)=>{
    const t=finite(source.t,'เวลา'),dur=finite(source.dur,'ความยาวโน้ต'),vel=finite(source.vel,'ความแรง');
    if(t<0||dur<=0||vel<=0||vel>1||!Number.isInteger(source.pitch)||source.pitch<21||source.pitch>108)throw Error(`ข้อมูลโน้ต ${index+1} ไม่ถูกต้อง`);
    const id=String(source.id??`note-${index}`);if(ids.has(id))throw Error('note ID ซ้ำ');ids.add(id);
    return {...source,id,t,dur,vel,channel:channelOf(source.channel),off:t+dur};
  }).sort((a,b)=>a.t-b.t||a.pitch-b.pitch);
  const raw=(input.pedals??[]).map(event=>{
    const t=finite(event.t,'เวลา pedal'),value=event.value??(event.down?127:0);
    if(t<0||!Number.isInteger(value)||value<0||value>127)throw Error('ข้อมูล pedal ไม่ถูกต้อง');
    return {t,channel:channelOf(event.channel),value,down:value>=64};
  }).sort((a,b)=>a.t-b.t);
  const end=raw.reduce((time,event)=>Math.max(time,event.t),notes.reduce((time,note)=>Math.max(time,note.off),0));
  const states=new Map(),spans=Array.from({length:16},()=>[]),pedals=[];
  for(const event of raw){
    if(event.down===states.has(event.channel))continue;
    pedals.push(event);
    if(event.down)states.set(event.channel,event.t);
    else{spans[event.channel].push([states.get(event.channel),event.t]);states.delete(event.channel);}
  }
  for(const [channel,start] of states){spans[channel].push([start,end]);pedals.push({t:end,channel,value:0,down:false});}
  pedals.sort((a,b)=>a.t-b.t);
  for(const note of notes){const span=spans[note.channel].find(([down,up])=>down<=note.off&&note.off<up);note.soundEnd=span?span[1]:note.off;}
  const endTime=notes.reduce((time,note)=>Math.max(time,note.soundEnd),end);
  return {notes,pedals,endTime,duration:endTime+RELEASE_SECONDS+.03};
}

export class SampleBank {
  constructor(manifest,baseUrl){
    if(!Array.isArray(manifest.samples)||!manifest.samples.length)throw Error('ไม่พบชุดเสียงเปียโน');
    this.manifest=manifest;this.baseUrl=baseUrl;this.buffers=new Map();this.loading=new Map();
    this.roots=[...new Set(manifest.samples.map(sample=>sample.root))].sort((a,b)=>a-b);
  }
  static async open(url=new URL('bank.json',import.meta.url)){
    const response=await fetch(url);if(!response.ok)throw Error('ยังไม่ได้เตรียมเสียง Salamander ในเครื่อง');
    return new SampleBank(await response.json(),new URL('.',response.url));
  }
  sampleFor(note){
    const root=this.roots.reduce((best,pitch)=>Math.abs(pitch-note.pitch)<Math.abs(best-note.pitch)?pitch:best,this.roots[0]);
    return this.manifest.samples.filter(sample=>sample.root===root).reduce((best,sample)=>Math.abs(sample.velocity-note.vel)<Math.abs(best.velocity-note.vel)?sample:best);
  }
  async load(sample){
    if(this.buffers.has(sample.file))return this.buffers.get(sample.file);
    if(!this.loading.has(sample.file)){
      const job=(async()=>{
        this.decoder??=new OfflineAudioContext(2,1,44100);
        const path=sample.file.split('/').map(encodeURIComponent).join('/');
        const response=await fetch(new URL(path,this.baseUrl));if(!response.ok)throw Error('โหลดเสียงไม่ได้: '+sample.filename);
        const buffer=await this.decoder.decodeAudioData(await response.arrayBuffer());
        this.buffers.set(sample.file,buffer);return buffer;
      })();
      this.loading.set(sample.file,job);job.finally(()=>this.loading.delete(sample.file)).catch(()=>{});
    }
    return this.loading.get(sample.file);
  }
  async prepare(performance){
    const specs=new Map(performance.notes.map(note=>{const sample=this.sampleFor(note);return[sample.file,sample];}));
    if(performance.pedals.length)for(const sample of this.manifest.noises??[])specs.set(sample.file,sample);
    // Keep network/decode concurrency bounded; decoded buffers are shared by all voices.
    const queue=[...specs.values()];
    await Promise.all(Array.from({length:Math.min(4,queue.length)},async()=>{while(queue.length)await this.load(queue.shift());}));
  }
}

export class PianoInstrument {
  constructor(context,bank,destination=context.destination,{maxVoices=96,releaseSeconds=RELEASE_SECONDS}={}){
    this.context=context;this.bank=bank;this.maxVoices=maxVoices;this.releaseSeconds=releaseSeconds;this.voices=new Map();this.pedals=new Set();this.serial=0;
    this.output=context.createGain();this.output.gain.value=.8;this.output.connect(destination);
  }
  voice(note,when,{age=0,releaseAfter=Infinity,managed=false}={}){
    const sample=this.bank.sampleFor(note),buffer=this.bank.buffers.get(sample.file);
    if(!buffer)throw Error('เสียงยังโหลดไม่ครบ');
    const ratio=2**((note.pitch-sample.root)/12),offset=age*ratio;
    if(offset>=buffer.duration||releaseAfter<=-this.releaseSeconds)return null;
    if(this.voices.size>=this.maxVoices){const old=[...this.voices.values()].sort((a,b)=>Number(a.held)-Number(b.held)||a.when-b.when)[0];this.remove(old,this.context.currentTime);}
    const source=this.context.createBufferSource(),gain=this.context.createGain();source.buffer=buffer;source.playbackRate.value=ratio;
    const level=.28*Math.pow(note.vel,.65),current=releaseAfter<0?level*Math.exp(Math.log(.0001)*Math.min(1,-releaseAfter/this.releaseSeconds)):level;
    const attack=Math.max(.0001,Math.min(.004,releaseAfter>0?releaseAfter*.4:.004));
    gain.gain.setValueAtTime(0,when);gain.gain.linearRampToValueAtTime(current,when+attack);
    source.connect(gain).connect(this.output);
    const key=++this.serial,voice={key,id:note.id,channel:note.channel??0,pitch:note.pitch,held:true,managed,when,level,source,gain,releaseAt:null};
    this.voices.set(key,voice);
    source.onended=()=>{this.voices.delete(key);source.disconnect();gain.disconnect();};
    source.start(when,offset);
    if(Number.isFinite(releaseAfter)){
      const releaseAt=when+Math.max(attack,releaseAfter),end=when+Math.max(attack+.001,releaseAfter+this.releaseSeconds);
      gain.gain.setValueAtTime(releaseAfter<0?current:level,releaseAt);gain.gain.exponentialRampToValueAtTime(.00001,end);source.stop(end+.002);voice.releaseAt=releaseAt;
    }
    return voice;
  }
  scheduleNote(note,when,speed=1,elapsedSong=0){return this.voice(note,when,{age:elapsedSong/speed,releaseAfter:(note.soundEnd-note.t-elapsedSong)/speed,managed:true});}
  noteOn(id,pitch,vel,channel=0,when=this.context.currentTime){
    if(!Number.isInteger(pitch)||pitch<21||pitch>108||!Number.isFinite(vel)||vel<=0||vel>1)throw Error('ข้อมูล note-on ไม่ถูกต้อง');
    channel=channelOf(channel);
    for(const voice of this.voices.values())if(!voice.managed&&voice.id===id&&voice.channel===channel)this.noteOff(id,channel,when);
    return this.voice({id,pitch,vel,channel},when);
  }
  release(voice,when){
    if(voice.releaseAt!==null)return;voice.releaseAt=when;
    if(typeof voice.gain.gain.cancelAndHoldAtTime==='function')voice.gain.gain.cancelAndHoldAtTime(when);
    else{voice.gain.gain.cancelScheduledValues(when);voice.gain.gain.setValueAtTime(voice.level*Math.min(1,Math.max(0,(when-voice.when)/.004)),when);}
    voice.gain.gain.exponentialRampToValueAtTime(.00001,when+this.releaseSeconds);voice.source.stop(when+this.releaseSeconds+.002);
  }
  noteOff(id,channel=0,when=this.context.currentTime){
    channel=channelOf(channel);
    for(const voice of this.voices.values())if(!voice.managed&&voice.id===id&&voice.channel===channel&&voice.held){voice.held=false;if(!this.pedals.has(channel))this.release(voice,when);}
  }
  pedal(channel,value,when=this.context.currentTime){
    channel=channelOf(channel);if(!Number.isInteger(value)||value<0||value>127)throw Error('ค่า pedal ไม่ถูกต้อง');
    const down=value>=64;if(down===this.pedals.has(channel))return;
    if(down)this.pedals.add(channel);else{this.pedals.delete(channel);for(const voice of this.voices.values())if(!voice.managed&&voice.channel===channel&&!voice.held)this.release(voice,when);}
    this.noise(down,when);
  }
  noise(down,when){
    const sample=this.bank.manifest.noises?.find(item=>item.kind===(down?'pedal-down':'pedal-up'));
    const buffer=sample&&this.bank.buffers.get(sample.file);if(!buffer)return;
    if(this.voices.size>=this.maxVoices){const old=[...this.voices.values()].sort((a,b)=>Number(a.held)-Number(b.held)||a.when-b.when)[0];this.remove(old,this.context.currentTime);}
    const source=this.context.createBufferSource(),gain=this.context.createGain();source.buffer=buffer;gain.gain.value=.055;
    source.connect(gain).connect(this.output);const key=++this.serial;
    const voice={key,id:'pedal-noise',channel:-1,held:false,managed:true,when,source,gain};this.voices.set(key,voice);
    source.onended=()=>{this.voices.delete(key);source.disconnect();gain.disconnect();};source.start(when);
  }
  remove(voice,when=this.context.currentTime){if(!voice)return;voice.gain.gain.cancelScheduledValues(when);voice.gain.gain.setValueAtTime(0,when);voice.source.stop(when+.001);this.voices.delete(voice.key);}
  stop(){for(const voice of [...this.voices.values()])this.remove(voice);this.pedals.clear();}
}

export class PianoTransport {
  constructor(context,bank,{destination=context.destination,releaseSeconds=RELEASE_SECONDS}={}){
    this.context=context;this.bank=bank;this.instrument=new PianoInstrument(context,bank,destination,{releaseSeconds});this.offset=0;this.speed=1;this.running=false;
  }
  async load(input){this.pause();const compiled=compilePerformance(input);await this.bank.prepare(compiled);this.performance=compiled;this.offset=0;return compiled;}
  get duration(){return this.performance?this.performance.endTime+(this.instrument.releaseSeconds+.03)*this.speed:0;}
  get time(){return this.running?Math.min(this.duration,this.offset+Math.max(0,this.context.currentTime-this.startedAt)*this.speed):this.offset;}
  play(){
    if(!this.performance?.notes.length)return;
    if(this.running)return;
    if(this.offset>=this.duration)this.offset=0;
    this.startedAt=this.context.currentTime+.04;this.running=true;this.noteIndex=0;this.pedalIndex=0;
    const speed=this.speed;
    while(this.noteIndex<this.performance.notes.length&&this.performance.notes[this.noteIndex].t<this.offset){
      const note=this.performance.notes[this.noteIndex++];if(note.soundEnd+this.instrument.releaseSeconds*speed>this.offset)this.instrument.scheduleNote(note,this.startedAt,speed,this.offset-note.t);
    }
    while(this.pedalIndex<this.performance.pedals.length&&this.performance.pedals[this.pedalIndex].t<this.offset)this.pedalIndex++;
    const schedule=()=>{
      if(!this.running)return;
      const until=this.offset+(this.context.currentTime-this.startedAt+.12)*speed;
      while(this.noteIndex<this.performance.notes.length&&this.performance.notes[this.noteIndex].t<=until){
        const note=this.performance.notes[this.noteIndex++],due=this.startedAt+(note.t-this.offset)/speed,late=Math.max(0,this.context.currentTime-due);
        this.instrument.scheduleNote(note,Math.max(due,this.context.currentTime),speed,late*speed);
      }
      while(this.pedalIndex<this.performance.pedals.length&&this.performance.pedals[this.pedalIndex].t<=until){const pedal=this.performance.pedals[this.pedalIndex++];this.instrument.noise(pedal.down,Math.max(this.context.currentTime,this.startedAt+(pedal.t-this.offset)/speed));}
      if(this.time>=this.duration)this.pause();
    };
    schedule();this.timer=setInterval(schedule,25);
  }
  pause(){if(this.running)this.offset=this.time;this.running=false;clearInterval(this.timer);this.instrument.stop();}
  // a negative time is a lead-in before the first note (the hands' rest pose): the clock counts up through it in silence
  seek(time){const was=this.running;this.pause();this.offset=Math.max(-30,Math.min(this.duration,finite(time,'เวลา')));if(was&&this.offset<this.duration)this.play();}
  setSpeed(speed){if(!Number.isFinite(speed)||speed<.25||speed>2)throw Error('ความเร็วต้องอยู่ระหว่าง 0.25–2');const was=this.running;this.pause();this.speed=speed;this.offset=Math.min(this.offset,this.duration);if(was&&this.offset<this.duration)this.play();}
}

export async function renderPerformance(bank,input,{speed=1,sampleRate=44100,volume=.8}={}){
  if(!Number.isFinite(speed)||speed<.25||speed>2||!Number.isFinite(volume)||volume<0||volume>1)throw Error('ค่าการส่งออกเสียงไม่ถูกต้อง');
  const performance=compilePerformance(input);await bank.prepare(performance);
  const length=Math.ceil((performance.endTime/speed+RELEASE_SECONDS+.03)*sampleRate);
  if(!Number.isSafeInteger(length)||length<=0||length*4>0xffffffff-36)throw Error('เพลงยาวเกินขนาด WAV ที่รองรับ กรุณาแบ่งช่วง');
  const context=new OfflineAudioContext(2,length,sampleRate);
  const instrument=new PianoInstrument(context,bank,context.destination,{maxVoices:Infinity});instrument.output.gain.value=volume;
  for(const note of performance.notes)instrument.scheduleNote(note,note.t/speed,speed);
  for(const event of performance.pedals)instrument.noise(event.down,event.t/speed);
  return context.startRendering();
}

export function wavBlob(buffer,comment=''){
  const channels=buffer.numberOfChannels,length=buffer.length,dataSize=length*channels*2;
  const credit=comment?new TextEncoder().encode(comment+'\0'):null,infoSize=credit?20+credit.length+credit.length%2:0;
  if(dataSize+infoSize>0xffffffff-36)throw Error('WAV มีขนาดใหญ่เกินรูปแบบ RIFF');
  const bytes=new ArrayBuffer(44+infoSize+dataSize),view=new DataView(bytes);
  const text=(offset,string)=>{for(let i=0;i<string.length;i++)view.setUint8(offset+i,string.charCodeAt(i));};
  text(0,'RIFF');view.setUint32(4,36+infoSize+dataSize,true);text(8,'WAVE');text(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,channels,true);
  view.setUint32(24,buffer.sampleRate,true);view.setUint32(28,buffer.sampleRate*channels*2,true);view.setUint16(32,channels*2,true);view.setUint16(34,16,true);
  if(credit){text(36,'LIST');view.setUint32(40,infoSize-8,true);text(44,'INFO');text(48,'ICMT');view.setUint32(52,credit.length,true);new Uint8Array(bytes,56,credit.length).set(credit);}
  const dataStart=36+infoSize;text(dataStart,'data');view.setUint32(dataStart+4,dataSize,true);
  const arrays=Array.from({length:channels},(_,i)=>buffer.getChannelData(i));
  for(let frame=0;frame<length;frame++)for(let channel=0;channel<channels;channel++){const v=Math.max(-1,Math.min(1,arrays[channel][frame]));view.setInt16(dataStart+8+(frame*channels+channel)*2,v<0?v*32768:v*32767,true);}
  return new Blob([bytes],{type:'audio/wav'});
}
