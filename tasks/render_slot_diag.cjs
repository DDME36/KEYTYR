// Render close-up annotated slot diagnostic MP4s (single take or side-by-side before/after)
// using Natural 7 hands at 60 fps (playable at 1x, with slow-mo option via SLOT_SPEED).
// Usage: desktop\node_modules\electron\dist\electron.exe tasks\render_slot_diag.cjs
const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'external', 'runs', 'slot-diag', 'videos');
const HT_DIR = path.join(ROOT, 'handoff-bundle', 'hand-solver', 'runs-generator', 'out-hthesia');
const BASE_URL = 'http://127.0.0.1:8000';
const FPS = 60;
const W = 960;
const H = 540;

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

async function renderWindow(win, spec) {
  // spec: { name, slugA, slugB?, tStart, tEnd, cam?, labelA?, labelB?, focusX?, slow? }
  const slow = spec.slow || 1;
  const urlA = `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${spec.slugA}.motion.json`;
  const urls = spec.slugB
    ? [urlA, `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${spec.slugB}.motion.json`]
    : [urlA];
  const info = await win.webContents.executeJavaScript(`window.p0LoadClip(${JSON.stringify(urls)}, ${JSON.stringify([spec.tStart, spec.tEnd])})`);
  // Override camera to tight angled close-up centered on the target key/hand X
  const cx = spec.focusX !== undefined ? spec.focusX : 0.0;
  const camState = spec.cam === 'top'
    ? { target: [cx, 0.008, -0.045], yaw: 0.0, pitch: 1.44, fov: 28, distance: 0.34, overhead: true }
    : { target: [cx, 0.014, -0.032], yaw: spec.yaw || 0.28, pitch: 0.48, fov: 30, distance: 0.32, overhead: false };

  const takes = spec.slugB ? [[0, 'A', spec.labelA || 'Baseline v2'], [1, 'B', spec.labelB || 'Slot Coord']] : [[0, 'A', spec.labelA || spec.name]];
  const tmps = [];
  for (const [idx, tag, label] of takes) {
    await win.webContents.executeJavaScript(`window.p0LoadTake(${idx}, 'pov')`);
    await win.webContents.executeJavaScript(`window.p0SetCam(${JSON.stringify(camState)})`);
    const tmp = path.join(OUT_DIR, `_tmp_${spec.name}_${tag}.mp4`);
    tmps.push(tmp);
    const { p, done } = startPipeFfmpeg(tmp);
    const totalOutFrames = info.frames * slow;
    for (let i = 0; i < totalOutFrames; i++) {
      const u = i / slow;
      const t = info.t0 + u * info.step;
      const txt = `${label} | t=${t.toFixed(2)}s${slow > 1 ? ` (${(1 / slow).toFixed(2)}x)` : ''}`;
      const b64 = await win.webContents.executeJavaScript(`window.p0RenderClean(${t}, ${JSON.stringify(txt)})`);
      await writeBuf(p.stdin, Buffer.from(b64, 'base64'));
    }
    p.stdin.end();
    await done;
  }

  const outMp4 = path.join(OUT_DIR, `${spec.name}.mp4`);
  if (tmps.length === 2) {
    const filter = `[0:v]pad=iw+2:ih:0:0:color=0x222222[v0];[v0][1:v]hstack=inputs=2[v]`;
    await runFfmpeg(['-i', tmps[0], '-i', tmps[1], '-filter_complex', filter, '-map', '[v]', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', outMp4]);
    for (const f of tmps) if (fs.existsSync(f)) fs.unlinkSync(f);
  } else {
    fs.renameSync(tmps[0], outMp4);
  }
  console.log(`RENDERED ${path.basename(outMp4)}: ${(fs.statSync(outMp4).size / 1e6).toFixed(2)} MB (t=[${spec.tStart.toFixed(2)}, ${spec.tEnd.toFixed(2)}], slow=${slow}x, cam=${spec.cam || 'close'})`);
}

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const specsPath = process.env.SLOT_SPECS_JSON;
  const specs = JSON.parse(fs.readFileSync(specsPath, 'utf8'));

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
    for (const sp of specs) {
      await renderWindow(win, sp);
    }
    console.log('DONE slot diagnostic rendering.');
  } catch (err) {
    console.error('RENDER_FAILED:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
