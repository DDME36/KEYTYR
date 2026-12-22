// Cameras that frame the hands for video: the hands sit on the bottom edge of the picture (the forearms leave the frame, so
// no cut-off arm shows) and the falling notes fill the space above.
//   'auto'  follows the notes about to be played: it opens close on the first notes, widens as the music spreads out and
//           closes in again when the playing stays in a small range. Smoothed over ~1 s and looking ahead, so it moves
//           before the hands do. A pure function of song time: scrubbing and recording give the same picture every time.
//   'hands' the same framing over the whole keyboard, still.
const PITCH = 1.28;          // rad above the horizon: steep, like a camera over the music stand looking down at the keys
const FOV = 30;              // deg, vertical
const WRIST_Z = 0.1;         // m: the picture's bottom edge crosses the wrists (7-11 cm in front of the keys), so the whole hand shows and the forearm leaves the frame
const KEY_Y = 0.02;
const LOOK_AHEAD_S = 2.2;    // notes this soon count (about what is falling on screen)
const MIN_W = 0.56, MAX_W = 1.34, MARGIN = 0.13;   // m of keyboard across the picture (closer left no room for falling notes)
const STEP_S = 0.1, SMOOTH_S = 0.9, INTRO_S = 3.5;

const tanHalf = Math.tan((FOV * Math.PI / 180) / 2);
const SIN_P = Math.sin(PITCH), COS_P = Math.cos(PITCH);
const MIN_HEADROOM = 0.46;   // keep at least 46% of frame height above STRIKE_Z for falling notes
const UPRIGHT_PITCH = 0.48;
const UPRIGHT_FOV = 36;
const UPRIGHT_TAN_HALF = Math.tan((UPRIGHT_FOV * Math.PI / 180) / 2);
const STRIKE_Z = -0.15;

// Exact horizontal ray-plane offset dz = pz - target.z so (center, KEY_Y, pz) lands at vertical screen fraction yFrac (0 = top, 1 = bottom).
const flatDzPerDist = yFrac => {
  const t = (2 * yFrac - 1) * tanHalf;
  return t / (SIN_P + t * COS_P);
};

// keyboard width -> camera state with the wrists pinned at bottomMargin (0..0.35) above the bottom edge
function framing(center, width, aspect, upright = false, bottomMargin = 0) {
  const a = Math.max(0.3, aspect);
  const m = Math.max(0, Math.min(0.35, Number(bottomMargin) || 0));
  const yBottom = 1 - m;
  if (!upright) {
    const kBottom = flatDzPerDist(yBottom);
    const kStrike = flatDzPerDist(Math.min(MIN_HEADROOM, yBottom - 0.18));
    // Widen slightly for perspective foreshortening so the front edge of the keys (closer than target.z) stays inside the frame.
    const frontFactor = Math.max(0.82, 1 - Math.max(0, kBottom) * COS_P * 0.6);
    const dWidth = width / (2 * tanHalf * a * frontFactor);
    const dHead = (WRIST_Z - STRIKE_Z) / Math.max(0.05, kBottom - kStrike);
    const distance = Math.min(5.0, Math.max(dWidth, dHead));
    const halfDepth = distance * kBottom;
    return { target: [center, KEY_Y, WRIST_Z - halfDepth], distance, pitch: PITCH, yaw: 0, fov: FOV };
  }
  const dWidth = width / (2 * UPRIGHT_TAN_HALF * a);
  const distance = Math.min(5.0, Math.max(dWidth, 0.88));
  const sinP = Math.sin(UPRIGHT_PITCH), cosP = Math.cos(UPRIGHT_PITCH);
  const tBottom = (1 - 2 * m) * UPRIGHT_TAN_HALF;
  const dz = WRIST_Z - STRIKE_Z;
  const targetY = KEY_Y + (tBottom * distance - dz * (sinP + tBottom * cosP)) / (cosP - tBottom * sinP);
  return { target: [center, targetY, STRIKE_Z], distance, pitch: UPRIGHT_PITCH, yaw: 0, fov: UPRIGHT_FOV };
}

