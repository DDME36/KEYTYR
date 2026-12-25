// Reproducible label-free stacked 60 fps renderer for KEYTYR V4.1 Blind A/B review.
// Usage: npx electron tasks/v41_render_review.cjs
// Optional env: V41_CLIPS=conan,liszt,schubert,rach,beethoven,chopin  V41_MODES=classical,side,styles
const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const OUT_DIR = path.resolve('external/runs/v4.1-review');
const BASE_URL = 'http://127.0.0.1:8000/external/runs/v4.1-review';
const FPS = 60;

function runFfmpeg(args) {
  return new Promise((resolve, reject) => {
    const p = spawn('ffmpeg', ['-y', '-loglevel', 'error', ...args], { stdio: ['pipe', 'ignore', 'pipe'], windowsHide: true });
    let err = '';
    p.stderr.on('data', d => err += d.toString());
    p.on('close', code => code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}: ${err}`)));
  });
}

function startPipeFfmpeg(outMp4) {
  const p = spawn('ffmpeg', [
    '-y', '-loglevel', 'error',
    '-f', 'image2pipe', '-vcodec', 'png', '-framerate', String(FPS), '-i', '-',
    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
    outMp4,
  ], { stdio: ['pipe', 'ignore', 'pipe'], windowsHide: true });
  let err = '';
  p.stderr.on('data', d => err += d.toString());
  const done = new Promise((resolve, reject) => {
    p.on('close', code => code === 0 ? resolve() : reject(new Error(`ffmpeg pipe exit ${code}: ${err}`)));
  });
  return { p, done };
}

async function writeBuf(stream, buf) {
  if (!stream.write(buf)) await new Promise(r => stream.once('drain', r));
}

async function renderStack(win, clip, takes, camName, outName, coreRange, snapFrame = null) {
  const urls = takes.map(t => `${BASE_URL}/${clip}-${t}.motion.json`);
  const info = await win.webContents.executeJavaScript(`window.reviewLoadClip(${JSON.stringify(urls)}, ${JSON.stringify(coreRange)})`);
  const tmps = [];
  const snaps = [];
  for (let k = 0; k < takes.length; k++) {
    await win.webContents.executeJavaScript(`window.reviewLoadTake(${k}, ${JSON.stringify(camName)})`);
    const tmp = path.join(OUT_DIR, `_tmp_${clip}_${outName}_${takes[k]}.mp4`);
    tmps.push(tmp);
    const { p, done } = startPipeFfmpeg(tmp);
    for (let i = 0; i < info.frames; i++) {
      const t = info.t0 + i * info.step;
      const b64 = await win.webContents.executeJavaScript(`window.reviewRenderClean(${t})`);
      const buf = Buffer.from(b64, 'base64');
      if (snapFrame !== null && i === snapFrame) {
        const sp = path.join(OUT_DIR, `_snap_${clip}_${outName}_${takes[k]}.png`);
        fs.writeFileSync(sp, buf);
        snaps.push(sp);
      }
      await writeBuf(p.stdin, buf);
    }
    p.stdin.end();
    await done;
  }
  const outMp4 = path.join(OUT_DIR, `${clip}-${outName}.mp4`);
  const inputs = tmps.flatMap(t => ['-i', t]);
  const vstack = `${tmps.map((_, idx) => `[${idx}:v]`).join('')}vstack=inputs=${tmps.length}[v]`;
  await runFfmpeg([
    ...inputs,
    '-filter_complex', vstack,
    '-map', '[v]', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
    outMp4,
  ]);
  if (snaps.length === takes.length) {
    const sInputs = snaps.flatMap(s => ['-i', s]);
    const sStack = `${snaps.map((_, idx) => `[${idx}:v]`).join('')}vstack=inputs=${snaps.length}[v]`;
    await runFfmpeg([
      ...sInputs,
      '-filter_complex', sStack,
      '-map', '[v]', path.join(OUT_DIR, `inspect-${clip}-${outName}-peak.png`),
    ]);
  }
  for (const f of [...tmps, ...snaps]) {
    if (fs.existsSync(f)) fs.unlinkSync(f);
  }
  console.log(`RENDERED ${clip}-${outName}.mp4: ${(fs.statSync(outMp4).size / 1e6).toFixed(2)}MB (${info.frames} frames, cam=${camName})`);
}

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: 1280, height: 360, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  win.webContents.session.webRequest.onCompleted(d => {
    if (d.statusCode >= 400) console.error('[http]', d.statusCode, d.url);
  });
  try {
    const summaryPath = path.join(OUT_DIR, 'v41_eval_summary.json');
    const summary = JSON.parse(fs.readFileSync(summaryPath, 'utf8'));
    const filterClips = process.env.V41_CLIPS
      ? new Set(process.env.V41_CLIPS.split(',').map(s => s.trim()).filter(Boolean))
      : null;
    const modes = new Set((process.env.V41_MODES || 'classical,side,styles').split(',').map(s => s.trim()).filter(Boolean));

    await win.loadURL('http://127.0.0.1:8000/handoff-bundle/hand-solver/review-stage.html');
    await win.webContents.executeJavaScript('window.reviewInit()');

    for (const c of summary.clips) {
      if (filterClips && !filterClips.has(c.id)) continue;
      const coreRange = [c.coreStart, c.coreEnd];
      const clsTakes = ['v3.2', 'v4-classical', 'v4.1-classical'];
      const dMap = (summary.deltas && summary.deltas[c.id]) || {};
      const peakF = (dMap['v4-classical__v4.1-classical'] && dMap['v4-classical__v4.1-classical'].peakFrame)
        ?? Math.floor(((c.coreEnd - c.coreStart) * FPS) / 2);

      if (modes.has('classical')) {
        await renderStack(win, c.id, clsTakes, 'room', 'classical-room-60fps', coreRange, peakF);
      }
      if (modes.has('side')) {
        await renderStack(win, c.id, clsTakes, 'side', 'classical-side-60fps', coreRange, peakF);
      }
      if (modes.has('styles') && c.hasAllStyles) {
        const styTakes = ['v4-soft', 'v4.1-soft', 'v4-bold', 'v4.1-bold'];
        await renderStack(win, c.id, styTakes, 'room', 'styles-room-60fps', coreRange, null);
      }
    }
    app.exit(0);
  } catch (err) {
    console.error('RENDER FAIL:', err);
    app.exit(1);
  }
});
