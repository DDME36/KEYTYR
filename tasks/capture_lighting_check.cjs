// Capture multi-angle Natural Light lighting/shadow check frames using Electron + stage-engine.mjs.
// Writes PNGs to external/runs/light-check/ (prefix set via LIGHT_TAG env var).
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'external', 'runs', 'light-check');
const BASE = 'http://127.0.0.1:8000';
const TAG = process.env.LIGHT_TAG || 'before';
const DO_AFTER_TESTS = process.env.LIGHT_EXTRAS === '1';

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const win = new BrowserWindow({
    width: 1280, height: 720, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  const errs = [];
  win.webContents.on('console-message', (_e, level, msg) => {
    if (level >= 2) errs.push(msg);
  });
  try {
    await win.loadURL(`${BASE}/external/runs/phase0-scoreboard/render_stage_n7.html`);
    const result = await win.webContents.executeJavaScript(`(async () => {
      const { createStageEngine } = await import('/handoff-bundle/hand-solver/stage-engine.mjs?v=lc_' + Date.now());
      const stageEl = document.getElementById('stage');
      stageEl.style.width = '1280px'; stageEl.style.height = '720px';
      const url = '${BASE}/handoff-bundle/hand-solver/runs-generator/out-hthesia/fast-td26-tb28vdyn.motion.json';
      const motion = await (await fetch(url)).json();
      const ASSET_BASE = new URL('/handoff-bundle/hand-solver/studio-app.html', location.origin);
      const assetURL = u => (u.startsWith('http') || u.startsWith('/') || u.startsWith('data:') || u.startsWith('blob:')) ? u : new URL(u, ASSET_BASE).pathname + new URL(u, ASSET_BASE).search;
      stageEl.innerHTML = '';
      const eng = await createStageEngine(stageEl, { assetURL, naturalLight: true });
      eng.setLowPower(false, true);
      eng.setMood('recital');
      await eng.setLayers({ fallingNotes: false, cinemaLook: true, handUnderGlow: false, handStyle: 'natural7', hands: true, keys: true, pianoCase: false });
      eng.resize(1280, 720);
      await eng.loadMotion(motion);
      eng.seek(27.05, 0);
      const glCanvas = stageEl.querySelector('canvas');
      const snap = (name, cam, lightPatch = null, mood = 'recital') => {
        eng.setMood(mood);
        if (lightPatch) eng.setLighting(lightPatch);
        eng.setCameraState(cam);
        eng.seek(27.05, 0);
        eng.draw();
        return { name, data: glCanvas.toDataURL('image/png') };
      };
      const shots = [
        snap('pov',  { target: [-0.08, 0.015, -0.04], yaw: 0.25, pitch: 0.56, fov: 38, distance: 0.42, overhead: false }, null, 'recital'),
        snap('top',  { target: [-0.08, 0.008, -0.048], yaw: 0.0, pitch: 1.44, fov: 30, distance: 0.36, overhead: true }, null, 'recital'),
        snap('side', { target: [-0.11, 0.014, -0.048], yaw: 1.05, pitch: 0.30, fov: 30, distance: 0.32, overhead: false }, null, 'recital'),
      ];
      if (${DO_AFTER_TESTS ? 'true' : 'false'}) {
        shots.push(snap('dof',  { target: [-0.08, 0.015, -0.04], yaw: 0.25, pitch: 0.52, fov: 36, distance: 0.42, overhead: false }, { dof: 0.70, dofFocus: 0.0, ao: 0.90, keyTemp: 0.0 }, 'recital'));
        shots.push(snap('warm', { target: [-0.08, 0.015, -0.04], yaw: 0.25, pitch: 0.56, fov: 38, distance: 0.42, overhead: false }, { dof: 0.0, keyTemp: 0.75, ao: 0.85, env: 1.15 }, 'warm-recital'));
        shots.push(snap('cool', { target: [-0.08, 0.015, -0.04], yaw: 0.25, pitch: 0.56, fov: 38, distance: 0.42, overhead: false }, { dof: 0.0, keyTemp: -0.75, ao: 0.85, env: 1.10 }, 'midnight-neon'));
      }
      return { shots, shadowMap: eng.getLighting ? eng.getLighting() : null };
    })()`);
    for (const s of result.shots) {
      const b64 = s.data.replace(/^data:image\/png;base64,/, '');
      const fp = path.join(OUT, `${TAG}-${s.name}.png`);
      fs.writeFileSync(fp, Buffer.from(b64, 'base64'));
      console.log(`SAVED ${path.basename(fp)} (${(fs.statSync(fp).size / 1024).toFixed(0)} KB)`);
    }
    if (errs.length) console.log('CONSOLE_ERRS:', errs.slice(0, 10));
    else console.log('CONSOLE_ERRS: NONE');
  } catch (err) {
    console.error('CAPTURE_FAIL:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