function gaussianSmooth(a, sigma) {
  const r = Math.ceil(3 * sigma), w = Array.from({ length: 2 * r + 1 }, (_, i) => Math.exp(-0.5 * ((i - r) / sigma) ** 2));
  return a.map((_, i) => {
    let s = 0, n = 0;
    for (let k = -r; k <= r; k++) { const j = Math.min(a.length - 1, Math.max(0, i + k)); s += w[k + r] * a[j]; n += w[k + r]; }
    return s / n;
  });
}
// Monotone Hermite interpolation keeps velocity continuous at sample boundaries
// without adding overshoot around a reversal or a resting hand.
function sampleTrack(a, u) {
  u = Math.max(0, Math.min(a.length - 1, u));
  const i = Math.floor(u), t = u - i;
  if (!t) return a[i];
  const d = a[i+1] - a[i];
  const tangent = v => v*d > 0 ? 2*v*d/(v+d) : 0;
  const m0 = tangent(a[i] - a[Math.max(0, i-1)]);
  const m1 = tangent(a[Math.min(a.length-1, i+2)] - a[i+1]);
  return a[i] + t*t*(3-2*t)*d + t*(1-t)*((1-t)*m0 - t*m1);
}
const runMin = (a, r) => a.map((_, i) => Math.min(...a.slice(Math.max(0, i - r), i + r + 1)));
const runMax = (a, r) => a.map((_, i) => Math.max(...a.slice(Math.max(0, i - r), i + r + 1)));

// Close-ups follow the recorded wrists, independent of the render rate or seek order.
// Widen ahead of a jump so smoothing the camera never leaves the fast hand behind.
export function buildWristCamera(motion) {
  const step = motion?.step, start = motion?.t0 ?? 0;
  const l = motion?.hands?.L?.dofs, r = motion?.hands?.R?.dofs;
  if (!(step > 0) || !l?.length || !r?.length) return null;
  const stride = Math.max(1, Math.round(.05 / step)), dt = step * stride;
  function track(frames) {
    const xs = [], zs = [];
    for (let i = 0; i < frames.length; i += stride) {
      const p = frames[i];
      if (!Number.isFinite(p?.[0]) || !Number.isFinite(p?.[2])) return null;
      xs.push(p[0]); zs.push(p[2]);
    }
    const smooth = values => gaussianSmooth(values, .21 / dt);
    const x = smooth(xs), z = smooth(zs);
    const reach = smooth(runMax(xs.map((v, i) => Math.abs(v - x[i])), Math.ceil(.24 / dt)));
    return { x, z, reach };
  }
  const left = track(l), right = track(r);
  if (!left || !right) return null;
  // Plan a slower zoom envelope separately from panning. Keep space for
  // short leaps instead of zooming back in between consecutive attacks.
  const zoom = values => gaussianSmooth(runMax(values, Math.ceil(.48 / dt)), .32 / dt);
  const bothWidth = zoom(Array.from({ length: Math.min(left.x.length, right.x.length) }, (_, i) =>
    Math.abs(right.x[i] - left.x[i]) + .32 + 2 * Math.max(left.reach[i], right.reach[i])));
  left.reach = zoom(left.reach);
  right.reach = zoom(right.reach);
  return (time, aspect, side) => {
    const sample = a => sampleTrack(a, (time - start) / dt);
    const scale = 2 * Math.tan(17 * Math.PI / 180) * Math.max(.3, aspect);
    if (side === 'both') {
      const a = sample(left.x), b = sample(right.x);
      const width = sample(bothWidth);
      return { target: [(a + b) / 2, .022, -.044], distance: Math.max(.45, width / scale),
        pitch: 1.24, yaw: 0, fov: 34 };
    }
    const hand = side === 'left' ? left : right;
    const width = .274 + 2 * sample(hand.reach);
    return { target: [sample(hand.x), .026, sample(hand.z) - .106],
      distance: Math.max(.33, width / scale), pitch: .82, yaw: side === 'left' ? 2.82 : -2.82, fov: 34 };
  };
}

