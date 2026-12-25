// Render label-free side-by-side (Take A | Take B) 60 fps MP4s for KEYTYR Phase 0 Blind A/B
// using Natural 7 hands, clean VFX, identical fixed camera, and 1x tempo.
// Usage: desktop\node_modules\electron\dist\electron.exe tasks\render_phase0_ab.cjs
const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'external', 'runs', 'phase0-scoreboard');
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

function scrubMotionToBlind(srcPath, dstPath, blindLabel) {
  const m = JSON.parse(fs.readFileSync(srcPath, 'utf8'));
  const meta = m.metadata || {};
  meta.handEngine = 'blind';
  meta.handProfile = { blind: true };
  meta.source = blindLabel;
  for (const k of ['v6StageAudit', 'travelShape', 'v5Plan', 'slotPlan', 'contactPolish', 'heldSway']) {
    delete meta[k];
  }
  m.metadata = meta;
  m.refine = [];
  fs.writeFileSync(dstPath, JSON.stringify(m));
  return m;
}

async function renderPair(win, clip, pair, camName, answerKey) {
  const urlA = `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${pair.blindSlugA}.motion.json`;
  const urlB = `${BASE_URL}/handoff-bundle/hand-solver/runs-generator/out-hthesia/${pair.blindSlugB}.motion.json`;
  const info = await win.webContents.executeJavaScript(`window.p0LoadClip(${JSON.stringify([urlA, urlB])}, null)`);
  const tmps = [];
  for (let k = 0; k < 2; k++) {
    const tag = k === 0 ? 'A' : 'B';
    await win.webContents.executeJavaScript(`window.p0LoadTake(${k}, ${JSON.stringify(camName)})`);
    const tmp = path.join(VIDEO_DIR, `_tmp_${clip.id}_${camName}_${tag}.mp4`);
    tmps.push(tmp);
    const { p, done } = startPipeFfmpeg(tmp);
    for (let i = 0; i < info.frames; i++) {
      const t = info.t0 + i * info.step;
      const b64 = await win.webContents.executeJavaScript(`window.p0RenderClean(${t}, ${JSON.stringify(`Take ${tag}`)})`);
      await writeBuf(p.stdin, Buffer.from(b64, 'base64'));
    }
    p.stdin.end();
    await done;
  }
  const outName = `${clip.id}-${camName}-blind-ab.mp4`;
  const outMp4 = path.join(VIDEO_DIR, outName);
  // Side-by-side hstack with subtle 2px divider; neutral Take A / Take B labels drawn on canvas (no fontconfig crash!)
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
  console.log(`RENDERED ${outName}: ${mb} MB (${info.frames} frames, cam=${camName}, ${W * 2}x${H})`);
  answerKey.videos.push({
    file: outName,
    clipId: clip.id,
    camera: camName,
    frames: info.frames,
    takeA: pair.actualA,
    takeB: pair.actualB,
    studioUrlA: `${BASE_URL}/handoff-bundle/hand-solver/studio-app.html?fixture=${pair.blindSlugA}&hand=natural7`,
    studioUrlB: `${BASE_URL}/handoff-bundle/hand-solver/studio-app.html?fixture=${pair.blindSlugB}&hand=natural7`,
  });
}

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  fs.mkdirSync(VIDEO_DIR, { recursive: true });
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, 'tasks', 'scoreboard_clips.json'), 'utf8'));
  const wanted = process.env.P0_CLIPS
    ? new Set(process.env.P0_CLIPS.split(',').map(s => s.trim()).filter(Boolean))
    : new Set(['real_river_excerpt', 'real_titanic_hard', 'syn_scale_thumb_under', 'syn_chords', 'syn_octaves']);
  const cams = (process.env.P0_CAMS || 'pov').split(',').map(s => s.trim()).filter(Boolean);

  const now = Date.now() / 1000;
  const answerKey = {
    createdAt: new Date().toISOString(),
    renderModel: 'natural7',
    note: 'KEEP SEPARATE until after blind 1x visual voting.',
    clips: {},
    videos: [],
  };

  // Prepare randomized blind Studio fixtures for every requested clip
  const pairs = [];
  for (const clip of manifest.clips) {
    if (!wanted.has(clip.id)) continue;
    const flip = crypto.randomInt(0, 2) === 1;
    const srcV2 = path.join(HT_DIR, `p0-v2-r1-${clip.id}.motion.json`);
    const srcV51 = path.join(HT_DIR, `p0-v51-${clip.id}.motion.json`);
    if (!fs.existsSync(srcV2) || !fs.existsSync(srcV51)) {
      throw new Error(`Missing motion files for ${clip.id}`);
    }
    const items = flip
      ? [['v51', srcV51], ['v2_run1', srcV2]]
      : [['v2_run1', srcV2], ['v51', srcV51]];
    const blindSlugA = `p0-blind-${clip.id}-a`;
    const blindSlugB = `p0-blind-${clip.id}-b`;
    const mA = scrubMotionToBlind(items[0][1], path.join(HT_DIR, `${blindSlugA}.motion.json`), `Phase 0 · ${clip.id} · Take A`);
    scrubMotionToBlind(items[1][1], path.join(HT_DIR, `${blindSlugB}.motion.json`), `Phase 0 · ${clip.id} · Take B`);
    const durS = Number(((mA.frameCount - 1) * mA.step).toFixed(2));
    for (const [slug, lbl, off] of [[blindSlugA, 'A', 0.1], [blindSlugB, 'B', 0.0]]) {
      fs.writeFileSync(path.join(HT_DIR, `${slug}.meta.json`), JSON.stringify({
        title: `P0 Blind · ${clip.id} — Take ${lbl}`,
        createdAt: Math.round((now + off) * 10) / 10,
        isTrial: true,
        rangeLabel: `Phase 0 Blind 1x · Natural 7`,
        noteCount: (mA.notes || []).length,
        durationSec: durS,
        engine: 'blind',
        sourceMidi: clip.path,
      }, null, 2));
    }
    answerKey.clips[clip.id] = { takeA: items[0][0], takeB: items[1][0], blindSlugA, blindSlugB };
    pairs.push({ clip, blindSlugA, blindSlugB, actualA: items[0][0], actualB: items[1][0] });
  }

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
    for (const p of pairs) {
      for (const cam of cams) {
        await renderPair(win, p.clip, p, cam, answerKey);
      }
    }
    fs.writeFileSync(path.join(OUT_DIR, 'blind_answer_key.json'), JSON.stringify(answerKey, null, 2));
    console.log('DONE Phase 0 Blind A/B rendering.');
  } catch (err) {
    console.error('RENDER_FAILED:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
