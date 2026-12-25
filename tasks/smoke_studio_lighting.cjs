// Smoke-test studio-app.html itself: verify new lighting sliders, unlocked DoF, i18n labels, shutter-blur toggle, reset, and zero JS errors.
const { app, BrowserWindow } = require('electron');
const BASE = 'http://127.0.0.1:8000';

app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-webgl');
app.commandLine.appendSwitch('use-angle', 'd3d11');

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: 1280, height: 800, show: false,
    webPreferences: { backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  const errors = [];
  win.webContents.on('console-message', (_e, level, msg) => {
    if (level >= 3 || (level === 2 && !msg.includes('Electron Security Warning'))) errors.push(`[${level}] ${msg}`);
  });
  try {
    await win.loadURL(`${BASE}/handoff-bundle/hand-solver/studio-app.html`);
    await new Promise(r => setTimeout(r, 2500));
    const report = await win.webContents.executeJavaScript(`(() => {
      const ids = ['ao', 'env', 'keyTemp', 'dof', 'dofFocus'];
      const sliders = ids.map(k => {
        const inp = document.querySelector('[data-light="' + k + '"]');
        const out = document.querySelector('[data-light-out="' + k + '"]');
        const lbl = inp?.closest('label')?.querySelector('.slider-head span')?.textContent?.trim();
        return { k, exists: !!inp, disabled: inp?.disabled, val: inp?.value, out: out?.textContent?.trim(), lbl };
      });
      const sb = document.getElementById('exp-shutter-blur');
      const sbLbl = sb?.closest('label')?.querySelector('span')?.textContent?.trim();
      const nat = document.getElementById('opt-natural');
      const natHint = document.getElementById('natural-hint')?.textContent?.trim();
      // Test dragging keyTemp and resetting
      const kt = document.querySelector('[data-light="keyTemp"]');
      kt.value = '0.5'; kt.dispatchEvent(new Event('input'));
      const ktAfterInput = document.querySelector('[data-light-out="keyTemp"]')?.textContent?.trim();
      document.getElementById('btn-light-reset').click();
      const ktAfterReset = document.querySelector('[data-light="keyTemp"]')?.value;
      const dofAfterReset = document.querySelector('[data-light="dof"]')?.value;
      return {
        sliders,
        shutterBlur: { exists: !!sb, checked: sb?.checked, lbl: sbLbl },
        naturalChecked: nat?.checked,
        natHintLen: natHint?.length || 0,
        ktAfterInput, ktAfterReset, dofAfterReset,
      };
    })()`);
    console.log(JSON.stringify(report, null, 2));
    console.log('ERRORS:', errors.length ? errors : 'NONE');
    if (errors.length) process.exitCode = 1;
  } catch (err) {
    console.error('SMOKE_FAIL:', err && err.stack ? err.stack : err);
    process.exitCode = 1;
  } finally {
    win.destroy();
    app.exit(process.exitCode || 0);
  }
});