// motion: the take; keyX(keyId) -> key centre x in metres
export function buildAutoCamera(motion, keyX) {
  const t0 = motion.t0 || 0, t1 = t0 + (motion.step || 1 / 60) * Math.max(1, (motion.frameCount || 1) - 1);
  const notes = (motion.contacts || []).map(c => ({ on: c.phases.hold[0], off: c.phases.hold[1], x: keyX(c.keyId) }))
    .filter(n => Number.isFinite(n.x)).sort((a, b) => a.on - b.on);
  const n = Math.max(2, Math.ceil((t1 - t0) / STEP_S) + 1);
  const wristX = (s, t) => {
    const d = motion.hands?.[s]?.dofs;
    if (!d) return null;
    return d[Math.min(d.length - 1, Math.max(0, Math.round((t - t0) / motion.step)))][0];
  };
  let lo = new Array(n), hi = new Array(n), last = [-MIN_W / 2, MIN_W / 2];
  for (let i = 0; i < n; i++) {
    const t = t0 + i * STEP_S;
    const xs = notes.filter(q => q.on <= t + LOOK_AHEAD_S && q.off >= t - 0.2).map(q => q.x);
    for (const s of ['L', 'R']) { const w = wristX(s, t); if (w !== null && xs.length) xs.push(w); }
    if (xs.length) last = [Math.min(...xs) - MARGIN, Math.max(...xs) + MARGIN];
    [lo[i], hi[i]] = last;
  }
  // hold the edges a little (a note never leaves the picture just before it lands), then smooth both ways
  const r = Math.round(0.5 / STEP_S);
  lo = gaussianSmooth(runMin(lo, r), SMOOTH_S / STEP_S);
  hi = gaussianSmooth(runMax(hi, r), SMOOTH_S / STEP_S);
  const first = notes.length ? notes[0].on : t0;
  return {
    sample(t, aspect, upright = false, bottomMargin = 0) {
      const u = Math.min(n - 1, Math.max(0, (t - t0) / STEP_S)), i = Math.floor(u), f = u - i, j = Math.min(n - 1, i + 1);
      const a = lo[i] + (lo[j] - lo[i]) * f, b = hi[i] + (hi[j] - hi[i]) * f;
      let width = Math.min(MAX_W, Math.max(MIN_W, b - a));
      // opening: start close on the first notes, then ease out to the music's own width
      const k = Math.min(1, Math.max(0, (t - first + 0.5) / INTRO_S));
      width = MIN_W * 0.85 + (width - MIN_W * 0.85) * (k * k * (3 - 2 * k));
      return framing((a + b) / 2, width, aspect, upright, bottomMargin);
    },
  };
}

export const handsCamera = (aspect, upright = false, bottomMargin = 0) => framing(0, MAX_W, aspect, upright, bottomMargin);

export function focusCamera(xLo, xHi, aspect, upright = false, { margin = 0.045, minWidth = 0.48, bottomZ = 0.035, bottomMargin = 0 } = {}) {
  const center = 0.5 * (xLo + xHi);
  const width = Math.min(MAX_W, Math.max(minWidth, (xHi - xLo) + 2 * margin));
  const a = Math.max(0.3, aspect);
  const m = Math.max(0, Math.min(0.35, Number(bottomMargin) || 0));
  const yBottom = 1 - m;
  if (!upright) {
    const kBottom = flatDzPerDist(yBottom);
    const kStrike = flatDzPerDist(Math.min(0.42, yBottom - 0.18));
    const dWidth = width / (2 * tanHalf * a);
    const dHead = (bottomZ - STRIKE_Z) / Math.max(0.05, kBottom - kStrike);
    const distance = Math.min(5.0, Math.max(dWidth, dHead));
    const halfDepth = distance * kBottom;
    return { target: [center, KEY_Y, bottomZ - halfDepth], distance, pitch: PITCH, yaw: 0, fov: FOV };
  }
  const dWidth = width / (2 * UPRIGHT_TAN_HALF * a);
  const distance = Math.min(5.0, Math.max(dWidth, 0.72));
  const sinP = Math.sin(UPRIGHT_PITCH), cosP = Math.cos(UPRIGHT_PITCH);
  const tBottom = (1 - 2 * m) * UPRIGHT_TAN_HALF;
  const dz = bottomZ - STRIKE_Z;
  const targetY = KEY_Y + (tBottom * distance - dz * (sinP + tBottom * cosP)) / (cosP - tBottom * sinP);
  return { target: [center, targetY, STRIKE_Z], distance, pitch: UPRIGHT_PITCH, yaw: 0, fov: UPRIGHT_FOV };
}

