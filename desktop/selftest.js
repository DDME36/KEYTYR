// KEYTYR desktop self-test (KEYTYR_SELFTEST=<report.json>): the window stays hidden and muted; the player is checked
// from inside the page, a screenshot is saved next to the report, and the app quits. Nothing is written to Downloads.
const fs = require('fs');
const path = require('path');
const { app } = require('electron');

const CHECKS = `(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for (let i = 0; i < 300 && !window.pianoStudio; i++) await sleep(100);   // the app module can finish after "load"
  const p = window.pianoStudio, out = { loaded: [] };
  const s = await p.ready();
  out.edition = document.documentElement.dataset.edition;
  out.firstSong = s.fixture;
  out.builderHidden = ['btn-build', 'btn-edit', 'btn-open-midi', 'live-take-open', 'btn-queue']
    .every(id => getComputedStyle(document.getElementById(id)).display === 'none');
  out.welcomeText = document.querySelector('#welcome-file [data-i18n]:not(strong)')?.textContent || '';
  document.getElementById('welcome').hidden = true;
  const songs = (await (await fetch('/api/fixtures')).json()).fixtures;
  for (const f of songs) { await p.loadFixture(f.name); out.loaded.push([f.title, Math.round(p.state().duration)]); }
  if (songs.length) {
    await p.loadFixture(songs.at(-1).name);
    p.seek(-99); const t0 = p.state().time; p.play(); await sleep(3000); out.playedFrom = +t0.toFixed(2); out.playedTo = +p.state().time.toFixed(2); p.pause();
  }
  out.hands = p.state().layers.hands;
  out.h264 = !!(await VideoEncoder.isConfigSupported({ codec: 'avc1.640028', width: 1920, height: 1080, bitrate: 12e6, framerate: 60 })).supported;
  out.aac = !!(await AudioEncoder.isConfigSupported({ codec: 'mp4a.40.2', sampleRate: 48000, numberOfChannels: 2, bitrate: 192000 })).supported;
  // a 1 s video rendered in memory with the app's own encoder (no file is saved)
  const { renderOfflineVideo } = await import('./keytyr-offline-video.mjs');
  const c = Object.assign(document.createElement('canvas'), { width: 640, height: 360 }), g = c.getContext('2d');
  const blob = await renderOfflineVideo({ canvas: c, w: 640, h: 360, fps: 30, frames: 30, drawFrame: i => { g.fillStyle = 'hsl(' + i * 12 + ',70%,50%)'; g.fillRect(0, 0, 640, 360); } });
  out.videoBytes = blob?.size || 0;
  out.pngBytes = p.exportPngDataUrl().length;
  // saving an export (the self-test profile points the export folder at a temp folder, never Downloads)
  const saved = await (await fetch('/api/save-export?filename=' + encodeURIComponent('..\\\\check.mp4'), { method: 'POST', body: new Blob([new Uint8Array(1000)]) })).json();
  out.saveExport = saved.ok === true && saved.sizeBytes === 1000 && saved.filename === 'check.mp4';
  document.getElementById('btn-about').click(); out.about = document.getElementById('about-dialog').open; document.getElementById('about-dialog').close();
  p.setLang('en'); await sleep(300);
  const thai = []; const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const n = w.currentNode, el = n.parentElement, t = n.textContent.trim();
    if (/[\\u0E00-\\u0E7F]/.test(t) && el.getClientRects().length && !el.closest('[hidden]')) thai.push(t.slice(0, 40)); }
  out.thaiInEnglish = [...new Set(thai)];
  p.setLang('th');
  const r = await fetch('/api/analyze-midi', { method: 'POST', body: new Uint8Array([1]) });
  out.builderAnswer = r.status;
  return out;
})()`;

module.exports = (win, reportFile, missing) => {
  const started = Date.now(), problems = [];
  const exportDir = path.join(app.getPath('userData'), 'export-check');
  fs.mkdirSync(exportDir, { recursive: true });
  fs.writeFileSync(path.join(app.getPath('userData'), 'export.json'), JSON.stringify({ dir: exportDir }));
  const finish = (report, code) => {
    const files = fs.existsSync(exportDir) ? fs.readdirSync(exportDir) : [];
    fs.rmSync(exportDir, { recursive: true, force: true });
    fs.writeFileSync(reportFile, JSON.stringify({ ...report, exportFiles: files, problems, missing, seconds: Math.round((Date.now() - started) / 100) / 10 }, null, 2));
    app.exit(code);
  };
  setTimeout(() => finish({ ok: false, error: 'timeout after 240 s' }, 2), 240000);
  win.webContents.on('console-message', (e, level, message) => {
    const lv = e.level ?? level, msg = e.message ?? message;
    if (lv === 'warning' || lv === 'error' || lv === 2 || lv === 3) problems.push(`${lv}: ${String(msg).slice(0, 300)}`);
  });
  win.webContents.on('render-process-gone', (_e, d) => finish({ ok: false, error: 'renderer gone: ' + d.reason }, 3));
  win.webContents.once('did-finish-load', async () => {
    try {
      const checks = await win.webContents.executeJavaScript(CHECKS, true);
      const shot = await win.webContents.capturePage();
      fs.writeFileSync(reportFile.replace(/\.json$/, '') + '.png', shot.toPNG());
      finish({ ok: true, checks }, 0);
    } catch (err) {
      finish({ ok: false, error: String(err && err.stack || err) }, 1);
    }
  });
};
