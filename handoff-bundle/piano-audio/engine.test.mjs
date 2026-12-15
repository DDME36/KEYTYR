import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {compilePerformance,normalizeNoteVelocities,SampleBank,PianoInstrument,PianoTransport,wavBlob} from './engine.mjs';
const require=createRequire(import.meta.url),Midi=require('../piano-hands/midi.js');

const performance=compilePerformance({notes:[
  {id:'released-under-pedal',t:0,dur:.2,pitch:60,vel:.5,channel:0},
  {id:'other-channel',t:0,dur:.2,pitch:60,vel:.5,channel:1},
  {id:'still-held-at-pedal-up',t:.3,dur:.8,pitch:60,vel:.8,channel:0},
],pedals:[{t:.1,channel:0,value:64},{t:.15,channel:0,value:127},{t:.8,channel:0,value:63}]});
assert.equal(performance.notes[0].off,.2);assert.equal(performance.notes[0].soundEnd,.8);
assert.equal(performance.notes[1].soundEnd,.2);assert.equal(performance.notes[2].soundEnd,1.1);
assert.equal(performance.pedals.length,2,'Repeated on values should not create duplicate pedal transitions');
assert.throws(()=>compilePerformance({notes:[{t:0,dur:1,pitch:60,vel:NaN}],pedals:[]}));
assert.throws(()=>compilePerformance({notes:[{id:'same',t:0,dur:1,pitch:60,vel:.5},{id:'same',t:1,dur:1,pitch:61,vel:.5}]}));

// MIDI channel survives the performance API; the legacy notes-only API stays compatible.
const track=[0,0x91,60,90,0x60,0x81,60,0,0,0xff,0x2f,0];
const bytes=Uint8Array.from([77,84,104,100,0,0,0,6,0,0,0,1,0,96,77,84,114,107,0,0,0,track.length,...track]);
assert.equal(Midi.parseMidiPerformance(bytes).notes[0].channel,1);
assert.equal('channel' in Midi.parseMidi(bytes)[0],false);

const manifest=JSON.parse(await readFile(new URL('bank.json',import.meta.url),'utf8'));
const bank=new SampleBank(manifest,new URL('.',import.meta.url));
assert.equal(manifest.samples.length,90);
assert.equal(bank.sampleFor({pitch:60,vel:.1}).layer,4);
assert.equal(bank.sampleFor({pitch:60,vel:.54}).layer,9);
assert.equal(bank.sampleFor({pitch:60,vel:1}).layer,14);
assert.equal(bank.sampleFor({pitch:21,vel:.5}).root,21);
assert.equal(bank.sampleFor({pitch:108,vel:.5}).root,108);

const param=()=>({value:1,setValueAtTime(){},linearRampToValueAtTime(){},exponentialRampToValueAtTime(){},cancelScheduledValues(){},cancelAndHoldAtTime(){}});
const context={currentTime:0,destination:{},createGain:()=>({gain:param(),connect(){return this;},disconnect(){}}),createBufferSource:()=>({playbackRate:{value:1},connect(node){return node;},disconnect(){},start(){},stop(){}})};
const fakeBank={sampleFor:()=>({root:60,file:'note'}),buffers:new Map([['note',{duration:10}]]),manifest:{noises:[]}};
const instrument=new PianoInstrument(context,fakeBank);
const first=instrument.noteOn('first',60,.5,0,0);instrument.pedal(0,127,.1);instrument.noteOff('first',0,.2);
assert.equal(first.held,false);assert.equal(first.releaseAt,null,'Sustain should keep released note sounding');
const second=instrument.noteOn('second',60,.8,0,.3);instrument.pedal(0,0,.4);
assert.equal(first.releaseAt,.4);assert.equal(second.releaseAt,null,'Pedal up must not stop a physically held repeat');
instrument.noteOff('second',0,.5);assert.equal(second.releaseAt,.5);
const other=instrument.noteOn('other-channel',64,.5,1,.6);instrument.pedal(0,127,.6);instrument.noteOff('other-channel',1,.7);assert.equal(other.releaseAt,.7);
instrument.stop();assert.equal(instrument.voices.size,0);
const transport=new PianoTransport(context,fakeBank);transport.performance=performance;transport.running=true;transport.startedAt=0;transport.offset=.5;
transport.seek(100);assert.equal(transport.running,false);assert.equal(transport.time,transport.duration);
transport.setSpeed(.5);assert.equal(transport.time,transport.duration,'speed change should clamp an ended transport');
transport.seek(-2.5);assert.equal(transport.time,-2.5,'a lead-in before the first note keeps its negative time');

const wave=await wavBlob({numberOfChannels:2,length:3,sampleRate:44100,getChannelData:i=>Float32Array.from(i?[0,-2,.5]:[2,0,-.5])}).arrayBuffer();
const header=new DataView(wave);assert.equal(wave.byteLength,56);assert.equal(header.getUint32(24,true),44100);assert.equal(header.getInt16(44,true),32767);assert.equal(header.getInt16(50,true),-32768);
const attributed=await wavBlob({numberOfChannels:1,length:2,sampleRate:44100,getChannelData:()=>Float32Array.of(.25,-.25)},'Alexander Holm / CC BY 3.0').arrayBuffer();
assert(new TextDecoder().decode(attributed).includes('Alexander Holm / CC BY 3.0'));assert.equal(new DataView(attributed).getUint32(4,true),attributed.byteLength-8);

const quietSong = Array.from({ length: 20 }, (_, i) => ({ pitch: 60 + (i % 5), vel: 0.244 }));
const liftedSong = normalizeNoteVelocities(quietSong);
assert(Math.abs(liftedSong[0].vel - 0.72) < 0.02, `expected quiet flat song (~0.244) to lift near 0.72, got ${liftedSong[0].vel}`);
assert.equal(bank.sampleFor(quietSong[0]).layer, 4);
assert.equal(bank.sampleFor(liftedSong[0]).layer, 14); // 0.72 > midpoint 0.6925 between layer 9 (0.535) and layer 14 (0.850)
const normalSong = [{ pitch: 60, vel: 0.31 }, { pitch: 62, vel: 0.52 }, { pitch: 64, vel: 0.78 }];
const unchangedSong = normalizeNoteVelocities(normalSong);
assert.deepEqual(unchangedSong.map(n => n.vel), normalSong.map(n => n.vel));

console.log('PASS: sustain channels, held repeats, CC64 threshold, velocity layers, auto-level, MIDI compatibility and WAV encoding');
