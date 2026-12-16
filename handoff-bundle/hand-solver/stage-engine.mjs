import { palettes } from './studio-catalog.mjs';
// Cinema 3D Render Engine for KEYTYR (Tauri-ready, offline Three.js r170)
import * as THREE from 'three';
import { createKeyFinishes } from './key-finishes.mjs';
import { createKeyModels } from './key-models.mjs';
import { GLTFLoader } from '../character-viewer/vendor/loaders/GLTFLoader.js';
import { setupCorrectives } from '../hand-workshop/correctives.mjs';
import { createHandAppearance, naturalRigForStyle } from './hand-appearance.mjs';
import { sampleMotion, decayIdleResumeBlend } from './motion-player.mjs?v=4';
import { createFallingNotes, NOTE_COLORS, resolveThemeEnds } from './falling-notes.mjs?v=labels-1';
import { formatNoteName } from './studio-media.mjs?v=labels-1';
import { presetOptions } from './effect-presets.mjs';
import { sampleEffectTimeline } from './effect-timeline.mjs';

// key light starts where it always was: 36 deg to the left, 68 deg up; shadow full, medium-soft; every light at 100%
export const LIGHT_DEFAULTS = Object.freeze({ shadow: 1, contact: 0.6, soft: 0.4, angle: -36, height: 68, key: 1, rim: 1, fill: 1, ambient: 1 });
export const LIGHTING_MOODS = {
  recital: {
    label: 'ห้องซ้อม',
    bg: '#000000',   // the default look starts pitch black above the piano (user 2026-11-23); was #111111
    keyColor: 0xffecdc, keyIntensity: 1.20,
    rimColor: 0xfff4ea, rimIntensity: 0.36,
    fillColor: 0xf2f4ff, fillIntensity: 0.55,
    hemiSky: 0xfff5ea, hemiGround: 0x4c3c32, hemiIntensity: 0.66,
    envIntensity: 0.25,
  },
  'concert-noir': {
    label: 'Concert Noir',
    bg: '#05070a',
    keyColor: 0xffdeb4, keyIntensity: 2.8,
    rimColor: 0x7cb0ff, rimIntensity: 1.10,
    fillColor: 0xdce7ff, fillIntensity: 0.42,
    hemiSky: 0x9bb7df, hemiGround: 0x261d17, hemiIntensity: 0.55,
    envIntensity: 0.56,
  },
  'warm-recital': {
    label: 'Warm Recital',
    bg: '#160e09',
    keyColor: 0xffc694, keyIntensity: 3.45,
    rimColor: 0xff9b5c, rimIntensity: 1.45,
    fillColor: 0xffe4c8, fillIntensity: 0.56,
    hemiSky: 0xffd5ad, hemiGround: 0x4a2c1a, hemiIntensity: 0.72,
    envIntensity: 0.72,
  },
  'midnight-neon': {
    label: 'Midnight Neon',
    bg: '#070d1e',
    keyColor: 0xcfe2ff, keyIntensity: 2.35,
    rimColor: 0x4f8eff, rimIntensity: 2.35,
    fillColor: 0x7fa4eb, fillIntensity: 0.44,
    hemiSky: 0x5c88f2, hemiGround: 0x1b1530, hemiIntensity: 0.58,
    envIntensity: 0.48,
  },
  'studio-clean': {
    label: 'Clean Studio',
    bg: '#19222c',
    keyColor: 0xfff7ed, keyIntensity: 2.85,
    rimColor: 0xc2dcff, rimIntensity: 1.25,
    fillColor: 0xf4f7fc, fillIntensity: 0.96,
    hemiSky: 0xebf2ff, hemiGround: 0x463d37, hemiIntensity: 0.96,
    envIntensity: 0.85,
  },
};

export const CAMERA_PRESETS = {
  grand: {label:'เต็มตัวเปียโน',target:[0,-.09,-.34],distance:1.85,yaw:.28,pitch:.60,fov:39},
  concert22:   { label: 'คอนเสิร์ต (22°)', target: [0, 0.01, -0.22], distance: 2.15, yaw: 0.0, pitch: 1.48, fov: 22 },
  concert45:   { label: 'คอนเสิร์ต 45°', target: [0, 0.01, -0.09], distance: 1.12, yaw: 0.0, pitch: 0.72, fov: 36 },
  top:         { label: 'เหนือคีย์',     target: [0, 0.008, -0.225], distance: 0.85, yaw: 0, pitch: 1.54, fov: 36 },
  vertical916: { label: 'แนวตั้ง 9:16',  target: [0, 0.015, -0.22], distance: 1.18, yaw: 0.0, pitch: 0.92, fov: 44 },
  sideCinema:  { label: 'มุมข้าง',      target: [0.04, 0.018, -0.04], distance: 0.62, yaw: 1.05, pitch: 0.34, fov: 34 },
  closeup:     { label: 'โคลสอัพ',      target: [0.06, 0.015, -0.05], distance: 0.36, yaw: 0.42, pitch: 0.56, fov: 34 },
  overlayMatch:{ label: 'ทับเปียโนจริง', target: [0, 0.01, -0.14], distance: 1.04, yaw: 0.0, pitch: 1.48, fov: 34 },
};

function createStudioEnvironment(renderer) {
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(0x000000);
  const addPanel = (hex, power, w, h, pos, look = [0, 0, -0.1]) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(power), side: THREE.DoubleSide })
    );
    mesh.position.set(...pos);
    mesh.lookAt(...look);
    envScene.add(mesh);
  };
  addPanel(0xffe1ba, 12.0, 3.4, 2.0, [1.8, 3.2, 1.4]);
  addPanel(0xffffff, 11.0, 4.6, 0.22, [0.1, 3.8, -0.35]);
  addPanel(0x7aa8ff, 8.0, 4.2, 0.85, [-2.2, 2.4, -1.8]);
  addPanel(0x443528, 2.2, 5.0, 5.0, [0, -2.0, 0.4]);
  const rt = pmrem.fromScene(envScene, 0.04);
  envScene.traverse(o => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } });
  return { texture: rt.texture, dispose: () => { rt.dispose(); pmrem.dispose(); } };
}

function createStageFloor() {
  const geo = new THREE.CircleGeometry(3.2, 64);
  geo.rotateX(-Math.PI / 2);
  const mat = new THREE.MeshStandardMaterial({ color: 0x090d12, roughness: 0.45, metalness: 0.12 });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.set(0, -0.075, -0.2);
  mesh.receiveShadow = true;
  return mesh;
}

function buildPianoCaseGroup() {
  const group = new THREE.Group();
  const ebonyLacquer = new THREE.MeshPhysicalMaterial({
    color: 0x07090c, roughness: 0.06, metalness: 0.04,
    clearcoat: 1.0, clearcoatRoughness: 0.035, envMapIntensity: 1.8,
  });
  const soundboardDeck = new THREE.MeshPhysicalMaterial({
    color: 0x05070a, roughness: 0.16, metalness: 0.03,
    clearcoat: 0.72, clearcoatRoughness: 0.14, envMapIntensity: 0.85,
  });
  const brass = new THREE.MeshStandardMaterial({
    color: 0xc9a362, metalness: 0.88, roughness: 0.24, envMapIntensity: 1.3,
  });
  const crimsonFelt = new THREE.MeshStandardMaterial({
    color: 0x161314, roughness: 0.95, metalness: 0.0,   // dark felt (was crimson 0x73111f)
  });
  const part = (w, h, d, mat, pos, shadow = true) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(...pos);
    m.castShadow = shadow;
    m.receiveShadow = true;
    group.add(m);
    return m;
  };
  // Strictly clear of white keys (Y=[-0.016,0], Z=[-0.15,0]) and barY (Y=0.013)
  part(1.36, 0.052, 0.28, ebonyLacquer, [0, -0.054, -0.125], false);     // Keybed top at Y=-0.028
  part(1.236, 0.020, 0.014, ebonyLacquer, [0, -0.020, 0.011], true);     // Keyslip top at Y=-0.010, Z in [0.004,0.018]
  part(1.234, 0.0016, 0.0015, brass, [0, -0.012, 0.0182], false);        // Front brass reveal
  for (const s of [-1, 1]) {
    part(0.062, 0.052, 0.28, ebonyLacquer, [s * 0.646, -0.004, -0.125], true); // Cheek blocks |X|>=0.615
    part(0.0018, 0.002, 0.27, brass, [s * 0.614, 0.006, -0.122], false);
  }
  part(1.228, 0.011, 0.005, crimsonFelt, [0, 0.0055, -0.153], false).name = 'key-felt';
  part(1.232, 0.030, 0.026, ebonyLacquer, [0, -0.006, -0.169], true);    // Fallboard lip (top Y=+0.009)
  part(1.224, 0.0018, 0.003, brass, [0, 0.0095, -0.158], false);         // Fallboard brass line (Y=+0.0104)
  part(1.354, 0.032, 0.88, soundboardDeck, [0, -0.009, -0.622], true);   // Deep satin-lacquer soundboard deck (top Y=+0.007)
  return group;
}

