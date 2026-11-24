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
const fingerNames = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'];

function fingerPreparation(m, h, side) {
  if (prepCache.has(h)) return prepCache.get(h);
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
    const lead = Math.min(.045/m.step, (last-first)*.2) * Math.min(1, travel/.10);
    for (let frame = first+1; frame < last; frame++) {
      const phase = (frame-first)/(last-first);
      offsets[f][frame] = lead * Math.sin(Math.PI*phase)**2;
    }
  }
  const prep = {fingers, offsets};
  prepCache.set(h, prep);
  return prep;
}

export function sampleMotion(m, t) {
  const u = (t - m.t0) / m.step, n = m.frameCount;
  const i = Math.min(Math.max(Math.floor(u), 0), n - 1), j = Math.min(i + 1, n - 1), a = Math.min(Math.max(u - i, 0), 1);
  const out = {};
  for (const s of m.hands ? ['L', 'R'] : []) {
    const h = m.hands[s], prep = fingerPreparation(m, h, s);
    const q = new Float64Array(h.localRotations[i].length);
    for (let b = 0; b < q.length; b += 4) {
      const offsets = prep.offsets[prep.fingers[b/4]];
      const lead = offsets ? (1-a)*offsets[i] + a*offsets[j] : 0;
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
