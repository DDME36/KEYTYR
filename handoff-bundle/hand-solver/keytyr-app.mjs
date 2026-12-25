import { palettes, textures, materials } from './studio-catalog.mjs';
// KEYTYR main page: two modes (Live piano, MIDI file) on one 3D stage, a note editor view, shared settings and presets.
// Pieces live in their own modules: text (keytyr-i18n), saved settings (keytyr-settings), MIDI input (keytyr-live),
// export (keytyr-export). This file wires them to the stage engine and the page.
import { createStageEngine, LIGHTING_MOODS, CAMERA_PRESETS, LIGHT_DEFAULTS } from './stage-engine.mjs?v=fx5';
import { PRESETS, EFFECT_KEYS, DEFAULTS, presetOptions } from './effect-presets.mjs?v=fx4';
import { createCue } from './effect-timeline.mjs?v=fx4';
import { createEffectPreview } from './effect-preview.mjs?v=fx4';
import { formatNoteName } from './studio-media.mjs?v=labels-1';
import { SampleBank, PianoTransport, PianoInstrument, normalizeNoteVelocities, compilePerformance } from '../piano-audio/engine.mjs?v=v1';
import { renderOfflineVideo, offlineVideoSupported } from './keytyr-offline-video.mjs?v=clip-4';
import { enhanceSelects, closeAllSelects } from './keytyr-select.mjs';
import { createPianoRoom } from '../piano-audio/room.mjs?v=tone';
import { t, applyI18n, setLang, getLang, onLang } from './keytyr-i18n.mjs?v=fx4';
import { loadSettings, mergeSettings, saveSettings, resetSettings, loadPresets, savePreset, deletePreset, presetFile, importPresetFile } from './keytyr-settings.mjs?v=light4';
import { createLiveInput, noteName } from './keytyr-live.mjs';
import { syncQueueClock, queueTimes } from './keytyr-queue-clock.mjs';
import { createVirtualKeyboard } from './keytyr-vkb.mjs?v=labels-2';
import { createLiveMidiRecorder } from './keytyr-midi-rec.mjs';
import { createExporter, download, saveBlob, GREEN } from './keytyr-export.mjs';
import { buildAutoCamera, buildWristCamera, buildPianistPovCamera, pianistPovFallback, handsCamera, focusCamera } from './keytyr-camera.mjs?v=natural-light1';

