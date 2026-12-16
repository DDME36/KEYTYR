import {sabers,saberVideos} from './studio-catalog.mjs';
import {sampleClip} from './studio-media.mjs';
import {fieldShader} from './studio-field.mjs';
import * as THREE from 'three';

const MAX_NOTES = 16;
const DEPTH = .58;
const HIT_UV = .28;
const fragmentShader = `
varying vec2 vUv;
uniform int saberStyle;
uniform bool videoMode,waterLight,goo;
uniform sampler2D saberMap;
uniform float rays,fireOpacity;
uniform vec3 impactColors[16];
${fieldShader}
uniform float span;
uniform float clock;
uniform float strength;
uniform float lineSpread;
uniform float flameHeight;
uniform float flameSpeed;
uniform float flameGain;
uniform float electricGain;
uniform bool flare;
uniform bool electric;
uniform bool flameOn;
uniform bool upright;
uniform int count;
uniform vec4 notes[${MAX_NOTES}];
uniform vec3 palette[7];

float SaberNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  vec4 h = fract(sin(vec4(dot(i,vec2(127.1,311.7)),dot(i+vec2(1,0),vec2(127.1,311.7)),dot(i+vec2(0,1),vec2(127.1,311.7)),dot(i+1.0,vec2(127.1,311.7)))) * 43758.5453);
  return mix(mix(h.x,h.y,f.x),mix(h.z,h.w,f.x),f.y);
}
void main() {
  float x = vUv.x * span;
  float z = (vUv.y - ${HIT_UV}) * ${DEPTH};
  float wave = 0.0;
  float energy = 0.0;
  vec3 dye = vec3(0.0);
  float tongues = 0.0;
  float heat = 0.0;float fluid=0.;float beams=0.;
  float wideEnergy = 0.0;
  vec3 wideDye = vec3(0.0);
  float spreadSafe = max(lineSpread, 0.35);
  float wideFalloff = 9.5 / sqrt(spreadSafe);
  for (int i = 0; i < ${MAX_NOTES}; i++) {
    if (i >= count) break;
    vec4 note = notes[i];
    float dx = x - note.x;
    float age = note.w;
    float wavefront = exp(-abs(abs(dx) - age * 0.31) * 72.0) * exp(-age * 5.0);
    float local = exp(-abs(dx) * 28.0) * note.y;
    energy += local + wavefront * note.y * 0.24;
    float wideTerm = exp(-abs(dx) * wideFalloff) * note.y;
    wideEnergy += wideTerm;
    wideDye += impactColors[i] * wideTerm;
    if(goo && z>0.){for(int j=0;j<5;j++){
      float h=fract(clock*.78+float(j)*.207+note.x)*.16;
      vec2 q=vec2(dx+.008*sin(22.*h+float(j)),z-h);
      fluid+=note.y*.000055/(dot(q,q)+.00001);
    }}
    beams+=note.y*exp(-abs(dx-.14*z)*180.)*exp(-max(0.,z)*16.);
    dye += impactColors[i] * (local + wavefront * note.y * 0.24);
    wave += (sin(dx * 141.0 - clock * 22.0) * local
      + cos(dx * 211.0 + clock * 29.0) * wavefront * note.y * 0.47) * 0.003;
    if (flameOn && z >= 0.0) {
      float phase = note.x * 64.0 + clock * flameSpeed * 5.0;
      float height = (0.126 + 0.15 * min(1.0, note.y * 1.35))
        * (0.86 + 0.13 * sin(phase) + 0.10 * sin(phase * 1.62));
      height *= flameHeight;
      float progress = z / max(height,.0001);
      float drift = z * (0.09 * sin(phase + z * 22.0) + 0.045 * sin(phase * 1.7 - z * 41.0));
      float width = max(0.001, 0.023 * (1.0 - clamp(progress, 0.0, 1.0) * 0.90));
      vec2 flow = vec2(dx * 105.0 + note.x * 51.0, z * 25.0 - clock * flameSpeed * 2.4);
      float turbulence = SaberNoise(flow) * .65 + SaberNoise(flow * 2.1) * .35;
      float tornEdge = abs(dx - drift + (turbulence - .5) * width * 1.25);
      float edgeProfile = 1.0 - smoothstep(width * .08, width, tornEdge);
      float ignition = smoothstep(-.015,.055,age-z*.48);
      float a = ignition * edgeProfile * (1.0 - smoothstep(0.35, 1.05, progress)) * sqrt(note.y);
      float fork = exp(-abs(dx + width * 0.78 + drift * 0.82) / (width * 0.45))
        * (1.0 - smoothstep(0.12, 0.68, progress)) * note.y;
      tongues += (a + ignition * fork * 0.57) * 2.3;
      heat += 1.5 * a * (1.0 - smoothstep(0.04, 0.72, progress)) * (1.0 - smoothstep(width * .04, width * .65, abs(dx - drift)));
    }
  }
  vec3 color = mix(vec3(0.45, 0.71, 0.86), dye / max(energy, 0.001), min(energy, 1.0) * 0.86);
  float edge = smoothstep(0.0, 0.015, x) * (1.0 - smoothstep(span - 0.015, span, x));
  float focus = min(energy, 1.7);
  float wideFocus = min(wideEnergy, 2.0);
  vec3 wideColor = mix(color, wideDye / max(wideEnergy, 0.001), min(wideEnergy, 1.0) * 0.9);
  float height = electric ? clamp(wave, -0.009, 0.009) : 0.0;
  if(saberStyle==1 || saberStyle==3)height+=(SaberNoise(vec2(x*(saberStyle==3?720.:145.),clock*(saberStyle==3?20.:9.)))-.5)*(saberStyle==3?.002:.007);
  float distanceToLine = abs(z - height);
  float core = exp(-distanceToLine * 840.0);
  float halo = exp(-distanceToLine * ((72.0 - 25.0 * focus) / mix(1.0, spreadSafe, 0.55)));
  float broad = exp(-distanceToLine * (21.0 / spreadSafe));
  float wash = exp(-distanceToLine * (9.0 / spreadSafe));
  float lineAlpha = (flare || electric ? 0.56 : 0.18) + (flare ? 0.47 : 0.26) * focus;
  float alpha = core * lineAlpha + halo * (0.14 + 0.48 * focus)
    + broad * wideFocus * (flare ? 0.34 : 0.14)
    + wash * wideFocus * (flare ? 0.24 : 0.0);
  color = mix(color, wideColor, clamp((broad * 0.65 + wash * 0.9) * wideFocus, 0.0, 1.0));
  color = mix(color, vec3(0.92, 0.98, 1.0), core * 0.72);
  if (electric) {
    float tick = floor(clock * 18.0);
    float j1 = SaberNoise(vec2(x * 64.0 + tick * 7.3, tick * 3.1)) - 0.5;
    float j2 = SaberNoise(vec2(x * 165.0 - tick * 11.7, tick * 5.7)) - 0.5;
    float envE = clamp(focus * 1.15, 0.0, 1.6);
    float boltA = (j1 * 0.028 + j2 * 0.012) * (0.4 + 0.9 * envE);
    float boltB = -(j1 * 0.018 - j2 * 0.015) * (0.35 + 0.9 * envE);
    float arcA = exp(-abs(z - boltA) * 320.0) * smoothstep(0.06, 0.40, envE);
    float arcB = exp(-abs(z - boltB) * 420.0) * smoothstep(0.16, 0.70, envE) * 0.78;
    float crackle = (arcA + arcB) * electricGain;
    float arcHalo = (exp(-abs(z - boltA) * 85.0) + exp(-abs(z - boltB) * 105.0) * 0.6) * smoothstep(0.08, 0.50, envE) * 0.34 * electricGain;
    vec3 arcCol = mix(color, vec3(0.86, 0.97, 1.0), 0.72);
    color = mix(color, arcCol, clamp(crackle * 0.85, 0.0, 1.0));
    alpha += crackle * 1.05 + arcHalo;
  }
  vec3 flameColor = mix(vec3(1.0, 0.16, 0.03), vec3(1.0, 0.92, 0.52), min(1.0, heat * 1.55));
  tongues *= fireOpacity * flameGain * 1.32;
  color = (color * alpha + flameColor * tongues) / max(alpha + tongues, 0.001);
  alpha += tongues;
  if(saberStyle==2 || saberStyle==4){
    float fog=exp(-distanceToLine*(saberStyle==2?32.:56.))*(.3+.7*SaberNoise(vec2(x*18.,z*42.-clock*.9)));
    alpha+=fog*(saberStyle==2?.75:.45);color=mix(color,vec3(.64,.80,1.),fog*.3);
  }
  if(saberStyle==5)alpha=core*(.66+focus)+halo*.07;
  if(videoMode){vec3 clip=texture2D(saberMap,vec2(vUv.x,clamp(.5+z/.12,0.,1.))).rgb;
    alpha=dot(clip,vec3(.24,.57,.19))*(1.+focus)+tongues; color=mix(color,clip,.4);}
  if(waterLight && z>0.){float caustic=GenCausticsCShader(vec2(x,z)*65.,clock)*focus*exp(-z*9.);
    alpha+=caustic*.7;color=mix(color,vec3(.25,.79,1.),min(.65,caustic));}
  if(z>0.)alpha+=rays*beams+.6*smoothstep(.8,1.4,fluid);
  vec3 hdrColor = color * (1.0 + (flare ? (core * 0.62 + halo * 0.28) * min(focus, 1.35) : 0.0));
  float vFade = smoothstep(0.0, 0.08, vUv.y) * (1.0 - smoothstep(0.92, 1.0, vUv.y));
  float skirt = (upright ? smoothstep(-0.014, 0.0, z) : 1.0) * vFade;
  gl_FragColor = vec4(hdrColor, min(1.0, alpha * edge * strength * skirt));
  #include <colorspace_fragment>
}`;

