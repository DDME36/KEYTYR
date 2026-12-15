// KEYTYR desktop, player edition (made by Zentyr): the studio app in its own window, served from this package.
// It stands in for the Python server (handoff-bundle/serve-viewer.py) for what a player needs - the song list, renaming
// and hiding songs, saving exports - and answers "needs KEYTYR Studio" for building hands (Python + NVIDIA GPU).
// Self-test: KEYTYR_SELFTEST=<report.json> runs hidden and muted, checks the app and quits (desktop/selftest.js).
const { app, BrowserWindow, Menu, shell, dialog } = require('electron');
const http = require('http');
const fs = require('fs');
const path = require('path');

const WWW = path.join(__dirname, 'www');
const SONGS = path.join(WWW, 'handoff-bundle/hand-solver/runs-generator/out-hthesia');
const PAGE = '/handoff-bundle/hand-solver/studio-app.html';
const PORT = 47821;            // fixed, so the page's saved settings (localStorage, per origin) survive restarts
const SELFTEST = process.env.KEYTYR_SELFTEST || '';
const NEEDS_STUDIO = 'ไฟล์ MIDI ใหม่ต้องสร้างท่ามือก่อน ซึ่งทำได้ใน KEYTYR Studio บนเครื่องที่มี Python และการ์ดจอ NVIDIA ' +
  'เวอร์ชันนี้เล่นเพลงในคลัง เล่นสด และอัดวิดีโอได้';
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.png': 'image/png', '.webp': 'image/webp',
  '.glb': 'model/gltf-binary', '.flac': 'audio/flac', '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.txt': 'text/plain; charset=utf-8',
};
const missing = [];            // requests for files that are not in the package (the self-test reports them)
// only this package's own files run; the page's one inline script, its import map, is allowed by its hash
function csp(html) {
  const maps = [...html.matchAll(/<script type="importmap">([\s\S]*?)<\/script>/g)]
    .map(m => `'sha256-${require('crypto').createHash('sha256').update(m[1]).digest('base64')}'`);
  return `default-src 'self'; script-src 'self' ${maps.join(' ')}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; ` +
    "media-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' data: blob:; worker-src 'self' blob:; object-src 'none'; base-uri 'self'";
}
if (SELFTEST) app.setPath('userData', path.join(require('os').tmpdir(), 'keytyr-selftest'));   // never the user's own data

const userFile = name => path.join(app.getPath('userData'), name);
const readJson = (file, fallback) => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return fallback; } };
function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2));
  fs.renameSync(tmp, file);
}
// the bundled songs are read-only: renames and removals are kept per user
const library = () => ({ titles: {}, hidden: [], ...readJson(userFile('library.json'), {}) });
const exportDir = () => String(readJson(userFile('export.json'), {}).dir || '');

function exportTarget() {
  const downloads = app.getPath('downloads');
  const dir = exportDir();
  if (dir) {
    const gone = !fs.existsSync(dir);
    return { mode: 'folder', dir, resolvedDir: dir, defaultDownloads: downloads, missing: gone, canChoose: true, canOpen: true };
  }
  return { mode: 'browser', dir: '', resolvedDir: downloads, defaultDownloads: downloads, missing: false, canChoose: true, canOpen: true };
}

function fixtures() {
  const lib = library();
  const out = [];
  for (const file of fs.existsSync(SONGS) ? fs.readdirSync(SONGS) : []) {
    if (!file.endsWith('.motion.json')) continue;
    const name = file.slice(0, -'.motion.json'.length);
    if (lib.hidden.includes(name)) continue;
    const st = fs.statSync(path.join(SONGS, file));
    const meta = readJson(path.join(SONGS, name + '.meta.json'), {});
    const created = typeof meta.createdAt === 'number' ? meta.createdAt : st.mtimeMs / 1000;
    out.push({
      name, title: String(lib.titles[name] || meta.title || ''), mtime: Math.round(st.mtimeMs / 100) / 10,
      createdAt: Math.round(created * 10) / 10, sizeMB: Math.round(st.size / 10485.76) / 100, isTrial: !!meta.isTrial,
      rangeLabel: String(meta.rangeLabel || ''), noteCount: meta.noteCount ?? null, durationSec: meta.durationSec ?? null,
    });
  }
  out.sort((a, b) => b.createdAt - a.createdAt || b.mtime - a.mtime || a.name.localeCompare(b.name));
  return out;
}

