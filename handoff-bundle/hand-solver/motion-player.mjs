// Stateless baked motion sampling shared by fixture review and workshop playback.
// The harmonic mean matches velocity at frame boundaries and stops at a change of direction.
function wristSlope(before, after) {
  return before * after > 0 ? 2 * before * after / (before + after) : 0;
}

function sampleWrist(frames, i, j, a) {
  const start = frames[i], end = frames[j];
  if (a === 0 || i === j) return start.slice();
  const prev = frames[i - 1], next = frames[j + 1];
  return start.map((value, axis) => {
    const delta = end[axis] - value;
    const enter = prev ? wristSlope(value - prev[axis], delta) : delta;
    const leave = next ? wristSlope(delta, next[axis] - end[axis]) : delta;
    return value + a * delta + a * (1 - a) * ((1 - a) * (enter - delta) + a * (delta - leave));
  });
}

const prepCache = new WeakMap();
const guardedCache = new WeakMap();
const fingerNames = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'];

// Experimental playback only. Limit the whole approach rather than clipping
// individual frames, which would add a kink as the finger speeds up.
function guardedLead(h, fingers, f, first, last, step, lead) {
  let peakChain = 0, peakJoint = 0;
  for (let i = first; i < last; i++) {
    const a = h.localRotations[i], b = h.localRotations[i+1];
    let chain = 0;
    for (let j = 0; j < fingers.length; j++) {
      if (fingers[j] !== f) continue;
      const k = 4*j;
      const dot = a[k]*b[k] + a[k+1]*b[k+1] + a[k+2]*b[k+2] + a[k+3]*b[k+3];
      const norm = Math.hypot(a[k],a[k+1],a[k+2],a[k+3])*Math.hypot(b[k],b[k+1],b[k+2],b[k+3]);
      // Peak angular speed of shortest-arc normalized linear interpolation, rad/frame.
      const cos = Math.min(1, Math.abs(dot)/norm);
      const speed = 4*Math.sqrt((1-cos)/(1+cos));
      peakJoint = Math.max(peakJoint, speed);
      chain += speed;
    }
    peakChain = Math.max(peakChain, chain);
  }
  if (!peakChain) return lead;
  // A sin² pulse adds at most lead*PI/duration to the playback rate.
  // Keep the extra bend under 3° across the digit and avoid accelerating
  // an already fast joint beyond the project's 8° per 1/120 second.
  const headroom = (8*Math.PI/180)*120*step/peakJoint - 1;
  return Math.min(lead, (3*Math.PI/180)/peakChain, Math.max(0,headroom)*(last-first)/Math.PI);
}

function fingerPreparation(m, h, side, guarded) {
  // A/B takes may share the same hand arrays but have different contacts.
  const cache = guarded ? guardedCache : prepCache;
  let cached = cache.get(m);
  if (!cached) cache.set(m, cached = {});
  if (cached[side]?.hand === h && cached[side].contacts === m.contacts) return cached[side];
  const fingers = (h.bones ?? []).map(name => fingerNames.indexOf(name.split('_')[2]));
  const offsets = Array.from({length:5}, () => new Float32Array(m.frameCount));
  const released = Array(5).fill(-Infinity);
  const contacts = (m.contacts ?? []).filter(c => c.hand === side && c.phases?.press && c.phases?.release)
    .sort((a,b) => a.phases.press[0] - b.phases.press[0]);
  for (const {finger, phases} of contacts) {
    const f = finger - 1;
    if (!Number.isInteger(f) || f < 0 || f >= 5) continue;
    const press = phases.press[0];
    const start = Math.max(released[f], press - .32, m.t0);
    released[f] = Math.max(released[f], phases.release[1]);
    // Preserve the final two approach frames and every frame of contact.
    const first = Math.ceil((start - m.t0) / m.step);
    const last = Math.min(m.frameCount-1, Math.floor((press-m.t0)/m.step)-2);
    if (last-first < 4) continue;
    const travel = Math.abs(h.forearmTranslationM[last][0] - h.forearmTranslationM[first][0]);
    const desired = Math.min(.045/m.step, (last-first)*.2) * Math.min(1, travel/.10);
    const lead = guarded && desired ? guardedLead(h, fingers, f, first, last, m.step, desired) : desired;
    for (let frame = first+1; frame < last; frame++) {
      const phase = (frame-first)/(last-first);
      offsets[f][frame] = lead * Math.sin(Math.PI*phase)**2;
    }
  }
  const prep = {hand: h, contacts: m.contacts, fingers, offsets};
  cached[side] = prep;
  return prep;
}

