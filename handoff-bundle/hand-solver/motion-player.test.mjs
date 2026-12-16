import assert from 'node:assert/strict';
import {sampleMotion, decayIdleResumeBlend} from './motion-player.mjs';

const hand={forearmTranslationM:[[0,0,0],[2,4,6]],localRotations:[[0,0,0,1],[0,0,-1,0]]};
const motion={t0:1,step:2,frameCount:2,hands:{L:hand,R:structuredClone(hand)},keys:{ids:['Key60'],anglesRad:[[0],[.1]]}};
const mid=sampleMotion(motion,2);
assert.deepEqual(mid.L.t,[1,2,3]);
assert(Math.abs(Math.hypot(...mid.R.q)-1)<1e-12);
assert.equal(mid.keys.Key60,.05);
assert.deepEqual(sampleMotion(motion,-10).L.t,[0,0,0]);
assert.deepEqual(sampleMotion(motion,99).L.t,[2,4,6]);
hand.localRotations[1]=[0,0,0,-1];
assert.deepEqual([...sampleMotion(motion,2).L.q],[0,0,0,1],'opposite quaternion signs must not produce zero rotation');
assert.deepEqual(sampleMotion(motion,2),sampleMotion(motion,2),'sampling must be stateless');
console.log('PASS: shared motion sampler clamps time, interpolates keys/translation, normalizes hemisphere-continuous quaternions');

const xs = [0, 1, 4, 4, 2];
const wrist = {forearmTranslationM:xs.map(x => [x,0,0]), localRotations:xs.map(() => [0,0,0,1])};
const travel = {t0:0, step:1, frameCount:xs.length, hands:{L:wrist,R:wrist}, keys:{ids:[],anglesRad:xs.map(() => [])}};
const pos = t => sampleMotion(travel,t).L.t[0];
const eps = 1e-5;
for (let i = 0; i < xs.length; i++) {
  assert.equal(pos(i), xs[i]);
  if (i > 0 && i < xs.length-1)
    assert(Math.abs((pos(i+eps)-pos(i))/eps - (pos(i)-pos(i-eps))/eps) < .001);
  if (i+1 === xs.length) break;
  for (let k = 1; k < 20; k++) {
    const x = pos(i+k/20);
    assert(x >= Math.min(xs[i],xs[i+1]) && x <= Math.max(xs[i],xs[i+1]));
  }
}

// Reuse one skeleton and one contact list across diagnostic variants.
const frames = Array.from({length: 72}, (_, i) => i);
const moving = {
  bones: ['Piano_R_Index_MCP', 'Piano_R_Middle_PIP'],
  forearmTranslationM: frames.map(i => [i * .01, 0, 0]),
  localRotations: frames.map(i => [0, Math.sin(i / 150), 0, Math.cos(i / 150), 0, 0, 0, 1]),
};
const strike = (press, release) => ({
  hand: 'R', finger: 2,
  phases: {press: [press, press + .04], release: [release - .04, release]},
});
const take = {
  t0: 0, step: 1 / 60, frameCount: frames.length, hands: {L: moving, R: moving},
  keys: {ids:['Key60'], anglesRad:frames.map(i => [i * .001])},
  contacts: [strike(.44, .60), strike(.90, 1)],
};
const at = (time, lead) => sampleMotion(take, time, lead);
const time = .275;
const baked = at(time, 0), half = at(time, .5), current = at(time);
assert.deepEqual(current, at(time, 1));
assert.deepEqual(current, at(time, NaN));
assert.deepEqual(baked, at(time, -1));
assert.deepEqual(half.L, baked.L);
assert.deepEqual(current.R.t, baked.R.t);
assert.deepEqual(current.keys, baked.keys);
assert.deepEqual(current.R.q.slice(4), baked.R.q.slice(4));
assert(baked.R.q[1] < half.R.q[1] && half.R.q[1] < current.R.q[1]);
assert.deepEqual(sampleMotion({...take, contacts:[]}, time), baked);
for (const c of take.contacts) {
  const {press, release} = c.phases;
  for (let t = press[0] - 2 * take.step; t <= release[1]; t += 1 / 240) {
    assert.deepEqual(at(t), at(t, 0), 'preparation changed a protected sample');
  }
}
assert.deepEqual(at(time), current, 'seeking and changing variants must not leak preparation');
assert.deepEqual(at(time,'guarded'), current, 'keep the ordinary slow approach');
for (const turn of [.09,.38]) {
  const rotations = frames.map(i => {
    const x = (i-16)*turn/2, sign = i%2 ? 1 : -1;
    return [0,sign*Math.sin(x),0,sign*Math.cos(x),0,0,0,1];
  });
  const fast = {...take,hands:{...take.hands,R:{...moving,localRotations:rotations}}};
  function difference(t) {
    const a=sampleMotion(fast,t,0).R.q, b=sampleMotion(fast,t,'guarded').R.q;
    return 360/Math.PI*Math.acos(Math.min(1,Math.abs(a[1]*b[1]+a[3]*b[3])));
  }
  for (let k=0;k<240;k++) assert(difference(k/240) <= 3.00001);
  if (turn > .3) assert(difference(time)<.00001, 'do not accelerate an already fast joint');
  else assert(difference(time)>1, 'a moderate rotation should still prepare');
}

// Smooth idle-to-playback resume fade vs instant snap on scrub/jump/export.
{
  let cur = {L: 1, R: 1};
  let t = 5.0;
  const dt = 1 / 60;
  const first = decayIdleResumeBlend(cur, dt, t, t + dt);
  assert(first.active && first.L > 0.85 && first.L < 1, 'continuous playback must not snap idle to zero on frame 1');
  assert.equal(first.L, first.R);
  let prevL = 1;
  for (let i = 0; i < 16; i++) {
    cur = decayIdleResumeBlend(cur, dt, t, t + dt);
    t += dt;
    assert(cur.L <= prevL);
    prevL = cur.L;
  }
  assert.deepEqual(cur, {L: 0, R: 0, active: false});
  const mixed = decayIdleResumeBlend({L: 1, R: 1}, 0.06, 2.0, 2.06, {freeL: true, freeR: false});
  assert(mixed.R < mixed.L && mixed.active, 'busy hand must fade idle out faster than free hand');
  assert.deepEqual(decayIdleResumeBlend({L: 1, R: 1}, 0, 5.0, 5.0), {L: 0, R: 0, active: false});
  assert.deepEqual(decayIdleResumeBlend({L: 1, R: 1}, dt, 5.0, 4.9), {L: 0, R: 0, active: false});
  assert.deepEqual(decayIdleResumeBlend({L: 1, R: 1}, dt, 5.0, 6.0), {L: 0, R: 0, active: false});
  assert.deepEqual(decayIdleResumeBlend({L: 1, R: 1}, dt, 5.0, 5.0 + dt, {exporting: true}), {L: 0, R: 0, active: false});
}
