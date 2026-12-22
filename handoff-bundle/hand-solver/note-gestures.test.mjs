import assert from 'node:assert/strict';
import {drawGestures} from './note-gestures.mjs';
import {presetOptions} from './effect-presets.mjs';

function note(age, x, handIndex = 0, holdEnd = 1) {
  return {age, x, handIndex, on: 1-age, holdEnd, velocity:.8};
}
function sample(options, notes) {
  const lines = [];
  const strokes = {
    glow(steps, color, draw) {
      const x=[], z=[], alpha=[], width=[], y=[];
      for (let i=0; i<=steps; i++) {
        draw(i/steps,i,x,z,alpha,width,y);
        assert.ok([x[i],z[i],alpha[i],width[i],y[i]].every(Number.isFinite));
        assert.ok(width[i]>=0 && alpha[i]>=0);
      }
      lines.push({x,z,alpha,width,y});
    }
  };
  drawGestures(strokes,0,1,notes,notes.filter(n=>n.age<1),options,()=>1,()=>1);
  return lines;
}
const melody=[note(.55,-.1),note(.2,.08)];
for (const [preset, layer] of [['butterfly','wings'],['eclipse','orbit'],['ink','brush']]) {
  const options=presetOptions(preset);
  assert.ok(options[layer]);
  const batch=sample(options,melody);
  assert.ok(batch.some(line=>Math.max(...line.alpha)>0));
  assert.deepEqual(batch,sample(options,melody));
  assert.ok(sample({...options,upright:true},melody).every(line=>line.y.every(y=>y===0)));
}
const brush={brush:true};
assert.equal(sample(brush,melody).length,1);
assert.equal(sample(brush,[melody[0],note(.2,.08,1)]).length,0);
assert.equal(sample(brush,[note(.9,-.1),note(.1,.1)]).length,0);
assert.equal(sample(brush,[note(.21,.1),note(.2,.05)]).length,0);
const orbit={orbit:true};
const peak=end=>Math.max(...sample(orbit,[note(.7,0,0,end)])[0].alpha);
assert.ok(peak(1)>peak(.75));
assert.equal(sample(orbit,[note(.7,0,0,.5)]).length,0);
const dense=Array.from({length:100},(_,i)=>note(.35,.01*i));
assert.equal(sample({wings:true},dense).length,50);
assert.equal(sample(orbit,dense).length,28);
console.log('Gesture paths, presets, hand separation, release and density limits passed.');