// local server calls (swappable 1:1 with Tauri invoke later)
// The local server (serve-viewer.py) and the build worker (run-studio-rebake.py) write their messages in Thai; in English
// mode they reached the screen in Thai (user 2026-11-26). Known ones are shown in English here.
const SERVER_TEXT_EN = {
  'ไฟล์ MIDI ใหม่ต้องสร้างท่ามือก่อน ซึ่งทำได้ใน KEYTYR Studio บนเครื่องที่มี Python และการ์ดจอ NVIDIA เวอร์ชันนี้เล่นเพลงในคลัง เล่นสด และอัดวิดีโอได้':
    'A new MIDI file needs its hands built first, which KEYTYR Studio does on a PC with Python and an NVIDIA GPU. This version plays the library songs, plays live and records videos.',
  'หน้าต่างเลือกโฟลเดอร์เปิดอยู่แล้ว': 'The folder picker is already open',
  'ยังไม่ได้เลือกโฟลเดอร์ปลายทาง หรือโฟลเดอร์ไม่มีอยู่แล้ว': 'No export folder chosen, or it no longer exists',
  'ไม่พบโฟลเดอร์ปลายทาง': 'Export folder not found',
  'ขนาดไฟล์ MIDI ต้องไม่เกิน 10 MB': 'MIDI files must be 10 MB or smaller',
  'ไม่พบไฟล์ MIDI ที่อัปโหลดไว้ กรุณาเปิดไฟล์ใหม่': 'The uploaded MIDI file is gone, please open it again',
  'กรุณาใส่ชื่อเพลง': 'Please enter a song name',
  'ไฟล์เสียงใหญ่เกินขนาดที่รองรับ': 'The audio file is too large',
  'กำลังแปลงเสียงอีกไฟล์ รอให้เสร็จก่อน': 'Another audio file is being converted, please wait',
  'ยังไม่ได้ติดตั้ง Basic Pitch ใน .venv-audio': 'Basic Pitch is not installed in .venv-audio',
  'แปลงเสียงไม่ได้ ตรวจว่าไฟล์มีเสียงเครื่องดนตรีที่ชัดเจน': 'Could not convert the audio: check it has a clear instrument sound',
  'เกิดข้อผิดพลาดระหว่างสร้างท่ามือ 3D': 'Error while building the 3D hands',
  'รอคิว': 'Waiting in queue', 'กำลังประมวลผล…': 'Processing…', 'กำลังประเมินเวลา': 'Estimating time…',
  'เหลือไม่ถึง 1 นาที': 'Under a minute left',
};
function serverText(raw) {
  const s = raw == null ? raw : String(raw);
  if (!s || getLang() !== 'en') return s;
  return SERVER_TEXT_EN[s]
    ?? s.replace(/^เหลือประมาณ (\d+) นาที$/, 'About $1 min left')
        .replace(/^ไม่สามารถเริ่มตัวสร้างท่ามือได้:\s*/, 'Could not start the hand builder: ');
}
const Bridge = {
  async listFixtures() {
    const res = await fetch('/api/fixtures');
    if (!res.ok) throw Error('fixtures');
    const data = await res.json();
    // the desktop player (desktop/main.js) has no hand builder: it says so here, and the page hides building
    Bridge.edition = data.edition || 'studio';
    document.documentElement.dataset.edition = Bridge.edition;
    const welcomeText = Bridge.edition === 'player' && document.querySelector('#welcome-file [data-i18n="welcome.file.text"]');
    if (welcomeText) { welcomeText.dataset.i18n = 'welcome.file.textPlayer'; welcomeText.textContent = t('welcome.file.textPlayer'); }
    return data.fixtures || [];
  },
  async loadMotion(name) {
    const res = await fetch(`runs-generator/out-hthesia/${encodeURIComponent(name)}.motion.json`);
    if (!res.ok) throw Error(`HTTP ${res.status}`);
    return res.json();
  },
  async deleteFixture(name) {
    const res = await fetch('/api/delete-fixture', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'delete-fixture');
    return data;
  },
  async renameFixture(name, title) {
    const res = await fetch('/api/rename-fixture', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, title }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'rename-fixture');
    return data;
  },
  async analyzeMidiBytes(buffer) {
    const res = await fetch('/api/analyze-midi', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: buffer });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || `HTTP ${res.status}`);
    return data;
  },
  async getExportTarget() {
    const res = await fetch('/api/export-target');
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'export-target');
    return data;
  },
  async chooseExportDir(title = '') {
    const res = await fetch('/api/choose-export-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'choose-export-dir');
    return data;
  },
  async resetExportDir() {
    const res = await fetch('/api/choose-export-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reset: true }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'reset-export-dir');
    return data;
  },
  async saveExportBlob(blob, filename) {
    const res = await fetch(`/api/save-export?filename=${encodeURIComponent(filename)}`, {
      method: 'POST',
      headers: { 'Content-Type': blob.type || 'application/octet-stream' },
      body: blob,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'save-export');
    return data;
  },
  async openExportDir(filename = '') {
    const res = await fetch('/api/open-export-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(filename ? { filename } : {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'open-export-dir');
    return data;
  },
  async analyzeMotion(fixture) {
    const res = await fetch(`/api/analyze-motion?fixture=${encodeURIComponent(fixture)}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'analyze-motion');
    return data;
  },
  async enqueueBuild(payload) {
    const res = await fetch('/api/rebake', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'rebake');
    return data;
  },
  async getBuildQueue() {
    const res = await fetch('/api/rebake-queue', { signal: AbortSignal.timeout(6000), cache: 'no-store' });
    const data = await res.json();
    if (!res.ok || !Array.isArray(data?.jobs)) throw Error(serverText(data?.error) || 'rebake-queue');
    return data;
  },
  async cancelBuildJob(jobId) {
    const res = await fetch('/api/rebake-cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jobId }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'rebake-cancel');
    return data;
  },
  async reorderBuildJob(jobId, direction) {
    const res = await fetch('/api/rebake-reorder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jobId, direction }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'rebake-reorder');
    return data;
  },
  async clearBuildQueue(jobId = '') {
    const res = await fetch('/api/rebake-clear', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(jobId ? { jobId } : {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(serverText(data.error) || 'rebake-clear');
    return data;
  },
};

const FX_NAMES = {
  wings: ['ปีกผีเสื้อ', 'Butterfly wings'], orbit: ['วงโคจรคู่', 'Twin orbits'],
  brush: ['พู่กันทำนอง', 'Melody brush'], keylight: ['แสงตอบสนองคีย์', 'Key light'],
  neon: ['ขอบนีออน', 'Neon edge'], tail: ['หางแสงตามโน้ต', 'Light tail'], velocity: ['สว่างตามแรงกด', 'Brightness by touch'],
  ribbons: ['ริบบิ้นแสง', 'Light ribbons'], arcs: ['เส้นโค้งระหว่างโน้ต', 'Note arcs'], ripples: ['วงคลื่นที่คีย์', 'Key ripples'],
  lotus: ['กลีบบัวแสง', 'Moon Lotus'], strings: ['สายสั่น', 'Resonant strings'],
  spectrum: ['คลื่นเสียง', 'Sound wave'], comets: ['ดาวหาง', 'Comets'], aurora: ['ม่านแสงออโรรา', 'Aurora'], sparks: ['สะเก็ดไฟ', 'Sparks'],
  fireworks: ['พลุ', 'Fireworks'], fireflies: ['หิ่งห้อย', 'Fireflies'], mist: ['หมอกบาง', 'Mist'], fountain: ['น้ำพุแสง', 'Light fountain'],
  flare: ['แสงวาบที่คีย์', 'Key flare'], electric: ['ประกายไฟฟ้า', 'Electric'], flame: ['เปลวไฟ', 'Flame'], pillars: ['เสาแสง', 'Light pillars'],
  hold: ['แสงตอนกดค้าง', 'Hold glow'], pedal: ['แสงขอบภาพตอนเหยียบแป้น', 'Pedal glow'], bloom: ['แสงฟุ้ง', 'Glow'],
  dissolve: ['โน้ตสลายเป็นเศษแสง', 'Dissolve'], curlSmoke: ['ควันสีไหลวน', 'Colour smoke'], cascade: ['ละอองแสงร่วง', 'Cascade'],
  motes: ['ละอองแสง', 'Light motes'],
  nebula: ['เนบิวลา', 'Nebula'], stars: ['ฝุ่นดาว', 'Star dust'], ambientRings: ['วงแสงรอบฉาก', 'Ambient rings'], reflections: ['เงาสะท้อนโน้ต', 'Note reflections'],
  blackhole: ['หลุมดำ', 'Black hole'],
  stageLights: ['ไฟเวทีตามโน้ต', 'Stage light beams'], film: ['ลุคภาพยนตร์', 'Film look'],
  shockwave: ['คลื่นกระแทกคอร์ด', 'Chord shockwave'], constellation: ['กลุ่มดาวตามทำนอง', 'Melody constellation'],
};
const FX_DESC = {
  wings: ['กางปีกตามแรงกดแล้วลอยขึ้น', 'Wings unfold with each strike'],
  orbit: ['วงแสงหมุนรอบโน้ตที่กดค้าง', 'Two rings spin while a note is held'],
  brush: ['ลากเส้นตามทำนองแยกมือซ้ายขวา', 'Ink follows the melody of each hand'],
  keylight: ['แสงวาบตอนกดและเรืองตอนค้าง', 'Strike flashes and sustained glow'],
  neon: ['เรืองแสงตามขอบแท่งโน้ต', 'Glowing rim on bars'],
  tail: ['ปลายแท่งโน้ตค่อย ๆ จาง', 'Soft fade on bar ends'],
  velocity: ['กดแรงสว่าง กดเบานุ่ม', 'Louder notes shine brighter'],
  ribbons: ['เส้นแสงพริ้วลอยจากคีย์', 'Flowing ribbons from keys'],
  arcs: ['เส้นโค้งเชื่อมโน้ตในคอร์ด', 'Arches linking chord notes'],
  ripples: ['วงคลื่นแผ่เมื่อกดคีย์', 'Rings expanding on strike'],
  lotus: ['ดอกบัวแสงบานที่คีย์', 'Blooming petals on strike'],
  strings: ['สายแสงสั่นสะท้อนเมื่อกด', 'Vibrating strings per note'],
  spectrum: ['เส้นคลื่นเสียงตามโน้ต', 'Wave across the keyboard'],
  comets: ['ดาวหางพุ่งเฉียงขึ้นฟ้า', 'Streaking comets on hit'],
  aurora: ['ม่านแสงเหนือลอยพลิ้ว', 'Drifting aurora curtains'],
  sparks: ['ประกายไฟดีดกระจาย', 'Bursting sparks on strike'],
  fireworks: ['พลุแตกกระจายเหนือคีย์', 'Mini fireworks on strike'],
  mist: ['หมอกนุ่มฟุ้งรอบคีย์', 'Soft mist along the keys'],
  fountain: ['ละอองแสงพุ่งตอนกดค้าง', 'Spray while holding a key'],
  flare: ['แสงวาบสว่างที่ขอบคีย์', 'Flash along the strike line'],
  electric: ['สายฟ้าแลบตามขอบคีย์', 'Crackling bolts on strike'],
  flame: ['เปลวไฟลุกจากคีย์ที่กด', 'Flames rising from keys'],
  pillars: ['เสาแสงพุ่งเมื่อกดเน้น', 'Light columns on strong hits'],
  hold: ['เรืองแสงค้างระหว่างกด', 'Steady glow while held'],
  pedal: ['ขอบจอเรืองเมื่อเหยียบแป้น', 'Edge glow with sustain pedal'],
  bloom: ['ฟุ้งนุ่มรอบจุดที่สว่าง', 'Cinematic glow on highlights'],
  curlSmoke: ['ควันสีม้วนตัวลอยขึ้น', 'Swirling coloured smoke'],
  cascade: ['ละอองแสงหางยาวร่วง', 'Trailing droplets arc out'],
  motes: ['หิ่งห้อยหรือเศษแสงลอย', 'Fireflies or note debris'],
  nebula: ['เมฆเนบิวลาเต็มฉากหลัง', 'Drifting nebula backdrop'],
  stars: ['ดวงดาวระยิบระยับบนฉาก', 'Twinkling star dust field'],
  ambientRings: ['วงแสงแผ่ออกตามจังหวะ', 'Rippling rings in backdrop'],
  reflections: ['แสงสีส่องกระทบคีย์ใกล้ ๆ', 'Coloured key bounce light'],
  blackhole: ['หลุมดำดูดโน้ตและสะเก็ด', 'Gravity well pulls notes in'],
  stageLights: ['ไฟสปอตไลต์ 6 ดวงส่องลง', '6 follow-spot stage beams'],
  film: ['เกรน ขอบมืด และแสงรั่ว', 'Film grain, vignette & leaks'],
  shockwave: ['คลื่นคู่วิ่งออกเมื่อกดคอร์ด', 'Double wave on chords'],
  constellation: ['เชื่อมดาวตามลำดับโน้ต', 'Stars linked in melody order'],
};
const FX_HEAVY = new Set(['curlSmoke', 'nebula', 'blackhole', 'stageLights', 'cascade']);
// names that come from the engine's tables, in both languages (they were Thai-only in English mode, user 2026-11-21)
const VIDEO_CAMS = ['auto', 'hands', 'pianistPov', 'focusBoth', 'focusLeft', 'focusRight'];
const FOCUS_CAM_SIDES = { focusBoth: 'both', focusLeft: 'left', focusRight: 'right' };
const CAM_NAMES = {
  auto: ['ตามโน้ต (อัตโนมัติ)', 'Follow notes (auto)'],
  hands: ['ทั้งคีย์บอร์ด (88 คีย์)', 'Full keyboard (88)'],
  top: ['เหนือคีย์ (มุมตรง)', 'Top-down (ortho)'],
  pianistPov: ['สายตาคนเล่น (POV)', 'Pianist POV'],
  focusBoth: ['สองมือ (ตามมือ)', 'Both hands (track)'],
  focusLeft: ['มือซ้าย', 'Left hand'],
  focusRight: ['มือขวา', 'Right hand'],
  dorsalDetail: ['หลังมือกลางแป้น', 'Back of hand · centre keys'],
  fingerDetail: ['ปลายนิ้วกลางแป้น', 'Fingertips · centre keys'],
  hammerClose: ['หัวค้อน', 'Hammer close-up'],
  bassCross: ['สายไขว้', 'Cross strings'],
  action: ['กลไกแกรนด์', 'Grand action'],
  grand: ['เต็มตัวเปียโน', 'Whole piano'],
  concert45: ['คอนเสิร์ต 45°', 'Concert 45°'],
  concert22: ['คอนเสิร์ต (22°)', 'Concert (22°)'],
  sideCinema: ['มุมข้าง', 'Side view'],
  overlayMatch: ['ทับเปียโนจริง', 'Match real piano'],
};
const MOOD_NAMES = { recital: ['ห้องซ้อม', 'Practice room'], 'concert-noir': ['คอนเสิร์ตมืด', 'Concert noir'], 'warm-recital': ['แสงอุ่น', 'Warm recital'],
  'midnight-neon': ['นีออนกลางคืน', 'Midnight neon'], 'studio-clean': ['สตูดิโอสว่าง', 'Clean studio'] };
const PRESET_NAMES = {
  butterfly: ['สวนผีเสื้อ', 'Butterfly Garden'], eclipse: ['วงโคจรคู่', 'Twin Orbits'], ink: ['หมึกบนผ้าไหม', 'Silk & Ink'],
  recital: ['ฝึกซ้อม · คีย์ล้วน', 'Practice · plain keys'],
  clean: ['สตูดิโอคลีน', 'Studio'],
  cinema: ['ภาพยนตร์', 'Cinematic'],
  concert: ['คอนเสิร์ตฮอลล์', 'Concert Hall'],
  cathedral: ['โถงคริสตัล', 'Crystal Hall'],
  nocturne: ['แจ๊สยามดึก', 'Midnight Jazz'],
  arcade: ['อาร์เคดนีออน', 'Arcade Current'],
  galaxy: ['กาแล็กซี', 'Galaxy'],
  silk: ['เส้นไหมแสง', 'Silk'],
  prism: ['ปริซึมสีรุ้ง', 'Prism'],
  wave: ['คลื่นกังวาน', 'Resonance'],
  aurora: ['แสงเหนือออโรรา', 'Aurora'],
  ember: ['เปลวไฟอุ่น', 'Ember'],
  horizon: ['ขอบฟ้าหลุมดำ', 'Event Horizon'],
  lotus: ['กลีบบัวจันทร์', 'Moon Lotus'],
  strings: ['สายสั่นสะท้อน', 'String Resonance'],
  starlight: ['แสงดาวพร่าง', 'Starlight'],
  cosmic: ['ห้วงอวกาศ', 'Cosmic'],
};
const pick = (table, id, fallback) => table[id]?.[getLang() === 'en' ? 1 : 0] ?? fallback;
const presetName = id => pick(PRESET_NAMES, id, PRESETS[id]?.name ?? id);
const fxName = key => (FX_NAMES[key] || [key, key])[getLang() === 'en' ? 1 : 0];
const BG_COLORS = { green: GREEN, blue: '#0047bb' };

const $ = id => document.getElementById(id);
const app = $('app');
const stageFrame = $('stage-frame');
const stageWell = $('stage-well');

// ?dev shows the engine's experiment files and the hand-skeleton debug layer; the shipped app hides both
const DEV_UI = new URLSearchParams(location.search).has('dev');
const focusNames = { left: ['มือซ้าย', 'Left hand'], right: ['มือขวา', 'Right hand'], both: ['สองมือ', 'Both hands'] };
const focusParam = new URLSearchParams(location.search).get('focus');
const handStudy = Object.hasOwn(focusNames, focusParam);
let focusSide = handStudy ? focusParam : null;
let settings = loadSettings();
// A study link gets a clean stage for this tab only. Respect audio and power preferences.
if (handStudy) settings = mergeSettings({
  sound: settings.sound, performance: settings.performance,
  camera: { both: 'focusBoth', left: 'focusLeft', right: 'focusRight' }[focusParam] || 'auto',
  layers: { fallingNotes: false, handUnderGlow: false, handStyle: settings.layers.handStyle },
});
if (!DEV_UI) settings.layers.skeleton = false;   // a debug layer saved on, with its switch hidden, could not be turned off
const state = {
  ready: false, view: 'file', fixtureName: '', fileLabel: '', customExportName: '', uploadId: null, midiAnalysis: null, motion: null,
  time: 0, tMin: 0, tMax: 1, playing: false, liveNotesPlayed: 0, editorFor: null, bgImage: null, audioWaiting: false,
  clip: { enabled: false, start: 0, end: 0, leadIn: 1.5, leadOut: true, cleanNotes: true },
};
// kind: '' stays until replaced, 'busy' shows a spinner, 'ok' fades after 4 s, 'error' after 10 s (or on click)
let statusTimer = 0;
function status(text, kind = '') {
  const el = $('hud-status');
  clearTimeout(statusTimer);
  el.textContent = text || '';
  el.dataset.kind = text ? kind : '';
  const ttl = { ok: 4000, info: 4000, error: 10000 }[kind];
  if (text && ttl) statusTimer = setTimeout(() => { if (el.textContent === text) status(''); }, ttl);
}
$('hud-status').addEventListener('click', () => status(''));
// raw browser/server errors become a plain sentence the user can act on
function friendlyError(err) {
  const msg = String(err?.message || err || '');
  if (err?.name === 'TypeError' && /fetch|network|load failed/i.test(msg)) return t('err.offline');
  if (/Standard MIDI|MThd|MIDI file|midi/i.test(msg) && !/[฀-๿]/.test(msg)) return t('err.badMidi');
  if (/^HTTP 404|not found/i.test(msg)) return t('err.missing');
  if (/QuotaExceeded/i.test(msg)) return t('err.quota');
  return msg || t('err.unknown');
}
const fail = err => status(friendlyError(err), 'error');
function appConfirm({ title, message, confirmText = 'OK', cancelText = t('cancel'), danger = true } = {}) {
  return new Promise(resolve => {
    const dlg = $('confirm-dialog');
    $('confirm-title').textContent = title || '';
    $('confirm-message').textContent = message || '';
    $('confirm-cancel').textContent = cancelText;
    const okBtn = $('confirm-ok');
    okBtn.textContent = confirmText;
    okBtn.className = danger ? 'btn danger' : 'btn primary';
    const onBackdrop = e => { if (e.target === dlg) dlg.close('cancel'); };
    dlg.addEventListener('click', onBackdrop);
    dlg.addEventListener('close', () => {
      dlg.removeEventListener('click', onBackdrop);
      resolve(dlg.returnValue === 'ok');
    }, { once: true });
    dlg.showModal();
  });
}
function appRename({ value = '', title = t('song.renameTitle') } = {}) {
  return new Promise(resolve => {
    const dlg = $('rename-dialog');
    const inp = $('rename-input');
    const form = dlg.querySelector('form');
    $('rename-title').textContent = title;
    inp.value = value;
    const onCancel = () => dlg.close('cancel');
    const onBackdrop = e => { if (e.target === dlg) dlg.close('cancel'); };
    const onSubmit = e => { if (!inp.value.trim()) { e.preventDefault(); inp.focus(); } };
    $('rename-cancel').addEventListener('click', onCancel);
    dlg.addEventListener('click', onBackdrop);
    form.addEventListener('submit', onSubmit);
    dlg.addEventListener('close', () => {
      $('rename-cancel').removeEventListener('click', onCancel);
      dlg.removeEventListener('click', onBackdrop);
      form.removeEventListener('submit', onSubmit);
      const next = inp.value.trim();
      resolve(dlg.returnValue === 'ok' && next ? next : null);
    }, { once: true });
    dlg.showModal();
    requestAnimationFrame(() => { inp.focus(); inp.select(); });
  });
}

// ---------- sound ----------
let audioCtx = null, room = null, bankPromise = null, transport = null, liveInstrument = null, audioFor = null, audioPedal = null, audioAutoLevel = null, audioClipKey = '', recordTap = null;
function applySound() {
  const s = settings.sound;
  room?.setMix(s.reverb); room?.setTone(s.tone); room?.setVolume(s.volume);
  $('out-volume').textContent = Math.round(s.volume * 100) + '%';
  $('out-reverb').textContent = Math.round(s.reverb * 100) + '%';
}
async function ensureAudio() {
  // a failed open is not kept: the next press tries again (a server restart or network blip heals)
  bankPromise ??= SampleBank.open().catch(err => { bankPromise = null; throw err; });
  audioCtx ??= new AudioContext();
  if (audioCtx.state === 'suspended') await audioCtx.resume();
  if (!room) { room = createPianoRoom(audioCtx); applySound(); }
  const bank = await bankPromise;
  liveInstrument ??= new PianoInstrument(audioCtx, bank, room.input, { releaseSeconds: 0.42 });
  return bank;
}
// every start/stop bumps audioReq: a start that finishes loading after a newer pause or start does nothing
let audioReq = 0;
async function startAudio() {
  if (!settings.sound.piano || !state.motion?.notes?.length || +$('speed-select').value < 0.25) return false;
  const req = ++audioReq;
  const stale = () => req !== audioReq || !state.playing;
  state.audioWaiting = true;   // the stage clock waits for the sound so both start together
  try {
    const bank = await ensureAudio();
    if (stale()) return false;
    transport ??= new PianoTransport(audioCtx, bank, { destination: room.input, releaseSeconds: 0.42 });
    return await loadAndPlay(stale);
  } finally {
    if (req === audioReq) state.audioWaiting = false;
  }
}
// Clip export span: turns any baked full-song motion into a clean standalone highlight clip (no re-bake needed)
function activeClipSpan() {
  const c = state.clip;
  if (c?.enabled && state.motion && c.end > c.start + 0.1) {
    const clipStart = Math.max(state.tMin, Math.min(state.tMax - 0.15, c.start));
    const clipEnd = Math.max(clipStart + 0.15, Math.min(state.tMax, c.end));
    const leadIn = Math.max(0, Number(c.leadIn) || 0);
    const leadOut = c.leadOut ? 1.5 : 0;
    return {
      isClip: true, clipStart, clipEnd, leadIn, leadOut,
      playStart: clipStart - leadIn, playEnd: clipEnd + leadOut,
      cleanNotes: c.cleanNotes !== false,
    };
  }
  return {
    isClip: false, clipStart: state.tMin, clipEnd: state.tMax,
    leadIn: 0, leadOut: 0, playStart: state.tMin, playEnd: state.tMax, cleanNotes: false,
  };
}
function currentAudioClipKey() {
  const s = activeClipSpan();
  return s.isClip && s.cleanNotes ? `${s.clipStart.toFixed(3)}:${s.clipEnd.toFixed(3)}` : '';
}
// the song's notes for the piano: a note sounds while its finger holds the key (contact hold end), not to the MIDI note-off
function songAudioInput(span = null) {
  const sp = span || activeClipSpan();
  const lift = new Map((state.motion.contacts || []).map(c => [c.noteId, c.phases.hold[1]]));
  let rawNotes = state.motion.notes.map(n => ({
    id: n.id, t: n.on, dur: Math.max(0.02, (lift.get(n.id) ?? n.off) - n.on),
    pitch: n.pitch, channel: n.channel ?? 0, vel: Math.min(1, Math.max(0.02, n.velocity ?? 0.7)),
  }));
  let rawPedals = settings.sound.sustain ? (state.motion.pedals || []).map(p => ({ t: p.t, channel: p.channel ?? 0, value: p.value })) : [];
  if (sp.isClip && sp.cleanNotes) {
    rawNotes = rawNotes.filter(n => n.t >= sp.clipStart - 0.015 && n.t <= sp.clipEnd + 0.015);
    rawPedals = rawPedals.filter(p => p.t >= sp.clipStart - 0.015 && p.t <= sp.clipEnd + 0.02);
  }
  return {
    notes: settings.sound.autoLevel ? normalizeNoteVelocities(rawNotes) : rawNotes,
    pedals: rawPedals,
  };
}
// the song's (or active clip's) sound rendered faster than real time (same piano, room, tone and volume as playback)
// onProgress(0..1) while it renders; when cancelled() turns true it pauses for good and never resolves
async function renderSongAudio(rate = 48000, onProgress = null, cancelled = null, span = null) {
  const sp = span || activeClipSpan();
  const bank = await ensureAudio();
  const perf = compilePerformance(songAudioInput(sp));
  await bank.prepare(perf);
  const start = sp.playStart, end = sp.playEnd;
  const dur = Math.max(0.1, end - start);
  const length = Math.ceil((dur + 0.05) * rate);
  const ctx = new OfflineAudioContext(2, length, rate);
  const offlineRoom = createPianoRoom(ctx);
  const s = settings.sound;
  offlineRoom.setMix(s.reverb); offlineRoom.setTone(s.tone); offlineRoom.setVolume(s.volume);
  if (sp.isClip) {
    // Click-free concert tail fade over the last 0.40s of the clip outro
    const vol = Math.max(0, Math.min(1.5, s.volume));
    const fadeStart = Math.max(0.05, dur - 0.40);
    offlineRoom.output.gain.cancelScheduledValues(0);
    offlineRoom.output.gain.setValueAtTime(vol, 0);
    offlineRoom.output.gain.setValueAtTime(vol, fadeStart);
    offlineRoom.output.gain.linearRampToValueAtTime(0, dur);
  }
  const inst = new PianoInstrument(ctx, bank, offlineRoom.input, { releaseSeconds: 0.42, maxVoices: Infinity });
  for (const note of perf.notes) {
    if (note.soundEnd <= start) continue;
    if (sp.isClip && sp.cleanNotes && (note.t < sp.clipStart - 0.015 || note.t > sp.clipEnd + 0.015)) continue;
    if (note.t >= start) inst.scheduleNote(note, note.t - start, 1);
    else inst.scheduleNote(note, 0, 1, start - note.t);   // already sounding when the video starts
  }
  for (const e of perf.pedals) {
    if (e.t >= start && e.t <= end) inst.noise(e.down, e.t - start);
  }
  if (!onProgress) return ctx.startRendering();
  // no progress event: read its clock (it advances while rendering). Scheduled suspend() points made it ~2x slower.
  const spanSec = length / rate;
  const timer = setInterval(() => {
    onProgress(Math.min(1, ctx.currentTime / spanSec));
    if (cancelled?.()) { clearInterval(timer); ctx.suspend(Math.min(spanSec - 0.01, ctx.currentTime + 0.05)).catch(() => {}); }
  }, 250);
  return ctx.startRendering().finally(() => clearInterval(timer));
}
function encodeAudioBufferToWavBase64(buf) {
  const ch = Math.min(2, buf.numberOfChannels), len = buf.length, sr = buf.sampleRate;
  const dataBytes = len * ch * 2;
  const out = new ArrayBuffer(44 + dataBytes);
  const v = new DataView(out);
  const wStr = (off, s) => { for (let i = 0; i < s.length; i++) v.setUint8(off + i, s.charCodeAt(i)); };
  wStr(0, 'RIFF'); v.setUint32(4, 36 + dataBytes, true); wStr(8, 'WAVE');
  wStr(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, ch, true);
  v.setUint32(24, sr, true); v.setUint32(28, sr * ch * 2, true); v.setUint16(32, ch * 2, true); v.setUint16(34, 16, true);
  wStr(36, 'data'); v.setUint32(40, dataBytes, true);
  const chans = Array.from({ length: ch }, (_, c) => buf.getChannelData(c));
  let off = 44;
  for (let i = 0; i < len; i++) {
    for (let c = 0; c < ch; c++) {
      const s = Math.max(-1, Math.min(1, chans[c][i]));
      v.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      off += 2;
    }
  }
  const bytes = new Uint8Array(out);
  let bin = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  return btoa(bin);
}
async function renderClipAudioWavBase64(tStart, tEnd, rate = 44100) {
  const bank = await ensureAudio();
  const perf = compilePerformance(songAudioInput({ isClip: false }));
  await bank.prepare(perf);
  const dur = Math.max(0.2, tEnd - tStart);
  const length = Math.ceil((dur + 0.15) * rate);
  const ctx = new OfflineAudioContext(2, length, rate);
  const offlineRoom = createPianoRoom(ctx);
  const s = settings.sound;
  offlineRoom.setMix(s.reverb); offlineRoom.setTone(s.tone); offlineRoom.setVolume(s.volume);
  const inst = new PianoInstrument(ctx, bank, offlineRoom.input, { releaseSeconds: 0.42, maxVoices: Infinity });
  for (const note of perf.notes) {
    if (note.soundEnd <= tStart || note.t >= tEnd + 0.15) continue;
    if (note.t >= tStart) inst.scheduleNote(note, note.t - tStart, 1);
    else inst.scheduleNote(note, 0, 1, tStart - note.t);
  }
  for (const e of perf.pedals) if (e.t >= tStart && e.t < tEnd + 0.1) inst.noise(e.down, e.t - tStart);
  const rendered = await ctx.startRendering();
  return encodeAudioBufferToWavBase64(rendered);
}
async function loadAndPlay(stale) {
  const sustain = settings.sound.sustain;
  const autoLevel = !!settings.sound.autoLevel;
  const clipKey = currentAudioClipKey();
  if (audioFor !== state.motion || audioPedal !== sustain || audioAutoLevel !== autoLevel || audioClipKey !== clipKey) {
    status(t('loading.sound'), 'busy');
    await transport.load(songAudioInput());
    audioFor = state.motion; audioPedal = sustain; audioAutoLevel = autoLevel; audioClipKey = clipKey;
    status('');
  }
  if (stale()) return false;
  transport.setSpeed(+$('speed-select').value);
  transport.seek(state.time);   // may be negative: the rest-pose lead-in before the first note
  transport.play();
  return true;
}
function stopAudio() { audioReq++; state.audioWaiting = false; if (transport?.running) transport.pause(); }
async function recordAudioStream() {
  await ensureAudio();
  if (!recordTap) { recordTap = audioCtx.createMediaStreamDestination(); room.output.connect(recordTap); }
  return recordTap.stream;
}

// ---------- stage ----------
// a user drag/wheel on the stage takes the camera into 'custom' mode without overwriting the last chosen preset
const engine = await createStageEngine(stageFrame, {
  naturalLight: settings.performance.naturalLight,
  onCameraChange: (c, fromUser) => {
    if (fromUser) {
      liveCamCur = null;
      activeCamSlot = null;
      if (settings.camera !== 'custom') setCameraPreset('custom', false, true);
      syncCameraSlotUi();
    }
    syncCameraSliders(c);
  },
  onCameraReset: () => { activeCamSlot = null; setCameraPreset(lastCameraPreset); },
});
let autoCam = null;
let wristCam = null;
let povCam = null;
let videoZoom = 1;
let liveCamCur = null;
let lastCameraPreset = settings.camera && settings.camera !== 'custom' ? settings.camera : 'auto';
let preTopPreset = 'auto';
let activeCamSlot = null;
const stageAspect = () => engine.canvas.width / Math.max(1, engine.canvas.height);
const safeBottomMargin = () => (settings.export.aspect === '9:16' && settings.export.safeGuide !== false && state.view !== 'edit') ? 0.21 : 0;
function liveCameraGoal() {
  const up = !!settings.noteLayout.upright, bm = safeBottomMargin();
  if (vkb?.getState().focusRange) {
    const { lo, hi } = vkb.getPlayableRange();
    const xLo = engine.keyX('Key' + lo), xHi = engine.keyX('Key' + hi);
    if (Number.isFinite(xLo) && Number.isFinite(xHi)) {
      return focusCamera(Math.min(xLo, xHi), Math.max(xLo, xHi), stageAspect(), up, { bottomMargin: bm });
    }
  }
  return handsCamera(stageAspect(), up, bm);
}
// the video cameras (keytyr-camera.mjs) are set every frame from song time; the frame's own draw shows them
function applyVideoCamera(dt = 0) {
  const up = !!settings.noteLayout.upright, bm = safeBottomMargin(), aspect = stageAspect();
  if (settings.camera === 'auto' && state.view === 'live') {
    const goal = liveCameraGoal();
    const goalDist = Math.max(0.16, Math.min(5.0, goal.distance * videoZoom));
    if (dt <= 0 || !liveCamCur) {
      liveCamCur = { ...goal, distance: goalDist, target: [...goal.target] };
      return engine.setCameraState({ ...liveCamCur, roll: 0, overhead: false }, false);
    }
    const diff = Math.max(
      Math.abs(goal.target[0] - liveCamCur.target[0]),
      Math.abs(goal.target[1] - liveCamCur.target[1]),
      Math.abs(goal.target[2] - liveCamCur.target[2]),
      Math.abs(goalDist - liveCamCur.distance),
      Math.abs(goal.pitch - liveCamCur.pitch),
      Math.abs(goal.fov - liveCamCur.fov),
    );
    if (diff < 1e-4) return false;
    const a = 1 - Math.exp(-dt * 11);
    liveCamCur.target = liveCamCur.target.map((v, i) => v + (goal.target[i] - v) * a);
    liveCamCur.distance += (goalDist - liveCamCur.distance) * a;
    liveCamCur.pitch += (goal.pitch - liveCamCur.pitch) * a;
    liveCamCur.yaw += (goal.yaw - liveCamCur.yaw) * a;
    liveCamCur.fov += (goal.fov - liveCamCur.fov) * a;
    return engine.setCameraState({ ...liveCamCur, roll: 0, overhead: false }, false);
  }
  const sp = activeClipSpan();
  const camT = sp.isClip ? Math.min(sp.clipEnd, Math.max(sp.clipStart, state.time)) : state.time;
  if (settings.camera === 'pianistPov') {
    const povOpts = settings.pov || { motion: 1, fov: 56 };
    const c = (povCam && state.view === 'file')
      ? povCam.sample(camT, aspect, up, bm, povOpts)
      : pianistPovFallback(aspect, up, bm, povOpts);
    return engine.setCameraState({ ...c, distance: Math.max(0.16, Math.min(5.0, c.distance * videoZoom)), overhead: false }, false);
  }
  const focus = FOCUS_CAM_SIDES[settings.camera];
  if (focus && wristCam && state.view === 'file') {
    const c = wristCam(camT, aspect, focus);
    // Low three-quarter view reveals the arch without following the wrist vertically.
    if (focus !== 'both' && state.fixtureName?.startsWith('studio-n7-')) {
      c.pitch = .43;
      c.yaw = focus === 'left' ? 2.26 : -2.26;
      c.distance = Math.max(.42, c.distance);
      c.target[1] = .043;
    }
    const dist = Math.max(0.16, Math.min(5.0, c.distance * videoZoom));
    const target = [...c.target];
    if (bm > 0 && focus === 'both') target[2] += dist * Math.tan((c.fov * Math.PI / 180) / 2) * (bm * 1.45);
    return engine.setCameraState({ ...c, target, distance: dist, roll: 0, overhead: false }, false);
  }
  if (settings.camera === 'auto' || (focus && !wristCam)) {
    if (autoCam) {
      const c = autoCam.sample(camT, aspect, up, bm);
      return engine.setCameraState({ ...c, distance: Math.max(0.16, Math.min(5.0, c.distance * videoZoom)), roll: 0, overhead: false }, false);
    }
  }
  if (settings.camera === 'hands') {
    const c = handsCamera(aspect, up, bm);
    return engine.setCameraState({ ...c, distance: Math.max(0.16, Math.min(5.0, c.distance * videoZoom)), roll: 0, overhead: false }, false);
  }
  return false;
}

const fmt = s => { const v = Math.abs(s), m = Math.floor(v / 60); return `${s < 0 ? '-' : ''}${String(m).padStart(2, '0')}:${(v % 60).toFixed(1).padStart(4, '0')}`; };
function updateTime(info = null) {
  if (showJointAngles) updateJointAngles();
  $('timecode').textContent = `${fmt(state.time - state.tMin)} / ${fmt(state.tMax - state.tMin)}`;
  $('scrubber').value = state.time;
  if (info && typeof info.pedalDown === 'boolean') $('pedal-glow').classList.toggle('active', info.pedalDown && engine.getEffects().pedal);
}
function seekTo(time) {
  const sp = activeClipSpan();
  const lo = Math.min(state.tMin, sp.playStart);
  const hi = Math.max(state.tMax, sp.playEnd);
  state.time = Math.min(Math.max(time, lo), hi);
  applyVideoCamera();
  const info = engine.seek(state.time);
  updateTime(info);
  if (transport?.running) transport.seek(state.time);
  return info;
}
function layoutStage() {
  if (document.fullscreenElement === stageFrame) {
    engine.resize(stageFrame.clientWidth, stageFrame.clientHeight);
    if (applyVideoCamera()) engine.draw();
    return;
  }
  const W = stageWell.clientWidth, H = stageWell.clientHeight;
  if (!W || !H) return;
  const a = settings.export.aspect;
  const r = a === '16:9' ? 16 / 9 : a === '9:16' ? 9 / 16 : a === '1:1' ? 1 : null;
  let w = W, h = H;
  if (r) { if (W / H > r) w = Math.round(H * r); else h = Math.round(W / r); }
  stageFrame.style.width = `${w}px`; stageFrame.style.height = `${h}px`;
  stageFrame.classList.toggle('is-framed', w < W - 2 || h < H - 2);
  engine.resize(w, h);
  if (applyVideoCamera()) engine.draw();
  if (state.ready) syncExportControls();
}
new ResizeObserver(layoutStage).observe(stageWell);
document.addEventListener('fullscreenchange', layoutStage);

// ---------- settings -> engine ----------
const persist = () => { if (!handStudy) saveSettings(settings); };
const fxUndoStack = [];
const UNDO_LIMIT = 25;
let lastUndoKey = '', lastUndoAt = 0;
function captureVisualSnap() {
  return {
    preset: settings.preset,
    fx: settings.fx ? structuredClone(settings.fx) : null,
    mood: settings.mood,
    exposure: settings.exposure,
    lighting: structuredClone(settings.lighting),
    noteLayout: structuredClone(settings.noteLayout),
    background: structuredClone(settings.background),
  };
}
function syncUndoBtn() {
  const b = $('btn-fx-undo');
  if (b) b.disabled = fxUndoStack.length === 0;
}
function pushUndo(coalesceKey = '') {
  const now = performance.now();
  if (coalesceKey && coalesceKey === lastUndoKey && now - lastUndoAt < 550) {
    lastUndoAt = now;
    return;
  }
  fxUndoStack.push(captureVisualSnap());
  if (fxUndoStack.length > UNDO_LIMIT) fxUndoStack.shift();
  lastUndoKey = coalesceKey;
  lastUndoAt = now;
  syncUndoBtn();
}
function undoVisual() {
  const snap = fxUndoStack.pop();
  if (!snap) return;
  lastUndoKey = '';
  endAbCompare();
  manualColorTab = null;
  settings.preset = snap.preset;
  settings.fx = snap.fx;
  settings.mood = snap.mood;
  settings.exposure = snap.exposure;
  settings.lighting = snap.lighting;
  settings.noteLayout = snap.noteLayout;
  settings.background = snap.background;
  persist();
  setMood(settings.mood, false);
  engine.setExposure(settings.exposure);
  applyLighting();
  applyEffects();
  applyBackground();
  if (VIDEO_CAMS.includes(settings.camera)) { applyVideoCamera(); engine.draw(); syncCameraSliders(); }
  syncUndoBtn();
  status(t('fx.undone'), 'ok');
}
$('btn-fx-undo')?.addEventListener('click', undoVisual);
function applyLayers() {
  const live = state.view === 'live';
  const caseCamera = settings.camera === 'custom' ? lastCameraPreset : settings.camera;
  const showGrandCase = settings.layers.pianoModel !== 'minimal' && settings.layers.keys;
  const applying = engine.setLayers({
    ...settings.layers, pianoCase: showGrandCase, povArmSolid: caseCamera === 'pianistPov',
    hands: settings.layers.hands && !live,
    songNotes: !live,
    alphaBg: settings.background.mode === 'transparent',
  });
  stageFrame.classList.toggle('alpha-preview', settings.background.mode === 'transparent');
  syncLayerControls();
  syncHandReview();
  return applying?.catch(error => status(error.message, 'error'));
}
let backdropSpec = null;
function setBackdropSpec(spec) { backdropSpec = spec; engine.setBackdrop(spec); }
function applyBackground() {
  const b = settings.background;
  const adj = b.imageAdjust || { brightness: 0.55, blur: 4, saturation: 0.85, tintStrength: 0.25, tintColor: '#0a101a' };
  const spec = b.mode === 'green' || b.mode === 'blue' ? { color: BG_COLORS[b.mode] }
    : b.mode === 'color' ? { color: b.color }
    : b.mode === 'image' && state.bgImage ? { image: state.bgImage, adjust: adj } : null;
  setBackdropSpec(spec);
  document.querySelectorAll('[data-bg]').forEach(x => x.classList.toggle('active', x.dataset.bg === b.mode));
  $('bg-color-row').hidden = b.mode !== 'color';
  $('bg-color').value = b.color;
  const imgCtrl = $('bg-image-controls');
  if (imgCtrl) {
    imgCtrl.hidden = !(b.mode === 'image' && state.bgImage);
    $('sl-bg-bright').value = adj.brightness;
    $('out-bg-bright').textContent = `${Math.round(adj.brightness * 100)}%`;
    $('sl-bg-blur').value = adj.blur;
    $('out-bg-blur').textContent = `${adj.blur}px`;
    $('sl-bg-sat').value = adj.saturation;
    $('out-bg-sat').textContent = `${Math.round(adj.saturation * 100)}%`;
    $('sl-bg-tint').value = adj.tintStrength;
    $('out-bg-tint').textContent = `${Math.round(adj.tintStrength * 100)}%`;
    $('bg-tint-color').value = adj.tintColor || '#0a101a';
  }
  applyLayers();
}
function syncVkbColors() {
  if (!vkb) return;
  const fx = engine.getEffects();
  if (fx.theme === 'custom-gradient') {
    const stops = normalizeStops(fx.customStops);
    vkb.setHandColors(stops[0].color, stops[stops.length - 1].color);
    return;
  }
  const ramp = palettes[fx.theme];
  vkb.setHandColors(ramp?.[0] || fx.left, ramp?.[2] || fx.right);
}
function syncKeyLabels() {
  const nl = settings.noteLabels;
  const showCaps = state.view === 'live' && nl.liveKeycaps3d && vkb?.isOpen() && vkb?.getState().showLabels;
  const keycaps = showCaps ? vkb.getKeycapMap() : null;
  engine.setKeyLabels({ mode: nl.keyLabels, format: nl.format, keycaps, helperNotes: Boolean(showCaps) });
  vkb?.setNoteNameFn(p => formatNoteName(p, nl.format));
}
function syncNoteLabelControls() {
  const nl = settings.noteLabels;
  const anyOn = !!nl.barLabels || nl.keyLabels !== 'off';
  if ($('stage-note-labels')) {
    $('stage-note-labels').classList.toggle('active', anyOn);
    $('stage-note-labels').setAttribute('aria-pressed', String(anyOn));
  }
  if ($('chk-bar-labels')) $('chk-bar-labels').checked = !!nl.barLabels;
  if ($('chk-live-keycaps-3d')) $('chk-live-keycaps-3d').checked = nl.liveKeycaps3d !== false;
  document.querySelectorAll('[data-key-labels]').forEach(b => b.classList.toggle('active', b.dataset.keyLabels === nl.keyLabels));
  document.querySelectorAll('[data-label-format]').forEach(b => b.classList.toggle('active', b.dataset.labelFormat === nl.format));
}
function applyNoteLabels() {
  const nl = settings.noteLabels;
  engine.setEffects({ labels: !!nl.barLabels, labelFormat: nl.format });
  syncKeyLabels();
  syncNoteLabelControls();
  previewCtrl?.kick();
}
function applyEffects() {
  const base = settings.preset?.startsWith('my:')
    ? loadPresets().find(p => 'my:' + p.id === settings.preset)?.fx
    : presetOptions(settings.preset);
  // per-effect fine tuning is not in the preset tables: clear it so one look's tuning never leaks into the next
  const tuned = [...Object.values(FX_PARAMS).flat().map(([k]) => k), ...Object.values(MOTE_LINK)].filter(k => !(k in DEFAULTS));
  engine.setEffects({
    ...Object.fromEntries(tuned.map(k => [k, undefined])),
    ...presetOptions('recital'),
    ...(base || {}),
    ...(settings.fx || {}),
    ...settings.noteLayout,
    labels: !!settings.noteLabels.barLabels,
    labelFormat: settings.noteLabels.format,
  });
  syncEffectControls();
  syncLayoutControls();
  syncKeyLabels();
  syncNoteLabelControls();
  syncVkbColors();
}
// note layout: flat or standing, falling onto the keys or rising out of them
function syncLayoutControls() {
  document.querySelectorAll('[data-upright]').forEach(b => b.classList.toggle('active', (b.dataset.upright === (settings.noteLayout.followCamera ? 'auto' : settings.noteLayout.upright ? '1' : '0'))));
  document.querySelectorAll('[data-rise]').forEach(b => b.classList.toggle('active', (b.dataset.rise === '1') === !!settings.noteLayout.rise));
}
document.querySelectorAll('[data-upright]').forEach(b => {
  b.onclick = () => {
    pushUndo();
    settings.noteLayout.followCamera = b.dataset.upright === 'auto';
    settings.noteLayout.upright = b.dataset.upright === '1';
    persist();
    engine.setEffects({ ...settings.noteLayout });
    if (settings.noteLayout.upright && settings.camera === 'top') setCameraPreset('hands');
    else if (VIDEO_CAMS.includes(settings.camera)) { applyVideoCamera(); engine.draw(); syncCameraSliders(); }
    syncLayoutControls();
    previewCtrl?.kick();
  };
});
document.querySelectorAll('[data-rise]').forEach(b => {
  b.onclick = () => {
    pushUndo();
    settings.noteLayout.rise = b.dataset.rise === '1';
    persist();
    engine.setEffects({ rise: settings.noteLayout.rise });
    syncLayoutControls();
    previewCtrl?.kick();
  };
});
$('stage-note-labels').onclick = () => {
  const nl = settings.noteLabels;
  const anyOn = !!nl.barLabels || nl.keyLabels !== 'off';
  nl.barLabels = !anyOn;
  nl.keyLabels = anyOn ? 'off' : 'white';
  persist();
  applyNoteLabels();
};
$('chk-bar-labels').onchange = () => {
  settings.noteLabels.barLabels = $('chk-bar-labels').checked;
  persist();
  applyNoteLabels();
};
document.querySelectorAll('[data-key-labels]').forEach(b => {
  b.onclick = () => {
    settings.noteLabels.keyLabels = b.dataset.keyLabels;
    persist();
    applyNoteLabels();
  };
});
document.querySelectorAll('[data-label-format]').forEach(b => {
  b.onclick = () => {
    settings.noteLabels.format = b.dataset.labelFormat;
    persist();
    applyNoteLabels();
  };
});
$('chk-live-keycaps-3d').onchange = () => {
  settings.noteLabels.liveKeycaps3d = $('chk-live-keycaps-3d').checked;
  persist();
  applyNoteLabels();
};
function changeEffects(patch, undoKey = '') {
  if (undoKey !== false) pushUndo(undoKey);
  const prevTheme = engine.getEffects().theme;
  if ('theme' in patch) {
    manualColorTab = null;
    if (patch.theme !== prevTheme && !('colorHue' in patch) && !('colorSat' in patch)) {
      patch = { ...patch, colorHue: 0, colorSat: 1 };
    }
  }
  engine.setEffects(patch);
  settings.fx = engine.getEffects();
  persist();
  syncEffectControls();
  syncVkbColors();
}
function applyAll() {
  manualColorTab = null;
  setMood(settings.mood, false);
  engine.setExposure(settings.exposure);
  applyLighting();
  applyEffects();
  applyBackground();
  setCameraPreset(settings.camera, false);
  setCameraLocked(!!settings.cameraLocked, false, false);
  setAspect(settings.export.aspect, false);
  applySound();
  syncSoundControls();
  $('exp-audio').checked = settings.export.audio;
  if ($('exp-shutter-blur')) $('exp-shutter-blur').checked = !!settings.export.shutterBlur;
  syncExportControls();
  syncClipUi();
  syncCameraSlotUi();
  syncCameraButtons();
  applyPerformance();
}
function applyPerformance() {
  const { lowPower, naturalLight } = settings.performance;
  engine.setLowPower(lowPower, naturalLight);
  $('opt-natural').checked = naturalLight;
  document.querySelector('[data-light="dof"]').disabled = lowPower;
  const dofFocusInp = document.querySelector('[data-light="dofFocus"]');
  if (dofFocusInp) dofFocusInp.disabled = lowPower;
  const aoInp = document.querySelector('[data-light="ao"]');
  if (aoInp) aoInp.disabled = lowPower;
  $('opt-lowpower').checked = settings.performance.lowPower;
}
$('opt-natural').onchange = () => { settings.performance.naturalLight = $('opt-natural').checked; applyPerformance(); persist(); };
$('opt-lowpower').onchange = () => { settings.performance.lowPower = $('opt-lowpower').checked; applyPerformance(); persist(); };

// ---------- effects tab ----------
let previewCtrl = null, previewMode = 'iso', previewHovered = null;
let fxFilter = 'all', fxSearchQuery = '';
const fxOpenCats = new Set([0]);
const DEFAULT_CUSTOM_STOPS = [
  { color: '#4caeff', pos: 0 },
  { color: '#b86bff', pos: 0.5 },
  { color: '#ffc681', pos: 1 },
];
let manualColorTab = null;
let selectedStopIdx = 0;

function normalizeHex(raw) {
  let s = String(raw || '').trim();
  if (!s.startsWith('#')) s = '#' + s;
  if (/^#[0-9a-f]{3}$/i.test(s)) s = '#' + s[1] + s[1] + s[2] + s[2] + s[3] + s[3];
  return /^#[0-9a-f]{6}$/i.test(s) ? s.toLowerCase() : null;
}
function normalizeStops(raw) {
  const list = Array.isArray(raw) && raw.length >= 2 ? raw : DEFAULT_CUSTOM_STOPS;
  return list.slice(0, 5).map((s, i, arr) => ({
    color: normalizeHex(s?.color) || DEFAULT_CUSTOM_STOPS[Math.min(i, 2)].color,
    pos: Math.max(0, Math.min(1, Number.isFinite(Number(s?.pos)) ? Number(s.pos) : i / Math.max(1, arr.length - 1))),
  })).sort((a, b) => a.pos - b.pos);
}
function stopsToCss(raw) {
  const list = normalizeStops(raw);
  return `linear-gradient(90deg,${list.map(s => `${s.color} ${Math.round(s.pos * 100)}%`).join(',')})`;
}
function blendHex(a, b, f) {
  const ca = normalizeHex(a) || '#4caeff', cb = normalizeHex(b) || '#ffc681';
  const pa = parseInt(ca.slice(1), 16), pb = parseInt(cb.slice(1), 16);
  const mix = (va, vb) => Math.round(va + (vb - va) * f).toString(16).padStart(2, '0');
  return '#' + mix((pa >> 16) & 255, (pb >> 16) & 255) + mix((pa >> 8) & 255, (pb >> 8) & 255) + mix(pa & 255, pb & 255);
}
function interpolateStopsHex(stops, pos) {
  const list = normalizeStops(stops);
  const p = Math.max(0, Math.min(1, pos));
  if (p <= list[0].pos) return list[0].color;
  for (let i = 1; i < list.length; i++) {
    if (p <= list[i].pos || i === list.length - 1) {
      const a = list[i - 1], b = list[i], span = b.pos - a.pos;
      return blendHex(a.color, b.color, span > 0.001 ? Math.max(0, Math.min(1, (p - a.pos) / span)) : 1);
    }
  }
  return list[list.length - 1].color;
}
function hslToHex(hDeg, sPct, lPct) {
  const h = (((hDeg % 360) + 360) % 360) / 360, s = sPct / 100, l = lPct / 100;
  const f = n => {
    const k = (n + h * 12) % 12;
    const a = s * Math.min(l, 1 - l);
    return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))).toString(16).padStart(2, '0');
  };
  return '#' + f(0) + f(8) + f(4);
}
function randomHarmonyStops() {
  const h0 = Math.floor(Math.random() * 360);
  const spread = [48, 72, 115, 145][Math.floor(Math.random() * 4)] * (Math.random() < 0.5 ? 1 : -1);
  const four = Math.random() < 0.35;
  const count = four ? 4 : 3;
  return Array.from({ length: count }, (_, i) => ({
    color: hslToHex(h0 + spread * (i / (count - 1)) * 2, 74 + Math.random() * 22, 56 + (i % 2) * 14),
    pos: Number((i / (count - 1)).toFixed(2)),
  }));
}
const SPECIAL_THEMES = {   // drawn by falling-notes.mjs without a ramp
  rainbow: ['#ff4d4d', '#ffcf3d', '#4dff88', '#3dbbff', '#b45cff'],
  random: ['#ff5ca8', '#3dffd2', '#ffd23d', '#6b7bff', '#ff8a3d'],
  'rainbow flow': ['#b45cff', '#3dbbff', '#4dff88', '#ffcf3d', '#ff4d4d'],
};
const THEME_NAMES = { rainbow: ['สายรุ้ง', 'Rainbow'], random: ['สุ่มทุกโน้ต', 'Random'], 'rainbow flow': ['รุ้งไหล', 'Rainbow flow'],
  // the colour palettes showed their lowercase catalogue keys in both languages (2026-11-26)
  aurora: ['ออโรรา', 'Aurora'], 'amethyst gold': ['อเมทิสต์ทอง', 'Amethyst gold'], 'dynamic blue': ['ฟ้าสดใส', 'Dynamic blue'],
  ember: ['ถ่านไฟ', 'Ember'], 'jazz club': ['แจ๊สคลับ', 'Jazz club'], 'retro arcade': ['อาร์เคดย้อนยุค', 'Retro arcade'],
  'rose gold': ['โรสโกลด์', 'Rose gold'], sunset: ['ฟ้ายามเย็น', 'Sunset'], 'forest light': ['แสงในป่า', 'Forest light'] };
function themeSwatchCss(opt = {}) {
  if (opt.theme === 'custom-gradient') return stopsToCss(opt.customStops);
  const stops = palettes[opt.theme] || SPECIAL_THEMES[opt.theme];
  if (stops) return `linear-gradient(90deg,${stops.join(',')})`;
  return `linear-gradient(90deg,${opt.left || '#4caeff'},${opt.right || '#ffc681'})`;
}
function themeToStops(themeId) {
  const arr = palettes[themeId] || SPECIAL_THEMES[themeId];
  if (!arr?.length) return normalizeStops();
  return arr.slice(0, 5).map((color, i, a) => ({ color, pos: Number((i / Math.max(1, a.length - 1)).toFixed(2)) }));
}
const presetSwatch = id => themeSwatchCss(presetOptions(id));
function livePreviewLabel() {
  if (settings.preset?.startsWith('my:')) {
    const mine = loadPresets().find(p => 'my:' + p.id === settings.preset)?.name;
    return mine ? `${t('fx.preview.live')} · ${mine}` : t('fx.preview.live');
  }
  return `${t('fx.preview.live')} · ${presetName(settings.preset)}`;
}
function currentPreviewOpts() {
  return previewHovered ? previewHovered.getOpts(previewMode) : { ...engine.getEffects() };
}
function syncPreviewHeader() {
  const cap = $('fx-preview-cap'), card = $('fx-preview-card');
  if (!cap || !card) return;
  cap.textContent = previewHovered ? previewHovered.getName() : livePreviewLabel();
  card.classList.toggle('previewing', !!previewHovered);
}
function ensurePreview() {
  if (!$('fx-preview-box')) return;
  if (!previewCtrl) previewCtrl = createEffectPreview($('fx-preview-box'), currentPreviewOpts);
  else previewCtrl.kick();
  syncPreviewHeader();
}

const CURATED_PALETTES = ['aurora', 'amethyst gold', 'dynamic blue', 'ember', 'jazz club', 'retro arcade', 'rose gold', 'sunset', 'forest light'];
const FEATURED_PRESETS = ['recital', 'clean', 'butterfly', 'eclipse', 'ink', 'lotus', 'cinema', 'concert'];
const presetHost = $('preset-grid');
const presetMoreHost = $('preset-grid-more');
const allPresetIds = [...FEATURED_PRESETS.filter(id => id in PRESETS), ...Object.keys(PRESETS).filter(id => !FEATURED_PRESETS.includes(id))];
for (const id of allPresetIds) {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn preset-choice', textContent: presetName(id) });
  b.dataset.preset = id;
  b.style.setProperty('--swatch', presetSwatch(id));
  b.onclick = () => choosePreset(id);
  hoverPreview(b, () => presetOptions(id), () => presetName(id));
  (FEATURED_PRESETS.includes(id) || !presetMoreHost ? presetHost : presetMoreHost).appendChild(b);
}
if ($('more-presets-count') && presetMoreHost) $('more-presets-count').textContent = String(presetMoreHost.children.length);
const COLOR_KEYS = ['theme', 'colorMode', 'left', 'right', 'customStops', 'gradientMode', 'colorHue', 'colorSat'];
function pickColorKeep(fx) {
  const out = {};
  for (const k of COLOR_KEYS) if (fx && k in fx) out[k] = structuredClone(fx[k]);
  return out;
}
function choosePreset(id, { silent = false } = {}) {
  pushUndo();
  const keepColors = Boolean($('chk-keep-colors')?.checked);
  const kept = keepColors ? pickColorKeep(engine.getEffects()) : null;
  manualColorTab = null;
  settings.preset = id;
  settings.fx = null;
  applyEffects();
  if (kept) {
    engine.setEffects(kept);
    settings.fx = engine.getEffects();
    syncEffectControls();
    syncVkbColors();
  }
  persist();
  if (!silent && state.ready) status(t('presets.applied', { name: presetName(id) }), 'info');
}
function renderMyPresets() {
  const host = $('my-presets');
  host.innerHTML = '';
  const list = loadPresets();
  const cnt = $('my-presets-count');
  if (cnt) cnt.textContent = String(list.length);
  if (!list.length) { host.innerHTML = `<p class="empty-note">${t('presets.empty')}</p>`; return; }
  for (const p of list) {
    const row = Object.assign(document.createElement('div'), { className: 'my-preset' });
    const use = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn my-preset-use', textContent: p.name });
    use.dataset.preset = 'my:' + p.id;
    use.style.setProperty('--swatch', themeSwatchCss(p.fx));
    use.onclick = () => {
      pushUndo();
      const kept = $('chk-keep-colors')?.checked ? pickColorKeep(engine.getEffects()) : null;
      manualColorTab = null; settings.preset = 'my:' + p.id; settings.fx = null;
      applyEffects();
      if (kept) { engine.setEffects(kept); settings.fx = engine.getEffects(); syncEffectControls(); syncVkbColors(); }
      persist();
      status(t('presets.applied', { name: p.name }), 'info');
    };
    hoverPreview(use, () => ({ ...presetOptions('recital'), ...p.fx }), () => p.name);
    const icon = (title, path, fn) => {
      const b = Object.assign(document.createElement('button'), { type: 'button', className: 'btn icon', title });
      b.setAttribute('aria-label', `${title}: ${p.name}`);
      b.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
      b.onclick = fn;
      return b;
    };
    row.append(use,
      icon(t('presets.export'), 'M12 3v12M7 10l5 5 5-5M5 21h14', () => {
        const url = URL.createObjectURL(presetFile(p));
        download(url, `${p.name.replace(/[^\w฀-๿-]+/g, '_')}.keytyr.json`);
        setTimeout(() => URL.revokeObjectURL(url), 4000);
      }),
      icon(t('presets.delete'), 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3', () => {
        deletePreset(p.id);
        if (settings.preset === 'my:' + p.id) { settings.preset = 'recital'; persist(); }
        renderMyPresets(); syncEffectControls();
      }));
    host.appendChild(row);
  }
  syncEffectControls();
}
$('btn-preset-save').onclick = () => {
  const p = savePreset($('preset-name').value, engine.getEffects());
  $('preset-name').value = '';
  settings.preset = 'my:' + p.id; settings.fx = null; persist();
  renderMyPresets();
  status(t('saved', { name: p.name }), 'ok'); setTimeout(() => status(''), 2500);
};
$('preset-name').addEventListener('keydown', e => { if (e.key === 'Enter') $('btn-preset-save').click(); });
$('preset-import').onchange = async e => {
  const f = e.target.files?.[0];
  e.target.value = '';
  if (!f) return;
  try { const p = await importPresetFile(f); renderMyPresets(); status(t('saved', { name: p.name }), 'ok'); }
  catch (err) { fail(err); }
};

// Effect timeline (auto-switch presets by song time, backed by effect-timeline.mjs)
const tlPresetSel = $('tl-preset');
function rebuildTimelinePresetSelect() {
  if (!tlPresetSel) return;
  const cur = tlPresetSel.value || 'cinema';
  tlPresetSel.innerHTML = '';
  for (const id of allPresetIds) tlPresetSel.append(new Option(presetName(id), id));
  tlPresetSel.value = allPresetIds.includes(cur) ? cur : allPresetIds[0];
}
rebuildTimelinePresetSelect();
function renderEffectTimeline(fx = engine.getEffects()) {
  const listEl = $('fx-timeline-list'), cnt = $('fx-timeline-count'), chk = $('chk-timeline');
  if (!listEl || !cnt || !chk) return;
  const cues = Array.isArray(fx.timeline) ? fx.timeline : [];
  chk.checked = !!fx.timelineEnabled;
  cnt.textContent = String(cues.length);
  cnt.classList.toggle('zero', cues.length === 0 || !fx.timelineEnabled);
  listEl.innerHTML = '';
  if (!cues.length) {
    const p = Object.assign(document.createElement('p'), { className: 'empty-note', textContent: t('timeline.empty') });
    listEl.append(p);
    return;
  }
  cues.slice().sort((a, b) => a.start - b.start).forEach(cue => {
    const row = Object.assign(document.createElement('div'), { className: 'timeline-row' });
    const tm = Object.assign(document.createElement('span'), { className: 'timeline-row-time', textContent: `${cue.start.toFixed(1)}–${cue.end.toFixed(1)}s` });
    const nm = Object.assign(document.createElement('span'), { className: 'timeline-row-name', textContent: presetName(cue.preset) });
    const del = Object.assign(document.createElement('button'), { type: 'button', className: 'mini-pill icon danger-text', textContent: '×' });
    del.setAttribute('aria-label', t('presets.delete'));
    del.onclick = () => {
      const next = (engine.getEffects().timeline || []).filter(c => c !== cue);
      changeEffects({ timeline: next, timelineEnabled: next.length ? !!engine.getEffects().timelineEnabled : false });
    };
    row.append(tm, nm, del);
    listEl.append(row);
  });
}
$('chk-timeline')?.addEventListener('change', () => changeEffects({ timelineEnabled: $('chk-timeline').checked }));
$('btn-tl-now')?.addEventListener('click', () => {
  const s = Math.max(0, Math.round(state.time * 2) / 2);
  $('tl-start').value = String(s);
  $('tl-end').value = String(Math.round(Math.min(Math.max(s + 10, state.tMax), s + 15) * 2) / 2);
});
$('btn-tl-add')?.addEventListener('click', () => {
  try {
    const cur = Array.isArray(engine.getEffects().timeline) ? engine.getEffects().timeline : [];
    const cue = createCue($('tl-start').value, $('tl-end').value, tlPresetSel.value, cur);
    const next = [...cur, cue].sort((a, b) => a.start - b.start);
    changeEffects({ timeline: next, timelineEnabled: true });
    $('tl-start').value = String(cue.end);
    $('tl-end').value = String(cue.end + 10);
  } catch (err) {
    status(err.message, 'error');
  }
});

const paletteHost = $('note-palettes');
for (const theme of [...Object.keys(SPECIAL_THEMES), ...CURATED_PALETTES.filter(k => k in palettes)]) {
  const button = document.createElement('button');
  button.type = 'button';
  button.dataset.theme = theme;
  button.className = 'palette-choice';
  const stops = palettes[theme] || SPECIAL_THEMES[theme];
  button.style.setProperty('--swatch', 'linear-gradient(90deg,' + stops.join(',') + ')');
  button.textContent = THEME_NAMES[theme] ? pick(THEME_NAMES, theme, theme) : theme;
  button.onclick = () => changeEffects({ theme });
  hoverPreview(button, () => ({ ...previewBase(), theme }), () => button.textContent);
  paletteHost.append(button);
}

const paletteFromSel = $('grad-from-palette');
function rebuildPaletteFromSelect() {
  if (!paletteFromSel) return;
  paletteFromSel.innerHTML = '';
  paletteFromSel.append(new Option(t('grad.fromPalettePlaceholder'), ''));
  for (const id of [...Object.keys(SPECIAL_THEMES), ...CURATED_PALETTES.filter(k => k in palettes)]) {
    const label = THEME_NAMES[id] ? pick(THEME_NAMES, id, id) : id.replace(/\b\w/g, c => c.toUpperCase());
    paletteFromSel.append(new Option(label, id));
  }
}
rebuildPaletteFromSelect();
paletteFromSel.onchange = () => {
  const id = paletteFromSel.value;
  paletteFromSel.value = '';
  if (!id) return;
  selectedStopIdx = 0;
  changeEffects({ theme: 'custom-gradient', customStops: themeToStops(id) });
};
$('btn-palette-remix').onclick = () => {
  const fx = engine.getEffects();
  if (!palettes[fx.theme] && !SPECIAL_THEMES[fx.theme]) return;
  selectedStopIdx = 0;
  changeEffects({ theme: 'custom-gradient', customStops: themeToStops(fx.theme) });
};

function commitStops(list, activeRef = null) {
  const prepared = list.slice(0, 5).map((s, i) => ({
    color: normalizeHex(s.color) || DEFAULT_CUSTOM_STOPS[Math.min(i, 2)].color,
    pos: Math.max(0, Math.min(1, Math.round((Number(s.pos) || 0) * 100) / 100)),
    _active: s === activeRef,
  })).sort((a, b) => a.pos - b.pos);
  if (activeRef) {
    const idx = prepared.findIndex(s => s._active);
    if (idx >= 0) selectedStopIdx = idx;
  }
  const clean = prepared.map(({ color, pos }) => ({ color, pos }));
  selectedStopIdx = Math.max(0, Math.min(selectedStopIdx, clean.length - 1));
  changeEffects({ theme: 'custom-gradient', customStops: clean }, 'grad:stops');
}

for (const tabBtn of document.querySelectorAll('[data-color-tab]')) {
  tabBtn.onclick = () => {
    manualColorTab = tabBtn.dataset.colorTab;
    syncEffectControls();
  };
}
$('btn-apply-hands')?.addEventListener('click', () => changeEffects({ theme: 'custom', colorMode: $('chk-color-fingers')?.checked ? 'fingers' : 'hands' }));
$('btn-apply-grad')?.addEventListener('click', () => changeEffects({ theme: 'custom-gradient' }));
$('chk-color-fingers')?.addEventListener('change', () => {
  changeEffects({ theme: 'custom', colorMode: $('chk-color-fingers').checked ? 'fingers' : 'hands' });
});

$('btn-swap-hands').onclick = () => {
  const fx = engine.getEffects();
  changeEffects({ theme: 'custom', colorMode: 'hands', left: fx.right || '#ffc681', right: fx.left || '#4caeff' });
};
$('btn-hands-to-grad').onclick = () => {
  const fx = engine.getEffects();
  const l = normalizeHex(fx.left) || '#4caeff', r = normalizeHex(fx.right) || '#ffc681';
  selectedStopIdx = 0;
  changeEffects({
    theme: 'custom-gradient',
    customStops: [{ color: l, pos: 0 }, { color: blendHex(l, r, 0.5), pos: 0.5 }, { color: r, pos: 1 }],
  });
};

for (const modeBtn of document.querySelectorAll('[data-grad-mode]')) {
  const mode = modeBtn.dataset.gradMode;
  modeBtn.onclick = () => changeEffects({ theme: 'custom-gradient', gradientMode: mode });
  hoverPreview(modeBtn, () => ({ ...previewBase(), theme: 'custom-gradient', gradientMode: mode }), () => modeBtn.textContent);
}

const gradBar = $('grad-bar');
let gradDragId = null;
function stopPosFromPointer(e) {
  const rect = $('grad-stops').getBoundingClientRect();
  return Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
}
gradBar.addEventListener('pointerdown', e => {
  const fx = engine.getEffects();
  const stops = normalizeStops(fx.customStops);
  const pin = e.target.closest('.grad-stop');
  gradDragId = e.pointerId;
  gradBar.setPointerCapture(e.pointerId);
  if (pin) {
    selectedStopIdx = Math.max(0, Math.min(Number(pin.dataset.stopIdx) || 0, stops.length - 1));
    syncGradientControls(fx);
  } else if (stops.length < 5) {
    const pos = Math.round(stopPosFromPointer(e) * 100) / 100;
    const next = { color: interpolateStopsHex(stops, pos), pos };
    commitStops([...stops, next], next);
  }
});
gradBar.addEventListener('pointermove', e => {
  if (gradDragId !== e.pointerId) return;
  const stops = normalizeStops(engine.getEffects().customStops);
  const active = stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))];
  if (!active) return;
  active.pos = Math.round(stopPosFromPointer(e) * 100) / 100;
  commitStops(stops, active);
});
function endGradDrag(e) {
  if (gradDragId !== e.pointerId) return;
  gradDragId = null;
  if (gradBar.hasPointerCapture(e.pointerId)) gradBar.releasePointerCapture(e.pointerId);
  syncGradientControls(engine.getEffects());
}
gradBar.addEventListener('pointerup', endGradDrag);
gradBar.addEventListener('pointercancel', endGradDrag);

$('grad-stop-color').oninput = () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  const active = stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))];
  if (!active) return;
  active.color = $('grad-stop-color').value;
  $('grad-stop-hex').classList.remove('invalid');
  commitStops(stops, active);
};
$('grad-stop-pos').oninput = () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  const active = stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))];
  if (!active) return;
  active.pos = Math.round(+$('grad-stop-pos').value) / 100;
  commitStops(stops, active);
};
$('btn-grad-add').onclick = () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  if (stops.length >= 5) return;
  let bestIdx = 0, bestGap = -1;
  for (let i = 0; i < stops.length - 1; i++) {
    const gap = stops[i + 1].pos - stops[i].pos;
    if (gap > bestGap) { bestGap = gap; bestIdx = i; }
  }
  const a = stops[bestIdx], b = stops[bestIdx + 1];
  const pos = Number(((a.pos + b.pos) / 2).toFixed(2));
  const next = { color: blendHex(a.color, b.color, 0.5), pos };
  commitStops([...stops, next], next);
};
$('btn-grad-remove').onclick = () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  if (stops.length <= 2) return;
  const rmIdx = Math.max(0, Math.min(selectedStopIdx, stops.length - 1));
  stops.splice(rmIdx, 1);
  selectedStopIdx = Math.max(0, Math.min(rmIdx, stops.length - 1));
  commitStops(stops, stops[selectedStopIdx]);
};
$('btn-grad-reverse').onclick = () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  const active = stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))];
  const flipped = stops.map(s => ({ ...s, pos: Number((1 - s.pos).toFixed(2)), _orig: s === active }));
  flipped.sort((a, b) => a.pos - b.pos);
  selectedStopIdx = Math.max(0, flipped.findIndex(s => s._orig));
  changeEffects({ theme: 'custom-gradient', customStops: flipped.map(({ color, pos }) => ({ color, pos })) });
};
$('btn-grad-random').onclick = () => {
  selectedStopIdx = 0;
  changeEffects({ theme: 'custom-gradient', customStops: randomHarmonyStops() });
};
// note look: 9 primary styles (including gems/bronze/flux used by built-in presets) + 6 curated studio materials
const NOTE_STYLES = {
  glass: ['แก้วใส', 'Glass'], glow: ['เรืองแสง', 'Glow'], flat: ['เรียบด้าน', 'Flat'],
  outline: ['เส้นขอบ', 'Outline'], gradient: ['ไล่เฉดสี', 'Gradient'], satin: ['ซาตินหรู', 'Satin'],
  gems: ['อัญมณี', 'Gems'], bronze: ['บรอนซ์', 'Bronze'], flux: ['คลื่นพลัง', 'Flux'],
};
const NOTE_STYLES_MORE = {
  crystal: ['คริสตัล', 'Crystal'], copper: ['ทองแดง', 'Copper'], obsidian: ['ออบซิเดียน', 'Obsidian'],
  'ornate embossed': ['ลายนูนหรู', 'Ornate'], mystical: ['ประกายเวท', 'Mystical'], lumen: ['ลูเมนใส', 'Lumen'],
};
const styleHost = $('note-styles');
const styleMoreHost = $('note-styles-more');
for (const [map, host] of [[NOTE_STYLES, styleHost], [NOTE_STYLES_MORE, styleMoreHost]]) {
  if (!host) continue;
  for (const style of Object.keys(map)) {
    if (host === styleMoreHost && !materials.includes(style)) continue;
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn' });
    b.dataset.noteStyle = style;
    b.onclick = () => changeEffects({ noteStyle: style });
    hoverPreview(b, () => ({ ...previewBase(), noteStyle: style }), () => b.textContent);
    host.append(b);
  }
}
if ($('more-styles-count') && styleMoreHost) $('more-styles-count').textContent = String(styleMoreHost.children.length);
const SURFACE_CHOICES = {
  None: ['ไม่มี (เรียบ)', 'None (smooth)'],
  'Glass Bumpy': ['กระจกลอน', 'Frosted Glass'],
  'Metal Rough': ['โลหะปัดเงา', 'Brushed Metal'],
  'Light Trails': ['เส้นแสงพุ่ง', 'Light Streaks'],
  'Carbon Weave': ['ลายคาร์บอน', 'Carbon Weave'],
  Water: ['ระลอกคลื่นน้ำ', 'Water Ripples'],
};
const surfaceSel = $('note-surface');
for (const name of Object.keys(SURFACE_CHOICES)) {
  if (textures.includes(name)) surfaceSel.append(new Option(pick(SURFACE_CHOICES, name, name), name));
}
surfaceSel.onchange = () => {
  const cur = engine.getEffects().textureMix;
  changeEffects({ surface: surfaceSel.value, textureMix: surfaceSel.value === 'None' ? 0 : (cur > 0.05 ? cur : 0.78) });
};
const fxHost = $('fx-list');
const newEffects = new Set(['wings','orbit','brush','lotus']);
const FX_SECTIONS = [
  ['โน้ตและแสงคีย์', 'Notes & key light', 'keylight neon tail velocity reflections pedal'],
  ['ทำนองและคอร์ด', 'Melody & chords', 'brush orbit arcs constellation strings spectrum'],
  ['จังหวะกด', 'Key strikes', 'wings lotus ripples shockwave electric flame pillars'],
  ['เส้นสายและละออง', 'Trails & particles', 'ribbons comets sparks motes fireworks fountain cascade'],
  ['ฉากและบรรยากาศ', 'Atmosphere', 'blackhole stars aurora nebula mist curlSmoke ambientRings'],
  ['เวทีและเลนส์', 'Stage & lens', 'stageLights bloom film'],
];
// Fireflies (motes bursting at the key) and Dissolve (the note sheds light while held) are one card, "Light motes"
// (user 2026-11-26: the same kind of effect). The engine keeps both options; the card's style choice sets them, so
// saved looks and presets that use either still work.
const MOTE_STYLES = {
  fireflies: [['หิ่งห้อยรอบคีย์', 'Fireflies at the key'], { fireflies: true, dissolve: false }],
  dust: [['โน้ตสลายเป็นฝุ่นแสง', 'Note dissolves to dust'], { fireflies: false, dissolve: true, debrisStyle: 'dust' }],
  crystal: [['โน้ตสลายเป็นคริสตัล', 'Note dissolves to crystals'], { fireflies: false, dissolve: true, debrisStyle: 'crystal' }],
  ash: [['โน้ตสลายเป็นเถ้าแสง', 'Note dissolves to ash'], { fireflies: false, dissolve: true, debrisStyle: 'ash' }],
  both: [['หิ่งห้อย + คริสตัล', 'Fireflies + crystals'], { fireflies: true, dissolve: true, debrisStyle: 'crystal' }],
};
const MOTE_LINK = { moteCount: 'dissolveCount', moteSize: 'dissolveSize', moteSpread: 'dissolveSpread', firefliesGain: 'dissolveGain' };   // one slider sets both
let moteStyle = 'fireflies';
const moteStyleOf = fx => fx.fireflies && fx.dissolve ? 'both'
  : fx.dissolve ? (MOTE_STYLES[fx.debrisStyle] ? fx.debrisStyle : 'crystal') : fx.fireflies ? 'fireflies' : moteStyle;
const keyModes = {
  both: [['วาบแล้วเรืองค้าง','Flash and hold'], {flare:true, hold:true}],
  flash: [['วาบตอนกด','Flash on strike'], {flare:true, hold:false}],
  sustain: [['เรืองตอนค้าง','Glow while held'], {flare:false, hold:true}],
};
let keyMode = 'both';
const fxOn = (fx, key) => key === 'keylight' ? !!(fx.flare || fx.hold) : key === 'motes' ? !!(fx.fireflies || fx.dissolve) : !!fx[key];
const fxTurnOn = key => key === 'keylight' ? keyModes[keyMode][1] : key === 'motes' ? MOTE_STYLES[moteStyle][1] : { [key]: true };
const FX_PARAMS = {
  wings: [
    ['wingsGain',['ความสว่าง','Brightness'],0,2.5,.05,1.15],
    ['wingsSize',['ขนาดปีก','Wingspan'],.4,2,.05,1],
    ['wingsLift',['ระยะลอย','Flight height'],.3,2,.05,1],
    ['wingsSpeed',['ความถี่กระพือ','Wing beats'],.5,5,.1,2.4],
    ['wingsWidth',['ความหนาเส้น','Stroke width'],.5,3,.05,1.35,'curveWidth'],
  ],
  orbit: [
    ['orbitGain',['ความสว่าง','Brightness'],0,2.5,.05,1.15],
    ['orbitSize',['รัศมี','Radius'],.4,2.5,.05,1],
    ['orbitSpeed',['ความเร็วหมุน','Spin rate'],.1,2.5,.05,.85],
    ['orbitWidth',['ความหนาวง','Ring width'],.5,3,.05,1.35,'curveWidth'],
  ],
  brush: [
    ['brushGain',['ความสว่าง','Brightness'],0,2.5,.05,1.15],
    ['brushLife',['ระยะเวลาค้าง','Ink lifetime'],.4,3,.05,1.65],
    ['brushHeight',['ความโค้ง','Arch height'],.2,2,.05,1],
    ['brushWidth',['ขนาดพู่กัน','Brush size'],.4,3,.05,1.35,'curveWidth'],
  ],
  velocity: [['velocityDepth',['ความต่างเบา–หนัก','Dynamic range'],0,1,.05,.6]],
  pedal: [['pedalGain',['ความเข้มขอบภาพ','Edge glow'],0,1,.05,1]],
  neon: [
    ['coreGain', ['ความสว่างแกนใน', 'Core fill'], 0, 1.2, 0.05, 0.55],
  ],
  tail: [
    ['tailFade', ['หางจางยาว', 'Tail length'], 0.1, 1.4, 0.05, 0.55],
  ],
  bloom: [
    ['bloomGain', ['ความเข้มแสงฟุ้ง', 'Glow gain'], 0, 2.0, 0.05, 0.38],
    ['bloomRadius', ['รัศมีแสงฟุ้ง', 'Glow radius'], 0.5, 4.5, 0.1, 1.5],
    ['bloomThreshold', ['ขีดเริ่มฟุ้ง (ต่ำ = ฟุ้งง่าย)', 'Threshold (lower = more)'], 0.3, 1.4, 0.05, 0.85],
  ],
  reflections: [
    ['reflectionLightGain', ['ความเข้มแสงสะท้อนโน้ต', 'Note-light strength'], 0, 2.2, 0.05, 1],
    ['reflectionRange', ['ระยะกระจายแสง', 'Light spread'], 0.1, 0.6, 0.02, 0.25],
  ],
  keylight: [
    ['flashLife',['ระยะเวลาวาบ','Flash duration'],.08,.8,.02,.32],
    ['holdGain',['ความสว่างตอนค้าง','Sustain brightness'],0,2.5,.05,1],
    ['lineGain', ['ความสว่างขอบคีย์', 'Impact brightness'], 0, 2.2, 0.05, 0.65],
    ['lineSpread', ['ความกว้างรัศมีขอบ', 'Glow spread'], 0.5, 3.0, 0.05, 1.35],
  ],
  electric: [
    ['electricGain', ['ความแรงประกายไฟฟ้า', 'Electric intensity'], 0.2, 2.5, 0.05, 1],
  ],
  flame: [
    ['flameGain', ['ความสว่างเปลว', 'Flame brightness'], 0.2, 2.2, 0.05, 1],
    ['flameHeight', ['ความสูงเปลว', 'Flame height'], 0.3, 2.5, 0.05, 1],
    ['flameSpeed', ['ความเร็วเปลว', 'Flame speed'], 0.3, 2.5, 0.05, 1],
  ],
  sparks: [
    ['sparkSpread', ['การกระจายตัว', 'Spread'], 0.3, 2.5, 0.05, 1],
    ['sparkCount', ['ความหนาแน่น', 'Density'], 0.3, 2.5, 0.1, 1],
    ['sparkSize', ['ขนาดเม็ดไฟ', 'Spark size'], 0.4, 2.2, 0.05, 1],
    ['sparkLift', ['แรงดีดพุ่ง', 'Upward bounce'], 0.2, 2.5, 0.05, 1],
    ['sparksGain', ['ความสว่าง', 'Brightness'], 0, 2.5, 0.05, 1],
  ],
  ripples: [
    ['ripplesGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['ripplesReach', ['ระยะคลื่นแผ่', 'Reach'], 0.4, 2.2, 0.05, 1],
    ['ripplesWidth', ['ความหนาเส้นคลื่น', 'Wave thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  ribbons: [
    ['ribbonsGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['trailLength', ['ความยาวริบบิ้น', 'Ribbon length'], 0.2, 1.4, 0.02, 0.58],
    ['trailLife', ['ค้างอยู่นาน', 'Linger'], 0.8, 4.5, 0.1, 2.4],
    ['swayAmount', ['ความพลิ้วไหว', 'Wave sway'], 0, 2.5, 0.05, 1],
    ['ribbonsWidth', ['ความกว้างริบบิ้น', 'Ribbon width'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  spectrum: [
    ['spectrumGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['waveHeight', ['ความสูงคลื่นเสียง', 'Wave height'], 0.3, 2.5, 0.05, 1],
    ['spectrumWidth', ['ความหนาเส้นคลื่น', 'Wave thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  arcs: [
    ['arcsGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['arcsHeight', ['ความสูงโค้ง', 'Arch height'], 0.3, 2.2, 0.05, 1],
    ['arcsWidth', ['ความหนาเส้น', 'Line thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  lotus: [
    ['lotusPetals',['จำนวนกลีบ','Petal count'],3,9,1,5],
    ['lotusGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['lotusSize', ['ขนาดดอก', 'Flower size'], 0.5, 2.2, 0.05, 1],
    ['lotusWidth', ['ความหนาเส้น', 'Line thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  strings: [
    ['stringsGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['stringsLength', ['ความยาวสาย', 'String length'], 0.5, 2.2, 0.05, 1],
    ['stringsWobble', ['แรงสั่น', 'Vibration'], 0, 2.5, 0.05, 1],
    ['stringsWidth', ['ความหนาสาย', 'String thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  comets: [
    ['cometsGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['cometsLength', ['ความยาวหาง', 'Tail length'], 0.5, 2.2, 0.05, 1],
    ['cometsWidth', ['ขนาดหัวดาวหาง', 'Head size'], 0.5, 3, 0.05, 1],
  ],
  pillars: [
    ['pillarsGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['pillarsHeight', ['ความสูงเสา', 'Pillar height'], 0.5, 2.2, 0.05, 1],
    ['pillarsThreshold', ['แรงกดขั้นต่ำ', 'Min touch'], 15, 115, 1, 62],
    ['pillarsWidth', ['ความกว้างเสา', 'Pillar width'], 0.5, 3, 0.05, 1],
  ],
  shockwave: [
    ['shockwaveGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['shockwaveSize', ['ระยะแผ่', 'Reach'], 0.4, 2.2, 0.05, 1],
    ['shockwaveMin', ['เกิดเมื่อกดพร้อมกันกี่โน้ต', 'Notes struck together'], 2, 6, 1, 3],
    ['shockwaveWidth', ['ความหนาเส้น', 'Line thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  constellation: [
    ['constellationGain', ['ความเข้ม', 'Strength'], 0, 2.5, 0.05, 1],
    ['constellationReach', ['ดาวค้างอยู่นาน', 'Stars linger'], 0.4, 3.0, 0.1, 1.4],
    ['constellationSize', ['ขนาดดาว', 'Star size'], 0.5, 2.5, 0.05, 1],
    ['constellationWidth', ['ความหนาเส้นเชื่อม', 'Line thickness'], 0.5, 3, 0.05, 1.35, 'curveWidth'],
  ],
  fireworks: [
    ['fireworksCount', ['จำนวนลูก', 'Density'], 0.3, 2.5, 0.1, 1],
    ['fireworksSpread', ['ระยะแตกกระจาย', 'Burst size'], 0.3, 2.5, 0.05, 1],
    ['fireworksSize', ['ขนาดประกาย', 'Spark size'], 0.4, 2.2, 0.05, 1],
    ['fireworksGain', ['ความสว่าง', 'Brightness'], 0, 2.5, 0.05, 1],
  ],
  fountain: [
    ['fountainCount', ['ความหนาแน่น', 'Density'], 0.3, 2.5, 0.1, 1],
    ['fountainLift', ['ความสูงพุ่ง', 'Height'], 0.3, 2.5, 0.05, 1],
    ['fountainSize', ['ขนาดละออง', 'Droplet size'], 0.4, 2.2, 0.05, 1],
    ['fountainGain', ['ความสว่าง', 'Brightness'], 0, 2.5, 0.05, 1],
  ],
  cascade: [
    ['cascadeCount', ['ความหนาแน่น', 'Density'], 0.3, 2.5, 0.1, 1],
    ['cascadeSpread', ['การกระจายตัว', 'Spread'], 0.3, 2.5, 0.05, 1],
    ['cascadeSize', ['ขนาดละออง', 'Droplet size'], 0.4, 2.2, 0.05, 1],
    ['cascadeGain', ['ความสว่าง', 'Brightness'], 0, 2.5, 0.05, 1],
  ],
  curlSmoke: [
    ['smokeDensity', ['ความทึบควัน', 'Smoke density'], 0.2, 2, 0.05, 1],
    ['smokeTurbulence', ['แรงปั่นม้วน', 'Turbulence'], 0.2, 2.5, 0.05, 1],
    ['smokeRise', ['ความเร็วลอยตัว', 'Rise speed'], 0.2, 2.5, 0.05, 1],
  ],
  motes: [
    ['moteCount', ['ปริมาณ', 'Amount'], 0.3, 2.5, 0.1, 1],
    ['moteSize', ['ขนาด', 'Size'], 0.4, 2.2, 0.05, 1],
    ['moteSpread', ['การกระจายตัว', 'Spread'], 0.3, 2.5, 0.05, 1],
    ['firefliesGain', ['ความสว่าง', 'Brightness'], 0, 2.5, 0.05, 1],
  ],
  mist: [
    ['mistGain', ['ความหนาหมอก', 'Mist thickness'], 0.1, 2.5, 0.05, 1],
    ['mistSpread', ['ขอบเขตการฟุ้ง', 'Mist spread'], 0.3, 2.5, 0.05, 1],
  ],
  aurora: [
    ['auroraGain', ['ความสว่างม่านแสง', 'Aurora brightness'], 0.2, 2.2, 0.05, 1],
  ],
  nebula: [
    ['backgroundGain', ['ความสว่างฉากเนบิวลา', 'Nebula brightness'], 0.05, 1.2, 0.05, 0.35],
  ],
  stars: [
    ['starsGain', ['ความสว่างฝุ่นดาว', 'Star brightness'], 0.2, 2.5, 0.05, 1],
  ],
  ambientRings: [
    ['ringsGain', ['ความสว่างวงแสง', 'Ring brightness'], 0.2, 2.5, 0.05, 1],
  ],
  blackhole: [
    ['blackholeSize', ['ขนาดหลุมดำ', 'Size'], 0.6, 1.8, 0.05, 1],
    ['blackholeTint', ['ผสมสีตามโน้ต', 'Match note colour'], 0, 1, 0.05, 0.45],
    ['blackholeGain', ['ความสว่าง', 'Brightness'], 0.4, 2.0, 0.05, 1],
  ],
  stageLights: [
    ['beamGain', ['ความสว่างไฟ', 'Beam brightness'], 0.2, 2.5, 0.05, 1],
    ['beamFollow', ['ไฟหันตามโน้ต', 'Follow the notes'], 0, 1, 0.05, 0.6],
    ['beamHaze', ['ควันในลำแสง', 'Haze in the beams'], 0, 2, 0.05, 1],
  ],
  film: [
    ['filmGrain', ['เกรนฟิล์ม', 'Film grain'], 0, 2.5, 0.05, 1],
    ['filmLeak', ['แสงรั่วตามเพลง', 'Light leaks'], 0, 2, 0.05, 1],
    ['filmHalation', ['แสงแดงรอบจุดสว่าง', 'Halation'], 0, 2, 0.05, 1],
    ['filmVignette', ['ขอบภาพมืด', 'Vignette'], 0, 2, 0.05, 1],
    ['filmBars', ['แถบดำบนล่าง 2.39:1', 'Cinema bars 2.39:1'], 0, 1, 0.05, 0],
  ],
};
const FX_STYLE_SELECTS = {
  ribbons: { key: 'ribbonStyle', def: 'silk', opts: { silk: ['เส้นไหมพริ้ว', 'Silk'], braid: ['เกลียวคู่', 'Braid'], stream: ['สายน้ำ 3 เส้น', 'Stream'] } },
  spectrum: { key: 'waveStyle', def: 'silk', opts: { silk: ['คลื่นนุ่ม', 'Silk'], echo: ['คลื่นซ้อน 3 ชั้น', 'Echo'], pulse: ['ชีพจร', 'Pulse'] } },
};
const fxExpandedKeys = new Set();
const FX_SEC_KEYS = new Set(['trailLife', 'constellationReach','brushLife','flashLife']);
const FX_RAW_PCT_KEYS = new Set(['filmBars', 'bloomThreshold', 'blackholeTint', 'beamFollow']);
const fxParamText = (inp, val) => {
  const k = inp.dataset.param;
  const en = getLang() === 'en';
  if (FX_SEC_KEYS.has(k)) return `${val.toFixed(Number(inp.step)<.1 ? 2 : 1)}${en ? 's' : ' วิ'}`;
  if (k === 'pillarsThreshold') {
    const pct = Math.round(val / 127 * 100);
    const word = val <= 45 ? (en ? 'Soft' : 'เบา') : val <= 80 ? (en ? 'Med' : 'กลาง') : (en ? 'Hard' : 'แรง');
    return `${word} (${pct}%)`;
  }
  if (k === 'filmBars' && val <= 0.01) return en ? 'Off' : 'ปิด';
  if (FX_RAW_PCT_KEYS.has(k)) return `${Math.round(val * 100)}%`;
  const def = Number(inp.dataset.def);
  if (Number(inp.step) >= 1) return String(Math.round(val));
  if (!def) return `${Math.round(val * 100)}%`;
  return `${Math.round(val / def * 100)}%`;
};
function buildEffectList() {
  fxHost.innerHTML = '';
  const english = getLang() === 'en';
  for (const [idx, [th, en, keys]] of FX_SECTIONS.entries()) {
    const det = document.createElement('details');
    det.className = 'fx-cat';
    det.dataset.catIdx = String(idx);
    det.open = fxFilter === 'all' ? fxOpenCats.has(idx) : true;
    det.addEventListener('toggle', () => {
      if (fxFilter !== 'all' || fxSearchQuery) return;
      if (det.open) fxOpenCats.add(idx); else fxOpenCats.delete(idx);
    });
    const sum = document.createElement('summary');
    sum.className = 'fx-cat-head';
    sum.innerHTML = `<span>${english ? en : th}</span><span class="count-pill" data-cat-count="${idx}">0</span>`;
    const body = document.createElement('div');
    body.className = 'fx-cat-body';
    for (const key of keys.split(' ')) {
      const params = FX_PARAMS[key];
      const row = document.createElement('div');
      row.className = 'fx-option';
      row.dataset.fxKey = key;
      const desc = FX_DESC[key]?.[english ? 1 : 0] || '';
      const heavyTag = FX_HEAVY.has(key) ? `<span class="fx-gpu-tag">GPU</span>` : '';
      const rowMain = document.createElement('div');
      rowMain.className = 'fx-row-main';
      rowMain.innerHTML = `<label class="toggle-item"><span class="fx-label-wrap"><span class="fx-label-top"><span>${fxName(key)}</span>${heavyTag}</span>${desc ? `<small class="fx-desc">${desc}</small>` : ''}</span><input type="checkbox" data-fx="${key}"></label>`;
      const cb = rowMain.querySelector('input');
      cb.onchange = e => {
        const checked = e.target.checked;
        if (checked && params) fxExpandedKeys.add(key);
        else if (!checked) fxExpandedKeys.delete(key);
        const off = key === 'motes' ? {fireflies:false,dissolve:false} :
          key === 'keylight' ? {flare:false,hold:false} : {[key]:false};
        changeEffects(checked ? fxTurnOn(key) : off);
      };
      hoverPreview(row, mode => isolatedEffect(key, mode), () => fxName(key));
      row.append(rowMain);
      if (params) {
        const tuneBtn = document.createElement('button');
        tuneBtn.type = 'button';
        tuneBtn.className = 'fx-tune-btn';
        tuneBtn.dataset.fxTune = key;
        const tuneLabel = `${t('fx.tuneItem')}: ${fxName(key)}`;
        tuneBtn.title = tuneLabel;
        tuneBtn.setAttribute('aria-label', tuneLabel);
        tuneBtn.setAttribute('aria-expanded', String(fxExpandedKeys.has(key)));
        tuneBtn.innerHTML = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M2 4h12M2 8h12M2 12h12"/><circle cx="5.5" cy="4" r="1.4" fill="currentColor"/><circle cx="10.5" cy="8" r="1.4" fill="currentColor"/><circle cx="6.5" cy="12" r="1.4" fill="currentColor"/></svg>`;
        const panel = document.createElement('div');
        panel.className = 'fx-sub-panel';
        panel.dataset.fxPanel = key;
        panel.hidden = !fxExpandedKeys.has(key);
        tuneBtn.onclick = e => {
          e.stopPropagation();
          if (fxExpandedKeys.has(key)) fxExpandedKeys.delete(key);
          else fxExpandedKeys.add(key);
          const open = fxExpandedKeys.has(key);
          panel.hidden = !open;
          if (e.pointerType === 'touch' || matchMedia('(hover: none)').matches) {
            previewHovered = open ? { row, getOpts: mode => isolatedEffect(key, mode), getName: () => fxName(key) } : null;
            ensurePreview();
            previewCtrl?.resetClock();
          }
          tuneBtn.setAttribute('aria-expanded', String(open));
        };
        if (key === 'motes' || key === 'keylight') {
          const isLight = key === 'keylight';
          const modes = isLight ? keyModes : MOTE_STYLES;
          const lbl = document.createElement('label');
          lbl.className = 'slider-row';
          lbl.innerHTML = `<span class="slider-head"><span>${english ? 'Style' : 'รูปแบบ'}</span></span><select class="compact" ${isLight ? 'data-key-mode' : 'data-mote-style'}></select>`;
          const sel = lbl.querySelector('select');
          for (const [id, [[sth, sen]]] of Object.entries(modes)) sel.append(new Option(english ? sen : sth, id));
          sel.value = isLight ? keyMode : moteStyle;
          sel.onchange = () => {
            if (isLight) keyMode = sel.value; else moteStyle = sel.value;
            changeEffects(modes[sel.value][1]);
          };
          panel.append(lbl);
        }
        if (FX_STYLE_SELECTS[key]) {
          const spec = FX_STYLE_SELECTS[key];
          const lbl = document.createElement('label');
          lbl.className = 'slider-row';
          lbl.innerHTML = `<span class="slider-head"><span>${english ? 'Style' : 'รูปแบบ'}</span></span><select class="compact" data-fx-select="${spec.key}"></select>`;
          const sel = lbl.querySelector('select');
          for (const [id, [sth, sen]] of Object.entries(spec.opts)) sel.append(new Option(english ? sen : sth, id));
          sel.value = spec.def;
          sel.onchange = () => changeEffects({ [spec.key]: sel.value });
          panel.append(lbl);
        }
        for (const [paramKey, [pth, pen], min, max, step, defVal, fallbackKey] of params) {
          const lbl = document.createElement('label');
          lbl.className = 'slider-row';
          lbl.innerHTML = `<span class="slider-head"><span>${english ? pen : pth}</span><output></output></span><input type="range" min="${min}" max="${max}" step="${step}" value="${defVal}" data-param="${paramKey}" data-def="${defVal}"${fallbackKey ? ` data-fallback="${fallbackKey}"` : ''}>${paramKey === 'filmHalation' ? `<small class="fx-sub-note" data-halation-note hidden>${t('fx.needsBloom')}</small>` : ''}`;
          const inp = lbl.querySelector('input');
          const out = lbl.querySelector('output');
          inp.oninput = () => {
            const val = Number(inp.value);
            out.textContent = fxParamText(inp, val);
            changeEffects({ [paramKey]: val, ...(key === 'motes' ? { [MOTE_LINK[paramKey]]: val } : {}) }, `fx:${paramKey}`);
          };
          inp.ondblclick = () => { inp.value = String(defVal); inp.oninput(); };   // double-click puts one slider back
          panel.append(lbl);
        }
        const foot = document.createElement('div');
        foot.className = 'fx-sub-foot';
        const resetBtn = document.createElement('button');
        resetBtn.type = 'button';
        resetBtn.className = 'mini-pill fx-sub-reset';
        resetBtn.textContent = t('fx.subReset');
        resetBtn.onclick = e => {
          e.stopPropagation();
          const selReset = FX_STYLE_SELECTS[key] ? [[FX_STYLE_SELECTS[key].key, FX_STYLE_SELECTS[key].def]] : [];
          changeEffects(Object.fromEntries([...selReset, ...params.flatMap(([paramKey, , , , , defVal, fallbackKey]) => [[paramKey, fallbackKey ? undefined : defVal],
            ...(key === 'motes' ? [[MOTE_LINK[paramKey], defVal]] : [])])]));   // undefined: follow the look's shared value again
        };
        foot.append(resetBtn);
        panel.append(foot);
        rowMain.append(tuneBtn);
        row.append(panel);
      }
      body.append(row);
    }
    det.append(sum, body);
    fxHost.append(det);
  }
  const empty = document.createElement('p');
  empty.id = 'fx-empty-active';
  empty.className = 'empty-note';
  empty.textContent = t('fx.emptyActive');
  empty.hidden = true;
  fxHost.append(empty);
  syncEffectControls();
}
// previews show either only the hovered item (solo) or the hovered item layered onto active settings (mix)
function previewBase() {
  const fx = engine.getEffects();
  return {
    ...presetOptions('recital'),
    noteStyle: 'glow',
    theme: fx.theme,
    colorMode: fx.colorMode,
    left: fx.left,
    right: fx.right,
    customStops: fx.customStops,
    gradientMode: fx.gradientMode,
    colorHue: fx.colorHue,
    colorSat: fx.colorSat,
    labels: !!settings.noteLabels.barLabels,
    labelFormat: settings.noteLabels.format,
  };
}
function isolatedEffect(key, mode = 'iso') {
  const base = mode === 'mix' ? { ...engine.getEffects() } : previewBase();
  const actual = engine.getEffects();
  if (mode === 'iso') {
    base.intensity = actual.intensity;
    base.curveGain = actual.curveGain;
    base.curveWidth = actual.curveWidth;
  }
  for (const [param,,,,,def,fallback] of FX_PARAMS[key] || []) {
    const value = actual[param] ?? actual[fallback] ?? def;
    base[param] = value;
    if (key === 'motes') base[MOTE_LINK[param]] = value;
  }
  const style = FX_STYLE_SELECTS[key];
  if (style) base[style.key] = actual[style.key] ?? style.def;
  return { ...base, ...fxTurnOn(key), ...(key === 'bloom' ? { _previewBloomBoost: true } : {}) };
}
$('practice-view').onclick = () => {
  setMood('recital');
  settings.exposure = 1.08;
  settings.lighting = { ...LIGHT_DEFAULTS, shadowOn: true };
  engine.setExposure(1.08);
  persist();
  applyLighting();
  syncLayerControls();
};
const sliders = [
  ['sl-barwidth', 'out-barwidth', 'barWidth', 0.8],
  ['sl-intensity', 'out-intensity', 'intensity', 0.8],
  ['sl-fall', 'out-fall', 'fallSeconds', 2.6],
  ['sl-corner', 'out-corner', 'corner', 3],
  ['sl-texmix', 'out-texmix', 'textureMix', 0.78],
  ['sl-lane', 'out-lane', 'laneTop', 1],   // where the notes start, as a share of the picture height (1 = top edge)
];
const fmtEffectSlider = (key, v) => {
  const en = getLang() === 'en';
  if (key === 'fallSeconds') return `${v.toFixed(1)}${en ? 's' : ' วิ'}`;
  if (key === 'corner') return `${v.toFixed(1)} mm`;
  if (key === 'barWidth' || key === 'intensity') return `${Math.round(v / 0.8 * 100)}%`;
  if (key === 'laneTop' || key === 'textureMix') return `${Math.round(v * 100)}%`;
  return v.toFixed(2);
};
for (const [el, out, key, def] of sliders) {
  if (!$(el)) continue;
  $(el).oninput = () => { $(out).textContent = fmtEffectSlider(key, +$(el).value); changeEffects({ [key]: +$(el).value }, `sl:${key}`); };
  $(el).ondblclick = () => { $(el).value = String(def); $(el).oninput(); };
}
function bindHexInput(el, applyHex, fallbackFn) {
  el.addEventListener('input', () => {
    const hex = normalizeHex(el.value);
    el.classList.toggle('invalid', !hex);
    if (hex) applyHex(hex);
  });
  el.addEventListener('blur', () => {
    const hex = normalizeHex(el.value);
    el.classList.remove('invalid');
    el.value = (hex || fallbackFn() || '#4caeff').toUpperCase();
  });
}
$('col-left').oninput = () => changeEffects({ theme: 'custom', colorMode: 'hands', left: $('col-left').value }, 'col:left');
$('col-right').oninput = () => changeEffects({ theme: 'custom', colorMode: 'hands', right: $('col-right').value }, 'col:right');
bindHexInput($('hex-left'), hex => changeEffects({ theme: 'custom', colorMode: 'hands', left: hex }), () => engine.getEffects().left);
bindHexInput($('hex-right'), hex => changeEffects({ theme: 'custom', colorMode: 'hands', right: hex }), () => engine.getEffects().right);
bindHexInput($('grad-stop-hex'), hex => {
  const stops = normalizeStops(engine.getEffects().customStops);
  const active = stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))];
  if (!active) return;
  active.color = hex;
  commitStops(stops, active);
}, () => {
  const stops = normalizeStops(engine.getEffects().customStops);
  return stops[Math.max(0, Math.min(selectedStopIdx, stops.length - 1))]?.color;
});
$('sl-color-hue').oninput = () => changeEffects({ colorHue: +$('sl-color-hue').value }, 'sl:hue');
$('sl-color-sat').oninput = () => changeEffects({ colorSat: +$('sl-color-sat').value }, 'sl:sat');
$('btn-color-tune-reset').onclick = () => changeEffects({ colorHue: 0, colorSat: 1 });
$('sl-refl').oninput = () => { $('out-refl').textContent = `${Math.round(+$('sl-refl').value * 100)}%`; changeEffects({ reflectionGain: +$('sl-refl').value }, 'sl:refl'); };
$('sl-refl').ondblclick = () => { $('sl-refl').value = '1'; $('sl-refl').oninput(); };
$('chk-lit-keys').onchange = () => changeEffects({ highlightKeys: $('chk-lit-keys').checked });
$('fx-search')?.addEventListener('input', () => {
  fxSearchQuery = $('fx-search').value.trim().toLowerCase();
  if ($('btn-fx-search-clear')) $('btn-fx-search-clear').hidden = !fxSearchQuery;
  syncEffectFilterAndCounts(engine.getEffects());
});
$('btn-fx-search-clear')?.addEventListener('click', () => {
  $('fx-search').value = '';
  fxSearchQuery = '';
  $('btn-fx-search-clear').hidden = true;
  syncEffectFilterAndCounts(engine.getEffects());
  $('fx-search').focus();
});
for (const b of document.querySelectorAll('[data-fx-filter]')) {
  b.onclick = () => {
    fxFilter = b.dataset.fxFilter;
    document.querySelectorAll('[data-fx-filter]').forEach(x => x.classList.toggle('active', x.dataset.fxFilter === fxFilter));
    syncEffectControls();
  };
}
$('btn-fx-clear').onclick = () => {
  fxExpandedKeys.clear();
  changeEffects({
    ...Object.fromEntries(EFFECT_KEYS.map(k => [k, false])),
    particleProfile: 'none', saberStyle: 'default', waterLight: false, streaklets: 0,
    smoothCamera: false, rays: 0, highlightKeys: true,
  });
  status(t('fx.clear.done'), 'ok');
};
$('btn-preview-mode').onclick = () => {
  previewMode = previewMode === 'iso' ? 'mix' : 'iso';
  const btn = $('btn-preview-mode');
  btn.textContent = t(previewMode === 'mix' ? 'fx.preview.mix' : 'fx.preview.iso');
  btn.classList.toggle('active', previewMode === 'mix');
  previewCtrl?.resetClock();
};
$('btn-preview-pause').onclick = () => {
  ensurePreview();
  const next = !previewCtrl.isPaused();
  previewCtrl.setPaused(next);
  const btn = $('btn-preview-pause');
  btn.classList.toggle('paused', next);
  btn.title = t(next ? 'fx.preview.play' : 'fx.preview.pause');
  btn.setAttribute('aria-label', btn.title);
  btn.innerHTML = next
    ? '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg>'
    : '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>';
};
$('btn-preview-size').onclick = () => {
  const card = $('fx-preview-card');
  if (card.classList.contains('collapsed')) setPreviewCollapsed(false);
  $('btn-preview-size').setAttribute('aria-pressed', String(card.classList.toggle('large')));
};
const PREVIEW_COLLAPSED_KEY = 'keytyr.previewCollapsed';
function setPreviewCollapsed(collapsed, save = true) {
  const card = $('fx-preview-card');
  const btn = $('btn-preview-collapse');
  if (!card || !btn) return;
  card.classList.toggle('collapsed', !!collapsed);
  btn.setAttribute('aria-expanded', String(!collapsed));
  const label = t(collapsed ? 'fx.preview.expand' : 'fx.preview.collapse');
  btn.title = label;
  btn.setAttribute('aria-label', label);
  if (save) try { localStorage.setItem(PREVIEW_COLLAPSED_KEY, collapsed ? '1' : '0'); } catch {}
}
if ($('btn-preview-collapse')) {
  let savedCollapsed = false;
  try { savedCollapsed = localStorage.getItem(PREVIEW_COLLAPSED_KEY) === '1'; } catch {}
  setPreviewCollapsed(savedCollapsed, false);
  $('btn-preview-collapse').onclick = () => {
    const collapsed = !$('fx-preview-card')?.classList.contains('collapsed');
    setPreviewCollapsed(collapsed);
  };
}

