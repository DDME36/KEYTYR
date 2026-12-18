"""Generate external/runs/v4.1-review/index.html — randomized, reload-persistent Blind 1x A/B viewer."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / 'external/runs/v4.1-review'

HTML_TEMPLATE = r"""<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KEYTYR · Blind A/B 1× Review (V4.1)</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; background: #0c0e12; color: #f3efe6; color-scheme: dark;
    font: 15px/1.55 "Leelawadee UI", "Segoe UI", system-ui, sans-serif;
  }
  main { max-width: 1240px; margin: 0 auto; padding: 18px 24px 44px; }
  header, .row, nav { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  header { border-bottom: 1px solid #282d36; padding-bottom: 14px; }
  h1 { font-size: 19px; margin: 0; font-weight: 600; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .brand { font: 800 13px "Segoe UI", sans-serif; color: #f0cb89; letter-spacing: .18em; }
  .badge { font-size: 12px; padding: 3px 10px; border-radius: 999px; background: #1e2430; color: #9ec5ff; border: 1px solid #2e3b52; }
  .badge.revealed { background: #1c2e22; color: #86efac; border-color: #2f5c3d; }
  .badge.heldout { background: #2c2235; color: #d8b4fe; border-color: #533a6b; }
  button, select, input[type="text"] {
    font: inherit; color: inherit; background: #1a1e25; border: 1px solid #323844;
    border-radius: 8px; padding: 7px 13px; min-height: 38px;
  }
  button, select { appearance: none; cursor: pointer; font-weight: 600; }
  button:hover:not(:disabled), select:hover:not(:disabled) { background: #262c36; }
  button:disabled, select:disabled { opacity: 0.42; cursor: not-allowed; }
  select {
    padding-right: 32px;
    background: #1a1e25 url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='13' height='8'%3E%3Cpath d='M1 1 L6.5 6.5 L12 1' stroke='%23ccc' stroke-width='1.6' fill='none'/%3E%3C/svg%3E") no-repeat right 10px center;
  }
  button[aria-pressed="true"], .primary { background: #f0cb89; color: #161410; border-color: #f0cb89; }
  button.reveal-btn { background: #202838; border-color: #4b6189; color: #c7dcff; }
  button.reveal-btn:hover:not(:disabled) { background: #2b354b; }
  button.choice { background: #182027; border-color: #344150; color: #d7e2f0; font-size: 13.5px; padding: 6px 12px; min-height: 35px; }
  button.choice[aria-pressed="true"] { background: #4ade80; color: #09170e; border-color: #4ade80; }
  button.danger-ghost { background: transparent; border-color: #4a3338; color: #f1a7b0; font-size: 13px; min-height: 34px; padding: 5px 10px; }
  button.export-btn { background: #1b2a22; border-color: #3a6b4e; color: #a7f3c5; font-size: 13.5px; min-height: 36px; }
  nav { padding: 13px 0 10px; }
  .group { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; }
  .tabs button { min-width: 108px; }
  #viewportWrap { position: relative; background: #000; border-radius: 10px; overflow: hidden; border: 1px solid #262b34; }
  .screen {
    position: relative; width: 100%; aspect-ratio: 1280 / 360; overflow: hidden;
    background: #000; cursor: pointer; user-select: none;
  }
  .screen + .screen { border-top: 2px solid rgba(255,255,255,0.22); }
  .crop { position: absolute; inset: 0; overflow: hidden; }
  .screen video {
    width: 100%; position: absolute; left: 0; top: 0;
    object-fit: fill; pointer-events: none; transform-origin: 50% 50%;
  }
  .overlayTag {
    position: absolute; left: 12px; top: 10px; z-index: 4; pointer-events: none;
    background: rgba(11, 13, 18, 0.86); border: 1px solid rgba(240, 203, 137, 0.55);
    color: #f6e7c8; border-radius: 7px; padding: 4px 11px; font-size: 13px; font-weight: 700;
    display: flex; align-items: center; gap: 8px;
  }
  .overlayTag .sub { font-weight: 500; color: #9fb0c8; font-size: 12px; font-family: Consolas, monospace; }
  #loading {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    background: rgba(10, 12, 16, 0.85); color: #f0cb89; font-weight: 600; z-index: 10;
  }
  #loading.hidden { display: none; }
  .num { font: 13.5px Consolas, monospace; font-variant-numeric: tabular-nums; color: #f0cb89; }
  #media { padding-top: 11px; }
  .panel {
    margin-top: 12px; padding: 14px 16px; border-radius: 10px;
    background: #13171e; border: 1px solid #262d39;
  }
  .voteGrid { display: grid; gap: 12px; }
  .qRow { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .qLabel { font-weight: 600; font-size: 14px; color: #e9e4d8; }
  .noteInputs { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  #obsTime { width: 130px; font-family: Consolas, monospace; font-size: 13.5px; }
  #obsReason { flex: 1; min-width: 240px; font-size: 14px; }
  .lockedBox {
    margin-top: 12px; padding: 11px 14px; border-radius: 9px;
    background: #12161d; border: 1px dashed #2e3748; color: #8f9bb0; font-size: 13.5px;
  }
  #inspectPanel { display: none; }
  #inspectPanel.visible { display: block; }
  #chart { position: relative; height: 58px; background: #16191f; border-radius: 6px; border: 1px solid #2c313b; overflow: hidden; margin-top: 6px; }
  #chart svg { width: 100%; height: 100%; display: block; }
  #marker { position: absolute; top: 0; bottom: 0; width: 2px; background: #ffd088; pointer-events: none; }
  #seek, #blindSeek { width: 100%; cursor: pointer; }
  #seek { position: absolute; inset: 0; opacity: 0; height: 100%; margin: 0; }
  #blindScrubWrap { margin-top: 10px; display: flex; align-items: center; gap: 10px; }
  #blindSeek { accent-color: #f0cb89; height: 6px; }
  .muted { color: #96a1b4; font-size: 13px; }
  .progressPills { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .pill { font-size: 12px; padding: 2px 8px; border-radius: 6px; background: #1a2029; border: 1px solid #2c3442; color: #98a4b8; }
  .pill.done { background: #182b20; border-color: #2f5b40; color: #86efac; }
  .pill.active { border-color: #f0cb89; color: #f0cb89; }
  kbd { font: bold 11.5px Consolas, monospace; color: #eee; border: 1px solid #484f5c; border-radius: 4px; padding: 1px 5px; background: #1d2129; }
</style>
</head>
<body>
<main>
  <header>
    <h1>
      <span class="brand">KEYTYR</span>
      <span>Blind A/B · ตัดสินด้วยตาที่ความเร็วปกติ 1×</span>
      <span id="modeBadge" class="badge">โหมดปิดชื่อ (Blind 1×)</span>
      <span id="clipKindBadge" class="badge" style="display:none"></span>
    </h1>
    <div class="group">
      <select id="clipSel" aria-label="เลือกท่อนเพลง"></select>
      <select id="pairSel" aria-label="เลือกคู่เทียบ"></select>
    </div>
  </header>

  <nav>
    <div class="group tabs">
      <button id="btnA" aria-pressed="true">เทค A</button>
      <button id="btnB" aria-pressed="false">เทค B</button>
      <button id="btnStack" aria-pressed="false" title="ดูเทค A และ B พร้อมกันบน-ล่าง">ซ้อน A+B</button>
    </div>
    <div class="group">
      <span id="timeTxt" class="num">0.000 s</span>
      <span class="muted">ปิดเสียงทั้งสองเทคเท่ากัน</span>
      <button id="exportBtn" class="export-btn">ส่งออกผล JSON</button>
      <button id="resetBtn" class="danger-ghost" title="สร้างลำดับสุ่มใหม่และล้างคำตอบทั้งหมด">สุ่มลำดับรอบใหม่</button>
    </div>
  </nav>

  <div id="viewportWrap">
    <div id="loading">กำลังโหลดวิดีโอ 60 fps...</div>
    <div id="screen1" class="screen" role="button" tabindex="0" aria-label="คลิกเพื่อสลับเทค A/B">
      <div class="overlayTag"><span id="tag1">เทค A</span><span id="sub1" class="sub"></span></div>
      <div class="crop"><video id="vid1" muted loop playsinline preload="auto"></video></div>
    </div>
    <div id="screen2" class="screen" style="display:none">
      <div class="overlayTag"><span id="tag2">เทค B</span><span id="sub2" class="sub"></span></div>
      <div class="crop"><video id="vid2" muted loop playsinline preload="auto"></video></div>
    </div>
  </div>

  <div class="row" id="media">
    <div class="group">
      <button id="playBtn" class="primary">เล่น</button>
      <button id="prevBtn">−1 เฟรม</button>
      <button id="nextBtn">+1 เฟรม</button>
      <span id="speedLockNote" class="muted">ความเร็ว 1× (ปกติ · โหมด Blind)</span>
    </div>
    <div class="group">
      <span id="trialCounter" class="muted"></span>
    </div>
  </div>

  <div id="blindScrubWrap">
    <input id="blindSeek" type="range" min="0" max="1000" step="1" value="0" aria-label="เลื่อนเวลา">
  </div>

  <section class="panel" id="votePanel">
    <div class="voteGrid">
      <div class="qRow">
        <span class="qLabel">1. ที่ความเร็วปกติ 1× คุณเห็นความต่างระหว่างเทค A กับเทค B หรือไม่?</span>
        <div class="group" id="qDiffGroup">
          <button class="choice" data-diff="clear" aria-pressed="false">เห็นชัด</button>
          <button class="choice" data-diff="slight" aria-pressed="false">เห็นเล็กน้อย</button>
          <button class="choice" data-diff="none" aria-pressed="false">แยกไม่ออก</button>
        </div>
      </div>
      <div class="qRow">
        <span class="qLabel">2. ฝั่งไหนดูเหมือนคนเล่นเปียโนจริงมากกว่า?</span>
        <div class="group" id="qPrefGroup">
          <button class="choice" data-pref="A" aria-pressed="false">เทค A</button>
          <button class="choice" data-pref="B" aria-pressed="false">เทค B</button>
          <button class="choice" data-pref="tie" aria-pressed="false">พอ ๆ กัน</button>
          <button class="choice" data-pref="unsure" aria-pressed="false">ไม่แน่ใจ</button>
        </div>
      </div>
      <div class="noteInputs">
        <input id="obsTime" type="text" placeholder="เวลา เช่น 2.13s" aria-label="ช่วงเวลาที่สังเกต">
        <button id="stampTimeBtn" type="button" style="min-height:36px;font-size:13px">จับเวลาตอนนี้</button>
        <input id="obsReason" type="text" placeholder="เหตุผล / จุดที่เห็น (เช่น ข้อมือดีดสูงเกิน, นิ้วลงคอร์ดพร้อมกัน, มือดูเป็นธรรมชาติกว่า)" aria-label="เหตุผล">
        <button id="saveVoteBtn" type="button" class="primary" disabled>บันทึกคำตอบและเปิดเฉลย</button>
        <button id="revealOnlyBtn" type="button" class="reveal-btn">เฉลยโดยไม่โหวต</button>
      </div>
      <div class="row">
        <span id="voteStatus" class="muted">เลือกคำตอบทั้ง 2 ข้อเพื่อบันทึกและปลดล็อกชื่อรุ่น มุมข้าง มุมใกล้ และสโลว์โมชัน</span>
      </div>
      <div class="progressPills" id="progressPills"></div>
    </div>
  </section>

  <div id="lockedHint" class="lockedBox">
    🔒 โหมด Blind 1× ล็อกชื่อรุ่น, มุมข้าง, ซูมมือ, สโลว์โมชัน 0.5×/0.25× และกราฟจุดต่างมากสุดไว้ชั่วคราว — กดบันทึกคำตอบด้านบนเพื่อปลดล็อกเครื่องมือตรวจละเอียดสำหรับคู่เทียบนี้
  </div>

  <section class="panel" id="inspectPanel">
    <div class="row" style="margin-bottom:10px">
      <div class="group">
        <strong style="color:#86efac">เฉลยและเครื่องมือตรวจละเอียด</strong>
        <button id="hideRevealBtn" class="reveal-btn" style="min-height:33px;font-size:13px">กลับโหมดปิดชื่อ</button>
      </div>
      <div class="group">
        <select id="camSel" aria-label="มุมกล้อง">
          <option value="room">มุมห้องซ้อม (1× หลัก)</option>
          <option value="side">มุมข้าง (Side)</option>
        </select>
        <select id="zoomSel" aria-label="ขยายมุมกล้อง">
          <option value="50:1">ภาพเต็ม</option>
          <option value="25:1.8">ซูมมือซ้าย</option>
          <option value="50:1.8">ซูมกลาง</option>
          <option value="75:1.8">ซูมมือขวา</option>
        </select>
        <select id="rateSel" aria-label="ความเร็ว">
          <option value="1" selected>1× (ปกติ)</option>
          <option value="0.5">0.5×</option>
          <option value="0.25">0.25×</option>
        </select>
        <button id="jumpBtn" style="border-color:#6b5839;color:#f0cb89">กระโดดไปจุดที่ต่างกันมากสุด</button>
      </div>
    </div>
    <div id="revealNamesBox" style="margin-bottom:10px;font-size:14px"></div>
    <div class="row" style="margin-bottom:4px">
      <span class="muted">ความต่างตำแหน่งข้อมือ 3 มิติระหว่างสองเทค (มม.)</span>
      <span id="gapNow" class="num">—</span>
    </div>
    <div id="chart">
      <svg viewBox="0 0 1000 60" preserveAspectRatio="none">
        <path id="shade" fill="#203b3b"></path>
        <path id="line" fill="none" stroke="#7dd3c0" stroke-width="1.8" vector-effect="non-scaling-stroke"></path>
      </svg>
      <div id="marker"></div>
      <input id="seek" type="range" min="0" max="1000" step="1" value="0" aria-label="เลื่อนเวลาบนกราฟ">
    </div>
    <div id="statsBox" class="muted" style="margin-top:10px;color:#d6e0f0"></div>
  </section>

  <p class="muted" style="margin-top:14px">
    คลิกที่ภาพหรือกด <kbd>A</kbd> / <kbd>B</kbd> เพื่อสลับเทคทันทีในเฟรมเดียวกัน · <kbd>Space</kbd> เล่น/หยุด · <kbd>←</kbd> <kbd>→</kbd> เลื่อนทีละเฟรม · ลำดับสุ่มและผลโหวตถูกเก็บอัตโนมัติในเบราว์เซอร์เมื่อรีโหลดหน้า
  </p>
</main>

<script>
const STORAGE_KEY = 'keytyr_v41_blind_session_v1';
const CONFIG = __CONFIG_JSON__;

const TAKE_LABELS = {
  'v3.2': 'V3.2 (ฐานเดิม)',
  'v4-soft': 'V4 เดิม · นุ่มนวล (Soft)',
  'v4-classical': 'V4 เดิม · คลาสสิก (Classical)',
  'v4-bold': 'V4 เดิม · หนักแน่น (Bold)',
  'v4.1-soft': 'V4.1 · นุ่มนวล (Soft)',
  'v4.1-classical': 'V4.1 · คลาสสิก (Classical)',
  'v4.1-bold': 'V4.1 · หนักแน่น (Bold)',
};

const PAIR_DEFS = [
  { id: 'primary_classical', label: 'คู่หลัก · คลาสสิก (รุ่นใหม่เทียบฐาน V4)', stack: 'classical', rows: [1, 2], tags: ['v4-classical', 'v4.1-classical'], hasSide: true, devOnly: false },
  { id: 'secondary_v32',     label: 'คู่รอง · คลาสสิก (พัฒนาการจากฐานก่อนหน้า)', stack: 'classical', rows: [0, 2], tags: ['v3.2', 'v4.1-classical'], hasSide: true, devOnly: false },
  { id: 'style_soft',        label: 'สไตล์นุ่มนวล (Soft)', stack: 'styles', rows: [0, 1], tags: ['v4-soft', 'v4.1-soft'], hasSide: false, devOnly: true },
  { id: 'style_bold',        label: 'สไตล์หนักแน่น (Bold)', stack: 'styles', rows: [2, 3], tags: ['v4-bold', 'v4.1-bold'], hasSide: false, devOnly: true },
];

function randUint32() {
  const buf = new Uint32Array(1);
  crypto.getRandomValues(buf);
  return buf[0];
}

function shuffleInPlace(arr) {
  for (let i = arr.length - 1; i > 0; i--) {
    const j = randUint32() % (i + 1);
    [arr[i], arr[j]] = [arr[j], arr[i]];
  }
  return arr;
}

function allTrialKeys() {
  const keys = [];
  for (const c of CONFIG.clips) {
    for (const p of PAIR_DEFS) {
      if (p.devOnly && !c.hasAllStyles) continue;
      keys.push(`${c.id}:${p.id}`);
    }
  }
  return keys;
}

function createFreshSession() {
  const keys = allTrialKeys();
  // Counterbalanced flips: half [0,1], half [1,0] (within +-1 when odd), then Fisher-Yates shuffled.
  const flips = keys.map((_, i) => i % 2);
  if (keys.length % 2 === 1 && (randUint32() & 1)) flips[flips.length - 1] = 1;
  shuffleInPlace(flips);
  const assignments = {};
  keys.forEach((k, idx) => { assignments[k] = flips[idx] ? [1, 0] : [0, 1]; });
  return {
    schemaVersion: 1,
    sessionId: 'v41-' + randUint32().toString(16).padStart(8, '0') + '-' + Date.now().toString(36),
    createdAt: new Date().toISOString(),
    assignments,
    responses: {},
  };
}

function loadSession() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      const keys = allTrialKeys();
      if (parsed && parsed.assignments && keys.every(k => Array.isArray(parsed.assignments[k]) && parsed.assignments[k].length === 2)) {
        parsed.responses = parsed.responses || {};
        return parsed;
      }
    }
  } catch {}
  const fresh = createFreshSession();
  saveSession(fresh);
  return fresh;
}

function saveSession(sess) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(sess)); } catch {}
}

let session = loadSession();
let summary = null;
const blobCache = {};
let clipId = CONFIG.clips[0].id;
let pairId = 'primary_classical';
let activeSlot = 0; // 0 = A, 1 = B
let stackMode = false;
let camMode = 'room';
let manualReveal = {}; // key -> boolean (for viewing after vote or reveal-only)
let draftDiff = '';
let draftPref = '';

const els = {
  clipSel: document.getElementById('clipSel'),
  pairSel: document.getElementById('pairSel'),
  clipKindBadge: document.getElementById('clipKindBadge'),
  modeBadge: document.getElementById('modeBadge'),
  btnA: document.getElementById('btnA'),
  btnB: document.getElementById('btnB'),
  btnStack: document.getElementById('btnStack'),
  exportBtn: document.getElementById('exportBtn'),
  resetBtn: document.getElementById('resetBtn'),
  screen1: document.getElementById('screen1'),
  screen2: document.getElementById('screen2'),
  vid1: document.getElementById('vid1'),
  vid2: document.getElementById('vid2'),
  tag1: document.getElementById('tag1'),
  tag2: document.getElementById('tag2'),
  sub1: document.getElementById('sub1'),
  sub2: document.getElementById('sub2'),
  loading: document.getElementById('loading'),
  playBtn: document.getElementById('playBtn'),
  prevBtn: document.getElementById('prevBtn'),
  nextBtn: document.getElementById('nextBtn'),
  timeTxt: document.getElementById('timeTxt'),
  speedLockNote: document.getElementById('speedLockNote'),
  trialCounter: document.getElementById('trialCounter'),
  blindSeek: document.getElementById('blindSeek'),
  qDiffGroup: document.getElementById('qDiffGroup'),
  qPrefGroup: document.getElementById('qPrefGroup'),
  obsTime: document.getElementById('obsTime'),
  stampTimeBtn: document.getElementById('stampTimeBtn'),
  obsReason: document.getElementById('obsReason'),
  saveVoteBtn: document.getElementById('saveVoteBtn'),
  revealOnlyBtn: document.getElementById('revealOnlyBtn'),
  voteStatus: document.getElementById('voteStatus'),
  progressPills: document.getElementById('progressPills'),
  lockedHint: document.getElementById('lockedHint'),
  inspectPanel: document.getElementById('inspectPanel'),
  hideRevealBtn: document.getElementById('hideRevealBtn'),
  camSel: document.getElementById('camSel'),
  zoomSel: document.getElementById('zoomSel'),
  rateSel: document.getElementById('rateSel'),
  jumpBtn: document.getElementById('jumpBtn'),
  revealNamesBox: document.getElementById('revealNamesBox'),
  gapNow: document.getElementById('gapNow'),
  shade: document.getElementById('shade'),
  line: document.getElementById('line'),
  marker: document.getElementById('marker'),
  seek: document.getElementById('seek'),
  statsBox: document.getElementById('statsBox'),
};

function currentClip() { return CONFIG.clips.find(c => c.id === clipId) || CONFIG.clips[0]; }
function currentPair() { return PAIR_DEFS.find(p => p.id === pairId) || PAIR_DEFS[0]; }
function trialKey() { return `${clipId}:${pairId}`; }
function isRevealed() { return !!manualReveal[trialKey()]; }

function mappedSlots() {
  const p = currentPair();
  const order = session.assignments[trialKey()] || [0, 1];
  return [
    { row: p.rows[order[0]], tag: p.tags[order[0]] },
    { row: p.rows[order[1]], tag: p.tags[order[1]] },
  ];
}

function stackRowCount() {
  return currentPair().stack === 'styles' ? 4 : 3;
}

function currentVideoFile() {
  const p = currentPair();
  const useSide = isRevealed() && camMode === 'side' && p.hasSide;
  if (p.stack === 'styles') return `${clipId}-styles-room-60fps.mp4`;
  return useSide ? `${clipId}-classical-side-60fps.mp4` : `${clipId}-classical-room-60fps.mp4`;
}

function pairDeltaMeta() {
  if (!summary || !summary.deltas || !summary.deltas[clipId]) return null;
  const [t0, t1] = currentPair().tags;
  return summary.deltas[clipId][`${t0}__${t1}`] || summary.deltas[clipId][`${t1}__${t0}`] || null;
}

function populateSelectors() {
  els.clipSel.innerHTML = '';
  for (const c of CONFIG.clips) {
    const opt = document.createElement('option');
    opt.value = c.id;
    opt.textContent = `${c.title} (${c.coreStart}–${c.coreEnd}s)${c.isHeldOut ? ' · เพลงกันไว้ใหม่' : ''}`;
    els.clipSel.appendChild(opt);
  }
  els.clipSel.value = clipId;
  rebuildPairSelector();
}

function rebuildPairSelector() {
  const c = currentClip();
  const allowed = PAIR_DEFS.filter(p => !p.devOnly || c.hasAllStyles);
  if (!allowed.some(p => p.id === pairId)) pairId = allowed[0].id;
  els.pairSel.innerHTML = '';
  for (const p of allowed) {
    const opt = document.createElement('option');
    opt.value = p.id;
    opt.textContent = p.label;
    els.pairSel.appendChild(opt);
  }
  els.pairSel.value = pairId;
}

function applyRowTransform(vid, rowIdx) {
  const nRows = stackRowCount();
  vid.style.height = `${nRows * 100}%`;
  vid.style.top = `${-rowIdx * 100}%`;
  const [ox, sc] = isRevealed() ? els.zoomSel.value.split(':').map(Number) : [50, 1];
  const centerPct = ((rowIdx + 0.5) / nRows) * 100;
  vid.style.transformOrigin = `${ox}% ${centerPct}%`;
  vid.style.transform = sc === 1 ? 'none' : `scale(${sc})`;
}

function loadDraftFromResponse() {
  const resp = session.responses[trialKey()];
  draftDiff = resp ? (resp.difference || '') : '';
  draftPref = resp ? (resp.preference || '') : '';
  els.obsTime.value = resp ? (resp.timestampNote || '') : '';
  els.obsReason.value = resp ? (resp.reason || '') : '';
}

function updateVoteButtons() {
  els.qDiffGroup.querySelectorAll('button').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.diff === draftDiff));
  });
  els.qPrefGroup.querySelectorAll('button').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.pref === draftPref));
  });
  els.saveVoteBtn.disabled = !(draftDiff && draftPref);
}

function updateProgressPills() {
  const keys = allTrialKeys();
  const votedCount = keys.filter(k => session.responses[k] && !session.responses[k].skippedVote).length;
  els.trialCounter.textContent = `ประเมินแล้ว ${votedCount} / ${keys.length} คู่`;
  els.progressPills.innerHTML = '';
  for (const c of CONFIG.clips) {
    const k = `${c.id}:primary_classical`;
    const r = session.responses[k];
    const span = document.createElement('span');
    span.className = 'pill' + (r && !r.skippedVote ? ' done' : '') + (k === trialKey() ? ' active' : '');
    span.textContent = `${c.shortName}${r && !r.skippedVote ? ' ✓' : ''}`;
    els.progressPills.appendChild(span);
  }
}

function updateUI() {
  const c = currentClip();
  const p = currentPair();
  const rev = isRevealed();
  const [slotA, slotB] = mappedSlots();

  els.clipKindBadge.style.display = c.isHeldOut ? 'inline-block' : 'none';
  els.clipKindBadge.className = 'badge heldout';
  els.clipKindBadge.textContent = 'เพลงกันไว้ (Held-out ใหม่)';

  // Blind mode strictly hides all version strings from visible UI and attributes!
  const labelA = rev ? `เทค A · ${TAKE_LABELS[slotA.tag]}` : 'เทค A';
  const labelB = rev ? `เทค B · ${TAKE_LABELS[slotB.tag]}` : 'เทค B';
  els.btnA.textContent = labelA;
  els.btnB.textContent = labelB;
  els.btnA.setAttribute('aria-pressed', String(!stackMode && activeSlot === 0));
  els.btnB.setAttribute('aria-pressed', String(!stackMode && activeSlot === 1));
  els.btnStack.setAttribute('aria-pressed', String(stackMode));

  els.modeBadge.textContent = rev ? 'เฉลยแล้ว (โหมดตรวจละเอียด)' : 'โหมดปิดชื่อ (Blind 1×)';
  els.modeBadge.classList.toggle('revealed', rev);
  els.speedLockNote.textContent = rev
    ? `ความเร็ว ${els.rateSel.value}× · ${camMode === 'side' ? 'มุมข้าง' : 'มุมห้องซ้อม'}`
    : 'ความเร็ว 1× (ปกติ · โหมด Blind)';

  // Enforce 1x playback rate in Blind mode!
  const targetRate = rev ? Number(els.rateSel.value) : 1.0;
  els.vid1.playbackRate = targetRate;
  els.vid2.playbackRate = targetRate;

  if (stackMode) {
    els.screen2.style.display = 'block';
    applyRowTransform(els.vid1, slotA.row);
    applyRowTransform(els.vid2, slotB.row);
    els.tag1.textContent = labelA;
    els.tag2.textContent = labelB;
  } else {
    els.screen2.style.display = 'none';
    const cur = activeSlot === 0 ? slotA : slotB;
    applyRowTransform(els.vid1, cur.row);
    els.tag1.textContent = activeSlot === 0 ? labelA : labelB;
  }

  els.lockedHint.style.display = rev ? 'none' : 'block';
  els.inspectPanel.classList.toggle('visible', rev);
  els.camSel.disabled = !p.hasSide;
  if (!p.hasSide) els.camSel.value = 'room';

  const resp = session.responses[trialKey()];
  if (resp && !resp.skippedVote) {
    const diffThai = { clear: 'เห็นชัด', slight: 'เห็นเล็กน้อย', none: 'แยกไม่ออก' }[resp.difference] || resp.difference;
    const prefThai = { A: 'เทค A', B: 'เทค B', tie: 'พอ ๆ กัน', unsure: 'ไม่แน่ใจ' }[resp.preference] || resp.preference;
    if (rev) {
      const pickedVer = resp.preference === 'A' ? TAKE_LABELS[slotA.tag]
        : resp.preference === 'B' ? TAKE_LABELS[slotB.tag] : prefThai;
      els.voteStatus.textContent = `บันทึกแล้ว: ความต่าง="${diffThai}", เลือก="${pickedVer}"`;
    } else {
      els.voteStatus.textContent = `บันทึกแล้ว: ความต่าง="${diffThai}", เลือก="${prefThai}"`;
    }
  } else if (rev) {
    els.voteStatus.textContent = 'เปิดเฉลยโดยยังไม่บันทึกผลโหวต — สามารถกดเลือกคำตอบและบันทึกได้ทุกเมื่อ';
  } else {
    els.voteStatus.textContent = 'เลือกคำตอบทั้ง 2 ข้อเพื่อบันทึกและปลดล็อกชื่อรุ่น มุมข้าง มุมใกล้ และสโลว์โมชัน';
  }

  if (rev) {
    els.revealNamesBox.innerHTML =
      `<b>เทค A</b> = ${TAKE_LABELS[slotA.tag]} &nbsp;|&nbsp; <b>เทค B</b> = ${TAKE_LABELS[slotB.tag]}`;
    const dm = pairDeltaMeta();
    const rA = summary && summary.rows.find(r => r.clip === clipId && r.tag === slotA.tag);
    const rB = summary && summary.rows.find(r => r.clip === clipId && r.tag === slotB.tag);
    let html = '';
    if (dm) {
      html += `<div><b>ความต่าง 3 มิติ (${TAKE_LABELS[slotA.tag]} เทียบ ${TAKE_LABELS[slotB.tag]}):</b> `
        + `ข้อมือค่ากลาง <b>${dm.wristMedMm} มม.</b> (สูงสุด ${dm.wristMaxMm} มม. ที่ t=${dm.peakTimeSec}s) · `
        + `หมุนแขน P90 <b>${dm.rollP90Deg}°</b> · งอข้อมือ P90 <b>${dm.wflexP90Deg}°</b> · นิ้ว P90 <b>${dm.fingerP90Deg}°</b></div>`;
    }
    if (rA && rB) {
      html += `<div style="margin-top:6px">`
        + `เทค A (${TAKE_LABELS[slotA.tag]}): slip=${rA.slip} มม., gap=${rA.gap} มม., absMax=${rA.absMax} มม., >3มม=${rA.over3}, meshExt=${rA.extKey ?? '—'} มม., ulnarMax=${rA.ulnarMax}°<br>`
        + `เทค B (${TAKE_LABELS[slotB.tag]}): slip=${rB.slip} มม., gap=${rB.gap} มม., absMax=${rB.absMax} มม., >3มม=${rB.over3}, meshExt=${rB.extKey ?? '—'} มม., ulnarMax=${rB.ulnarMax}°`
        + `</div>`;
    }
    els.statsBox.innerHTML = html;
    drawChart();
  } else {
    els.revealNamesBox.textContent = '';
    els.statsBox.textContent = '';
  }

  updateVoteButtons();
  updateProgressPills();
}

function drawChart() {
  const dm = pairDeltaMeta();
  if (!dm || !dm.curveMm || !dm.curveMm.length) {
    els.line.setAttribute('d', '');
    els.shade.setAttribute('d', '');
    return;
  }
  const vals = dm.curveMm;
  const mx = Math.max(1, ...vals);
  const pts = vals.map((v, i) => [
    (i / Math.max(1, vals.length - 1)) * 1000,
    56 - (v / mx) * 50,
  ]);
  const dLine = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
  els.line.setAttribute('d', dLine);
  els.shade.setAttribute('d', `${dLine} L1000 60 L0 60 Z`);
}

async function fetchBlobUrl(file) {
  if (blobCache[file]) return blobCache[file];
  const r = await fetch(file);
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${file}`);
  const u = URL.createObjectURL(await r.blob());
  blobCache[file] = u;
  return u;
}

async function loadVideoForCurrentState(preserveTime = false) {
  const prevT = preserveTime ? els.vid1.currentTime : 0;
  const wasPlaying = preserveTime ? !els.vid1.paused : false;
  els.loading.classList.remove('hidden');
  els.vid1.pause();
  els.vid2.pause();
  const file = currentVideoFile();
  const url = await fetchBlobUrl(file);
  if (els.vid1.src !== url) {
    els.vid1.src = url;
    els.vid2.src = url;
    await Promise.all([
      new Promise(res => { if (els.vid1.readyState >= 2) res(); else els.vid1.addEventListener('loadeddata', res, { once: true }); }),
      new Promise(res => { if (els.vid2.readyState >= 2) res(); else els.vid2.addEventListener('loadeddata', res, { once: true }); }),
    ]);
  }
  els.vid1.currentTime = Math.min(prevT, Math.max(0, (els.vid1.duration || 6) - 0.01));
  els.vid2.currentTime = els.vid1.currentTime;
  els.loading.classList.add('hidden');
  updateUI();
  if (wasPlaying) {
    els.vid1.play();
    if (stackMode) els.vid2.play();
    els.playBtn.textContent = 'หยุด';
  } else {
    els.playBtn.textContent = 'เล่น';
  }
}

function syncVideos(t) {
  const dur = els.vid1.duration || 1;
  const ct = Math.max(0, Math.min(dur - 0.001, t));
  els.vid1.currentTime = ct;
  els.vid2.currentTime = ct;
}

function stepFrame(delta) {
  els.vid1.pause();
  els.vid2.pause();
  els.playBtn.textContent = 'เล่น';
  syncVideos(els.vid1.currentTime + delta / 60);
}

function togglePlay() {
  if (els.vid1.paused) {
    els.vid2.currentTime = els.vid1.currentTime;
    els.vid1.play();
    if (stackMode) els.vid2.play();
    els.playBtn.textContent = 'หยุด';
  } else {
    els.vid1.pause();
    els.vid2.pause();
    els.playBtn.textContent = 'เล่น';
  }
}

function tick() {
  const dur = els.vid1.duration || 0;
  const ct = els.vid1.currentTime || 0;
  const c = currentClip();
  els.timeTxt.textContent = `${ct.toFixed(3)} s (เพลง ${(c.coreStart + ct).toFixed(2)}s)`;
  const sub = `${ct.toFixed(2)}s`;
  els.sub1.textContent = sub;
  els.sub2.textContent = sub;
  if (dur > 0) {
    const pct = Math.min(1, Math.max(0, ct / dur));
    els.blindSeek.value = String(Math.round(pct * 1000));
    els.seek.value = String(Math.round(pct * 1000));
    els.marker.style.left = `${pct * 100}%`;
    if (isRevealed()) {
      const dm = pairDeltaMeta();
      if (dm && dm.curveMm && dm.curveMm.length) {
        const idx = Math.min(dm.curveMm.length - 1, Math.round(pct * (dm.curveMm.length - 1)));
        els.gapNow.textContent = `${dm.curveMm[idx].toFixed(1)} มม.`;
      }
    }
    if (stackMode && !els.vid1.paused && Math.abs(els.vid2.currentTime - ct) > 0.035) {
      els.vid2.currentTime = ct;
    }
  }
  requestAnimationFrame(tick);
}

function buildExportPayload() {
  const trials = [];
  for (const c of CONFIG.clips) {
    for (const p of PAIR_DEFS) {
      if (p.devOnly && !c.hasAllStyles) continue;
      const k = `${c.id}:${p.id}`;
      const order = session.assignments[k] || [0, 1];
      const tagA = p.tags[order[0]];
      const tagB = p.tags[order[1]];
      const r = session.responses[k] || null;
      let chosenVersion = null;
      if (r && !r.skippedVote) {
        chosenVersion = r.preference === 'A' ? tagA : (r.preference === 'B' ? tagB : r.preference);
      }
      trials.push({
        trialKey: k,
        clip: c.id,
        isHeldOut: !!c.isHeldOut,
        pair: p.id,
        slotA: tagA,
        slotB: tagB,
        response: r,
        decodedPreferredVersion: chosenVersion,
      });
    }
  }
  return {
    schemaVersion: session.schemaVersion,
    sessionId: session.sessionId,
    createdAt: session.createdAt,
    exportedAt: new Date().toISOString(),
    totalTrials: trials.length,
    votedTrials: trials.filter(t => t.response && !t.response.skippedVote).length,
    trials,
  };
}

function exportResultsJson() {
  const payload = buildExportPayload();
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `keytyr-v41-blind-votes-${session.sessionId}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  return payload;
}

// Expose deterministic non-mutating test hook for automated UI verification.
window.__v41BlindTestHooks = {
  getSession: () => JSON.parse(JSON.stringify(session)),
  exportPayload: buildExportPayload,
  isRevealed,
  trialKey,
};

// Event bindings
els.clipSel.addEventListener('change', async () => {
  clipId = els.clipSel.value;
  rebuildPairSelector();
  camMode = 'room';
  els.camSel.value = 'room';
  els.zoomSel.value = '50:1';
  els.rateSel.value = '1';
  loadDraftFromResponse();
  await loadVideoForCurrentState(false);
});

els.pairSel.addEventListener('change', async () => {
  pairId = els.pairSel.value;
  camMode = 'room';
  els.camSel.value = 'room';
  els.zoomSel.value = '50:1';
  els.rateSel.value = '1';
  loadDraftFromResponse();
  await loadVideoForCurrentState(false);
});

els.btnA.addEventListener('click', () => { stackMode = false; activeSlot = 0; els.vid2.pause(); updateUI(); });
els.btnB.addEventListener('click', () => { stackMode = false; activeSlot = 1; els.vid2.pause(); updateUI(); });
els.btnStack.addEventListener('click', () => {
  stackMode = !stackMode;
  if (stackMode) {
    els.vid2.currentTime = els.vid1.currentTime;
    if (!els.vid1.paused) els.vid2.play();
  } else {
    els.vid2.pause();
  }
  updateUI();
});

els.screen1.addEventListener('click', () => {
  if (stackMode) return;
  activeSlot = activeSlot === 0 ? 1 : 0;
  updateUI();
});

els.playBtn.addEventListener('click', togglePlay);
els.prevBtn.addEventListener('click', () => stepFrame(-1));
els.nextBtn.addEventListener('click', () => stepFrame(1));

els.blindSeek.addEventListener('input', () => {
  const dur = els.vid1.duration || 0;
  if (dur > 0) syncVideos((Number(els.blindSeek.value) / 1000) * dur);
});
els.seek.addEventListener('input', () => {
  const dur = els.vid1.duration || 0;
  if (dur > 0) syncVideos((Number(els.seek.value) / 1000) * dur);
});

els.qDiffGroup.addEventListener('click', (ev) => {
  const btn = ev.target.closest('button[data-diff]');
  if (!btn) return;
  draftDiff = btn.dataset.diff;
  updateVoteButtons();
});

els.qPrefGroup.addEventListener('click', (ev) => {
  const btn = ev.target.closest('button[data-pref]');
  if (!btn) return;
  draftPref = btn.dataset.pref;
  updateVoteButtons();
});

els.stampTimeBtn.addEventListener('click', () => {
  const c = currentClip();
  const ct = els.vid1.currentTime || 0;
  els.obsTime.value = `${ct.toFixed(2)}s (${(c.coreStart + ct).toFixed(2)}s)`;
});

els.saveVoteBtn.addEventListener('click', () => {
  if (!draftDiff || !draftPref) return;
  session.responses[trialKey()] = {
    difference: draftDiff,
    preference: draftPref,
    timestampNote: els.obsTime.value.trim(),
    reason: els.obsReason.value.trim(),
    skippedVote: false,
    savedAt: new Date().toISOString(),
  };
  saveSession(session);
  manualReveal[trialKey()] = true;
  updateUI();
});

els.revealOnlyBtn.addEventListener('click', () => {
  if (!session.responses[trialKey()]) {
    session.responses[trialKey()] = {
      difference: null, preference: null, timestampNote: '', reason: '',
      skippedVote: true, savedAt: new Date().toISOString(),
    };
    saveSession(session);
  }
  manualReveal[trialKey()] = true;
  updateUI();
});

els.hideRevealBtn.addEventListener('click', async () => {
  manualReveal[trialKey()] = false;
  camMode = 'room';
  els.camSel.value = 'room';
  els.zoomSel.value = '50:1';
  els.rateSel.value = '1';
  await loadVideoForCurrentState(true);
});

els.camSel.addEventListener('change', async () => {
  camMode = els.camSel.value;
  await loadVideoForCurrentState(true);
});
els.zoomSel.addEventListener('change', updateUI);
els.rateSel.addEventListener('change', updateUI);

els.jumpBtn.addEventListener('click', () => {
  const dm = pairDeltaMeta();
  if (dm && typeof dm.peakTimeSec === 'number') {
    syncVideos(dm.peakTimeSec);
  }
});

els.exportBtn.addEventListener('click', exportResultsJson);

els.resetBtn.addEventListener('click', async () => {
  if (!confirm('สุ่มลำดับ A/B รอบใหม่และล้างคำตอบที่บันทึกไว้ทั้งหมด?')) return;
  session = createFreshSession();
  saveSession(session);
  manualReveal = {};
  camMode = 'room';
  els.camSel.value = 'room';
  els.zoomSel.value = '50:1';
  els.rateSel.value = '1';
  loadDraftFromResponse();
  await loadVideoForCurrentState(false);
});

document.addEventListener('keydown', (e) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
  else if (e.key === 'a' || e.key === 'A') { stackMode = false; activeSlot = 0; els.vid2.pause(); updateUI(); }
  else if (e.key === 'b' || e.key === 'B') { stackMode = false; activeSlot = 1; els.vid2.pause(); updateUI(); }
  else if (e.key === 'ArrowLeft') { e.preventDefault(); stepFrame(-1); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); stepFrame(1); }
});

(async function init() {
  populateSelectors();
  loadDraftFromResponse();
  try {
    const r = await fetch('v41_eval_summary.json');
    if (r.ok) summary = await r.json();
  } catch {}
  await loadVideoForCurrentState(false);
  requestAnimationFrame(tick);
})();
</script>
</body>
</html>
"""


def build_ui(summary_path: Path, out_html: Path) -> None:
    summary = json.loads(summary_path.read_text(encoding='utf-8'))
    cfg = {'clips': summary['clips']}
    html = HTML_TEMPLATE.replace('__CONFIG_JSON__', json.dumps(cfg, ensure_ascii=False))
    out_html.write_text(html, encoding='utf-8')
    print(f'WROTE {out_html} ({len(html)} bytes, {len(cfg["clips"])} clips)')


if __name__ == '__main__':
    build_ui(OUT_DIR / 'v41_eval_summary.json', OUT_DIR / 'index.html')
