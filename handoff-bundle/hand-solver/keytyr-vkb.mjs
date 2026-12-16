// Playable computer-keyboard & live-control bar for KEYTYR Live mode:
// - Uses KeyboardEvent.code (immune to Thai/English Windows IME layouts)
// - Two familiar QWERTY layouts: 2-Row (Z-M / Q-]) and 1-Row DAW (A-L / W-P)
// - Maps directly onto the 3D piano keyboard with optional range focus & 3D keycap/note labels

const STORAGE_KEY = 'keytyr.vkb';
const NOTE_SHARPS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const VEL_VALUES = { soft: 0.48, medium: 0.78, loud: 0.98 };

const PUNCT_LABELS = {
  BracketLeft: '[', BracketRight: ']', Equal: '=',
  Semicolon: ';', Quote: "'", Comma: ',', Period: '.', Slash: '/',
};

function codeLabel(code) {
  if (/^Key([A-Z])$/.test(code)) return code.slice(3);
  if (/^Digit([0-9])$/.test(code)) return code.slice(5);
  return PUNCT_LABELS[code] || code;
}

// Offsets are semitones above C of baseOctave (e.g. C3 = 48 when baseOctave = 3)
const TWO_ROW_BINDINGS = [
  // Lower octave row (left hand)
  ['KeyZ', 0, false], ['KeyS', 1, false], ['KeyX', 2, false], ['KeyD', 3, false],
  ['KeyC', 4, false], ['KeyV', 5, false], ['KeyG', 6, false], ['KeyB', 7, false],
  ['KeyH', 8, false], ['KeyN', 9, false], ['KeyJ', 10, false], ['KeyM', 11, false],
  // Left-hand upper extension (, L . ; /) also triggers C4..E4
  ['Comma', 12, true], ['KeyL', 13, true], ['Period', 14, true], ['Semicolon', 15, true], ['Slash', 16, true],
  // Upper octave+ row (right hand: Q..] spans C4..G5)
  ['KeyQ', 12, false], ['Digit2', 13, false], ['KeyW', 14, false], ['Digit3', 15, false],
  ['KeyE', 16, false], ['KeyR', 17, false], ['Digit5', 18, false], ['KeyT', 19, false],
  ['Digit6', 20, false], ['KeyY', 21, false], ['Digit7', 22, false], ['KeyU', 23, false],
  ['KeyI', 24, false], ['Digit9', 25, false], ['KeyO', 26, false], ['Digit0', 27, false],
  ['KeyP', 28, false], ['BracketLeft', 29, false], ['Equal', 30, false], ['BracketRight', 31, false],
];

const ONE_ROW_BINDINGS = [
  // Home-row piano centered at C(baseOctave + 1)..F(baseOctave + 2)
  ['KeyA', 12, false], ['KeyW', 13, false], ['KeyS', 14, false], ['KeyE', 15, false],
  ['KeyD', 16, false], ['KeyF', 17, false], ['KeyT', 18, false], ['KeyG', 19, false],
  ['KeyY', 20, false], ['KeyH', 21, false], ['KeyU', 22, false], ['KeyJ', 23, false],
  ['KeyK', 24, false], ['KeyO', 25, false], ['KeyL', 26, false], ['KeyP', 27, false],
  ['Semicolon', 28, false], ['Quote', 29, false],
];

const CHORD_SHAPES = [
  ['0,4,7', ''],
  ['0,3,7', 'm'],
  ['0,3,6', 'dim'],
  ['0,4,8', 'aug'],
  ['0,2,7', 'sus2'],
  ['0,5,7', 'sus4'],
  ['0,4,7,11', 'maj7'],
  ['0,3,7,10', 'm7'],
  ['0,4,7,10', '7'],
  ['0,3,7,11', 'mMaj7'],
  ['0,3,6,10', 'm7b5'],
  ['0,3,6,9', 'dim7'],
  ['0,2,4,7', 'add9'],
  ['0,2,3,7', 'madd9'],
  ['0,4,7,9', '6'],
  ['0,3,7,9', 'm6'],
];
const CHORD_TABLE = new Map(CHORD_SHAPES);

function detectChord(sortedPitches) {
  if (sortedPitches.length < 3) return '';
  const pcs = [];
  for (const p of sortedPitches) {
    const pc = ((p % 12) + 12) % 12;
    if (!pcs.includes(pc)) pcs.push(pc);
  }
  if (pcs.length < 3 || pcs.length > 4) return '';
  const bassPc = pcs[0];
  for (const root of pcs) {
    const key = pcs.map(pc => (pc - root + 12) % 12).sort((a, b) => a - b).join(',');
    const suffix = CHORD_TABLE.get(key);
    if (suffix !== undefined) {
      const name = NOTE_SHARPS[root] + suffix;
      return root === bassPc ? name : `${name}/${NOTE_SHARPS[bassPc]}`;
    }
  }
  return '';
}

function loadPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
    if (!raw || typeof raw !== 'object') return {};
    return raw;
  } catch {
    return {};
  }
}

function savePrefs(prefs) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs)); } catch {}
}

export function createVirtualKeyboard(rootEl, opts = {}) {
  const tr = opts.t || (k => k);
  let nameOf = opts.noteName || (p => `${NOTE_SHARPS[p % 12]}${Math.floor(p / 12) - 1}`);
  const saved = loadPrefs();

  const state = {
    open: typeof saved.open === 'boolean' ? saved.open : true,
    kbdEnabled: typeof saved.kbdEnabled === 'boolean' ? saved.kbdEnabled : true,
    layout: saved.layout === 'oneRow' ? 'oneRow' : 'twoRow',
    baseOctave: Number.isInteger(saved.baseOctave) ? Math.min(5, Math.max(1, saved.baseOctave)) : 3,
    velPreset: saved.velPreset && VEL_VALUES[saved.velPreset] ? saved.velPreset : 'medium',
    showLabels: typeof saved.showLabels === 'boolean' ? saved.showLabels : true,
    focusRange: typeof saved.focusRange === 'boolean' ? saved.focusRange : true,
    spacePedal: false,
    latchPedal: false,
    pedalVisual: false,
    demoPlaying: false,
    rec: { recording: false, elapsedSec: 0, noteCount: 0 },
  };

  const kbdHeld = new Map();   // KeyboardEvent.code -> { sourceId, pitch }
  const activePitches = new Set();

  rootEl.innerHTML = `
    <div class="vkb-bar">
      <div class="vkb-group">
        <button type="button" id="vkb-kbd-toggle" class="mini-pill">
          <span class="vkb-kbd-dot" aria-hidden="true"></span>
          <span id="vkb-kbd-text"></span>
        </button>
        <div class="segmented vkb-seg" role="group" data-vkb-group="layout" aria-label="Layout">
          <button type="button" data-vkb-layout="twoRow"></button>
          <button type="button" data-vkb-layout="oneRow"></button>
        </div>
        <div class="vkb-oct">
          <button type="button" id="vkb-oct-down" class="mini-pill icon" aria-label="-">−</button>
          <span id="vkb-oct-range" class="vkb-oct-range"></span>
          <button type="button" id="vkb-oct-up" class="mini-pill icon" aria-label="+">+</button>
        </div>
        <button type="button" id="vkb-focus-toggle" class="mini-pill"></button>
      </div>
      <div class="vkb-readout" id="vkb-readout" aria-live="polite"></div>
      <div class="vkb-group">
        <button type="button" id="vkb-sustain" class="mini-pill">
          <span id="vkb-sustain-text"></span>
          <kbd>Space</kbd>
        </button>
        <div class="segmented vkb-seg" role="group" data-vkb-group="velocity" aria-label="Velocity">
          <button type="button" data-vkb-vel="soft"></button>
          <button type="button" data-vkb-vel="medium"></button>
          <button type="button" data-vkb-vel="loud"></button>
        </div>
        <button type="button" id="vkb-labels-toggle" class="mini-pill"></button>
        <button type="button" id="vkb-rec" class="mini-pill">
          <span class="vkb-rec-dot" aria-hidden="true"></span>
          <span id="vkb-rec-text"></span>
        </button>
        <button type="button" id="vkb-demo" class="mini-pill"></button>
        <button type="button" id="vkb-collapse" class="mini-pill icon">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>
        </button>
      </div>
    </div>
  `;

  const el = id => rootEl.querySelector('#' + id);
  const kbdToggleBtn = el('vkb-kbd-toggle');
  const kbdTextEl = el('vkb-kbd-text');
  const octDownBtn = el('vkb-oct-down');
  const octUpBtn = el('vkb-oct-up');
  const octRangeEl = el('vkb-oct-range');
  const focusBtn = el('vkb-focus-toggle');
  const readoutEl = el('vkb-readout');
  const sustainBtn = el('vkb-sustain');
  const sustainTextEl = el('vkb-sustain-text');
  const labelsBtn = el('vkb-labels-toggle');
  const recBtn = el('vkb-rec');
  const recTextEl = el('vkb-rec-text');
  const demoBtn = el('vkb-demo');
  const collapseBtn = el('vkb-collapse');

  function persist() {
    savePrefs({
      open: state.open,
      kbdEnabled: state.kbdEnabled,
      layout: state.layout,
      baseOctave: state.baseOctave,
      velPreset: state.velPreset,
      showLabels: state.showLabels,
      focusRange: state.focusRange,
    });
  }

  function currentBindings() {
    return state.layout === 'oneRow' ? ONE_ROW_BINDINGS : TWO_ROW_BINDINGS;
  }

  function bindingMapByCode() {
    const map = new Map();
    for (const [code, offset, secondary] of currentBindings()) map.set(code, { offset, secondary });
    return map;
  }

  function startPitch() {
    return (state.baseOctave + 1) * 12;
  }

  function getPlayableRange() {
    const base = startPitch();
    if (state.layout === 'oneRow') {
      return { lo: Math.max(21, base + 12), hi: Math.min(108, base + 29) };
    }
    return { lo: Math.max(21, base), hi: Math.min(108, base + 31) };
  }

  function isPedalDown() {
    return state.spacePedal || state.latchPedal;
  }

  function syncPedalOut() {
    opts.onPedalChange?.(isPedalDown());
    renderPedalUi();
  }

  function renderPedalUi() {
    const down = isPedalDown() || state.pedalVisual;
    sustainBtn.classList.toggle('active', down);
    sustainBtn.setAttribute('aria-pressed', String(state.latchPedal));
  }

  function renderReadout() {
    if (!activePitches.size) {
      readoutEl.innerHTML = `<span class="vkb-idle"></span>`;
      readoutEl.firstChild.textContent = tr('vkb.idle');
      return;
    }
    const sorted = [...activePitches].sort((a, b) => a - b);
    const chord = detectChord(sorted);
    const names = sorted.slice(0, 8).map(nameOf).join(' · ') + (sorted.length > 8 ? ` (+${sorted.length - 8})` : '');
    readoutEl.innerHTML = `${chord ? '<span class="vkb-chord-badge"></span>' : ''}<span class="vkb-notes-list"></span>`;
    if (chord) readoutEl.firstChild.textContent = chord;
    readoutEl.lastChild.textContent = names;
  }

  function renderToolbar() {
    rootEl.classList.toggle('collapsed', !state.open);
    kbdToggleBtn.classList.toggle('active', state.kbdEnabled);
    kbdToggleBtn.setAttribute('aria-pressed', String(state.kbdEnabled));
    kbdTextEl.textContent = tr(state.kbdEnabled ? 'vkb.kbd.on' : 'vkb.kbd.off');

    for (const b of rootEl.querySelectorAll('[data-vkb-layout]')) {
      const active = b.dataset.vkbLayout === state.layout;
      b.classList.toggle('active', active);
      b.setAttribute('aria-pressed', String(active));
      b.textContent = tr(b.dataset.vkbLayout === 'oneRow' ? 'vkb.layout.one' : 'vkb.layout.two');
    }

    const { lo, hi } = getPlayableRange();
    octRangeEl.textContent = `${nameOf(lo)}–${nameOf(hi)}`;
    octDownBtn.disabled = state.baseOctave <= 1;
    octUpBtn.disabled = state.baseOctave >= 5;
    octDownBtn.title = tr('vkb.oct.down');
    octDownBtn.setAttribute('aria-label', tr('vkb.oct.down'));
    octUpBtn.title = tr('vkb.oct.up');
    octUpBtn.setAttribute('aria-label', tr('vkb.oct.up'));

    focusBtn.textContent = tr('vkb.focus');
    focusBtn.title = tr('vkb.focus.tip');
    focusBtn.classList.toggle('active', state.focusRange);
    focusBtn.setAttribute('aria-pressed', String(state.focusRange));

    sustainTextEl.textContent = tr('vkb.sustain');
    sustainBtn.title = tr('vkb.sustain.tip');
    renderPedalUi();

    for (const b of rootEl.querySelectorAll('[data-vkb-vel]')) {
      const v = b.dataset.vkbVel;
      const active = v === state.velPreset;
      b.classList.toggle('active', active);
      b.setAttribute('aria-pressed', String(active));
      b.textContent = tr(`vkb.vel.${v}`);
    }

    labelsBtn.textContent = tr('vkb.labels');
    labelsBtn.classList.toggle('active', state.showLabels);
    labelsBtn.setAttribute('aria-pressed', String(state.showLabels));

    renderRecUi();

    demoBtn.textContent = tr(state.demoPlaying ? 'vkb.demo.stop' : 'vkb.demo');
    demoBtn.classList.toggle('playing', state.demoPlaying);
    demoBtn.setAttribute('aria-pressed', String(state.demoPlaying));

    collapseBtn.title = tr('vkb.collapse');
    collapseBtn.setAttribute('aria-label', tr('vkb.collapse'));
    rootEl.setAttribute('aria-label', tr('vkb.aria'));
    rootEl.querySelector('[data-vkb-group="layout"]')?.setAttribute('aria-label', tr('vkb.layout.aria'));
    rootEl.querySelector('[data-vkb-group="velocity"]')?.setAttribute('aria-label', tr('vkb.vel.aria'));
    renderReadout();
  }

  function renderRecUi() {
    const r = state.rec;
    recBtn.classList.toggle('recording', Boolean(r.recording));
    recBtn.setAttribute('aria-pressed', String(Boolean(r.recording)));
    recBtn.title = tr(r.recording ? 'vkb.rec.stop' : 'vkb.rec.tip');
    if (r.recording) {
      const sec = Math.max(0, Math.floor(r.elapsedSec || 0));
      const mm = String(Math.floor(sec / 60)).padStart(2, '0');
      const ss = String(sec % 60).padStart(2, '0');
      recTextEl.textContent = `${mm}:${ss} · ${r.noteCount || 0}`;
    } else {
      recTextEl.textContent = tr('vkb.rec');
    }
  }

  function releaseKeyboardNotes() {
    for (const entry of kbdHeld.values()) opts.onNoteOff?.(entry.sourceId);
    kbdHeld.clear();
  }

  function releaseAll() {
    releaseKeyboardNotes();
    if (state.spacePedal) {
      state.spacePedal = false;
      syncPedalOut();
    }
  }

  function setOpen(open) {
    const next = !!open;
    if (state.open === next) return;
    state.open = next;
    persist();
    renderToolbar();
    opts.onLayoutResize?.();
    opts.onStateChange?.(getState());
  }

  function setFocusRange(on) {
    const next = !!on;
    if (state.focusRange === next) return;
    state.focusRange = next;
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  }

  function setKeyboardEnabled(enabled) {
    const next = !!enabled;
    if (state.kbdEnabled === next) return;
    state.kbdEnabled = next;
    if (!next) {
      releaseKeyboardNotes();
      if (state.spacePedal) { state.spacePedal = false; syncPedalOut(); }
    }
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  }

  function setLayout(layout) {
    const next = layout === 'oneRow' ? 'oneRow' : 'twoRow';
    if (state.layout === next) return;
    releaseKeyboardNotes();
    state.layout = next;
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  }

  function setBaseOctave(oct) {
    const next = Math.min(5, Math.max(1, Math.round(oct)));
    if (state.baseOctave === next) return;
    releaseKeyboardNotes();
    state.baseOctave = next;
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  }

  function shiftOctave(delta) {
    setBaseOctave(state.baseOctave + delta);
  }

  function setVelPreset(preset) {
    if (!VEL_VALUES[preset] || state.velPreset === preset) return;
    state.velPreset = preset;
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  }

  function stepVelocity(delta) {
    const order = ['soft', 'medium', 'loud'];
    const i = Math.min(order.length - 1, Math.max(0, order.indexOf(state.velPreset) + delta));
    setVelPreset(order[i]);
  }

  // Toolbar click wiring (blur buttons so keyboard play & Space never trigger focused UI buttons)
  const clickBlur = (node, fn) => { node.addEventListener('click', e => { node.blur(); fn(e); }); };
  clickBlur(kbdToggleBtn, () => setKeyboardEnabled(!state.kbdEnabled));
  for (const b of rootEl.querySelectorAll('[data-vkb-layout]')) {
    clickBlur(b, () => setLayout(b.dataset.vkbLayout));
  }
  clickBlur(octDownBtn, () => shiftOctave(-1));
  clickBlur(octUpBtn, () => shiftOctave(1));
  clickBlur(focusBtn, () => {
    const next = opts.onFocusToggle ? opts.onFocusToggle(!state.focusRange) : !state.focusRange;
    if (typeof next === 'boolean') setFocusRange(next);
  });
  clickBlur(sustainBtn, () => { state.latchPedal = !state.latchPedal; syncPedalOut(); });
  for (const b of rootEl.querySelectorAll('[data-vkb-vel]')) {
    clickBlur(b, () => setVelPreset(b.dataset.vkbVel));
  }
  clickBlur(labelsBtn, () => {
    state.showLabels = !state.showLabels;
    persist();
    renderToolbar();
    opts.onStateChange?.(getState());
  });
  clickBlur(recBtn, () => opts.onRecordToggle?.());
  clickBlur(demoBtn, () => opts.onPlayDemoToggle?.());
  clickBlur(collapseBtn, () => setOpen(false));

  // Computer keyboard listener (by physical key code, immune to Thai/EN keyboard layout)
  window.addEventListener('keydown', e => {
    if (!state.kbdEnabled || !(opts.canCaptureKeyboard?.())) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (/INPUT|SELECT|TEXTAREA/.test(e.target?.tagName || '') || e.target?.isContentEditable) return;

    if (e.code === 'Space') {
      e.preventDefault();
      if (!e.repeat && !state.spacePedal) {
        state.spacePedal = true;
        syncPedalOut();
      }
      return;
    }
    if (e.code === 'ArrowLeft' || (state.layout === 'oneRow' && e.code === 'KeyZ')) {
      e.preventDefault();
      if (!e.repeat) shiftOctave(-1);
      return;
    }
    if (e.code === 'ArrowRight' || (state.layout === 'oneRow' && e.code === 'KeyX')) {
      e.preventDefault();
      if (!e.repeat) shiftOctave(1);
      return;
    }
    if (e.code === 'ArrowDown') {
      e.preventDefault();
      if (!e.repeat) stepVelocity(-1);
      return;
    }
    if (e.code === 'ArrowUp') {
      e.preventDefault();
      if (!e.repeat) stepVelocity(1);
      return;
    }

    const bind = bindingMapByCode().get(e.code);
    if (!bind) return;
    e.preventDefault();
    if (e.repeat || kbdHeld.has(e.code)) return;
    const pitch = startPitch() + bind.offset;
    if (pitch < 21 || pitch > 108) return;
    const sourceId = `vkb:kbd:${e.code}`;
    kbdHeld.set(e.code, { sourceId, pitch });
    opts.onNoteOn?.(sourceId, pitch, VEL_VALUES[state.velPreset]);
  });

  window.addEventListener('keyup', e => {
    if (e.code === 'Space' && state.spacePedal) {
      state.spacePedal = false;
      syncPedalOut();
    }
    const held = kbdHeld.get(e.code);
    if (held) {
      kbdHeld.delete(e.code);
      opts.onNoteOff?.(held.sourceId);
    }
  });

  window.addEventListener('blur', releaseAll);
  document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAll(); });

  function getState() {
    return {
      ...state,
      pedalDown: isPedalDown(),
      velocity: VEL_VALUES[state.velPreset],
      range: getPlayableRange(),
      activePitches: [...activePitches].sort((a, b) => a - b),
    };
  }

  function getKeycapMap() {
    const out = new Map();
    const lo = startPitch();
    for (const [code, offset, secondary] of currentBindings()) {
      if (secondary) continue;
      const pitch = lo + offset;
      if (pitch < 21 || pitch > 108 || out.has(pitch)) continue;
      const hand = state.layout === 'twoRow' && offset < 12 ? 'L' : 'R';
      out.set(pitch, { label: codeLabel(code), hand });
    }
    return out;
  }

  function setNoteNameFn(fn) {
    if (typeof fn !== 'function') return;
    nameOf = fn;
    const { lo, hi } = getPlayableRange();
    octRangeEl.textContent = `${nameOf(lo)}–${nameOf(hi)}`;
    renderReadout();
  }

  renderToolbar();

  return {
    setOpen,
    isOpen: () => state.open,
    setFocusRange,
    setKeyboardEnabled,
    isKeyboardEnabled: () => state.kbdEnabled,
    setLayout,
    setBaseOctave,
    shiftOctave,
    getPlayableRange,
    getKeycapMap,
    setNoteNameFn,
    setPitchActive(pitch, on) {
      if (on) activePitches.add(pitch);
      else activePitches.delete(pitch);
      renderReadout();
    },
    setPedalVisual(down) {
      state.pedalVisual = Boolean(down);
      renderPedalUi();
    },
    setDemoPlaying(playing) {
      state.demoPlaying = Boolean(playing);
      renderToolbar();
    },
    setRecordingState(next) {
      state.rec = { recording: false, elapsedSec: 0, noteCount: 0, ...(next || {}) };
      renderRecUi();
    },
    setHandColors(left, right) {
      if (left) rootEl.style.setProperty('--vkb-left', left);
      if (right) rootEl.style.setProperty('--vkb-right', right);
    },
    getVelocity: () => VEL_VALUES[state.velPreset],
    getVisibleRange: getPlayableRange,
    releaseAll,
    refreshI18n() {
      renderToolbar();
    },
    getState,
  };
}
