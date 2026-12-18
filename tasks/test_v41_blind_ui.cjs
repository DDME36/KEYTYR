// Isolated automated verification for external/runs/v4.1-review/index.html using Electron ephemeral partitions.
// Usage: desktop\node_modules\.bin\electron.cmd tasks/test_v41_blind_ui.cjs
// Uses in-memory non-persistent partitions so real user browser localStorage is NEVER mutated.
const { app, BrowserWindow, session } = require('electron');

const URL = process.env.V41_REVIEW_URL || 'http://127.0.0.1:8000/external/runs/v4.1-review/index.html';

async function waitForLoaded(win, timeoutMs = 25000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const ready = await win.webContents.executeJavaScript(
      `(() => {
        const ld = document.getElementById('loading');
        const v1 = document.getElementById('vid1');
        return !!(ld && ld.classList.contains('hidden') && v1 && v1.readyState >= 2);
      })()`
    );
    if (ready) return;
    await new Promise(r => setTimeout(r, 150));
  }
  throw new Error('Timed out waiting for Blind UI video to finish loading');
}

app.whenReady().then(async () => {
  const part1 = 'v41-selftest-a-' + Date.now(); // non-persistent (no 'persist:' prefix!)
  const part2 = 'v41-selftest-b-' + Date.now();
  const ses1 = session.fromPartition(part1);
  const ses2 = session.fromPartition(part2);

  const consoleErrors = [];
  const httpErrors = [];

  ses1.webRequest.onCompleted(d => {
    if (d.statusCode >= 400) httpErrors.push(`${d.statusCode} ${d.url}`);
  });

  const win = new BrowserWindow({
    width: 1320, height: 960, show: false,
    webPreferences: { session: ses1, backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
  });
  win.webContents.on('console-message', (_ev, level, message) => {
    if (level >= 3) consoleErrors.push(message);
  });

  try {
    await win.loadURL(URL);
    await waitForLoaded(win);

    // 1. Verify Blind mode hides version strings, locks 1x playback rate, and counterbalances randomized A/B.
    const blindCheck = await win.webContents.executeJavaScript(`(() => {
      const tag1 = document.getElementById('tag1').textContent;
      const btnA = document.getElementById('btnA').textContent;
      const btnB = document.getElementById('btnB').textContent;
      const inspectVisible = document.getElementById('inspectPanel').classList.contains('visible');
      const rate1 = document.getElementById('vid1').playbackRate;
      const sess = window.__v41BlindTestHooks.getSession();
      const leaked = ['V3.2', 'V4 เดิม', 'V4.1 ·', 'v4-classical', 'v4.1-classical'].filter(tok =>
        tag1.includes(tok) || btnA.includes(tok) || btnB.includes(tok)
      );
      return { tag1, btnA, btnB, inspectVisible, rate1, leaked, sess };
    })()`);

    if (blindCheck.leaked.length) throw new Error('Blind leak in tags/buttons: ' + JSON.stringify(blindCheck.leaked));
    if (blindCheck.inspectVisible) throw new Error('Inspect panel must stay hidden before voting');
    if (blindCheck.rate1 !== 1) throw new Error(`Expected 1x rate in Blind mode, got ${blindCheck.rate1}`);

    const assigns = Object.values(blindCheck.sess.assignments);
    const flippedCount = assigns.filter(a => a[0] === 1 && a[1] === 0).length;
    const unflippedCount = assigns.filter(a => a[0] === 0 && a[1] === 1).length;
    if (Math.abs(flippedCount - unflippedCount) > 1) {
      throw new Error(`Not counterbalanced: flipped=${flippedCount} unflipped=${unflippedCount}`);
    }

    // 2. Verify frame-exact A/B switch keeps identical currentTime.
    const tSwitch = await win.webContents.executeJavaScript(`(() => {
      const v1 = document.getElementById('vid1');
      v1.currentTime = 1.25;
      const tBefore = v1.currentTime;
      document.getElementById('btnB').click();
      const tAfter = v1.currentTime;
      return { tBefore, tAfter, tag: document.getElementById('tag1').textContent };
    })()`);
    if (Math.abs(tSwitch.tAfter - tSwitch.tBefore) > 1e-4) {
      throw new Error(`Time drifted on A/B switch: ${JSON.stringify(tSwitch)}`);
    }
    if (tSwitch.tag !== 'เทค B') throw new Error(`Expected เทค B, got ${tSwitch.tag}`);

    // 3. Reload within the same ephemeral partition and confirm sessionId & assignments persist!
    await win.reload();
    await waitForLoaded(win);
    const afterReload = await win.webContents.executeJavaScript(`window.__v41BlindTestHooks.getSession()`);
    if (afterReload.sessionId !== blindCheck.sess.sessionId) throw new Error('sessionId changed across reload');
    if (JSON.stringify(afterReload.assignments) !== JSON.stringify(blindCheck.sess.assignments)) {
      throw new Error('assignments changed across reload');
    }

    // 4. Cast a MOCK vote in this isolated partition, verify post-vote unlock + JSON export + side/0.5x controls.
    const postVote = await win.webContents.executeJavaScript(`(() => {
      document.querySelector('#qDiffGroup button[data-diff="clear"]').click();
      document.querySelector('#qPrefGroup button[data-pref="A"]').click();
      document.getElementById('obsTime').value = '1.50s (MOCK)';
      document.getElementById('obsReason').value = 'Automated mock-data UI self-test';
      document.getElementById('saveVoteBtn').click();
      return {
        inspectVisible: document.getElementById('inspectPanel').classList.contains('visible'),
        namesText: document.getElementById('revealNamesBox').textContent,
        payload: window.__v41BlindTestHooks.exportPayload(),
      };
    })()`);
    if (!postVote.inspectVisible) throw new Error('Inspect panel did not unlock after voting');
    if (!postVote.namesText.includes('เทค A') || !postVote.namesText.includes('เทค B')) {
      throw new Error('Reveal box missing A/B labels: ' + postVote.namesText);
    }
    if (postVote.payload.votedTrials !== 1) throw new Error(`Expected votedTrials=1, got ${postVote.payload.votedTrials}`);
    const firstTrial = postVote.payload.trials.find(t => t.response && !t.response.skippedVote);
    if (!firstTrial || firstTrial.response.difference !== 'clear' || firstTrial.response.preference !== 'A' || firstTrial.decodedPreferredVersion !== firstTrial.slotA) {
      throw new Error('Export payload mismatch: ' + JSON.stringify(firstTrial));
    }

    // Verify side camera & 0.5x rate work post-vote without errors.
    await win.webContents.executeJavaScript(`(() => {
      const cam = document.getElementById('camSel');
      cam.value = 'side';
      cam.dispatchEvent(new Event('change'));
    })()`);
    await waitForLoaded(win);
    const postCam = await win.webContents.executeJavaScript(`(() => {
      const r = document.getElementById('rateSel');
      r.value = '0.5';
      r.dispatchEvent(new Event('change'));
      return { rate: document.getElementById('vid1').playbackRate, srcLoaded: document.getElementById('vid1').readyState >= 2 };
    })()`);
    if (postCam.rate !== 0.5 || !postCam.srcLoaded) throw new Error('Post-vote side/rate check failed: ' + JSON.stringify(postCam));

    // 5. Confirm a second fresh ephemeral partition generates a distinct sessionId (non-hardcoded randomization).
    const win2 = new BrowserWindow({
      width: 800, height: 600, show: false,
      webPreferences: { session: ses2, backgroundThrottling: false, contextIsolation: false, nodeIntegration: false },
    });
    await win2.loadURL(URL);
    await waitForLoaded(win2);
    const sess2 = await win2.webContents.executeJavaScript(`window.__v41BlindTestHooks.getSession()`);
    win2.destroy();
    if (sess2.sessionId === blindCheck.sess.sessionId) throw new Error('Expected fresh sessionId in new partition');

    if (consoleErrors.length) throw new Error('Console errors: ' + JSON.stringify(consoleErrors));
    if (httpErrors.length) throw new Error('HTTP errors: ' + JSON.stringify(httpErrors));

    console.log(JSON.stringify({
      ok: true,
      url: URL,
      runner: 'electron-ephemeral-partition',
      sessionId1: blindCheck.sess.sessionId,
      sessionId2: sess2.sessionId,
      totalTrials: postVote.payload.totalTrials,
      counterbalanced: { flippedCount, unflippedCount },
      reloadPersisted: true,
      blindLeakCount: 0,
      frameSwitchDriftSec: Math.abs(tSwitch.tAfter - tSwitch.tBefore),
      mockVoteExportOk: true,
      postVoteSideAndSlowMoOk: true,
      consoleErrors: 0,
      httpErrors: 0,
    }, null, 2));
    app.exit(0);
  } catch (err) {
    console.error('BLIND UI VERIFICATION FAILED:', err);
    app.exit(1);
  }
});
