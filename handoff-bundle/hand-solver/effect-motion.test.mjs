import { strict as assert } from 'node:assert';
import { trailWindow, noteEnvelope } from './effect-motion.mjs';

const held = trailWindow(2, 0, 2, .6, 3);
const released = trailWindow(2.5, 0, 2, .6, 3);
assert.equal(held.start, 0);
assert.ok(released.start > held.start && released.end > held.end);
assert.ok(released.start < released.end);
const gone = trailWindow(5, 0, 2, .6, 3);
assert.ok(gone.start >= gone.end);
assert.equal(noteEnvelope(-1, 0, 2), 0);
assert.ok(Math.abs(noteEnvelope(2, 0, 2) - noteEnvelope(2.00001, 0, 2)) < .001);
assert.ok(noteEnvelope(3, 0, 2) < noteEnvelope(2.1, 0, 2));
assert.deepEqual(trailWindow(2.5, 0, 2, .6, 3), released, 'seek order must not change geometry');
console.log('Effect motion: release continuity, travel, expiry, deterministic seek passed');