function fxMatchesSearch(key, q) {
  if (!q) return true;
  const aliases = key === 'keylight' ? ['flare','hold'] : key === 'motes' ? ['fireflies','dissolve'] : [];
  const hay = [key, ...aliases.flatMap(k=>[k,...FX_NAMES[k]]), ...(FX_PARAMS[key]||[]).flatMap(p=>p[1]), ...(FX_NAMES[key] || []), ...(FX_DESC[key] || [])].join(' ').toLowerCase();
  return hay.includes(q);
}
function syncEffectFilterAndCounts(fx) {
  let totalActive = 0;
  for (const [, , keys] of FX_SECTIONS) for (const key of keys.split(' ')) if (fxOn(fx,key)) totalActive++;
  const hasExtra = (fx.particleProfile && fx.particleProfile !== 'none')
    || (fx.saberStyle && fx.saberStyle !== 'default')
    || !!fx.waterLight || (fx.streaklets || 0) > 0 || (fx.rays || 0) > 0;
  if ($('fx-count')) $('fx-count').textContent = t('fx.activeCount', { n: totalActive });
  if ($('btn-fx-clear')) $('btn-fx-clear').disabled = totalActive === 0 && !hasExtra;
  const q = fxSearchQuery;
  let visibleCats = 0;
  for (const det of fxHost.querySelectorAll('.fx-cat')) {
    const idx = Number(det.dataset.catIdx);
    let catOn = 0, catVis = 0;
    for (const row of det.querySelectorAll('.fx-option')) {
      const k = row.dataset.fxKey;
      const on = fxOn(fx, k);
      if (on) catOn++;
      const show = (!q || fxMatchesSearch(k, q)) && (fxFilter !== 'on' || on) && (fxFilter !== 'new' || newEffects.has(k));
      row.hidden = !show;
      if (show) catVis++;
    }
    const badge = det.querySelector(`[data-cat-count="${idx}"]`);
    if (badge) { badge.textContent = String(catOn); badge.classList.toggle('zero', catOn === 0); }
    det.hidden = (fxFilter !== 'all' || Boolean(q)) && catVis === 0;
    if (!det.hidden) {
      visibleCats++;
      det.open = (fxFilter !== 'all' || Boolean(q)) ? true : fxOpenCats.has(idx);
    }
  }
  const empty = $('fx-empty-active');
  if (empty) {
    empty.hidden = visibleCats > 0 || (fxFilter !== 'on' && !q);
    empty.textContent = t(q ? 'fx.emptySearch' : 'fx.emptyActive');
  }
}