// a file name that is safe on Windows, never a path; an existing name gets " (2)", " (3)" ...
function freePath(dir, raw) {
  let name = path.basename(String(raw || 'keytyr')).replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').replace(/[. ]+$/, '').slice(0, 150) || 'keytyr';
  const ext = path.extname(name), stem = name.slice(0, name.length - ext.length);
  for (let i = 2; fs.existsSync(path.join(dir, name)); i++) name = `${stem} (${i})${ext}`;
  return path.join(dir, name);
}
{ // self-check: no path escapes, no overwrite
  console.assert(path.dirname(freePath('C:\\x', '..\\..\\evil.mp4')) === 'C:\\x', 'freePath keeps files in the folder');
}

const readBody = (req, limit) => new Promise((resolve, reject) => {
  const chunks = []; let size = 0;
  req.on('data', c => { size += c.length; if (size > limit) { reject(Error('Request too large')); req.destroy(); } else chunks.push(c); });
  req.on('end', () => resolve(Buffer.concat(chunks)));
  req.on('error', reject);
});
const readRequestJson = async (req) => { const b = await readBody(req, 64 * 1024); return b.length ? JSON.parse(b.toString('utf8')) : {}; };
function sendJson(res, status, value) {
  const body = Buffer.from(JSON.stringify(value));
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Content-Length': body.length, 'Cache-Control': 'no-store' });
  res.end(body);
}

