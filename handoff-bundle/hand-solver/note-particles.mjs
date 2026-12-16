import {fieldShader} from './studio-field.mjs';
import * as THREE from 'three';

const CAPACITY = 8192;
const FOUNTAIN_INTERVAL = .045;
const LAYER = {
  sparks:    {count:28, life:.62, x:.52, y:.44, z:.52, drag:2.5, gravity:.88, size:.014, alpha:.98, type:0},
  fireworks: {count:44, life:.90, x:.42, y:.26, z:.32, drag:1.65, gravity:.40, size:.018, alpha:.96, type:0},
  fireflies: {count:14, life:1.6, x:.14, y:.10, z:.14, drag:.45, gravity:0, size:.025, alpha:.84, type:1},
  mist:      {count:9, life:2.0, x:.17, y:.07, z:.15, drag:.28, gravity:0, size:.115, alpha:.34, type:2},
  fountain:  {count:6, life:.84, x:.15, y:.40, z:.28, drag:.72, gravity:.33, size:.012, alpha:.90, type:0},
};
// dust: 0.008 / 4 / 0.8 nearly vanished without Glow at the normal camera (user 2026-11-27: "I can't see anything")
const DEBRIS = {dust:{count:6,life:1.4,x:.16,y:.1,z:.24,drag:.8,gravity:0,size:.013,alpha:.95,type:1},
  crystal:{count:5,life:1.25,x:.32,y:.22,z:.25,drag:1.3,gravity:.3,size:.015,alpha:.9,type:3},
  ash:{count:4,life:1.7,x:.22,y:.12,z:.22,drag:.5,gravity:0,size:.014,alpha:.5,type:2}};
const CASCADE={...LAYER.fireworks,count:22,life:1.15,size:.024,type:4};
// Cascade droplets (user 2026-11-26: the old ones read as upright sticks, a point sprite cannot turn with its motion):
// round glowing heads fanned out and arcing back down, each with a short tail of fading points along its own path.
const CASCADE_DROP={count:15, life:1.3, x:.34, y:.62, z:.24, drag:1.05, gravity:1.3, size:.017, alpha:.92, type:1, trail:7, trailDt:.016};
const BURSTS = Object.keys(LAYER).filter(name => name !== 'fountain');
const RAND = new Float32Array(8192);
let seed = 123456789;
for (let i = 0; i < RAND.length; i++) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  RAND[i] = seed / 4294967296;
}

const vertexShader = `
attribute vec3 tint;
attribute vec3 appearance;
uniform float pixelScale;
uniform float flowClock;
attribute float turbulence;
${fieldShader}
varying vec3 color;
varying vec2 profile;
varying float flakeAngle;
void main() {
  vec3 p=position;
  if(turbulence>0.){vec3 gradient=SimplexNoiseGradientCs(vec3(p.x*22.,p.z*22.,flowClock*.5));p.xz+=turbulence*vec2(gradient.y,-gradient.x)*.007;}
  vec4 positionInView = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * positionInView;
  gl_PointSize = clamp(appearance.x * pixelScale * projectionMatrix[1][1] / -positionInView.z, 1.0, 110.0);
  flakeAngle = flowClock * (1.1 + fract(tint.r * 7.)) + position.x * 94. + position.z * 39.;
  color = tint;
  profile = appearance.yz;
}`;
const fragmentShader = `
varying vec3 color;
varying vec2 profile;
varying float flakeAngle;
void main() {
  float radius = length(gl_PointCoord - 0.5) * 2.0;
  float halo = (1.0 - smoothstep(0.03, 1.0, radius));
  float core = 1.0 - smoothstep(0.04, 0.40, radius);
  vec3 tint = color;
  float alpha = halo * 0.53 + core * 0.74;
  if(profile.y > 3.5){
    vec2 p=gl_PointCoord-.5;
    alpha=exp(-p.x*p.x*480.)*pow(max(0.,1.-abs(p.y)*2.),1.4);
    tint=mix(color,vec3(1.),.4);
  } else if(profile.y > 2.5){
    vec2 p=gl_PointCoord-.5;
    float c=cos(flakeAngle), s=sin(flakeAngle);
    p=mat2(c,-s,s,c)*p;
    p.x+=.85*p.y*p.y;
    float petal=length(vec2(p.x*2.15,p.y)*2.);
    float glint=exp(-18.*petal*petal);
    alpha=(1.-smoothstep(.2,.96,petal))*.86 + halo*.14;
    tint=mix(color,vec3(1.,.98,.92),glint*.74);
  } else if (profile.y > 1.5) {
    vec2 p=gl_PointCoord-.5;
    float lobes=sin(p.x*13.+p.y*5.)*cos(p.y*11.-p.x*4.);
    alpha = exp(-radius*radius*(4.8+1.6*lobes))*(1.-smoothstep(.62,1.,radius));
    tint = mix(color, vec3(0.70, 0.77, 0.85), 0.30);
  } else if (profile.y > 0.5) {
    alpha = halo * 0.82 + core * 0.44;
    tint = mix(color, vec3(1.0), core * 0.42);
  } else {
    tint = mix(color, vec3(1.0), core * 0.80);
  }
  gl_FragColor = vec4(tint, min(1.0, alpha * profile.x));
  #include <colorspace_fragment>
}`;

