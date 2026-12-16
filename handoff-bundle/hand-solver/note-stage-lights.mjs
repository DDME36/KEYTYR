// Stage light beams (user 2026-11-27: "make it different and nicer than other apps").
// Six follow spots hang above the far end of the note lane and shine down onto the keys. Each one swings toward the
// notes played in its part of the keyboard, takes their colour and flares with how hard they were struck, then
// settles back to a warm haze when the music is quiet. Dust drifts in the beams, a pool of light lands on the keys and
// each lens throws a short horizontal streak. Everything is a pure function of song time, so scrubbing, the trial
// render and the frame-by-frame export all see the same picture.
import * as THREE from 'three';

const FIXTURES = 6;
const RISE = 0.44;          // fixture height above the keys (m)
const BACK = 0.64;          // fixture distance behind the key front (m)
const SPREAD = 0.075;       // beam radius where it meets the keys (m)
const WARM = new THREE.Color(1.0, 0.86, 0.66);
const KEYS_MID = 0.07;      // the strike line is the back of the keys; the light lands mid-key, toward the player

const BEAM_VS = `varying float vAlong; varying vec3 vWorld; varying vec3 vNormalW; varying float vAngle;
  void main(){
    vAlong = -position.y;                                   // 0 at the lens, 1 on the keys
    vAngle = atan(position.z, position.x);
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz; vNormalW = normalize(mat3(modelMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * w; }`;
const BEAM_FS = `uniform vec3 tint; uniform float power, clock, haze, seed; varying float vAlong; varying vec3 vWorld;
  varying vec3 vNormalW; varying float vAngle;
  float h31(vec3 p){ return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
  float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y); }
  void main(){
    vec3 view = normalize(cameraPosition - vWorld);
    float facing = abs(dot(normalize(vNormalW), view));      // the middle of the cone faces the camera: a soft core
    float core = pow(facing, 2.4);
    // the wide end near the keys faces the camera and read as a blurry blob (Studio, 2026-11-27): fade the lower half
    // out and let the pool on the keys show where the light lands
    float along = smoothstep(0.0, 0.05, vAlong) * mix(1.0, 0.5, vAlong) * (1.0 - smoothstep(0.42, 0.97, vAlong));
    float smoke = noise(vec2(vAlong * 5.0 - clock * 0.13, vAngle * 1.6 + seed)) * 0.6
                + noise(vec2(vAlong * 13.0 - clock * 0.31, vAngle * 3.1 - seed)) * 0.4;
    float body = core * along * (1.0 - haze * 0.55 + haze * 0.9 * smoke);
    // dust: sparse specks on a world grid drifting slowly down through the light
    vec3 g = vWorld * 140.0 + vec3(0.0, clock * 3.0, 0.0);
    vec3 cell = floor(g), f = fract(g) - 0.5;
    float speck = step(0.985, h31(cell + seed)) * smoothstep(0.26, 0.0, length(f));
    float twinkle = 0.55 + 0.45 * sin(clock * 3.0 + h31(cell) * 40.0);
    vec3 col = tint * power * (body * 1.05 + speck * twinkle * along * 1.6 * facing);
    gl_FragColor = vec4(col, 1.0);
    #include <colorspace_fragment> }`;
const POOL_FS = `uniform vec3 tint; uniform float power; varying vec2 vUv;
  void main(){ vec2 d = (vUv - 0.5) * 2.0; float r = length(d);
    float pool = exp(-r * r * 2.6) * (1.0 - smoothstep(0.85, 1.0, r));
    gl_FragColor = vec4(tint * power * pool * 0.34, 1.0);
    #include <colorspace_fragment> }`;
const LENS_VS = `uniform vec2 halfSize; varying vec2 vP;
  void main(){ vP = position.xy; vec4 mv = modelViewMatrix * vec4(0.0, 0.0, 0.0, 1.0); mv.xy += position.xy * halfSize;
    gl_Position = projectionMatrix * mv; }`;
