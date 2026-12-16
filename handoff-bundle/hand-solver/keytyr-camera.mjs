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
    const smooth = values => gaussianSmooth(values, .16 / dt);
    const x = smooth(xs), z = smooth(zs);
    const reach = smooth(runMax(xs.map((v, i) => Math.abs(v - x[i])), Math.ceil(.24 / dt)));
    return { x, z, reach };
  }
  const left = track(l), right = track(r);
  if (!left || !right) return null;
  return (time, aspect, side) => {
    const sample = a => {
      const u = Math.max(0, Math.min(a.length - 1, (time - start) / dt)), i = Math.floor(u);
      return a[i] + (a[Math.min(i + 1, a.length - 1)] - a[i]) * (u - i);
    };
    const scale = 2 * Math.tan(17 * Math.PI / 180) * Math.max(.3, aspect);
    if (side === 'both') {
      const a = sample(left.x), b = sample(right.x);
      const width = Math.abs(b - a) + .32 + 2 * Math.max(sample(left.reach), sample(right.reach));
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
}
