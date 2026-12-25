// KEYTYR settings: one set of look, sound and layer choices shared by Live piano and MIDI file, kept in this browser.
// "My presets" are named effect sets the user saved. Both live in localStorage; a broken or old entry falls back to the
// defaults instead of breaking the app.
const SETTINGS_KEY = 'keytyr.settings';
const PRESETS_KEY = 'keytyr.presets';

export const DEFAULT_SETTINGS = Object.freeze({
  preset: 'recital',                 // built-in or "my:<id>" preset the effects started from
  fx: null,                          // the full effect options after the user's own changes (null = the preset as is)
  mood: 'recital',
  exposure: 1.08,
  lighting: { shadowOn: true, shadow: 1, contact: 0.90, soft: 0.26, angle: -30, height: 64, key: 1, rim: 1, fill: 1, ambient: 1, sss: 1, dof: 0.0, ao: 0.72, keyTemp: 0, dofFocus: 0, env: 1, lightRev: 4 },   // stage-engine LIGHT_DEFAULTS
  // handDefault: the default hand revision this save has seen (4 = Natural 4 became the default, user 2026-11-25)
  layers: { hands: true, handStyle: 'natural4', handDefault: 4, keyFinish: 'classic', pianoModel: 'minimal', grandLid: true, minimalNotes: true, minimalGlow: true, pianoCase: false, keys: true, fallingNotes: true, skeleton: false, handUnderGlow: true, handLightGain: 1 },
  background: { mode: 'theme', color: '#1b2230', imageAdjust: { brightness: 0.55, blur: 4, saturation: 0.85, tintStrength: 0.25, tintColor: '#0a101a' } },   // theme | transparent | green | blue | color | image (image is not kept)
  camera: 'auto',                    // follows the notes, hands on the bottom edge (keytyr-camera.mjs)
  cameraLocked: false,               // when true, stage drag/wheel won't kick out of the active camera preset
  pov: { motion: 1, fov: 56 },       // Pianist POV: head/body motion scale (0..1.5) & vertical FOV (44..64)
  cameraSlots: { s1: null, s2: null },   // user-saved camera viewpoints
  noteLayout: { followCamera: true, upright: false, rise: false },   // kept apart from effect presets: a preset never flips the notes
  noteLabels: { barLabels: false, keyLabels: 'off', format: 'sharp', liveKeycaps3d: true },
  sound: { piano: true, sustain: false, autoLevel: true, reverb: 0.35, tone: 0, volume: 1 },
  export: { aspect: '16:9', audio: true, quality: '1080', fps: 60, safeGuide: true, shutterBlur: false },   // quality: screen | 1080 | 1440 | 2160 (short side)
  songSort: 'newest',                // newest | name
  guideSeen: false,                  // the first-run guide opens once, after the first mode choice on the welcome screen
  performance: { lowPower: false, naturalLight: true },  // slower PCs: lighter live picture (stage-engine setLowPower); videos stay full quality
});

const clone = v => JSON.parse(JSON.stringify(v));
function restoreEffects(fx) {
  if (!fx || typeof fx !== 'object') return fx;
  const restored = {...fx};
  if (restored.noteStyle === 'water') restored.noteStyle = 'flat';
  if (Array.isArray(restored.timeline)) restored.timeline = restored.timeline.map(c =>
    c?.preset === 'river' ? {...c, preset:'recital'} : c);
  return restored;
}
function read(key, fallback) {
  try { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; } catch { return fallback; }
}
function write(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; }   // private window or full storage
}