// ---------- First-Person Pianist POV camera ----------
// Simulates sitting at the piano bench looking down at the keys & your own hands:
//   - Wide natural eye perspective (default 56° vertical FOV, adjustable 44°..64°)
//   - 4 smooth, deterministic channels driven by the actual hand DOFs and MIDI strikes:
//       1) Torso lateral sway + emotional phrase lean-in
//       2) Anticipatory head gaze turn toward active / leaping hand
//       3) Band-passed musical nod on wrist drops & loud chords + calm rest breathing
//       4) Subtle head roll coupled to torso sway
//   - Forearm-stump bottom-ray guard keeps the bottom edge forward of the Natural6 forearm end (+0.217 m behind wrist)
const POV_DT = 0.05;
const POV_DEFAULT_FOV = 56;
const POV_ARM_SAFE_BEHIND_WRIST = 0.162;  // m behind wrist (Natural6 ends ~0.217 m, POV tip fade starts at 0.78*0.217 ≈ 0.170 m)
const POV_ARM_Y = 0.042;
const clampNum = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

function eyeLookToCamera(eye, target, fov, roll = 0) {
  const dx = eye[0] - target[0], dy = eye[1] - target[1], dz = eye[2] - target[2];
  const distance = Math.max(0.16, Math.hypot(dx, dy, dz));
  const pitch = Math.asin(clampNum(dy / distance, -0.98, 0.98));
  const yaw = Math.atan2(dx, dz);
  return { target, distance, yaw, pitch, fov, roll };
}

function povBottomArmZ(eye, target, fov, bottomMargin = 0) {
  const dy = eye[1] - target[1];
  const horiz = Math.hypot(eye[0] - target[0], eye[2] - target[2]);
  const pitch = Math.atan2(dy, Math.max(1e-4, horiz));
  const halfRad = (fov * Math.PI / 180) / 2;
  const yBottom = 1 - clampNum(Number(bottomMargin) || 0, 0, 0.35);
  const botAngle = clampNum(pitch + Math.atan((2 * yBottom - 1) * Math.tan(halfRad)), 0.25, 1.52);
  return eye[2] - Math.max(0.05, eye[1] - POV_ARM_Y) / Math.tan(botAngle);
}

function buildPovPose({ eyeX, eyeY, eyeZ, lookX, lookY, lookZ, fov, roll, aspect, bottomMargin, safeArmZ }) {
  const a = Math.max(0.3, aspect || (16 / 9));
  // Narrow screens (e.g. 9:16) widen FOV slightly or lift gently so both hands stay framed without exposing arm stumps
  const narrowBoost = a < 1.2 ? clampNum((1.2 - a) * 0.12, 0, 0.09) : 0;
  let ex = eyeX, ey = eyeY + narrowBoost * 0.55, ez = eyeZ + narrowBoost * 0.45;
  let tx = lookX, ty = lookY, tz = lookZ;
  if (Number.isFinite(safeArmZ)) {
    const zBot = povBottomArmZ([ex, ey, ez], [tx, ty, tz], fov, bottomMargin);
    if (zBot > safeArmZ) {
      const shift = Math.min(0.16, zBot - safeArmZ);
      ez -= shift;
      tz -= shift * 0.45;
    }
  }
  return eyeLookToCamera([ex, ey, ez], [tx, ty, tz], fov, roll);
}

export function pianistPovFallback(aspect, upright = false, bottomMargin = 0, opts = {}) {
  const fov = clampNum(Number(opts.fov) || POV_DEFAULT_FOV, 44, 64);
  return buildPovPose({
    eyeX: 0, eyeY: upright ? 0.46 : 0.445, eyeZ: 0.255,
    lookX: 0, lookY: upright ? 0.085 : 0.016, lookZ: upright ? -0.175 : -0.140,
    fov, roll: 0, aspect, bottomMargin, safeArmZ: 0.21,
  });
}

