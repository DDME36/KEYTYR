// Render labeled side-by-side (Current v2 | v2 + soft wrist limit 5mm) 60 fps MP4s
// using Natural 7 hands, clean VFX, identical fixed camera, and 1x tempo.
// Usage: desktop\node_modules\electron\dist\electron.exe tasks\render_wsoft_ab.cjs
const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'external', 'runs', 'phase1-diag');
const VIDEO_DIR = path.join(OUT_DIR, 'videos');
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

async function renderPair(win, clipId, slugA, slugB, labelA, labelB, camName, coreRange = null) {
  const urlA = `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${slugA}.motion.json`;
  const urlB = `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${slugB}.motion.json`;
  const info = await win.webContents.executeJavaScript(`window.p0LoadClip(${JSON.stringify([urlA, urlB])}, ${JSON.stringify(coreRange)})`);
  const tmps = [];
  const items = [[0, 'A', labelA], [1, 'B', labelB]];
  for (const [idx, tag, label] of items) {
    await win.webContents.executeJavaScript(`window.p0LoadTake(${idx}, ${JSON.stringify(camName)})`);
    const tmp = path.join(VIDEO_DIR, `_tmp_${clipId}_${camName}_${tag}.mp4`);
    tmps.push(tmp);
    const { p, done } = startPipeFfmpeg(tmp);
    for (let i = 0; i < info.frames; i++) {
      const t = info.t0 + i * info.step;
      const vidSec = (i * info.step).toFixed(2);
      const b64 = await win.webContents.executeJavaScript(
        `window.p0RenderClean(${t}, ${JSON.stringify(`${label}  |  ${clipId}  ${vidSec}s`)})`
      );
      await writeBuf(p.stdin, Buffer.from(b64, 'base64'));
    }
    p.stdin.end();
    await done;
  }
  const outName = `${clipId}-${camName}-v2-vs-wsoft.mp4`;
  const outMp4 = path.join(VIDEO_DIR, outName);
  const filter = `[0:v]pad=iw+2:ih:0:0:color=0x222222[v0];[v0][1:v]hstack=inputs=2[v]`;
  await runFfmpeg([
    '-i', tmps[0], '-i', tmps[1],
    '-filter_complex', filter,
    '-map', '[v]', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
    outMp4,
  ]);
  for (const f of tmps) if (fs.existsSync(f)) fs.unlinkSync(f);
  const mb = (fs.statSync(outMp4).size / 1e6).toFixed(2);
  console.log(`RENDERED ${outName}: ${mb} MB (${info.frames} frames, t=[${info.t0.toFixed(2)}, ${info.t1.toFixed(2)}], cam=${camName}, ${W * 2}x${H})`);
}

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  fs.mkdirSync(VIDEO_DIR, { recursive: true });
  const specs = (process.env.WSOFT_CLIPS || 'syn_octaves,real_river_excerpt').split(',').map(s => s.trim()).filter(Boolean);
  const cam = process.env.WSOFT_CAM || 'pov';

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
    for (const cid of specs) {
      const slugA = `p0-v2-r1-${cid}`;
      const slugB = `p11-wsoft-${cid}`;
      if (!fs.existsSync(path.join(HT_DIR, `${slugA}.motion.json`)) || !fs.existsSync(path.join(HT_DIR, `${slugB}.motion.json`))) {
        throw new Error(`Missing motion files for ${cid}`);
      }
      await renderPair(
        win, cid, slugA, slugB,
        'Current v2 (hard 23mm clip)',
        'v2 + soft wrist limit (5mm)',
        cam,
      );
    }
    console.log('DONE wsoft A/B rendering.');
  } catch (err) {
    console.error('RENDER_FAILED:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