export function createParticleLayers(group, line, height, span=1.22) {
  const geometry = new THREE.BufferGeometry();
  for (const name of ['position','tint','appearance']) {
    geometry.setAttribute(name, new THREE.BufferAttribute(new Float32Array(CAPACITY * 3), 3)
      .setUsage(THREE.DynamicDrawUsage));
  }
  const turbulence=new THREE.BufferAttribute(new Float32Array(CAPACITY),1).setUsage(THREE.DynamicDrawUsage);geometry.setAttribute('turbulence',turbulence);
  const {position, tint, appearance} = geometry.attributes;
  const uniforms = {pixelScale:{value:1},flowClock:{value:0}};
  const mesh = new THREE.Points(geometry, new THREE.ShaderMaterial({
    uniforms, vertexShader, fragmentShader, transparent:true, depthWrite:false, toneMapped:false,
    blending:THREE.AdditiveBlending,
  }));
  mesh.frustumCulled = false;
  mesh.renderOrder = 4;
  const bufferSize = new THREE.Vector2();
  mesh.onBeforeRender = renderer => {
    uniforms.pixelScale.value = renderer.getDrawingBufferSize(bufferSize).y * .5;
  };
  group.add(mesh);
  let cursor = 0, sizeScale = 1, streakScale=1;

  const profiles={
    '2 octaves default':{...LAYER.fountain,z:span*2/7,y:.22},
    '2 octaves high count':{...LAYER.fountain,count:14,z:span*2/7,y:.22},
    '3 octaves':{...LAYER.fountain,z:span*3/7,life:1.2},
    '4 octaves':{...LAYER.fountain,z:span*4/7,life:1.5},
    'vertical video':{...LAYER.fountain,x:.045,z:.85,life:1.6},
    explode:LAYER.fireworks,gooey:{...LAYER.fireflies,size:.035},
    'long streaklets':{...CASCADE,z:.78,size:.04},patrik:{...LAYER.fireflies,curl:1,count:12},
    ribbon:LAYER.fountain,smoky:{...LAYER.mist,curl:1},'straight out':{...LAYER.fountain,x:0,gravity:0,z:.55},
    twirl:{...LAYER.fireflies,helix:true,x:0,z:.45}
  };
  function emit(note, age, style, density, gain, sequence = 0, upright = false, mod = null) {
    if (age < 0 || cursor >= CAPACITY) return;
    const {velocity, index, x, color} = note;
    const shell = style === LAYER.fireworks;
    const fuse = .14 + velocity*.07;
    const launch = shell && age < fuse;
    const flight = shell ? Math.max(0,age-fuse) : age;
    if (flight >= style.life) return;
    const count = launch ? Math.min(5,Math.ceil(5*density)) : Math.round(style.count * (.46 + velocity * .66) * density);
    const start = (Math.imul(index + 1, 1879) + Math.imul(sequence + 1, 503)) & 8191;
    for (let i = 0; i < count && cursor < CAPACITY; i++) {
      const offset = start + i * 7;
      const rx = RAND[offset & 8191], ry = RAND[(offset + 1) & 8191], rz = RAND[(offset + 2) & 8191];
      const life = style.life * (.48 + RAND[(offset + 3) & 8191] * .52);
      if (flight >= life) continue;
      const size = style.size * (.27 + RAND[(offset + 4) & 8191] ** 2 * .73);
      const baseSpread = .67 + velocity * .57;
      const spread = baseSpread * (mod?.spread ?? 1);
      const liftMul = baseSpread * (mod?.lift ?? 1);
      // where this particle is `back` seconds ago (0 = now); trails draw a few earlier points of the same path
      const place = back => {
        const f = flight - back, a = age - back;
        const distance = -Math.expm1(-style.drag * f) / style.drag;
        const drift = style.helix ? .022*Math.sin(a*12+rx*6)*Math.min(a*6,1) : style.type ? Math.sin(a * (4 + rz * 3) + rx * 6) * a * .018 : 0;
        const lift = (ry * .80 + .20) * style.y * distance * liftMul - style.gravity * a * a * .5;
        if (shell) {
          const ascent = launch ? Math.max(0,(a-i*.009)/fuse) : 1;
          const angle = rx*Math.PI*2, radius = distance*spread*(.65+.35*rz);
          if (upright) {
            const zUp = (.08 + .055 * velocity) * ascent + Math.sin(angle) * style.z * radius - .35 * style.gravity * f * f;
            return [x + Math.cos(angle) * style.x * radius, height + .006 + (ry - .5) * style.y * distance * .25, line - Math.max(.004, zUp)];
          }
          return [x+Math.cos(angle)*style.x*radius, height+.005+.04*ascent+(ry-.5)*style.y*distance-.5*style.gravity*f*f,
            line-(.08+.055*velocity)*ascent+Math.sin(angle)*style.z*radius];
        }
        if (upright) {
          const climb = (rz * .82 + .18) * Math.max(style.z, style.y) * distance * liftMul - style.gravity * a * a * .35;
          return [x + (rx - .5) * style.x * distance * spread + drift,
            height + .006 + (ry - .5) * style.y * distance * .18 * (mod?.lift ?? 1), line - Math.max(0, climb) * (mod?.reach ?? 1)];
        }
        return [x + (rx - .5) * style.x * distance * spread + drift,
          height + .005 + Math.max(0, lift), line - (rz * .82 + .18) * style.z * distance * spread * (mod?.reach ?? 1)];
      };
      const tail = style.trail ?? 0;
      for (let j = 0; j <= tail && cursor < CAPACITY; j++) {
        const back = j * (style.trailDt ?? 0);
        if (j > 0 && flight - back < 0) break;
        const progress = (flight - back) / life;
        const fade = tail ? (1 - j / (tail + 1)) : 1;              // the head is brightest, the tail thins out
        position.setXYZ(cursor, ...place(back));
        const twinkle = style.type === 1 && !tail ? .68 + .32 * Math.sin(age * (3+4*rz) + ry * 34) : 1;
        const envelope = style.type === 2 ? Math.min(1, age * 8) * (1 - progress) ** 1.65 : (1 - progress) ** 1.3;
        const diameter = (mod?.size ?? 1) * (style.type === 2 ? size * (.7 + 1.8 * progress) : size * (1 - .32 * progress)) * fade ** .7;
        const heat=style===LAYER.sparks || style===CASCADE ? .44*(1-progress)**3 : style===CASCADE_DROP ? .38*fade*fade*(1-progress)**2 : 0;
        tint.setXYZ(cursor, color.r+(1-color.r)*heat, color.g+(1-color.g)*heat, color.b+(1-color.b)*heat);
        appearance.setXYZ(cursor, diameter * sizeScale * (style.type===4?streakScale:1), style.alpha * gain * envelope * twinkle * fade ** 1.6, style.type);
        turbulence.setX(cursor,style.curl??0);
        cursor++;
      }
    }
  }

  return {
    reset() { cursor = 0; },
    note(note, time, options) {
      if (note.age < 0 || options.intensity <= 0 || options.count <= 0) return;
      const gain = options.intensity * (options.particleGain ?? 1) * (.55 + .45 * note.velocity);
      const upright = !!options.upright;
      sizeScale = options.particleSize ?? 1;streakScale=1+.5*(options.streaklets??0);
      uniforms.flowClock.value=time;
      // streams that travel up the note lane reach as far as it runs (laneLength from the camera, 2026-11-24);
      // bursts at the key (sparks, fireworks, fireflies, mist, debris) keep their size
      const lane={reach:Math.max(1,(options.laneLength??.572)/.572)};
      const profile=profiles[options.particleProfile];
      if(profile){
        const amount=gain*(profile.type===2?(options.smokeOpacity??1):1);
        emit(note,note.age,profile,options.count,amount,0,upright,lane);
        if(options.particleProfile!=='explode'){
          const last=Math.floor(Math.min(note.age,note.holdEnd-note.on)/.12);
          for(let j=Math.max(1,Math.ceil((note.age-profile.life)/.12));j<=last;j++)emit(note,note.age-j*.12,profile,options.count*.5,amount,j,upright,lane);
        }
      }
      if(options.streaklets>0)emit(note,note.age,CASCADE,options.count*options.streaklets,gain,0,upright,lane);
      const burstMod = {
        sparks: { count: options.sparkCount ?? 1, spread: options.sparkSpread ?? 1, size: options.sparkSize ?? 1, lift: options.sparkLift ?? 1 },
        fireflies: { count: options.moteCount ?? 1, spread: options.moteSpread ?? 1, size: options.moteSize ?? 1 },
        mist: { spread: options.mistSpread ?? 1 },
        fireworks: { count: options.fireworksCount ?? 1, spread: options.fireworksSpread ?? 1, size: options.fireworksSize ?? 1 },
      };
      const modOf = key => ({ count: options[key + 'Count'] ?? 1, size: options[key + 'Size'] ?? 1, spread: options[key + 'Spread'] ?? 1, lift: options[key + 'Lift'] ?? 1 });
      for (const name of BURSTS) {
        if (!options[name]) continue;
        const m = burstMod[name];
        emit(note, note.age, LAYER[name], options.count * (m?.count ?? 1), gain*(options[name+'Gain']??1)*(name==='mist'?(options.smokeOpacity??1):1),0,upright,m);
      }
      if(options.cascade){
        const m={...modOf('cascade'),...lane}, cg=gain*(options.cascadeGain??1);
        emit(note,note.age,CASCADE_DROP,options.count*m.count,cg,0,upright,m);
        emit(note,note.age-.12,CASCADE_DROP,options.count*.55*m.count,cg*.75,15,upright,m);   // a second, softer wave
        emit(note,note.age-.16,LAYER.fireflies,options.count*.6*m.count,cg*.55,17,upright,m);
      }
      if(options.dissolve){
        const style=DEBRIS[options.debrisStyle]??DEBRIS.crystal;
        const last=Math.floor(Math.min(note.age,(note.off??note.holdEnd)-note.on)/.04);
        const first=Math.max(0,Math.floor((note.age-style.life)/.04)+1);
        const m=modOf('dissolve');
        for(let slot=first;slot<=last;slot++)emit(note,note.age-slot*.04,style,options.count*m.count,gain*(options.dissolveGain??1),slot+701,upright,m);
      }
      if (options.fountain) {
        const fm = {...modOf('fountain'), ...lane};
        const last = Math.floor(Math.min(note.age, note.holdEnd - note.on) / FOUNTAIN_INTERVAL);
        const first = Math.max(0, Math.floor((note.age - LAYER.fountain.life) / FOUNTAIN_INTERVAL) + 1);
        for (let slot = first; slot <= last; slot++) {
          emit(note, time - (note.on + slot * FOUNTAIN_INTERVAL), LAYER.fountain, options.count * fm.count, gain * (options.fountainGain ?? 1), slot + 1, upright, fm);
        }
      }
    },
    flush() {
      geometry.setDrawRange(0, cursor);
      if (!cursor) return;
      turbulence.clearUpdateRanges();turbulence.addUpdateRange(0,cursor);turbulence.needsUpdate=true;
      for (const attr of [position, tint, appearance]) {
        attr.clearUpdateRanges(); attr.addUpdateRange(0, cursor * 3); attr.needsUpdate = true;
      }
    },
  };
}