export function buildPianistPovCamera(motion, keyX) {
  const step = motion?.step || (1 / 60);
  const t0 = motion?.t0 || 0;
  const frameCount = Math.max(1, motion?.frameCount || 1);
  const t1 = t0 + step * (frameCount - 1);
  const n = Math.max(2, Math.ceil((t1 - t0) / POV_DT) + 1);
  const dL = motion?.hands?.L?.dofs;
  const dR = motion?.hands?.R?.dofs;
  const hasHands = Boolean(dL?.length && dR?.length);

  // Velocity lookup from notes (handles both 0..1 and 0..127 MIDI ranges)
  const velById = new Map();
  for (const nt of (motion?.notes || [])) {
    const rawV = Number(nt.velocity ?? nt.vel ?? 0.65);
    const v = rawV > 1.5 ? clampNum(rawV / 127, 0.08, 1) : clampNum(rawV, 0.08, 1);
    if (nt.id) velById.set(nt.id, v);
  }
  const getKeyX = id => (typeof keyX === 'function' ? keyX(id) : NaN);
  const events = [];
  if (Array.isArray(motion?.contacts) && motion.contacts.length) {
    for (const c of motion.contacts) {
      const x = getKeyX(c.keyId);
      if (!Number.isFinite(x)) continue;
      events.push({
        on: Number(c.phases?.hold?.[0] ?? c.phases?.press?.[0] ?? 0),
        off: Number(c.phases?.hold?.[1] ?? 0),
        x,
        vel: velById.get(c.noteId) ?? 0.65,
        hand: c.hand === 'L' ? 'L' : 'R',
      });
    }
  } else if (Array.isArray(motion?.notes)) {
    for (const nt of motion.notes) {
      const x = getKeyX('Key' + nt.pitch);
      if (!Number.isFinite(x)) continue;
      const rawV = Number(nt.velocity ?? 0.65);
      events.push({
        on: Number(nt.on ?? 0),
        off: Number(nt.off ?? nt.on ?? 0),
        x,
        vel: rawV > 1.5 ? clampNum(rawV / 127, 0.08, 1) : clampNum(rawV, 0.08, 1),
        hand: nt.pitch < 60 ? 'L' : 'R',
      });
    }
  }
  events.sort((a, b) => a.on - b.on);

  const lx = new Array(n), ly = new Array(n), lz = new Array(n);
  const rx = new Array(n), ry = new Array(n), rz = new Array(n);
  const midX = new Array(n), armZMin = new Array(n);
  for (let i = 0; i < n; i++) {
    const t = t0 + i * POV_DT;
    if (hasHands) {
      const fi = clampNum(Math.round((t - t0) / step), 0, Math.min(dL.length, dR.length) - 1);
      const pl = dL[fi], pr = dR[fi];
      lx[i] = Number.isFinite(pl?.[0]) ? pl[0] : -0.18;
      ly[i] = Number.isFinite(pl?.[1]) ? pl[1] : 0.05;
      lz[i] = Number.isFinite(pl?.[2]) ? pl[2] : 0.07;
      rx[i] = Number.isFinite(pr?.[0]) ? pr[0] : 0.18;
      ry[i] = Number.isFinite(pr?.[1]) ? pr[1] : 0.05;
      rz[i] = Number.isFinite(pr?.[2]) ? pr[2] : 0.07;
      midX[i] = 0.5 * (lx[i] + rx[i]);
      armZMin[i] = Math.min(lz[i], rz[i]);
    } else {
      lx[i] = -0.18; ly[i] = 0.05; lz[i] = 0.07;
      rx[i] = 0.18;  ry[i] = 0.05; rz[i] = 0.07;
      midX[i] = 0; armZMin[i] = 0.07;
    }
  }

  // Wrist drop impulse & lateral travel speed (central difference)
  const drop = new Array(n).fill(0);
  const speedL = new Array(n).fill(0), speedR = new Array(n).fill(0);
  for (let i = 0; i < n; i++) {
    const a = Math.max(0, i - 1), b = Math.min(n - 1, i + 1);
    const span = Math.max(POV_DT, (b - a) * POV_DT);
    const dropL = Math.max(0, -(ly[b] - ly[a]) / span);
    const dropR = Math.max(0, -(ry[b] - ry[a]) / span);
    drop[i] = Math.tanh((dropL + dropR) / 0.22);
    speedL[i] = Math.abs(lx[b] - lx[a]) / span;
    speedR[i] = Math.abs(rx[b] - rx[a]) / span;
  }

  // Sliding-window musical attention, attack bursts, and phrase energy — O(N + E)
  const rawGazeX = new Array(n);
  const attack = new Array(n).fill(0);
  const energy = new Array(n).fill(0);
  let startPtr = 0, lastGaze = midX[0] || 0;
  for (let i = 0; i < n; i++) {
    const t = t0 + i * POV_DT;
    while (startPtr < events.length && events[startPtr].off < t - 0.35 && events[startPtr].on < t - 0.35) startPtr++;
    let gSum = 0, gW = 0, atk = 0, eng = 0;
    for (let j = startPtr; j < events.length; j++) {
      const ev = events[j];
      if (ev.on > t + 0.45) break;
      const dtEv = ev.on - t;
      const v2 = ev.vel * ev.vel;
      if (dtEv >= -0.04 && dtEv <= 0.04) atk += v2;
      if (ev.on <= t + 0.35 && (ev.off >= t - 0.35 || ev.on >= t - 0.35)) {
        const proximity = Math.exp(-0.5 * (dtEv / 0.22) ** 2);
        eng += ev.vel * proximity;
      }
      // Look-ahead gaze: peak attention ~0.12 s before strike, extra pull on leaps far from current midX
      if (dtEv >= -0.10 && dtEv <= 0.45) {
        const timeW = Math.exp(-0.5 * ((dtEv - 0.12) / 0.18) ** 2);
        const leapBoost = 1 + Math.min(1.6, Math.abs(ev.x - midX[i]) * 2.4);
        const w = v2 * timeW * leapBoost;
        gSum += ev.x * w;
        gW += w;
      }
    }
    // Also factor fast traveling hands into gaze attention (real pianists glance where a leaping hand goes)
    if (hasHands) {
      const wL = Math.min(0.65, speedL[i] * 0.65);
      const wR = Math.min(0.65, speedR[i] * 0.65);
      if (wL > 0.04) { gSum += lx[i] * wL; gW += wL; }
      if (wR > 0.04) { gSum += rx[i] * wR; gW += wR; }
    }
    if (gW > 0.02) {
      const noteCenter = gSum / gW;
      lastGaze = 0.72 * noteCenter + 0.28 * midX[i];
    } else if (hasHands) {
      lastGaze = midX[i];
    }
    rawGazeX[i] = lastGaze;
    attack[i] = Math.tanh(atk / 1.35);
    energy[i] = Math.tanh(eng / 3.8);
  }

  // Multi-timescale Gaussian smoothing (zero phase lag -> naturally anticipatory!)
  const torsoX = gaussianSmooth(midX, 0.62 / POV_DT);
  const torsoVelX = gaussianSmooth(torsoX.map((v, i) => {
    const a = Math.max(0, i - 1), b = Math.min(n - 1, i + 1);
    return (torsoX[b] - torsoX[a]) / Math.max(POV_DT, (b - a) * POV_DT);
  }), 0.24 / POV_DT);
  const gazeX = gaussianSmooth(rawGazeX, 0.34 / POV_DT);
  const phraseEnergy = gaussianSmooth(energy, 0.55 / POV_DT);
  const combinedImpulse = attack.map((a, i) => 0.58 * a + 0.42 * drop[i]);
  const nodFast = gaussianSmooth(combinedImpulse, 0.20 / POV_DT);
  const nodSlow = gaussianSmooth(combinedImpulse, 0.55 / POV_DT);
  const nod = nodFast.map((v, i) => clampNum(v - 0.60 * nodSlow[i], -0.35, 0.85));
  const minWristZ = gaussianSmooth(runMin(armZMin, Math.ceil(0.35 / POV_DT)), 0.25 / POV_DT);

  const fixedWristZ = minWristZ.reduce((a, b) => Math.min(a, b), Infinity);
  const sampleArr = (arr, t) => {
    const u = clampNum((t - t0) / POV_DT, 0, arr.length - 1);
    return sampleTrack(arr, u);
  };

  return {
    sample(t, aspect, upright = false, bottomMargin = 0, opts = {}) {
      const m = clampNum(opts.motion ?? 1, 0, 1.5);
      const fov = clampNum(Number(opts.fov) || POV_DEFAULT_FOV, 44, 64);
      const txBody = sampleArr(torsoX, t);
      const tvBody = sampleArr(torsoVelX, t);
      const gx = sampleArr(gazeX, t);
      const pe = sampleArr(phraseEnergy, t);
      const nd = sampleArr(nod, t);
      const wzMin = sampleArr(minWristZ, t);
      const breath = Math.sin(t * 1.38) * (1 - 0.55 * pe);

      const eyeX = clampNum(txBody * 0.44 * m, -0.22, 0.22);
      const eyeY = (upright ? 0.46 : 0.445) - (0.014 * pe + 0.008 * Math.max(0, nd)) * m + 0.0035 * breath * m;
      const eyeZ = 0.255 - (0.018 * pe + 0.006 * Math.max(0, nd)) * m;

      // Eyes do ~55% of a glance while the head turns ~45% (~±11°..16° at 100%), keeping both hands in peripheral vision
      const lookX = eyeX + clampNum((gx - eyeX) * 0.46 * m, -0.15, 0.15);
      // On a heavy wrist drop / chord attack, chin nods slightly downward toward the fingers (+Z, -Y)
      const lookY = (upright ? 0.085 : 0.016) - (0.014 * nd) * m + 0.0025 * breath * m;
      const lookZ = (upright ? -0.175 : -0.140) + (0.012 * nd) * m;

      // Subtle natural head tilt: leaning right (+X) tilts top of head right (negative rotateZ in Three.js)
      const roll = clampNum((-txBody * 0.09 - tvBody * 0.026 - (lookX - eyeX) * 0.09) * m * .65, -0.034, 0.034);
      const safeArmZ = hasHands ? ((m === 0 ? fixedWristZ : wzMin) + POV_ARM_SAFE_BEHIND_WRIST) : 0.21;

      return buildPovPose({ eyeX, eyeY, eyeZ, lookX, lookY, lookZ, fov, roll, aspect, bottomMargin, safeArmZ });
    },
  };
}