const LENS_FS = `uniform vec3 tint; uniform float power; varying vec2 vP;
  void main(){ vec2 p = vP * vec2(4.0, 1.0);               // card is 4x wider than tall
    float r = length(p);
    float glow = exp(-r * r * 9.0) * 1.45 + exp(-r * 2.2) * 0.22;
    float streak = exp(-abs(vP.y) * 26.0) * exp(-abs(vP.x) * 2.4) * 0.72;  // anamorphic: a thin horizontal line
    gl_FragColor = vec4(mix(tint, vec3(1.0), 0.42) * power * (glow + streak), 1.0);
    #include <colorspace_fragment> }`;

export function createStageLights(group, line, height, left, right) {
  const root = new THREE.Group();
  group.add(root);
  const span = right - left;
  const cone = new THREE.CylinderGeometry(0.06, 1, 1, 40, 1, true).translate(0, -0.5, 0);   // lens at 0, keys at -1
  const add = (obj, order) => { obj.frustumCulled = false; obj.renderOrder = order; root.add(obj); return obj; };
  const shared = { transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false };

  const fixtures = Array.from({ length: FIXTURES }, (_, i) => {
    const home = left + span * (i + 0.5) / FIXTURES;
    const beamMat = new THREE.ShaderMaterial({ ...shared, side: THREE.DoubleSide, vertexShader: BEAM_VS, fragmentShader: BEAM_FS,
      uniforms: { tint: { value: new THREE.Color() }, power: { value: 0 }, clock: { value: 0 }, haze: { value: 1 }, seed: { value: i * 7.31 } } });
    const poolMat = new THREE.ShaderMaterial({ ...shared, fragmentShader: POOL_FS,
      vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      uniforms: { tint: { value: new THREE.Color() }, power: { value: 0 } } });
    const lensMat = new THREE.ShaderMaterial({ ...shared, vertexShader: LENS_VS, fragmentShader: LENS_FS,
      uniforms: { tint: { value: new THREE.Color() }, power: { value: 0 }, halfSize: { value: new THREE.Vector2(0.06, 0.015) } } });
    const beam = add(new THREE.Mesh(cone, beamMat), 3);
    const pool = add(new THREE.Mesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), poolMat), 3);
    const lens = add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), lensMat), 4);
    const source = new THREE.Vector3(home, height + RISE, line - BACK);
    lens.position.copy(source);
    return { home, source, beam, pool, lens, energy: 0, aim: home, tint: new THREE.Color() };
  });

  const zone = span / FIXTURES;
  const dir = new THREE.Vector3(), target = new THREE.Vector3(), down = new THREE.Vector3(0, -1, 0), mix = new THREE.Color();
  // how much a note at x lights fixture f: its own zone fully, the neighbours a little
  const reach = (f, x) => Math.exp(-(((x - f.home) / (zone * 0.75)) ** 2));

  return {
    reset() { for (const f of fixtures) { f.energy = 0; f.sumX = 0; f.weight = 0; f.tint.setRGB(0, 0, 0); } },
    // a note that sounds now or did recently (age from its strike, held while time <= holdEnd)
    note(event, time) {
      const age = time - event.on;
      if (age < 0) return;
      const held = time <= event.holdEnd ? 0.28 : 0;
      const e = (0.35 + 0.65 * (event.velocity ?? 0.7)) * (Math.exp(-age * 2.2) + held);
      if (e < 0.004) return;
      for (const f of fixtures) {
        const k = reach(f, event.x) * e;
        if (k < 0.002) continue;
        f.energy += k; f.sumX += event.x * k; f.weight += k;
        if (event.color) f.tint.r += event.color.r * k, f.tint.g += event.color.g * k, f.tint.b += event.color.b * k;
      }
    },
    flush(time, options) {
      root.visible = !!options.stageLights;
      if (!root.visible) return;
      const gain = options.beamGain ?? 1, follow = options.beamFollow ?? 0.6, haze = options.beamHaze ?? 1;
      const lane = Math.max(0.572, Math.min(2.2, options.laneLength ?? BACK / 0.94));
      const up = !!options.upright;
      // Keep fixtures anchored near the top edge in tall 9:16 frames and high overhead behind upright walls (never blinding the lens).
      const back = up ? Math.max(0.38, Math.min(0.92, lane * 0.48)) : Math.max(BACK, lane * 0.94);
      const rise = up ? Math.max(0.52, Math.min(1.45, lane * 0.96)) : RISE * (0.85 + 0.32 * Math.min(2.4, back / BACK));
      const scaleK = Math.sqrt(Math.max(1, back / BACK));
      const xSpread = up ? 1.0 : Math.min(1.22, 1 + 0.14 * Math.max(0, scaleK - 1));
      const midX = (left + right) * 0.5;
      for (const [i, f] of fixtures.entries()) {
        f.source.set(midX + (f.home - midX) * xSpread, height + rise, line - back);
        f.lens.position.copy(f.source);
        f.lens.material.uniforms.halfSize.value.set(0.06 * scaleK, 0.015 * scaleK);
        const lit = Math.min(1.1, f.energy);
        const sway = Math.sin(time * 0.23 + i * 1.7) * zone * 0.18;          // idle: a slow drift, never still
        const toward = f.weight > 0 ? f.sumX / f.weight - f.home : 0;
        const aim = f.home + sway + THREE.MathUtils.clamp(toward, -zone * 0.8, zone * 0.8) * follow * Math.min(1, lit * 1.5);
        target.set(aim, height, line + (up ? 0.015 : KEYS_MID));
        dir.subVectors(target, f.source);
        const length = dir.length();
        f.beam.position.copy(f.source);
        f.beam.quaternion.setFromUnitVectors(down, dir.normalize());
        const width = SPREAD * scaleK * (up ? 0.82 : 1.0) * (0.85 + 0.22 * Math.min(1, lit));
        f.beam.scale.set(width, length, width);
        f.pool.position.set(aim, height + 0.0015, line + KEYS_MID);
        f.pool.scale.set(width * 2.3, 1, width * 1.55);
        // colour: warm haze when quiet, the notes' own colour (kept bright) when they play
        mix.copy(WARM);
        if (f.energy > 0.01 && f.tint.r + f.tint.g + f.tint.b > 0) {
          const c = f.tint.clone().multiplyScalar(1 / f.energy), peak = Math.max(c.r, c.g, c.b, 1e-3);
          c.multiplyScalar(1 / peak);
          mix.lerp(c, Math.min(0.8, lit * 0.9));
        }
        const upAtten = up ? 0.72 : 1.0;
        const power = gain * upAtten * (0.20 + 0.82 * lit);
        const u = f.beam.material.uniforms;
        u.tint.value.copy(mix); u.power.value = power; u.clock.value = time; u.haze.value = haze;
        f.pool.material.uniforms.tint.value.copy(mix); f.pool.material.uniforms.power.value = power;
        f.lens.material.uniforms.tint.value.copy(mix); f.lens.material.uniforms.power.value = gain * upAtten * (0.30 + 0.78 * lit);
      }
    },
    fixtures,
  };
}

// self-check: quiet beams rest near their home; a loud note pulls its fixture toward it and lights it
{
  const g = new THREE.Group(), s = createStageLights(g, -0.15, 0.013, -0.6, 0.6);
  s.reset(); s.flush(0, { stageLights: true });
  const f0 = s.fixtures[0], quietPower = f0.beam.material.uniforms.power.value;
  console.assert(Math.abs(f0.beam.position.x - f0.home) < 1e-6 && quietPower > 0 && quietPower < 0.4, 'stage lights: idle haze');
  s.reset(); s.note({ on: 0, holdEnd: 0.4, x: f0.home + 0.06, velocity: 1, color: new THREE.Color(1, 0, 0) }, 0.05); s.flush(0.05, { stageLights: true });
  const u = f0.beam.material.uniforms;
  console.assert(u.power.value > quietPower * 3 && u.tint.value.r > u.tint.value.b, 'stage lights: a note lights and tints its beam');
  s.reset(); s.flush(0, { stageLights: false });
  console.assert(!g.children[0].visible, 'stage lights: off hides them');
}