function createStageBloom(renderer, scene) {
  const maxSamples = renderer.capabilities.isWebGL2 ? Math.min(4, renderer.capabilities.maxSamples || 0) : 0;
  const makeTarget = (msaa = false) => new THREE.WebGLRenderTarget(1, 1, {
    type: THREE.HalfFloatType,
    depthBuffer: msaa,
    samples: msaa ? maxSamples : 0,
  });
  const source = makeTarget(true);
  const emission = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, depthBuffer: true });
  const levels = Array.from({ length: 3 }, () => [makeTarget(false), makeTarget(false)]);
  const blackMat = new THREE.MeshBasicMaterial({ color: 0, side: THREE.DoubleSide });
  const darkCol = new THREE.Color(0x000000);
  const quadScene = new THREE.Scene(), quadCamera = new THREE.Camera();
  const vertexShader = 'varying vec2 uvOut; void main(){ uvOut = uv; gl_Position = vec4(position.xy, 0., 1.); }';
  const filter = new THREE.ShaderMaterial({
    depthTest: false, depthWrite: false, toneMapped: false, vertexShader,
    uniforms: { inputMap: { value: null }, stepSize: { value: new THREE.Vector2() }, threshold: { value: 1.0 }, extract: { value: false } },
    fragmentShader: `varying vec2 uvOut; uniform sampler2D inputMap; uniform vec2 stepSize; uniform float threshold; uniform bool extract;
    vec3 sampleLight(vec2 uv){ vec3 c = texture2D(inputMap, uv).rgb; if (extract){ float b = max(c.r, max(c.g, c.b)); c *= smoothstep(threshold * 0.7, threshold + 0.3, b); } return c; }
    void main(){ vec3 c = sampleLight(uvOut) * 0.227027;
      c += (sampleLight(uvOut + stepSize * 1.384615) + sampleLight(uvOut - stepSize * 1.384615)) * 0.316216;
      c += (sampleLight(uvOut + stepSize * 3.230769) + sampleLight(uvOut - stepSize * 3.230769)) * 0.070270;
      gl_FragColor = vec4(c, 1.); }`,
  });
  const composite = new THREE.ShaderMaterial({
    depthTest: false, depthWrite: false, transparent: false, vertexShader,
    uniforms: {
      base: { value: source.texture }, nearGlow: { value: levels[0][1].texture },
      midGlow: { value: levels[1][1].texture }, farGlow: { value: levels[2][1].texture },
      gain: { value: 0.45 }, alphaMode: { value: false },
      film: { value: false }, filmTime: { value: 0 }, filmEnergy: { value: 0 }, filmGrain: { value: 1 }, filmVignette: { value: 1 },
      filmLeak: { value: 1 }, filmHalation: { value: 1 }, filmBars: { value: 0 }, filmRes: { value: new THREE.Vector2(1, 1) },
      leakA: { value: new THREE.Color(1, 0.45, 0.2) }, leakB: { value: new THREE.Color(1, 0.7, 0.35) },
    },
    fragmentShader: `varying vec2 uvOut;
    uniform sampler2D base, nearGlow, midGlow, farGlow;
    uniform float gain;
    uniform bool alphaMode;
    // Film look (user 2026-11-27): grain, halation, a soft film grade, edge fringing, vignette, light leaks that take the
    // hands' colours and swell with loud passages, optional 2.39:1 bars. Off for transparent / green-screen passes.
    uniform bool film;
    uniform float filmTime, filmEnergy, filmGrain, filmVignette, filmLeak, filmHalation, filmBars;
    uniform vec2 filmRes;
    uniform vec3 leakA, leakB;
    float fh(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
    void main() {
      vec4 baseTex = texture2D(base, uvOut);
      vec3 glow = gain > 0.0
        ? texture2D(nearGlow, uvOut).rgb * 0.50 + texture2D(midGlow, uvOut).rgb * 0.32 + texture2D(farGlow, uvOut).rgb * 0.18
        : vec3(0.0);
      vec3 light = glow * gain;
      vec3 src = baseTex.rgb;
      if (film) {
        vec2 c = uvOut - 0.5;
        vec2 shift = c * dot(c, c) * 0.012;                            // colour fringing grows toward the corners
        src = vec3(texture2D(base, uvOut + shift).r, baseTex.g, texture2D(base, uvOut - shift).b);
        light += glow * vec3(1.0, 0.36, 0.16) * 0.55 * filmHalation;   // halation: red bleed around bright light
      }
      vec3 col = max(src + light, vec3(0.0));
      gl_FragColor = vec4(col, 1.0);
      #include <tonemapping_fragment>
      #include <colorspace_fragment>
      if (film && !alphaMode) {
        vec3 f = gl_FragColor.rgb;
        vec2 c = uvOut - 0.5;
        float aspect = filmRes.x / max(filmRes.y, 1.0);
        // grade: soft toe and shoulder anchored cleanly to true black so 16:9 never reads as a grey box inside black letterboxes
        float l = dot(f, vec3(0.2126, 0.7152, 0.0722));
        float hasLight = smoothstep(0.0, 0.08, l);
        f = mix(f, f * f * (3.0 - 2.0 * f), 0.28 * hasLight);
        f += (vec3(-0.008, 0.003, 0.012) * (1.0 - l) + vec3(0.020, 0.006, -0.018) * l) * hasLight;
        f = f * vec3(0.985, 0.975, 0.95) + vec3(0.020, 0.018, 0.024) * hasLight * (1.0 - f);
        // light leaks from the left and right edges, slowly drifting, brighter with the music, softly feathered at outer frame edges
        float t = filmTime;
        vec2 p1 = vec2(-0.04 + 0.05 * sin(t * 0.11), 0.30 + 0.22 * sin(t * 0.07 + 1.3));
        vec2 p2 = vec2(1.04 + 0.05 * sin(t * 0.09 + 2.0), 0.72 + 0.20 * sin(t * 0.06 + 4.1));
        vec2 k = vec2(aspect, 1.0) / max(aspect, 1.0);
        float b1 = exp(-pow(length((uvOut - p1) * k) / 0.38, 2.0)), b2 = exp(-pow(length((uvOut - p2) * k) / 0.34, 2.0));
        float edgeKeep = smoothstep(0.0, 0.05, uvOut.x) * smoothstep(0.0, 0.05, 1.0 - uvOut.x)
                       * smoothstep(0.0, 0.05, uvOut.y) * smoothstep(0.0, 0.05, 1.0 - uvOut.y);
        float breath = 0.14 + 0.86 * clamp(filmEnergy * 1.8, 0.0, 1.0);
        vec3 leak = (leakA * b1 + leakB * b2) * 0.28 * filmLeak * breath * edgeKeep;
        f = 1.0 - (1.0 - f) * (1.0 - clamp(leak, 0.0, 1.0));            // screen blend
        // vignette
        float d = length(c * vec2(1.0, 0.82));
        f *= mix(1.0, smoothstep(0.92, 0.22, d), 0.52 * filmVignette);
        // grain: about 1.6 px, new every 1/24 s of song time, strongest in the mid tones, quiet in pure black
        vec2 cell = floor(uvOut * filmRes / 1.6) + floor(filmTime * 24.0) * vec2(17.31, 9.73);
        float n = (fh(cell) + fh(cell + 0.5) - 1.0);
        float mids = 0.08 * hasLight + 2.6 * l * (1.0 - l);
        f += n * 0.052 * filmGrain * mids;
        // letterbox to 2.39:1 (filmBars 0..1 eases the bars in)
        float bar = filmBars * max(0.0, 1.0 - aspect / 2.39) * 0.5;
        float px = 1.0 / max(filmRes.y, 1.0);
        f *= smoothstep(bar - px, bar + px, uvOut.y) * smoothstep(bar - px, bar + px, 1.0 - uvOut.y);
        gl_FragColor.rgb = clamp(f, 0.0, 1.0);
      }
      if (alphaMode) {
        float lum = max(gl_FragColor.r, max(gl_FragColor.g, gl_FragColor.b));
        float a = clamp(max(baseTex.a, max(lum, smoothstep(0.012, 0.50, lum))), 0.0, 1.0);
        if (a < 0.004) {
          gl_FragColor = vec4(0.0);
        } else {
          gl_FragColor = vec4(min(gl_FragColor.rgb, vec3(a)), a);
        }
      }
    }`,
  });
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), filter);
  quad.frustumCulled = false;
  quadScene.add(quad);
  const size = new THREE.Vector2();
  const warmLeak = new THREE.Color(1.0, 0.5, 0.22);                 // leaks lean warm whatever the note colours

  return {
    render(options, bgHex, alphaMode, camera) {
      const wantBloom = !!(options.bloom && (options.bloomGain ?? 0.45) > 0);
      const wantFilm = !!options.film && !alphaMode && options.cinemaLook !== false;
      if (!wantBloom && !alphaMode && !wantFilm) {
        renderer.setClearColor(bgHex, 1);
        renderer.render(scene, camera);
        return;
      }
      renderer.getDrawingBufferSize(size);
      const w = Math.max(1, size.x), h = Math.max(1, size.y);
      if (source.width !== w || source.height !== h) {
        source.setSize(w, h);
        emission.setSize(Math.max(1, w >> 1), Math.max(1, h >> 1));
        levels.forEach((pair, i) => pair.forEach(t => t.setSize(Math.max(1, w >> (i + 1)), Math.max(1, h >> (i + 1)))));
      }
      const oldTarget = renderer.getRenderTarget();
      const oldTone = renderer.toneMapping;
      const oldBg = scene.background;
      const oldShadowAuto = renderer.shadowMap.autoUpdate;
      const hidden = [];
      try {
        renderer.toneMapping = THREE.NoToneMapping;
        renderer.setRenderTarget(source);
        if (alphaMode) renderer.setClearColor(0x000000, 0);
        else renderer.setClearColor(bgHex, 1);
        renderer.clear(true, true, false);
        renderer.render(scene, camera);

        if (wantBloom) {
          scene.traverse(obj => {
            if (obj.isMesh && !obj.userData.bloomSource) {
              hidden.push([obj, obj.material]);
              obj.material = blackMat;
            }
          });
          scene.background = darkCol;
          renderer.shadowMap.autoUpdate = false;
          renderer.setRenderTarget(emission);
          renderer.setClearColor(0x000000, 1);
          renderer.clear(true, true, false);
          renderer.render(scene, camera);
          for (const [obj, mat] of hidden) obj.material = mat;
          hidden.length = 0;
          scene.background = oldBg;
          renderer.shadowMap.autoUpdate = oldShadowAuto;

          quad.material = filter;
          let input = emission;
          for (const [a, b] of levels) {
            filter.uniforms.inputMap.value = input.texture;
            filter.uniforms.extract.value = input === emission;
            filter.uniforms.threshold.value = options.bloomThreshold ?? 0.85;
            filter.uniforms.stepSize.value.set((options.bloomRadius ?? 1.5) / a.width, 0);
            renderer.setRenderTarget(a);
            renderer.render(quadScene, quadCamera);
            filter.uniforms.inputMap.value = a.texture;
            filter.uniforms.extract.value = false;
            filter.uniforms.stepSize.value.set(0, (options.bloomRadius ?? 1.5) / a.height);
            renderer.setRenderTarget(b);
            renderer.render(quadScene, quadCamera);
            input = b;
          }
        }
        renderer.toneMapping = oldTone;
        renderer.setRenderTarget(oldTarget);
        renderer.setClearColor(0x000000, alphaMode ? 0 : 1);
        renderer.clear(true, true, false);
        quad.material = composite;
        composite.uniforms.gain.value = wantBloom ? (options.bloomGain ?? 0.38) : 0.0;
        composite.uniforms.alphaMode.value = !!alphaMode;
        const cu = composite.uniforms;
        cu.film.value = wantFilm;
        if (wantFilm) {
          cu.filmTime.value = options.filmTime ?? 0; cu.filmEnergy.value = options.filmEnergy ?? 0;
          cu.filmGrain.value = options.filmGrain ?? 1; cu.filmVignette.value = options.filmVignette ?? 1;
          cu.filmLeak.value = options.filmLeak ?? 1; cu.filmHalation.value = wantBloom ? (options.filmHalation ?? 1) : 0;
          cu.filmBars.value = options.filmBars ?? 0; cu.filmRes.value.set(w, h);
          resolveThemeEnds(options, cu.leakA.value, cu.leakB.value, options.filmTime ?? 0);
          cu.leakA.value.lerp(warmLeak, 0.35);
          cu.leakB.value.lerp(warmLeak, 0.35);
        }
        renderer.render(quadScene, quadCamera);
      } finally {
        for (const [obj, mat] of hidden) obj.material = mat;
        scene.background = oldBg;
        renderer.shadowMap.autoUpdate = oldShadowAuto;
        renderer.toneMapping = oldTone;
        renderer.setRenderTarget(oldTarget);
      }
    },
    dispose() {
      source.dispose(); emission.dispose();
      levels.forEach(p => p.forEach(t => t.dispose()));
      quad.geometry.dispose(); filter.dispose(); composite.dispose(); blackMat.dispose();
    },
  };
}