function syncGradientControls(fx) {
  const stops = normalizeStops(fx.customStops);
  selectedStopIdx = Math.max(0, Math.min(selectedStopIdx, stops.length - 1));
  const active = stops[selectedStopIdx];
  $('grad-bar').style.setProperty('--grad-css', stopsToCss(stops));
  const stopsHost = $('grad-stops');
  stopsHost.innerHTML = '';
  stops.forEach((stop, i) => {
    const pin = document.createElement('button');
    pin.type = 'button';
    pin.className = 'grad-stop bare' + (i === selectedStopIdx ? ' selected' : '') + (gradDragId !== null && i === selectedStopIdx ? ' dragging' : '');
    pin.dataset.stopIdx = String(i);
    pin.style.setProperty('--pos', `${Math.round(stop.pos * 100)}%`);
    pin.style.setProperty('--stop-col', stop.color);
    pin.setAttribute('aria-label', `${stop.color.toUpperCase()} (${Math.round(stop.pos * 100)}%)`);
    stopsHost.append(pin);
  });
  $('grad-stop-color').value = active.color;
  if (document.activeElement !== $('grad-stop-hex')) {
    $('grad-stop-hex').classList.remove('invalid');
    $('grad-stop-hex').value = active.color.toUpperCase();
  }
  const pct = Math.round(active.pos * 100);
  $('grad-stop-pos').value = String(pct);
  $('grad-stop-pos-out').textContent = `${pct}%`;
  $('btn-grad-add').disabled = stops.length >= 5;
  $('btn-grad-remove').disabled = stops.length <= 2;
  const gMode = fx.gradientMode || 'pitch';
  document.querySelectorAll('[data-grad-mode]').forEach(b => b.classList.toggle('active', b.dataset.gradMode === gMode));
}

function syncEffectControls() {
  const fx = engine.getEffects();
  document.querySelectorAll('[data-preset]').forEach(b => b.classList.toggle('active', b.dataset.preset === settings.preset && !settings.fx));
  const moreCnt = $('more-presets-count');
  if (moreCnt && presetMoreHost) {
    const inMore = !settings.fx && Boolean(presetMoreHost.querySelector(`[data-preset="${CSS.escape(settings.preset || '')}"]`));
    moreCnt.classList.toggle('zero', !inMore);
  }
  const naturalTab = fx.theme === 'custom-gradient' ? 'gradient'
    : (palettes[fx.theme] || SPECIAL_THEMES[fx.theme]) ? 'palettes'
    : 'hands';
  const activeColorTab = manualColorTab || naturalTab;
  document.querySelectorAll('[data-color-tab]').forEach(b => {
    const on = b.dataset.colorTab === activeColorTab;
    b.classList.toggle('active', on);
    b.classList.toggle('is-live', b.dataset.colorTab === naturalTab);
    b.setAttribute('aria-selected', String(on));
  });
  $('color-pane-hands').hidden = activeColorTab !== 'hands';
  $('color-pane-gradient').hidden = activeColorTab !== 'gradient';
  $('color-pane-palettes').hidden = activeColorTab !== 'palettes';
  if ($('btn-apply-hands')) $('btn-apply-hands').hidden = naturalTab === 'hands';
  if ($('btn-apply-grad')) $('btn-apply-grad').hidden = naturalTab === 'gradient';
  if ($('chk-color-fingers')) $('chk-color-fingers').checked = fx.colorMode === 'fingers';
  if ($('color-pair-wrap')) $('color-pair-wrap').classList.toggle('is-dimmed', fx.colorMode === 'fingers');

  for (const button of paletteHost.children) button.setAttribute('aria-pressed', String(button.dataset.theme === (fx.theme || 'custom')));
  paletteHost.style.setProperty('--left-note', fx.left);
  paletteHost.style.setProperty('--right-note', fx.right);
  $('btn-palette-remix').hidden = !(palettes[fx.theme] || SPECIAL_THEMES[fx.theme]);

  fxHost.querySelectorAll('.fx-option').forEach(opt => {
    const k = opt.dataset.fxKey;
    const on = fxOn(fx, k);
    const moteSel = opt.querySelector('[data-mote-style]');
    const modeSel = opt.querySelector('[data-key-mode]');
    if (modeSel) {
      if (on) keyMode = fx.flare ? (fx.hold ? 'both' : 'flash') : 'sustain';
      modeSel.value = keyMode;
      for (const [param, hiddenMode] of [['flashLife', 'sustain'], ['holdGain', 'flash']]) {
        opt.querySelector('[data-param="'+param+'"]').closest('.slider-row').hidden = keyMode === hiddenMode;
      }
    }
    if (moteSel) { if (on) moteStyle = moteStyleOf(fx); moteSel.value = moteStyle; }
    opt.classList.toggle('is-on', on);
    const cb = opt.querySelector('[data-fx]');
    if (cb) cb.checked = on;
    const tuneBtn = opt.querySelector('[data-fx-tune]');
    const panel = opt.querySelector('[data-fx-panel]');
    const open = fxExpandedKeys.has(k);
    if (tuneBtn) tuneBtn.setAttribute('aria-expanded', String(open));
    if (panel) {
      panel.hidden = !open;
      panel.querySelectorAll('select[data-fx-select]').forEach(sel => {
        const sk = sel.dataset.fxSelect;
        sel.value = fx[sk] ?? FX_STYLE_SELECTS[k]?.def ?? sel.options[0]?.value ?? '';
      });
      panel.querySelectorAll('input[data-param]').forEach(inp => {
        const val = fx[inp.dataset.param] ?? fx[inp.dataset.fallback] ?? Number(inp.dataset.def);
        inp.value = String(val);
        if (inp.dataset.param === 'filmHalation') {
          const noBloom = !fx.bloom;
          inp.disabled = noBloom;
          const note = inp.closest('.slider-row')?.querySelector('[data-halation-note]');
          if (note) note.hidden = !noBloom;
        }
        const out = inp.closest('.slider-row')?.querySelector('output');
        if (out) out.textContent = fxParamText(inp, Number(val));
      });
    }
  });
  const curStyle = fx.noteStyle || 'glow';
  document.querySelectorAll('[data-note-style]').forEach(b => b.classList.toggle('active', b.dataset.noteStyle === curStyle));
  if ($('more-styles-count')) $('more-styles-count').classList.toggle('zero', !(curStyle in NOTE_STYLES_MORE));
  surfaceSel.value = (fx.surface in SURFACE_CHOICES) ? fx.surface : 'None';
  if ($('row-texmix')) $('row-texmix').hidden = surfaceSel.value === 'None';
  for (const [el, out, key, d] of sliders) { if (!$(el)) continue; $(el).value = fx[key] ?? d; $(out).textContent = fmtEffectSlider(key, +$(el).value); }
  const leftHex = normalizeHex(fx.left) || '#4caeff';
  const rightHex = normalizeHex(fx.right) || '#ffc681';
  $('col-left').value = leftHex;
  $('col-right').value = rightHex;
  if (document.activeElement !== $('hex-left')) {
    $('hex-left').classList.remove('invalid');
    $('hex-left').value = leftHex.toUpperCase();
  }
  if (document.activeElement !== $('hex-right')) {
    $('hex-right').classList.remove('invalid');
    $('hex-right').value = rightHex.toUpperCase();
  }
  syncGradientControls(fx);

  const hue = Math.round(fx.colorHue || 0);
  const sat = fx.colorSat ?? 1;
  const satPct = Math.round(sat * 100);
  $('sl-color-hue').value = String(hue);
  $('out-color-hue').textContent = `${hue > 0 ? '+' : ''}${hue}°`;
  $('sl-color-sat').value = String(sat);
  $('out-color-sat').textContent = `${satPct}%`;
  const tuneNeutral = hue === 0 && satPct === 100;
  $('color-tune-badge').textContent = tuneNeutral ? '0°' : `${hue > 0 ? '+' : ''}${hue}° · ${satPct}%`;
  $('color-tune-badge').classList.toggle('zero', tuneNeutral);
  $('btn-color-tune-reset').disabled = tuneNeutral;

  $('sl-refl').value = Math.min(2, fx.reflectionGain ?? 1);
  $('out-refl').textContent = `${Math.round(+$('sl-refl').value * 100)}%`;
  $('chk-lit-keys').checked = fx.highlightKeys !== false;
  $('pedal-glow').style.setProperty('--pedal-gain',fx.pedalGain ?? 1);
  renderEffectTimeline(fx);
  syncEffectFilterAndCounts(fx);
  syncPreviewHeader();
}

// hover (or keyboard focus) updates the sticky preview card at top without obscuring the 3D stage
// On touch, keep the solo preview while tuning and dismiss it on the next outside tap.
document.addEventListener('pointerdown', e => {
  const row = previewHovered?.row;
  if (row && !row.contains(e.target) && !$('fx-preview-card')?.contains(e.target)) {
    previewHovered = null;
    syncPreviewHeader();
  }
}, true);
function hoverPreview(el, getOpts, getName) {
  const show = () => {
    if (previewHovered?.getName === getName) return;
    previewHovered = { getOpts, getName };
    ensurePreview();
    previewCtrl?.resetClock();
  };
  const hide = () => {
    if (previewHovered?.getName !== getName) return;
    previewHovered = null;
    syncPreviewHeader();
  };
  const point = e => { if (e.pointerType !== 'touch') show(); };
  el.addEventListener('pointerenter', point);
  el.addEventListener('pointermove', point);
  el.addEventListener('mouseleave', hide);
  el.addEventListener('focusin', () => { if (el.matches(':focus-visible') || el.querySelector(':focus-visible')) show(); });
  el.addEventListener('focusout', e => { if (!el.contains(e.relatedTarget) && !el.matches(':hover')) hide(); });
}

// ---------- look tab ----------
const moodHost = $('mood-grid');
for (const [id, spec] of Object.entries(LIGHTING_MOODS)) {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn', textContent: spec.label });
  b.dataset.mood = id;
  b.onclick = () => setMood(id);
  moodHost.appendChild(b);
}
function setMood(id, save = true) {
  if (!LIGHTING_MOODS[id]) id = 'recital';
  if (save && id !== settings.mood) pushUndo();
  settings.mood = id;
  document.querySelectorAll('[data-mood]').forEach(b => b.classList.toggle('active', b.dataset.mood === id));
  engine.setMood(id);
  if (save) persist();
}
// shadows & light direction: one setting object, every slider bound by its data-light key
function applyLighting() {
  const l = { ...LIGHT_DEFAULTS, shadowOn: true, ...settings.lighting };
  engine.setLighting({ ...l, shadow: l.shadowOn ? l.shadow : 0 });   // shadowOn also hides the contact pool (engine)
  $('chk-shadow').checked = l.shadowOn;
  document.querySelectorAll('[data-light]').forEach(inp => {
    const k = inp.dataset.light, v = l[k];
    inp.value = String(v);
    if (k === 'shadow' || k === 'soft' || k === 'contact') inp.disabled = !l.shadowOn;
    const out = document.querySelector(`[data-light-out="${k}"]`);
    if (out) out.textContent = k === 'angle' ? (Math.abs(v) < 3 ? t('light.center') : t(v < 0 ? 'light.left' : 'light.right', { deg: Math.abs(Math.round(v)) }))
      : k === 'height' ? `${Math.round(v)}°`
      : k === 'dofFocus' ? (Number(v) <= 0.05 ? t('light.focusAuto') : `${Number(v).toFixed(2)} m`)
      : k === 'keyTemp' ? (Math.abs(v) < 0.04 ? t('light.tempNeutral') : t(v > 0 ? 'light.tempWarm' : 'light.tempCool', { v: Math.round(v * 100) }))
      : `${Math.round(v * 100)}%`;
  });
}
document.querySelectorAll('[data-light]').forEach(inp => {
  inp.oninput = () => { pushUndo(`light:${inp.dataset.light}`); settings.lighting = { ...settings.lighting, [inp.dataset.light]: +inp.value }; persist(); applyLighting(); };
  inp.ondblclick = () => { settings.lighting = { ...settings.lighting, [inp.dataset.light]: LIGHT_DEFAULTS[inp.dataset.light] }; persist(); applyLighting(); };
});
$('chk-shadow').onchange = () => { pushUndo(); settings.lighting = { ...settings.lighting, shadowOn: $('chk-shadow').checked }; persist(); applyLighting(); };
$('btn-light-reset').onclick = () => { pushUndo(); settings.lighting = { ...LIGHT_DEFAULTS, shadowOn: true }; persist(); applyLighting(); };
$('sl-exposure').oninput = () => {
  pushUndo('sl:exposure');
  settings.exposure = +$('sl-exposure').value;
  $('out-exposure').textContent = settings.exposure.toFixed(2);
  engine.setExposure(settings.exposure); persist();
};
document.querySelectorAll('[data-bg]').forEach(b => {
  b.onclick = () => {
    if (b.dataset.bg === 'image' && (!state.bgImage || settings.background.mode === 'image')) return $('bg-image').click();
    pushUndo();
    settings.background.mode = b.dataset.bg; persist(); applyBackground();
  };
});
$('bg-color').oninput = () => { pushUndo('bg:color'); settings.background.color = $('bg-color').value; persist(); applyBackground(); };
$('bg-image').onchange = e => {
  const f = e.target.files?.[0];
  if (!f) return;
  if (state.bgImage) URL.revokeObjectURL(state.bgImage);
  state.bgImage = URL.createObjectURL(f);       // shortcut: kept for this visit only (localStorage is too small for pictures)
  settings.background.mode = 'image'; persist(); applyBackground();
};
const DEFAULT_IMG_ADJ = { brightness: 0.55, blur: 4, saturation: 0.85, tintStrength: 0.25, tintColor: '#0a101a' };
function setBgImageAdjust(patch) {
  settings.background.imageAdjust = { ...(settings.background.imageAdjust || DEFAULT_IMG_ADJ), ...patch };
  persist();
  applyBackground();
}
if ($('btn-bg-image-change')) $('btn-bg-image-change').onclick = () => $('bg-image').click();
if ($('btn-bg-image-reset')) $('btn-bg-image-reset').onclick = () => setBgImageAdjust(DEFAULT_IMG_ADJ);
if ($('sl-bg-bright')) $('sl-bg-bright').oninput = e => setBgImageAdjust({ brightness: Number(e.target.value) });
if ($('sl-bg-blur')) $('sl-bg-blur').oninput = e => setBgImageAdjust({ blur: Number(e.target.value) });
if ($('sl-bg-sat')) $('sl-bg-sat').oninput = e => setBgImageAdjust({ saturation: Number(e.target.value) });
if ($('sl-bg-tint')) $('sl-bg-tint').oninput = e => setBgImageAdjust({ tintStrength: Number(e.target.value) });
if ($('bg-tint-color')) $('bg-tint-color').oninput = e => setBgImageAdjust({ tintColor: e.target.value });
$('chk-underglow').onchange = () => { settings.layers.handUnderGlow = $('chk-underglow').checked; persist(); applyLayers(); };
$('sl-hand-light').oninput = () => { settings.layers.handLightGain = +$('sl-hand-light').value; persist(); applyLayers(); };

// ---------- layers tab ----------
$('hand-style').onchange = e => {
  settings.layers.handStyle = e.target.value;
  settings.layers.hands = true;
  persist(); applyLayers();
};
function choosePianoModel(model) {
  const l = settings.layers;
  if (l.pianoModel === 'minimal' && model !== 'minimal') {
    l.minimalNotes = l.fallingNotes;
    l.minimalGlow = l.handUnderGlow;
  }
  if (model !== l.pianoModel) {
    l.fallingNotes = model === 'minimal' && l.minimalNotes;
    l.handUnderGlow = model === 'minimal' && l.minimalGlow;
  }
  l.pianoModel = model;
  l.keys = true;
  if (model !== 'minimal' && l.keyFinish === 'water') l.keyFinish = 'classic';
}
$('piano-model').onchange = e => {
  choosePianoModel(e.target.value);
  if (e.target.value === 'grand') setCameraPreset('grand', false);
  else if (['grand','action','hammerClose','bassCross'].includes(settings.camera)) setCameraPreset('auto', false);
  persist(); applyLayers();
};
$('grand-lid').onchange = e => { settings.layers.grandLid = e.target.checked; persist(); applyLayers(); };
$('key-finish').onchange = e => {
  if (e.target.value === 'water') choosePianoModel('minimal');
  settings.layers.keyFinish = e.target.value;
  settings.layers.keys = true;
  persist(); applyLayers();
};
window.addEventListener('storage', e => {
  if (handStudy) return;
  if (e.key !== 'keytyr.settings' && e.key !== null) return;
  const {handStyle,keyFinish} = loadSettings().layers;
  if (handStyle !== settings.layers.handStyle || keyFinish !== settings.layers.keyFinish) {
    Object.assign(settings.layers,{handStyle,keyFinish});
    applyLayers();
  }
});
if (!DEV_UI) document.querySelector('input[data-layer="skeleton"]').closest('label').hidden = true;
document.querySelectorAll('[data-layer]').forEach(c => {
  c.onchange = () => { settings.layers[c.dataset.layer] = c.checked; persist(); applyLayers(); };
});
const RECIPES = {
  full: { hands: true, keys: true, pianoCase: false, fallingNotes: true },
  nohands: { hands: false, keys: true, pianoCase: false, fallingNotes: true },
  notes: { hands: false, keys: false, pianoCase: false, fallingNotes: true },
};
document.querySelectorAll('[data-recipe]').forEach(b => {
  b.onclick = () => { Object.assign(settings.layers, RECIPES[b.dataset.recipe]); persist(); applyLayers(); };
});
function syncLayerControls() {
  syncFocusButtons();
  const l = settings.layers;
  $('piano-model').value = l.pianoModel;
  $('grand-lid-row').hidden = l.pianoModel !== 'grand';
  $('grand-lid').checked = l.grandLid;
  if ($('chk-pov-grand')) $('chk-pov-grand').checked = l.pianoModel === 'grand';
  $('key-finish').value = l.keyFinish;
  $('stage-grand').hidden = l.keyFinish!=='water';
  const hasHands = !!state.motion?.hands;
  $('hand-style').value = l.handStyle;
  $('hand-style').disabled = !hasHands;
  const hsRow = $('hand-style-row') || $('hand-style').closest('label');
  if (hsRow) hsRow.hidden = !hasHands;
  $('hand-demo').hidden = hasHands;
  $('btn-build')?.classList.toggle('primary', !hasHands && Boolean(state.motion?.notes?.length || state.midiAnalysis));
  document.querySelectorAll('[data-layer]').forEach(c => { c.checked = !!l[c.dataset.layer]; });
  document.querySelectorAll('[data-recipe]').forEach(b => {
    const r = RECIPES[b.dataset.recipe];
    b.classList.toggle('active', Object.entries(r).every(([k, v]) => !!l[k] === v));
  });
  $('chk-underglow').checked = l.handUnderGlow;
  $('sl-hand-light').disabled = !l.handUnderGlow;
  $('sl-hand-light').value = l.handLightGain;
  $('out-hand-light').textContent = Math.round(l.handLightGain * 100) + '%';
  $('sl-exposure').value = settings.exposure;
  $('out-exposure').textContent = (+settings.exposure).toFixed(2);
}