let win = null;
async function api(req, res, url) {
  const p = url.pathname;
  if (p === '/api/fixtures') return sendJson(res, 200, { fixtures: fixtures(), edition: 'player' });
  if (p === '/api/export-target') return sendJson(res, 200, exportTarget());
  if (p === '/api/rebake-queue') return sendJson(res, 200, { activeId: null, hasActive: false, totalEtaSec: 0, jobs: [],
    counts: { running: 0, queued: 0, done: 0, error: 0, cancelled: 0 } });
  const PLAYER_POSTS = ['/api/save-export', '/api/choose-export-dir', '/api/open-export-dir', '/api/rename-fixture', '/api/delete-fixture'];
  if (req.method !== 'POST' || !PLAYER_POSTS.includes(p)) { req.resume(); return sendJson(res, 501, { error: NEEDS_STUDIO }); }
  if (p === '/api/save-export') {
    const dir = exportDir();
    if (!dir || !fs.existsSync(dir)) return sendJson(res, 400, { error: 'ยังไม่ได้เลือกโฟลเดอร์ปลายทาง หรือโฟลเดอร์ไม่มีอยู่แล้ว' });
    const target = freePath(dir, url.searchParams.get('filename'));
    const tmp = target + '.part';
    await new Promise((resolve, reject) => {
      const out = fs.createWriteStream(tmp);
      req.pipe(out); out.on('finish', resolve); out.on('error', reject); req.on('error', reject);
    }).catch(err => { fs.rmSync(tmp, { force: true }); throw err; });
    fs.renameSync(tmp, target);
    return sendJson(res, 200, { ok: true, filename: path.basename(target), path: target, dir, sizeBytes: fs.statSync(target).size });
  }
  const body = await readRequestJson(req);
  if (p === '/api/choose-export-dir') {
    if (body.reset || body.dir === '') { writeJson(userFile('export.json'), { dir: '' }); return sendJson(res, 200, { ...exportTarget(), cancelled: false }); }
    const pick = await dialog.showOpenDialog(win, { title: String(body.title || 'KEYTYR'), properties: ['openDirectory', 'createDirectory'],
      defaultPath: exportDir() || app.getPath('downloads') });
    if (pick.canceled || !pick.filePaths[0]) return sendJson(res, 200, { ...exportTarget(), cancelled: true });
    writeJson(userFile('export.json'), { dir: pick.filePaths[0] });
    return sendJson(res, 200, { ...exportTarget(), cancelled: false });
  }
  if (p === '/api/open-export-dir') {
    const dir = exportDir() && fs.existsSync(exportDir()) ? exportDir() : app.getPath('downloads');
    const file = body.filename ? path.join(dir, path.basename(String(body.filename))) : '';
    if (file && fs.existsSync(file)) shell.showItemInFolder(file); else await shell.openPath(dir);
    return sendJson(res, 200, { ok: true, dir });
  }
  if (p === '/api/rename-fixture' || p === '/api/delete-fixture') {
    const name = String(body.name || '');
    if (!fixtures().some(f => f.name === name)) return sendJson(res, 404, { error: `Fixture not found: ${name}` });
    const lib = library();
    if (p === '/api/delete-fixture') lib.hidden = [...new Set([...lib.hidden, name])];
    else {
      const title = String(body.title || '').trim().slice(0, 80);
      if (!title) return sendJson(res, 400, { error: 'กรุณาใส่ชื่อเพลง' });
      lib.titles[name] = title;
    }
    writeJson(userFile('library.json'), lib);
    return sendJson(res, 200, { ok: true, name, title: lib.titles[name] });
  }
  return sendJson(res, 501, { error: NEEDS_STUDIO });       // analyze-midi, analyze-motion, rebake...: KEYTYR Studio only
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  try {
    if (url.pathname.startsWith('/api/') || url.pathname === '/transcribe') return await api(req, res, url);
    const file = path.resolve(WWW, '.' + decodeURIComponent(url.pathname === '/' ? PAGE : url.pathname));
    if (!file.startsWith(WWW + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      missing.push(url.pathname);
      res.writeHead(404); return res.end();
    }
    if (file.endsWith('.html')) {
      const html = fs.readFileSync(file, 'utf8');
      res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Content-Security-Policy': csp(html), 'Cache-Control': 'no-cache' });
      return res.end(html);
    }
    const size = fs.statSync(file).size;
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file).toLowerCase()] || 'application/octet-stream', 'Content-Length': size, 'Cache-Control': 'no-cache' });
    fs.createReadStream(file).pipe(res);
  } catch (err) {
    if (!res.headersSent) sendJson(res, 400, { error: String(err.message || err) });
    else res.destroy();
  }
});

function listen() {
  return new Promise((resolve, reject) => {
    server.once('error', err => (err.code === 'EADDRINUSE' ? server.listen(0, '127.0.0.1', () => resolve(server.address().port)) : reject(err)));
    server.listen(PORT, '127.0.0.1', () => resolve(PORT));
  });
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    const port = await listen();
    const origin = `http://127.0.0.1:${port}`;
    win = new BrowserWindow({
      width: 1600, height: 900, minWidth: 960, minHeight: 600, show: false, title: 'KEYTYR', backgroundColor: '#0b0c10',
      icon: path.join(__dirname, 'keytyr.ico'),
      webPreferences: { contextIsolation: true, sandbox: true, backgroundThrottling: !SELFTEST },
    });
    // exports in "Downloads" mode: straight into Downloads, no save dialog
    win.webContents.session.on('will-download', (_e, item) => item.setSavePath(freePath(app.getPath('downloads'), item.getFilename())));
    // links (credits) open in the normal browser; the window never leaves the app (a dropped file would open it)
    win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/.test(url)) shell.openExternal(url); return { action: 'deny' }; });
    win.webContents.on('will-navigate', (e, url) => {
      try { if (new URL(url).origin !== origin) e.preventDefault(); }
      catch { e.preventDefault(); }
    });
    if (SELFTEST) {
      win.webContents.setAudioMuted(true);
      require('./selftest.js')(win, SELFTEST, missing);
    } else {
      win.once('ready-to-show', () => { win.maximize(); win.show(); });
    }
    win.loadURL(origin + PAGE);
  });
  app.on('window-all-closed', () => app.quit());
}
