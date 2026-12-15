import { test } from 'node:test';
import assert from 'node:assert/strict';
import { syncQueueClock, queueTimes } from '../handoff-bundle/hand-solver/keytyr-queue-clock.mjs';

const job = { id: 'conan', startedAt: 1234, stepIndex: 2, elapsedSec: 246, etaSec: 511 };

test('card and queue advance together, including after a background pause', () => {
  const clock = syncQueueClock(null, job, 7);
  assert.deepEqual(queueTimes(clock, 8, 0), { elapsed: 247, remaining: 510, total: 510 });
  assert.deepEqual(queueTimes(clock, 21, 60), { elapsed: 260, remaining: 497, total: 557 });
});

test('poll jitter does not reset a tick but a new estimate can correct it', () => {
  let clock = syncQueueClock(null, job, 7);
  clock = syncQueueClock(clock, { ...job, elapsedSec: 247 }, 8.5);
  assert.equal(queueTimes(clock, 9, 0).remaining, 509);
  clock = syncQueueClock(clock, { ...job, elapsedSec: 249, etaSec: 523, stepIndex: 3 }, 10);
  assert.equal(queueTimes(clock, 10, 0).remaining, 523);
});

test('no ETA after expiry, stale heartbeat or end of build', () => {
  const clock = syncQueueClock(null, job, 0);
  assert.deepEqual(queueTimes(clock, 517, 120), { elapsed: 763, remaining: 0, total: null });
  assert.equal(syncQueueClock(clock, { ...job, stale: true }, 1), null);
  assert.equal(syncQueueClock(clock, null, 1), null);
  const unknown = syncQueueClock(clock, { ...job, etaSec: null }, 1);
  assert.equal(queueTimes(unknown, 2, 0).total, null);
});

test('next song starts its own clock', () => {
  const clock = syncQueueClock(null, job, 5);
  const next = syncQueueClock(clock, { ...job, id: 'next', elapsedSec: 0, etaSec: 35 }, 27);
  assert.deepEqual(queueTimes(next, 28, 0), { elapsed: 1, remaining: 34, total: 34 });
});
