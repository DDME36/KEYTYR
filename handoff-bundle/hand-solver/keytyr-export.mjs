// KEYTYR export: a still picture, a free recording, the whole song recorded hands-free, and the whole song recorded once per
// layer (hands on green screen for chroma key, notes on pure black for Screen/Add blending without green glow halos).
export const GREEN = '#00b140';
export const BLACK = '#000000';
export const LAYER_PASSES = [
  { id: 'piano', layers: { hands: false, keys: true, pianoCase: false, fallingNotes: false }, backdrop: null },
  { id: 'hands', layers: { hands: true, keys: false, pianoCase: false, fallingNotes: false }, backdrop: GREEN },
  { id: 'notes', layers: { hands: false, keys: false, pianoCase: false, fallingNotes: true }, backdrop: BLACK },
];

export function download(url, filename) {
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove();
}
export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  download(url, filename);
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
export function dataUrlToBlob(dataUrl) {
  const comma = dataUrl.indexOf(',');
  const head = comma >= 0 ? dataUrl.slice(0, comma) : '';
  const body = comma >= 0 ? dataUrl.slice(comma + 1) : '';
  const mime = /data:([^;]+)/.exec(head)?.[1] || 'image/png';
  const bin = atob(body);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

// app: { engine, fileBase(), audioStream(withAudio) -> Promise<MediaStream|null>, playFromStart(), stop(), finished(),
//        getBackdrop(), setBackdrop(spec), status(text), video() -> {w, h, fps} or null (null: the stage's own size, 60 fps),
//        saveFile?(blob, filename) -> Promise<saved>, onSaved?(saved), onSavedBatch?(results) }
export function createExporter(app) {
  let recording = false, cancelled = false, kind = '';   // kind: free | song | layers

  async function deliver(blob, filename, { notify = true } = {}) {
    const saved = app.saveFile
      ? await app.saveFile(blob, filename)
      : (saveBlob(blob, filename), { filename, dir: '', path: '', sizeBytes: blob.size, mode: 'browser', fallback: false });
    if (notify) app.onSaved?.(saved);
    return saved;
  }
  async function begin(withAudio, what) {
    kind = what;
    const audio = withAudio ? await app.audioStream() : null;
    const v = app.video?.() || null;
    if (v?.w) { app.engine.setExportSize(v); app.syncCamera?.(); } // drawn at 1920x1080 / 3840x2160 while recording
    try { app.engine.startRecording(v?.fps || 60, audio); }
    catch (e) { app.engine.setExportSize(null); throw e; }
    recording = true;
  }
  async function end(name, { notify = true } = {}) {
    if (!recording) return null;
    recording = false;
    let blob;
    try { blob = await app.engine.stopRecording(); }
    finally { app.engine.setExportSize(null); app.restoreSize?.(); }
    const ext = /mp4/.test(blob.type) ? 'mp4' : 'webm';
    return deliver(blob, `${app.fileBase()}${name ? '-' + name : ''}.${ext}`, { notify });
  }
  // frame-by-frame render (no waiting through the song); undefined when the app or browser cannot, so the caller records live
  async function offline(withAudio, name, label = '', notify = true) {
    if (!app.renderOffline) return undefined;
    recording = true; kind = 'offline';
    let blob;
    try { blob = await app.renderOffline(withAudio, () => cancelled, label); }
    finally { recording = false; }
    if (blob === undefined) return undefined;
    if (!blob) { cancelled = true; return null; }
    return deliver(blob, `${app.fileBase()}${name ? '-' + name : ''}.mp4`, { notify });
  }
  // play the song from its start and resolve when it ends (or the user stops it)
  function playThrough() {
    return new Promise(resolve => {
      app.playFromStart();
      const check = setInterval(() => { if (cancelled || app.finished()) { clearInterval(check); resolve(); } }, 100);
    });
  }

  return {
    get recording() { return recording; },
    async png() {
      const v = app.video?.() || null;
      if (v?.w) { app.engine.setExportSize(v); app.syncCamera?.(); }
      let dataUrl;
      try { dataUrl = app.engine.exportPngDataUrl(); }
      finally { if (v?.w) { app.engine.setExportSize(null); app.restoreSize?.(); } }
      return deliver(dataUrlToBlob(dataUrl), `${app.fileBase()}.png`, { notify: true });
    },
    // free recording: start now, stop when asked
    async toggle(withAudio) {
      if (recording) { cancelled = true; return kind === 'free' ? end() : undefined; }   // a song recording stops at its next check
      cancelled = false;
      await begin(withAudio, 'free');
    },
    async song(withAudio) {
      cancelled = false;
      const done = await offline(withAudio, '');
      if (done !== undefined) return done;
      await begin(withAudio, 'song');
      await playThrough();
      app.stop();
      return end();
    },
    async layers(withAudio, label) {
      cancelled = false;
      const results = [];
      const before = { layers: app.engine.getLayers(), backdrop: app.getBackdrop() };
      try {
        for (const [i, pass] of LAYER_PASSES.entries()) {
          if (cancelled) break;
          app.status(label(pass.id, i + 1, LAYER_PASSES.length));
          app.engine.setLayers({ ...pass.layers, alphaBg: false, cinemaLook: false });   // no grade or grain on a key colour
          app.setBackdrop(pass.backdrop ? { color: pass.backdrop } : before.backdrop);
          const done = await offline(withAudio && pass.id === 'piano', pass.id, label(pass.id, i + 1, LAYER_PASSES.length), false);
          if (done !== undefined) { if (done) results.push(done); continue; }
          await begin(withAudio && pass.id === 'piano', 'layers');      // the sound rides on the first file only
          await playThrough();
          app.stop();
          const saved = await end(pass.id, { notify: false });
          if (saved) results.push(saved);
        }
      } finally {
        app.engine.setLayers(before.layers);
        app.setBackdrop(before.backdrop);
        app.status('');
      }
      if (results.length) app.onSavedBatch?.(results);
      return results;
    },
    cancel() { cancelled = true; },
  };
}