export async function createStageEngine(container, opts = {}) {
  const renderer = new THREE.WebGLRenderer({
    antialias: true,
    alpha: true,
    preserveDrawingBuffer: true,
    powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  let lowPower = false, liveLow = false;   // setLowPower below; liveLow = low power and no video being exported
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;   // PCF (not PCFSoft) so the shadow softness slider (shadow.radius) works
  container.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  const envRig = createStudioEnvironment(renderer);
  scene.environment = envRig.texture;
  scene.environmentIntensity = 0.56;

  // 3-Point Cinema Lighting Rig
  const hemi = new THREE.HemisphereLight(0x9bb7df, 0x261d17, 0.55);
  scene.add(hemi);

  const keyLight = new THREE.SpotLight(0xffdeb4, 2.8, 4.5, 0.72, 0.68, 1.4);
  keyLight.position.set(-0.32, 1.35, 0.36);
  keyLight.target.position.set(0, 0, -0.08);
  keyLight.castShadow = true;
  keyLight.shadow.mapSize.set(2048, 2048);
  keyLight.shadow.camera.near = 0.25;
  keyLight.shadow.camera.far = 3.2;
  keyLight.shadow.bias = -0.00025;
  keyLight.shadow.normalBias = 0.003;
  scene.add(keyLight, keyLight.target);

  const rimLight = new THREE.DirectionalLight(0x7cb0ff, 1.10);
  rimLight.position.set(0.85, 0.72, -0.55);
  scene.add(rimLight);

  const fillLight = new THREE.DirectionalLight(0xdce7ff, 0.42);
  fillLight.position.set(0.0, 0.65, 0.95);
  scene.add(fillLight);

  // studio light controls (user 2026-11-23): shadow darkness/softness/off, key light direction and height, each light's level
  let lighting = { ...LIGHT_DEFAULTS };
  function placeKeyLight() {
    const az = THREE.MathUtils.degToRad(lighting.angle), el = THREE.MathUtils.degToRad(lighting.height), r = 1.456;
    const t = keyLight.target.position;
    keyLight.position.set(t.x + r * Math.cos(el) * Math.sin(az), t.y + r * Math.sin(el), t.z + r * Math.cos(el) * Math.cos(az));
    keyLight.castShadow = lighting.shadow > 0;
    keyLight.shadow.intensity = lighting.shadow;
    keyLight.shadow.radius = 1 + lighting.soft * 5;
    keyLight.shadow.blurSamples = 8 + Math.round(lighting.soft * 12);
  }

  const camera = new THREE.PerspectiveCamera(36, 16 / 9, 0.01, 20);
  const overhead = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 20);
  let overheadView = false;
  const bloom = createStageBloom(renderer, scene);

  // Stage Floor & Piano Case
  const stageFloor = createStageFloor();
  scene.add(stageFloor);
  const pianoCaseGroup = buildPianoCaseGroup();
  scene.add(pianoCaseGroup);

  // Load 88-Key Physical Layout (workshop v2)
  // A portable comparison can supply local blob URLs for the same studio assets.
  const assetURL = opts.assetURL ?? (url => url);
  const layout = await fetch(assetURL('../hand-workshop/keyboard-layout-v2.json')).then(r => r.json());
  const keysGroup = new THREE.Group();
  keysGroup.add(pianoCaseGroup.getObjectByName('key-felt'));
  scene.add(keysGroup);
  const keyboardWidth = Math.max(...layout.keys.map(k => k.restPositionM[0] + k.geometry.sizeM[0]/2))
    - Math.min(...layout.keys.map(k => k.restPositionM[0] - k.geometry.sizeM[0]/2));

  const whiteMat = new THREE.MeshPhysicalMaterial({
    color: 0xf1ede4, roughness: 0.18, metalness: 0.0,
    clearcoat: 0.85, clearcoatRoughness: 0.10, envMapIntensity: 1.1,
  });
  const blackMat = new THREE.MeshPhysicalMaterial({
    color: 0x121519, roughness: 0.24, metalness: 0.04,
    clearcoat: 0.65, clearcoatRoughness: 0.16, envMapIntensity: 1.35,
  });
  const pressedMat = new THREE.MeshPhysicalMaterial({
    color: 0xd8b272, roughness: 0.22, clearcoat: 0.75, clearcoatRoughness: 0.12,
  });
  const glowMats = NOTE_COLORS.map(c => new THREE.MeshStandardMaterial({
    color: c, emissive: c, emissiveIntensity: 1.25, roughness: 0.3,
  }));

  // the same key light that falls on the hands (keyEmitters in the skin shader) also falls on the piano around the pressed
  // key, so it reads as one light source (user, 2026-11-21: "it only lights the hands"). 0-4 left fingers, 5-9 right.
  const spillEmitters = Array.from({ length: 10 }, () => new THREE.Vector4(0, 0, 0, 0));
  const spillTints = Array.from({ length: 10 }, () => new THREE.Color());
  const spillPatched = new WeakSet();
  function addKeySpill(material, onKeys = false) {
    if (!material || spillPatched.has(material) || !(material.isMeshStandardMaterial || material.isMeshPhysicalMaterial)) return;
    spillPatched.add(material);
    const before = material.onBeforeCompile, prevKey = material.customProgramCacheKey.bind(material);
    material.customProgramCacheKey = () => prevKey() + (onKeys ? '-key-spill-contact' : '-key-spill');
    material.onBeforeCompile = (shader, renderer) => {
      before?.call(material, shader, renderer);
      shader.uniforms.spillEmitters = { value: spillEmitters };
      shader.uniforms.spillTints = { value: spillTints };
      shader.fragmentShader = 'uniform vec4 spillEmitters[10];\nuniform vec3 spillTints[10];\n' +
        shader.fragmentShader.replace('#include <lights_fragment_begin>', `
          #include <lights_fragment_begin>
          for (int i = 0; i < 10; i++) {
            if (spillEmitters[i].w <= 0.0) continue;
            vec3 ray = (viewMatrix * vec4(spillEmitters[i].xyz, 1.0)).xyz - geometryPosition;
            float d = length(ray);
            float falloff = 1.0 - smoothstep(0.02, 0.13, d);
            IncidentLight spill;
            spill.visible = true;
            spill.direction = ray / max(d, .0001);
            spill.color = spillTints[i] * (spillEmitters[i].w * falloff * falloff);
            // diffuse only: a point source this close to glossy clear-coated keys drew a hard white specular dot
            // next to the fingertip (user report 2026-11-23); the coloured glow on the key and case stays
            reflectedLight.directDiffuse += saturate(dot(geometryNormal, spill.direction)) * spill.color * BRDF_Lambert(material.diffuseColor);
          }`);
      if (onKeys) {
        // Shade only the receiving key, including depressed and instanced keys.
        // A transparent plane just above the key cuts through fingertips during a press.
        shader.uniforms.handPools = { value: contactShadows };
        shader.fragmentShader = 'uniform vec4 handPools[2];\n' + shader.fragmentShader.replace('#include <opaque_fragment>', `
          vec3 contactWorld = (-vViewPosition - viewMatrix[3].xyz) * mat3(viewMatrix);
          float upward = smoothstep(.1, .85, dot(geometryNormal, viewMatrix[1].xyz));
          for (int h = 0; h < 2; h++) {
            vec4 pool = handPools[h];
            vec2 delta = (contactWorld.xz - pool.xy) * vec2(1., .8) * pool.z;
            float shade = (1. - smoothstep(0., 1., length(delta))) * pool.w * upward;
            outgoingLight -= shade * (outgoingLight - totalEmissiveRadiance);
          }
          #include <opaque_fragment>`);
      }
    };
    material.needsUpdate = true;
  }
  const lightKey = material => addKeySpill(material, true);
  for (const mat of [whiteMat, blackMat, pressedMat, ...glowMats]) lightKey(mat);
  pianoCaseGroup.traverse(o => { if (o.isMesh) [].concat(o.material).forEach(mat => addKeySpill(mat)); });

  const SPILL_GAIN = 0.8;              // the "key light" slider scales hands and piano together
  // skin gets 0.3 of the key's glow: at full strength it burnt the thumb-index web white whenever the thumb's key was
  // down (the web faces the key, within 3 cm). Fingertips still pick up the key colour; the keys and case keep their glow.
  const SKIN_GLOW = 0.3;

  // contact shadow: a soft dark pool on the keys under each hand. The key light's own shadow is faint under the studio
  // environment light, so this is what reads as "the shadow under the hands" (user 2026-11-23). It darkens as the palm
  // nears the keys and slides away from the key light (direction/height sliders).
  const contactShadows = ['L', 'R'].map(() => new THREE.Vector4(0, 0, 0, 0));
  let contactY = null;
  const palmPos = new THREE.Vector3(), tipPos = new THREE.Vector3();
  function placeContactShadows(show) {
    if (contactY === null) {   // top of the white keys, measured once from a white key mesh
      const white = Object.values(keyMesh).find(k => k.isWhite);
      contactY = white ? new THREE.Box3().setFromObject(white.mesh).max.y + .0004 : .02;
    }
    const strength = lighting.contact * (lighting.shadowOn === false ? 0 : 1);
    ['L', 'R'].forEach((s, n) => {
      const m = contactShadows[n], side = activeRig?.keyLights?.[s];
      if (!show || !side || strength <= 0) { m.w = 0; return; }
      palmPos.set(0, 0, 0);
      for (const tip of side.tips) palmPos.add(tipPos.copy(tip.offset).applyMatrix4(tip.bone.matrixWorld));
      palmPos.multiplyScalar(1 / side.tips.length);
      const lift = Math.max(0, palmPos.y - contactY);
      // the pool slides away from the light: further when the light is low
      const az = THREE.MathUtils.degToRad(lighting.angle), el = THREE.MathUtils.degToRad(Math.max(15, lighting.height));
      const slide = Math.min(.06, (lift + .02) / Math.tan(el));
      const spread = (.11 + lift * .9) * (0.85 + lighting.soft * .5);
      m.set(palmPos.x - Math.sin(az) * slide, palmPos.z + .018 - Math.cos(az) * slide, 2 / spread,
            THREE.MathUtils.clamp(strength * .55 * (1 - lift / .12), 0, .9));
    });
  }
  const keyFinishes = createKeyFinishes(layout, renderer);
  for (const mat of [whiteMat,blackMat]) keyFinishes.shade(mat);
  for (const mat of [pressedMat,...glowMats]) keyFinishes.shade(mat,true);
  const keyMesh = {};
  const keyMetaByPitch = new Map();
  const keyRayMeshes = [];
  const keyLabelGeos = [];
  const KEY_ATLAS_COLS = 22;
  const KEY_CELL_W = 92;
  const KEY_CELL_H = 128;
  const KEY_ATLAS_W = 2048;
  const KEY_ATLAS_H = 512;
  const keyAtlasScale = renderer.capabilities.maxTextureSize >= 4096 ? 2 : 1;
  const keyLabelCanvas = document.createElement('canvas');
  keyLabelCanvas.width = KEY_ATLAS_W * keyAtlasScale;
  keyLabelCanvas.height = KEY_ATLAS_H * keyAtlasScale;
  const keyLabelCtx = keyLabelCanvas.getContext('2d');
  const keyLabelTex = new THREE.CanvasTexture(keyLabelCanvas);
  keyLabelTex.colorSpace = THREE.SRGBColorSpace;
  keyLabelTex.anisotropy = 4;
  const keyLabelMat = new THREE.MeshBasicMaterial({
    map: keyLabelTex,
    transparent: true,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
    toneMapped: false,
  });
  let barY = 0.013;
  for (const b of layout.bodyColliders || []) {
    barY = Math.max(barY, b.positionM[1] + b.sizeM[1] / 2 + 0.004);
  }
  for (const k of layout.keys) {
    const pivot = new THREE.Group();
    pivot.position.set(...k.restPositionM).add(new THREE.Vector3(...k.motion.pivotLocalM));
    let geo;
    if (k.geometry.verticesLocalM) {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(k.geometry.verticesLocalM.flat(), 3));
      g.setIndex(k.geometry.faces.flatMap(([a, b, c, d]) => [a, b, c, a, c, d]));
      geo = g.toNonIndexed();
      geo.computeVertexNormals();
    } else {
      geo = new THREE.BoxGeometry(...k.geometry.sizeM);
    }
    if (k.white) {
      const vertices = geo.getAttribute('position'), colors = [];
      for (let i = 0; i < vertices.count; i++) {
        const depth = vertices.getZ(i) / k.geometry.sizeM[2] + .5;
        const value = .70 + .30 * THREE.MathUtils.clamp(depth * 1.7, 0, 1);
        colors.push(value, value, value);
      }
      geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    }
    keyFinishes.mapGeometry(geo,k);
    const baseMat = k.white ? whiteMat : blackMat;
    const m = new THREE.Mesh(geo, baseMat);
    m.position.set(...k.motion.pivotLocalM).multiplyScalar(-1);
    m.castShadow = m.receiveShadow = true;
    pivot.add(m);
    const pitchNum = Number(String(k.id).replace(/^Key/, ''));
    let labelMesh = null;
    if (Number.isInteger(pitchNum) && pitchNum >= 21 && pitchNum <= 108) {
      const idx = pitchNum - 21;
      const col = idx % KEY_ATLAS_COLS;
      const row = Math.floor(idx / KEY_ATLAS_COLS);
      const u0 = (col * KEY_CELL_W + 1) / KEY_ATLAS_W;
      const u1 = ((col + 1) * KEY_CELL_W - 1) / KEY_ATLAS_W;
      const v0 = 1 - ((row + 1) * KEY_CELL_H - 1) / KEY_ATLAS_H;
      const v1 = 1 - (row * KEY_CELL_H + 1) / KEY_ATLAS_H;
      const lw = k.geometry.sizeM[0] * (k.white ? 0.88 : 0.90);
      const lh = k.white ? 0.034 : 0.022;
      const lGeo = new THREE.PlaneGeometry(lw, lh).rotateX(-Math.PI / 2);
      const uvAttr = lGeo.attributes.uv;
      for (let vi = 0; vi < uvAttr.count; vi++) {
        const u = uvAttr.getX(vi), v = uvAttr.getY(vi);
        uvAttr.setXY(vi, u0 + u * (u1 - u0), v0 + v * (v1 - v0));
      }
      uvAttr.needsUpdate = true;
      keyLabelGeos.push(lGeo);
      const cx = -k.motion.pivotLocalM[0];
      const topY = -k.motion.pivotLocalM[1] + k.geometry.sizeM[1] * 0.5 + 0.00035;
      const frontZ = -k.motion.pivotLocalM[2] + k.geometry.sizeM[2] * 0.5;
      labelMesh = new THREE.Mesh(lGeo, keyLabelMat);
      labelMesh.position.set(cx, topY, frontZ - (k.white ? 0.023 : 0.016));
      labelMesh.renderOrder = 3;
      labelMesh.visible = false;
      pivot.add(labelMesh);
    }
    keysGroup.add(pivot);
    const entry = {
      id: k.id,
      pivot,
      mesh: m,
      base: baseMat,
      litMaterial: (() => { const lm = pressedMat.clone(); lightKey(lm); keyFinishes.shade(lm,true); return lm; })(),
      labelMesh,
      isWhite: !!k.white,
      pitch: Number.isInteger(pitchNum) ? pitchNum : null,
      x: k.restPositionM[0],
      w: k.white ? 0.019 : 0.011,
      maxAngle: k.motion?.maxAngleRad || (k.white ? 0.06 : 0.075),
      pressed: false,
      pressLevel: 0,
    };
    keyMesh[k.id] = entry;
    if (Number.isInteger(pitchNum)) {
      m.userData.pitch = pitchNum;
      keyMetaByPitch.set(pitchNum, entry);
      keyRayMeshes.push(m);
    }
  }

  // Opaque matte keybed seal below keysGroup so custom/chroma backdrops never bleed through inter-key gaps.
  const keybedBacker = new THREE.Mesh(
    new THREE.BoxGeometry(1.220, 0.008, 0.146),
    new THREE.MeshStandardMaterial({ color: 0x050608, roughness: 0.92, metalness: 0.04 }),
  );
  keybedBacker.position.set(0, -0.022, -0.075);
  keybedBacker.receiveShadow = true;
  keybedBacker.name = 'keybed-backer';
  keysGroup.add(keybedBacker);

  const keyModels = createKeyModels(layout, keysGroup, keyMesh, lightKey);
  let lastKeyLabelSig = '';
  function setKeyLabels({ mode = 'off', format = 'sharp', keycaps = null, helperNotes = false } = {}) {
    const kcEntries = keycaps instanceof Map ? [...keycaps.entries()].sort((a, b) => a[0] - b[0]) : [];
    const sig = `${mode}|${format}|${helperNotes ? 1 : 0}|${kcEntries.map(([p, v]) => `${p}:${v.label}:${v.hand}`).join(',')}`;
    if (sig === lastKeyLabelSig) return;
    lastKeyLabelSig = sig;
    keyLabelCtx.setTransform(1, 0, 0, 1, 0, 0);
    keyLabelCtx.clearRect(0, 0, keyLabelCanvas.width, keyLabelCanvas.height);
    keyLabelCtx.setTransform(keyAtlasScale, 0, 0, keyAtlasScale, 0, 0);
    keyLabelCtx.textAlign = 'center';
    keyLabelCtx.textBaseline = 'middle';
    keyLabelCtx.lineJoin = 'round';
    keyLabelCtx.lineCap = 'round';
    const roundRect = (ctx, x, y, w, h, r) => {
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
      else ctx.rect(x, y, w, h);
    };
    for (const entry of keyMetaByPitch.values()) {
      const pitch = entry.pitch;
      if (pitch == null || pitch < 21 || pitch > 108 || !entry.labelMesh) continue;
      const cap = keycaps instanceof Map ? keycaps.get(pitch) : null;
      const showNote = mode === 'all' || (mode === 'white' && entry.isWhite) || (mode === 'c' && pitch % 12 === 0) || (helperNotes && Boolean(cap));
      entry.labelMesh.visible = Boolean(showNote || cap);
      if (!entry.labelMesh.visible) continue;
      const idx = pitch - 21;
      const col = idx % KEY_ATLAS_COLS;
      const row = Math.floor(idx / KEY_ATLAS_COLS);
      const cx = col * KEY_CELL_W + KEY_CELL_W * 0.5;
      const cyTop = row * KEY_CELL_H;

      if (cap?.label) {
        const boxW = entry.isWhite ? 62 : 70;
        const boxH = showNote ? 42 : 52;
        const by = cyTop + (showNote ? 18 : 38);
        roundRect(keyLabelCtx, cx - boxW * 0.5, by, boxW, boxH, 11);
        if (entry.isWhite) {
          keyLabelCtx.fillStyle = 'rgba(18, 24, 34, 0.90)';
          keyLabelCtx.fill();
          keyLabelCtx.lineWidth = 3.5;
          keyLabelCtx.strokeStyle = cap.hand === 'L' ? '#5ec2ff' : '#f0c674';
          keyLabelCtx.stroke();
          keyLabelCtx.fillStyle = '#fff8e8';
        } else {
          keyLabelCtx.fillStyle = cap.hand === 'L' ? '#6fd0ff' : '#f2c777';
          keyLabelCtx.fill();
          keyLabelCtx.fillStyle = '#11161f';
        }
        const kSz = cap.label.length > 2 ? 22 : 28;
        keyLabelCtx.font = `700 ${kSz}px "Segoe UI", "Inter", system-ui, sans-serif`;
        keyLabelCtx.fillText(cap.label, cx, by + boxH * 0.52);
      }

      if (showNote) {
        const text = formatNoteName(pitch, format);
        const isC = pitch % 12 === 0;
        const ny = cyTop + (cap?.label ? 92 : 66);
        const fSz = entry.isWhite ? (text.length >= 4 ? 22 : 26) : (text.length >= 4 ? 21 : 24);
        keyLabelCtx.font = `700 ${fSz}px "Segoe UI", "Inter", system-ui, sans-serif`;
        if (entry.isWhite) {
          keyLabelCtx.strokeStyle = 'rgba(255, 255, 255, 0.85)';
          keyLabelCtx.lineWidth = 4;
          keyLabelCtx.strokeText(text, cx, ny);
          keyLabelCtx.fillStyle = isC ? '#9c5a10' : '#18202c';
          keyLabelCtx.fillText(text, cx, ny);
        } else {
          keyLabelCtx.strokeStyle = 'rgba(6, 10, 16, 0.92)';
          keyLabelCtx.lineWidth = 5;
          keyLabelCtx.strokeText(text, cx, ny);
          keyLabelCtx.fillStyle = '#f8f5ef';
          keyLabelCtx.fillText(text, cx, ny);
        }
      }
    }
    keyLabelTex.needsUpdate = true;
    needsDraw = true;
    draw();
  }

  // Falling Notes & Live/Song Unified VFX Engine
  const vfxRoot = new THREE.Group();
  scene.add(vfxRoot);
  const NOTE_LINE = -0.15;
  const fallingNotes = createFallingNotes(vfxRoot, keyMesh, NOTE_LINE, barY);
  // Note lane length (m) from the strike line to where the picture's height `top` (1 = top edge, centre column) meets
  // the lane: flat on the keys, or standing up at the strike line when upright. A fixed 0.572 m lane ended at 31-72 %
  // of a 9:16 frame (user 2026-11-24); this keeps the notes starting at the same place in the picture in any view.
  let laneNow = 0.572;
  function laneReach(top = 1, upright = false) {
    // the camera that draws the picture: the overhead view ('top') is orthographic, so a ray through the picture's
    // top edge is built by unprojecting it, which fits both kinds
    const cam = overheadView ? overhead : camera;
    cam.updateMatrixWorld();
    const pos = new THREE.Vector3(0, 2 * top - 1, -1).unproject(cam);
    const dir = new THREE.Vector3(0, 2 * top - 1, 1).unproject(cam).sub(pos);
    const MAX = 3.0, MIN = 0.12;
    const hit = upright ? (NOTE_LINE - pos.z) / dir.z : (barY - pos.y) / dir.y;
    if (!(hit > 0) || !Number.isFinite(hit)) return MAX;   // the edge looks away from the lane (above the horizon)
    const reach = upright ? pos.y + dir.y * hit - barY : NOTE_LINE - (pos.z + dir.z * hit);
    return Math.min(MAX, Math.max(MIN, reach));
  }

  // Live Note State (rendered through fallingNotes.updateLive for full studio VFX parity)
  const liveActive = new Map();
  const liveReleased = [];
  let strikeIndex = 0;
  let livePedalDown = false;
  let liveClock = 0;

  // Rig Management (Blender v7 / v8 Hands)
  // Soft forearm-end fade so wide angles and 9:16 safe-zone framing never display stark severed forearm stumps.
  const forearmFade = {
    wrists: [new THREE.Vector3(0, 0, 10), new THREE.Vector3(0, 0, 10)],
    dirs: [new THREE.Vector4(0, 0, 1, 0), new THREE.Vector4(0, 0, 1, 0)],
    bg: new THREE.Color(0x000000),
    mode: { value: 0 },   // 0 = off (chroma key), 1 = blend to solid backdrop, 2 = IGN dither (transparent/image/floor)
  };
  const fadePatched = new WeakSet();
  function addForearmFade(material, sideIdx = -1) {
    if (!material || fadePatched.has(material)) return;
    fadePatched.add(material);
    const before = material.onBeforeCompile;
    const prevKey = material.customProgramCacheKey ? material.customProgramCacheKey.bind(material) : () => '';
    material.customProgramCacheKey = () => prevKey() + `-arm-fade-${sideIdx}`;
    material.onBeforeCompile = (shader, r) => {
      before?.call(material, shader, r);
      if (!shader.fragmentShader.includes('#include <opaque_fragment>')) return;
      shader.uniforms.uArmWrists = { value: forearmFade.wrists };
      shader.uniforms.uArmDirs = { value: forearmFade.dirs };
      shader.uniforms.uArmFadeBg = { value: forearmFade.bg };
      shader.uniforms.uArmFadeMode = forearmFade.mode;
      const pickArm = sideIdx >= 0
        ? `afLen = uArmDirs[${sideIdx}].w; afAlong = dot(afWorld - uArmWrists[${sideIdx}], uArmDirs[${sideIdx}].xyz);`
        : `vec3 afD0 = afWorld - uArmWrists[0]; vec3 afD1 = afWorld - uArmWrists[1];
           if (dot(afD0, afD0) <= dot(afD1, afD1)) { afLen = uArmDirs[0].w; afAlong = dot(afD0, uArmDirs[0].xyz); }
           else { afLen = uArmDirs[1].w; afAlong = dot(afD1, uArmDirs[1].xyz); }`;
      shader.fragmentShader = 'uniform vec3 uArmWrists[2];\nuniform vec4 uArmDirs[2];\nuniform vec3 uArmFadeBg;\nuniform float uArmFadeMode;\n' +
        shader.fragmentShader.replace('#include <opaque_fragment>', `
          if (uArmFadeMode > 0.5) {
            vec3 afWorld = (-vViewPosition - viewMatrix[3].xyz) * mat3(viewMatrix);
            float afLen = 0.0, afAlong = 0.0;
            ${pickArm}
            if (afLen > 0.01) {
              float afFade = smoothstep(afLen * 0.36, afLen * 0.94, afAlong);
              if (afFade > 0.001) {
                if (uArmFadeMode > 1.5) {
                  float afIgn = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
                  if (afFade >= afIgn) discard;
                } else {
                  outgoingLight = mix(outgoingLight, uArmFadeBg, afFade);
                }
              }
            }
          }
          #include <opaque_fragment>`);
    };
    material.needsUpdate = true;
  }
  const fadeTmp = new THREE.Vector3();
  function updateForearmFade() {
    const sides = ['L', 'R'];
    for (let i = 0; i < 2; i++) {
      const fb = activeRig?.fadeBones?.[sides[i]];
      if (!fb || !activeRig?.model.visible) { forearmFade.dirs[i].w = 0; continue; }
      fb.wrist.getWorldPosition(forearmFade.wrists[i]);
      fb.arm.getWorldPosition(fadeTmp);
      fadeTmp.sub(forearmFade.wrists[i]);
      const d = fadeTmp.length();
      if (d > 1e-4) fadeTmp.divideScalar(d); else fadeTmp.set(0, 0, 1);
      forearmFade.dirs[i].set(fadeTmp.x, fadeTmp.y, fadeTmp.z, fb.len);
    }
    if (layers.alphaBg || backdrop?.isTexture) {
      forearmFade.mode.value = 2;
    } else {
      const col = backdrop?.isColor ? backdrop : moodBgColor;
      const hex = col.getHex();
      if (hex === 0x00b140 || hex === 0x00ff00 || hex === 0x0047bb) forearmFade.mode.value = 0;
      else if (layers.pianoCase) forearmFade.mode.value = 2;
      else { forearmFade.bg.copy(col); forearmFade.mode.value = 1; }
    }
  }
  const rigCache = new Map();
  let activeRig = null;
  async function loadRig(variant) {
    const version = 'v8';
    const ASSET = `../hand-workshop/blender-v8/hands-${variant}`;
    const [gltf, rig] = await Promise.all([
      new GLTFLoader().loadAsync(assetURL(ASSET + '.glb')),
      fetch(assetURL(ASSET + '.rig.json')).then(r => r.json()),
    ]);
    const model = gltf.scene;
    const bones = {};
    const restQ = {};
    model.traverse(o => {
      if (o.isBone) { bones[o.name] = o; restQ[o.name] = o.quaternion.clone(); }
      if (o.isMesh) {
        o.castShadow = true;
        o.receiveShadow = true;
        o.frustumCulled = false;
        if (o.material) o.material.envMapIntensity = 0.62;
      }
    });
    const updateCorrectives = await setupCorrectives(THREE, model, rig, bones, restQ, new URL(ASSET + '.glb', location.href), false, assetURL);
    const keyLights = {};
    const fadeBones = {};
    for (const [side, spec] of Object.entries(rig.surfaceCorrectives.hands)) {
      const skin = model.getObjectByName(spec.meshName);
      const material = skin.material;
      const hs = rig.hands[side];
      const wristBone = bones[hs.wrist], armBone = bones[hs.forearm];
      let armLen = 0.20;
      if (skin.isSkinnedMesh && wristBone && armBone) {
        const invBind = skin.bindMatrix.clone().invert();
        const biW = skin.skeleton.bones.indexOf(wristBone);
        const biA = skin.skeleton.bones.indexOf(armBone);
        if (biW >= 0 && biA >= 0) {
          const wOrg = new THREE.Vector3().setFromMatrixPosition(invBind.clone().multiply(skin.skeleton.boneInverses[biW].clone().invert()));
          const aOrg = new THREE.Vector3().setFromMatrixPosition(invBind.clone().multiply(skin.skeleton.boneInverses[biA].clone().invert()));
          const dir = aOrg.clone().sub(wOrg);
          if (dir.lengthSq() > 1e-6) {
            dir.normalize();
            const pos = skin.geometry.attributes.position;
            let maxP = 0;
            const vp = new THREE.Vector3();
            for (let i = 0; i < pos.count; i++) {
              vp.fromBufferAttribute(pos, i).sub(wOrg);
              const pr = vp.dot(dir);
              if (pr > maxP) maxP = pr;
            }
            if (maxP > 0.08) armLen = maxP;
          }
        }
      }
      if (wristBone && armBone) fadeBones[side] = { wrist: wristBone, arm: armBone, len: armLen };
      const emitters = Array.from({length:5}, () => new THREE.Vector4(0,0,0,0));
      const colors = Array.from({length:5}, () => new THREE.Color());
      const tips = Object.values(rig.hands[side].fingers).map(f => ({
        bone:bones[f.jointNames.at(-1)], offset:new THREE.Vector3(...f.padOffsetDistalLocal),
      }));
      keyLights[side] = {emitters, colors, tips};
      const wrinkleShader = material.onBeforeCompile;
      const previousKey = material.customProgramCacheKey();
      material.customProgramCacheKey = () => previousKey + '-key-bounce';
      material.onBeforeCompile = shader => {
        wrinkleShader(shader);
        shader.uniforms.keyEmitters = {value:emitters};
        shader.uniforms.keyTints = {value:colors};
        shader.fragmentShader = 'uniform vec4 keyEmitters[5];\nuniform vec3 keyTints[5];\n' +
          shader.fragmentShader.replace('#include <lights_fragment_begin>', `
            #include <lights_fragment_begin>
            for (int i = 0; i < 5; i++) {
              if (keyEmitters[i].w <= 0.0) continue;
              vec3 ray = (viewMatrix * vec4(keyEmitters[i].xyz,1.0)).xyz - geometryPosition;
              float d = length(ray);
              float falloff = 1.0 - smoothstep(0.026, 0.090, d);
              IncidentLight bounce;
              bounce.visible = true;
              bounce.direction = ray / max(d,.0001);
              bounce.color = keyTints[i] * (keyEmitters[i].w * falloff * falloff);
              RE_Direct(bounce, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight);
            }`);
      };
      addForearmFade(material, side === 'L' ? 0 : 1);
    }
    const helper = new THREE.SkeletonHelper(model);
    helper.visible = false;
    helper.material.depthTest = false;
    const appearance = createHandAppearance(model, rig, mat => { addKeySpill(mat); addForearmFade(mat, -1); });
    const idleAxes = {};
    for (const side of ['L', 'R']) {
      const hs = rig.hands?.[side];
      if (!hs) continue;
      idleAxes[side] = {
        wrist: hs.wristFlexAxisLocal ? new THREE.Vector3(...hs.wristFlexAxisLocal).normalize() : null,
        mcp: ['2', '3', '4', '5'].map(f => hs.fingers?.[f]?.flexAxesLocal?.[0] ? new THREE.Vector3(...hs.fingers[f].flexAxesLocal[0]).normalize() : null),
      };
    }
    return { version, variant, model, bones, helper, updateCorrectives, keyLights, appearance, idleAxes, fadeBones };
  }
  const wantedRig = () => naturalRigForStyle(layers.handStyle);
  async function showRig() {
    let variant, next;
    do {
      variant = wantedRig();
      if (!rigCache.has(variant)) {
        rigCache.set(variant, loadRig(variant).catch(error => {
          rigCache.delete(variant);
          throw error;
        }));
      }
      next = await rigCache.get(variant);
    } while (variant !== wantedRig());
    if (activeRig !== next) {
      if (activeRig) scene.remove(activeRig.model, activeRig.helper);
      activeRig = next;
      if (motion?.rootTranslationM) next.model.position.set(...motion.rootTranslationM);
      scene.add(next.model, next.helper);
    }
    return next;
  }

  // Mutable Studio State
  let motion = null;
  let songTime = 0;
  let needsDraw = true;
  // backdrop: null = the lighting mood's colour; a THREE.Color (green/blue screen, custom) or a THREE.Texture (image)
  let backdrop = null;
  let bgImageLum = 0;
  let rawBgImg = null;
  let rawBgUrl = null;
  let bgAdjust = { brightness: 0.55, blur: 4, saturation: 0.85, tintStrength: 0.25, tintColor: '#0a101a' };
  function renderBackdropImage() {
    if (!rawBgImg) return;
    const nw = rawBgImg.naturalWidth || rawBgImg.width || 1280;
    const nh = rawBgImg.naturalHeight || rawBgImg.height || 720;
    const scale = Math.min(1, 1920 / Math.max(nw, nh, 1));
    const w = Math.max(2, Math.round(nw * scale));
    const h = Math.max(2, Math.round(nh * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#050608';
    ctx.fillRect(0, 0, w, h);
    const bright = Math.max(0, Number(bgAdjust.brightness ?? 0.55));
    const sat = Math.max(0, Number(bgAdjust.saturation ?? 0.85));
    const blur = Math.max(0, Number(bgAdjust.blur ?? 4));
    const pad = Math.ceil(blur * 2);
    ctx.save();
    ctx.filter = `brightness(${bright}) saturate(${sat}) blur(${blur}px)`;
    ctx.drawImage(rawBgImg, -pad, -pad, w + pad * 2, h + pad * 2);
    ctx.restore();
    const tint = Math.max(0, Math.min(1, Number(bgAdjust.tintStrength ?? 0)));
    if (tint > 0) {
      ctx.save();
      ctx.globalAlpha = tint;
      ctx.fillStyle = bgAdjust.tintColor || '#0a101a';
      ctx.fillRect(0, 0, w, h);
      ctx.restore();
    }
    if (backdrop?.isTexture) backdrop.dispose();
    // Estimate average backdrop luminance (sRGB 0..1) so bright photos switch note bars to NormalBlending instead of washing out white.
    try {
      const probe = document.createElement('canvas');
      probe.width = probe.height = 16;
      const pctx = probe.getContext('2d', { willReadFrequently: true });
      pctx.drawImage(canvas, 0, 0, 16, 16);
      const data = pctx.getImageData(0, 0, 16, 16).data;
      let sum = 0;
      for (let i = 0; i < data.length; i += 4) sum += (0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]) / 255;
      bgImageLum = sum / (16 * 16);
    } catch { bgImageLum = 0; }
    backdrop = new THREE.CanvasTexture(canvas);
    backdrop.colorSpace = THREE.SRGBColorSpace;
    backdrop.needsUpdate = true;
    updateVisibility();
    applyBakedAt(songTime);
    needsDraw = true;
    draw();
  }
  let moodId = 'concert-noir';
  let moodBgColor = new THREE.Color(LIGHTING_MOODS[moodId].bg);
  let fxOptions = presetOptions('cinema');
  const layers = {
    hands: true,
    handStyle: 'natural4', keyFinish: 'classic',
    pianoCase: false,
    keys: true,
    fallingNotes: true,
    alphaBg: false,
    skeleton: false,
    handUnderGlow: true,
    handLightGain: 1,
    cinemaLook: true,          // the film look; layer passes on a green screen turn it off
  };
  const camState = {
    target: new THREE.Vector3(...CAMERA_PRESETS.concert45.target),
    distance: CAMERA_PRESETS.concert45.distance,
    yaw: CAMERA_PRESETS.concert45.yaw,
    pitch: CAMERA_PRESETS.concert45.pitch,
    fov: CAMERA_PRESETS.concert45.fov,
  };

  // Alpha & Light-Backdrop Blend Guard for Additive VFX Materials
  function isLightBackdrop() {
    if (layers.alphaBg) return false;
    if (backdrop?.isColor) return (0.2126 * backdrop.r + 0.7152 * backdrop.g + 0.0722 * backdrop.b) > 0.16;
    if (backdrop?.isTexture) return bgImageLum > 0.52;
    return false;
  }
  const originalBlendProps = new WeakMap();
  function syncBlendModeForAlpha(isAlpha) {
    const lightBg = !isAlpha && isLightBackdrop();
    const visit = obj => {
      if (!obj.isMesh && !obj.isPoints) return;
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const mat of mats) {
        if (!mat) continue;
        if (!originalBlendProps.has(mat) && mat.blending === THREE.AdditiveBlending) {
          originalBlendProps.set(mat, {
            blending: mat.blending,
            blendSrc: mat.blendSrc,
            blendDst: mat.blendDst,
            blendEquation: mat.blendEquation,
            blendSrcAlpha: mat.blendSrcAlpha,
            blendDstAlpha: mat.blendDstAlpha,
          });
        }
        const orig = originalBlendProps.get(mat);
        if (!orig) continue;
        if (isAlpha) {
          if (mat.blending !== THREE.CustomBlending) {
            mat.blending = THREE.CustomBlending;
            mat.blendSrc = THREE.SrcAlphaFactor;
            mat.blendDst = THREE.OneFactor;
            mat.blendEquation = THREE.AddEquation;
            mat.blendSrcAlpha = THREE.ZeroFactor;
            mat.blendDstAlpha = THREE.OneFactor;
          }
        } else if (lightBg && mat.userData?.isNoteBar) {
          if (mat.blending !== THREE.NormalBlending) {
            mat.blending = THREE.NormalBlending;
            mat.blendSrc = THREE.SrcAlphaFactor;
            mat.blendDst = THREE.OneMinusSrcAlphaFactor;
            mat.blendEquation = THREE.AddEquation;
            mat.blendSrcAlpha = THREE.OneFactor;
            mat.blendDstAlpha = THREE.OneMinusSrcAlphaFactor;
          }
        } else if (mat.blending !== orig.blending) {
          mat.blending = orig.blending;
          mat.blendSrc = orig.blendSrc;
          mat.blendDst = orig.blendDst;
          mat.blendEquation = orig.blendEquation;
          mat.blendSrcAlpha = orig.blendSrcAlpha;
          mat.blendDstAlpha = orig.blendDstAlpha;
        }
      }
    };
    vfxRoot.traverse(visit);
  }

  function applyMoodState() {
    const m = LIGHTING_MOODS[moodId] || LIGHTING_MOODS['concert-noir'];
    moodBgColor.set(m.bg);
    keyLight.color.setHex(m.keyColor);
    keyLight.intensity = m.keyIntensity * lighting.key;
    rimLight.color.setHex(m.rimColor);
    rimLight.intensity = m.rimIntensity * lighting.rim;
    fillLight.color.setHex(m.fillColor);
    fillLight.intensity = m.fillIntensity * lighting.fill;
    hemi.color.setHex(m.hemiSky);
    hemi.groundColor.setHex(m.hemiGround);
    hemi.intensity = m.hemiIntensity * lighting.ambient;
    placeKeyLight();
    scene.environmentIntensity = m.envIntensity * (fxOptions.reflectionGain ?? 1);
    whiteMat.color.setHex(moodId === 'recital' ? 0x82868a : 0xf1ede4);
    if (whiteMat.vertexColors !== (moodId === 'recital')) {
      whiteMat.vertexColors = moodId === 'recital';
      whiteMat.needsUpdate = true;
    }
    // dark felt behind the keys (user 2026-11-27: the red strip read as a red edge on the piano)
    keysGroup.getObjectByName('key-felt').material.color.setHex(moodId === 'recital' ? 0x1c1918 : 0x161314);
    whiteMat.roughness = moodId === 'recital' ? .48 : .18;
    whiteMat.clearcoat = moodId === 'recital' ? .20 : .85;
  }

  function applyCamera() {
    const { target, distance, yaw, pitch, fov } = camState;
    camera.position.set(
      target.x + distance * Math.sin(yaw) * Math.cos(pitch),
      target.y + distance * Math.sin(pitch),
      target.z + distance * Math.cos(yaw) * Math.cos(pitch)
    );
    camera.lookAt(target);
    if (Math.abs(camera.fov - fov) > 0.01) {
      camera.fov = fov;
      camera.updateProjectionMatrix();
    }
    if (overheadView) {
      const p = CAMERA_PRESETS.top;
      const height = keyboardWidth / camera.aspect * distance / p.distance
        * Math.tan(THREE.MathUtils.degToRad(fov/2)) / Math.tan(THREE.MathUtils.degToRad(p.fov/2));
      overhead.top = height/2;
      overhead.bottom = -height/2;
      overhead.right = height * camera.aspect/2;
      overhead.left = -overhead.right;
      overhead.updateProjectionMatrix();
      overhead.position.copy(camera.position);
      overhead.quaternion.copy(camera.quaternion);
      overhead.position.z += -.15 - .205 * height - p.target[2];
    }
  }

  // Orbit + Pan + Zoom Interaction (plus optional direct 3D key picking in live mode)
  const cv = renderer.domElement;
  const raycaster = new THREE.Raycaster();
  const rayNdc = new THREE.Vector2();
  let liveKeyPointer = null;
  const liveKeyDrags = new Map();
  function pickKeyPitch(clientX, clientY) {
    if (!layers.keys || !keyRayMeshes.length) return null;
    const rect = cv.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    rayNdc.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    rayNdc.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(rayNdc, overheadView ? overhead : camera);
    const hits = raycaster.intersectObjects(keyRayMeshes, false);
    const p = hits.length ? hits[0].object.userData?.pitch : null;
    return Number.isInteger(p) ? p : null;
  }
  function setLiveKeyPointer(handlers) {
    if (liveKeyPointer && liveKeyDrags.size) {
      for (const [pid, pitch] of liveKeyDrags) {
        if (pitch != null) liveKeyPointer.onNoteOff?.(pid, pitch);
      }
      liveKeyDrags.clear();
    }
    liveKeyPointer = handlers || null;
    if (!liveKeyPointer) cv.style.cursor = 'grab';
  }
  let drag = null;
  cv.style.cursor = 'grab';
  cv.onpointerdown = e => {
    if (liveKeyPointer && e.button === 0 && !e.shiftKey && !e.altKey && !e.ctrlKey && !e.metaKey) {
      const pitch = pickKeyPitch(e.clientX, e.clientY);
      if (pitch != null) {
        liveKeyDrags.set(e.pointerId, pitch);
        try { cv.setPointerCapture(e.pointerId); } catch {}
        liveKeyPointer.onNoteOn?.(e.pointerId, pitch);
        return;
      }
    }
    if (e.button === 1) e.preventDefault();
    drag = { x: e.clientX, y: e.clientY, pan: e.shiftKey || e.button === 1 || e.button === 2 };
    cv.style.cursor = 'grabbing';
    try { cv.setPointerCapture(e.pointerId); } catch {}
  };
  cv.onpointerup = cv.onpointercancel = e => {
    if (liveKeyDrags.has(e.pointerId)) {
      const prev = liveKeyDrags.get(e.pointerId);
      liveKeyDrags.delete(e.pointerId);
      if (prev != null) liveKeyPointer?.onNoteOff?.(e.pointerId, prev);
      return;
    }
    drag = null;
    cv.style.cursor = liveKeyPointer && pickKeyPitch(e.clientX, e.clientY) != null ? 'pointer' : 'grab';
  };
  cv.ondblclick = e => {
    if (liveKeyPointer && pickKeyPitch(e.clientX, e.clientY) != null) return;
    opts.onCameraReset?.();
  };
  cv.oncontextmenu = e => e.preventDefault();
  cv.onpointermove = e => {
    if (liveKeyDrags.has(e.pointerId)) {
      const prev = liveKeyDrags.get(e.pointerId);
      const next = pickKeyPitch(e.clientX, e.clientY);
      if (next !== prev) {
        if (prev != null) liveKeyPointer?.onNoteOff?.(e.pointerId, prev);
        if (next != null) liveKeyPointer?.onNoteOn?.(e.pointerId, next);
        liveKeyDrags.set(e.pointerId, next);
      }
      return;
    }
    if (!drag) {
      cv.style.cursor = liveKeyPointer && pickKeyPitch(e.clientX, e.clientY) != null ? 'pointer' : 'grab';
      return;
    }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (drag.pan) {
      const scale = camState.distance * 0.0014;
      const cy = Math.cos(camState.yaw), sy = Math.sin(camState.yaw);
      camState.target.x = THREE.MathUtils.clamp(camState.target.x + (-dx * cy - dy * sy) * scale, -0.75, 0.75);
      camState.target.z = THREE.MathUtils.clamp(camState.target.z + (dx * sy - dy * cy) * scale, -0.75, 0.45);
    } else {
      overheadView = false;   // orbiting out of orthographic top view unlocks 3D perspective
      camState.yaw = THREE.MathUtils.clamp(camState.yaw - dx * 0.006, -Math.PI, Math.PI);
      camState.pitch = THREE.MathUtils.clamp(camState.pitch + dy * 0.006, -0.15, 1.54);
    }
    drag.x = e.clientX;
    drag.y = e.clientY;
    needsDraw = true;
    opts.onCameraChange?.(getCameraState(), true);
  };
  cv.addEventListener('wheel', e => {
    e.preventDefault();
    camState.distance = THREE.MathUtils.clamp(camState.distance * Math.exp(e.deltaY * 0.001), 0.16, 5.0);
    needsDraw = true;
    opts.onCameraChange?.(getCameraState(), true);
  }, { passive: false });

  window.addEventListener('piano-vfx-video-ready', () => { needsDraw = true; });

  function updateVisibility() {
    if (activeRig) {
      activeRig.model.visible = Boolean(layers.hands && motion?.hands);
      if (activeRig.model.visible) activeRig.appearance.set(activeRig.variant === 'v8' ? layers.handStyle : 'natural');
      activeRig.helper.visible = Boolean(layers.hands && motion?.hands && layers.skeleton);
    }
    pianoCaseGroup.visible = layers.pianoCase;
    keysGroup.visible = layers.keys;
    stageFloor.visible = !layers.alphaBg && layers.pianoCase;
    vfxRoot.visible = layers.fallingNotes;
    scene.background = layers.alphaBg ? null : (backdrop || moodBgColor);
    syncBlendModeForAlpha(layers.alphaBg);
  }

  const padPosition = new THREE.Vector3();
  const keyWhite = new THREE.Color(0xffffff);
  const idleBlend = { L: 0, R: 0 };
  const idleQuat = new THREE.Quaternion();
  const idleRollAxis = new THREE.Vector3(0, 0, 1);
  let idleClock = 0;
  let idleBusy = { L: [], R: [] };
  const prefersReducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  function handIsFreeAt(side, t) {
    for (const [a, b] of idleBusy[side]) {
      if (t >= a && t <= b) return false;
      if (a > t) break;
    }
    return true;
  }
  function idleWave(t, phase) {
    const phi = 2 * Math.PI * (t - phase) / 4.4;
    return 0.72 * Math.sin(phi) + 0.28 * Math.sin(2 * phi - 0.9);
  }
  function idleBreathEnabled() {
    return Boolean(!exportSize && motion?.hands && activeRig?.model.visible && layers.hands && layers.songNotes !== false && !prefersReducedMotion());
  }
  function applyIdleBreathOverlay(pose) {
    let applied = false;
    for (const s of ['L', 'R']) {
      const w = idleBlend[s] * idleBlend[s] * (3 - 2 * idleBlend[s]);
      if (w <= 1e-4) continue;
      applied = true;
      const names = motion.hands[s].bones;
      const phase = s === 'L' ? 0 : 0.48;
      const sign = s === 'L' ? 1 : -1;
      const b = idleWave(idleClock, phase);
      const lift = 0.5 * (1 + b); // [0, 1] so paused breathing never dips fingertips below baked clearance
      const root = activeRig.bones[names[0]];
      root.position.set(
        pose[s].t[0] + w * 0.0014 * Math.sin(2 * Math.PI * (idleClock - 0.3 * phase) / 11.3),
        pose[s].t[1] + w * 0.0038 * lift,
        pose[s].t[2] + w * 0.0018 * lift,
      );
      root.quaternion.set(pose[s].q[0], pose[s].q[1], pose[s].q[2], pose[s].q[3]);
      idleQuat.setFromAxisAngle(idleRollAxis, w * sign * 0.8 * Math.PI / 180 * b);
      root.quaternion.premultiply(idleQuat);
      const axes = activeRig.idleAxes?.[s];
      if (axes?.wrist && names[1]) {
        const wb = activeRig.bones[names[1]];
        wb.quaternion.set(pose[s].q[4], pose[s].q[5], pose[s].q[6], pose[s].q[7]);
        idleQuat.setFromAxisAngle(axes.wrist, w * 1.4 * Math.PI / 180 * b);
        wb.quaternion.multiply(idleQuat);
      }
      if (axes?.mcp) {
        for (let f = 0; f < 4; f++) {
          const bi = 2 + (f + 1) * 3; // MCP of fingers 2..5
          const axis = axes.mcp[f];
          if (!axis || !names[bi]) continue;
          const fb = idleWave(idleClock, phase + 0.11 * f);
          const bone = activeRig.bones[names[bi]];
          bone.quaternion.set(pose[s].q[4 * bi], pose[s].q[4 * bi + 1], pose[s].q[4 * bi + 2], pose[s].q[4 * bi + 3]);
          idleQuat.setFromAxisAngle(axis, w * 1.6 * Math.PI / 180 * fb);
          bone.quaternion.multiply(idleQuat);
        }
      }
    }
    if (!applied) return false;
    activeRig.updateCorrectives();
    activeRig.model.updateMatrixWorld(true);
    placeContactShadows(true);
    needsDraw = true;
    return true;
  }
  function stepIdleBreath(dt) {
    if (!idleBreathEnabled()) {
      const wasActive = idleBlend.L > 1e-4 || idleBlend.R > 1e-4;
      idleBlend.L = idleBlend.R = 0;
      if (wasActive && motion) applyBakedAt(songTime);
      return wasActive;
    }
    let any = false;
    const rate = dt / 0.75;
    for (const s of ['L', 'R']) {
      const target = handIsFreeAt(s, songTime) ? 1 : 0;
      idleBlend[s] = target > idleBlend[s] ? Math.min(1, idleBlend[s] + rate) : Math.max(0, idleBlend[s] - rate * 2);
      if (idleBlend[s] > 1e-4) any = true;
    }
    if (!any) return false;
    idleClock += dt;
    return applyIdleBreathOverlay(sampleMotion(motion, songTime, opts.fingerLead));
  }
  function applyBakedAt(t) {
    songTime = t;
    needsDraw = true;
    const useSong = Boolean(motion && layers.songNotes !== false);
    const pose = motion ? sampleMotion(motion, t, opts.fingerLead) : null;
    if (useSong && activeRig && motion.hands) {
      for (const s of ['L', 'R']) {
        const names = motion.hands[s].bones;
        activeRig.bones[names[0]].position.set(...pose[s].t);
        names.forEach((name, b) => {
          activeRig.bones[name].quaternion.set(
            pose[s].q[4 * b], pose[s].q[4 * b + 1], pose[s].q[4 * b + 2], pose[s].q[4 * b + 3]
          );
        });
      }
      activeRig.updateCorrectives();
      activeRig.appearance.sample(motion, t);
      activeRig.model.updateMatrixWorld(true);
    }
    placeContactShadows(useSong && activeRig?.model.visible && motion?.hands);
    const sampledFx = sampleEffectTimeline(fxOptions, t);
    glowMats[5].emissive.set(sampledFx.left);
    glowMats[6].emissive.set(sampledFx.right);
    glowMats[5].color.copy(glowMats[5].emissive);
    glowMats[6].color.copy(glowMats[6].emissive);

    let lit = {};
    laneNow = laneReach(sampledFx.laneTop ?? 1, !!sampledFx.upright);
    const laneFx = { ...sampledFx, laneLength: laneNow, lightBackdrop: isLightBackdrop() };
    if (useSong) {
      lit = fallingNotes.update(t, layers.fallingNotes, laneFx);
    } else {
      liveClock = performance.now() / 1000;
      const liveItems = [...liveActive.values(), ...liveReleased.slice().reverse()];
      lit = fallingNotes.updateLive(liveClock, layers.fallingNotes, laneFx, liveItems);
      for (const item of liveActive.values()) item.keyRef.liveColor = item.color;
    }
    for (const [id, k] of Object.entries(keyMesh)) {
      const songAng = useSong ? (pose.keys[id] || 0) : 0;
      const liveBoost = k.pressLevel > 0.01 ? k.pressLevel * k.maxAngle : 0;
      const ang = Math.max(songAng, liveBoost);
      k.pivot.rotation.x = ang;
      const litId = lit[id] || 0;
      const kc = litId ? fallingNotes.keyColor(id) : null;
      if (sampledFx.highlightKeys === false) {
        k.mesh.material = k.base;
      } else if (ang > 1e-4 && k.pressLevel > 0.01) {
        k.litMaterial.color.copy(k.liveColor || new THREE.Color(sampledFx.right));
        k.litMaterial.emissive.copy(k.litMaterial.color);
        k.litMaterial.emissiveIntensity = 0.95 * (sampledFx.intensity ?? 0.9);
        k.mesh.material = k.litMaterial;
      } else if (ang > 1e-4 && kc) {
        k.litMaterial.color.copy(kc);
        k.litMaterial.emissive.copy(k.litMaterial.color);
        k.litMaterial.emissiveIntensity = 0.85 * (sampledFx.intensity ?? 0.8);
        k.mesh.material = k.litMaterial;
      } else if (ang > 1e-4) {
        k.mesh.material = litId ? glowMats[litId - 1] : pressedMat;
      } else {
        k.mesh.material = k.base;
      }
    }

    keyFinishes.sample(useSong ? t : liveClock);
    keyModels.sample(useSong ? t : liveClock,useSong ? motion : null);
    const active = [];
    if (activeRig) for (const side of Object.values(activeRig.keyLights)) {
      for (const light of side.emitters) light.w = 0;
    }
    for (const light of spillEmitters) light.w = 0;
    if (useSong) {
      for (const c of motion.contacts || []) {
        if (t < c.phases.press[0] || t > c.phases.release[1]) continue;
        active.push(`${c.hand}${c.finger}->${c.keyId}`);
        if (!layers.handUnderGlow || !layers.hands || !motion.hands || !activeRig) continue;
        const key = keyMesh[c.keyId], side = activeRig.keyLights[c.hand], i = c.finger-1;
        const depth = THREE.MathUtils.clamp((pose.keys[c.keyId] || 0)/key.maxAngle,0,1);
        const power = 13 * depth * (sampledFx.intensity ?? .8) * layers.handLightGain;
        if (power * SKIN_GLOW <= side.emitters[i].w) continue;
        const tip = side.tips[i];
        padPosition.copy(tip.offset).applyMatrix4(tip.bone.matrixWorld);
        const tint = lit[c.keyId] && fallingNotes.keyColor(c.keyId);
        if (tint) side.colors[i].copy(tint);
        else side.colors[i].set(c.hand === 'L' ? sampledFx.left : sampledFx.right);
        const color = side.colors[i];
        const peak = Math.max(color.r,color.g,color.b);
        if (peak > .001) color.multiplyScalar(1/Math.max(.2,peak)).lerp(keyWhite, .12);
        side.emitters[i].set(key.x-.008, .047, THREE.MathUtils.clamp(padPosition.z,-.14,-.005)-.014, power * SKIN_GLOW);
        const j = (c.hand === 'L' ? 0 : 5) + i;           // the same light on the keys and case, a little softer than on skin
        spillEmitters[j].copy(side.emitters[i]); spillEmitters[j].w = power * SPILL_GAIN;   // keys: full glow
        spillTints[j].copy(color);
      }
    } else if (layers.handUnderGlow && liveActive.size > 0) {
      let spillIdx = 0;
      for (const item of liveActive.values()) {
        if (spillIdx >= spillEmitters.length) break;
        const k = item.keyRef;
        const depth = THREE.MathUtils.clamp(k.pressLevel, 0, 1);
        const power = 13 * depth * (sampledFx.intensity ?? .8) * layers.handLightGain;
        if (power <= 0) continue;
        const color = spillTints[spillIdx].copy(item.color);
        const peak = Math.max(color.r, color.g, color.b);
        if (peak > .001) color.multiplyScalar(1 / Math.max(.2, peak)).lerp(keyWhite, .12);
        spillEmitters[spillIdx].set(k.x - .008, .047, -.055, power * SPILL_GAIN);
        spillIdx++;
      }
    }
    const pedalDown = (useSong && fallingNotes.sustainAt(t)) || livePedalDown;
    return { active, pedalDown };
  }

  function hasAmbientLiveVfx() {
    return Boolean(
      layers.fallingNotes && layers.songNotes === false && (
        fxOptions.nebula || fxOptions.stars || fxOptions.ambientRings || fxOptions.blackhole || fxOptions.stageLights || fxOptions.film ||
        fxOptions.flare || fxOptions.electric || fxOptions.flame || fxOptions.waterLight ||
        (fxOptions.saberStyle && fxOptions.saberStyle !== 'none') || fxOptions.saberMode === 'video'
      )
    );
  }

  function updateLiveGeometry(dt = 0) {
    liveClock = performance.now() / 1000;
    const maxTail = Math.max((fxOptions.fallSeconds ?? 2.6) * laneNow / 0.572, 3.0) + 0.6;   // a released live note rises the whole lane
    const hadLive = liveReleased.length > 0 || liveActive.size > 0;
    for (const item of liveActive.values()) {
      if (item.keyRef && dt > 0) item.keyRef.pressLevel = Math.min(1, item.keyRef.pressLevel + dt * 28);
    }
    for (let i = liveReleased.length - 1; i >= 0; i--) {
      const item = liveReleased[i];
      const sinceOff = Math.max(0, liveClock - item.off);
      if (sinceOff > maxTail) {
        if (!liveActive.has(item.pitch) && item.keyRef) item.keyRef.pressLevel = 0;
        liveReleased.splice(i, 1);
        continue;
      }
      if (item.keyRef && dt > 0 && !liveActive.has(item.pitch)) {
        item.keyRef.pressLevel = Math.max(0, item.keyRef.pressLevel - dt * 16);
      }
    }
    return hadLive;
  }

  function stepLiveVfx(dt) {
    const hasLive = updateLiveGeometry(dt);
    if (hasLive || hasAmbientLiveVfx()) {
      syncBlendModeForAlpha(layers.alphaBg);
      applyBakedAt(songTime);
      needsDraw = true;
      return true;
    }
    return false;
  }

  function triggerLiveNoteOn(pitch, velocity = 0.82) {
    const keyRef = keyMetaByPitch.get(pitch);
    if (!keyRef) return;
    if (liveActive.has(pitch)) triggerLiveNoteOff(pitch);
    liveClock = performance.now() / 1000;
    const idx = strikeIndex++;
    keyModels.strike(pitch,liveClock,velocity);
    const item = {
      pitch,
      keyId: keyRef.id,
      keyRef,
      x: keyRef.x,
      w: keyRef.w,
      on: liveClock,
      off: liveClock,
      released: false,
      velocity,
      handIndex: pitch < 60 ? 0 : 1,
      index: idx,
      noteHue: ((Math.sin(idx * 91.7 + pitch * 12.9) * 43758.5453) % 1 + 1) % 1,
      color: new THREE.Color(pitch < 60 ? fxOptions.left : fxOptions.right),
    };
    keyRef.liveColor = item.color;
    keyRef.pressLevel = 1.0;
    liveActive.set(pitch, item);
    syncBlendModeForAlpha(layers.alphaBg);
    applyBakedAt(songTime);
    needsDraw = true;
  }

  function triggerLiveNoteOff(pitch) {
    const item = liveActive.get(pitch);
    if (!item) return;
    liveClock = performance.now() / 1000;
    item.released = true;
    item.off = liveClock;
    liveActive.delete(pitch);
    liveReleased.push(item);
    needsDraw = true;
  }

  function draw() {
    applyCamera();
    // a camera moved without a seek (drag, preset): the note lane follows it
    const sfx = sampleEffectTimeline(fxOptions, songTime);
    if (Math.abs(laneReach(sfx.laneTop ?? 1, !!sfx.upright) - laneNow) > 1e-3) applyBakedAt(songTime);
    updateVisibility();
    updateForearmFade();
    updateLiveGeometry(0);
    const sampledFx = sampleEffectTimeline(fxOptions, songTime);
    bloom.render(
      { ...sampledFx, bloom: Boolean(layers.fallingNotes && sampledFx.bloom) && !liveLow,
        filmTime: (motion && layers.songNotes !== false) ? songTime : liveClock, filmEnergy: fallingNotes.cameraEnergy(), cinemaLook: layers.cinemaLook },
      backdrop?.isColor ? backdrop : moodBgColor,
      layers.alphaBg,
      overheadView ? overhead : camera
    );
    needsDraw = false;
  }

  async function loadMotion(m) {
    motion = m;
    idleBlend.L = idleBlend.R = 0;
    idleBusy = { L: [], R: [] };
    for (const c of m?.contacts || []) {
      const s = c.hand;
      if (s !== 'L' && s !== 'R' || !c.phases?.press || !c.phases?.release) continue;
      idleBusy[s].push([c.phases.press[0] - 0.05, c.phases.release[1] + 0.05]);
    }
    for (const s of ['L', 'R']) idleBusy[s].sort((a, b) => a[0] - b[0]);
    const rig = await showRig();
    if (m.hands && m.rootTranslationM) {
      rig.model.position.set(...m.rootTranslationM);
      for (const s of ['L', 'R']) {
        if (m.hands[s].bones.some(b => !rig.bones[b])) {
          throw Error(`Bone missing in hands-${rig.version}.glb`);
        }
      }
    }
    fallingNotes.load(m);
    updateVisibility();
    const info = applyBakedAt(m.t0 || 0);
    draw();
    return { rigVersion: rig.version, hasHands: Boolean(m.hands), info };
  }

  function setBackdrop(spec) {
    if (backdrop?.isTexture && !(spec?.image && rawBgUrl === spec.image && rawBgImg)) backdrop.dispose();
    if (!spec?.image) { backdrop = null; bgImageLum = 0; }
    if (spec?.color) {
      rawBgUrl = null;
      rawBgImg = null;
      backdrop = new THREE.Color(spec.color);
    } else if (spec?.image) {
      bgAdjust = { ...bgAdjust, ...(spec.adjust || {}) };
      if (rawBgUrl === spec.image && rawBgImg) {
        renderBackdropImage();
        return;
      }
      if (backdrop?.isTexture) backdrop.dispose();
      backdrop = null;
      const targetUrl = spec.image;
      rawBgUrl = targetUrl;
      rawBgImg = null;
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        if (rawBgUrl !== targetUrl) return;
        rawBgImg = img;
        renderBackdropImage();
      };
      img.src = targetUrl;
    } else {
      rawBgUrl = null;
      rawBgImg = null;
    }
    updateVisibility();
    applyBakedAt(songTime);
    needsDraw = true;
    draw();
  }
  function setLayerState(patch) {
    if (patch.keyFinish && patch.keyFinish !== layers.keyFinish) {
      keyFinishes.set(patch.keyFinish);
      keyModels.set(patch.keyFinish);
    }
    Object.assign(layers, patch);
    if (motion?.hands && activeRig && activeRig.variant !== wantedRig()) {
      return showRig().then(() => {
        updateVisibility();
        applyBakedAt(songTime);
        draw();
      });
    }
    updateVisibility();
    applyBakedAt(songTime);
    draw();
  }

  function setCameraPreset(presetId) {
    const p = CAMERA_PRESETS[presetId];
    if (!p) return;
    overheadView = presetId === 'top';
    camState.target.set(...p.target);
    camState.distance = presetId==='grand' ? Math.max(p.distance,2.60/camera.aspect) : p.distance;
    camState.yaw = p.yaw;
    camState.pitch = p.pitch;
    camState.fov = p.fov;
    needsDraw = true;
    draw();
    opts.onCameraChange?.(getCameraState(), false);
  }

  function setCameraState(patch, redraw = true) {    // redraw false: the caller draws this frame anyway (auto camera)
    let changed = false;
    const eps = 1e-6;
    if (patch.overhead !== undefined && overheadView !== !!patch.overhead) { overheadView = !!patch.overhead; changed = true; }
    if (patch.target) {
      if (Math.abs(camState.target.x - patch.target[0]) > eps || Math.abs(camState.target.y - patch.target[1]) > eps || Math.abs(camState.target.z - patch.target[2]) > eps) {
        camState.target.set(...patch.target); changed = true;
      }
    }
    if (patch.panX !== undefined && Math.abs(camState.target.x - patch.panX) > eps) { camState.target.x = patch.panX; changed = true; }
    if (patch.panZ !== undefined && Math.abs(camState.target.z - patch.panZ) > eps) { camState.target.z = patch.panZ; changed = true; }
    if (patch.distance !== undefined && Math.abs(camState.distance - patch.distance) > eps) { camState.distance = patch.distance; changed = true; }
    if (patch.yaw !== undefined && Math.abs(camState.yaw - patch.yaw) > eps) { camState.yaw = patch.yaw; changed = true; }
    if (patch.pitch !== undefined && Math.abs(camState.pitch - patch.pitch) > eps) { camState.pitch = patch.pitch; changed = true; }
    if (patch.fov !== undefined && Math.abs(camState.fov - patch.fov) > eps) { camState.fov = patch.fov; changed = true; }
    if (changed) needsDraw = true;
    if (redraw && changed) draw();
    return changed;
  }

  function getCameraState() {
    return {
      target: camState.target.toArray(),
      panX: camState.target.x,
      panZ: camState.target.z,
      distance: camState.distance,
      yaw: camState.yaw,
      pitch: camState.pitch,
      fov: camState.fov,
      overhead: overheadView,
    };
  }

  // while a video is exported the picture is drawn at the export size (1920x1080, 3840x2160...), whatever the window does
  let exportSize = null;
  // low power (slower PCs): the live picture at 1 pixel per CSS pixel, a smaller shadow map and no glow pass. A video
  // being exported is always drawn at full quality.
  function applyQuality() {
    const low = liveLow = lowPower && !exportSize;
    renderer.setPixelRatio(exportSize || low ? 1 : Math.min(window.devicePixelRatio || 1, 2));
    const map = low ? 1024 : 2048;
    if (keyLight.shadow.mapSize.x !== map) { keyLight.shadow.mapSize.set(map, map); keyLight.shadow.map?.dispose(); keyLight.shadow.map = null; }
  }
  function setLowPower(on) { lowPower = !!on; applyQuality(); needsDraw = true; draw(); }
  function setExportSize(size) {
    exportSize = size && size.w >= 2 && size.h >= 2 ? { w: Math.round(size.w), h: Math.round(size.h) } : null;
    applyQuality();
    if (exportSize) {
      if (idleBlend.L > 0 || idleBlend.R > 0) {
        idleBlend.L = idleBlend.R = 0;
        if (motion) applyBakedAt(songTime);
      }
      renderer.setSize(exportSize.w, exportSize.h, false);
      camera.aspect = exportSize.w / exportSize.h;
      camera.updateProjectionMatrix();
    }
    needsDraw = true;
    draw();
  }
  function resize(w, h) {
    if (w < 2 || h < 2 || exportSize) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    needsDraw = true;
    draw();
  }

  // Video Recorder (WebM)
  let mediaRecorder = null;
  let recordedChunks = [];
  function startRecording(fps = 60, audioStream = null) {
    // the piano sound can ride along in the same file (audioStream: a MediaStream from the sound output)
    const stream = new MediaStream([...cv.captureStream(fps).getVideoTracks(), ...(audioStream?.getAudioTracks() || [])]);
    const withAudio = stream.getAudioTracks().length > 0;
    // MP4 (H.264 + AAC) first: it opens in every editor and phone; WebM only where the browser cannot make MP4
    const mime = (withAudio ? ['video/mp4;codecs=avc1.640033,mp4a.40.2', 'video/mp4;codecs=avc1.42E01E,mp4a.40.2'] : ['video/mp4;codecs=avc1.640033', 'video/mp4;codecs=avc1.42E01E'])
      .concat(withAudio ? ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus'] : [])
      .concat(['video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']).find(m => MediaRecorder.isTypeSupported(m)) || 'video/webm';
    // bitrate by picture size and frame rate (~0.13 bit per pixel per frame: 1080p60 16 Mbit/s, 4K60 65 Mbit/s)
    const bits = Math.round(Math.min(80e6, Math.max(8e6, cv.width * cv.height * fps * 0.13)));
    recordedChunks = [];
    mediaRecorder = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: bits });
    mediaRecorder.ondataavailable = e => { if (e.data && e.data.size > 0) recordedChunks.push(e.data); };
    mediaRecorder.start(200);
    return mime;
  }
  function stopRecording() {
    return new Promise((resolve, reject) => {
      if (!mediaRecorder) return reject(Error('ยังไม่ได้เริ่มอัดวิดีโอ'));
      mediaRecorder.onstop = () => {
        const blob = new Blob(recordedChunks, { type: mediaRecorder.mimeType || 'video/webm' });
        mediaRecorder = null;
        recordedChunks = [];
        resolve(blob);
      };
      mediaRecorder.stop();
    });
  }

  applyMoodState();
  updateVisibility();

  return {
    canvas: cv,
    loadMotion,
    seek(t, dt = 0) {
      const prevTime = songTime;
      let keepIdle = false;
      if ((idleBlend.L > 1e-4 || idleBlend.R > 1e-4) && idleBreathEnabled()) {
        const next = decayIdleResumeBlend(idleBlend, dt, prevTime, t, {
          exporting: Boolean(exportSize),
          freeL: handIsFreeAt('L', t),
          freeR: handIsFreeAt('R', t),
        });
        idleBlend.L = next.L;
        idleBlend.R = next.R;
        keepIdle = next.active;
        if (keepIdle) idleClock += dt;
      } else {
        idleBlend.L = idleBlend.R = 0;
      }
      if (dt > 0) updateLiveGeometry(dt);
      const info = applyBakedAt(t);
      if (keepIdle && motion) applyIdleBreathOverlay(sampleMotion(motion, t, opts.fingerLead));
      draw();
      return info;
    },
    tick(dt) {
      const liveDirty = stepLiveVfx(dt);
      const idleDirty = stepIdleBreath(dt);
      if (needsDraw || liveDirty || idleDirty) draw();
    },
    draw,
    resize,
    setMood(id) {
      if (!LIGHTING_MOODS[id]) return;
      moodId = id;
      applyMoodState();
      updateVisibility();
      draw();
    },
    setLighting(next) {
      lighting = { ...LIGHT_DEFAULTS, ...lighting, ...next };
      applyMoodState();
      placeContactShadows(Boolean(motion?.hands && activeRig?.model.visible && layers.songNotes !== false));
      needsDraw = true;
      draw();
    },
    getLighting() { return { ...lighting }; },
    setExposure(val) {
      renderer.toneMappingExposure = THREE.MathUtils.clamp(Number(val) || 1.08, 0.4, 2.2);
      draw();
    },
    setEffects(next) {
      fxOptions = { ...fxOptions, ...next };
      applyMoodState();
      applyBakedAt(songTime);
      draw();
    },
    getEffects() { return { ...fxOptions }; },
    setLayers: setLayerState,
    setBackdrop,
    setExportSize,
    setLowPower,
    isLowPower: () => lowPower,
    keyX: id => keyMesh[id]?.x,
    // Compare the actual displayed poses, including sub-frame finger preparation.
    fingerPad(side, finger) {
      const tip = activeRig?.keyLights[side]?.tips[finger - 1];
      if (!tip) return null;
      const world = tip.offset.clone().applyMatrix4(tip.bone.matrixWorld);
      const projected = world.clone().project(overheadView ? overhead : camera);
      return { world: world.toArray(), x: (1 + projected.x) / 2, y: (1 - projected.y) / 2 };
    },
    getLayers() { return { ...layers }; },
    setCameraPreset,
    setCameraState,
    getCameraState,
    triggerLiveNoteOn,
    triggerLiveNoteOff,
    setLiveKeyPointer,
    setKeyLabels,
    setLivePedal(down) { livePedalDown = !!down; needsDraw = true; },
    exportPngDataUrl() {
      draw();
      return cv.toDataURL('image/png');
    },
    startRecording,
    stopRecording,
    dispose() {
      if (backdrop?.isTexture) backdrop.dispose();
      backdrop = null;
      rawBgImg = null;
      rawBgUrl = null;
      keybedBacker.geometry.dispose();
      keybedBacker.material.dispose();
      for (const pending of rigCache.values()) pending.then(rig => rig.appearance.dispose(), () => {});
      for (const g of keyLabelGeos) g.dispose();
      keyLabelMat.dispose();
      keyLabelTex.dispose();
      keyFinishes.dispose();
      keyModels.dispose();
      bloom.dispose();
      envRig.dispose();
      renderer.dispose();
    },
  };
}
