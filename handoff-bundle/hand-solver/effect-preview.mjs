import * as THREE from 'three';
import {createFallingNotes} from './falling-notes.mjs?v=fx4';
import {createCinematicBloom} from './cinematic-bloom.mjs';

export function createEffectPreview(container, getOptions) {
  // One shared preview renders the actual effects only while its card is visible and unpaused.
  let visible = false, paused = false, rafId = 0, renderer, falling, bloom, camera, wideMode = '', last = 0, elapsed = 0;

  function ensureLoop() {
    if (!rafId && visible && !paused) rafId = requestAnimationFrame(frame);
  }
  const observer = new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    if (visible) { last = 0; ensureLoop(); }
  });
  observer.observe(container);

  function initialize() {
    const w = Math.max(container.clientWidth, 240), h = Math.max(container.clientHeight, 110);
    renderer = new THREE.WebGLRenderer({antialias: true});
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.setSize(w, h, false);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    container.append(renderer.domElement);
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#090e15');
    camera = new THREE.OrthographicCamera(-.22, .22, .21, -.035, .01, 2);
    camera.position.set(0, 1, 0);
    camera.up.set(0, 0, -1);
    camera.lookAt(0, 0, 0);
    resize();

    // Dark glossy soundboard strip + matte strike rail so `reflections` and key lights show clearly.
    // 31 keys reach past both edges of the widest card, so the preview fills the box (it showed a narrow strip with
    // black sides, user 2026-11-23)
    const keys = {};
    for (let i = 0; i < 31; i++) keys['k' + i] = {x: (i - 15) * .026, w: .021};
    const deck = new THREE.Mesh(
      new THREE.PlaneGeometry(1.1, .5).rotateX(-Math.PI / 2),
      new THREE.MeshStandardMaterial({color: '#0e1622', roughness: .22, metalness: .28})
    );
    deck.position.set(0, -.004, -.09);
    const rail = new THREE.Mesh(
      new THREE.BoxGeometry(.84, .002, .011),
      new THREE.MeshStandardMaterial({color: '#28394a', roughness: .55})
    );
    rail.position.set(0, -.0025, .005);
    scene.add(deck, rail, new THREE.HemisphereLight(0xffffff, 0x5d728a, 0.95));

    falling = createFallingNotes(scene, keys, 0, .002);
    // Tight 4.4 s musical phrase with immediate opening strikes, wide soft/loud velocity contrast, a chord for arcs,
    // a held dyad for hold/ribbons/strings, and two clear sustain-pedal spans.
    const notes = [];
    const add = (pitch, on, dur, velocity = .78) => notes.push({id: 'n' + notes.length, pitch, on, off: on + dur, velocity});
    add(60, 1.05, .28, .98); add(64, 1.24, .25, .20); add(67, 1.38, .28, .96);   // immediate velocity contrast
    add(60, 1.55, .42, .88); add(64, 1.56, .42, .85); add(67, 1.57, .42, .84);   // 3-note chord (arcs)
    add(62, 2.10, 1.10, .72); add(69, 2.12, 1.10, .72);                         // held dyad (hold, curves)
    add(65, 3.35, .26, .95); add(71, 3.36, .26, .92);
    add(60, 3.65, .24, .24); add(64, 3.85, .36, .88); add(72, 4.10, .38, .96);
    add(58, 4.55, .40, .82); add(62, 4.75, .45, .30); add(65, 5.05, .45, .90);
    const baseNotes = notes.slice();
    for (const shift of [4.4, 8.8]) {
      for (const b of baseNotes) add(b.pitch, b.on + shift, b.off - b.on, b.velocity);
    }

    const contacts = notes.map((n, i) => ({
      noteId: n.id, keyId: 'k' + Math.round(15 + (n.pitch - 65) * 1.6), hand: n.pitch < 65 ? 'L' : 'R', finger: 1 + i % 5,   // pitch spread across the width
      phases: {press: [n.on - .04, n.on], hold: [n.on, n.off], release: [n.off, n.off + .12]},
    }));
    const pedals = [0, 4.4, 8.8].flatMap(shift => [
      {t: 1.10 + shift, value: 127, channel: 0}, {t: 2.60 + shift, value: 0, channel: 0},
      {t: 3.30 + shift, value: 127, channel: 0}, {t: 4.35 + shift, value: 0, channel: 0},
    ]);
    falling.load({ notes, contacts, pedals });
    bloom = createCinematicBloom(renderer, scene, camera);
  }

  function frame(now) {
    rafId = 0;
    if (!visible || paused) return;
    if (now - last > 32) {
      elapsed += last ? Math.min((now - last) / 1000, .1) : .016;
      last = now;
      initializeOnce();
      const opts = getOptions() || {};
      const local = {
        ...opts, timelineEnabled: false, upright: false, laneLength: 0.572,
        curveWidth: (opts.curveWidth ?? 1) * 1.55,
        curveGain: Math.max(opts.curveGain ?? .65, .85),
      };
      for (const key of ['wings','orbit','brush','lotus','strings','arcs','ribbons','constellation','ripples','comets','spectrum','shockwave']) {
        if (opts[key+'Width'] != null) local[key+'Width'] = opts[key+'Width']*1.55;
      }
      if (opts._previewBloomBoost) {
        local.bloomThreshold = Math.min(local.bloomThreshold ?? .85, .62);
        local.bloomGain = Math.max(local.bloomGain ?? .38, .65);
      }
      const nextMode = local.blackhole ? 'bh' : local.stageLights ? 'sl' : '';
      if (wideMode !== nextMode) { wideMode = nextMode; resize(); }
      const t = 5.45 + elapsed % 4.4;
      const shadows = [];
      if (local.pedal && falling.sustainAt(t)) {
        const power = local.pedalGain ?? 1;
        shadows.push(`inset 0 0 18px rgba(114,200,255,${power*.42}),0 0 16px rgba(114,200,255,${power*.36})`);
      }
      if (local.film) shadows.push('inset 0 0 28px rgba(0, 0, 0, .72), inset 16px 0 26px rgba(255, 165, 96, .16), inset -16px 0 26px rgba(255, 140, 82, .16)');
      container.style.boxShadow = shadows.length ? shadows.join(', ') : 'none';
      container.style.filter = local.film ? 'contrast(1.06) sepia(0.08)' : '';
      falling.update(t, true, local);
      bloom.render(local);
    }
    ensureLoop();
  }

  function resize() {
    const w = container.clientWidth, h = container.clientHeight;
    if (!camera || !w || !h) return;
    const height = wideMode === 'bh' ? Math.max(.50, .82 * h / w)
      : wideMode === 'sl' ? Math.max(.68, .98 * h / w)
      : Math.max(.245, .28 * h / w);
    camera.bottom = -.035;
    camera.top = height + camera.bottom;
    camera.right = height * w / h / 2;
    camera.left = -camera.right;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }
  new ResizeObserver(resize).observe(container);
  function initializeOnce() { if (!renderer) initialize(); }

  return {
    resetClock() { elapsed = 0; last = 0; ensureLoop(); },
    setPaused(next) { paused = !!next; if (!paused) { last = 0; ensureLoop(); } },
    isPaused: () => paused,
    kick: ensureLoop,
  };
}