// ---------- camera tab ----------
const CAM_ICONS = {
  auto: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
  hands: '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M6 7v5M10 7v5M14 7v5M18 7v5"/>',
  top: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10M15 10v10"/>',
  pianistPov: '<path d="M2 12s3.8-6 10-6 10 6 10 6-3.8 6-10 6-10-6-10-6z"/><circle cx="12" cy="12" r="2.6"/>',
  focusBoth: '<path d="M4 9V5h4M20 9V5h-4M4 15v4h4M20 15v4h-4"/><circle cx="9.5" cy="12" r="1.6"/><circle cx="14.5" cy="12" r="1.6"/>',
  focusLeft: '<path d="M4 9V5h4M4 15v4h4"/><circle cx="10" cy="12" r="2.2"/><path d="M16 12h4"/>',
  focusRight: '<path d="M20 9V5h-4M20 15v4h-4"/><circle cx="14" cy="12" r="2.2"/><path d="M4 12h4"/>',
  dorsalDetail: '<path d="M4 13l4 6q2 3 6 2t5-6V7a1.5 1.5 0 00-3 0v4-7a1.5 1.5 0 00-3 0v7-8a1.5 1.5 0 00-3 0v8-5a1.5 1.5 0 00-3 0v9l-1-2q-2-2-2 0Z"/>',
  fingerDetail: '<circle cx="10" cy="10" r="7"/><path d="M15 15l6 6M7 10h6M10 7v6"/>',
  hammerClose: '<path d="M4 19l10-10m-3-3 4-4 7 7-4 4zM2 21h20"/>',
  bassCross: '<path d="M3 5l18 10M3 9l18 10M3 15L21 5M3 19L21 9"/>',
  action: '<path d="M4 18L19 7M3 13l10-8M10 19l11-8"/>',
  grand: '<path d="M4 17V7h8a6 6 0 0 1 6 6v4H4z"/><path d="M4 13h14"/>',
  concert45: '<path d="M4 16l8-8 8 8"/><path d="M2 19h20"/>',
  concert22: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.5"/>',
  sideCinema: '<path d="M3 17l18-5v5H3z"/><circle cx="7" cy="9" r="2"/>',
  overlayMatch: '<rect x="3" y="5" width="12" height="10" rx="1.5"/><rect x="9" y="9" width="12" height="10" rx="1.5"/>',
};
const CAM_GROUPS = [
  ['camera.group.main', ['auto', 'hands', 'top', 'pianistPov']],
  ['camera.group.focus', ['focusBoth', 'focusLeft', 'focusRight']],
  ['camera.group.cinema', ['fingerDetail', 'dorsalDetail', 'grand', 'action', 'hammerClose', 'bassCross', 'concert45', 'concert22', 'sideCinema', 'overlayMatch']],
];
const camHost = $('cam-grid');
for (const [labelKey, ids] of CAM_GROUPS) {
  const wrap = Object.assign(document.createElement('div'), { className: 'cam-group' });
  const lbl = Object.assign(document.createElement('h4'), { className: 'cam-group-label' });
  lbl.dataset.i18n = labelKey;
  lbl.textContent = t(labelKey);
  const grid = Object.assign(document.createElement('div'), { className: 'grid-2' });
  for (const id of ids) {
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn cam-btn' });
    b.dataset.cam = id;
    b.innerHTML = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${CAM_ICONS[id] || ''}</svg><span class="cam-label"></span>`;
    b.querySelector('.cam-label').textContent = pick(CAM_NAMES, id, CAMERA_PRESETS[id]?.label || id);
    b.onclick = () => setCameraPreset(id);
    grid.appendChild(b);
  }
  wrap.append(lbl, grid);
  camHost.appendChild(wrap);
}
function syncCameraButtons() {
  if (state.fixtureName?.startsWith("studio-n7-")) syncHandReview();
  const canTrack = Boolean(wristCam && state.view === 'file');
  document.querySelectorAll('[data-cam]').forEach(b => {
    const id = b.dataset.cam;
    const isFocus = id in FOCUS_CAM_SIDES;
    b.disabled = isFocus && !canTrack;
    b.title = b.disabled ? t('camera.needHands') : pick(CAM_NAMES, id, CAMERA_PRESETS[id]?.label || id);
    const active = id === settings.camera;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
  if ($('cam-custom-badge')) $('cam-custom-badge').hidden = settings.camera !== 'custom';
  if ($('pov-controls')) {
    $('pov-controls').hidden = settings.camera !== 'pianistPov';
    syncPovControls();
  }
  if ($('top-view')) {
    const isTop = settings.camera === 'top';
    $('top-view').classList.toggle('active', isTop);
    $('top-view').setAttribute('aria-pressed', String(isTop));
  }
  syncCameraLockUi();
}
function syncCameraLockUi() {
  const locked = !!settings.cameraLocked;
  const btn = $('stage-cam-lock');
  if (btn) {
    btn.classList.toggle('active', locked);
    btn.setAttribute('aria-pressed', String(locked));
    const icon = $('stage-cam-lock-icon');
    if (icon) icon.innerHTML = locked
      ? '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'
      : '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>';
    const lbl = $('stage-cam-lock-label');
    if (lbl) lbl.textContent = t(locked ? 'camera.locked' : 'camera.unlocked');
  }
  if ($('chk-cam-lock')) $('chk-cam-lock').checked = locked;
  if ($('chk-pov-grand')) $('chk-pov-grand').checked = settings.layers.pianoModel === 'grand';
}
if ($('chk-pov-grand')) $('chk-pov-grand').onchange = () => {
  const on = $('chk-pov-grand').checked;
  choosePianoModel(on ? 'grand' : 'minimal');
  if (on) settings.layers.grandLid = true;
  persist();
  applyLayers();
};
function setCameraLocked(locked, save = true, announce = false) {
  settings.cameraLocked = !!locked;
  engine.setCameraLocked(settings.cameraLocked);
  syncCameraLockUi();
  if (save) persist();
  if (announce) status(t(settings.cameraLocked ? 'camera.lockedToast' : 'camera.unlockedToast'), 'info');
}
if ($('stage-cam-lock')) $('stage-cam-lock').onclick = () => {
  $('stage-cam-lock').blur();
  setCameraLocked(!settings.cameraLocked, true, true);
};
if ($('chk-cam-lock')) $('chk-cam-lock').onchange = () => {
  setCameraLocked($('chk-cam-lock').checked, true, true);
};
function syncCameraSlotUi() {
  for (const [idx, key] of [['1', 's1'], ['2', 's2']]) {
    const saved = settings.cameraSlots?.[key];
    const loadBtn = $(`cam-slot-load-${idx}`);
    const saveBtn = $(`cam-slot-save-${idx}`);
    if (loadBtn) {
      loadBtn.disabled = !saved;
      loadBtn.textContent = t(saved ? 'camera.slot' : 'camera.slotEmpty', { n: idx });
      loadBtn.classList.toggle('active', activeCamSlot === key && settings.camera === 'custom');
    }
    if (saveBtn) {
      const lbl = t('camera.slotSave', { n: idx });
      saveBtn.title = lbl;
      saveBtn.setAttribute('aria-label', lbl);
    }
  }
}
for (const [idx, key] of [['1', 's1'], ['2', 's2']]) {
  $(`cam-slot-save-${idx}`)?.addEventListener('click', () => {
    settings.cameraSlots = { ...(settings.cameraSlots || { s1: null, s2: null }), [key]: { ...engine.getCameraState() } };
    activeCamSlot = key;
    persist();
    syncCameraSlotUi();
    status(t('camera.slotSaved', { n: idx }), 'ok');
  });
  $(`cam-slot-load-${idx}`)?.addEventListener('click', () => {
    const saved = settings.cameraSlots?.[key];
    if (!saved) return;
    liveCamCur = null;
    settings.camera = 'custom';
    activeCamSlot = key;
    engine.setCameraState(saved);
    syncCameraButtons();
    syncCameraSlotUi();
    syncCameraSliders();
  });
}
function defaultCameraStateFor(id) {
  const up = !!settings.noteLayout.upright, bm = safeBottomMargin(), aspect = stageAspect();
  if (id === 'pianistPov') {
    const povOpts = settings.pov || { motion: 1, fov: 56 };
    return (povCam && state.view === 'file') ? povCam.sample(state.time, aspect, up, bm, povOpts) : pianistPovFallback(aspect, up, bm, povOpts);
  }
  if (id in FOCUS_CAM_SIDES && wristCam) return wristCam(state.time, aspect, FOCUS_CAM_SIDES[id]);
  if (id === 'auto' && autoCam) return autoCam.sample(state.time, aspect, up, bm);
  if (id === 'hands' || id === 'auto') return handsCamera(aspect, up, bm);
  const p = CAMERA_PRESETS[id] || CAMERA_PRESETS.top;
  return { target: p.target, panX: p.target[0], panZ: p.target[2], distance: p.distance, yaw: p.yaw, pitch: p.pitch, fov: p.fov };
}
function setCameraPreset(id, save = true, keep = false) {
  if (id === 'closeup') id = wristCam ? 'focusBoth' : 'auto';
  else if (id === 'vertical916') { if (!keep) setAspect('9:16', save); id = 'auto'; }
  if (id !== 'custom' && !CAMERA_PRESETS[id] && !VIDEO_CAMS.includes(id)) id = 'top';
  if (id in FOCUS_CAM_SIDES && state.motion && (!wristCam || state.view !== 'file')) id = 'auto';
  const prev = settings.camera;
  if (['action','hammerClose','bassCross'].includes(id)) {
    choosePianoModel('grand');
    settings.layers.grandLid = true;
    applyLayers();
  }
  if (id !== 'custom') {
    lastCameraPreset = id;
    videoZoom = 1;
    activeCamSlot = null;
    if (id in FOCUS_CAM_SIDES) focusSide = FOCUS_CAM_SIDES[id];
  }
  settings.camera = id;
  liveCamCur = null;
  syncFocusButtons();
  syncCameraButtons();
  syncCameraSlotUi();
  const usesCase = id2 => { const eff = id2 === 'custom' ? lastCameraPreset : id2; return eff === 'grand' || eff === 'pianistPov'; };
  if (usesCase(prev) !== usesCase(id) || prev === 'pianistPov' || id === 'pianistPov') applyLayers();
  if (VIDEO_CAMS.includes(id)) { applyVideoCamera(); engine.draw(); }
  else if (id !== 'custom' && !keep) engine.setCameraPreset(id);
  syncCameraSliders();
  if (save && id !== 'custom') persist();
}
function syncPovControls() {
  const p = settings.pov || { motion: 1, fov: 56 };
  if ($('pov-motion')) { $('pov-motion').value = String(p.motion); $('out-pov-motion').textContent = `${Math.round(p.motion * 100)}%`; }
  if ($('pov-fov')) { $('pov-fov').value = String(p.fov); $('out-pov-fov').textContent = `${Math.round(p.fov)}°`; }
}
if ($('pov-motion')) {
  $('pov-motion').oninput = () => {
    settings.pov = { ...(settings.pov || { motion: 1, fov: 56 }), motion: +$('pov-motion').value };
    syncPovControls();
    persist();
    if (settings.camera === 'pianistPov') { applyVideoCamera(); engine.draw(); syncCameraSliders(); }
  };
  $('pov-motion').ondblclick = () => { $('pov-motion').value = '1'; $('pov-motion').oninput(); };
}
if ($('pov-fov')) {
  $('pov-fov').oninput = () => {
    settings.pov = { ...(settings.pov || { motion: 1, fov: 56 }), fov: Math.round(+$('pov-fov').value) };
    syncPovControls();
    persist();
    if (settings.camera === 'pianistPov') { applyVideoCamera(); engine.draw(); syncCameraSliders(); }
  };
  $('pov-fov').ondblclick = () => { $('pov-fov').value = '56'; $('pov-fov').oninput(); };
}
const radDeg = v => `${Math.round(v * 180 / Math.PI)}°`;
const CAM = [['cam-fov', 'out-fov', 'fov', v => `${Math.round(v)}°`], ['cam-pitch', 'out-pitch', 'pitch', radDeg],
  ['cam-yaw', 'out-yaw', 'yaw', radDeg], ['cam-dist', 'out-dist', 'distance', v => `${v.toFixed(2)} m`],
  ['cam-panx', 'out-panx', 'panX', v => `${v.toFixed(2)} m`], ['cam-panz', 'out-panz', 'panZ', v => `${v.toFixed(2)} m`]];
for (const [el, out, key, f] of CAM) {
  $(el).oninput = () => {
    activeCamSlot = null;
    if (settings.camera !== 'custom') setCameraPreset('custom', false, true);
    syncCameraSlotUi();
    $(out).textContent = f(+$(el).value);
    const patch = { [key]: +$(el).value };
    if (key === 'pitch' || key === 'yaw') patch.overhead = false;
    engine.setCameraState(patch);
  };
  $(el).ondblclick = () => {
    const def = defaultCameraStateFor(lastCameraPreset);
    const val = key === 'panX' ? (def.target?.[0] ?? def.panX ?? 0) : key === 'panZ' ? (def.target?.[2] ?? def.panZ ?? 0) : def[key];
    if (!Number.isFinite(val)) return;
    $(el).value = String(val);
    $(el).oninput();
  };
}
function syncCameraSliders(c = engine.getCameraState()) {
  for (const [el, out, key, f] of CAM) { $(el).value = c[key]; $(out).textContent = f(+c[key]); }
}
$('btn-cam-reset').onclick = () => { activeCamSlot = null; setCameraPreset(lastCameraPreset); };
$('btn-fullscreen').onclick = () => stageFrame.requestFullscreen().catch(e => fail(e));

// ---------- inspector & A/B compare ----------
let abSnapshot = null;
function startAbCompare() {
  if (abSnapshot) return;
  abSnapshot = { fx: engine.getEffects(), mood: settings.mood, exposure: settings.exposure };
  const comparePreset = Boolean(settings.fx && settings.preset);
  if (comparePreset) {
    const base = settings.preset.startsWith('my:')
      ? loadPresets().find(p => 'my:' + p.id === settings.preset)?.fx
      : presetOptions(settings.preset);
    engine.setEffects({ ...presetOptions('recital'), ...(base || {}), ...settings.noteLayout });
    $('ab-badge').textContent = t('fx.ab.badgePreset');
  } else {
    engine.setMood('recital');
    engine.setExposure(1.08);
    engine.setEffects({ ...presetOptions('recital'), ...settings.noteLayout });
    $('ab-badge').textContent = t('fx.ab.badge');
  }
  $('btn-fx-ab').classList.add('active');
  $('btn-fx-ab').setAttribute('aria-pressed', 'true');
  $('ab-badge').hidden = false;
}
function endAbCompare() {
  if (!abSnapshot) return;
  const snap = abSnapshot;
  abSnapshot = null;
  engine.setMood(snap.mood);
  engine.setExposure(snap.exposure);
  engine.setEffects(snap.fx);
  $('btn-fx-ab').classList.remove('active');
  $('btn-fx-ab').setAttribute('aria-pressed', 'false');
  $('ab-badge').hidden = true;
}
{
  const abBtn = $('btn-fx-ab');
  abBtn.addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    try { abBtn.setPointerCapture(e.pointerId); } catch {}
    startAbCompare();
  });
  abBtn.addEventListener('pointerup', endAbCompare);
  abBtn.addEventListener('pointercancel', endAbCompare);
  abBtn.addEventListener('lostpointercapture', endAbCompare);
  abBtn.addEventListener('blur', endAbCompare);
  abBtn.addEventListener('keydown', e => { if ((e.code === 'Space' || e.code === 'Enter') && !e.repeat) { e.preventDefault(); startAbCompare(); } });
  abBtn.addEventListener('keyup', e => { if (e.code === 'Space' || e.code === 'Enter') endAbCompare(); });
  window.addEventListener('blur', endAbCompare);
}

function activeInspectorTab() {
  return document.querySelector('#inspector [data-tab].active')?.dataset.tab || 'effects';
}
function syncPreviewAutoHide() {
  const card = $('fx-preview-card');
  const body = document.querySelector('#inspector .insp-body');
  if (!card || !body) return;
  const tab = activeInspectorTab();
  if (tab !== 'look' || $('inspector').hidden) {
    card.classList.remove('auto-hidden');
    return;
  }
  const bgGroup = $('look-bg-group');
  if (!bgGroup) { card.classList.remove('auto-hidden'); return; }
  // Hide the mini note preview once scrolled into scene background / mood / lighting (which it does not render)
  const relTop = bgGroup.getBoundingClientRect().top - body.getBoundingClientRect().top;
  const isHidden = card.classList.contains('auto-hidden');
  const pastNotes = isHidden ? (body.scrollTop > 80 && relTop <= 145) : (body.scrollTop > 120 && relTop <= 200);
  card.classList.toggle('auto-hidden', pastNotes);
}
document.querySelector('#inspector .insp-body')?.addEventListener('scroll', syncPreviewAutoHide, { passive: true });
function setInspector(open) {
  $('inspector').hidden = !open;
  $('btn-visuals').setAttribute('aria-expanded', String(open));
  if (!open) endAbCompare();
  const tab = activeInspectorTab();
  if ($('fx-preview-card')) $('fx-preview-card').hidden = tab !== 'effects' && tab !== 'look';
  syncPreviewAutoHide();
  if (open && (tab === 'effects' || tab === 'look')) ensurePreview();
  if (open) closeOverlays('inspector');
  requestAnimationFrame(layoutStage);
}
// one floating surface at a time (menus, look & effects panel, build queue): opening one closes the others, so nothing
// ever stacks on the right side (user 2026-11-21 and 2026-11-23)
function closeOverlays(keep) {
  closeAllSelects();
  if (keep !== 'menu') for (const m of document.querySelectorAll('details.menu[open]')) m.open = false;
  if (keep !== 'inspector' && !$('inspector').hidden) setInspector(false);
  if (keep !== 'queue' && queuePanelOpen) setQueueOpen(false);
}
$('btn-inspector-close').onclick = () => { setInspector(false); $('btn-visuals').focus(); };
// one pop-up at a time: a menu opening closes the other menus and the look & effects panel (they overlapped on the right
// and neither could be read, user 2026-11-21)
for (const menu of document.querySelectorAll('details.menu')) {
  menu.addEventListener('toggle', () => {
    if (!menu.open) return;
    for (const m of document.querySelectorAll('details.menu[open]')) if (m !== menu) m.open = false;
    closeOverlays('menu');
  });
}
$('btn-visuals').onclick = () => {
  const open = $('inspector').hidden;
  setInspector(open);
  // keyboard users land in the panel instead of tabbing past the whole top bar and stage to reach it
  if (open) document.querySelector('#inspector [data-tab].active')?.focus({ preventScroll: true });
};
document.querySelectorAll('[data-tab]').forEach(b => {
  b.onclick = () => {
    const tab = b.dataset.tab;
    document.querySelectorAll('[data-tab]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-selected', String(x === b)); });
    document.querySelectorAll('[data-panel]').forEach(p => {
      const on = p.dataset.panel === tab;
      p.classList.toggle('active', on);
      p.hidden = !on;
    });
    if ($('fx-preview-card')) $('fx-preview-card').hidden = tab !== 'effects' && tab !== 'look';
    syncPreviewAutoHide();
    if ((tab === 'effects' || tab === 'look') && !$('inspector').hidden) ensurePreview();
  };
});
// Keyboard arrow navigation for every ARIA tablist (mode switcher, inspector tabs, colour mode tabs)
for (const tl of document.querySelectorAll('[role="tablist"]')) {
  tl.addEventListener('keydown', e => {
    const tabs = [...tl.querySelectorAll('[role="tab"]:not(:disabled)')];
    const i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    let next = -1;
    if (e.key === 'ArrowRight') next = (i + 1) % tabs.length;
    else if (e.key === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = tabs.length - 1;
    if (next >= 0) { e.preventDefault(); tabs[next].focus(); tabs[next].click(); }
  });
}
$('btn-reset-all').onclick = async () => {
  if (!(await appConfirm({ title: t('confirm.resetTitle'), message: t('reset.ask'), confirmText: t('confirm.resetOk'), danger: true }))) return;
  pushUndo();
  manualColorTab = null;
  selectedStopIdx = 0;
  settings = handStudy ? mergeSettings({}) : resetSettings();
  applyAll();
  status(t('reset.done')); setTimeout(() => status(''), 2500);
};

// ---------- sound menu ----------
function syncSoundControls() {
  const s = settings.sound;
  $('snd-piano').checked = s.piano; $('snd-sustain').checked = s.sustain; $('snd-autolevel').checked = !!s.autoLevel;
  $('snd-volume').value = s.volume; $('snd-reverb').value = s.reverb; $('snd-tone').value = s.tone;
  applySound();
}
$('snd-piano').onchange = () => {
  settings.sound.piano = $('snd-piano').checked; persist();
  if (!settings.sound.piano) { stopAudio(); liveInstrument?.stop(); } else if (state.playing) startAudio().catch(() => {});
};
$('snd-sustain').onchange = async () => {
  settings.sound.sustain = $('snd-sustain').checked; persist();
  if (state.playing) { stopAudio(); await startAudio().catch(() => {}); }   // reload the notes with or without the pedal
  if (!settings.sound.sustain) for (let ch = 0; ch < 16; ch++) liveInstrument?.pedal(ch, 0);
};
$('snd-autolevel').onchange = async () => {
  settings.sound.autoLevel = $('snd-autolevel').checked; persist();
  if (state.playing) { stopAudio(); await startAudio().catch(() => {}); }
};
for (const [el, key] of [['snd-volume', 'volume'], ['snd-reverb', 'reverb'], ['snd-tone', 'tone']]) {
  $(el).oninput = () => { settings.sound[key] = +$(el).value; persist(); applySound(); };
}

// ---------- views: live / file / edit ----------
const VIEW_ORDER = ['live', 'file', 'edit'];
let viewSeq = 0;
function setView(view, { animate = false } = {}) {
  if (!VIEW_ORDER.includes(view)) view = { hands: 'file', vfx: 'live', midi: 'edit' }[view] || 'file';
  const seq = ++viewSeq;
  closeOverlays('inspector');   // a menu or the queue left open would float over the next view
  const moving = animate && view !== state.view && document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!moving) return applyView(view);
  document.documentElement.dataset.dir = VIEW_ORDER.indexOf(view) > VIEW_ORDER.indexOf(state.view) ? 'fwd' : 'back';
  let done = false;
  const run = () => { if (!done) { done = true; if (seq === viewSeq) applyView(view); } };
  const vt = document.startViewTransition(run);
  for (const p of [vt.ready, vt.finished, vt.updateCallbackDone]) p?.catch(() => {});   // a quick second change skips the animation
  setTimeout(run, 250);   // a hidden or busy page may hold the transition back: the view must still switch
}
function applyView(view) {
  const editor = $('midi-studio-iframe').contentWindow;
  if (state.view === 'edit' && view !== 'edit') {
    editor?.studioPause?.();                                            // stop the editor's music
    if (editor?.studioPlayhead) seekTo(editor.studioPlayhead());      // and keep its time
  }
  if (view !== 'file') pause();
  endAbCompare();
  if (view !== 'live') {
    liveCamCur = null;
    if (midiRec?.isRecording()) stopMidiRecording();
    stopLiveDemo();
    vkb?.releaseAll();
    engine.setLiveKeyPointer(null);
    releaseVirtualLiveSources();
  }
  state.view = view;
  app.dataset.view = view;
  document.querySelectorAll('[data-mode]').forEach(b => {
    const on = b.dataset.mode === (view === 'edit' ? 'file' : view);
    b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on));
  });
  applyLayers();
  if (view === 'live') {
    liveCamCur = null;
    engine.setLiveKeyPointer({
      onNoteOn(pid, pitch) {
        stopLiveDemo();
        warmupLiveAudio();
        liveNoteOn(`stage3d:${pid}`, pitch, vkb?.getVelocity() ?? 0.8, 0);
      },
      onNoteOff(pid) { liveNoteOff(`stage3d:${pid}`); },
    });
    if (!live.connected && vkb) {
      vkb.setOpen(true);
      vkb.setKeyboardEnabled(true);
    }
    if (vkb?.isOpen()) warmupLiveAudio();
    syncVkbColors();
    syncVkbUi();
    syncKeyLabels();
    renderDevices();
    seekTo(state.tMin);
    updateLiveHint();
  } else {
    syncKeyLabels();
  }
  if (view === 'edit') { setInspector(false); syncEditSongPill(); openEditor(); }
  if (view === 'live' && settings.camera in FOCUS_CAM_SIDES) setCameraPreset('auto', false);
  syncCameraButtons();
  syncEditSongPill();
  syncSafeGuide();
  syncExportDestUi();
  layoutStage();
  placeModeThumb();
}
function openEditor() {
  const iframe = $('midi-studio-iframe');
  const want = state.uploadId ? 'upload=' + encodeURIComponent(state.uploadId) : state.fixtureName ? 'fixture=' + encodeURIComponent(state.fixtureName) : '';
  const before = iframe.getAttribute('src');
  if (want && state.editorFor !== want) { iframe.src = `studio.html?${want}&t=${state.time.toFixed(2)}`; state.editorFor = want; }
  else if (!before) iframe.src = 'studio.html';
  else iframe.contentWindow?.studioSeek?.(state.time);
  if (iframe.getAttribute('src') !== before) $('midi-panel').classList.add('loading');
}
$('midi-studio-iframe').addEventListener('studio-ready', () => $('midi-panel').classList.remove('loading'));
document.querySelectorAll('[data-mode]').forEach(b => {
  b.onclick = () => { setView(b.dataset.mode, { animate: true }); };
});
$('btn-edit').onclick = () => {
  if (!state.motion && !state.midiAnalysis) { status(t('song.needFile')); $('midi-file-input').click(); return; }
  setView('edit', { animate: true });
};
$('btn-back-preview').onclick = () => setView('file', { animate: true });

// the glass lens slides under the chosen mode
const modeSeg = document.querySelector('.topbar .segmented[role=tablist]');
const modeThumb = modeSeg.appendChild(Object.assign(document.createElement('span'), { className: 'seg-thumb' }));
modeThumb.setAttribute('aria-hidden', 'true');
function placeModeThumb() {
  const b = modeSeg.querySelector('button.active');
  if (!b) return;
  modeThumb.style.width = `${b.offsetWidth}px`;
  modeThumb.style.transform = `translateX(${b.offsetLeft}px)`;
}
addEventListener('resize', placeModeThumb);
document.fonts?.ready.then(placeModeThumb);

// ---------- live piano (MIDI + virtual QWERTY/mouse + 3D click + MIDI recording) ----------
let vkb = null;
const midiRec = createLiveMidiRecorder();
let recTickTimer = null;
let lastRecordedTake = null;
let lastHeard = 0;
let midiPedalDown = false;
let vkbPedalDown = false;
let warmedRangeKey = '';
const activeLiveSources = new Map(); // sourceId -> { pitch, vel, channel }
const DEMO_NOTES = [
  // [pitch, startMs, durMs, vel]
  [53, 0, 1280, 0.72], [60, 75, 1180, 0.70], [64, 150, 950, 0.76], [67, 320, 420, 0.80], [69, 620, 380, 0.82], [72, 920, 420, 0.86],
  [55, 1360, 1260, 0.72], [62, 1435, 1160, 0.70], [71, 1510, 400, 0.82], [69, 1810, 360, 0.80], [67, 2100, 420, 0.82], [64, 2400, 360, 0.76],
  [52, 2710, 760, 0.72], [67, 2785, 650, 0.78], [71, 2940, 480, 0.82], [74, 3140, 420, 0.84],
  [57, 3460, 720, 0.74], [64, 3530, 640, 0.76], [72, 3680, 500, 0.84], [76, 3900, 440, 0.86],
  [48, 4210, 1650, 0.78], [55, 4300, 1540, 0.74], [64, 4390, 1440, 0.78], [71, 4490, 1340, 0.82], [74, 4600, 1220, 0.84], [79, 4740, 1100, 0.88],
];
const DEMO_PEDALS = [
  [0, true], [1320, false], [1360, true], [2670, false], [2710, true], [3420, false], [3460, true], [4170, false], [4210, true], [5920, false],
];
let demoTimers = [];
const demoActiveIds = new Set();

function pitchHeldCount(pitch) {
  let n = 0;
  for (const r of activeLiveSources.values()) if (r.pitch === pitch) n++;
  return n;
}

function warmupLiveAudio() {
  if (!settings.sound.piano || !vkb) return;
  const { lo, hi } = vkb.getVisibleRange();
  const key = `${lo}:${hi}`;
  if (warmedRangeKey === key && liveInstrument) return;
  warmedRangeKey = key;
  const notes = [];
  for (let p = lo; p <= hi; p++) notes.push({ pitch: p, vel: 0.78 });
  ensureAudio().then(bank => bank.prepare({ notes, pedals: [{ down: true }] })).catch(() => { warmedRangeKey = ''; });
}

function liveNoteOn(sourceId, pitch, vel = 0.8, channel = 0) {
  const p = Math.min(108, Math.max(21, Math.round(pitch)));
  const v = Math.min(1, Math.max(0.05, Number(vel) || 0.8));
  if (activeLiveSources.has(sourceId)) liveNoteOff(sourceId);
  const rec = { pitch: p, vel: v, channel };
  activeLiveSources.set(sourceId, rec);
  if (!sourceId.startsWith('demo:')) midiRec.noteOn(sourceId, p, v, channel);
  engine.triggerLiveNoteOn(p, v);
  vkb?.setPitchActive(p, true);
  if (!sourceId.startsWith('demo:')) state.liveNotesPlayed++;
  $('input-heard').classList.add('hit');
  $('input-heard-text').textContent = t('input.heard', { note: noteName(p) });
  clearTimeout(lastHeard);
  lastHeard = setTimeout(() => $('input-heard').classList.remove('hit'), 220);
  $('live-hint').hidden = true;
  if (settings.sound.piano) {
    const inst = liveInstrument;
    const spec = inst?.bank?.sampleFor({ pitch: p, vel: v });
    if (inst && spec && audioCtx?.state === 'running' && inst.bank.buffers.has(spec.file)) {
      inst.noteOn(sourceId, p, v, channel);
    } else {
      ensureAudio().then(async bank => {
        await bank.load(bank.sampleFor({ pitch: p, vel: v }));
        if (settings.sound.piano && activeLiveSources.get(sourceId) === rec) {
          liveInstrument.noteOn(sourceId, p, v, channel);
        }
      }).catch(err => fail(err));
    }
  }
}

function liveNoteOff(sourceId) {
  const rec = activeLiveSources.get(sourceId);
  if (!rec) return;
  activeLiveSources.delete(sourceId);
  if (!sourceId.startsWith('demo:')) midiRec.noteOff(sourceId);
  liveInstrument?.noteOff(sourceId, rec.channel);
  if (pitchHeldCount(rec.pitch) === 0) {
    engine.triggerLiveNoteOff(rec.pitch);
    vkb?.setPitchActive(rec.pitch, false);
  }
}

function releaseVirtualLiveSources() {
  for (const id of [...activeLiveSources.keys()]) {
    if (!id.startsWith('midi:')) liveNoteOff(id);
  }
  vkbPedalDown = false;
  syncLivePedal();
}

function syncLivePedal() {
  const anyDown = midiPedalDown || vkbPedalDown;
  midiRec.pedal(anyDown, 0);
  engine.setLivePedal(anyDown);
  $('pedal-glow').classList.toggle('active', anyDown && engine.getEffects().pedal);
  vkb?.setPedalVisual(anyDown);
  const ch0Pedal = vkbPedalDown || (midiPedalDown && settings.sound.sustain);
  if (settings.sound.piano) liveInstrument?.pedal(0, ch0Pedal ? 127 : 0);
}

function renderLiveTakeBar() {
  const bar = $('live-take-bar');
  if (!lastRecordedTake) { bar.hidden = true; return; }
  const dur = `${lastRecordedTake.durationSec.toFixed(1)}s`;
  $('live-take-title').textContent = t('live.rec.ready', { n: lastRecordedTake.noteCount, dur });
  bar.hidden = false;
}
function hideLiveTakeBar() {
  $('live-take-bar').hidden = true;
}
function startMidiRecording() {
  stopLiveDemo();
  hideLiveTakeBar();
  lastRecordedTake = null;
  warmupLiveAudio();
  midiRec.start(midiPedalDown || vkbPedalDown);
  vkb?.setRecordingState(midiRec.getStats());
  clearInterval(recTickTimer);
  recTickTimer = setInterval(() => vkb?.setRecordingState(midiRec.getStats()), 200);
}
function stopMidiRecording() {
  clearInterval(recTickTimer);
  recTickTimer = null;
  const take = midiRec.stop();
  vkb?.setRecordingState(midiRec.getStats());
  if (!take) {
    status(t('live.rec.empty'));
    setTimeout(() => { if ($('hud-status').textContent === t('live.rec.empty')) status(''); }, 2400);
    return null;
  }
  lastRecordedTake = take;
  renderLiveTakeBar();
  return take;
}
function toggleMidiRecording() {
  if (midiRec.isRecording()) stopMidiRecording();
  else startMidiRecording();
}

function syncVkbUi() {
  if (!vkb) return;
  const btn = $('stage-vkb');
  const open = vkb.isOpen();
  if (btn) {
    btn.classList.toggle('active', open);
    btn.setAttribute('aria-expanded', String(open));
  }
  if ($('stage-demo')) $('stage-demo').hidden = open;
}

const live = createLiveInput({
  onNoteOn(id, note) { liveNoteOn(`midi:${id}`, note.pitch, note.vel, note.channel); },
  onNoteOff(id) { liveNoteOff(`midi:${id}`); },
  onPedal(channel, down, anyDown) {
    midiPedalDown = anyDown;
    syncLivePedal();
    if (channel !== 0 && settings.sound.piano && settings.sound.sustain) liveInstrument?.pedal(channel, down ? 127 : 0);
  },
  onDevices: renderDevices,
});

vkb = createVirtualKeyboard($('vkb-dock'), {
  t,
  noteName: p => formatNoteName(p, settings.noteLabels.format),
  onNoteOn(id, pitch, vel) {
    stopLiveDemo();
    warmupLiveAudio();
    liveNoteOn(id, pitch, vel, 0);
  },
  onNoteOff(id) { liveNoteOff(id); },
  onPedalChange(down) {
    vkbPedalDown = Boolean(down);
    if (down) warmupLiveAudio();
    syncLivePedal();
  },
  onLayoutResize() { syncVkbUi(); layoutStage(); },
  onFocusToggle(next) {
    if (settings.camera !== 'auto') {
      settings.camera = 'auto';
      lastCameraPreset = 'auto';
      videoZoom = 1;
      syncCameraButtons();
      persist();
      return true;
    }
    return next;
  },
  onPlayDemoToggle: () => toggleLiveDemo(),
  onRecordToggle: () => toggleMidiRecording(),
  onStateChange() {
    syncVkbUi();
    syncKeyLabels();
    updateLiveHint();
    renderDevices();
    if (state.view === 'live' && vkb.isOpen()) warmupLiveAudio();
  },
  canCaptureKeyboard: () => state.view === 'live' && $('welcome').hidden && !document.querySelector('dialog[open]') && !document.querySelector('.menu[open]'),
});
syncVkbColors();
syncVkbUi();

function renderDevices(list = [], chosen = live.chosen) {
  const host = $('device-list');
  host.innerHTML = '';
  if (list.length) {
    for (const d of [{ name: 'all', label: t('live.all') }, ...list.map(x => ({ name: x.name, label: x.name, sub: x.manufacturer }))]) {
      const b = Object.assign(document.createElement('button'), { type: 'button', className: 'choice-btn' });
      b.classList.toggle('active', d.name === chosen);
      b.setAttribute('aria-pressed', String(d.name === chosen));
      b.innerHTML = `<span></span>${d.sub ? '<small></small>' : ''}`;
      b.firstChild.textContent = d.label;
      if (d.sub) b.lastChild.textContent = d.sub;
      b.onclick = () => live.select(d.name);
      host.appendChild(b);
    }
  }
  const names = live.deviceNames();
  const hasMidi = names.length > 0;
  const virtualOn = !hasMidi && vkb?.isOpen();
  $('input-status').textContent = hasMidi ? t('input.connected', { name: names.join(', ') }) : t('input.none');
  $('input-status').className = 'status-note ' + (hasMidi ? 'ok' : 'warn');
  $('device-name').textContent = hasMidi
    ? (live.chosen === 'all' && names.length > 1 ? t('live.all') : names[0])
    : (virtualOn ? t('live.virtual') : t('live.none'));
  $('device-pill').classList.toggle('on', hasMidi);
  $('device-pill').classList.toggle('virtual', Boolean(virtualOn));
  updateLiveHint();
}
function updateLiveHint() {
  const hide = state.view !== 'live' || state.liveNotesPlayed > 0 || exporter.recording;
  $('live-hint').hidden = hide;
  if (hide) return;
  if (live.connected) {
    $('live-hint').textContent = t('live.hint');
  } else if (vkb?.isOpen()) {
    $('live-hint').textContent = t(vkb.getState().layout === 'oneRow' ? 'live.hint.vkb.one' : 'live.hint.vkb');
  } else {
    $('live-hint').textContent = t('live.hint.none');
  }
}
async function findDevices() {
  if (!live.supported()) { $('input-status').textContent = t('input.nomidi'); $('input-status').className = 'status-note warn'; return; }
  try { ensureAudio().catch(() => {}); await live.connect(); }
  catch (err) {
    $('input-status').textContent = /Security|NotAllowed/.test(err.name) ? t('input.denied') : err.message;
    $('input-status').className = 'status-note warn';
  }
  if (!live.connected) document.querySelector('#input-dialog .tips').open = true;   // nothing found: show how to connect
}
function openInputDialog() {
  const d = $('input-dialog');
  if (!d.open) d.showModal();
  renderDevices();
  findDevices();
}
$('device-pill').onclick = openInputDialog;
$('btn-find-devices').onclick = findDevices;
function setDemoUi(playing) {
  vkb?.setDemoPlaying(playing);
  $('stage-demo').classList.toggle('playing', playing);
  $('stage-demo').setAttribute('aria-pressed', String(playing));
  $('stage-demo-text').textContent = t(playing ? 'vkb.demo.stop' : 'vkb.demo');
}
function stopLiveDemo() {
  const wasRunning = demoTimers.length > 0 || demoActiveIds.size > 0;
  for (const id of demoTimers) clearTimeout(id);
  demoTimers = [];
  for (const id of [...demoActiveIds]) liveNoteOff(id);
  demoActiveIds.clear();
  if (wasRunning) {
    vkbPedalDown = Boolean(vkb?.getState().pedalDown);
    syncLivePedal();
  }
  setDemoUi(false);
}
async function triggerLiveDemo() {
  stopLiveDemo();
  setDemoUi(true);
  if (settings.sound.piano) {
    try {
      const bank = await ensureAudio();
      await bank.prepare({ notes: DEMO_NOTES.map(([pitch, , , vel]) => ({ pitch, vel })), pedals: [{ down: true }] });
    } catch (err) { fail(err); }
  }
  if (!$('stage-demo').classList.contains('playing')) return; // cancelled while loading audio
  for (const [at, down] of DEMO_PEDALS) {
    demoTimers.push(setTimeout(() => {
      vkbPedalDown = down || Boolean(vkb?.getState().pedalDown);
      syncLivePedal();
    }, at));
  }
  DEMO_NOTES.forEach(([pitch, at, dur, vel], idx) => {
    const srcId = `demo:${idx}:${pitch}`;
    demoTimers.push(setTimeout(() => {
      demoActiveIds.add(srcId);
      liveNoteOn(srcId, pitch, vel, 0);
    }, at));
    demoTimers.push(setTimeout(() => {
      demoActiveIds.delete(srcId);
      liveNoteOff(srcId);
    }, at + dur));
  });
  demoTimers.push(setTimeout(() => stopLiveDemo(), 6050));
}
function toggleLiveDemo() {
  if ($('stage-demo').classList.contains('playing')) stopLiveDemo();
  else triggerLiveDemo();
}
function syncFocusButtons() {
  if (!handStudy) return;
  for (const b of document.querySelectorAll('[data-wrist]')) {
    b.hidden = !wristCam;
    const camId = { both: 'focusBoth', left: 'focusLeft', right: 'focusRight' }[b.dataset.wrist];
    const active = settings.camera === camId;
    b.classList.toggle('on', active);
    b.setAttribute('aria-pressed', String(active));
    b.textContent = pick(focusNames, b.dataset.wrist);
    b.title = getLang() === 'en' ? 'Hand preview · settings only apply to this tab' : 'ทดลองดูมือ · การตั้งค่ามีผลเฉพาะแท็บนี้';
  }
}
if (handStudy) {
  for (const side of Object.keys(focusNames)) {
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'chip file-only' });
    b.dataset.wrist = side;
    b.onclick = () => {
      focusSide = side;
      setCameraPreset({ both: 'focusBoth', left: 'focusLeft', right: 'focusRight' }[side], false);
      b.blur();
    };
    $('top-view')?.before(b);
  }
}
$('stage-grand').onclick = () => { $('stage-grand').blur(); setCameraPreset('grand'); };
if ($('top-view')) $('top-view').onclick = () => {
  $('top-view').blur();
  if (settings.camera === 'top') setCameraPreset(preTopPreset === 'top' ? 'auto' : preTopPreset);
  else {
    preTopPreset = settings.camera === 'custom' ? lastCameraPreset : settings.camera;
    setCameraPreset('top');
  }
};
for (const [id, factor] of [['stage-near', 0.84], ['stage-far', 1 / 0.84]]) {
  $(id).onclick = () => {
    $(id).blur();
    if (VIDEO_CAMS.includes(settings.camera)) {
      videoZoom = Math.max(0.55, Math.min(2.2, videoZoom * factor));
      applyVideoCamera(); engine.draw(); syncCameraSliders();
      return;
    }
    const distance = Math.max(0.16, Math.min(5.0, engine.getCameraState().distance * factor));
    engine.setCameraState({ distance });
    syncCameraSliders();
  };
}
$('stage-vkb').onclick = () => { $('stage-vkb').blur(); vkb?.setOpen(!vkb.isOpen()); };
$('stage-demo').onclick = () => { $('stage-demo').blur(); toggleLiveDemo(); };
$('btn-live-demo').onclick = () => {
  $('input-dialog').close();
  vkb?.setOpen(true);
  vkb?.setKeyboardEnabled(true);
  warmupLiveAudio();
  updateLiveHint();
  renderDevices();
  layoutStage();
};
$('input-dialog').addEventListener('close', () => {
  if (state.view === 'live' && vkb?.isOpen()) warmupLiveAudio();
});
$('live-take-open').onclick = () => {
  if (!lastRecordedTake) return;
  const f = lastRecordedTake.file;
  hideLiveTakeBar();
  handleMidiFile(f);
};
$('live-take-save').onclick = async () => {
  if (!lastRecordedTake) return;
  const btn = $('live-take-save');
  btn.disabled = true;
  try {
    const outName = state.customExportName ? `${effectiveExportStem()}.mid` : lastRecordedTake.filename;
    const saved = await saveExportFile(lastRecordedTake.blob, outName);
    showExportToast(saved);
  } catch (err) {
    status(t('record.failed', { msg: friendlyError(err) }), 'error');
  } finally {
    btn.disabled = false;
  }
};
$('live-take-close').onclick = hideLiveTakeBar;

// ---------- MIDI file: curated library, opening a file, generating hands ----------
const CURATED_ORDER = [
  'keytyr-boyd-full-v8-own-weighted',
  'yang-noi-bigass-full-v8-natural',
];
const CURATED_SET = new Set(CURATED_ORDER);
const SONG_NAMES = {
  'boyd-marisa-full-v4-hold-steady': 'สักวันหนึ่ง · Boyd / Marisa (v4)',
  'keytyr-boyd-full-v8-own-weighted': 'สักวันหนึ่ง · Boyd / Marisa',
  'keytyr-boyd-full-v7-own-weighted': 'สักวันหนึ่ง · KEYTYR (ท่าแขน v7)',
  'keytyr-boyd-full-own-weighted': 'สักวันหนึ่ง · KEYTYR (รุ่นทดลอง)',
  'boyd-marisa-full-v4-calm': 'สักวันหนึ่ง · นิ้วนิ่งขึ้น (ทดลอง)',
  'yang-noi-bigass-full-v8-natural': 'อย่างน้อย · Big Ass',
  'boyd-marisa-full-v4-v8-natural-weighted': 'สักวันหนึ่ง · เทียบมือรุ่นก่อน',
};
const SONG_NAMES_EN = {
  'boyd-marisa-full-v4-hold-steady': 'Sak Wan Nueng · Boyd / Marisa (v4)',
  'keytyr-boyd-full-v8-own-weighted': 'Sak Wan Nueng · Boyd / Marisa',
  'keytyr-boyd-full-v7-own-weighted': 'Sak Wan Nueng · KEYTYR (arm v7)',
  'keytyr-boyd-full-own-weighted': 'Sak Wan Nueng · KEYTYR (test)',
  'boyd-marisa-full-v4-calm': 'Sak Wan Nueng · calmer fingers (test)',
  'yang-noi-bigass-full-v8-natural': 'Yang Noi · Big Ass',
  'boyd-marisa-full-v4-v8-natural-weighted': 'Sak Wan Nueng · older hands',
};
const fixtureMeta = new Map();
function syncFixtureMeta() {
  fixtureMeta.clear();
  for (const f of allFixtures) if (f?.name) fixtureMeta.set(f.name, f);
}
const songName = id => fixtureMeta.get(id)?.title || (getLang() === 'en' && SONG_NAMES_EN[id]) || SONG_NAMES[id] || id;
let allFixtures = [];
let showDevSongs = DEV_UI;
const isBuiltFixture = f => {
  const name = typeof f === 'string' ? f : f?.name;
  if (typeof name !== 'string') return false;
  return name.startsWith('studio-') || (typeof f === 'object' && !!f?.isUserSong);
};
// the song the app opens on: a curated one, else the newest library song (the list comes newest first). Engine bench
// takes (vb-* and other dev files) only when there is nothing else: the app opened on an 8 s bench take (2026-11-26).
const defaultSong = () => CURATED_ORDER.find(n => allFixtures.some(f => f.name === n))
  || allFixtures.find(f => isBuiltFixture(f))?.name || allFixtures[0]?.name;

function syncEditSongPill() {
  const label = state.fileLabel || (state.fixtureName ? songName(state.fixtureName) : '');
  const pill = $('edit-song-pill');
  if (pill) { pill.textContent = label; pill.title = label; }
  const sumLbl = $('song-summary-label');
  if (sumLbl) {
    sumLbl.textContent = label || t('song');
    const sum = sumLbl.parentElement;
    if (sum) sum.title = label ? `${t('song.pick')} — ${label}` : t('song.pick');
  }
  document.title = label && state.view !== 'live' ? `${label} — KEYTYR` : 'KEYTYR';
}

function formatSongTime(epochSec) {
  if (!epochSec || !Number.isFinite(Number(epochSec))) return '';
  const ts = Number(epochSec);
  const diff = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (diff < 60) return t('song.time.justNow');
  if (diff < 3600) return t('song.time.minsAgo', { m: Math.max(1, Math.floor(diff / 60)) });
  const d = new Date(ts * 1000);
  const now = new Date();
  const locale = getLang() === 'en' ? 'en-GB' : 'th-TH';
  const hhmm = d.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', hour12: false });
  if (d.toDateString() === now.toDateString()) return t('song.time.today', { t: hhmm });
  if (diff < 86400) return t('song.time.hoursAgo', { h: Math.max(1, Math.floor(diff / 3600)) });
  return `${d.toLocaleDateString(getLang() === 'en' ? 'en-US' : 'th-TH', { day: 'numeric', month: 'short' })} ${hhmm}`;
}

async function applyEmptyStage() {
  pause();
  trial = null; showTrialBar();
  state.uploadId = null; state.midiAnalysis = null; state.fixtureName = ''; state.fileLabel = ''; state.customExportName = '';
  await applyMotion(previewMotion({ notes: [], pedals: [] }));
  $('build-card').hidden = true;
  syncEditSongPill();
  syncExportDestUi();
  status('');
}

async function deleteSongEntry(f) {
  const title = songName(f.name);
  if (!(await appConfirm({ title: t('confirm.deleteTitle'), message: t('song.deleteAsk', { name: title }), confirmText: t('confirm.deleteOk'), danger: true }))) return;
  try {
    await Bridge.deleteFixture(f.name);
    allFixtures = allFixtures.filter(x => x.name !== f.name);
    delete SONG_NAMES[f.name];
    delete SONG_NAMES_EN[f.name];
    status(t('song.deleted'), 'ok');
    setTimeout(() => status(''), 2500);
    if (state.fixtureName === f.name) {
      const next = defaultSong();
      if (next) await loadFixture(next);
      else await applyEmptyStage();
    }
    renderSongList();
  } catch (e) {
    fail(e);
  }
}

async function renameSongEntry(f) {
  const current = songName(f.name);
  const next = await appRename({ value: current });
  if (!next || next === current) return;
  return saveSongName(f, next);
}
async function saveSongName(f, next) {
  try {
    await Bridge.renameFixture(f.name, next);
    f.title = next;
    if (SONG_NAMES[f.name]) SONG_NAMES[f.name] = next;
    if (SONG_NAMES_EN[f.name]) SONG_NAMES_EN[f.name] = next;
    if (state.fixtureName === f.name) {
      state.fileLabel = next;
      syncEditSongPill();
      syncExportDestUi();
    }
    renderSongList();
    status(t('song.renamed'), 'ok');
    setTimeout(() => status(''), 2500);
  } catch (e) {
    fail(e);
  }
}

function renderSongList() {
  syncFixtureMeta();
  const host = $('song-list');
  if (!host) return;
  host.innerHTML = '';

  const sortMode = settings.songSort === 'name' ? 'name' : 'newest';
  document.querySelectorAll('[data-song-sort]').forEach(b => b.classList.toggle('active', b.dataset.songSort === sortMode));

  const qInput = $('song-search');
  const q = (qInput?.value || '').trim().toLowerCase();
  if ($('btn-song-search-clear')) $('btn-song-search-clear').hidden = !q;

  const byName = new Map(allFixtures.map(f => [f.name, f]));
  const curated = CURATED_ORDER.filter(n => byName.has(n)).map(n => byName.get(n));
  const built = allFixtures.filter(f => !CURATED_SET.has(f.name) && isBuiltFixture(f));
  const dev = allFixtures.filter(f => !CURATED_SET.has(f.name) && !isBuiltFixture(f));

  const visibleDev = showDevSongs
    ? dev
    : (state.fixtureName && dev.some(f => f.name === state.fixtureName) ? [byName.get(state.fixtureName)] : []);
  const devRow = $('song-dev-row');
  if (devRow) {
    devRow.hidden = !DEV_UI || dev.length === 0;
    $('song-dev-label').textContent = t('song.showDev', { n: dev.length });
    $('chk-show-dev-songs').checked = showDevSongs;
  }

  const pool = [...built, ...curated, ...visibleDev];
  if (!pool.length) {
    const empty = document.createElement('div');
    empty.className = 'song-empty';
    empty.innerHTML = `<strong>${t('song.empty')}</strong><p>${t('song.emptyHint')}</p>`;
    const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'btn primary full-width', textContent: t('song.open') });
    openBtn.onclick = () => { $('songs').open = false; $('midi-file-input').click(); };
    empty.append(openBtn);
    host.append(empty);
    return;
  }

  const locale = getLang() === 'en' ? 'en' : 'th';
  const sortItems = list => list.slice().sort((a, b) => sortMode === 'name'
    ? songName(a.name).localeCompare(songName(b.name), locale)
    : ((b.createdAt || b.mtime || 0) - (a.createdAt || a.mtime || 0)) || songName(a.name).localeCompare(songName(b.name), locale));
  const filterItems = list => !q ? list : list.filter(f => {
    const title = songName(f.name).toLowerCase();
    return title.includes(q) || f.name.toLowerCase().includes(q) || (f.rangeLabel || '').toLowerCase().includes(q);
  });

  // "Latest" marks the newest real song; experiment files from the engine bench never take it
  const newestItem = [...built, ...curated].reduce((best, f) => (!best || (f.createdAt || f.mtime || 0) > (best.createdAt || best.mtime || 0)) ? f : best, null);
  const newestName = newestItem?.name || '';

  // one card per song: click the card to open it, click the name to type a new one, X to delete (user 2026-11-23)
  const appendRow = f => {
    const row = document.createElement('div');
    const active = f.name === state.fixtureName;
    row.className = 'choice-btn song-pick song-row' + (active ? ' active' : '');
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', String(active));
    row.tabIndex = 0;
    row.dataset.fixture = f.name;
    const open = () => { $('songs').open = false; loadFixture(f.name).catch(e => fail(e)); };
    row.onclick = e => { if (!e.target.closest('input,button')) open(); };
    row.onkeydown = e => {
      if (e.target !== row) return;
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
      else if (e.key === 'F2') { e.preventDefault(); startRename(); }
      else if (e.key === 'Delete') { e.preventDefault(); deleteSongEntry(f); }
    };

    const top = document.createElement('div');
    top.className = 'song-row-top';
    const titleEl = document.createElement('span');
    titleEl.className = 'song-row-title';
    titleEl.textContent = songName(f.name);
    titleEl.title = t('song.renameHint');
    titleEl.ondblclick = e => { e.stopPropagation(); startRename(); };
    top.append(titleEl);
    function startRename() {
      if (top.querySelector('.song-title-input')) return;
      const input = Object.assign(document.createElement('input'), { type: 'text', className: 'song-title-input', value: songName(f.name), maxLength: 120 });
      input.setAttribute('aria-label', t('song.rename'));
      titleEl.hidden = true;
      top.insertBefore(input, titleEl);
      input.focus(); input.select();
      let done = false;
      const finish = save => {
        if (done) return; done = true;
        const next = input.value.trim();
        input.remove(); titleEl.hidden = false;
        if (save && next && next !== songName(f.name)) { titleEl.textContent = next; saveSongName(f, next); }
        row.focus();
      };
      input.onkeydown = e => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); finish(true); }
        else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
      };
      input.onclick = e => e.stopPropagation();
      input.onblur = () => finish(true);
    }
    if (f.name === newestName && pool.length >= 1) {
      const nb = document.createElement('span');
      nb.className = 'song-badge-new';
      nb.textContent = t('song.latest');
      top.append(nb);
    }
    if (f.isTrial) {
      const tb = document.createElement('span');
      tb.className = 'song-badge-trial';
      tb.textContent = f.rangeLabel ? f.rangeLabel : t('queue.scope.trial');
      top.append(tb);
    }
    const acts = document.createElement('span');
    acts.className = 'song-row-acts';
    const renBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'bare song-rename', title: t('song.rename') });
    renBtn.setAttribute('aria-label', `${t('song.rename')}: ${songName(f.name)}`);
    renBtn.innerHTML = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>';
    renBtn.onclick = e => { e.stopPropagation(); startRename(); };
    const delBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'bare song-del', title: t('song.delete') });
    delBtn.setAttribute('aria-label', `${t('song.delete')}: ${songName(f.name)}`);
    delBtn.innerHTML = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    delBtn.onclick = e => { e.stopPropagation(); deleteSongEntry(f); };
    acts.append(renBtn, delBtn);
    top.append(acts);

    const parts = [
      formatSongTime(f.createdAt || f.mtime),
      f.durationSec ? formatDur(f.durationSec) : '',
      f.sizeMB ? `${f.sizeMB} MB` : '',
    ].filter(Boolean);
    row.append(top);
    if (parts.length) {
      const metaEl = document.createElement('span');
      metaEl.className = 'song-row-meta';
      metaEl.textContent = parts.join(' · ');
      row.append(metaEl);
    }
    host.append(row);
  };

  if (q) {
    const matches = sortItems(filterItems(pool));
    if (!matches.length) {
      const none = document.createElement('p');
      none.className = 'empty-note';
      none.textContent = t('song.noMatch');
      host.append(none);
      return;
    }
    for (const f of matches) appendRow(f);
    return;
  }

  const groups = [
    [t('song.built'), built],
    [t('song.songs'), curated],
    [t('song.trials'), visibleDev],
  ].filter(([, list]) => list.length > 0);
  const showHeads = groups.length > 1 || (groups[0] && groups[0][0] !== t('song.songs'));
  for (const [label, list] of groups) {
    if (showHeads) {
      const h = document.createElement('div');
      h.className = 'song-group-head';
      h.textContent = label;
      host.append(h);
    }
    for (const f of sortItems(list)) appendRow(f);
  }
}
$('chk-show-dev-songs').onchange = () => {
  showDevSongs = $('chk-show-dev-songs').checked;
  renderSongList();
};
document.querySelectorAll('[data-song-sort]').forEach(b => {
  b.onclick = () => { settings.songSort = b.dataset.songSort; persist(); renderSongList(); };
});
$('song-search').addEventListener('input', () => renderSongList());
$('btn-song-search-clear').onclick = () => { $('song-search').value = ''; $('song-search').focus(); renderSongList(); };
$('songs').addEventListener('toggle', () => { if ($('songs').open) setTimeout(() => $('song-search')?.focus(), 20); });
let showJointAngles = false;
function updateJointAngles() {
  const box = $('n7-angles'), m = state.motion;
  box.hidden = !showJointAngles || $('n7-review').hidden || state.view!=='file' || !m?.hands;
  if (box.hidden) return;
  const i = Math.max(0, Math.min(m.frameCount-1, Math.round((state.time-m.t0)/m.step)));
  const lines = ['Rig °   MCP  PIP  DIP'];
  for (const side of ['L','R']) {
    if ((settings.camera==='focusLeft' && side==='R') || (settings.camera==='focusRight' && side==='L')) continue;
    const q = m.hands[side].dofs[i];
    for (let f=2;f<=5;f++) {
      const k = 13+3*(f-1);
      const values = q.slice(k,k+3).map(a=>String(Math.round(a*180/Math.PI)).padStart(5)).join('');
      lines.push(side+f+'    '+values);
    }
  }
  box.textContent = lines.join('\n');
}
function syncHandReview() {
  const panel = $('n7-review');
  const match = /^studio-n7-(conan|liszt|schubert|mozart)-(v2|v411|flow|arch|place|stay|glide)$/.exec(state.fixtureName);
  const v5Match = !match && /^v5b-([a-z0-9]+)-([A-Za-z0-9_]+)$/.exec(state.fixtureName);
  panel.hidden = !(match || v5Match);
  updateJointAngles();
  if (v5Match) {
    const [, song, prof] = v5Match;
    const id = (s, v) => 'v5b-' + s + '-' + v;
    const exists = (s, v) => allFixtures.some(f => f.name === id(s, v));
    async function switchV5(s, v) {
      const next = id(s, v);
      if (!exists(s, v) || next === state.fixtureName) return;
      const resume = state.playing, time = state.time, zoom = videoZoom;
      const spd = $('speed-select') ? $('speed-select').value : '1';
      const camPreset = settings.camera;
      const savedCam = engine.getCameraState ? engine.getCameraState() : null;
      pause();
      await loadFixture(next);
      if (next !== state.fixtureName) return;
      if ($('speed-select')) {
        $('speed-select').value = spd;
        $('speed-select').dispatchEvent(new Event('change'));
      }
      videoZoom = zoom;
      seekTo(s === song ? Math.max(state.tMin, Math.min(state.tMax, time)) : state.tMin + 1);
      if (camPreset === 'custom' && savedCam) {
        setCameraPreset('custom', false, true);
        engine.setCameraState(savedCam, false);
        engine.draw();
      } else {
        setCameraPreset(camPreset, false);
        applyVideoCamera();
        engine.draw();
      }
      if (resume) await play();
    }
    panel.replaceChildren();
    function v5Group(options, selected, choose) {
      const row = document.createElement('span');
      for (const [value, label] of Object.entries(options)) {
        const b = document.createElement('button');
        b.textContent = label;
        b.setAttribute('aria-pressed', String(value === selected));
        b.onclick = async () => {
          try { await choose(value); } catch (error) { status(error.message, 'error'); }
        };
        row.append(b);
      }
      panel.append(row);
    }
    const songLabels = {
      mozart:'Mozart', fujii:'Fujii', schubert:'Schubert', liszt:'Liszt',
      titanic:'Titanic', conan:'Conan', onlymonday:'OnlyMon', bigass:'BigAss',
      chopin:'Chopin', bach:'Bach', debussy:'Debussy', rachmaninoff:'Rach', brahms:'Brahms', beethoven:'Beeth',
    };
    const availSongs = {};
    for (const [k, lbl] of Object.entries(songLabels)) {
      if (allFixtures.some(f => f.name.startsWith('v5b-' + k + '-'))) availSongs[k] = lbl;
    }
    if (Object.keys(availSongs).length > 1) {
      v5Group(availSongs, song, s => {
        const targetProf = exists(s, prof) ? prof : (['G_best','F_clear','B_plan','A_glide'].find(p => exists(s, p)) || prof);
        return switchV5(s, targetProf);
      });
    }
    const profLabels = {
      A_glide:'A Glide', B_plan:'B +Slot', C_phrase:'C Phrase', D_depth:'D +Depth',
      E_memory:'E +Mem', F_clear:'F Full V5', G_best:'G Best V5',
    };
    const availProfs = {};
    for (const [k, lbl] of Object.entries(profLabels)) {
      if (exists(song, k)) availProfs[k] = lbl;
    }
    v5Group(availProfs, prof, v => switchV5(song, v));
    v5Group({
      pianistPov:'POV', focusLeft:'Left', focusRight:'Right', focusBoth:'Both',
      sideCinema:'Side', fingerDetail:'Detail', top:'Top',
    }, settings.camera, idCam => { setCameraPreset(idCam, false); syncHandReview(); });
    const curSpd = $('speed-select') ? String(+$('speed-select').value) : '1';
    v5Group({ '1':'1×', '0.5':'0.5×', '0.25':'0.25×' }, curSpd, spd => {
      if ($('speed-select')) {
        $('speed-select').value = spd;
        $('speed-select').dispatchEvent(new Event('change'));
      }
      syncHandReview();
    });
    v5Group({ angles:'MCP/PIP/DIP' }, showJointAngles ? 'angles' : '', () => {
      showJointAngles = !showJointAngles;
      syncHandReview();
    });
    return;
  }
  if (!match) return;
  const [,song,take] = match;
  const id = (s,v) => 'studio-n7-'+s+'-'+v;
  const exists = (s,v) => allFixtures.some(f=>f.name===id(s,v));
  async function switchTake(s,v) {
    const next = id(s,exists(s,v)?v:(v==='stay'||v==='glide') && exists(s,'place')?'place':'flow');
    if (next===state.fixtureName) return;
    const resume = state.playing, time = state.time, zoom = videoZoom;
    pause();
    await loadFixture(next);
    if (next!==state.fixtureName) return;
    videoZoom = zoom;
    seekTo(s===song?time:state.tMin+1);
    if (resume) await play();
  }
  panel.replaceChildren();
  function group(options,selected,choose) {
    const row = document.createElement('span');
    for (const [value,label] of Object.entries(options)) {
      const b = document.createElement('button');
      b.textContent=label;
      b.setAttribute('aria-pressed',String(value===selected));
      b.onclick=async()=>{
        try { await choose(value); } catch(error) { status(error.message,'error'); }
      };
      row.append(b);
    }
    panel.append(row);
  }
  group({conan:'Conan',liszt:'Liszt',schubert:'Schubert',mozart:'Mozart'},song,s=>switchTake(s,take));
  const versions = {v2:'V2',v411:'V4.1.1',flow:'Flow',arch:'Arch',place:'Place',stay:'Stay',glide:'Route'};
  for (const v of Object.keys(versions)) if (!exists(song,v)) delete versions[v];
  group(versions,take,v=>switchTake(song,v));
  group(getLang()==='en' ? {focusLeft:'Left',focusBoth:'Both',focusRight:'Right'} :
    {focusLeft:'ซ้าย',focusBoth:'สองมือ',focusRight:'ขวา'},settings.camera,id=>setCameraPreset(id,false));
  group({angles:getLang()==='en'?'Angles':'องศา'},showJointAngles?'angles':'',()=>{
    showJointAngles=!showJointAngles;
    syncHandReview();
  });
  group({natural6:'Natural 6',natural7:'Natural 7'},settings.layers.handStyle,async style=>{
    settings.layers.handStyle=style;
    settings.layers.hands=true;
    await applyLayers();
  });
}
async function applyMotion(m) {
  pause();
  state.motion = m;
  syncHandReview();
  state.tMin = m.t0 || 0;
  state.tMax = state.tMin + (m.step || 1 / 120) * Math.max(1, (m.frameCount || 1) - 1);
  state.time = state.tMin;
  state.clip.enabled = false;
  state.clip.start = Math.max(state.tMin, 0);
  state.clip.end = state.tMax;
  Object.assign($('scrubber'), { min: state.tMin, max: state.tMax, value: state.time });
  const loaded = await engine.loadMotion(m);
  syncClipUi();
  autoCam = buildAutoCamera(m, engine.keyX);
  wristCam = m?.hands ? buildWristCamera(m) : null;
  povCam = buildPianistPovCamera(m, engine.keyX);
  videoZoom = 1;
  if (settings.camera in FOCUS_CAM_SIDES && !wristCam) settings.camera = 'auto';
  syncCameraButtons();
  applyVideoCamera();
  await applyLayers();
  updateTime(loaded.info);
  return loaded;
}
// each open takes a ticket: a slower earlier open that finishes late is dropped, so name and stage always match
let openSeq = 0;
async function loadFixture(name) {
  const seq = ++openSeq;
  status(t('loading.song', { name: songName(name) }), 'busy');
  stageFrame.classList.add('is-loading');
  let motion;
  try { motion = await Bridge.loadMotion(name); }
  finally { if (seq === openSeq) stageFrame.classList.remove('is-loading'); }
  if (seq !== openSeq) return;
  trial = null; showTrialBar();
  state.uploadId = null; state.midiAnalysis = null; state.fixtureName = name; state.fileLabel = songName(name); state.customExportName = '';
  renderSongList();
  syncEditSongPill();
  const loaded = await applyMotion(motion);
  $('build-card').hidden = true;
  status(loaded.hasHands ? '' : t('no.hands'));
  syncExportDestUi();
  if (state.view === 'edit') openEditor();
}
// a lightweight playable preview (notes and keys, no hands) from /api/analyze-midi
function previewMotion(res) {
  const notes = res.notes || [], fps = 24;
  const end = Math.max(2, ...notes.map(n => n.off || n.on || 0)) + 0.5;
  const frameCount = Math.max(24, Math.ceil(end * fps));
  const anglesRad = Array.from({ length: frameCount }, () => new Array(88).fill(0));
  const contacts = notes.map((n, i) => {
    const ki = n.pitch - 21, ang = [1, 3, 6, 8, 10].includes(n.pitch % 12) ? 0.07 : 0.055;
    if (ki >= 0 && ki < 88) for (let f = Math.max(0, Math.floor(n.on * fps)); f <= Math.min(frameCount - 1, Math.ceil(n.off * fps)); f++) anglesRad[f][ki] = ang;
    return { noteId: n.id ?? i, hand: n.hand || (n.pitch < 60 ? 'L' : 'R'), finger: n.finger >= 1 && n.finger <= 5 ? n.finger : 3, keyId: 'Key' + n.pitch,
      phases: { press: [n.on, Math.min(n.off, n.on + 0.05)], hold: [n.on, n.off], release: [n.off, n.off + 0.04] } };
  });
  return {
    t0: 0, step: 1 / fps, frameCount, hands: null, metadata: { rigRevision: 'blender-hands-v8' },
    notes: notes.map((n, i) => ({ id: n.id ?? i, on: n.on, off: n.off, pitch: n.pitch, channel: n.channel ?? 0, velocity: n.velocity ?? 0.7 })),
    pedals: res.pedals || [], contacts, keys: { ids: Array.from({ length: 88 }, (_, i) => 'Key' + (21 + i)), anglesRad },
  };
}
const MAX_MIDI_MB = 16;
async function handleMidiFile(file) {
  if (!file) return;
  if (!/\.midi?$/i.test(file.name)) { status(t('open.notMidi'), 'error'); return; }
  if (file.size > MAX_MIDI_MB * 1048576) { status(t('open.tooBig', { mb: (file.size / 1048576).toFixed(1) }), 'error'); return; }
  const seq = ++openSeq;
  status(t('loading.midi', { name: file.name }), 'busy');
  stageFrame.classList.add('is-loading');
  try {
    let res;
    try { res = await Bridge.analyzeMidiBytes(await file.arrayBuffer()); }
    catch (err) { throw err?.name === 'TypeError' ? err : Error(t('err.badMidi')); }   // any server refusal here means the file itself
    if (seq !== openSeq) return;
    if (!res.notes?.length) { status(t('open.empty'), 'error'); return; }
    trial = null; showTrialBar();
    state.uploadId = res.uploadId; state.midiAnalysis = res; state.fixtureName = ''; state.fileLabel = file.name.replace(/\.midi?$/i, ''); state.customExportName = '';
    renderSongList();
    syncEditSongPill();
    setView('file');
    await applyMotion(previewMotion(res));
    syncExportDestUi();
    status('');
    $('build-title').textContent = t('opened', { name: file.name });
    const merged = res.summary?.mergedUnisons || 0;
    $('build-text').textContent = t('opened.text', { n: res.notes?.length || 0 })
      + (merged ? ' ' + t('opened.merged', { n: merged }) : '');
    $('build-card').hidden = false;
  } catch (err) { if (seq === openSeq) status(t('open.failed', { msg: friendlyError(err) }), 'error'); }
  finally { if (seq === openSeq) stageFrame.classList.remove('is-loading'); }
}
$('btn-open-midi').onclick = () => $('midi-file-input').click();
$('midi-file-input').onchange = e => { handleMidiFile(e.target.files?.[0]); e.target.value = ''; };
app.addEventListener('dragover', e => { e.preventDefault(); app.dataset.drop = t('drop'); app.classList.add('dragover'); });
app.addEventListener('dragleave', e => { if (e.target === app) app.classList.remove('dragover'); });
app.addEventListener('drop', e => {
  e.preventDefault(); app.classList.remove('dragover');
  const f = e.dataTransfer?.files?.[0];
  if (f && Bridge.edition === 'player') { status(t('player.needsStudio'), 'error'); return; }
  if (f) handleMidiFile(f);   // a wrong file type gets a message instead of nothing
});

// "Generate hands": try 10 s around where the user stopped (kept as its own take), or build the whole song
const TRIAL_S = 10;
const clockMs = s => `${String(Math.floor(Math.max(0, s) / 60)).padStart(2, '0')}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, '0')}`;
function trialRange(at = state.time) {
  const a = state.tMin, b = state.tMax;
  if (b - a <= TRIAL_S) return { start: a, end: b };
  const start = Math.min(Math.max(at - TRIAL_S / 2, a), b - TRIAL_S);   // near the start or end the part slides inside the song
  return { start, end: start + TRIAL_S };
}
const rangeText = r => `${clockMs(r.start)}–${clockMs(r.end)}`;
function openBuildDialog() {
  if (!state.motion && !state.midiAnalysis) { status(t('song.needFile')); $('midi-file-input').click(); return; }
  $('build-card').hidden = true;
  if ($('build-song-name')) {
    const baseName = (state.fileLabel || (state.fixtureName ? songName(state.fixtureName) : '')).replace(/\s*\(สร้างใหม่\)\s*|\s*\(new\)\s*/g, '').trim();
    $('build-song-name').value = baseName;
  }
  const tr = trialRange();
  $('build-trial-range').textContent = rangeText({ start: tr.start - state.tMin, end: tr.end - state.tMin });
  $('build-full-range').textContent = rangeText({ start: 0, end: state.tMax - state.tMin });
  if ($('build-full-time')) {
    const dur = Math.max(1, state.tMax - state.tMin);
    const loM = Math.max(1, Math.round(dur / 80)), hiM = Math.max(loM + 1, Math.ceil(dur / 50));
    const est = getLang() === 'en' ? (dur <= 20 ? '1–2 min' : `${loM}–${hiM} min`) : (dur <= 20 ? '1–2 นาที' : `${loM}–${hiM} นาที`);
    $('build-full-time').textContent = t('build.fullEst', { est });
  }
  $('build-dialog').showModal();
}
$('build-song-name')?.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
{ // self-check: the trial part stays inside the song and is 10 s long
  const keep = { tMin: state.tMin, tMax: state.tMax };
  Object.assign(state, { tMin: 0, tMax: 312 });
  const near0 = trialRange(2), mid = trialRange(83), nearEnd = trialRange(310);
  console.assert(near0.start === 0 && near0.end === 10 && mid.start === 78 && nearEnd.end === 312 && nearEnd.start === 302, 'trial part range');
  Object.assign(state, keep);
}
let trial = null;   // the trial take on stage: {start, end, back: what was open before}
function showTrialBar() {
  $('trial-bar').hidden = !trial;
  if (trial) $('trial-title').textContent = t('trial.title', { range: rangeText(trial) });
}
async function backFromTrial() {
  if (!trial) return;
  const back = trial.back;
  trial = null; showTrialBar();
  Object.assign(state, { fixtureName: back.fixtureName, uploadId: back.uploadId, fileLabel: back.fileLabel });
  renderSongList();
  await applyMotion(back.motion);
  seekTo(back.time);
}
$('trial-play').onclick = () => { seekTo(state.tMin); play(); };
$('trial-back').onclick = () => backFromTrial().catch(e => fail(e));
$('trial-full').onclick = async () => { await backFromTrial(); openBuildDialog(); };
$('btn-build').onclick = openBuildDialog;
$('card-build').onclick = openBuildDialog;
$('card-review').onclick = () => { $('build-card').hidden = true; setView('edit', { animate: true }); };
$('card-later').onclick = () => { $('build-card').hidden = true; };

// ---------- build queue controller ----------
let queuePanelOpen = false, queuePollTimer = 0, lastQueueData = { hasActive: false, counts: {}, totalEtaSec: 0, jobs: [] };
let queueClock = null, queueTick = 0, queueOffline = false, queueOfflineCount = 0, queueRequest = 0, queueFetching = false;
let pendingAutoLoadJobId = null;
const seenDoneJobs = new Set();
const trialMetaByJob = new Map();

function formatSubDetail(raw) {
  const s = String(raw || '').trim();
  if (!s || getLang() !== 'en') return s;
  if (s === 'กำลังเตรียมไฟล์และโมเดล…') return 'Preparing files…';
  if (s === 'กำลังเริ่มต้น…') return 'Starting…';
  if (s === 'กำลังตัดช่วง MIDI…') return 'Trimming MIDI slice…';
  if (s === 'จัดท่าเริ่มต้น…') return 'Planning hand poses…';
  if (s === 'ปรับจังหวะการเคลื่อนแขนและนิ้ว…') return 'Smoothing hand motion…';
  if (s === 'จัดจุดสัมผัสคีย์ให้ตรงจังหวะ…') return 'Aligning key contacts…';
  if (s === 'ยกเลิกโดยผู้ใช้') return 'Cancelled by user';
  if (SERVER_TEXT_EN[s]) return SERVER_TEXT_EN[s];
  return s
    .replace(/^ช่วงที่\s*(\d+\/\d+)\s*·\s*รอบ\s*(\d+\/\d+)$/, 'Part $1 · iter $2')
    .replace(/^รอบ\s*(\d+\/\d+)$/, 'Iter $1');
}
function formatDur(sec) {
  if (sec == null || !Number.isFinite(Number(sec))) return '';
  const total = Math.max(0, Math.round(Number(sec)));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  const en = getLang() === 'en';
  if (h > 0) return en ? `${h}h ${m}m ${s}s` : `${h} ชม. ${m} นาที ${s} วิ`;
  if (m > 0) return s > 0 ? (en ? `${m}m ${s}s` : `${m} นาที ${s} วิ`) : (en ? `${m}m` : `${m} นาที`);
  return en ? `${s}s` : `${s} วิ`;
}
function setQueueOpen(open) {
  queuePanelOpen = !!open;
  if (queuePanelOpen) closeOverlays('queue');
  $('queue-panel').hidden = !queuePanelOpen;
  $('btn-queue').setAttribute('aria-expanded', String(queuePanelOpen));
  renderBuildQueue();
}
function registerBuiltFixture(job) {
  const name = job.fixture;
  if (!name) return;
  const base = (job.label || job.name || name).replace(/^studio-|-own-weighted$|-v8-natural-weighted$/g, '').trim();
  SONG_NAMES[name] = base;
  SONG_NAMES_EN[name] = base;
  const nowSec = Math.round(Date.now() / 1000);
  if (!allFixtures.some(f => f.name === name)) {
    allFixtures.unshift({
      name,
      title: base,
      mtime: nowSec,
      createdAt: nowSec,
      isTrial: !!job.isTrial,
      rangeLabel: job.rangeLabel || '',
      durationSec: job.durationSec || null,
      noteCount: job.noteCount || null,
    });
  }
  renderSongList();
  Bridge.listFixtures().then(list => { if (Array.isArray(list)) { allFixtures = list; renderSongList(); } }).catch(() => {});
  try { $('midi-studio-iframe').contentWindow?.refreshFixtures?.(); } catch {}
}
function makeTag(text, cls = 'queue-tag') {
  const s = document.createElement('span');
  s.className = cls; s.textContent = text;
  return s;
}
// small line icons for the queue rows (text glyphs like ✕ ↑ ↓ drew at different sizes per font)
const QUEUE_ICONS = {
  up: '<path d="M3 7.5 6 4.5l3 3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
  down: '<path d="M3 4.5 6 7.5l3-3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
  x: '<path d="M3.5 3.5l5 5M8.5 3.5l-5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
};
function queueIconButton(icon, title, extra = '') {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: `mini-pill icon${extra ? ' ' + extra : ''}`, title });
  b.setAttribute('aria-label', title);
  b.innerHTML = `<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">${QUEUE_ICONS[icon]}</svg>`;
  return b;
}
// Tick only the timestamps. Rebuilding the whole queue here would steal
// focus from the action buttons and redraw the progress bar every second.
function tickQueueClock() {
  clearTimeout(queueTick);
  if (!queueClock || queueOffline) return;
  const now = performance.now() / 1000;
  const waiting = lastQueueData.jobs.reduce((sum, job) => job.status === 'queued' ? sum + (job.estimatedTotalSec || 0) : sum, 0);
  const { elapsed, remaining, total } = queueTimes(queueClock, now, waiting);
  const eta = remaining ? t('queue.eta', { t: formatDur(remaining) }) : t('queue.etaCalc');
  const right = $('queue-active').querySelector('.queue-meta-right');
  if (right) right.textContent = `${t('queue.elapsed', { t: formatDur(elapsed) })} · ${eta}`;
  const active = lastQueueData.jobs.find(job => job.id === queueClock.id);
  $('btn-queue').title = [active?.label, eta].filter(Boolean).join(' · ');
  $('queue-total-eta').hidden = !total;
  if (total) $('queue-total-eta').textContent = t('queue.totalEta', { t: formatDur(total) });
  queueTick = setTimeout(tickQueueClock, Math.max(10, (queueClock.start + elapsed + 1 - now) * 1000));
}
function renderBuildQueue() {
  const q = lastQueueData || { hasActive: false, counts: {}, totalEtaSec: 0, jobs: [] };
  const jobs = q.jobs || [];
  const runningJob = jobs.find(j => j.status === 'running') || null;
  const queuedJobs = jobs.filter(j => j.status === 'queued');
  const finishedJobs = jobs.filter(j => j.status === 'done' || j.status === 'error' || j.status === 'cancelled').slice().reverse();
  const doneCount = q.counts?.done || 0;
  const warning = queueOffline ? t('queue.offline') : runningJob?.stale ? t('queue.stale') : '';
  const hint = $('queue-hint');
  const hintText = warning || t('queue.safeHint');
  if (hint.textContent !== hintText) hint.textContent = hintText;
  hint.classList.toggle('awaiting', !!warning);

  // Topbar pill
  const pill = $('btn-queue');
  const showPill = jobs.length > 0 || queuePanelOpen;
  pill.hidden = !showPill;
  pill.classList.toggle('running', !warning && !!(runningJob || queuedJobs.length));
  pill.classList.toggle('awaiting', !!warning);
  pill.classList.toggle('has-done', !runningJob && !queuedJobs.length && doneCount > 0);
  pill.style.setProperty('--queue-pct', `${Math.max(0, Math.min(100, runningJob?.pct ?? 0))}%`);   // progress line inside the minimized pill
  pill.title = '';
  if (warning) {
    $('queue-pill-text').textContent = t('queue.unavailable');
    $('queue-pill-eta').textContent = '';
    $('queue-pill-badge').hidden = true;
    pill.title = warning;
  } else if (runningJob) {
    $('queue-pill-text').textContent = t('queue.pill.running', { pct: runningJob.pct ?? 0 });
    // time left goes in the tooltip: in the bar it pushed the top bar into two rows while minimized (user 2026-11-23)
    $('queue-pill-eta').textContent = '';
    const more = queuedJobs.length;
    $('queue-pill-badge').hidden = !more;
    if (more) $('queue-pill-badge').textContent = t('queue.pill.more', { n: more });
  } else if (queuedJobs.length) {
    $('queue-pill-text').textContent = t('queue.title');
    $('queue-pill-eta').textContent = '';
    $('queue-pill-badge').hidden = false;
    $('queue-pill-badge').textContent = t('queue.waiting', { n: queuedJobs.length });
  } else if (doneCount > 0) {
    $('queue-pill-text').textContent = t('queue.pill.done', { n: doneCount });
    $('queue-pill-eta').textContent = '';
    $('queue-pill-badge').hidden = true;
  } else {
    $('queue-pill-text').textContent = t('queue.title');
    $('queue-pill-eta').textContent = '';
    $('queue-pill-badge').hidden = true;
  }

  // Header total ETA pill
  const totalEtaEl = $('queue-total-eta');
  if (!warning && !runningJob && q.hasActive && q.totalEtaSec > 0) {
    totalEtaEl.textContent = t('queue.totalEta', { t: formatDur(q.totalEtaSec) });
    totalEtaEl.hidden = false;
  } else {
    totalEtaEl.hidden = true;
  }

  // Active card
  const activeHost = $('queue-active');
  activeHost.innerHTML = '';
  if (runningJob) {
    const card = document.createElement('div');
    card.className = 'queue-active-card';
    const top = document.createElement('div');
    top.className = 'queue-card-top';
    const tw = document.createElement('div');
    tw.className = 'queue-title-wrap';
    const jt = document.createElement('div');
    jt.className = 'queue-job-title';
    jt.textContent = runningJob.label || runningJob.name || runningJob.id;
    jt.title = jt.textContent;
    const badges = document.createElement('div');
    badges.className = 'queue-badges';
    badges.append(makeTag(runningJob.isTrial ? (runningJob.rangeLabel ? `${t('queue.scope.trial')} ${runningJob.rangeLabel}` : t('queue.scope.trial')) : t('queue.scope.full')));
    if (runningJob.device) badges.append(makeTag(runningJob.device, 'queue-tag dev'));
    tw.append(jt, badges);
    const pctEl = document.createElement('div');
    pctEl.className = 'queue-pct';
    pctEl.textContent = `${runningJob.pct ?? 0}%`;
    top.append(tw, pctEl);

    const stepIdx = Math.max(1, Number(runningJob.stepIndex) || 1);
    const stepper = document.createElement('div');
    stepper.className = 'queue-stepper';
    for (let s = 1; s <= 3; s++) {
      const sp = document.createElement('div');
      sp.className = `queue-step${s < stepIdx ? ' done' : s === stepIdx ? ' active' : ''}`;
      sp.textContent = `${s}/3 ${t(`queue.step${s}`)}`;
      stepper.append(sp);
    }

    const pctVal = Math.max(2, Math.min(100, Math.round(runningJob.pct ?? 2)));
    const meter = document.createElement('div');
    meter.className = 'queue-meter';
    meter.setAttribute('role', 'progressbar');
    meter.setAttribute('aria-valuemin', '0');
    meter.setAttribute('aria-valuemax', '100');
    meter.setAttribute('aria-valuenow', String(pctVal));
    meter.setAttribute('aria-label', t('queue.pill.running', { pct: pctVal }));
    const bar = document.createElement('i');
    bar.style.width = `${pctVal}%`;
    meter.append(bar);

    const meta = document.createElement('div');
    meta.className = 'queue-meta';
    const mLeft = document.createElement('span');
    mLeft.textContent = getLang() === 'en' ? t(`queue.step${Math.min(3, stepIdx)}`) : (runningJob.stepTitle || t(`queue.step${Math.min(3, stepIdx)}`));
    const mRight = document.createElement('span');
    mRight.className = 'queue-meta-right';
    if (warning) mRight.textContent = t('queue.lastUpdate');
    meta.append(mLeft, mRight);

    const foot = document.createElement('div');
    foot.className = 'queue-card-foot';
    const sub = document.createElement('span');
    sub.className = 'queue-subdetail';
    sub.textContent = warning ? t('queue.unavailable') : formatSubDetail(runningJob.subDetail);
    sub.title = sub.textContent;
    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'mini-pill danger-text';
    cancelBtn.textContent = t('queue.cancel');
    cancelBtn.disabled = queueOffline;
    cancelBtn.onclick = () => Bridge.cancelBuildJob(runningJob.id).then(applyQueueSnapshot).catch(e => fail(e));
    foot.append(sub, cancelBtn);

    card.append(top, stepper, meter, meta, foot);
    activeHost.append(card);
  }

  // Waiting queue list
  const waitHost = $('queue-waiting');
  waitHost.innerHTML = '';
  if (queuedJobs.length) {
    const sh = document.createElement('div');
    sh.className = 'queue-section-head';
    sh.textContent = t('queue.waiting', { n: queuedJobs.length });
    waitHost.append(sh);
    queuedJobs.forEach((job, idx) => {
      const row = document.createElement('div');
      row.className = 'queue-row';
      const main = document.createElement('div');
      main.className = 'queue-row-main';
      const ttl = document.createElement('div');
      ttl.className = 'queue-row-title';
      ttl.textContent = `${idx + 1}. ${job.label || job.name || job.id}`;
      ttl.title = ttl.textContent;
      const sub = document.createElement('div');
      sub.className = 'queue-row-sub';
      sub.append(makeTag(job.isTrial ? t('queue.scope.trial') : t('queue.scope.full')));
      const estStr = formatDur(job.estimatedTotalSec);
      if (estStr) sub.append(document.createTextNode(`~${estStr}`));
      main.append(ttl, sub);

      const acts = document.createElement('div');
      acts.className = 'queue-row-acts';
      if (idx > 0) {
        const up = queueIconButton('up', t('queue.moveUp'));
        up.setAttribute('aria-label', t('queue.moveUp'));
        up.onclick = () => Bridge.reorderBuildJob(job.id, 'up').then(applyQueueSnapshot).catch(e => fail(e));
        acts.append(up);
      }
      if (idx < queuedJobs.length - 1) {
        const dn = queueIconButton('down', t('queue.moveDown'));
        dn.setAttribute('aria-label', t('queue.moveDown'));
        dn.onclick = () => Bridge.reorderBuildJob(job.id, 'down').then(applyQueueSnapshot).catch(e => fail(e));
        acts.append(dn);
      }
      const rm = queueIconButton('x', t('queue.remove'), 'danger-text');
      rm.setAttribute('aria-label', t('queue.remove'));
      rm.onclick = () => Bridge.cancelBuildJob(job.id).then(applyQueueSnapshot).catch(e => fail(e));
      acts.append(rm);
      row.append(main, acts);
      waitHost.append(row);
    });
  }

  // Finished list
  $('queue-finished-wrap').hidden = finishedJobs.length === 0;
  $('queue-finished-label').textContent = t('queue.finished', { n: finishedJobs.length });
  const finHost = $('queue-finished');
  finHost.innerHTML = '';
  for (const job of finishedJobs) {
    const row = document.createElement('div');
    row.className = 'queue-row';
    const main = document.createElement('div');
    main.className = 'queue-row-main';
    const ttl = document.createElement('div');
    ttl.className = 'queue-row-title';
    ttl.textContent = job.label || job.name || job.id;
    ttl.title = ttl.textContent;
    const sub = document.createElement('div');
    sub.className = 'queue-row-sub';
    if (job.status === 'done') {
      const doneIn = formatDur(job.elapsedSec || 0);
      sub.append(makeTag(job.isTrial ? t('queue.scope.trial') : t('queue.scope.full')), document.createTextNode(t('queue.doneIn', { t: doneIn })));
    } else if (job.status === 'cancelled') {
      sub.append(makeTag(t('queue.cancelled')));
    } else {
      sub.append(makeTag(t('queue.failed'), 'queue-tag err'));
      if (job.error) sub.append(document.createTextNode(String(serverText(job.error)).slice(0, 60)));
    }
    main.append(ttl, sub);

    const acts = document.createElement('div');
    acts.className = 'queue-row-acts';
    if (job.status === 'done' && job.fixture) {
      const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'mini-pill active', textContent: t('queue.openResult') });
      openBtn.onclick = async () => {
        try {
          if (state.view === 'edit') setView('file', { animate: true });
          await loadFixture(job.fixture);
          const tm = trialMetaByJob.get(job.id);
          if (tm) { trial = tm; showTrialBar(); }
        } catch (e) { fail(e); }
      };
      acts.append(openBtn);
    }
    const delBtn = queueIconButton('x', t('queue.remove'), 'danger-text');
    delBtn.setAttribute('aria-label', t('queue.remove'));
    delBtn.onclick = () => Bridge.clearBuildQueue(job.id).then(applyQueueSnapshot).catch(e => fail(e));
    acts.append(delBtn);
    row.append(main, acts);
    finHost.append(row);
  }

  $('queue-empty').hidden = jobs.length > 0;
  tickQueueClock();
}