// Scale only the viewer's anticipation. Zero reproduces baked timing, while
// normal playback and old takes retain their existing preparation curve.
export function sampleMotion(m, t, fingerLead = 1) {
  const scale = Number.isFinite(fingerLead) ? Math.min(1, Math.max(0, fingerLead)) : 1;
  const u = (t - m.t0) / m.step, n = m.frameCount;
  const i = Math.min(Math.max(Math.floor(u), 0), n - 1), j = Math.min(i + 1, n - 1), a = Math.min(Math.max(u - i, 0), 1);
  const out = {};
  for (const s of m.hands ? ['L', 'R'] : []) {
    const h = m.hands[s], prep = scale ? fingerPreparation(m, h, s, fingerLead === 'guarded') : null;
    const q = new Float64Array(h.localRotations[i].length);
    for (let b = 0; b < q.length; b += 4) {
      const offsets = prep?.offsets[prep.fingers[b/4]];
      const lead = offsets ? scale * ((1-a)*offsets[i] + a*offsets[j]) : 0;
      const frame = Math.min(n-1, i+a+lead);
      const k = lead ? Math.floor(frame) : i, mix = lead ? frame-k : a;
      const qa = h.localRotations[k], qb = h.localRotations[Math.min(n-1,k+1)];
      const sgn = qa[b]*qb[b] + qa[b+1]*qb[b+1] + qa[b+2]*qb[b+2] + qa[b+3]*qb[b+3] < 0 ? -1 : 1;
      let len = 0;
      for (let c = 0; c < 4; c++) { q[b+c] = (1-mix)*qa[b+c] + mix*sgn*qb[b+c]; len += q[b+c]*q[b+c]; }
      len = Math.sqrt(len); for (let c = 0; c < 4; c++) q[b+c] /= len;
    }
    out[s] = {t: sampleWrist(h.forearmTranslationM, i, j, a), q};
  }
  const ka = m.keys.anglesRad[i], kb = m.keys.anglesRad[j];
  out.keys = Object.fromEntries(m.keys.ids.map((id, c) => [id, (1-a)*ka[c] + a*kb[c]]));
  return out;
}

export const IDLE_RESUME_FADE_S = 0.22;
export const IDLE_RESUME_BUSY_FADE_S = 0.12;

// Decay paused-idle breathing smoothly on continuous forward playback;
// snap to zero immediately on scrubs, backward seeks, jumps, or offline export.
export function decayIdleResumeBlend(blend, dt, prevTime, nextTime, opts = {}) {
  const {
    exporting = false,
    fadeS = IDLE_RESUME_FADE_S,
    busyFadeS = IDLE_RESUME_BUSY_FADE_S,
    freeL = true,
    freeR = true,
  } = opts;
  if (exporting || !(dt > 0) || !Number.isFinite(prevTime) || !Number.isFinite(nextTime)) {
    return { L: 0, R: 0, active: false };
  }
  const jump = nextTime - prevTime;
  if (jump < -1e-4 || jump > Math.max(0.25, dt * 4.5)) {
    return { L: 0, R: 0, active: false };
  }
  const rawL = Math.max(0, (blend?.L || 0) - dt / (freeL ? fadeS : busyFadeS));
  const rawR = Math.max(0, (blend?.R || 0) - dt / (freeR ? fadeS : busyFadeS));
  const L = rawL > 1e-4 ? rawL : 0;
  const R = rawR > 1e-4 ? rawR : 0;
  return { L, R, active: L > 0 || R > 0 };
}
