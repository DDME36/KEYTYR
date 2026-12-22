import {materials,textures,palettes} from './studio-catalog.mjs';
import {studioUniforms,studioFinish} from './studio-material.mjs';
import {labelAtlas,sampleClip} from './studio-media.mjs';
import * as THREE from 'three';
import { createNoteAtmosphere } from './note-atmosphere.mjs';
import { sampleEffectTimeline } from './effect-timeline.mjs';
import { createStrikeLine } from './strike-line.mjs?v=cinema-1';
import { createBlackHole } from './note-blackhole.mjs';
import { createStageLights } from './note-stage-lights.mjs';
import { createCurveLayers, TRAIL_RELEASE_SECONDS, IMPACT_SECONDS } from './note-curves.mjs?v=fx4';
import { createParticleLayers } from './note-particles.mjs?v=cinema-1';

export const NOTE_COLORS = [0xff5575, 0xffcb52, 0x88ef6e, 0x43b8ff, 0xca7bff, 0x369dff, 0xffb340];
const LOOKAHEAD = .572;   // m of lane that fallSeconds covers; options.laneLength (set by the stage from the camera) may run longer, at the same speed
const GLOW_MARGIN = .008;
function touchBrightness(options, velocity) {
  return options.velocity ? 1 - (options.velocityDepth ?? .6)*(1-Math.sqrt(velocity)) : 1;
}
// Shared envelope for live MIDI and baked playback.
function keyPulse(options, elapsed, release, strength) {
  const life = elapsed / Math.max(.01, options.flashLife ?? .32);
  const held = options.hold ? .36*(options.holdGain ?? 1)*(1-THREE.MathUtils.clamp(release/.14,0,1)) : 0;
  const pulse = life < 1 ? (1-life)**2 : 0;
  const energy = (pulse+held*(1-pulse))*strength;
  return {energy,flashEnergy:options.flare ? energy : held*strength};
}
const BAR_STYLES = {glow:0, flat:1, sketch:2, glass:3, gradient:4, outline:5};
const vertexShader = `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;
const DEFAULT_CUSTOM_STOPS = [
  { color: '#4caeff', pos: 0 },
  { color: '#b86bff', pos: 0.5 },
  { color: '#ffc681', pos: 1 },
];
const _hsl = { h: 0, s: 0, l: 0 };

function normalizeStops(raw) {
  const list = Array.isArray(raw) && raw.length >= 2 ? raw : DEFAULT_CUSTOM_STOPS;
  return list.slice(0, 5).map((s, i, arr) => ({
    color: /^#[0-9a-f]{6}$/i.test(s?.color || '') ? s.color : DEFAULT_CUSTOM_STOPS[Math.min(i, DEFAULT_CUSTOM_STOPS.length - 1)].color,
    pos: THREE.MathUtils.clamp(Number.isFinite(Number(s?.pos)) ? Number(s.pos) : i / Math.max(1, arr.length - 1), 0, 1),
  })).sort((a, b) => a.pos - b.pos);
}

function applyColorAdjust(col, hueDeg, satScale) {
  if (!hueDeg && (satScale === undefined || satScale === 1)) return col;
  col.getHSL(_hsl);
  const h = (((_hsl.h + hueDeg / 360) % 1) + 1) % 1;
  const s = THREE.MathUtils.clamp(_hsl.s * (satScale ?? 1), 0, 1);
  return col.setHSL(h, s, _hsl.l);
}

function sampleStopsJs(out, stops, len, t) {
  const x = THREE.MathUtils.clamp(t, 0, 1);
  if (len <= 0) return out;
  if (x <= stops[0].pos || len === 1) return out.copy(stops[0].col);
  for (let i = 1; i < len; i++) {
    if (x <= stops[i].pos || i === len - 1) {
      const a = stops[i - 1], b = stops[i], span = b.pos - a.pos;
      const f = span > 0.0001 ? THREE.MathUtils.clamp((x - a.pos) / span, 0, 1) : (x >= b.pos ? 1 : 0);
      return out.copy(a.col).lerp(b.col, f);
    }
  }
  return out.copy(stops[len - 1].col);
}

export function resolveThemeEnds(options, outL, outR, time = 0) {
  const theme = options?.theme;
  if (theme === 'custom-gradient') {
    const stops = normalizeStops(options.customStops);
    outL.set(stops[0].color);
    outR.set(stops[stops.length - 1].color);
  } else if (theme && palettes[theme]?.length) {
    const p = palettes[theme];
    outL.set(p[0]);
    outR.set(p[p.length - 1]);
  } else if (theme === 'rainbow' || theme === 'rainbow flow') {
    const shift = theme === 'rainbow flow' ? (time * 0.14) % 1 : 0;
    outL.setHSL((0.58 + shift) % 1, 0.9, 0.58);
    outR.setHSL((0.92 + shift) % 1, 0.9, 0.58);
  } else if (theme === 'random') {
    outL.set('#3dffd2');
    outR.set('#ff5ca8');
  } else {
    outL.set(options?.left || '#369dff');
    outR.set(options?.right || '#ffb340');
  }
  const hue = options?.colorHue || 0;
  const sat = options?.colorSat ?? 1;
  applyColorAdjust(outL, hue, sat);
  applyColorAdjust(outR, hue, sat);
}

// One draw per note. A closed rounded cuboid and a separate halo share the material.
// The shader expands in metres so a long note has the same edge radius as a short one.
function solidBarGeometry() {
  const box = new THREE.BoxGeometry(1,1,1,7,5,7);
  const p = box.attributes.position, n = p.count;
  const geom = new THREE.BufferGeometry();
  geom.setAttribute('position', new THREE.Float32BufferAttribute([
    ...p.array, -.5,0,.5, .5,0,.5, .5,0,-.5, -.5,0,-.5
  ],3));
  geom.setIndex([...box.index.array, n,n+1,n+2,n,n+2,n+3]);
  box.dispose();
  return geom;
}
const solidVertex = `
uniform vec2 size;
uniform float spatialLift, corner;
varying vec2 vUv;
varying vec3 surfaceNormal;
varying float shell;
void main(){
  vec2 bounds = size + 2. * ${GLOW_MARGIN};
  vec3 p = position;
  shell = abs(position.y) < .0001 ? 0. : 1.;
  surfaceNormal = vec3(0.,1.,0.);
  if(shell > .5){
    vec3 q = position * vec3(7.,5.,7.);
    vec3 n = normalize(q - sign(q)*.5);
    float depth = min(.0055,size.x*.33)*spatialLift;
    float r = min(min(size.x,size.y)*.48, max(.00025,corner*1.45));
    vec2 xy = sign(q.xz)*(size*.5-r) + n.xz*r;
    p.xz = xy/bounds;
    p.y = depth*(.63*sign(q.y)+.37*n.y);
    surfaceNormal = n;
    if(depth < .00001) p = vec3(0.);
  } else p.y=0.;
  vUv = vec2(p.x,-p.z)+.5;
  gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);
}`;
const barShader = `
varying vec3 surfaceNormal;
varying float shell;
varying vec2 vUv;
uniform vec3 uTint;
uniform int barGradCount;
uniform vec3 barGradC0, barGradC1, barGradC2, barGradC3, barGradC4;
uniform float barGradP0, barGradP1, barGradP2, barGradP3, barGradP4;
uniform vec2 size;
uniform int style;
uniform float corner;
uniform float velocity;
uniform float glowGain;
uniform float spatialLift;
uniform float coreGain;
uniform float tailFade;
uniform bool disintegrate;
uniform float clock;
uniform bool touching;
uniform bool neon;
uniform bool tail;
uniform bool rising;
uniform float lightBg;
${studioUniforms}
vec3 sampleBarGrad(float t) {
  vec3 c = barGradC0;
  if (barGradCount >= 2) { float d = barGradP1 - barGradP0; c = mix(c, barGradC1, d > 0.0001 ? clamp((t - barGradP0) / d, 0.0, 1.0) : step(barGradP1, t)); }
  if (barGradCount >= 3) { float d = barGradP2 - barGradP1; c = mix(c, barGradC2, d > 0.0001 ? clamp((t - barGradP1) / d, 0.0, 1.0) : step(barGradP2, t)); }
  if (barGradCount >= 4) { float d = barGradP3 - barGradP2; c = mix(c, barGradC3, d > 0.0001 ? clamp((t - barGradP2) / d, 0.0, 1.0) : step(barGradP3, t)); }
  if (barGradCount >= 5) { float d = barGradP4 - barGradP3; c = mix(c, barGradC4, d > 0.0001 ? clamp((t - barGradP3) / d, 0.0, 1.0) : step(barGradP4, t)); }
  return c;
}
float dzHash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float dzNoise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(dzHash(i), dzHash(i + vec2(1, 0)), f.x), mix(dzHash(i + vec2(0, 1)), dzHash(i + vec2(1, 1)), f.x), f.y); }
void main() {
  if(shell>.5 && !gl_FrontFacing) discard;
  float margin = ${GLOW_MARGIN};
  vec2 point = (vUv - 0.5) * (size + 2.0 * margin);
  float radius = min(min(size.x, size.y) * 0.5, corner * 1.45);
  vec2 edge = abs(point) - size * 0.5 + radius;
  float leadDist = rising ? (size.y * 0.5 - point.y) : (point.y + size.y * 0.5);
  float distanceToBar = length(max(edge, 0.0)) + min(max(edge.x, edge.y), 0.0) - radius;
  if(finish==5)distanceToBar=max(distanceToBar,(abs(point.x)+abs(point.y)-.5*(size.x+size.y)+min(size.x,size.y)*.18)*.707);
  float rim = max(fwidth(distanceToBar), 0.00018);
  float body = 1.0 - smoothstep(-rim, rim, distanceToBar);
  float halo = 1.0 - smoothstep(0.0, margin, distanceToBar);
  float across = abs(point.x) / max(size.x * 0.5, 0.0001);
  float barPosition = clamp(leadDist / max(size.y, 0.0001), 0.0, 1.0);
  vec3 tint = barGradCount >= 2 ? sampleBarGrad(barPosition) : uTint;
  tint = mix(tint, tint * 0.72, lightBg);
  float front = 1.0 - smoothstep(0.0, 0.015, leadDist);
  float edgeLight = smoothstep(-0.0015, 0.0, distanceToBar);
  float spine = (1.0 - smoothstep(.1, 1.0, across)) * body * .40;
  float bloom = neon ? halo * halo * 0.34 * glowGain : 0.0;
  vec3 core = mix(tint * 0.72, tint * 1.16, 0.35 + 0.45 * front) + mix(tint, vec3(1.0), 0.32) * spine * (0.36 * (1.0 - lightBg * 0.6));
  float alpha = max(body, bloom);
  if (style == 1) {
    core = tint;
    alpha = 0.97 * body;
  } else if (style == 2) {
    float strokes = smoothstep(0.28, 0.72, sin((point.y + point.x * 1.9) * 2300.0));
    core = mix(tint * (0.63 + strokes * 0.55), vec3(1.0), edgeLight * 0.45);
    alpha = body * (0.52 + 0.25 * strokes + 0.23 * edgeLight);
  }
  if (style == 3) {
    float rimLight = exp(-abs(distanceToBar) * 1500.0);
    float shine = exp(-pow((point.x / max(size.x, 0.0001) + .27) * 24.0, 2.0));
    core = mix(tint * .55, vec3(.8,.92,1.0), shine * .42 + rimLight * .34);
    alpha = max(bloom, body * (.48 + rimLight * .35 + front * .15));
  } else if (style == 4) {
    if (barGradCount >= 2) {
      core = mix(tint, vec3(1.0), front * .35);
    } else {
      core = mix(tint, tint * .28 + vec3(.05,.015,.09), barPosition);
      core = mix(core, vec3(1.0), front * .45);
    }
  } else if (style == 5) {
    float border = exp(-abs(distanceToBar) * 1250.0);
    core = mix(tint, vec3(.9,.97,1.0), front * .45);
    alpha = max(bloom * .55, body * (.08 + border * .82 + front * .3));
  }
  ${studioFinish}
  if (neon) {
    float tubeWidth = max(size.x * .068, rim);
    float tube = 1.0 - smoothstep(tubeWidth * .35, tubeWidth + rim, abs(distanceToBar));
    float innerLight = exp(-abs(distanceToBar) / (tubeWidth * 2.1));
    // coreGain controls how much of the inner finish/surface stays visible inside the neon rim (0 = hollow tube, 0.55 = balanced, 1.2 = glowing core)
    float fillKeep = clamp(0.08 + coreGain * 1.58, 0.05, 1.45);
    core = core * fillKeep + tint * innerLight * (0.44 + 0.32 * glowGain) * (1.0 - lightBg * 0.55);
    core = mix(core, mix(tint, vec3(1.0), lightBg > 0.5 ? 0.28 : 0.46), tube);
    alpha = max(alpha, max(tube, halo * halo * (lightBg > 0.5 ? 0.20 : 0.34) * glowGain));
  }
  float barGain = mix(0.66, 1.22, clamp(glowGain / 1.2, 0.0, 1.0));
  core *= barGain;
  // A rolled edge with a narrow off-centre reflection, preserving hollow centres.
  float xNorm = point.x / max(size.x*.5,.0001);
  float glint = exp(-55.*(xNorm+.48)*(xNorm+.48));
  core = mix(core,core*(1.06-.39*min(1.,across*across)) + mix(tint,vec3(1.),.68)*glint*.29, spatialLift*body);
  if (lightBg > 0.5) {
    float crispRim = exp(-abs(distanceToBar) * 1400.0) * body;
    core = mix(core, tint * 0.52, crispRim * 0.35);
    alpha = max(body * 0.94, alpha * 0.72);
  }
  float fading = tail ? 1.0 - tailFade * smoothstep(0.25, 1.0, barPosition) : 1.0;
  if(disintegrate && touching && !rising){
    // The touching end breaks up into fine light and fades: grainy, soft, rising slowly. A sharp sine-wave cut with a
    // bright line read as a jagged zigzag stroke on the key (user 2026-11-27).
    float h=point.y+size.y*.5;                              // metres up from the key
    vec2 q=vec2(point.x*1100.,h*1100.-clock*5.);
    float grain=dzNoise(q)*.65+dzNoise(q*2.3+7.1)*.35;      // 0..1, about 0.5-1 mm specks
    float zone=.007;                                         // 7 mm of dissolve above the key
    float low=1.-smoothstep(0.,1.,h/zone);                   // 1 at the key, 0 at the top of the zone
    // No see-through holes: grain cut into the alpha let the red key felt show through as red speckle (user
    // 2026-11-27). The end glows and only half fades; the specks are light added on top.
    alpha*=1.-.5*low;
    float speck=smoothstep(.62,.86,grain)*low;
    core=mix(core,mix(tint,vec3(1.),.6),.55*low+.4*speck);
    alpha=max(alpha,body*speck);
  }
  if (shell > .5) {
    vec3 N = normalize(surfaceNormal);
    float wall = 1.-abs(N.y);
    float roll = pow(max(0., dot(vec3(-.61,.75,.25), vec3(N.x,abs(N.y),N.z))), 16.);
    core = mix(core, tint*.46, wall*.84) + vec3(1.,.97,.91)*roll*.34;
    alpha = max(alpha,.93*wall);
    body = 1.;
  } else if (spatialLift > .002) {
    if(distanceToBar <= .0) discard;
    alpha *= smoothstep(0.,.0015,distanceToBar);
  }
  gl_FragColor = vec4(mix(tint, core, body), alpha * fading * velocity);
  #include <colorspace_fragment>
}`;
const strikeShader = `
varying vec2 vUv;
uniform vec3 tint;
uniform float strength;
void main() {
  vec2 p = (vUv - 0.5) * vec2(2.0, 1.5);
  float radius = length(p);
  float haze = pow(max(1.0 - radius * 1.45, 0.0), 2.0);
  float centre = pow(max(1.0 - length(p * vec2(1.05, 2.3)) * 2.0, 0.0), 3.0);
  vec3 color = mix(tint, vec3(1.0), clamp(centre * 0.68, 0.0, 0.74));
  gl_FragColor = vec4(color, strength * min(1.0, haze * 0.58 + centre * 0.85));
  #include <colorspace_fragment>
}`;

function material(tint, fragmentShader, uniforms, blending = THREE.NormalBlending, tintKey = 'tint') {
  return new THREE.ShaderMaterial({
    uniforms: {[tintKey]: {value:new THREE.Color(tint)}, ...uniforms},
    vertexShader, fragmentShader, blending, transparent:true, depthWrite:false, toneMapped:false, side:THREE.DoubleSide,
  });
}

export function createFallingNotes(scene, keys, line, height) {
  // options.upright stands the whole note layer up around the strike line (a vertical visualizer, user 2026-11-21)
  const tilt = new THREE.Group();
  tilt.position.set(0, height, line);
  scene.add(tilt);
  const worldGroup = new THREE.Group();   // un-tilted world-space VFX (stage lights stay upright even when upright note wall is enabled)
  scene.add(worldGroup);
  const group = new THREE.Group();
  group.position.set(0, -height, -line);
  tilt.add(group);
  const plane = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
  const solidBar = solidBarGeometry();
  solidBar.boundingSphere = new THREE.Sphere(new THREE.Vector3(),.71);
  const flatBar = plane;
  const colors = NOTE_COLORS.map(c => new THREE.Color(c));
  const atlas=labelAtlas();
  const ramps=Object.fromEntries(Object.entries(palettes).map(([key,stops])=>[key,stops.map(v=>new THREE.Color(v))]));
  const customStopColors = Array.from({ length: 5 }, (_, i) => ({
    col: new THREE.Color(DEFAULT_CUSTOM_STOPS[Math.min(i, DEFAULT_CUSTOM_STOPS.length - 1)].color),
    pos: DEFAULT_CUSTOM_STOPS[Math.min(i, DEFAULT_CUSTOM_STOPS.length - 1)].pos,
  }));
  let customStopLen = DEFAULT_CUSTOM_STOPS.length;
  const bars = NOTE_COLORS.map(c => {
    const m = material(c, barShader, {
      finish:{value:-1},surfaceId:{value:0},outlineMix:{value:.4},textureMix:{value:0},textureSpeed:{value:0},notePitch:{value:60},showLabel:{value:false},letterMap:{value:atlas},videoSurface:{value:null},
      size:{value:new THREE.Vector2()}, style:{value:0}, corner:{value:.004}, neon:{value:true},
      tail:{value:true}, rising:{value:false}, lightBg:{value:0}, velocity:{value:1}, glowGain:{value:1}, spatialLift:{value:0},coreGain:{value:.55}, tailFade:{value:.55}, disintegrate:{value:false}, clock:{value:0}, touching:{value:false},
      barGradCount:{value:0},
      barGradC0:{value:new THREE.Color('#4caeff')}, barGradC1:{value:new THREE.Color('#b86bff')}, barGradC2:{value:new THREE.Color('#ffc681')},
      barGradC3:{value:new THREE.Color('#ffffff')}, barGradC4:{value:new THREE.Color('#ffffff')},
      barGradP0:{value:0}, barGradP1:{value:.5}, barGradP2:{value:1}, barGradP3:{value:1}, barGradP4:{value:1},
    }, THREE.AdditiveBlending, 'uTint');
    m.vertexShader = solidVertex;
    m.forceSinglePass = true;
    m.userData.isNoteBar = true;
    return m;
  });
  const flashes = NOTE_COLORS.map(c => material(c, strikeShader, {
    strength:{value:1},
  }, THREE.AdditiveBlending));
  const noteGroup = new THREE.Group();
  const liveNoteGroup = new THREE.Group();
  group.add(noteGroup, liveNoteGroup);
  const particles = createParticleLayers(group, line, height, Math.max(...Object.values(keys).map(k=>k.x))-Math.min(...Object.values(keys).map(k=>k.x)));
  const lights = Array.from({length:8}, () => new THREE.PointLight(0xffffff, 0, .25, 2));
  let lightCursor=0;
  scene.add(...lights);
  const positions = Object.values(keys).map(k => k.x);
  const left = Math.min(...positions), right = Math.max(...positions);
  const strikeLine = createStrikeLine(group, plane, left - .012, right + .012, line, height, colors);
  const curves = createCurveLayers(group, line, height, left, right);
  const atmosphere = createNoteAtmosphere(group,line,height,left,right);
  const blackHole = createBlackHole(group, line, height, left, right);
  const stageLights = createStageLights(worldGroup, line, height, left, right);
  const themeLeft = new THREE.Color('#369dff'), themeRight = new THREE.Color('#ffb340');
  const LIVE_POOL = 96;
  const livePool = Array.from({ length: LIVE_POOL }, () => {
    const state = { dye: new THREE.Color(), pitch: 60, width: 0.015, length: 0.02, brightness: 1, touching: true, flashStrength: 0 };
    const bar = new THREE.Mesh(plane, bars[5]);
    const flash = new THREE.Mesh(plane, flashes[5]);
    bar.visible = flash.visible = false;
    flash.scale.set(.112, 1, .090);
    flash.renderOrder = 2;
    bar.onBeforeRender = () => {
      bar.material.uniforms.uTint.value.copy(state.dye);
      bar.material.uniforms.notePitch.value = state.pitch;
      bar.material.uniforms.size.value.set(state.width, state.length);
      bar.material.uniforms.velocity.value = state.brightness;
      bar.material.uniforms.touching.value = state.touching;
      bar.material.uniformsNeedUpdate = true;
    };
    flash.onBeforeRender = () => {
      flash.material.uniforms.tint.value.copy(state.dye);
      flash.material.uniforms.strength.value = state.flashStrength;
      flash.material.uniformsNeedUpdate = true;
    };
    liveNoteGroup.add(bar, flash);
    return { bar, flash, state };
  });
  group.traverse(object => { object.userData.bloomSource = true; });
  worldGroup.traverse(object => { object.userData.bloomSource = true; });
  const active = [], trails = [], recent = [];
  let notes = [];
  let pedalTransitions = [];
  const keyColors={};
  let activeStyle;
  let activeRising;
  let cameraEnergy=0;

  function resolveNoteColor(out, pitch, handIndex, velocity, onTime, noteHue, options, colorIndex, finger = 3, clock = onTime) {
    const ramp = ramps[options.theme];
    if (options.theme === 'rainbow') {
      const h = (pitch - 21) / 87 * .38 + onTime * .32 + (noteHue ?? 0) * .52;
      out.setHSL(((h % 1) + 1) % 1, .92, .58);
    }
    else if (options.theme === 'random') out.setHSL(noteHue, .88, .6);
    else if (options.theme === 'rainbow flow') {
      const h = (pitch - 21) / 87 * .52 + onTime * .18 + clock * .22;
      out.setHSL(((h % 1) + 1) % 1, .9, .6);
    }
    else if (options.theme === 'custom-gradient') {
      const mode = options.gradientMode || 'pitch';
      if (mode === 'bar') {
        sampleStopsJs(out, customStopColors, customStopLen, 0);
      } else if (mode === 'hands') {
        const u = THREE.MathUtils.clamp((options.colorMode === 'fingers' ? (finger - 1) / 4 : handIndex * .61) + .24 * (pitch - 21) / 87 + .15 * velocity, 0, 1);
        sampleStopsJs(out, customStopColors, customStopLen, u);
      } else if (mode === 'flow') {
        const phase = (((pitch - 30) / 66) * .65 + (clock ?? onTime) * .14) % 1;
        const norm = (phase + 1) % 1;
        sampleStopsJs(out, customStopColors, customStopLen, 1 - Math.abs(2 * norm - 1));
      } else {
        sampleStopsJs(out, customStopColors, customStopLen, THREE.MathUtils.clamp((pitch - 30) / 66, 0, 1));
      }
    } else if (ramp) {
      let u = (options.colorMode === 'fingers' ? (finger - 1) / 4 : handIndex * .61) + .24 * (pitch - 21) / 87 + .15 * velocity;
      u = THREE.MathUtils.clamp(u, 0, 1) * 2;
      out.copy(ramp[u < 1 ? 0 : 1]).lerp(ramp[u < 1 ? 1 : 2], u < 1 ? u : u - 1);
    } else {
      out.copy(colors[colorIndex]);
    }
    applyColorAdjust(out, options.colorHue || 0, options.colorSat ?? 1);
  }

  function syncStyleUniforms(time, options, risingFlag) {
    if (options !== activeStyle || risingFlag !== activeRising) {
      activeStyle = options;
      activeRising = risingFlag;
      colors[5].set(options.left || '#369dff');
      colors[6].set(options.right || '#ffb340');
      const normStops = normalizeStops(options.customStops);
      customStopLen = normStops.length;
      const hueDeg = options.colorHue || 0;
      const satScale = options.colorSat ?? 1;
      for (let i = 0; i < customStopLen; i++) {
        customStopColors[i].col.set(normStops[i].color);
        customStopColors[i].pos = normStops[i].pos;
      }
      const useBarGrad = options.theme === 'custom-gradient' && options.gradientMode === 'bar';
      const curAtlas = labelAtlas(options.labelFormat || 'sharp');
      for (const [index, color] of colors.entries()) {
        const u = bars[index].uniforms;
        u.style.value = BAR_STYLES[options.noteStyle] ?? 0;
        u.finish.value = materials.indexOf(options.noteStyle);
        u.surfaceId.value = Math.max(0, textures.indexOf(options.surface));
        u.outlineMix.value = options.outlineMix ?? .4;
        u.textureMix.value = options.textureMix ?? .6;
        u.textureSpeed.value = options.textureSpeed ?? .22;
        u.showLabel.value = !!options.labels;
        u.letterMap.value = curAtlas;
        u.corner.value = options.corner / 1000;
        u.neon.value = options.neon;
        u.tail.value = options.tail;
        u.rising.value = risingFlag;
        u.glowGain.value = options.intensity;
        u.coreGain.value = options.coreGain ?? .55;
        u.spatialLift.value = options.solidDepth ?? 0;
        u.lightBg.value = options.lightBackdrop ? 1 : 0;
        u.tailFade.value = options.tailFade ?? .55;
        u.disintegrate.value = !!options.dissolve;
        u.uTint.value.copy(color);
        u.barGradCount.value = useBarGrad ? customStopLen : 0;
        for (let i = 0; i < 5; i++) {
          const src = customStopColors[Math.min(i, customStopLen - 1)];
          u['barGradC' + i].value.copy(src.col);
          applyColorAdjust(u['barGradC' + i].value, hueDeg, satScale);
          u['barGradP' + i].value = src.pos;
        }
        flashes[index].uniforms.tint.value.copy(color);
      }
    }
    const video = options.surface === 'Note Texture Preset 1' ? sampleClip('note-loop', time) : null;
    for (const bar of bars) {
      bar.uniforms.clock.value = time;
      bar.uniforms.videoSurface.value = video;
    }
  }

  function load(motion) {
    noteGroup.clear();
    const pressedPedals = new Set();
    pedalTransitions = (motion.pedals || []).filter(e => (e.controller ?? 64) === 64)
      .sort((a, b) => a.t - b.t).map(e => {
        const channel = e.channel ?? 0;
        if ((e.value ?? 0) >= 64) pressedPedals.add(channel);
        else pressedPedals.delete(channel);
        return {t:e.t, down:pressedPedals.size > 0};
      });
    const midi = new Map((motion.notes || []).map(note => [note.id, note]));
    const rawVels = (motion.notes || []).map(n => n?.velocity ?? .7).filter(v => Number.isFinite(v) && v > 0).sort((a, b) => a - b);
    const p90 = rawVels.length ? rawVels[Math.min(rawVels.length - 1, Math.floor(rawVels.length * .9))] : .78;
    // Match sound auto-level for unusually quiet MIDI exports (e.g. flat velocity 12–31/127) without altering normal dynamic songs.
    const velScale = (p90 > .02 && p90 < .58) ? Math.min(4.0, .78 / p90) : 1;
    notes = motion.contacts.filter(c => keys[c.keyId]).map((c, index) => {
      const key = keys[c.keyId];
      const note = midi.get(c.noteId);
      const on = note?.on ?? c.phases.hold[0];
      // the bar ends when the finger lets go of the key, so what falls is what the hand plays (2026-11-21)
      const off = Math.max(c.phases.hold?.[1] ?? note?.off ?? on, on + .05);
      const velocity = Math.min(1, (note?.velocity ?? .7) * velScale);
      const strength = .56 + .44 * velocity;
      const handIndex = c.hand === 'L' ? 0 : 1;
      const pitch=note?.pitch??(Number(c.keyId.replace(/^Key/,''))||60);
      const dye=new THREE.Color();
      const noteHue=(Math.sin(index*91.7+pitch*12.9)*43758.5453%1+1)%1;   // fixed per note, the same on every run
      const event = {on, off, index, handIndex, velocity, holdEnd:c.phases.hold[1], x:key.x, age:0, color:colors[0]};
      const bar = new THREE.Mesh(plane, bars[c.finger - 1]);
      const flash = new THREE.Mesh(plane, flashes[c.finger - 1]);
      bar.position.set(key.x, height + .001, 0);
      flash.position.set(key.x, height + .002, line - .012);
      flash.scale.set(.112, 1, .090);
      flash.renderOrder = 2;
      let width = key.w, length = 0, flashStrength = strength, barBrightness = 1;
      bar.onBeforeRender = () => {
        bar.material.uniforms.uTint.value.copy(dye);
        bar.material.uniforms.notePitch.value=pitch;
        bar.material.uniforms.size.value.set(width, length);
        bar.material.uniforms.velocity.value = barBrightness;
        bar.material.uniforms.touching.value = event.age>=0;
        bar.material.uniformsNeedUpdate = true;
      };
      flash.onBeforeRender = () => {
        flash.material.uniforms.tint.value.copy(dye);
        flash.material.uniforms.strength.value = flashStrength;
        flash.material.uniformsNeedUpdate = true;
      };
      noteGroup.add(bar, flash);
      return {update(time, lit, options) {
        const cw = options.clipWindow;
        if (cw && (on < cw.start - 0.015 || on > cw.end + 0.015)) {
          bar.visible = flash.visible = false;
          return;
        }
        const {colorMode, intensity} = options;
        const colorIndex = colorMode === 'hands' ? 5 + handIndex : c.finger - 1;
        const lane=options.laneLength??LOOKAHEAD, speed=LOOKAHEAD/(options.fallSeconds??2.6);
        const elapsed=time-on;
        // Skip the dormant song events before resolving material and palette state.
        // options.rise: bars grow out of the key at the strike and float away (instead of falling onto it)
        const rise=!!options.rise, fall=(options.fallSeconds??2.6)*lane/LOOKAHEAD;   // time on screen: a longer lane shows a note earlier
        if(on-time>fall || time>Math.max(rise?off+fall:off,event.holdEnd)+Math.max(TRAIL_RELEASE_SECONDS,3)){
          bar.visible=flash.visible=false;return;
        }
        resolveNoteColor(dye, pitch, handIndex, velocity, on, noteHue, options, colorIndex, c.finger, time);
        if (c.phases.press[0] <= time && time <= c.phases.release[1]) {lit[c.keyId] = colorIndex + 1;keyColors[c.keyId]=dye;}

        width = key.w * (options.barWidth ?? .8);
        const near = rise ? Math.max(0, (time - off) * speed) : Math.max(0, (on - time) * speed);
        const far = rise ? Math.min(lane, (time - on) * speed) : Math.min(lane, (off - time) * speed);
        length = far - near;
        // with the black hole, a rising note is torn off its key when the finger lets go and pulled in (below)
        bar.visible = length > 0 && !(rise && options.blackhole);
        if (bar.visible) {
          bar.geometry = options.solidDepth > .002 ? solidBar : flatBar;
          bar.material = bars[colorIndex];
          barBrightness = touchBrightness(options, velocity);
          bar.scale.set(width + 2 * GLOW_MARGIN, 1, length + 2 * GLOW_MARGIN);
          bar.position.z = line - (near + far) * .5;
          bar.rotation.y = 0;
        }
        if (elapsed < 0) { flash.visible = false; return; }
        event.age = elapsed;
        event.color = dye;
        if (time <= event.holdEnd) active.push(event);
        if (time < event.holdEnd + TRAIL_RELEASE_SECONDS) trails.push(event);
        if (elapsed < IMPACT_SECONDS) recent.push(event);
        const {energy,flashEnergy} = keyPulse(options, elapsed, time - c.phases.hold[1], strength);
        flash.visible = intensity > 0 && flashEnergy > 0;
        if (flash.visible) {
          flash.material = flashes[colorIndex];
          flashStrength = Math.min(1.1, flashEnergy * intensity * 0.78);
        }
        if(options.reflections && energy>0){
          const power=.022*energy*intensity*(options.reflectionLightGain??options.reflectionGain??1);
          const light=lightCursor<lights.length ? lights[lightCursor++] : lights.reduce((a,b)=>a.intensity<=b.intensity?a:b);
          if(power>light.intensity){
            light.intensity=power;
            light.distance=Math.min(.14, options.reflectionRange??.14);light.color.copy(dye);
            light.position.set(key.x,height+.012,line+.008);
          }
        }
        if (energy > 0) strikeLine.light(key.x, energy, colorIndex, elapsed,dye);
        particles.note(event, time, options);
        if (options.blackhole) {
          blackHole.pull(event, time, width, speed);
          blackHole.note(event, time, options);
        }
      }};
    });
    group.traverse(object=>{object.userData.bloomSource=true;});
  }

  function update(time, visible, options) {
    options = sampleEffectTimeline(options,time);
    group.visible = visible;
    worldGroup.visible = visible;
    noteGroup.visible = true;
    liveNoteGroup.visible = false;
    lightCursor=0;
    for (const light of lights) light.intensity = 0;
    const lit = {};
    if (visible) {
      syncStyleUniforms(time, options, !!options.rise);
      resolveThemeEnds(options, themeLeft, themeRight, time);
      strikeLine.reset(time, options);
      particles.reset();
      blackHole.reset(options);
      tilt.rotation.x = options.laneAngle ?? (options.upright ? Math.PI / 2 : 0);
      active.length = trails.length = recent.length = 0;
      for (const note of notes) note.update(time, lit, options);
      particles.flush();
      blackHole.flush(time, options, themeLeft, themeRight);
      stageLights.reset();
      if (options.stageLights) for (const ev of trails) stageLights.note(ev, time);
      stageLights.flush(time, options);
      curves.update(time, active, trails, recent, options.particleProfile==='ribbon'?{...options,ribbons:true}:options, themeLeft, themeRight);
      atmosphere.update(time,trails,options,themeLeft,themeRight);
    }
    cameraEnergy=visible?Math.min(1,recent.reduce((sum,n)=>sum+n.velocity*(1-Math.exp(-n.age*15))*Math.exp(-n.age*3)*(1+Math.max(0,-n.x)),0)*.18):0;
    return lit;
  }

  function updateLive(clock, visible, options, liveItems = []) {
    options = sampleEffectTimeline(options, clock);
    group.visible = visible;
    worldGroup.visible = visible;
    noteGroup.visible = false;
    liveNoteGroup.visible = visible;
    lightCursor = 0;
    for (const light of lights) light.intensity = 0;
    for (const slot of livePool) slot.bar.visible = slot.flash.visible = false;
    const lit = {};
    if (visible) {
      syncStyleUniforms(clock, options, true);
      resolveThemeEnds(options, themeLeft, themeRight, clock);
      strikeLine.reset(clock, options);
      particles.reset();
      blackHole.reset(options);
      tilt.rotation.x = options.laneAngle ?? (options.upright ? Math.PI / 2 : 0);
      active.length = trails.length = recent.length = 0;
      const fall = options.fallSeconds ?? 2.6;
      const speed = LOOKAHEAD / fall, lane = options.laneLength ?? LOOKAHEAD;
      let slotIdx = 0;
      for (const item of liveItems) {
        const colorIndex = 5 + item.handIndex;
        resolveNoteColor(item.color, item.pitch, item.handIndex, item.velocity, item.on, item.noteHue, options, colorIndex, 3, clock);
        const width = item.w * (options.barWidth ?? .8);
        const holdEnd = item.released ? item.off : clock;
        const near = item.released ? Math.max(0, (clock - item.off) * speed) : 0;
        const far = Math.min(lane, (clock - item.on) * speed);
        const length = Math.max(0, far - near);
        const elapsed = Math.max(0, clock - item.on);
        const ev = { handIndex:item.handIndex, on: item.on, off: holdEnd, index: item.index, velocity: item.velocity, holdEnd, x: item.x, age: elapsed, color: item.color };
        if (!item.released) {
          lit[item.keyId] = colorIndex + 1;
          keyColors[item.keyId] = item.color;
          active.push(ev);
        }
        if (!item.released || clock < item.off + TRAIL_RELEASE_SECONDS) trails.push(ev);
        if (elapsed < IMPACT_SECONDS) recent.push(ev);
        const strength = .56 + .44 * item.velocity;
        const {energy,flashEnergy} = keyPulse(options, elapsed, clock - holdEnd, strength);
        if (slotIdx < LIVE_POOL) {
          const slot = livePool[slotIdx++];
          slot.state.dye.copy(item.color);
          slot.state.pitch = item.pitch;
          slot.state.width = width;
          slot.state.length = length;
          slot.state.brightness = touchBrightness(options, item.velocity);
          slot.state.touching = !item.released;
          slot.bar.visible = length > 0 && !options.blackhole;
          if (slot.bar.visible) {
            slot.bar.geometry = options.solidDepth > .002 ? solidBar : flatBar;
            slot.bar.material = bars[colorIndex];
            slot.bar.scale.set(width + 2 * GLOW_MARGIN, 1, length + 2 * GLOW_MARGIN);
            slot.bar.position.set(item.x, height + .001, line - (near + far) * .5);
          }
          slot.state.flashStrength = Math.min(1.1, flashEnergy * (options.intensity ?? 1) * 0.78);
          slot.flash.visible = (options.intensity ?? 1) > 0 && flashEnergy > 0;
          if (slot.flash.visible) {
            slot.flash.material = flashes[colorIndex];
            slot.flash.position.set(item.x, height + .002, line - .012);
          }
        }
        if (options.reflections && energy > 0) {
          const power = .035 * energy * (options.intensity ?? 1) * (options.reflectionLightGain ?? options.reflectionGain ?? 1);
          const light = lightCursor < lights.length ? lights[lightCursor++] : lights.reduce((a, b) => a.intensity <= b.intensity ? a : b);
          if (power > light.intensity) {
            light.intensity = power;
            light.distance = options.reflectionRange ?? .25;
            light.color.copy(item.color);
            light.position.set(item.x, height + .055, line + .04);
          }
        }
        if (energy > 0) strikeLine.light(item.x, energy, colorIndex, elapsed, item.color);
        particles.note(ev, clock, options);
        if (options.blackhole) {
          blackHole.pull(ev, clock, width, speed);
          blackHole.note(ev, clock, options);
        }
      }
      particles.flush();
      blackHole.flush(clock, options, themeLeft, themeRight);
      stageLights.reset();
      if (options.stageLights) for (const ev of trails) stageLights.note(ev, clock);
      stageLights.flush(clock, options);
      curves.update(clock, active, trails, recent, options.particleProfile === 'ribbon' ? { ...options, ribbons: true } : options, themeLeft, themeRight);
      atmosphere.update(clock, trails, options, themeLeft, themeRight);
    }
    cameraEnergy = visible ? Math.min(1, recent.reduce((sum, n) => sum + n.velocity * (1 - Math.exp(-n.age * 15)) * Math.exp(-n.age * 3) * (1 + Math.max(0, -n.x)), 0) * .18) : 0;
    return lit;
  }

  function sustainAt(time, clipWindow = null) {
    if (clipWindow && (time < clipWindow.start - 0.015 || time > clipWindow.end + 0.05)) return false;
    let low = 0, high = pedalTransitions.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (pedalTransitions[mid].t <= time) low = mid + 1;
      else high = mid;
    }
    return low > 0 && pedalTransitions[low - 1].down;
  }

  // Integrate the CC64 state over 72 ms. Duplicate messages and overlapping
  // channels cannot retrigger a lift. Seeking gives the same result as playback.
  function pedalTravel(time, clipWindow=null) {
    const span=.072;
    const floor=clipWindow?Math.max(time-span,clipWindow.start-.015):time-span;
    let cursor=clipWindow?Math.min(time,clipWindow.end+.05):time;
    if(cursor<=floor) return 0;
    let lo=0,hi=pedalTransitions.length;
    while(lo<hi){
      const m=(lo+hi)>>1;
      if(pedalTransitions[m].t<=cursor) lo=m+1; else hi=m;
    }
    let down=0;
    while(lo>0 && cursor>floor){
      const e=pedalTransitions[--lo], start=Math.max(floor,e.t);
      if(e.down) down+=cursor-start;
      cursor=start;
    }
    return Math.min(1,down/span);
  }
  return {load, update, updateLive, sustainAt, pedalTravel, keyColor:id=>keyColors[id], cameraEnergy:()=>cameraEnergy};
}