function applyQueueSnapshot(snapshot, { initial = false } = {}) {
  // An action response (e.g. Cancel) supersedes any older in-flight poll.
  queueRequest++;
  queueFetching = false;
  queueOffline = false;
  queueOfflineCount = 0;
  const missing = lastQueueData.jobs.some(j => ['running', 'queued'].includes(j.status) && !snapshot?.jobs?.some(next => next.id === j.id));
  if (missing) status(t('queue.missing'), 'error');
  lastQueueData = snapshot || { hasActive: false, counts: {}, totalEtaSec: 0, jobs: [] };
  queueClock = syncQueueClock(queueClock, lastQueueData.jobs.find(j => j.status === 'running'), performance.now() / 1000);
  for (const job of lastQueueData.jobs || []) {
    if (job.status === 'done' && job.fixture && !seenDoneJobs.has(job.id)) {
      seenDoneJobs.add(job.id);
      registerBuiltFixture(job);
      if (!initial) {
        const tm = trialMetaByJob.get(job.id) || null;
        if (job.id === pendingAutoLoadJobId && !state.playing && !exporter.recording && state.view !== 'edit' && !state.motion?.hands) {
          pendingAutoLoadJobId = null;
          loadFixture(job.fixture).then(() => { if (tm) { trial = tm; showTrialBar(); } }).catch(e => fail(e));
        } else {
          status(t('queue.completedNotice', { name: job.label || job.fixture }));
          setTimeout(() => status(''), 4000);
        }
      }
    }
  }
  renderBuildQueue();
  updateQueuePolling();
}

