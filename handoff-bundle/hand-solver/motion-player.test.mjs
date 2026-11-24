import assert from 'node:assert/strict';
import {sampleMotion} from './motion-player.mjs';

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