// stored values over the defaults, one level deep, so a new setting added later still gets its default. A value of the
// wrong type (an old or broken save, e.g. background: null) falls back to its default alone; the rest is kept.
export function mergeSettings(saved) {
  const out = clone(DEFAULT_SETTINGS);
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return out;
  const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  for (const [k, v] of Object.entries(saved)) {
    if (!(k in out)) continue;
    const d = out[k];
    if (isObj(d)) {
      if (isObj(v)) for (const [kk, vv] of Object.entries(v)) if (!(kk in d) || typeof vv === typeof d[kk]) d[kk] = vv;
    } else if (d === null) {                               // fx: null or an object of effect options
      if (v === null || isObj(v)) out[k] = v;
    } else if (typeof v === typeof d) out[k] = v;
  }
  // Migrate untouched pre-spotlight lighting defaults once so existing browser saves receive the overhead concert spotlight
  if (isObj(saved?.lighting) && (saved.lighting.lightRev ?? 0) < 3) {
    if (saved.lighting.contact === 0.6 || saved.lighting.contact === 0.85) out.lighting.contact = DEFAULT_SETTINGS.lighting.contact;
    if (saved.lighting.soft === 0.4 || saved.lighting.soft === 0.30) out.lighting.soft = DEFAULT_SETTINGS.lighting.soft;
    if (saved.lighting.angle === -36 || saved.lighting.angle === -16) out.lighting.angle = DEFAULT_SETTINGS.lighting.angle;
    if (saved.lighting.height === 68 || saved.lighting.height === 76) out.lighting.height = DEFAULT_SETTINGS.lighting.height;
    out.lighting.lightRev = 3;
  }
  // Once DoF is unlocked under Natural Light, avoid suddenly blurring existing saves that never touched the old disabled 0.35 default.
  if (isObj(saved?.lighting) && (saved.lighting.lightRev ?? 0) < 4) {
    if (saved.lighting.dof === 0.35) out.lighting.dof = 0.0;
    out.lighting.lightRev = 4;
  }
  out.background.imageAdjust = {
    ...DEFAULT_SETTINGS.background.imageAdjust,
    ...(isObj(saved?.background?.imageAdjust) ? saved.background.imageAdjust : {}),
  };
  if (out.background.mode === 'image') out.background.mode = 'theme';     // the picture itself is not stored
  if (out.preset === 'river') out.preset = DEFAULT_SETTINGS.preset;
  out.fx = restoreEffects(out.fx);
  if (!['natural', 'natural2', 'natural3', 'natural4', 'natural5', 'natural6', 'natural7', 'bones', 'anime', 'orrery', 'tide', 'marionette', 'pencil'].includes(out.layers.handStyle)) out.layers.handStyle = DEFAULT_SETTINGS.layers.handStyle;
  // only Natural 2 and Natural 4 are offered as realistic hands (user 2026-11-26); older realistic choices move to Natural 4
  // Natural 5 and 6 are optional. Keep the migration and existing default unchanged.
  if (['natural', 'natural3'].includes(out.layers.handStyle)) out.layers.handStyle = 'natural4';
  if (['typewriter', 'glasswing'].includes(out.layers.keyFinish)) out.layers.keyFinish = 'nocturne';
  if (out.noteLayout.upright) out.noteLayout.followCamera = false;
  if (!['minimal','frame','grand'].includes(out.layers.pianoModel)) out.layers.pianoModel='minimal';
  if (!['classic', 'porcelain', 'walnut', 'nocturne', 'water', 'pencil'].includes(out.layers.keyFinish)) out.layers.keyFinish = DEFAULT_SETTINGS.layers.keyFinish;
  if (!['off', 'c', 'white', 'all'].includes(out.noteLabels.keyLabels)) out.noteLabels.keyLabels = DEFAULT_SETTINGS.noteLabels.keyLabels;
  if (!['sharp', 'flat', 'letter', 'solfege'].includes(out.noteLabels.format)) out.noteLabels.format = DEFAULT_SETTINGS.noteLabels.format;
  if (!['fill', '16:9', '9:16', '1:1'].includes(out.export.aspect)) out.export.aspect = DEFAULT_SETTINGS.export.aspect;
  if (out.camera === 'closeup') out.camera = 'focusBoth';
  else if (out.camera === 'vertical916' || out.camera === 'custom') out.camera = 'auto';
  out.pov = {
    motion: Number.isFinite(out.pov?.motion) ? Math.max(0, Math.min(1.5, out.pov.motion)) : DEFAULT_SETTINGS.pov.motion,
    fov: Number.isFinite(out.pov?.fov) ? Math.max(44, Math.min(64, Math.round(out.pov.fov))) : DEFAULT_SETTINGS.pov.fov,
  };
  const cleanSlots = { s1: null, s2: null };
  for (const k of ['s1', 's2']) {
    const s = saved?.cameraSlots?.[k];
    if (isObj(s) && Array.isArray(s.target) && s.target.length === 3 && s.target.every(Number.isFinite) &&
        Number.isFinite(s.distance) && Number.isFinite(s.yaw) && Number.isFinite(s.pitch) && Number.isFinite(s.fov)) {
      cleanSlots[k] = { target: s.target.slice(0, 3), distance: s.distance, yaw: s.yaw, pitch: s.pitch, fov: s.fov, roll: Number.isFinite(s.roll) ? s.roll : 0, overhead: !!s.overhead };
    }
  }
  out.cameraSlots = cleanSlots;
  return out;
}
export const loadSettings = () => mergeSettings(read(SETTINGS_KEY, {}));
{ // self-check: a broken category is repaired, good ones are kept
  const m = mergeSettings({ background: null, sound: { volume: 0.5, reverb: 'loud' }, fx: 7, preset: 'cosmic' });
  console.assert(m.background.mode === 'theme' && m.sound.volume === 0.5 && m.sound.reverb === 0.35 && m.fx === null && m.preset === 'cosmic',
    'settings: broken values fall back to defaults one by one');
  console.assert(mergeSettings({layers:{handStyle:'glove'}}).layers.handStyle === 'natural4' &&
    mergeSettings({layers:{handStyle:'unknown'}}).layers.handStyle === 'natural4', 'settings: restore a supported hand style');
  console.assert(mergeSettings({layers:{handStyle:'natural'}}).layers.handStyle === 'natural4' &&
    mergeSettings({layers:{handStyle:'natural3', handDefault:4}}).layers.handStyle === 'natural4' &&
    mergeSettings({layers:{handStyle:'natural2'}}).layers.handStyle === 'natural2' &&
    mergeSettings({layers:{handStyle:'natural5'}}).layers.handStyle === 'natural5' &&
    mergeSettings({layers:{handStyle:'natural7'}}).layers.handStyle === 'natural7' &&
    mergeSettings({layers:{handStyle:'natural6'}}).layers.handStyle === 'natural6' &&
    mergeSettings({layers:{handStyle:'anime'}}).layers.handStyle === 'anime', 'settings: preserve supported hands and migrate old choices');
}

