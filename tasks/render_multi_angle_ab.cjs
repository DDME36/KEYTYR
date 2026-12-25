// Render synchronized 3-angle x 2-take comparison MP4:
//   Top row    = Take A (v2):         Top | Side | Low-Front
//   Bottom row = Take B (candidate):  Top | Side | Low-Front
// Output: 1920x720 (640x360 per panel) so fingertips, slots, joints, and wrist Z/Y are all visible at once.
const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'external', 'runs', 'slot-diag', 'videos');
const BASE_URL = 'http://127.0.0.1:8000';
const FPS = 60;
const W = 640;
const H = 360;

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

async function renderGrid(win, spec) {
  const slow = spec.slow || 2;
  const cx = spec.focusX !== undefined ? spec.focusX : -0.125;
  const urls = [
    `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${spec.slugA}.motion.json`,
    `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${spec.slugB}.motion.json`,
  ];
  const info = await win.webContents.executeJavaScript(`window.p0LoadClip(${JSON.stringify(urls)}, ${JSON.stringify([spec.tStart, spec.tEnd])})`);
  const cams = [
    { key: 'top', label: 'TOP', st: { target: [cx, 0.008, -0.048], yaw: 0.0, pitch: 1.44, fov: 30, distance: 0.34, overhead: true } },
    { key: 'side', label: 'SIDE (fingers)', st: { target: [cx, 0.014, -0.050], yaw: spec.sideYaw !== undefined ? spec.sideYaw : 1.05, pitch: 0.30, fov: 30, distance: 0.31, overhead: false } },
    { key: 'front', label: 'LOW FRONT', st: { target: [cx, 0.016, -0.042], yaw: spec.frontYaw !== undefined ? spec.frontYaw : -0.35, pitch: 0.20, fov: 30, distance: 0.33, overhead: false } },
  ];

  const panels = [];
  for (const [idx, labelBase] of [[0, spec.labelA || 'v2'], [1, spec.labelB || 'new']]) {
    for (const c of cams) {
      await win.webContents.executeJavaScript(`window.p0LoadTake(${idx}, 'pov')`);
      await win.webContents.executeJavaScript(`window.p0SetCam(${JSON.stringify(c.st)})`);
      const tmp = path.join(OUT_DIR, `_tmp_ma_${spec.name}_${idx}_${c.key}.mp4`);
      panels.push(tmp);
      const { p, done } = startPipeFfmpeg(tmp);
      const total = info.frames * slow;
      for (let i = 0; i < total; i++) {
        const t = info.t0 + (i / slow) * info.step;
        const txt = `${labelBase} | ${c.label} | t=${t.toFixed(2)}s`;
        const b64 = await win.webContents.executeJavaScript(`window.p0RenderClean(${t}, ${JSON.stringify(txt)})`);
        await writeBuf(p.stdin, Buffer.from(b64, 'base64'));
      }
      p.stdin.end();
      await done;
    }
  }

  const outMp4 = path.join(OUT_DIR, `${spec.name}.mp4`);
  const inputs = panels.flatMap(f => ['-i', f]);
  const filter = [
    '[0:v]pad=iw+2:ih+2:0:0:color=0x222222[p0]',
    '[1:v]pad=iw+2:ih+2:0:0:color=0x222222[p1]',
    '[2:v]pad=iw:ih+2:0:0:color=0x222222[p2]',
    '[3:v]pad=iw+2:ih:0:0:color=0x222222[p3]',
    '[4:v]pad=iw+2:ih:0:0:color=0x222222[p4]',
    '[5:v]copy[p5]',
    '[p0][p1][p2]hstack=inputs=3[r0]',
    '[p3][p4][p5]hstack=inputs=3[r1]',
    '[r0][r1]vstack=inputs=2[v]',
  ].join(';');
  await runFfmpeg([...inputs, '-filter_complex', filter, '-map', '[v]', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', outMp4]);
  for (const f of panels) if (fs.existsSync(f)) fs.unlinkSync(f);
  console.log(`RENDERED ${path.basename(outMp4)}: ${(fs.statSync(outMp4).size / 1e6).toFixed(2)} MB (3-angle x 2-take, t=[${spec.tStart}, ${spec.tEnd}], slow=${slow}x)`);
}

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const specs = JSON.parse(fs.readFileSync(process.env.MULTI_SPECS_JSON, 'utf8'));
  const win = new BrowserWindow({
    width: W, height: H, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  win.webContents.session.webRequest.onCompleted(d => {
    if (d.statusCode >= 400) console.error('[http]', d.statusCode, d.url);
  });
  try {
    await win.loadURL(`${BASE_URL}/external/runs/phase0-scoreboard/render_stage_n7.html`);
    await win.webContents.executeJavaScript('window.p0Init()');
    for (const sp of specs) await renderGrid(win, sp);
    console.log('DONE multi-angle rendering.');
  } catch (err) {
    console.error('RENDER_FAILED:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