function updateQueuePolling() {
  if (queuePollTimer) {
    clearTimeout(queuePollTimer);
    queuePollTimer = 0;
  }
  if (!lastQueueData.hasActive && !queueOffline) return;
  const delay = queueOffline ? 1500 * (2 ** Math.min(2, Math.max(0, queueOfflineCount - 1))) : 1500;
  queuePollTimer = setTimeout(() => {
    queuePollTimer = 0;
    if (!queueFetching) pollBuildQueue();
  }, delay);
}

async function pollBuildQueue(opts = {}) {
  if (queuePollTimer) { clearTimeout(queuePollTimer); queuePollTimer = 0; }
  const request = ++queueRequest;
  queueFetching = true;
  let snapshot;
  try {
    snapshot = await Bridge.getBuildQueue();
  } catch {
    if (request !== queueRequest) return;
    queueFetching = false;
    queueOfflineCount++;
    if (!queueOffline) {
      queueOffline = true;
      queueClock = null;
      renderBuildQueue();
    }
    updateQueuePolling();
    return;
  }
  if (request === queueRequest) applyQueueSnapshot(snapshot, opts);
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && (lastQueueData.hasActive || queueOffline) && !queueFetching) {
    queueOfflineCount = 0;
    pollBuildQueue();
  }
});

const REQUESTED_HAND_ENGINE = (new URLSearchParams(location.search).get('engine') || '').trim().toLowerCase();
const REQUESTED_PERF_STYLE = (new URLSearchParams(location.search).get('style') || '').trim().toLowerCase();

function buildPayloadFromAnalysis(an, { name, label, autoFix = true, range = null, handEngine = REQUESTED_HAND_ENGINE, performanceStyle = REQUESTED_PERF_STYLE } = {}) {
  const sw = autoFix ? (an.optimizationPlan?.recommendedSwaps || {}) : {};
  const ct = autoFix ? (an.optimizationPlan?.recommendedCuts || []) : [];
  const eng = (handEngine || '').trim().toLowerCase();
  const sty = (performanceStyle || '').trim().toLowerCase();
  return {
    notes: an.notes || [],
    pedals: an.pedals || [],
    mutedIds: [...new Set(ct)],
    handOverrides: { ...sw },
    name: name || an.name || 'studio-edit',
    label: label || an.name || 'MIDI',
    isTrial: !!range,
    rangeLabel: range ? rangeText(range) : '',
    ...(eng ? { handEngine: eng } : {}),
    ...(sty ? { performanceStyle: sty } : {}),
    ...(range ? { start: range.start, end: range.end } : {}),
  };
}

// reading the song's notes takes seconds before the job appears: say so at once and ignore repeat presses meanwhile
// (2026-11-23: a silent wait led to a second press and the same song queued twice)
let enqueueBusy = false;
async function enqueueCurrentSong(opts = {}) {
  if (enqueueBusy) return null;
  enqueueBusy = true;
  status(t('queue.preparing'), 'busy');
  try { return await enqueueCurrentSongNow(opts); }
  finally { enqueueBusy = false; if ($('hud-status').dataset.kind === 'busy') status(''); }
}
async function enqueueCurrentSongNow({ range = null, autoFix = true, trialMeta = null, handEngine = REQUESTED_HAND_ENGINE, performanceStyle = REQUESTED_PERF_STYLE } = {}) {
  // take the song as it is at the press: reading its notes takes seconds, and opening another song meanwhile used to
  // pair this song's notes with the other song's name (2026-11-23: Spirited Away and Fujii Kaze came back swapped)
  const { midiAnalysis, fixtureName, fileLabel, motion } = state;
  let an = midiAnalysis;
  if (!an && fixtureName) {
    try { an = await Bridge.analyzeMotion(fixtureName); } catch {}
  }
  if (!an && motion?.notes?.length) {
    an = { name: fileLabel || fixtureName || 'song', notes: motion.notes, pedals: motion.pedals || [] };
  }
  if (!an?.notes?.length) throw Error(t('open.failed', { msg: 'no notes' }));
  const baseLabel = (fileLabel || an.name || 'MIDI').replace(/\s*\(สร้างใหม่\)\s*|\s*\(new\)\s*/g, '').trim();
  const reqEng = (handEngine || '').trim().toLowerCase() || 'v2';
  if (!range) {   // the whole song is already waiting or building under the same engine: a second press must not queue it again
    const snap = await Bridge.getBuildQueue().catch(() => lastQueueData);
    if ((snap?.jobs || []).some(j => (j.status === 'queued' || j.status === 'running') && j.label === baseLabel && !j.isTrial && ((j.handEngine || 'v2') === reqEng))) {
      setQueueOpen(true);
      status(t('queue.already', { name: baseLabel }), 'ok');
      return null;
    }
  }
  const payload = buildPayloadFromAnalysis(an, { name: baseLabel, label: baseLabel, autoFix, range, handEngine, performanceStyle });
  const resp = await Bridge.enqueueBuild(payload);
  if (trialMeta) trialMetaByJob.set(resp.jobId, trialMeta);
  if (!pendingAutoLoadJobId && !motion?.hands && state.motion === motion) pendingAutoLoadJobId = resp.jobId;
  setQueueOpen(true);
  status(t('queue.enqueued', { name: baseLabel }), 'ok');
  setTimeout(() => status(''), 3000);
  await pollBuildQueue();
  return resp;
}

$('btn-queue').onclick = () => setQueueOpen(!queuePanelOpen);
$('btn-queue-collapse').onclick = () => setQueueOpen(false);
$('btn-queue-clear').onclick = () => Bridge.clearBuildQueue().then(applyQueueSnapshot).catch(e => fail(e));
$('btn-queue-add').onclick = () => $('queue-midi-input').click();
$('queue-midi-input').onchange = async e => {
  const files = [...(e.target.files || [])].filter(f => /\.midi?$/i.test(f.name));
  e.target.value = '';
  if (!files.length) return;
  let added = 0;
  for (const file of files) {
    try {
      const an = await Bridge.analyzeMidiBytes(await file.arrayBuffer());
      const label = file.name.replace(/\.midi?$/i, '');
      await Bridge.enqueueBuild(buildPayloadFromAnalysis(an, { name: label, label, autoFix: true, handEngine: REQUESTED_HAND_ENGINE, performanceStyle: REQUESTED_PERF_STYLE }));
      added++;
    } catch (err) {
      status(t('open.failed', { msg: `${file.name}: ${friendlyError(err)}` }), 'error');
    }
  }
  if (added) {
    setQueueOpen(true);
    status(added === 1 ? t('queue.enqueued', { name: files[0].name.replace(/\.midi?$/i, '') }) : t('queue.batchAdded', { n: added }));
    setTimeout(() => status(''), 3500);
    await pollBuildQueue();
  }
};
$('build-open-queue').onclick = () => {
  $('build-dialog').close('queue');
  setQueueOpen(true);
  pollBuildQueue().catch(() => {});
};
$('build-dialog').addEventListener('close', () => {
  const choice = $('build-dialog').returnValue;
  if (choice === 'review') setView('edit', { animate: true });
  if (choice !== 'trial' && choice !== 'full') return;
  const typed = ($('build-song-name')?.value || '').trim();
  if (typed) {
    state.fileLabel = typed;
    syncEditSongPill();
    syncExportDestUi();
  }
  const range = choice === 'trial' ? trialRange() : null;
  const autoFix = $('build-auto').checked;
  const trialMeta = range && { ...range, back: { motion: state.motion, fixtureName: state.fixtureName, uploadId: state.uploadId, fileLabel: state.fileLabel, time: state.time } };
  const w = $('midi-studio-iframe').contentWindow;
  if (w?.studioHasEdits?.() && w?.studioRebake) {
    state.pendingTrial = trialMeta;
    w.studioRebake({ autoFix, label: state.fileLabel, handEngine: REQUESTED_HAND_ENGINE, performanceStyle: REQUESTED_PERF_STYLE, ...(range || {}) });
    return;
  }
  enqueueCurrentSong({ range, autoFix, trialMeta }).catch(e => fail(e));
});
window.keytyrOnJobQueued = resp => {
  if (resp?.jobId && state.pendingTrial) {
    trialMetaByJob.set(resp.jobId, state.pendingTrial);
    if (!pendingAutoLoadJobId && !state.motion?.hands) pendingAutoLoadJobId = resp.jobId;
    state.pendingTrial = null;
  }
  setQueueOpen(true);
  pollBuildQueue().catch(() => {});
};
// backwards-compatible hook if standalone studio calls keytyrBuilt directly
window.keytyrBuilt = async name => {
  const built = state.pendingTrial; state.pendingTrial = null;
  const base = state.fileLabel || name.replace(/^studio-|-own-weighted$|-v8-natural-weighted$/g, '');
  const label = built ? `${base} · ${t('trial.title', { range: rangeText(built) })}` : `${base} ${t('built')}`;
  SONG_NAMES[name] = label;
  SONG_NAMES_EN[name] = label;
  if (!allFixtures.some(f => f.name === name)) allFixtures.unshift({ name, title: label, createdAt: Math.round(Date.now() / 1000) });
  renderSongList();
  if (!state.motion?.hands) {
    setView('file', { animate: true });
    await loadFixture(name);
    if (built) { trial = built; showTrialBar(); }
  }
};

// ---------- transport ----------
function updatePlayUi() {
  $('txt-play').textContent = t(state.playing ? 'pause' : 'play');
  $('ico-play').innerHTML = state.playing ? '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>' : '<polygon points="6 4 20 12 6 20 6 4"/>';
}
function pause() { if (!state.playing) return; state.playing = false; stopAudio(); updatePlayUi(); }
async function play() {
  if (state.playing || !state.motion) return;
  const sp = activeClipSpan();
  if (sp.isClip) {
    if (state.time < sp.playStart - 0.01 || state.time >= sp.playEnd - 0.01) seekTo(sp.playStart);
  } else if (state.time >= state.tMax - 0.005) {
    state.time = state.tMin;
  }
  state.playing = true; updatePlayUi();
  if (!settings.sound.piano) status(t('sound.off'), 'info');
  try { await startAudio(); }
  catch (err) { status(t('sound.failed', { msg: friendlyError(err) }), 'error'); }   // the hands keep playing, silently
}
$('btn-play').onclick = () => { $('btn-play').blur(); state.playing ? pause() : play(); };
$('btn-back').onclick = () => { $('btn-back').blur(); seekTo(state.time - 1); };
$('btn-fwd').onclick = () => { $('btn-fwd').blur(); seekTo(state.time + 1); };
$('speed-select').onchange = () => { if (state.playing) { stopAudio(); startAudio().catch(() => {}); } };
$('scrubber').oninput = () => seekTo(+$('scrubber').value);

