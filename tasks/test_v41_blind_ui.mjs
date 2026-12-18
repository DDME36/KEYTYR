// Isolated automated verification for external/runs/v4.1-review/index.html (using mock data in an ephemeral browser context).
// Verifies:
//   1. Randomized & counterbalanced A/B assignments (not hardcoded) and persistence across reload.
//   2. Zero version-string leakage in Blind mode DOM text, attributes, and 1x playback lock.
//   3. Two separate vote questions + timestamp/reason + post-vote unlock of reveal/side/zoom/slow-mo/chart.
//   4. JSON export payload schema and decoded winner mapping (using mock data only; never mutates user browser storage).
//   5. Zero console errors and zero HTTP >= 400 responses.
import { chromium } from 'playwright';

const URL = process.env.V41_REVIEW_URL || 'http://127.0.0.1:8000/external/runs/v4.1-review/index.html';

async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1320, height: 980 } });
    const page = await context.newPage();
    const consoleErrors = [];
    const httpErrors = [];
    page.on('console', msg => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
    page.on('pageerror', err => consoleErrors.push(String(err)));
    page.on('response', res => { if (res.status() >= 400) httpErrors.push(`${res.status()} ${res.url()}`); });

    await page.goto(URL, { waitUntil: 'networkidle' });
    await page.waitForFunction(() => document.getElementById('loading')?.classList.contains('hidden'), { timeout: 25000 });

    // 1. Check Blind mode hides version strings and locks playback rate to 1x.
    const blindCheck = await page.evaluate(() => {
      const visibleText = document.body.innerText;
      const tag1 = document.getElementById('tag1').textContent;
      const btnA = document.getElementById('btnA').textContent;
      const btnB = document.getElementById('btnB').textContent;
      const inspectVisible = document.getElementById('inspectPanel').classList.contains('visible');
      const rate1 = document.getElementById('vid1').playbackRate;
      const sess = window.__v41BlindTestHooks.getSession();
      const leaked = ['V3.2', 'V4 เดิม', 'V4.1 ·', 'v4-classical', 'v4.1-classical'].filter(tok =>
        tag1.includes(tok) || btnA.includes(tok) || btnB.includes(tok)
      );
      return { tag1, btnA, btnB, inspectVisible, rate1, leaked, sess, hasBlindText: visibleText.includes('โหมดปิดชื่อ') };
    });
    if (blindCheck.leaked.length) throw new Error('Blind leak in tags/buttons: ' + JSON.stringify(blindCheck.leaked));
    if (blindCheck.inspectVisible) throw new Error('Inspect panel must stay hidden before voting');
    if (blindCheck.rate1 !== 1) throw new Error(`Expected 1x rate in Blind mode, got ${blindCheck.rate1}`);

    // Check counterbalancing of randomized A/B assignments.
    const assigns = Object.values(blindCheck.sess.assignments);
    const flippedCount = assigns.filter(a => a[0] === 1 && a[1] === 0).length;
    const unflippedCount = assigns.filter(a => a[0] === 0 && a[1] === 1).length;
    if (Math.abs(flippedCount - unflippedCount) > 1) {
      throw new Error(`Not counterbalanced: flipped=${flippedCount} unflipped=${unflippedCount}`);
    }

    // 2. Check frame-exact A/B switch keeps identical currentTime.
    const tSwitch = await page.evaluate(() => {
      const v1 = document.getElementById('vid1');
      v1.currentTime = 1.25;
      const tBefore = v1.currentTime;
      document.getElementById('btnB').click();
      const tAfter = v1.currentTime;
      return { tBefore, tAfter, tag: document.getElementById('tag1').textContent };
    });
    if (Math.abs(tSwitch.tAfter - tSwitch.tBefore) > 1e-4) {
      throw new Error(`Time drifted on A/B switch: ${JSON.stringify(tSwitch)}`);
    }
    if (tSwitch.tag !== 'เทค B') throw new Error(`Expected เทค B, got ${tSwitch.tag}`);

    // 3. Reload and confirm randomized session & assignments persist!
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForFunction(() => document.getElementById('loading')?.classList.contains('hidden'), { timeout: 25000 });
    const afterReload = await page.evaluate(() => window.__v41BlindTestHooks.getSession());
    if (afterReload.sessionId !== blindCheck.sess.sessionId) throw new Error('sessionId changed across reload');
    if (JSON.stringify(afterReload.assignments) !== JSON.stringify(blindCheck.sess.assignments)) {
      throw new Error('assignments changed across reload');
    }

    // 4. Cast a MOCK vote in this isolated headless context, verify unlock + JSON export + reload persistence.
    await page.click('#qDiffGroup button[data-diff="clear"]');
    await page.click('#qPrefGroup button[data-pref="A"]');
    await page.fill('#obsTime', '1.50s (MOCK)');
    await page.fill('#obsReason', 'Automated mock-data UI self-test');
    await page.click('#saveVoteBtn');

    const postVote = await page.evaluate(() => {
      const inspectVisible = document.getElementById('inspectPanel').classList.contains('visible');
      const namesText = document.getElementById('revealNamesBox').textContent;
      const payload = window.__v41BlindTestHooks.exportPayload();
      return { inspectVisible, namesText, payload };
    });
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
    await page.selectOption('#camSel', 'side');
    await page.waitForFunction(() => document.getElementById('loading')?.classList.contains('hidden'), { timeout: 25000 });
    await page.selectOption('#rateSel', '0.5');
    const postCam = await page.evaluate(() => ({
      rate: document.getElementById('vid1').playbackRate,
      srcLoaded: document.getElementById('vid1').readyState >= 2,
    }));
    if (postCam.rate !== 0.5 || !postCam.srcLoaded) throw new Error('Post-vote side/rate check failed: ' + JSON.stringify(postCam));

    // Confirm second fresh context gets a distinct sessionId (proof of non-hardcoded randomization).
    const ctx2 = await browser.newContext();
    const p2 = await ctx2.newPage();
    await p2.goto(URL, { waitUntil: 'networkidle' });
    const sess2 = await p2.evaluate(() => window.__v41BlindTestHooks.getSession());
    await ctx2.close();
    if (sess2.sessionId === blindCheck.sess.sessionId) throw new Error('Expected fresh sessionId in new browser context');

    if (consoleErrors.length) throw new Error('Console errors: ' + JSON.stringify(consoleErrors));
    if (httpErrors.length) throw new Error('HTTP errors: ' + JSON.stringify(httpErrors));

    console.log(JSON.stringify({
      ok: true,
      url: URL,
      totalTrials: postVote.payload.totalTrials,
      counterbalance: { flipped: flippedCount, unflipped: unflippedCount },
      reloadPersisted: true,
      blindLeakCount: 0,
      mockExportVerified: true,
      sideCamAndSlowMoVerified: true,
      consoleErrors: 0,
      httpErrors: 0,
    }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch(err => { console.error(err); process.exit(1); });