// self-check: exact ray projection pins wrists at the requested bottom edge, preserves headroom, and fits narrow/wide/9:16/upright
{
  const projFlatY = (c, z) => {
    const dz = z - c.target[2];
    const ndcY = (-dz * SIN_P) / (tanHalf * (c.distance - dz * COS_P));
    return 0.5 * (1 - ndcY);
  };
  const c = framing(0, 0.5, 16 / 9);
  console.assert(Math.abs(projFlatY(c, WRIST_Z) - 1.0) < 1e-9, 'camera: flat bottom edge on the wrists');
  console.assert(projFlatY(c, STRIKE_Z) >= MIN_HEADROOM - 1e-6, 'camera: flat narrow passage preserves headroom');
  const cWide = framing(0, 1.2, 16 / 9);
  console.assert(c.distance < cWide.distance, 'camera: narrow is closer than wide');
  const v916 = handsCamera(9 / 16, false, 0.21);
  console.assert(Math.abs(projFlatY(v916, WRIST_Z) - 0.79) < 1e-6, 'camera: 9:16 safe-zone keeps wrists above 21% margin');
  console.assert(2 * v916.distance * tanHalf * (9 / 16) >= 1.226, 'camera: 9:16 fits full keyboard');
  const up = handsCamera(16 / 9, true);
  const sinP = Math.sin(UPRIGHT_PITCH), cosP = Math.cos(UPRIGHT_PITCH);
  const wristV = (KEY_Y - up.target[1]) * cosP - (WRIST_Z - STRIKE_Z) * sinP;
  const wristDepth = up.distance - (KEY_Y - up.target[1]) * sinP - (WRIST_Z - STRIKE_Z) * cosP;
  console.assert(Math.abs(wristV / (UPRIGHT_TAN_HALF * wristDepth) + 1) < 1e-6, 'camera: upright bottom edge on wrists');
  const topY = KEY_Y + 0.57;
  const topV = (topY - up.target[1]) * cosP;
  const topDepth = up.distance - (topY - up.target[1]) * sinP;
  console.assert(topV / (UPRIGHT_TAN_HALF * topDepth) < 1.0, 'camera: upright 0.57m note wall fits inside top edge');
  const foc = focusCamera(-0.20, 0.24, 16 / 9);
  const focUp = focusCamera(-0.20, 0.24, 16 / 9, true);
  console.assert(foc.distance < handsCamera(16 / 9).distance && Number.isFinite(focUp.target[1]), 'camera: live focus frames range closely');
  // Pianist POV self-checks: exact eye reconstruction, zero motion stays level, dynamic motion reacts to treble/bass & respects forearm clearance
  const synthFrames = Array.from({ length: 120 }, (_, i) => {
    const t = i / 60;
    const shift = t < 1 ? -0.32 : 0.34;
    const dropY = Math.abs(t - 1.2) < 0.08 ? 0.02 : 0.06;
    return [shift - 0.10, dropY, 0.03];
  });
  const synthR = synthFrames.map(p => [p[0] + 0.20, p[1], p[2]]);
  const synthMotion = {
    t0: 0, step: 1 / 60, frameCount: 120,
    hands: { L: { dofs: synthFrames }, R: { dofs: synthR } },
    notes: [{ id: 'n1', pitch: 40, on: 0.3, off: 0.8, velocity: 0.9 }, { id: 'n2', pitch: 76, on: 1.2, off: 1.7, velocity: 0.95 }],
    contacts: [
      { noteId: 'n1', hand: 'L', keyId: 'Key40', phases: { hold: [0.3, 0.8] } },
      { noteId: 'n2', hand: 'R', keyId: 'Key76', phases: { hold: [1.2, 1.7] } },
    ],
  };
  const follow = buildWristCamera(synthMotion);
  for (const side of ['both', 'left', 'right']) {
    const sample = t => follow(t, 16 / 9, side);
    const mid = sample(1);
    const dt = 1e-5;
    const kink = fn => Math.abs(fn(sample(1-dt)) + fn(sample(1+dt)) - 2*fn(mid)) / dt;
    console.assert(kink(c => c.distance) < .001 && kink(c => c.target[0]) < .001, 'camera: continuous zoom and pan across sample boundaries');
    console.assert(Number.isFinite(sample(-1).distance + sample(3).distance), 'camera: lead in and out clamp to valid poses');
  }
  const pov = buildPianistPovCamera(synthMotion, k => (Number(k.slice(3)) - 60) * 0.014);
  const povStill = pov.sample(0.4, 16 / 9, false, 0, { motion: 0, fov: 56 });
  const depthMotion = { ...synthMotion, hands: { L: { dofs: synthFrames.map(([x,y],i) => [x,y,i/600]) }, R: { dofs: synthR } } };
  const fixed = buildPianistPovCamera(depthMotion, k => (Number(k.slice(3)) - 60) * .014);
  const poseAt = t => fixed.sample(t, 16 / 9, false, 0, { motion: 0, fov: 64 });
  console.assert(JSON.stringify(poseAt(0)) === JSON.stringify(poseAt(1.8)), 'camera: fixed POV stays still when wrists change depth');
  const povBass = pov.sample(0.35, 16 / 9, false, 0, { motion: 1, fov: 56 });
  const povTreb = pov.sample(1.25, 16 / 9, false, 0, { motion: 1, fov: 56 });
  const povWide = pov.sample(1.25, 16 / 9, false, 0, { motion: 1, fov: 64 });
  console.assert(Math.abs(povStill.roll) < 1e-9 && Math.abs(povStill.yaw) < 1e-9 && povStill.fov === 56, 'camera: POV motion=0 is level & steady');
  console.assert(povBass.target[0] < povTreb.target[0] && povBass.roll > 0 && povTreb.roll < 0, 'camera: POV tracks bass->treble with matching head tilt');
  const reconEye = c2 => [
    c2.target[0] + c2.distance * Math.sin(c2.yaw) * Math.cos(c2.pitch),
    c2.target[1] + c2.distance * Math.sin(c2.pitch),
    c2.target[2] + c2.distance * Math.cos(c2.yaw) * Math.cos(c2.pitch),
  ];
  const zBotWide = povBottomArmZ(reconEye(povWide), povWide.target, povWide.fov, 0);
  console.assert(zBotWide <= 0.03 + POV_ARM_SAFE_BEHIND_WRIST + 0.005, 'camera: POV bottom ray stays forward of forearm stump even at FOV 64');
}
