// End-to-end test of 180-deg shutter motion blur WebCodecs MP4 export, plus AO+DoF+fallingNotes+bloom check
// and studio-app.html AO slider step=0.02 verification.
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'external', 'runs', 'light-check');
const BASE = 'http://127.0.0.1:8000';

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

function findFfprobe() {
  try {
    return execFileSync('where.exe', ['ffprobe'], { encoding: 'utf8', windowsHide: true }).trim().split(/\r?\n/)[0];
  } catch {
    return null;
  }
}

app.whenReady().then(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const win = new BrowserWindow({
    width: 1280, height: 720, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  const errs = [];
  win.webContents.on('console-message', (_e, level, msg) => {
    if (level >= 3 || (level === 2 && !msg.includes('Electron Security Warning'))) errs.push(`[${level}] ${msg}`);
  });
  try {
    // 1) Re-smoke studio-app.html AO slider (step=0.02 -> 0.72 / 72%)
    await win.loadURL(`${BASE}/handoff-bundle/hand-solver/studio-app.html`);
    await new Promise(r => setTimeout(r, 2500));
    const studioCheck = await win.webContents.executeJavaScript(`(() => {
      const ao = document.querySelector('[data-light="ao"]');
      const aoOut = document.querySelector('[data-light-out="ao"]');
      const sb = document.getElementById('exp-shutter-blur');
      return {
        aoStep: ao?.step,
        aoVal: ao?.value,
        aoOut: aoOut?.textContent?.trim(),
        sbExists: !!sb,
      };
    })()`);
    console.log('STUDIO_CHECK:', JSON.stringify(studioCheck));

    // 2) Test fallingNotes + bloom + AO + DoF together AND real WebCodecs MP4 shutterBlur export
    await win.loadURL(`${BASE}/external/runs/phase0-scoreboard/render_stage_n7.html`);
    const result = await win.webContents.executeJavaScript(`(async () => {
      const { createStageEngine } = await import('/handoff-bundle/hand-solver/stage-engine.mjs?v=sb_' + Date.now());
      const { renderOfflineVideo, offlineVideoSupported } = await import('/handoff-bundle/hand-solver/keytyr-offline-video.mjs?v=sb_' + Date.now());
      const stageEl = document.getElementById('stage');
      const w = 1280, h = 720, fps = 30;
      stageEl.style.width = w + 'px'; stageEl.style.height = h + 'px';
      const motion = await (await fetch('${BASE}/handoff-bundle/hand-solver/runs-generator/out-hthesia/fast-td26-tb28vdyn.motion.json')).json();
      const ASSET_BASE = new URL('/handoff-bundle/hand-solver/studio-app.html', location.origin);
      const assetURL = u => (u.startsWith('http') || u.startsWith('/') || u.startsWith('data:') || u.startsWith('blob:')) ? u : new URL(u, ASSET_BASE).pathname + new URL(u, ASSET_BASE).search;
      stageEl.innerHTML = '';
      const eng = await createStageEngine(stageEl, { assetURL, naturalLight: true });
      eng.setLowPower(false, true);
      eng.setMood('recital');
      await eng.setLayers({ fallingNotes: true, cinemaLook: true, handUnderGlow: false, handStyle: 'natural7', hands: true, keys: true, pianoCase: false });
      eng.setEffects({ bloom: true, bloomGain: 0.45, bloomRadius: 1.6, bloomThreshold: 0.80 });
      eng.setLighting({ ao: 0.72, dof: 0.45, dofFocus: 0.0, env: 1.0, keyTemp: 0.0 });
      eng.resize(w, h);
      await eng.loadMotion(motion);
      eng.setCameraState({ target: [-0.08, 0.015, -0.04], yaw: 0.25, pitch: 0.56, fov: 38, distance: 0.42, overhead: false });
      eng.seek(26.55, 1 / fps);
      eng.draw();
      const comboPng = eng.canvas.toDataURL('image/png');

      // Now test shutterBlur=true vs shutterBlur=false frame capture and encode real MP4 (2.0 s = 60 frames)
      const supported = await offlineVideoSupported(w, h, fps, false);
      if (!supported) return { supported: false, comboPng };
      const t0 = 25.8, dur = 2.0, frames = Math.round(dur * fps);
      eng.setExportSize({ w, h });
      // Capture sharp mid-motion frame (t=26.60)
      eng.seek(26.60, 1 / fps);
      const sharpPng = eng.canvas.toDataURL('image/png');
      const tStart = performance.now();
      const blob = await renderOfflineVideo({
        canvas: eng.canvas, w, h, fps, frames, audio: null, shutterBlur: true,
        drawFrame: (i, dtOff = 0) => {
          const tt = Math.max(t0, Math.min(t0 + dur, t0 + i / fps + dtOff));
          eng.seek(tt, 1 / fps);
        },
        onProgress: () => {},
        cancelled: () => false,
      });
      const elapsedMs = Math.round(performance.now() - tStart);
      eng.setExportSize(null);
      const buf = new Uint8Array(await blob.arrayBuffer());
      let bin = '';
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      return {
        supported: true,
        frames,
        elapsedMs,
        sizeBytes: buf.length,
        mp4Type: blob.type,
        comboPng,
        sharpPng,
        mp4B64: btoa(bin),
      };
    })()`);

    fs.writeFileSync(path.join(OUT, 'combo-notes-bloom-ao-dof.png'), Buffer.from(result.comboPng.replace(/^data:image\/png;base64,/, ''), 'base64'));
    console.log('SAVED combo-notes-bloom-ao-dof.png');
    if (result.supported) {
      fs.writeFileSync(path.join(OUT, 'shutter-sharp-2660.png'), Buffer.from(result.sharpPng.replace(/^data:image\/png;base64,/, ''), 'base64'));
      const mp4Path = path.join(OUT, 'test-shutter-180.mp4');
      fs.writeFileSync(mp4Path, Buffer.from(result.mp4B64, 'base64'));
      console.log(`MP4_OK size=${result.sizeBytes}B frames=${result.frames} elapsed=${result.elapsedMs}ms (${(result.elapsedMs / result.frames).toFixed(1)} ms/frame)`);
      const ffprobe = findFfprobe();
      if (ffprobe) {
        const probe = execFileSync(ffprobe, [
          '-v', 'error', '-select_streams', 'v:0',
          '-show_entries', 'stream=codec_name,width,height,r_frame_rate,nb_frames,duration',
          '-of', 'json', mp4Path,
        ], { encoding: 'utf8', windowsHide: true });
        console.log('FFPROBE:', probe.trim());
        // Extract frame at t=0.80s (25.8 + 0.8 = 26.60s) to visually compare blur vs sharp
        const ffmpeg = ffprobe.replace(/ffprobe(\.exe)?$/i, 'ffmpeg$1');
        execFileSync(ffmpeg, ['-y', '-ss', '0.80', '-i', mp4Path, '-frames:v', '1', path.join(OUT, 'shutter-blur-2660.png')], { windowsHide: true, stdio: 'ignore' });
        console.log('SAVED shutter-blur-2660.png');
      }
    } else {
      console.log('WEBCODECS_UNSUPPORTED');
      process.exitCode = 1;
    }
    console.log('CONSOLE_ERRS:', errs.length ? errs : 'NONE');
    if (errs.length) process.exitCode = 1;
  } catch (err) {
    console.error('TEST_FAIL:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