let timer = 0;
export function saveSettings(settings) {
  clearTimeout(timer);
  timer = setTimeout(() => write(SETTINGS_KEY, settings), 250);           // sliders fire many times a second
}
export function resetSettings() {
  clearTimeout(timer);
  try { localStorage.removeItem(SETTINGS_KEY); } catch {}
  return clone(DEFAULT_SETTINGS);
}

export function loadPresets() {
  const list = read(PRESETS_KEY, []);
  return Array.isArray(list) ? list.filter(p => p && typeof p.id === 'string' && typeof p.name === 'string' && p.fx)
    .map(p => ({...p, fx:restoreEffects(p.fx)})) : [];
}
export function savePreset(name, fx) {
  const list = loadPresets();
  const clean = String(name || '').trim().slice(0, 40) || `Preset ${list.length + 1}`;
  const preset = { id: Date.now().toString(36), name: clean, fx: restoreEffects(clone(fx)) };
  list.push(preset);
  write(PRESETS_KEY, list);
  return preset;
}
export function deletePreset(id) {
  write(PRESETS_KEY, loadPresets().filter(p => p.id !== id));
}
// a preset file to share with others: {keytyr:'preset', name, fx}
export function presetFile(preset) {
  return new Blob([JSON.stringify({ keytyr: 'preset', version: 1, name: preset.name, fx: preset.fx }, null, 2)], { type: 'application/json' });
}
export async function importPresetFile(file) {
  const data = JSON.parse(await file.text());
  if (data?.keytyr !== 'preset' || !data.fx || typeof data.fx !== 'object') throw Error('not a KEYTYR preset file');
  return savePreset(data.name, data.fx);
}