export function createStrikeLine(group, plane, left, right, line, height, palette) {
  const noteData = Array.from({length:MAX_NOTES}, () => new THREE.Vector4());
  const impactColors=Array.from({length:MAX_NOTES},()=>new THREE.Color());
  const uniforms = {
    impactColors:{value:impactColors},saberStyle:{value:0},rays:{value:0},fireOpacity:{value:1},goo:{value:false},waterLight:{value:false},videoMode:{value:false},saberMap:{value:null},
    span:{value:right - left}, clock:{value:0}, strength:{value:1}, lineSpread:{value:1.35}, flameHeight:{value:1}, flameSpeed:{value:1}, flameGain:{value:1}, electricGain:{value:1},
    flare:{value:true}, electric:{value:true}, flameOn:{value:false}, upright:{value:false},
    count:{value:0}, notes:{value:noteData}, palette:{value:palette},
  };
  const material = new THREE.ShaderMaterial({
    uniforms, transparent:true, depthWrite:false, toneMapped:false, blending:THREE.AdditiveBlending, side:THREE.DoubleSide,
    vertexShader:`
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader,
  });
  const mesh = new THREE.Mesh(plane, material);
  mesh.position.set((left + right) / 2, height + .0015, line - (.5 - HIT_UV) * DEPTH);
  mesh.scale.set(right - left, 1, DEPTH);
  mesh.renderOrder = 1;
  group.add(mesh);

  return {
    reset(time, options) {
      uniforms.saberStyle.value=Math.max(0,sabers.indexOf(options.saberStyle));
      uniforms.waterLight.value=!!options.waterLight;uniforms.goo.value=options.particleProfile==='gooey';
      uniforms.rays.value=options.rays??0;uniforms.fireOpacity.value=options.smokeOpacity??1;
      uniforms.videoMode.value=options.saberMode==='video';
      uniforms.saberMap.value=uniforms.videoMode.value?sampleClip('saber-'+(1+Math.max(0,saberVideos.indexOf(options.saberVideo))),time):null;
      mesh.visible = (options.flare || options.electric || options.flame || uniforms.saberStyle.value || uniforms.videoMode.value || options.waterLight || uniforms.goo.value || options.rays) && options.intensity > 0;
      uniforms.clock.value = time;
      uniforms.strength.value = options.intensity * (options.lineGain ?? .65);
      uniforms.lineSpread.value = options.lineSpread ?? 1.35;
      uniforms.flameHeight.value = options.flameHeight ?? 1;
      uniforms.flameSpeed.value = options.flameSpeed ?? 1;
      uniforms.flameGain.value = options.flameGain ?? 1;
      uniforms.electricGain.value = options.electricGain ?? 1;
      uniforms.flare.value = options.flare;
      uniforms.electric.value = options.electric;
      uniforms.flameOn.value = options.flame;
      uniforms.upright.value = !!options.upright;
      uniforms.count.value = 0;
    },
    light(x, amount, colorIndex, age, dye) {
      const index = uniforms.count.value;
      if (!mesh.visible || index >= MAX_NOTES) return;
      impactColors[index].copy(dye??palette[colorIndex]);
      noteData[index].set(x - left, amount, colorIndex, age);
      uniforms.count.value++;
    },
  };
}