// ---------- clip range (In / Out + natural hand lead-in / lead-out without re-baking) ----------
function fmtClipClock(absSec) {
  return fmt(Math.max(0, absSec - state.tMin));
}
function fmtFileStamp(relSec) {
  const s = Math.max(0, Math.round(relSec));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}m${String(s % 60).padStart(2, '0')}s`;
}
function parseClipClock(raw) {
  const s = String(raw || '').trim();
  const m = s.match(/^(\d+):(\d+(?:\.\d+)?)$/);
  const rel = m ? (+m[1] * 60 + +m[2]) : Number(s);
  if (!Number.isFinite(rel) || rel < 0) return null;
  return Math.min(state.tMax, Math.max(state.tMin, state.tMin + rel));
}
function snapToNearestNote(targetT) {
  const notes = state.motion?.notes || [];
  if (!notes.length) return Math.max(state.tMin, targetT);
  let best = null, bestDist = Infinity;
  for (const n of notes) {
    const d = Math.abs(n.on - targetT);
    if (d < bestDist) { bestDist = d; best = n.on; }
  }
  if (best == null) return Math.max(state.tMin, targetT);
  // If multiple notes form a chord within 25 ms, snap to the earliest onset of that chord minus 20 ms pre-press
  let chordStart = best;
  for (const n of notes) {
    if (n.on <= best && best - n.on <= 0.025 && n.on < chordStart) chordStart = n.on;
  }
  return Math.max(state.tMin, chordStart - 0.02);
}
function syncClipUi() {
  const sp = activeClipSpan();
  const totalSpan = Math.max(0.001, state.tMax - state.tMin);
  engine.setClipWindow(sp.isClip ? {
    enabled: true, start: sp.clipStart, end: sp.clipEnd,
    leadIn: sp.leadIn, leadOut: sp.leadOut, cleanNotes: sp.cleanNotes,
  } : null);
  const bar = $('clip-range-bar');
  if (bar) {
    bar.hidden = !sp.isClip;
    if (sp.isClip) {
      const leftPct = Math.max(0, Math.min(100, ((sp.clipStart - state.tMin) / totalSpan) * 100));
      const rightPct = Math.max(leftPct, Math.min(100, ((sp.clipEnd - state.tMin) / totalSpan) * 100));
      bar.style.left = `${leftPct.toFixed(2)}%`;
      bar.style.width = `${Math.max(0.5, rightPct - leftPct).toFixed(2)}%`;
    }
  }
  $('btn-clip-in')?.classList.toggle('is-set', sp.isClip);
  $('btn-clip-out')?.classList.toggle('is-set', sp.isClip);
  const pill = $('clip-pill');
  if (pill) {
    pill.hidden = !sp.isClip;
    if (sp.isClip && $('clip-pill-text')) {
      const dur = (sp.clipEnd - sp.clipStart).toFixed(1);
      $('clip-pill-text').textContent = `${fmtClipClock(sp.clipStart)}–${fmtClipClock(sp.clipEnd)} (${dur}s)`;
    }
  }
  document.querySelectorAll('[data-clip-mode]').forEach(b => {
    b.classList.toggle('active', b.dataset.clipMode === (sp.isClip ? 'range' : 'full'));
  });
  if ($('clip-range-body')) $('clip-range-body').hidden = !sp.isClip;
  if ($('clip-in-input') && document.activeElement !== $('clip-in-input')) {
    $('clip-in-input').value = fmtClipClock(sp.isClip ? sp.clipStart : state.time);
  }
  if ($('clip-out-input') && document.activeElement !== $('clip-out-input')) {
    $('clip-out-input').value = fmtClipClock(sp.isClip ? sp.clipEnd : Math.min(state.tMax, state.time + 15));
  }
  if ($('clip-lead-in')) $('clip-lead-in').value = String(state.clip.leadIn);
  if ($('clip-lead-out')) $('clip-lead-out').checked = !!state.clip.leadOut;
  if ($('clip-clean-notes')) $('clip-clean-notes').checked = state.clip.cleanNotes !== false;
  const outDur = Math.max(0.1, sp.playEnd - sp.playStart);
  if ($('clip-export-dur')) {
    $('clip-export-dur').textContent = sp.isClip ? `${outDur.toFixed(1)}s` : `${(state.tMax - state.tMin).toFixed(0)}s`;
  }
  if ($('txt-record-song')) {
    $('txt-record-song').textContent = sp.isClip
      ? t('export.clipSongBtn', { range: `${fmtClipClock(sp.clipStart)}–${fmtClipClock(sp.clipEnd)}`, dur: outDur.toFixed(1) })
      : t('export.song');
  }
  if (state.ready) syncExportDestUi();
}
function setClipRange(patch = {}, { announce = '' } = {}) {
  if (!state.motion) return;
  const next = { ...state.clip, ...patch };
  if (next.enabled) {
    next.start = Math.max(state.tMin, Math.min(state.tMax - 0.2, Number.isFinite(next.start) ? next.start : state.time));
    next.end = Math.max(next.start + 0.2, Math.min(state.tMax, Number.isFinite(next.end) ? next.end : Math.min(state.tMax, next.start + 15)));
  }
  Object.assign(state.clip, next);
  if (state.playing) { stopAudio(); startAudio().catch(() => {}); }
  syncClipUi();
  applyVideoCamera();
  engine.draw();
  if (announce) status(announce, 'ok');
}
function setClipInAt(tVal, { snap = false } = {}) {
  if (!state.motion) return;
  const chosen = snap ? snapToNearestNote(tVal) : Math.max(state.tMin, Math.min(state.tMax - 0.2, tVal));
  const curEnd = state.clip.enabled && state.clip.end > chosen + 0.2 ? state.clip.end : Math.min(state.tMax, chosen + 15);
  setClipRange({ enabled: true, start: chosen, end: curEnd }, {
    announce: t(snap ? 'export.clipSnapped' : 'export.clipSetInToast', { t: fmtClipClock(chosen) }),
  });
}
function setClipOutAt(tVal) {
  if (!state.motion) return;
  const chosen = Math.max(state.tMin + 0.2, Math.min(state.tMax, tVal));
  const curStart = state.clip.enabled && state.clip.start < chosen - 0.2 ? state.clip.start : Math.max(state.tMin, chosen - 15);
  setClipRange({ enabled: true, start: curStart, end: chosen }, {
    announce: t('export.clipSetOutToast', { t: fmtClipClock(chosen) }),
  });
}
function clearClipRange(announce = true) {
  setClipRange({ enabled: false }, { announce: announce ? t('export.clipCleared') : '' });
}
function previewClip() {
  const sp = activeClipSpan();
  if (!sp.isClip || !state.motion) return;
  pause();
  seekTo(sp.playStart);
  play();
}
$('btn-clip-in')?.addEventListener('click', e => { $('btn-clip-in').blur(); setClipInAt(state.time, { snap: e.shiftKey }); });
$('btn-clip-out')?.addEventListener('click', () => { $('btn-clip-out').blur(); setClipOutAt(state.time); });
$('btn-clip-preview')?.addEventListener('click', () => { $('btn-clip-preview').blur(); previewClip(); });
$('btn-clip-clear')?.addEventListener('click', () => { $('btn-clip-clear').blur(); clearClipRange(true); });
document.querySelectorAll('[data-clip-mode]').forEach(b => {
  b.onclick = () => {
    if (b.dataset.clipMode === 'full') clearClipRange(false);
    else {
      const baseIn = state.clip.enabled ? state.clip.start : Math.max(state.tMin, Math.min(state.tMax - 1, state.time));
      const baseOut = state.clip.enabled && state.clip.end > baseIn + 0.2 ? state.clip.end : Math.min(state.tMax, baseIn + 15);
      setClipRange({ enabled: true, start: baseIn, end: baseOut });
    }
  };
});
$('btn-exp-clip-in')?.addEventListener('click', () => setClipInAt(state.time));
$('btn-exp-clip-snap')?.addEventListener('click', () => {
  const base = state.clip.enabled ? state.clip.start : state.time;
  setClipInAt(base, { snap: true });
  seekTo(state.clip.start);
});
$('btn-exp-clip-out')?.addEventListener('click', () => setClipOutAt(state.time));
$('clip-in-input')?.addEventListener('change', () => {
  const v = parseClipClock($('clip-in-input').value);
  if (v != null) setClipInAt(v);
  else syncClipUi();
});
$('clip-out-input')?.addEventListener('change', () => {
  const v = parseClipClock($('clip-out-input').value);
  if (v != null) setClipOutAt(v);
  else syncClipUi();
});
document.querySelectorAll('[data-clip-len]').forEach(b => {
  b.onclick = () => {
    const len = Number(b.dataset.clipLen) || 15;
    const baseIn = state.clip.enabled ? state.clip.start : Math.max(state.tMin, state.time);
    setClipRange({ enabled: true, start: baseIn, end: Math.min(state.tMax, baseIn + len) });
  };
});
$('clip-lead-in')?.addEventListener('change', () => setClipRange({ leadIn: Number($('clip-lead-in').value) || 0 }));
$('clip-lead-out')?.addEventListener('change', () => setClipRange({ leadOut: $('clip-lead-out').checked }));
$('clip-clean-notes')?.addEventListener('change', () => setClipRange({ cleanNotes: $('clip-clean-notes').checked }));
$('btn-exp-clip-preview')?.addEventListener('click', () => { $('export-menu').open = false; previewClip(); });
$('btn-exp-clip-clear')?.addEventListener('click', () => clearClipRange(true));

// ---------- export ----------
function syncSafeGuide() {
  const isVertical = settings.export.aspect === '9:16';
  const on = settings.export.safeGuide !== false;
  if ($('row-safe-guide')) $('row-safe-guide').hidden = !isVertical;
  if ($('cam-row-safe-guide')) $('cam-row-safe-guide').hidden = !isVertical;
  if ($('exp-safe-guide')) $('exp-safe-guide').checked = on;
  if ($('cam-safe-guide')) $('cam-safe-guide').checked = on;
  if ($('safe-guide')) $('safe-guide').hidden = !(isVertical && on && state.view !== 'edit');
}
for (const id of ['exp-safe-guide', 'cam-safe-guide']) {
  $(id)?.addEventListener('change', e => {
    settings.export.safeGuide = e.target.checked;
    persist();
    syncSafeGuide();
    if (applyVideoCamera()) engine.draw();
  });
}

function setAspect(a, save = true) {
  settings.export.aspect = a;
  document.querySelectorAll('[data-aspect]').forEach(b => b.classList.toggle('active', b.dataset.aspect === a));
  syncSafeGuide();
  layoutStage();
  syncExportControls();
  syncClipUi();
  if (save) persist();
}
// the video file's own size: the short side is the chosen resolution, the long side follows the aspect (even numbers)
function videoSize() {
  const q = settings.export.quality, fps = +settings.export.fps || 60;
  if (q === 'screen' || !q) return null;
  const a = settings.export.aspect, short = +q;
  const r = a === '16:9' ? 16 / 9 : a === '9:16' ? 9 / 16 : a === '1:1' ? 1 : stageFrame.clientWidth / Math.max(1, stageFrame.clientHeight);
  const even = v => Math.max(2, Math.round(v / 2) * 2);
  return r >= 1 ? { w: even(short * r), h: short, fps } : { w: short, h: even(short / r), fps };
}
function sanitizeExportStem(raw) {
  return String(raw || '')
    .trim()
    .replace(/\.(mp4|webm|png|mid|midi)$/i, '')
    .replace(/[\\/:*?"<>|\x00-\x1f]+/g, '_')
    .replace(/^[\s.]+|[\s.]+$/g, '')
    .slice(0, 90);
}
function defaultExportStem() {
  const base = state.view === 'live' ? 'keytyr-live' : (state.fileLabel || 'keytyr');
  return sanitizeExportStem(base) || 'keytyr';
}
function effectiveExportStem() {
  return sanitizeExportStem(state.customExportName) || defaultExportStem();
}
function exportFileBase() {
  const sp = activeClipSpan();
  const rangeTag = sp.isClip ? `-${fmtFileStamp(sp.clipStart - state.tMin)}-${fmtFileStamp(sp.clipEnd - state.tMin)}` : '';
  return `${effectiveExportStem()}${rangeTag}-${settings.export.aspect.replace(':', 'x')}`;
}
function expectedVideoExt() {
  try {
    if (typeof MediaRecorder !== 'undefined' && ['video/mp4;codecs=avc1.640033', 'video/mp4;codecs=avc1.42E01E', 'video/mp4'].some(m => MediaRecorder.isTypeSupported(m))) {
      return 'mp4';
    }
  } catch {}
  return 'webm';
}

const exportDest = {
  backend: false, mode: 'browser', dir: '', resolvedDir: '', defaultDownloads: '',
  missing: false, canChoose: false, canOpen: false, fsaHandle: null, fsaName: '', picking: false,
};
function applyExportTarget(data) {
  Object.assign(exportDest, {
    backend: true,
    mode: data.mode || 'browser',
    dir: data.dir || '',
    resolvedDir: data.resolvedDir || '',
    defaultDownloads: data.defaultDownloads || '',
    missing: !!data.missing,
    canChoose: data.canChoose !== false,
    canOpen: !!data.canOpen,
    fsaHandle: null,
    fsaName: '',
  });
  syncExportDestUi();
}
async function loadExportTarget() {
  try {
    applyExportTarget(await Bridge.getExportTarget());
  } catch {
    exportDest.backend = false;
    if (exportDest.mode === 'folder') exportDest.mode = 'browser';
    exportDest.canChoose = typeof window.showDirectoryPicker === 'function';
    exportDest.canOpen = false;
    exportDest.missing = false;
    syncExportDestUi();
  }
}
function syncExportDestUi() {
  const card = $('export-dest'), badge = $('exp-dest-badge'), pathEl = $('exp-dest-path');
  const fileEl = $('exp-dest-file'), warnEl = $('exp-dest-warn');
  const chooseBtn = $('btn-export-choose'), openBtn = $('btn-export-open'), resetBtn = $('btn-export-reset');
  if (!card) return;
  card.classList.toggle('missing', !!exportDest.missing);
  if (exportDest.missing) {
    badge.textContent = t('export.dest.missing');
    badge.className = 'export-dest-badge warn';
  } else if (exportDest.mode === 'folder' || exportDest.mode === 'fsa') {
    badge.textContent = t('export.dest.custom');
    badge.className = 'export-dest-badge custom';
  } else {
    badge.textContent = t('export.dest.default');
    badge.className = 'export-dest-badge';
  }
  const pathLabel = exportDest.mode === 'fsa'
    ? (exportDest.fsaName || t('export.dest.custom'))
    : (exportDest.resolvedDir || t('export.dest.browser'));
  pathEl.textContent = pathLabel;
  pathEl.title = pathLabel;
  const defStem = defaultExportStem();
  const curStem = effectiveExportStem();
  const sp = activeClipSpan();
  const rangeTag = sp.isClip ? `-${fmtFileStamp(sp.clipStart - state.tMin)}-${fmtFileStamp(sp.clipEnd - state.tMin)}` : '';
  const extSuffix = `${rangeTag}-${settings.export.aspect.replace(':', 'x')}.${expectedVideoExt()}`;
  const nameInput = $('exp-filename');
  const resetNameBtn = $('btn-exp-name-reset');
  if (nameInput) {
    nameInput.placeholder = defStem;
    if (document.activeElement !== nameInput) nameInput.value = state.customExportName ? curStem : defStem;
  }
  if (resetNameBtn) resetNameBtn.hidden = !state.customExportName;
  $('exp-dest-ext').textContent = extSuffix;
  fileEl.title = curStem + extSuffix;
  warnEl.hidden = !exportDest.missing;
  chooseBtn.hidden = !exportDest.canChoose && !exportDest.backend;
  chooseBtn.disabled = !!exportDest.picking;
  const chooseSpan = chooseBtn.querySelector('span');
  if (chooseSpan) chooseSpan.textContent = t(exportDest.picking ? 'export.dest.choosing' : 'export.dest.choose');
  openBtn.hidden = !exportDest.canOpen;
  resetBtn.hidden = !(exportDest.mode === 'folder' || exportDest.mode === 'fsa');
}
$('export-menu').addEventListener('toggle', () => {
  if ($('export-menu').open) { syncExportDestUi(); loadExportTarget(); }
});
$('exp-filename').addEventListener('input', () => {
  const raw = $('exp-filename').value;
  const clean = sanitizeExportStem(raw);
  const def = defaultExportStem();
  state.customExportName = !clean || clean === def ? '' : raw;
  $('btn-exp-name-reset').hidden = !state.customExportName;
  $('exp-dest-file').title = effectiveExportStem() + $('exp-dest-ext').textContent;
});
$('exp-filename').addEventListener('blur', () => syncExportDestUi());
$('exp-filename').addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); $('exp-filename').blur(); }
});
$('btn-exp-name-reset').onclick = () => {
  state.customExportName = '';
  syncExportDestUi();
  $('exp-filename').focus();
};

async function saveExportFile(blob, filename) {
  if (exportDest.backend && exportDest.mode === 'folder' && !exportDest.missing) {
    status(t('export.saving', { name: filename }));
    try {
      const res = await Bridge.saveExportBlob(blob, filename);
      status('');
      return { ...res, mode: 'folder', fallback: false };
    } catch (err) {
      status('');
      saveBlob(blob, filename);
      loadExportTarget().catch(() => {});
      return {
        filename, path: '', dir: exportDest.defaultDownloads,
        sizeBytes: blob.size, mode: 'browser', fallback: true, fallbackError: err.message,
      };
    }
  }
  if (exportDest.mode === 'fsa' && exportDest.fsaHandle) {
    try {
      const perm = await exportDest.fsaHandle.queryPermission({ mode: 'readwrite' });
      if (perm === 'granted') {
        const fh = await exportDest.fsaHandle.getFileHandle(filename, { create: true });
        const w = await fh.createWritable();
        await w.write(blob);
        await w.close();
        return { filename, path: '', dir: exportDest.fsaName, sizeBytes: blob.size, mode: 'fsa', fallback: false };
      }
    } catch (err) {
      saveBlob(blob, filename);
      return {
        filename, path: '', dir: exportDest.defaultDownloads,
        sizeBytes: blob.size, mode: 'browser', fallback: true, fallbackError: err.message,
      };
    }
  }
  saveBlob(blob, filename);
  return {
    filename, path: '', dir: exportDest.defaultDownloads,
    sizeBytes: blob.size, mode: 'browser', fallback: false,
  };
}

let toastTimer = null, toastPinned = false, lastSavedItems = [];
function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}
function hideExportToast() {
  clearTimeout(toastTimer);
  toastTimer = null;
  $('export-toast').hidden = true;
}
function armToastTimer() {
  clearTimeout(toastTimer);
  if (!toastPinned && !$('export-toast').hidden) {
    toastTimer = setTimeout(hideExportToast, 10000);
  }
}
function renderExportToast() {
  if (!lastSavedItems.length) return;
  const last = lastSavedItems[lastSavedItems.length - 1];
  const fallback = lastSavedItems.some(x => x.fallback);
  $('export-toast').classList.toggle('warn', fallback);
  $('exp-toast-title').textContent = lastSavedItems.length > 1
    ? t('export.savedLayers', { n: lastSavedItems.length })
    : t(fallback ? 'export.savedFallback' : 'export.saved');
  if (lastSavedItems.length > 1) {
    const totalBytes = lastSavedItems.reduce((s, x) => s + (Number(x.sizeBytes) || 0), 0);
    const names = lastSavedItems.map(x => x.filename).join(', ');
    $('exp-toast-stem').textContent = names;
    $('exp-toast-ext').textContent = ` (${formatBytes(totalBytes)})`;
    $('exp-toast-file').title = `${names} (${formatBytes(totalBytes)})`;
  } else {
    const dot = last.filename.lastIndexOf('.');
    const stem = dot > 0 ? last.filename.slice(0, dot) : last.filename;
    const ext = dot > 0 ? last.filename.slice(dot) : '';
    const suffix = `${ext} (${formatBytes(last.sizeBytes)})`;
    $('exp-toast-stem').textContent = stem;
    $('exp-toast-ext').textContent = suffix;
    $('exp-toast-file').title = `${last.filename} (${formatBytes(last.sizeBytes)})`;
  }
  const dirLabel = last.dir || (last.mode === 'fsa' ? exportDest.fsaName : '') || t('export.dest.browser');
  $('exp-toast-dir').textContent = dirLabel;
  $('exp-toast-dir').title = last.path || dirLabel;
  $('btn-toast-open').hidden = !exportDest.canOpen;
}
function showExportToast(items) {
  const list = Array.isArray(items) ? items : (items ? [items] : []);
  if (!list.length) return;
  lastSavedItems = list;
  renderExportToast();
  $('export-toast').hidden = false;
  armToastTimer();
}
$('export-toast').addEventListener('mouseenter', () => { toastPinned = true; clearTimeout(toastTimer); });
$('export-toast').addEventListener('focusin', () => { toastPinned = true; clearTimeout(toastTimer); });
$('export-toast').addEventListener('mouseleave', () => { toastPinned = false; armToastTimer(); });
$('export-toast').addEventListener('focusout', e => { if (!$('export-toast').contains(e.relatedTarget)) { toastPinned = false; armToastTimer(); } });
$('btn-toast-close').onclick = hideExportToast;
$('btn-toast-open').onclick = () => {
  const last = lastSavedItems[lastSavedItems.length - 1];
  const fname = last?.mode === 'folder' ? last.filename : '';
  Bridge.openExportDir(fname).catch(e => status(t('export.dest.openFailed', { msg: friendlyError(e) }), 'error'));
};

$('btn-export-choose').onclick = async () => {
  if (exportDest.picking) return;
  if (exportDest.backend) {
    exportDest.picking = true;
    syncExportDestUi();
    try {
      applyExportTarget(await Bridge.chooseExportDir(t('export.dest.pickerTitle')));
    } catch (e) {
      status(t('export.dest.chooseFailed', { msg: friendlyError(e) }), 'error');
    } finally {
      exportDest.picking = false;
      syncExportDestUi();
    }
    return;
  }
  if (typeof window.showDirectoryPicker === 'function') {
    try {
      const handle = await window.showDirectoryPicker({ mode: 'readwrite' });
      exportDest.mode = 'fsa';
      exportDest.fsaHandle = handle;
      exportDest.fsaName = handle.name || '';
      exportDest.missing = false;
      syncExportDestUi();
    } catch (e) {
      if (e?.name !== 'AbortError') status(t('export.dest.chooseFailed', { msg: friendlyError(e) }), 'error');
    }
  }
};
$('btn-export-open').onclick = () => {
  Bridge.openExportDir().catch(e => status(t('export.dest.openFailed', { msg: friendlyError(e) }), 'error'));
};
$('btn-export-reset').onclick = async () => {
  if (exportDest.backend) {
    try { applyExportTarget(await Bridge.resetExportDir()); }
    catch (e) { status(t('export.dest.chooseFailed', { msg: friendlyError(e) }), 'error'); }
    return;
  }
  exportDest.mode = 'browser';
  exportDest.fsaHandle = null;
  exportDest.fsaName = '';
  syncExportDestUi();
};

function syncExportControls() {
  document.querySelectorAll('[data-quality]').forEach(b => b.classList.toggle('active', b.dataset.quality === settings.export.quality));
  document.querySelectorAll('[data-fps]').forEach(b => b.classList.toggle('active', +b.dataset.fps === +settings.export.fps));
  const v = videoSize();
  $('exp-size-note').textContent = (v ? `${v.w}×${v.h} · ${v.fps} fps · ` : '') + t('export.file') + (settings.export.quality === '2160' ? ' · ' + t('export.4k') : '');
  syncExportDestUi();
}
document.querySelectorAll('[data-quality]').forEach(b => { b.onclick = () => { settings.export.quality = b.dataset.quality; persist(); syncExportControls(); }; });
document.querySelectorAll('[data-fps]').forEach(b => { b.onclick = () => { settings.export.fps = +b.dataset.fps; persist(); syncExportControls(); }; });
{ // self-check: 1080p 16:9 is 1920x1080, 4K 9:16 is 2160x3840
  const keep = { ...settings.export };
  Object.assign(settings.export, { quality: '1080', aspect: '16:9', fps: 60 });
  const a = videoSize();
  Object.assign(settings.export, { quality: '2160', aspect: '9:16' });
  const b = videoSize();
  console.assert(a.w === 1920 && a.h === 1080 && b.w === 2160 && b.h === 3840, 'video size', a, b);
  Object.assign(settings.export, keep);
}
document.querySelectorAll('[data-aspect]').forEach(b => { b.onclick = () => setAspect(b.dataset.aspect); });
$('exp-audio').onchange = () => { settings.export.audio = $('exp-audio').checked; persist(); };
if ($('exp-shutter-blur')) $('exp-shutter-blur').onchange = () => { settings.export.shutterBlur = $('exp-shutter-blur').checked; persist(); };
const exporter = createExporter({
  engine,
  fileBase: exportFileBase,
  audioStream: recordAudioStream,
  playFromStart: () => { const sp = activeClipSpan(); seekTo(sp.playStart); play(); },
  stop: pause,
  finished: () => !state.playing,
  getBackdrop: () => backdropSpec,
  setBackdrop: setBackdropSpec,
  status,
  video: videoSize,
  syncCamera: () => { if (applyVideoCamera()) engine.draw(); },
  restoreSize: () => layoutStage(),
  saveFile: saveExportFile,
  renderOffline: renderSongOffline,
  onSaved: saved => showExportToast(saved),
  onSavedBatch: results => showExportToast(results),
});
// "the whole song" renders frame by frame, faster or slower than real time but never needing the user to watch:
// returns the MP4 blob, null when cancelled, or undefined when this browser cannot (the caller then records in real time)
async function renderSongOffline(withAudio, isCancelled, label = '') {
  if (!state.motion) return undefined;
  const v = videoSize() || { w: engine.canvas.width, h: engine.canvas.height, fps: +settings.export.fps || 60 };
  const even = n => Math.max(2, Math.round(n / 2) * 2);
  const w = even(v.w), h = even(v.h), fps = v.fps || 60;
  if (!(await offlineVideoSupported(w, h, fps, withAudio && settings.sound.piano))) return undefined;
  pause();
  const dlg = $('render-dialog'), bar = $('render-progress'), text = $('render-text');
  let userCancel = false;
  $('render-cancel').onclick = () => { userCancel = true; };
  $('render-title').textContent = label || t('render.title');
  bar.value = 0; text.textContent = t('render.sound');
  dlg.showModal();
  const keepTime = state.time, started = performance.now();
  try {
    // the sound first, with its own percentage (it sat ~2 min at 0 % before, user 2026-11-24). Rendering it alongside
    // the frames was tried: the sound ran 2.6x slower and the whole video took longer.
    const sp = activeClipSpan();
    const stop = () => userCancel || !!isCancelled?.();
    let audio = null;
    if (withAudio && settings.sound.piano) {
      let done = false, failure = null;
      renderSongAudio(48000, p => {
        bar.value = p;
        const spent = (performance.now() - started) / 1000, left = p > 0.04 ? spent * (1 - p) / p : 0;
        text.textContent = t('render.soundPct', { snd: Math.floor(p * 100), left: left ? clockMs(left) : '…' });
      }, stop, sp).then(b => { audio = b; done = true; }, e => { failure = e; done = true; });
      while (!done) {   // a cancel leaves the sound paused for good, so wait here instead of on it
        if (stop()) return null;
        await new Promise(r => setTimeout(r, 200));
      }
      if (failure) throw failure;
    }
    const framesStarted = performance.now();
    state.exporting = true;
    engine.setExportSize({ w, h });
    const frames = Math.max(1, Math.ceil((sp.playEnd - sp.playStart) * fps));
    return await renderOfflineVideo({
      canvas: engine.canvas, w, h, fps, frames, audio,
      shutterBlur: !!settings.export.shutterBlur,
      drawFrame: (i, dtOff = 0) => {
        state.time = Math.max(sp.playStart, Math.min(sp.playEnd, sp.playStart + i / fps + dtOff));
        applyVideoCamera(1 / fps);
        engine.seek(state.time, 1 / fps);
      },
      onProgress: p => {
        bar.value = p;
        const spent = (performance.now() - framesStarted) / 1000, left = p > 0.02 ? spent * (1 - p) / p : 0;
        text.textContent = t('render.progress', { pct: Math.floor(p * 100), left: left ? clockMs(left) : '…' });
      },
      cancelled: stop,
    });
  } finally {
    state.exporting = false;
    engine.setExportSize(null);
    layoutStage();
    dlg.close();
    seekTo(keepTime);
  }
}
let recElapsedTimer = 0, recStartedAt = 0;
function fmtRecClock(sec) {
  const s = Math.max(0, Math.floor(sec));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}
function setRecordingUi(on) {
  $('btn-record').classList.toggle('recording', on);
  $('txt-record').textContent = t(on ? 'export.stop' : 'export.record');
  $('btn-record-song').disabled = on; $('btn-record-layers').disabled = on;
  $('export-menu')?.classList.toggle('recording', on);
  stageFrame.classList.toggle('is-recording', on);
  const pill = $('btn-rec-stop');
  if (pill) {
    pill.hidden = !on;
    clearInterval(recElapsedTimer);
    if (on) {
      if (!recStartedAt) recStartedAt = performance.now();
      if ($('rec-live-timer')) $('rec-live-timer').textContent = `REC ${fmtRecClock((performance.now() - recStartedAt) / 1000)}`;
      recElapsedTimer = setInterval(() => {
        if ($('rec-live-timer')) $('rec-live-timer').textContent = `REC ${fmtRecClock((performance.now() - recStartedAt) / 1000)}`;
      }, 500);
    } else {
      recStartedAt = 0;
    }
  }
  updateLiveHint();
}
$('btn-rec-stop')?.addEventListener('click', () => $('btn-record').click());
async function runExport(job) {
  $('export-menu').open = false;
  setRecordingUi(true);
  try { await job(); } catch (e) { status(t('record.failed', { msg: friendlyError(e) }), 'error'); }
  setRecordingUi(exporter.recording);
}
$('btn-export-png').onclick = async () => {
  $('export-menu').open = false;
  const btn = $('btn-export-png');
  btn.disabled = true;
  try { await exporter.png(); }
  catch (e) { status(t('record.failed', { msg: friendlyError(e) }), 'error'); }
  finally { btn.disabled = false; }
};
let cinemaPollTimer = 0;
function syncCinemaUi() {
  const isStill = $('cinema-range')?.value === 'still';
  if ($('cinema-video-opts')) $('cinema-video-opts').hidden = isStill;
}
$('cinema-range')?.addEventListener('change', syncCinemaUi);
syncCinemaUi();
function stopCinemaPoll() {
  if (cinemaPollTimer) { clearInterval(cinemaPollTimer); cinemaPollTimer = 0; }
}
function setCinemaRunningUi(running, pct = 0, text = '') {
  if ($('btn-export-cycles')) $('btn-export-cycles').disabled = running;
  if ($('btn-cinema-cancel')) $('btn-cinema-cancel').hidden = !running;
  if ($('cinema-progress-wrap')) $('cinema-progress-wrap').hidden = !running;
  if ($('cinema-progress')) $('cinema-progress').value = Math.max(0, Math.min(1, pct));
  if ($('cinema-progress-text')) $('cinema-progress-text').textContent = text;
}
function pollCinemaJob() {
  stopCinemaPoll();
  cinemaPollTimer = setInterval(async () => {
    try {
      const r = await fetch('/api/render-cycles-status');
      const d = await r.json();
      if (d.state === 'running') {
        const cur = Number(d.frame || 0), tot = Math.max(1, Number(d.total || 1));
        const pct = Math.min(1, cur / tot);
        const eta = d.etaSec != null ? clockMs(d.etaSec) : '…';
        const msg = t('export.cyclesVidProg', { cur, tot, pct: Math.round(pct * 100), eta });
        setCinemaRunningUi(true, pct, msg);
        if (!$('hud-status')?.dataset?.kind || $('hud-status').dataset.kind === 'busy') status(msg, 'busy');
      } else if (d.state === 'encoding') {
        const msg = t('export.cyclesVidEnc');
        setCinemaRunningUi(true, 0.99, msg);
        if (!$('hud-status')?.dataset?.kind || $('hud-status').dataset.kind === 'busy') status(msg, 'busy');
      } else if (d.state === 'done') {
        stopCinemaPoll();
        setCinemaRunningUi(false);
        const engLabel = d.engine === 'eevee' ? 'EEVEE Raytracing' : 'Cycles OptiX';
        status(t('export.cyclesDone', { sec: d.elapsedSec, backend: engLabel, name: d.filename }), 'ok');
        showExportToast({ mode: 'folder', filename: d.filename, dir: d.dir, path: d.path, sizeBytes: d.sizeBytes || 0 });
      } else if (d.state === 'cancelled') {
        stopCinemaPoll();
        setCinemaRunningUi(false);
        status(t('export.cyclesVidCancel'), 'info');
      } else if (d.state === 'error') {
        stopCinemaPoll();
        setCinemaRunningUi(false);
        status(t('record.failed', { msg: d.error || 'Render error' }), 'error');
      } else {
        stopCinemaPoll();
        setCinemaRunningUi(false);
      }
    } catch {
      // keep polling briefly if server is busy
    }
  }, 1000);
}
if ($('btn-cinema-cancel')) $('btn-cinema-cancel').onclick = async () => {
  try { await fetch('/api/render-cycles-cancel', { method: 'POST' }); } catch {}
  stopCinemaPoll();
  setCinemaRunningUi(false);
  status(t('export.cyclesVidCancel'), 'info');
};
if ($('btn-export-cycles')) $('btn-export-cycles').onclick = async () => {
  if (!state.fixtureName) return;
  const eng = $('cinema-engine')?.value || 'eevee';
  const rangeVal = $('cinema-range')?.value || '5';
  const aspect = settings.export?.aspect || '16:9';
  const dofSlider = settings.lighting?.dof ?? 0.35;
  const dofFstop = dofSlider <= 0.01 ? 0 : Math.max(1.8, Math.min(8.0, 2.2 / Math.max(0.28, dofSlider)));
  const glowKeys = settings.layers.fallingNotes && settings.fx?.highlightKeys !== false;

  if (rangeVal === 'still') {
    $('export-menu').open = false;
    const btn = $('btn-export-cycles');
    btn.disabled = true;
    status(t('export.cyclesBusy'), 'busy');
    try {
      const [width, height] = aspect === '9:16' ? [1080, 1920] : aspect === '1:1' ? [1440, 1440] : [1920, 1080];
      const res = await fetch('/api/render-cycles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          fixture: state.fixtureName,
          time: state.time,
          engine: eng,
          camState: engine.getCameraState(),
          mood: settings.mood || 'concert-noir',
          width,
          height,
          samples: eng === 'eevee' ? 16 : 96,
          dof: dofFstop,
          pianoModel: settings.layers.pianoModel,
          grandLid: settings.layers.grandLid,
          glowKeys,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw Error(data.error || `HTTP ${res.status}`);
      status(t('export.cyclesDone', { sec: data.elapsedSec, backend: data.backend, name: data.filename }), 'ok');
      showExportToast({ mode: 'folder', filename: data.filename, dir: data.dir, path: data.path, sizeBytes: data.sizeBytes || 0 });
    } catch (e) {
      status(t('record.failed', { msg: friendlyError(e) }), 'error');
    } finally {
      btn.disabled = false;
    }
    return;
  }

  // Video clip or full song render via background Blender worker + real Salamander piano audio
  const shortSide = Number($('cinema-res')?.value || 1080);
  const fps = Number($('cinema-fps')?.value || 24);
  const even = n => Math.max(2, Math.round(n / 2) * 2);
  const ratio = aspect === '9:16' ? 9 / 16 : aspect === '1:1' ? 1 : 16 / 9;
  const width = ratio >= 1 ? even(shortSide * ratio) : shortSide;
  const height = ratio >= 1 ? shortSide : even(shortSide / ratio);
  const tStart = rangeVal === 'full' ? state.tMin : Math.max(state.tMin, state.time);
  const span = rangeVal === 'full' ? Math.max(0.5, state.tMax - state.tMin) : Number(rangeVal);
  const tEnd = Math.min(state.tMax, tStart + span);
  if (tEnd <= tStart + 0.1) {
    status(t('record.failed', { msg: 'Playhead is at the end of the song — seek earlier first' }), 'error');
    return;
  }

  pause();
  setCinemaRunningUi(true, 0.01, t('export.cyclesVidPrep'));
  status(t('export.cyclesVidPrep'), 'busy');
  try {
    let audioWavBase64 = '';
    if (settings.export.audio && settings.sound.piano && state.motion) {
      audioWavBase64 = await renderClipAudioWavBase64(tStart, tEnd, 44100);
    }
    const camMode = ['pianistPov', 'concert45', 'grand', 'closeup'].includes(settings.camera) ? settings.camera : 'custom';
    const res = await fetch('/api/render-cycles-video', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        fixture: state.fixtureName,
        start: tStart,
        end: tEnd,
        fps,
        engine: eng,
        width,
        height,
        samples: eng === 'eevee' ? 16 : 20,
        mood: settings.mood || 'concert-noir',
        dof: dofFstop,
        camera: camMode,
        camState: camMode === 'custom' ? engine.getCameraState() : null,
        fov: settings.pov?.fov ?? 56,
        povMotion: settings.pov?.motion ?? 1.0,
        pianoModel: settings.layers.pianoModel,
        grandLid: settings.layers.grandLid,
        glowKeys,
        audioWavBase64,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw Error(data.error || `HTTP ${res.status}`);
    setCinemaRunningUi(true, 0.02, t('export.cyclesVidProg', { cur: 0, tot: data.total, pct: 0, eta: '…' }));
    pollCinemaJob();
  } catch (e) {
    setCinemaRunningUi(false);
    status(t('record.failed', { msg: friendlyError(e) }), 'error');
  }
};
// Resume progress bar if a Blender cinematic job is already running when the page reloads
fetch('/api/render-cycles-status').then(r => r.json()).then(d => {
  if (d?.state === 'running' || d?.state === 'encoding') {
    setCinemaRunningUi(true, (d.frame || 0) / Math.max(1, d.total || 1), t('export.cyclesVidProg', { cur: d.frame || 0, tot: d.total || 1, pct: Math.round(((d.frame || 0) / Math.max(1, d.total || 1)) * 100), eta: '…' }));
    pollCinemaJob();
  }
}).catch(() => {});
$('btn-record').onclick = async () => {
  $('export-menu').open = false;
  if (exporter.recording) {
    exporter.cancel();
    try { await exporter.toggle(); } catch (e) { status(t('record.failed', { msg: friendlyError(e) }), 'error'); }
    setRecordingUi(false);
    return;
  }
  try { await exporter.toggle(settings.export.audio); setRecordingUi(true); } catch (e) { status(t('record.failed', { msg: friendlyError(e) }), 'error'); }
};
$('btn-record-song').onclick = () => runExport(() => exporter.song(settings.export.audio));
const PASS_NAMES = { piano: 'layer.piano', hands: 'layer.handsOnly', notes: 'layer.notesOnly' };
$('btn-record-layers').onclick = () => runExport(async () => {
  await exporter.layers(settings.export.audio, (id, i, n) => t('export.busy', { name: t(PASS_NAMES[id]), i, n }));
});

// ---------- language, menus, keys ----------
function refreshLanguage() {
  syncFocusButtons();
  $('btn-lang').textContent = getLang() === 'th' ? 'TH' : 'EN';
  document.querySelectorAll('#welcome-lang [data-lang]').forEach(b => b.classList.toggle('active', b.dataset.lang === getLang()));
  buildEffectList(); renderMyPresets(); renderDevices(); updatePlayUi(); setRecordingUi(exporter.recording); applyLighting();
  document.querySelectorAll('[data-cam]').forEach(b => {
    const lbl = b.querySelector('.cam-label');
    const txt = pick(CAM_NAMES, b.dataset.cam, CAMERA_PRESETS[b.dataset.cam]?.label);
    if (lbl) lbl.textContent = txt; else b.textContent = txt;
  });
  syncCameraButtons();
  syncCameraSlotUi();
  document.querySelectorAll('[data-mood]').forEach(b => { b.textContent = pick(MOOD_NAMES, b.dataset.mood, LIGHTING_MOODS[b.dataset.mood]?.label); });
  document.querySelectorAll('[data-preset]').forEach(b => { if (!b.dataset.preset.startsWith('my:')) b.textContent = presetName(b.dataset.preset); });
  document.querySelectorAll('[data-note-style]').forEach(b => {
    const id = b.dataset.noteStyle;
    b.textContent = pick(NOTE_STYLES, id, pick(NOTE_STYLES_MORE, id, id));
  });
  for (const opt of surfaceSel.options) opt.textContent = pick(SURFACE_CHOICES, opt.value, opt.value);
  paletteHost.querySelectorAll('[data-theme]').forEach(b => { if (THEME_NAMES[b.dataset.theme]) b.textContent = pick(THEME_NAMES, b.dataset.theme, b.dataset.theme); });
  rebuildPaletteFromSelect();
  rebuildTimelinePresetSelect();
  renderEffectTimeline();
  if (state.fixtureName && SONG_NAMES[state.fixtureName]) state.fileLabel = songName(state.fixtureName);
  renderSongList();
  syncEditSongPill();
  if ($('btn-preview-mode')) $('btn-preview-mode').textContent = t(previewMode === 'mix' ? 'fx.preview.mix' : 'fx.preview.iso');
  if ($('btn-preview-pause')) {
    const isPaused = !!previewCtrl?.isPaused();
    const label = t(isPaused ? 'fx.preview.play' : 'fx.preview.pause');
    $('btn-preview-pause').title = label;
    $('btn-preview-pause').setAttribute('aria-label', label);
  }
  if ($('btn-preview-collapse')) setPreviewCollapsed($('fx-preview-card')?.classList.contains('collapsed'), false);
  syncPreviewHeader();
  syncExportControls();
  syncClipUi();
  renderBuildQueue();
  vkb?.refreshI18n();
  vkb?.setRecordingState(midiRec.getStats());
  setDemoUi($('stage-demo').classList.contains('playing'));
  syncVkbUi();
  if (!$('live-take-bar').hidden) renderLiveTakeBar();
  $('midi-studio-iframe').contentWindow?.studioSetLang?.(getLang());
  if (!$('export-toast').hidden) renderExportToast();
  requestAnimationFrame(placeModeThumb);
}
onLang(refreshLanguage);
$('btn-lang').onclick = () => setLang(getLang() === 'th' ? 'en' : 'th');
document.querySelectorAll('#welcome-lang [data-lang]').forEach(b => { b.onclick = () => setLang(b.dataset.lang); });
document.addEventListener('click', e => {
  if (e.target?.closest?.('dialog') || e.target?.closest?.('.kt-select-list')) return;   // a dropdown list floats outside its menu
  for (const m of document.querySelectorAll('.menu[open]')) if (!m.contains(e.target)) m.open = false;
});
addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    if (document.querySelector('dialog[open]')) return;
    const menu = document.querySelector('.menu[open]');
    if (menu) { menu.open = false; menu.querySelector('summary').focus(); }
    else if (!$('queue-panel').hidden) { setQueueOpen(false); $('btn-queue').focus(); }
    else if (!$('inspector').hidden) { setInspector(false); $('btn-visuals').focus(); }
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.code === 'KeyZ') {
    const tag = e.target?.tagName || '';
    const isTextInput = tag === 'TEXTAREA' || (tag === 'INPUT' && !['range', 'checkbox', 'radio', 'button', 'color'].includes(e.target.type));
    if (!isTextInput && state.view !== 'edit' && !document.querySelector('dialog[open]') && $('welcome').hidden && fxUndoStack.length) {
      e.preventDefault();
      undoVisual();
      return;
    }
  }
  if (/INPUT|SELECT|TEXTAREA|BUTTON|SUMMARY/.test(e.target?.tagName || '') || document.querySelector('dialog[open]') || !$('welcome').hidden) return;
  if (state.view === 'file') {
    if (e.code === 'Space') { e.preventDefault(); $('btn-play').click(); }
    else if (e.code === 'ArrowLeft') { e.preventDefault(); seekTo(state.time - (e.shiftKey ? 0.1 : 1)); }
    else if (e.code === 'ArrowRight') { e.preventDefault(); seekTo(state.time + (e.shiftKey ? 0.1 : 1)); }
    else if (!e.ctrlKey && !e.metaKey && !e.altKey && e.code === 'KeyI') { e.preventDefault(); setClipInAt(state.time, { snap: e.shiftKey }); }
    else if (!e.ctrlKey && !e.metaKey && !e.altKey && e.code === 'KeyO') { e.preventDefault(); setClipOutAt(state.time); }
  }
  if (state.view !== 'edit' && !(state.view === 'live' && vkb?.isKeyboardEnabled()) && !e.ctrlKey && !e.metaKey && !e.altKey) {
    if (e.key === '1') setView('live', { animate: true });
    else if (e.key === '2') setView('file', { animate: true });
    else if (e.code === 'KeyT') $('top-view')?.click();
    else if (e.code === 'KeyL') $('stage-cam-lock')?.click();
    else if (e.code === 'KeyR') $('btn-cam-reset')?.click();
    else if (e.code === 'KeyV') $('btn-visuals')?.click();
    else if (e.code === 'KeyF') $('btn-fullscreen')?.click();
  }
});

// closing the tab mid-recording would lose the video: the browser asks first
addEventListener('beforeunload', e => { if (exporter.recording) { e.preventDefault(); e.returnValue = ''; } });

// ---------- welcome ----------
function setWelcomeOpen(open) {
  $('welcome').hidden = !open;
  for (const el of [document.querySelector('.topbar'), $('workspace-main'), $('transport'), $('vkb-dock')]) {
    if (el) el.inert = open;
  }
}
// first-run guide (user 2026-11-26: a new user needs to be told the steps): once after the first mode choice, then from ?
function firstRunGuide() {
  if (settings.guideSeen) return;
  settings.guideSeen = true; persist();
  $('guide-dialog').showModal();
}
$('btn-help').onclick = () => $('guide-dialog').showModal();
$('welcome-live').onclick = () => { setWelcomeOpen(false); setView('live'); firstRunGuide(); };
// about / credits: "made by Zentyr", and the piano sound's CC BY 3.0 licence asks for its credit inside the app
for (const id of ['btn-about', 'welcome-about']) $(id).onclick = () => $('about-dialog').showModal();
$('welcome-file').onclick = () => { setWelcomeOpen(false); setView('file'); firstRunGuide(); };

// ---------- frame loop ----------
let lastNow = performance.now();
// the speakers play the audio clock this much later (~0.05 s wired, 0.15-0.25 s Bluetooth): the picture waits for them.
// Not while recording in real time, which takes the sound straight from the audio clock.
const audioLag = () => exporter.recording ? 0 : Math.min(0.5, (audioCtx?.outputLatency || 0) + (audioCtx?.baseLatency || 0));
function frame(now) {
  // low-power mode draws 30 frames a second (the 4 ms slack keeps a 60 Hz screen at every second frame)
  if (settings.performance.lowPower && !state.exporting && now - lastNow < 1000 / 30 - 4) { requestAnimationFrame(frame); return; }
  const dt = Math.min(0.1, Math.max(0.001, (now - lastNow) / 1000));
  lastNow = now;
  if (state.exporting) {
    // the offline renderer draws the frames itself
  } else if (state.playing && state.motion && state.audioWaiting) {
    engine.tick(dt);   // the song clock waits while the piano sound loads, so hands and sound start together
  } else if (state.playing && state.motion) {
    const sp = activeClipSpan();
    const endBound = sp.isClip ? sp.playEnd : state.tMax;
    state.time = transport?.running && audioFor === state.motion ? Math.max(state.time, transport.time - audioLag()) : state.time + dt * +$('speed-select').value;
    if (state.time >= endBound) { state.time = endBound; pause(); }
    applyVideoCamera(dt);
    updateTime(engine.seek(state.time, dt));
  } else {
    const movedCam = applyVideoCamera(dt);
    engine.tick(dt);
    if (movedCam) engine.draw();
  }
  requestAnimationFrame(frame);
}

// ---------- start ----------
applyI18n();
enhanceSelects();
setWelcomeOpen(true);
const ready = (async () => {
  allFixtures = await Bridge.listFixtures();
  renderSongList();
  const params = new URLSearchParams(location.search);
  const model = params.get('piano');
  if (['minimal','frame','grand'].includes(model)) {
    choosePianoModel(model);
    if (model !== 'minimal') settings.layers.fallingNotes = settings.layers.handUnderGlow = false;
    if (model === 'grand') settings.layers.grandLid = params.get('lid') !== 'closed';
  }
  const want = params.get('fixture');
  const first = (want && allFixtures.some(f => f.name === want) && want) || defaultSong();
  // A shared song link can open the same hand as the study, without saving a new default.
  if (first?.startsWith('studio-n7-') || first?.startsWith('v5b-')) {
    settings.layers.fallingNotes = settings.layers.handUnderGlow = false;
    settings.layers.handStyle = 'natural7';
    settings.layers.hands = true;
    settings.performance.naturalLight = true;
  }
  const style = params.get('hand');
  if (style && Array.from($('hand-style').options).some(option => option.value === style)) {
    settings.layers.handStyle = style;
    settings.layers.hands = true;
  }
  const fxPreset = params.get('fxPreset');
  if (fxPreset && Object.hasOwn(PRESETS, fxPreset) && model === 'minimal') {
    settings.preset = fxPreset;
    settings.fx = null;
    settings.layers.fallingNotes = true;
  }
  const camParam = params.get('camera');
  if (camParam && (CAMERA_PRESETS[camParam] || VIDEO_CAMS.includes(camParam))) {
    settings.camera = camParam;
  }
  applyAll();
  refreshLanguage();
  loadExportTarget().catch(() => {});
  pollBuildQueue({ initial: true }).catch(() => {});
  const keyStudy = params.get('demo') === 'keys';
  if (keyStudy || params.get('demo') === 'hands') {
    const finish = params.get('finish');
    if (finish && Array.from($('key-finish').options).some(option => option.value === finish)) {
      settings.layers.keyFinish = finish;
      settings.layers.keys = true;
    }
    await applyLayers();
    const res = await fetch('out/chord-shapes.motion.json');
    if (!res.ok) throw Error('Hand preview: ' + res.status);
    state.fileLabel = t(keyStudy ? 'keys.demoSong' : 'hand.demoSong');
    const demo = await res.json();
    demo.notes = demo.contacts.map(({ noteId, keyId, phases }) => ({
      id: noteId, pitch: Number(keyId.slice(3)), on: phases.hold[0], off: phases.hold[1],
    }));
    await applyMotion(demo);
    // Frame both wrists in the hand study. The upright note view still follows the score.
    const scoreCamera = autoCam;
    autoCam = { sample: (time, aspect, upright) => {
      if (upright) return scoreCamera.sample(time, aspect, true);
      if (keyStudy && settings.layers.keyFinish==='water') return {
        target:[0,-.09,-.34],distance:Math.max(1.85,2.60/aspect),yaw:.28,pitch:.60,fov:39,
      };
      if (keyStudy) return {
        target: [-.075, .012, -.080], distance: Math.max(.44, .80 / aspect), yaw: -.19, pitch: .87, fov: 36,
      };
      return {target: [-.075, .01, -.018], distance: Math.max(.48, .97 / aspect), yaw: 0, pitch: 1.43, fov: 36};
    } };
    seekTo(0.57);
  } else if (first) {
    await loadFixture(first);
    const start = Number(params.get('t'));
    if (params.has('t') && Number.isFinite(start)) seekTo(start);
  } else {
    await applyEmptyStage();
  }
  const mode = params.get('mode');
  if (mode) { setWelcomeOpen(false); setView(mode); }
  else if (want) setWelcomeOpen(false);   // welcome is up from the first paint (no flash of the half-loaded app on refresh)
  const camera = params.get('camera');
  if (camera && (Object.hasOwn(CAMERA_PRESETS, camera) || VIDEO_CAMS.includes(camera))) {
    setCameraPreset(camera, false);
  }
  state.ready = true;
  requestAnimationFrame(frame);
})();
ready.catch(err => fail(err));

window.pianoStudio = {
  ready: () => ready.then(() => window.pianoStudio.state()),
  state: () => ({
    ready: state.ready, view: state.view, fixture: state.fixtureName, settings: structuredClone(settings),
    time: state.time, duration: state.tMax - state.tMin, layers: engine.getLayers(), camera: engine.getCameraState(),
    midiConnected: live.connected, liveNotesPlayed: state.liveNotesPlayed, lang: getLang(),
  }),
  seek: seekTo, play, pause, setView, setMode: setView, choosePreset, setMood, setAspect, setCameraPreset, setCameraLocked,
  setLang, triggerLiveDemo, stopLiveDemo, toggleLiveDemo, loadFixture, exportPngDataUrl: () => engine.exportPngDataUrl(),
  exportTarget: () => ({ ...exportDest, fsaHandle: undefined }),
  buildQueue: () => lastQueueData,
  virtualKeyboard: () => vkb?.getState(),
  liveRecorder: () => midiRec.getStats(),
  safeGuideVisible: () => !$('safe-guide').hidden,
  abComparing: () => Boolean(abSnapshot),
  undoVisual,
  undoDepth: () => fxUndoStack.length,
  setRecordingUi,
  setClipRange,
  clearClipRange,
  previewClip,
  snapToNearestNote,
  getClipState: () => ({ ...state.clip, span: activeClipSpan() }),
};
