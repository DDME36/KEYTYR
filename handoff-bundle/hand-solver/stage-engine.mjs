import { createPianoReflection } from './piano-reflection.mjs?v=mirror-4';
import { createGrandAction } from './grand-action.mjs?v=grand2';
import { palettes } from './studio-catalog.mjs';
// Cinema 3D Render Engine for KEYTYR (Tauri-ready, offline Three.js r170)
import * as THREE from 'three';
import { createKeyFinishes } from './key-finishes.mjs';
import { createKeyModels } from './key-models.mjs';
import { GLTFLoader } from '../character-viewer/vendor/loaders/GLTFLoader.js';
import { setupCorrectives } from '../hand-workshop/correctives.mjs?v=n7lab';
import { createHandAppearance, naturalRigForStyle } from './hand-appearance.mjs?v=n7lab';
import { sampleMotion, decayIdleResumeBlend } from './motion-player.mjs?v=4';
import { createFallingNotes, NOTE_COLORS, resolveThemeEnds } from './falling-notes.mjs?v=fx4';
import { formatNoteName } from './studio-media.mjs?v=labels-1';
import { presetOptions } from './effect-presets.mjs?v=fx4';
import { sampleEffectTimeline } from './effect-timeline.mjs?v=fx4';

// key light starts steep overhead-left so hands cast clear concert shadows onto the keys below
export const LIGHT_DEFAULTS = Object.freeze({ shadow: 1, contact: 0.90, soft: 0.26, angle: -30, height: 64, key: 1, rim: 1, fill: 1, ambient: 1, sss: 1, dof: 0.0, ao: 0.72, keyTemp: 0, dofFocus: 0, env: 1 });
export const LIGHTING_MOODS = {
  recital: {
    label: 'ห้องซ้อม',
    bg: '#000000',   // the default look starts pitch black above the piano (user 2026-11-23); was #111111
    keyColor: 0xffecdc, keyIntensity: 2.65,
    rimColor: 0xfff4ea, rimIntensity: 0.16,
    fillColor: 0xf2f4ff, fillIntensity: 0.12,
    hemiSky: 0xfff5ea, hemiGround: 0x32251d, hemiIntensity: 0.18,
    envIntensity: 0.18,
  },
  'concert-noir': {
    label: 'Concert Noir',
    bg: '#05070a',
    keyColor: 0xffe4c4, keyIntensity: 5.2,
    rimColor: 0x7cb0ff, rimIntensity: 0.26,
    fillColor: 0xcbd9f5, fillIntensity: 0.05,
    hemiSky: 0x8ea9d4, hemiGround: 0x16100c, hemiIntensity: 0.11,
    envIntensity: 0.30,
  },
  'warm-recital': {
    label: 'Warm Recital',
    bg: '#160e09',
    keyColor: 0xffcb96, keyIntensity: 5.8,
    rimColor: 0xff9b5c, rimIntensity: 0.38,
    fillColor: 0xffe4c8, fillIntensity: 0.07,
    hemiSky: 0xffd5ad, hemiGround: 0x2c170c, hemiIntensity: 0.14,
    envIntensity: 0.34,
  },
  'midnight-neon': {
    label: 'Midnight Neon',
    bg: '#070d1e',
    keyColor: 0xd4e6ff, keyIntensity: 4.3,
    rimColor: 0x4f8eff, rimIntensity: 0.90,
    fillColor: 0x7fa4eb, fillIntensity: 0.07,
    hemiSky: 0x5c88f2, hemiGround: 0x120d22, hemiIntensity: 0.14,
    envIntensity: 0.27,
  },
  'studio-clean': {
    label: 'Clean Studio',
    bg: '#19222c',
    keyColor: 0xfff7ed, keyIntensity: 4.6,
    rimColor: 0xc2dcff, rimIntensity: 0.38,
    fillColor: 0xf4f7fc, fillIntensity: 0.20,
    hemiSky: 0xebf2ff, hemiGround: 0x322a25, hemiIntensity: 0.26,
    envIntensity: 0.42,
  },
};

export const CAMERA_PRESETS = {
  hammerClose: {label:'หัวค้อน',target:[.135,.069,-.395],distance:.19,yaw:.23,pitch:.52,fov:32},
  bassCross: {label:'สายไขว้',target:[-.263,.075,-.4],distance:.31,yaw:.33,pitch:.64,fov:36},
  action: {label:'กลไกแกรนด์',target:[.038,.066,-.406],distance:.49,yaw:1.01,pitch:.67,fov:40},
  grand: {label:'เต็มตัวเปียโน',target:[0,-.075,-.65],distance:3.32,yaw:1.01,pitch:.46,fov:40},
  concert22:   { label: 'คอนเสิร์ต (22°)', target: [0, 0.01, -0.22], distance: 2.15, yaw: 0.0, pitch: 1.48, fov: 22 },
  concert45:   { label: 'คอนเสิร์ต 45°', target: [0, 0.01, -0.09], distance: 1.12, yaw: 0.0, pitch: 0.72, fov: 36 },
  top:         { label: 'เหนือคีย์',     target: [0, 0.008, -0.225], distance: 0.85, yaw: 0, pitch: 1.54, fov: 36 },
  vertical916: { label: 'แนวตั้ง 9:16',  target: [0, 0.015, -0.22], distance: 1.18, yaw: 0.0, pitch: 0.92, fov: 44 },
  sideCinema:  { label: 'มุมข้าง',      target: [0.04, 0.018, -0.04], distance: 0.62, yaw: 1.05, pitch: 0.34, fov: 34 },
  dorsalDetail: {label:'หลังมือกลางแป้น',target:[.068,.033,.007],distance:.28,yaw:.01,pitch:1.25,fov:32},
  fingerDetail: {label:'ปลายนิ้วกลางแป้น',target:[.057,.031,-.066],distance:.202,yaw:2.72,pitch:.44,fov:32},
  closeup:     { label: 'โคลสอัพ',      target: [0.06, 0.015, -0.05], distance: 0.36, yaw: 0.42, pitch: 0.56, fov: 34 },
  overlayMatch:{ label: 'ทับเปียโนจริง', target: [0, 0.01, -0.14], distance: 1.04, yaw: 0.0, pitch: 1.48, fov: 34 },
};

function createStudioEnvironment(renderer) {
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(0x04060a);
  const disposables = [];

  // High-resolution architectural concert-hall dome: warm acoustic wood ceiling ribs, gallery glow & dark stage bounce
  // so metallic harp struts, brass pedals, ebony lacquer, and skin sheen read like a real filmed recital hall.
  const domeCanvas = document.createElement('canvas');
  domeCanvas.width = 1024; domeCanvas.height = 512;
  const dctx = domeCanvas.getContext('2d');
  const vGrad = dctx.createLinearGradient(0, 0, 0, 512);
  vGrad.addColorStop(0.00, '#05080e');   // deep hall vault
  vGrad.addColorStop(0.24, '#0c1018');   // upper acoustic dome
  vGrad.addColorStop(0.44, '#1b1510');   // warm timber gallery upper wall
  vGrad.addColorStop(0.54, '#241b13');   // warm acoustic wood horizon glow
  vGrad.addColorStop(0.66, '#140f0b');   // lower dark walnut stage surround
  vGrad.addColorStop(1.00, '#070605');   // stage floor bounce
  dctx.fillStyle = vGrad;
  dctx.fillRect(0, 0, 1024, 512);

  // Subtle architectural ceiling ribs & warm acoustic slat variation (gives liquid-metal specular depth on curves)
  for (let i = 0; i < 16; i++) {
    const x = (i / 16) * 1024;
    const rib = dctx.createLinearGradient(x, 0, x + 48, 0);
    rib.addColorStop(0.0, 'rgba(255, 224, 186, 0.00)');
    rib.addColorStop(0.5, 'rgba(255, 224, 186, 0.055)');
    rib.addColorStop(1.0, 'rgba(255, 224, 186, 0.00)');
    dctx.fillStyle = rib;
    dctx.fillRect(x, 36, 48, 220);
  }
  // Soft recessed gallery cove lights around the hall perimeter
  for (const [cx, cy, rx, ry, col] of [
    [160, 225, 110, 42, 'rgba(255, 206, 148, 0.24)'],
    [420, 210, 120, 46, 'rgba(210, 226, 255, 0.16)'],
    [700, 215, 130, 44, 'rgba(255, 210, 158, 0.22)'],
    [910, 228, 100, 38, 'rgba(218, 230, 255, 0.15)'],
  ]) {
    dctx.save();
    dctx.translate(cx, cy);
    dctx.scale(1, ry / rx);
    const rg = dctx.createRadialGradient(0, 0, 4, 0, 0, rx);
    rg.addColorStop(0, col);
    rg.addColorStop(1, 'rgba(0, 0, 0, 0)');
    dctx.fillStyle = rg;
    dctx.beginPath();
    dctx.arc(0, 0, rx, 0, Math.PI * 2);
    dctx.fill();
    dctx.restore();
  }
  // Soft overhead skylight diffusion band
  const ceilBand = dctx.createLinearGradient(0, 42, 0, 184);
  ceilBand.addColorStop(0, 'rgba(225, 234, 248, 0)');
  ceilBand.addColorStop(0.5, 'rgba(244, 236, 224, 0.26)');
  ceilBand.addColorStop(1, 'rgba(225, 234, 248, 0)');
  dctx.fillStyle = ceilBand;
  dctx.fillRect(0, 42, 1024, 142);

  const domeTex = new THREE.CanvasTexture(domeCanvas);
  domeTex.colorSpace = THREE.SRGBColorSpace;
  disposables.push(domeTex);
  const dome = new THREE.Mesh(
    new THREE.SphereGeometry(12, 48, 24),
    new THREE.MeshBasicMaterial({ map: domeTex, side: THREE.BackSide })
  );
  envScene.add(dome);

  // Feathered softbox gradient texture so specular reflections roll off smoothly across beveled keys & rim.
  const sbCanvas = document.createElement('canvas');
  sbCanvas.width = 128; sbCanvas.height = 128;
  const sctx = sbCanvas.getContext('2d');
  const sbGrad = sctx.createRadialGradient(64, 64, 8, 64, 64, 64);
  sbGrad.addColorStop(0.0, 'rgba(255,255,255,1)');
  sbGrad.addColorStop(0.45, 'rgba(255,255,255,0.68)');
  sbGrad.addColorStop(0.78, 'rgba(255,255,255,0.16)');
  sbGrad.addColorStop(1.0, 'rgba(255,255,255,0)');
  sctx.fillStyle = sbGrad;
  sctx.fillRect(0, 0, 128, 128);
  const sbTex = new THREE.CanvasTexture(sbCanvas);
  disposables.push(sbTex);

  const addSoftbox = (hex, power, w, h, pos, look = [0, 0, -0.1]) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(hex).multiplyScalar(power),
        alphaMap: sbTex,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      })
    );
    mesh.position.set(...pos);
    mesh.lookAt(...look);
    envScene.add(mesh);
  };
  addSoftbox(0xfff2e0, 3.4, 4.8, 2.8, [0.30, 4.4, 0.75]);        // focused warm concert canopy (keeps shadows crisp)
  addSoftbox(0xffffff, 8.8, 6.0, 0.32, [0.0, 4.3, -0.45]);       // crisp specular line for ebony bevels, strings & gold harp
  addSoftbox(0xbcd8ff, 1.9, 5.2, 2.0, [-3.6, 3.6, -2.2]);        // cool architectural clerestory bounce
  addSoftbox(0xffd4a3, 1.8, 4.8, 2.0, [3.6, 3.3, -2.0]);         // warm chandelier opposite gallery bounce
  addSoftbox(0xe8eef8, 1.0, 4.2, 1.6, [0.0, 3.8, 2.2]);          // subtle elevated front fill (zero depressed-key glare)
  addSoftbox(0x3e2d1e, 1.3, 5.4, 5.4, [0, -2.4, 0.2]);           // warm walnut stage under-bounce

  const rt = pmrem.fromScene(envScene, 0.04);
  envScene.traverse(o => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } });
  disposables.forEach(t => t.dispose());
  return { texture: rt.texture, dispose: () => { rt.dispose(); pmrem.dispose(); } };
}

// Sweep a tapered ebony key with a generous rolled nose and narrower side fillets.
// Each ring shares the straight run with its corner arcs, with continuous normals.
function ebonyCrown(key) {
  const [w,h,d] = key.geometry.sizeM;
  const halfTop = Math.max(...key.geometry.verticesLocalM.filter(v=>v[1]>0).map(v=>v[0]));
  const pos=[], normals=[], faces=[];
  const segments=6, stride=4*(segments+1);
  function ring(y, inset, tilt) {
    const rise=y/h, half=THREE.MathUtils.lerp(w/2,halfTop,rise)-.00145*inset;
    const front=d/2-.00115*rise-.0036*inset, back=-d/2+.0008*inset;
    for (let q=0;q<4;q++) {
      const nose=q<2, radius=(nose ? .0022 : .00095)*(1-.55*inset);
      const cx=(q===0||q===3?1:-1)*(half-radius);
      const cz=nose?front-radius:back+radius;
      for(let j=0;j<=segments;j++){
        const a=(q+j/segments)*Math.PI/2, x=Math.cos(a), z=Math.sin(a);
        pos.push(cx+radius*x,y-h/2,cz+radius*z);
        const slope=Math.abs(x)*(w/2-halfTop)/h+Math.max(z,0)*.00115/h;
        const n=new THREE.Vector3(x*Math.cos(tilt),Math.sin(tilt)+slope*Math.cos(tilt),z*Math.cos(tilt)).normalize();
        normals.push(n.x,n.y,n.z);
      }
    }
  }
  ring(0,0,0);
  for(let j=0;j<=9;j++){
    const a=j*Math.PI/18;
    ring(h-.0037*(1-Math.sin(a)),1-Math.cos(a),a);
  }
  const last=pos.length/3-stride;
  for(let i=0;i<last;i++){
    const j=(i+1)%stride===0?i-stride+1:i+1;
    faces.push(i,i+stride,j,j,i+stride,j+stride);
  }
  const bottom=pos.length/3;
  for(let i=0;i<stride;i++){
    pos.push(...pos.slice(i*3,i*3+3));
    normals.push(0,-1,0);
  }
  for(let i=1;i<stride-1;i++) faces.push(last,last+i+1,last+i,bottom,bottom+i,bottom+i+1);
  const geo=new THREE.BufferGeometry();
  geo.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));
  geo.setAttribute('normal',new THREE.Float32BufferAttribute(normals,3));
  geo.setIndex(faces);
  return geo;
}

// Short fibres in a repeatable greyscale weave. Mipmaps keep the pile stable at distance.
function feltTexture() {
  const canvas=document.createElement('canvas');
  canvas.width=512; canvas.height=48;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle='#ccc'; ctx.fillRect(0,0,512,48);
  let seed=817;
  function random(){ seed=(Math.imul(seed,1664525)+1013904223)>>>0; return seed/4294967296; }
  for(let i=0;i<14500;i++){
    const x=random()*512,y=random()*48;
    ctx.strokeStyle=random()<.52?'rgba(64,64,64,.36)':'rgba(255,255,255,.6)';
    ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(x+random()*5-2.5,y+random()*4-2); ctx.stroke();
  }
  const tex=new THREE.CanvasTexture(canvas);
  tex.wrapS=THREE.RepeatWrapping; tex.repeat.x=12; tex.anisotropy=4;
  return tex;
}

// Render-only crown. Keep the solver's top plane, shoulder cuts and moving pivot.
function keyCrown(key) {
  if (!key.white) return ebonyCrown(key);
  const [w,h,d] = key.geometry.sizeM;
  const verts = key.geometry.verticesLocalM;
  const top = verts.filter(v => v[1] > 0);
  const rear = top.filter(v => v[2] < -d/2 + 1e-6).map(v => v[0]);
  const bevel = .00038;
  const side = w/2 - bevel;
  const l = Math.min(...rear) + bevel, r = Math.max(...rear) - bevel;
  const z = d/2 - bevel;
  const shoulder = -(top.find(v => Math.abs(v[2]) < d/2 - 1e-6)?.[2] ?? 0) - bevel;
  const radius = .00086;
  const path = new THREE.Shape();
  path.moveTo(l,z);
  path.lineTo(r,z);
  if (r < side-1e-6) { path.lineTo(r,shoulder); path.lineTo(side,shoulder); }
  path.lineTo(side,-z+radius);
  path.quadraticCurveTo(side,-z,side-radius,-z);
  path.lineTo(-side+radius,-z);
  path.quadraticCurveTo(-side,-z,-side,-z+radius);
  if (l > -side+1e-6) { path.lineTo(-side,shoulder); path.lineTo(l,shoulder); }
  path.closePath();
  const geo = new THREE.ExtrudeGeometry(path,{depth:h-2*bevel,bevelSize:bevel,
    bevelThickness:bevel,bevelSegments:4,curveSegments:4});
  geo.rotateX(-Math.PI/2).translate(0,-h/2+bevel,0);
  geo.clearGroups();
  return geo;
}

// Rounded lacquer rails in plan view, with a rolled highlight around the top.
function buildPianoCaseGroup(layout) {
  // One datum for the case, felt and outermost key clearances (metres).
  const whites = layout.keys.filter(k => k.white);
  const halfSpan = Math.max(...whites.map(k => Math.abs(k.restPositionM[0]) + k.geometry.sizeM[0]/2));
  const rear = Math.min(...whites.map(k => k.restPositionM[2] - k.geometry.sizeM[2]/2));
  const front = Math.max(...whites.map(k => k.restPositionM[2] + k.geometry.sizeM[2]/2));
  const inner = halfSpan + .0012;
  const outer = inner + .028;
  const feltBack = rear - .008;
  const nose = front + .007;
  const group = new THREE.Group();
  const ebonyLacquer = new THREE.MeshPhysicalMaterial({
    color: 0x0e0f14, roughness: 0.24, metalness: 0.02, specularIntensity: .56,
    clearcoat: .72, clearcoatRoughness: .16, envMapIntensity: 0.72,
  });
  const soundboardDeck = new THREE.MeshPhysicalMaterial({
    color: 0x0b0c10, roughness: 0.26, metalness: 0.01, specularIntensity: .48,
    clearcoat: 0.64, clearcoatRoughness: 0.19, envMapIntensity: 0.62,
  });
  const pile = feltTexture();
  const crimsonFelt = new THREE.MeshStandardMaterial({
    color: 0x95283d, emissive: 0x3a0711, roughness: .99, metalness: 0,
    map: pile, bumpMap: pile, bumpScale: .00009,
  });
  // Extrude in plan, with the bevel included in each finished dimension.
  function panel(name, path, top, bottom, bevel, mat) {
    const geo = new THREE.ExtrudeGeometry(path, {
      depth: top-bottom-2*bevel, bevelThickness: bevel, bevelSize: bevel,
      bevelSegments: 5, curveSegments: 24,
    }).rotateX(-Math.PI/2);
    const panelMesh = new THREE.Mesh(geo, mat);
    panelMesh.name = name;
    panelMesh.position.y = bottom + bevel;
    panelMesh.receiveShadow = true;
    group.add(panelMesh);
  }

  // Carry the bent rim all the way to the keyslip. No separate undertray
  // projecting past the cheeks when viewed along the keyboard.
  const rim = new THREE.Shape();
  const edge = .0015, x = outer-edge, z = -nose+edge;
  rim.moveTo(-x,z+.006);
  rim.quadraticCurveTo(-x,z,-x+.006,z);
  rim.lineTo(x-.006,z);
  rim.quadraticCurveTo(x,z,x,z+.006);
  rim.lineTo(x,.37);
  rim.bezierCurveTo(x,.69,.20,.55,.105,.87);
  rim.bezierCurveTo(-.025,1.31,-x,1.23,-x,.91);
  rim.closePath();
  panel('bent-rim',rim,-.028,-.078,edge,ebonyLacquer);

  const lid = new THREE.Shape();
  const seam = -feltBack + edge;
  lid.moveTo(-x,seam);
  lid.lineTo(x,seam);
  lid.lineTo(x,.37);
  lid.bezierCurveTo(x,.69,.20,.55,.105,.87);
  lid.bezierCurveTo(-.025,1.31,-x,1.23,-x,.91);
  lid.closePath();
  panel('closed-lid',lid,.003,-.028,edge,soundboardDeck);

  // One continuous U-shaped front instead of three rails with exposed ends.
  const lip = new THREE.Shape();
  const gap = inner+edge;
  const inset = -front-.002-edge;
  lip.moveTo(-x,-feltBack-edge);
  lip.lineTo(-x,z+.006);
  lip.quadraticCurveTo(-x,z,-x+.006,z);
  lip.lineTo(x-.006,z);
  lip.quadraticCurveTo(x,z,x,z+.006);
  lip.lineTo(x,-feltBack-edge);
  lip.lineTo(gap,-feltBack-edge);
  lip.lineTo(gap,inset);
  lip.lineTo(-gap,inset);
  lip.lineTo(-gap,-feltBack-edge);
  lip.closePath();
  panel('keyslip',lip,-.011,-.029,edge,ebonyLacquer);

  for (const sign of [-1,1]) {
    const cap = new THREE.Shape();
    const inside = inner+edge;
    cap.moveTo(inside,z+.002);
    cap.quadraticCurveTo(inside,z,inside+.002,z);
    cap.lineTo(x-.006,z);
    cap.quadraticCurveTo(x,z,x,z+.006);
    cap.lineTo(x,-feltBack-edge);
    cap.lineTo(inside,-feltBack-edge);
    cap.closePath();
    const name = sign < 0 ? 'bass-cheek' : 'treble-cheek';
    panel(name,cap,.007,-.012,edge,ebonyLacquer);
    group.getObjectByName(name).scale.x = sign;
  }
  // The felt is also used alone in the keyboard-only views.
  const felt = new THREE.Mesh(new THREE.BoxGeometry(2*inner,.013,rear-feltBack),crimsonFelt);
  felt.position.set(0,.0005,(rear+feltBack)/2);
  felt.name = 'key-felt';
  felt.receiveShadow = true;
  group.add(felt);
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
  emission.depthTexture = new THREE.DepthTexture(1, 1);
  emission.depthTexture.type = THREE.UnsignedIntType;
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
    depthTest: false, depthWrite: false, transparent: false, toneMapped: false, vertexShader,
    uniforms: {
      base: { value: source.texture }, nearGlow: { value: levels[0][1].texture },
      midGlow: { value: levels[1][1].texture }, farGlow: { value: levels[2][1].texture },
      emissionTex: { value: emission.texture },
      depthTex: { value: emission.depthTexture },
      uProjScale: { value: new THREE.Vector2(0.57, 0.32) },
      uAoStrength: { value: 0 },
      uUseAgx: { value: true },
      uExposure: { value: 1.08 },
      dofStrength: { value: 0 }, dofFocus: { value: 0.6 }, dofNear: { value: 0.01 }, dofFar: { value: 20.0 },
      gain: { value: 0.45 }, alphaMode: { value: false },
      film: { value: false }, filmTime: { value: 0 }, filmEnergy: { value: 0 }, filmGrain: { value: 1 }, filmVignette: { value: 1 },
      filmLeak: { value: 1 }, filmHalation: { value: 1 }, filmBars: { value: 0 }, filmRes: { value: new THREE.Vector2(1, 1) },
      leakA: { value: new THREE.Color(1, 0.45, 0.2) }, leakB: { value: new THREE.Color(1, 0.7, 0.35) },
    },
    fragmentShader: `varying vec2 uvOut;
    uniform sampler2D base, nearGlow, midGlow, farGlow, emissionTex, depthTex;
    uniform vec2 uProjScale;
    uniform float uAoStrength, uExposure;
    uniform bool uUseAgx;
    uniform float dofStrength, dofFocus, dofNear, dofFar;
    uniform float gain;
    uniform bool alphaMode;
    // Film look (user 2026-11-27): grain, halation, a soft film grade, edge fringing, vignette, light leaks that take the
    // hands' colours and swell with loud passages, optional 2.39:1 bars. Off for transparent / green-screen passes.
    uniform bool film;
    uniform float filmTime, filmEnergy, filmGrain, filmVignette, filmLeak, filmHalation, filmBars;
    uniform vec2 filmRes;
    uniform vec3 leakA, leakB;
    float fh(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
    float ignNoise(vec2 xy){ return fract(52.9829189 * fract(dot(xy, vec2(0.06711056, 0.00583715)))); }
    float linDepth(vec2 uv) {
      float d = texture2D(depthTex, uv).r;
      if (d >= 0.9999) return dofFar;
      float ndc = d * 2.0 - 1.0;
      return (2.0 * dofNear * dofFar) / max(0.0001, dofFar + dofNear - ndc * (dofFar - dofNear));
    }
    vec3 viewPosFromDepth(vec2 uv, float d) {
      vec2 ndc = uv * 2.0 - 1.0;
      return vec3(ndc * uProjScale * d, -d);
    }
    // Jimenez multi-bounce colored AO approximation: crevices in warm skin stay peachy-warm instead of muddy grey
    vec3 multiBounceAO(float vis, vec3 albedo) {
      vec3 a =  2.0404 * albedo - 0.3324;
      vec3 b = -4.7951 * albedo + 0.6417;
      vec3 c =  2.7552 * albedo + 0.6903;
      return max(vec3(vis), ((vis * a + b) * vis + c) * vis);
    }
    // Dual-scale spiral horizon GTAO with min-delta normal reconstruction (halo-free around fingers, 88 key gaps & harp)
    float computeGTAO(vec2 uv, float vz, float seed) {
      vec2 px = 1.0 / max(filmRes, vec2(1.0));
      float dL = linDepth(uv - vec2(px.x, 0.0));
      float dR = linDepth(uv + vec2(px.x, 0.0));
      float dD = linDepth(uv - vec2(0.0, px.y));
      float dU = linDepth(uv + vec2(0.0, px.y));
      vec3 pC = viewPosFromDepth(uv, vz);
      vec3 dPdx = (abs(dR - vz) < abs(vz - dL))
        ? (viewPosFromDepth(uv + vec2(px.x, 0.0), dR) - pC)
        : (pC - viewPosFromDepth(uv - vec2(px.x, 0.0), dL));
      vec3 dPdy = (abs(dU - vz) < abs(vz - dD))
        ? (viewPosFromDepth(uv + vec2(0.0, px.y), dU) - pC)
        : (pC - viewPosFromDepth(uv - vec2(0.0, px.y), dD));
      vec3 N = normalize(cross(dPdx, dPdy));
      // Projected world-to-UV radius scale at depth vz
      vec2 uvPerM = 0.5 / max(uProjScale * vz, vec2(0.001));
      float microOcc = 0.0, macroOcc = 0.0;
      float rot = seed * 6.2831853;
      const float GOLD = 2.39996323;
      // 6 micro taps (2.0 cm): inter-finger valleys, fingertip contact & gaps between all 88 piano keys
      float rMicroM = 0.021;
      vec2 rMicroUv = clamp(uvPerM * rMicroM, px * 1.5, px * 22.0);
      for (int i = 0; i < 6; i++) {
        float fi = (float(i) + 0.5) / 6.0;
        float ang = rot + float(i) * GOLD;
        vec2 off = vec2(cos(ang), sin(ang)) * sqrt(fi) * rMicroUv;
        vec2 suv = clamp(uv + off, vec2(0.001), vec2(0.999));
        float sd = linDepth(suv);
        if (sd >= dofFar * 0.95) continue;
        vec3 diff = viewPosFromDepth(suv, sd) - pC;
        float dist = length(diff);
        float nd = dot(N, diff / max(dist, 1e-4));
        float fall = smoothstep(rMicroM * 1.7, rMicroM * 0.35, dist);
        microOcc += max(0.0, nd - 0.14) * fall;
      }
      // 6 macro taps (9.5 cm): palm canopy, cast-iron harp struts, dampers & piano inner rim
      float rMacroM = 0.095;
      vec2 rMacroUv = clamp(uvPerM * rMacroM, px * 3.5, px * 46.0);
      for (int i = 0; i < 6; i++) {
        float fi = (float(i) + 0.5) / 6.0;
        float ang = rot + 1.15 + float(i) * GOLD;
        vec2 off = vec2(cos(ang), sin(ang)) * sqrt(fi) * rMacroUv;
        vec2 suv = clamp(uv + off, vec2(0.001), vec2(0.999));
        float sd = linDepth(suv);
        if (sd >= dofFar * 0.95) continue;
        vec3 diff = viewPosFromDepth(suv, sd) - pC;
        float dist = length(diff);
        float nd = dot(N, diff / max(dist, 1e-4));
        float fall = smoothstep(rMacroM * 1.65, rMacroM * 0.35, dist);
        macroOcc += max(0.0, nd - 0.14) * fall;
      }
      float occ = (microOcc * 0.58 + macroOcc * 0.42) / 6.0;
      return 1.0 - clamp(occ * 1.85 * uAoStrength, 0.0, 0.58);
    }
    // Khronos / Blender 5.2 AgX Filmic Tone Mapping (creamy skin highlight rolloff + true champagne gold)
    vec3 agxDefaultContrastApprox(vec3 x) {
      vec3 x2 = x * x;
      vec3 x4 = x2 * x2;
      return + 15.5     * x4 * x2
             - 40.14    * x4 * x
             + 31.96    * x4
             - 6.868    * x2 * x
             + 0.4298   * x2
             + 0.1191   * x
             - 0.00232;
    }
    vec3 agxToneMap(vec3 val) {
      const mat3 agx_mat = mat3(
        0.842479062253094, 0.0423282422610123, 0.0423756549057051,
        0.0784335999999992, 0.878468636469772, 0.0784336,
        0.0792237451477643, 0.0791661274605434, 0.879142973793104
      );
      const mat3 agx_mat_inv = mat3(
        1.19687900512017, -0.0528968517574562, -0.0529716355144438,
        -0.0980208811401368, 1.15190312990417, -0.0980434501171241,
        -0.0990297440797205, -0.0989611768448433, 1.15107367264116
      );
      vec3 v = agx_mat * max(val, vec3(1e-6));
      v = clamp(log2(v), -12.47393, 4.026069);
      v = (v - (-12.47393)) / (4.026069 - (-12.47393));
      v = agxDefaultContrastApprox(v);
      v = agx_mat_inv * v;
      // Subtle Punchy look (matches Blender AgX Medium-High Contrast without over-saturating skin)
      vec3 lw = vec3(0.2126, 0.7152, 0.0722);
      float luma = dot(v, lw);
      v = pow(max(v, vec3(0.0)), vec3(1.07));
      v = clamp(luma + (v - luma) * 1.08, 0.0, 1.0);
      return pow(v, vec3(2.2));
    }
    vec3 acesFallback(vec3 x) {
      return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
    }
    void main() {
      vec4 baseTex = texture2D(base, uvOut);
      vec3 glow = gain > 0.0
        ? texture2D(nearGlow, uvOut).rgb * 0.50 + texture2D(midGlow, uvOut).rgb * 0.32 + texture2D(farGlow, uvOut).rgb * 0.18
        : vec3(0.0);
      vec3 light = glow * gain;
      vec3 src = baseTex.rgb;
      float seed = ignNoise(gl_FragCoord.xy);
      float vz = (uAoStrength > 0.004 || dofStrength > 0.004) && !alphaMode ? linDepth(uvOut) : dofFar;

      // 1) Real-time Dual-Scale GTAO crevice & contact shading (skip glowing falling notes & sky background)
      if (uAoStrength > 0.004 && !alphaMode && vz < dofFar * 0.92) {
        vec3 emPx = texture2D(emissionTex, uvOut).rgb;
        float emMask = smoothstep(0.02, 0.18, max(emPx.r, max(emPx.g, emPx.b)));
        if (emMask < 0.98) {
          float vis = computeGTAO(uvOut, vz, seed);
          vec3 albedoEst = clamp(src / (src + vec3(0.35)), vec3(0.04), vec3(0.95));
          vec3 aoCol = mix(multiBounceAO(vis, albedoEst), vec3(1.0), emMask);
          src *= aoCol;
        }
      }

      // 2) 12-Tap Golden-Angle Vogel Disk Optical Bokeh DoF (creamy Cinema4D blur, razor-sharp hands)
      if (dofStrength > 0.004 && !alphaMode) {
        float delta = abs(vz - dofFocus);
        float coc = smoothstep(0.10, 0.58, delta) * dofStrength;
        if (coc > 0.01 && vz < dofFar) {
          vec2 texel = (coc * 18.0) / max(filmRes, vec2(1.0));
          vec3 acc = src;
          float wSum = 1.0;
          float rot = seed * 6.2831853;
          const float GOLD = 2.39996323;
          for (int i = 0; i < 12; i++) {
            float r = sqrt((float(i) + 0.5) / 12.0);
            float ang = rot + float(i) * GOLD;
            vec2 suv = clamp(uvOut + vec2(cos(ang), sin(ang)) * (r * texel), vec2(0.001), vec2(0.999));
            float sz = linDepth(suv);
            float scoc = smoothstep(0.08, 0.52, abs(sz - dofFocus));
            float depthW = (sz >= vz - 0.08) ? 1.0 : scoc;
            vec3 sCol = texture2D(base, suv).rgb;
            float sLum = dot(sCol, vec3(0.2126, 0.7152, 0.0722));
            // Optical bokeh highlight bloom for distant stage/harp glints
            float bokehW = depthW * (1.0 + 0.30 * smoothstep(0.85, 2.2, sLum));
            acc += sCol * bokehW;
            wSum += bokehW;
          }
          src = acc / wSum;
        }
      }
      if (film) {
        vec2 c = uvOut - 0.5;
        vec2 shift = c * dot(c, c) * 0.012;                            // colour fringing grows toward the corners
        src += vec3(texture2D(base, uvOut + shift).r - baseTex.r, 0., texture2D(base, uvOut - shift).b - baseTex.b);
        light += glow * vec3(1.0, 0.36, 0.16) * 0.55 * filmHalation;   // halation: red bleed around bright light
      }
      vec3 col = max(src + light, vec3(0.0)) * uExposure;
      gl_FragColor = vec4(uUseAgx ? agxToneMap(col) : acesFallback(col), 1.0);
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
      const isPersp = Boolean(camera?.isPerspectiveCamera);
      const dofAmount = (!alphaMode && options.cinemaLook !== false && isPersp) ? Math.max(0, Math.min(1, Number(options.dof) || 0)) : 0;
      const wantDof = dofAmount > 0.004;
      const aoAmount = (!alphaMode && options.cinemaLook !== false && !options.lowPower && isPersp) ? Math.max(0, Math.min(1.2, Number(options.ao ?? 0.72))) : 0;
      const wantAo = aoAmount > 0.004;
      const wantAgx = !alphaMode && options.cinemaLook !== false && !options.lowPower;
      if (!wantBloom && !alphaMode && !wantFilm && !wantDof && !wantAo && !wantAgx) {
        renderer.setClearColor(bgHex, 1);
        renderer.render(scene, camera);
        return;
      }
      renderer.getDrawingBufferSize(size);
      const w = Math.max(1, size.x), h = Math.max(1, size.y);
      const emW = (wantAo || wantDof) ? w : Math.max(1, w >> 1);
      const emH = (wantAo || wantDof) ? h : Math.max(1, h >> 1);
      if (source.width !== w || source.height !== h || emission.width !== emW || emission.height !== emH) {
        source.setSize(w, h);
        emission.setSize(emW, emH);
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

        if (wantBloom || wantDof || wantAo) {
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

          if (wantBloom) {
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
        }
        renderer.toneMapping = THREE.NoToneMapping;
        renderer.setRenderTarget(oldTarget);
        renderer.setClearColor(0x000000, alphaMode ? 0 : 1);
        renderer.clear(true, true, false);
        quad.material = composite;
        composite.uniforms.gain.value = wantBloom ? (options.bloomGain ?? 0.38) : 0.0;
        composite.uniforms.alphaMode.value = !!alphaMode;
        const cu = composite.uniforms;
        cu.filmRes.value.set(w, h);
        cu.uExposure.value = renderer.toneMappingExposure || 1.08;
        cu.uUseAgx.value = wantAgx || (options.naturalLight && !alphaMode && options.cinemaLook !== false);
        cu.uAoStrength.value = wantAo ? aoAmount : 0.0;
        cu.dofStrength.value = wantDof ? dofAmount : 0.0;
        if (wantDof || wantAo) {
          cu.dofFocus.value = options.dofFocus ?? 0.6;
          cu.dofNear.value = camera.near || 0.01;
          cu.dofFar.value = camera.far || 20.0;
          const tanHalf = Math.tan(THREE.MathUtils.degToRad((camera.fov || 36) * 0.5));
          cu.uProjScale.value.set(tanHalf * (camera.aspect || (w / h)), tanHalf);
        }
        cu.film.value = wantFilm;
        if (wantFilm) {
          cu.filmTime.value = options.filmTime ?? 0; cu.filmEnergy.value = options.filmEnergy ?? 0;
          cu.filmGrain.value = options.filmGrain ?? 1; cu.filmVignette.value = options.filmVignette ?? 1;
          cu.filmLeak.value = options.filmLeak ?? 1; cu.filmHalation.value = wantBloom ? (options.filmHalation ?? 1) : 0;
          cu.filmBars.value = options.filmBars ?? 0;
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
  let naturalLight = !!opts.naturalLight;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, naturalLight ? 1.5 : 2));
  let lowPower = false, liveLow = false;   // setLowPower below; liveLow = low power and no video being exported
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const stageTone = () => naturalLight ? THREE.AgXToneMapping : THREE.ACESFilmicToneMapping;
  renderer.toneMapping = stageTone();
  renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;   // PCF (not PCFSoft) so the shadow softness slider (shadow.radius) works
  container.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  const keyboardMirror = createPianoReflection(renderer,scene);
  const envRig = createStudioEnvironment(renderer);
  scene.environment = envRig.texture;
  scene.environmentIntensity = 0.56;

  // 3-Point Cinema Lighting Rig
  const hemi = new THREE.HemisphereLight(0x9bb7df, 0x261d17, 0.55);
  scene.add(hemi);

  const keyLight = new THREE.SpotLight(0xffe4c4, 5.2, 4.8, 0.43, 0.86, 1.50);
  keyLight.position.set(-0.32, 1.31, 0.51);
  keyLight.target.position.set(0, 0, -0.04);
  keyLight.castShadow = true;
  keyLight.shadow.mapSize.set(4096, 4096);
  keyLight.shadow.camera.near = 0.65;
  keyLight.shadow.camera.far = 2.9;
  keyLight.shadow.focus = 0.88;
  keyLight.shadow.bias = -0.00005;
  keyLight.shadow.normalBias = 0.00018;
  scene.add(keyLight, keyLight.target);

  const rimLight = new THREE.DirectionalLight(0x7cb0ff, 0.26);
  rimLight.position.set(0.85, 0.72, -0.55);
  scene.add(rimLight);

  const fillLight = new THREE.DirectionalLight(0xcbd9f5, 0.05);
  fillLight.position.set(0.0, 1.38, 0.72);
  scene.add(fillLight);

  // studio light controls (user 2026-11-23): shadow darkness/softness/off, key light direction and height, each light's level
  let lighting = { ...LIGHT_DEFAULTS };
  const shadowSlope = new THREE.Vector2();
  function placeKeyLight() {
    const az = THREE.MathUtils.degToRad(lighting.angle), el = THREE.MathUtils.degToRad(lighting.height), r = 1.456;
    const t = keyLight.target.position;
    shadowSlope.set(-Math.sin(az), -Math.cos(az)).multiplyScalar(1 / Math.tan(Math.max(.26, el)));
    keyLight.position.set(t.x + r * Math.cos(el) * Math.sin(az), t.y + r * Math.sin(el), t.z + r * Math.cos(el) * Math.cos(az));
    keyLight.castShadow = lighting.shadow > 0;
    keyLight.shadow.intensity = lighting.shadow;
    keyLight.shadow.radius = 0.85 + lighting.soft * (naturalLight ? 4.0 : 2.5);
    keyLight.shadow.blurSamples = 8 + Math.round(lighting.soft * 12);
    const wantFocus = camState?.distance < 0.75 ? THREE.MathUtils.clamp(0.56 + (camState.distance - 0.25) * 0.64, 0.54, 0.88) : 0.88;
    if (Math.abs((keyLight.shadow.focus || 0.88) - wantFocus) > 0.015) {
      keyLight.shadow.focus = wantFocus;
      keyLight.shadow.camera.updateProjectionMatrix();
    }
  }

  const camera = new THREE.PerspectiveCamera(36, 16 / 9, 0.01, 20);
  const overhead = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 20);
  let overheadView = false;
  const bloom = createStageBloom(renderer, scene);

  // Stage Floor & Piano Case


  // Load 88-Key Physical Layout (workshop v2)
  // A portable comparison can supply local blob URLs for the same studio assets.
  const assetURL = opts.assetURL ?? (url => url);
  const layout = await fetch(assetURL('../hand-workshop/keyboard-layout-v2.json')).then(r => r.json());
  const keysGroup = new THREE.Group();
  const pianoCaseGroup = buildPianoCaseGroup(layout);
  // Preserve the procedural case for legacy viewers. Studio loads the Blender
  // assemblies only on first use and keeps the same animated 88 key pivots.
  let concert = null, loadingConcert = null;
  function loadConcert() {
    if (!loadingConcert) loadingConcert = new GLTFLoader().loadAsync(assetURL('./concert-action.glb?v=grand2')).then(({scene: model}) => {
      const parts = {};
      for (const name of ['Frame','Grand','Stand','Lid','Prop','Strings','Dampers','Pedal']) {
        parts[name] = model.getObjectByName(name);
        if (!parts[name]) throw Error('Missing concert part ' + name);
      }
      model.traverse(obj => {
        if (!obj.isMesh) return;
        obj.receiveShadow = true;
        obj.castShadow = obj.material.name === 'Ebony' && obj.parent !== parts.Lid;
        const mat = obj.material;
        if (mat.name === 'Ebony') {
          keyboardMirror.coat(mat, true);
          mat.color.setHex(0x050608);
          mat.emissive.setHex(0x000000);
          mat.metalness = 0.04;
          mat.roughness = 0.085;
          mat.envMapIntensity = 1.65;
        } else if (mat.name === 'Cast bronze') {
          mat.color.setHex(0xd6a754);
          mat.metalness = 0.86;
          mat.roughness = 0.25;
          mat.envMapIntensity = 1.80;
        } else if (mat.name === 'Plate recess') {
          mat.color.setHex(0x523414);
          mat.metalness = 0.72;
          mat.roughness = 0.42;
          mat.envMapIntensity = 1.35;
        } else if (mat.name === 'Polished brass') {
          mat.color.setHex(0xf0c76e);
          mat.metalness = 0.95;
          mat.roughness = 0.13;
          mat.envMapIntensity = 1.95;
        } else if (mat.name === 'Copper') {
          mat.color.setHex(0xcf7c4a);
          mat.metalness = 0.92;
          mat.roughness = 0.21;
          mat.envMapIntensity = 1.80;
        } else if (mat.name === 'Steel') {
          mat.color.setHex(0xdbe0e8);
          mat.metalness = 0.94;
          mat.roughness = 0.16;
          mat.envMapIntensity = 1.85;
        } else if (mat.name === 'Nickel') {
          mat.color.setHex(0xcfd4dc);
          mat.metalness = 0.92;
          mat.roughness = 0.18;
          mat.envMapIntensity = 1.75;
        } else if (mat.name === 'Spruce') {
          mat.roughness = 0.34;
          mat.envMapIntensity = 0.95;
        } else if (mat.name === 'Damper felt') {
          mat.color.setHex(0x5a0912);
          mat.roughness = 0.96;
          mat.envMapIntensity = 0.35;
        } else if (mat.metalness > .3) {
          mat.envMapIntensity = 1.4;
        }
      });
      // Grounded dark-walnut recital stage floor directly beneath the brass casters (y = -0.710 m)
      const flCanvas = document.createElement('canvas');
      flCanvas.width = flCanvas.height = 512;
      const fctx = flCanvas.getContext('2d');
      fctx.fillStyle = '#14100d';
      fctx.fillRect(0, 0, 512, 512);
      for (let row = 0; row < 28; row++) {
        const y = Math.round((row / 28) * 512);
        const h = Math.ceil(512 / 28);
        const shade = 15 + ((row * 37) % 11);
        fctx.fillStyle = `rgb(${shade + 6}, ${shade + 1}, ${Math.max(4, shade - 3)})`;
        fctx.fillRect(0, y, 512, h - 1);
        fctx.fillStyle = 'rgba(0,0,0,0.42)';
        fctx.fillRect(0, y + h - 1, 512, 1);
        for (let g = 0; g < 4; g++) {
          fctx.fillStyle = 'rgba(255,215,170,0.025)';
          fctx.fillRect(0, y + 2 + g * 4, 512, 1);
        }
      }
      const flTex = new THREE.CanvasTexture(flCanvas);
      flTex.colorSpace = THREE.SRGBColorSpace;
      flTex.wrapS = flTex.wrapT = THREE.RepeatWrapping;
      flTex.repeat.set(3, 3);
      const flAlpha = document.createElement('canvas');
      flAlpha.width = flAlpha.height = 256;
      const actx = flAlpha.getContext('2d');
      const agrad = actx.createRadialGradient(128, 128, 28, 128, 128, 126);
      agrad.addColorStop(0.0, '#ffffff');
      agrad.addColorStop(0.55, '#b8b8b8');
      agrad.addColorStop(0.84, '#383838');
      agrad.addColorStop(1.0, '#000000');
      actx.fillStyle = agrad;
      actx.fillRect(0, 0, 256, 256);
      const flAlphaTex = new THREE.CanvasTexture(flAlpha);
      const stageFloor = new THREE.Mesh(
        new THREE.CircleGeometry(3.4, 64),
        new THREE.MeshStandardMaterial({
          map: flTex, alphaMap: flAlphaTex, transparent: true,
          roughness: 0.38, metalness: 0.04, envMapIntensity: 0.85,
        })
      );
      stageFloor.name = 'ConcertStageFloor';
      stageFloor.rotation.x = -Math.PI / 2;
      stageFloor.position.set(0, -0.7105, -0.58);
      stageFloor.receiveShadow = true;
      parts.Grand.add(stageFloor);

      // Soft baked ambient floor shadow beneath the curved grand body, 3 casters & pedal lyre (0 ms GPU cost)
      const shCanvas = document.createElement('canvas');
      shCanvas.width = shCanvas.height = 256;
      const shCtx = shCanvas.getContext('2d');
      const drawPool = (wx, wz, rx, rz, alpha) => {
        // Plane centered at (0, -0.76), width 2.6 m (X: -1.3..+1.3), height 2.8 m (Z: -2.16..+0.64)
        const px = ((wx + 1.3) / 2.6) * 256;
        const py = ((wz - (-2.16)) / 2.8) * 256;
        const prx = (rx / 2.6) * 256;
        const pry = (rz / 2.8) * 256;
        shCtx.save();
        shCtx.translate(px, py);
        shCtx.scale(1, pry / Math.max(1, prx));
        const g = shCtx.createRadialGradient(0, 0, prx * 0.12, 0, 0, prx);
        g.addColorStop(0.0, `rgba(0,0,0,${alpha})`);
        g.addColorStop(0.55, `rgba(0,0,0,${alpha * 0.52})`);
        g.addColorStop(1.0, 'rgba(0,0,0,0)');
        shCtx.fillStyle = g;
        shCtx.beginPath();
        shCtx.arc(0, 0, prx, 0, Math.PI * 2);
        shCtx.fill();
        shCtx.restore();
      };
      drawPool(-0.04, -0.66, 0.96, 1.02, 0.68); // main grand soundboard canopy shadow
      drawPool(-0.18, -1.18, 0.62, 0.68, 0.56); // curved tail rim shadow
      drawPool(-0.56, -0.10, 0.22, 0.22, 0.82); // front-left caster contact
      drawPool( 0.56, -0.10, 0.22, 0.22, 0.82); // front-right caster contact
      drawPool(-0.12, -1.48, 0.26, 0.26, 0.78); // rear tail caster contact
      drawPool( 0.00, -0.15, 0.24, 0.22, 0.72); // pedal lyre contact
      const shTex = new THREE.CanvasTexture(shCanvas);
      const floorShadow = new THREE.Mesh(
        new THREE.PlaneGeometry(2.6, 2.8),
        new THREE.MeshBasicMaterial({ map: shTex, transparent: true, depthWrite: false })
      );
      floorShadow.name = 'ConcertFloorShadow';
      floorShadow.rotation.x = -Math.PI / 2;
      floorShadow.position.set(0, -0.708, -0.76);
      floorShadow.userData.bloomSource = true; // never write opaque black depth in the depth pass
      parts.Grand.add(floorShadow);

      const studio = document.createElement('canvas');
      studio.width = studio.height = 512;
      const ctx = studio.getContext('2d');
      const wash = ctx.createRadialGradient(224,186,12,248,215,360);
      wash.addColorStop(0,'#1e2536');
      wash.addColorStop(.55,'#0d1018');
      wash.addColorStop(1,'#040508');
      ctx.fillStyle = wash;
      ctx.fillRect(0,0,512,512);
      const sweep = new THREE.CanvasTexture(studio);
      sweep.colorSpace = THREE.SRGBColorSpace;
      concert = {model,parts,sweep,floorTextures:[flTex,flAlphaTex,shTex],action:createGrandAction(parts,keyMetaByPitch),open:parts.Lid.position.clone(),rotation:parts.Lid.quaternion.clone()};
      scene.add(model);
      updateVisibility();
      draw();
    }).catch(error => { loadingConcert = null; throw error; });
    return loadingConcert;
  }
  scene.add(pianoCaseGroup);
  keysGroup.add(pianoCaseGroup.getObjectByName('key-felt'));
  scene.add(keysGroup);
  const keyboardWidth = Math.max(...layout.keys.map(k => k.restPositionM[0] + k.geometry.sizeM[0]/2))
    - Math.min(...layout.keys.map(k => k.restPositionM[0] - k.geometry.sizeM[0]/2));

  const whiteMat = new THREE.MeshPhysicalMaterial({
    color: 0xf1ede4, roughness: 0.27, metalness: 0.0,
    clearcoat: 0.36, clearcoatRoughness: 0.30, envMapIntensity: 0.16,
  });
  const blackMat = new THREE.MeshPhysicalMaterial({
    color: 0x0c0b0d, roughness: 0.145, metalness: 0.04,
    clearcoat: 0.88, clearcoatRoughness: 0.085, envMapIntensity: 0.72,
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
  const lacquerGain = { value: 1 };
  const spillPatched = new WeakSet();
  function addKeySpill(material, onKeys = false) {
    if (!material || spillPatched.has(material) || !(material.isMeshStandardMaterial || material.isMeshPhysicalMaterial)) return;
    spillPatched.add(material);
    const before = material.onBeforeCompile, prevKey = material.customProgramCacheKey.bind(material);
    material.customProgramCacheKey = () => prevKey() + (material === blackMat ? '-ebony' : '') + (onKeys ? '-key-spill-contact' : '-key-spill');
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
            float falloff = 1.0 - smoothstep(0.008, 0.058, d);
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
        shader.uniforms.lacquerGain = lacquerGain;
        shader.uniforms.shadowSlope = {value: shadowSlope};
        shader.uniforms.padShadows = { value: fingerPads };
        shader.uniforms.padJoints = { value: padJoints };
        shader.uniforms.handPools = { value: contactShadows };
        shader.fragmentShader = 'uniform float lacquerGain; uniform vec2 shadowSlope; uniform vec4 padShadows[10]; uniform vec3 padJoints[10]; uniform vec4 handPools[2];\n' + shader.fragmentShader.replace('#include <opaque_fragment>', `
          vec3 contactWorld = (-vViewPosition - viewMatrix[3].xyz) * mat3(viewMatrix);
          float upward = smoothstep(.1, .85, dot(geometryNormal, viewMatrix[1].xyz));
          // The lower atlas half belongs to ebony, even when a press swaps
          // the base material for a shared emissive one (see key-finishes).
          if (vFinishUV.y < .5 && upward > .001 && finishEnabled < .5 && lacquerGain > .001) {
            vec3 eye = isOrthographic ? vec3(0.,0.,1.) : normalize(vViewPosition);
            vec3 ray = reflect(-eye, geometryNormal) * mat3(viewMatrix);
            // Two soft studio panels at finite distance. Parallax breaks up
            // uniform stripes across the keyboard without a mirror render.
            vec3 panel = contactWorld + ray * (.64 / max(ray.y,.08));
            vec2 edge = abs(panel.xz - vec2(.10,-.48));
            float broad = (1.-smoothstep(.48,1.06,edge.x)) * (1.-smoothstep(.055,.29,edge.y));
            float rim = (1.-smoothstep(.028,.145,abs(abs(panel.x)-.88))) *
                        (1.-smoothstep(.40,.86,abs(panel.z+.22)));
            float grazing = 1.-saturate(dot(eye,geometryNormal));
            float fresnel = .042 + .38*grazing*grazing*grazing;
            float lacquer = upward * smoothstep(.02,.32,ray.y) * fresnel;
            // A long diffused side light catches the crown at low viewing angles.
            float side = smoothstep(.64,.94,abs(ray.x)) * smoothstep(.035,.26,ray.y);
            outgoingLight += lacquerGain * (lacquer * (vec3(.96,.98,1.) * broad + vec3(.84,.91,1.) * rim * 1.55)
              + vec3(.012,.014,.018) * side * upward);
          }
          // Occlude the key under each moving pad, including illuminated keys.
          float padOcclusion = 0.;
          for (int f=0; f<10; f++) {
            vec4 pad = padShadows[f];
            if (pad.w<=0.) continue;
            vec3 v = contactWorld-pad.xyz;
            // Skip distant pads before evaluating the soft shadow lobes.
            float r2 = dot(v.xz,v.xz);
            if (r2 > .010 || v.y < -.070 || v.y > .009) continue;
            float gap = max(0.,-v.y);
            vec2 offset = v.xz - shadowSlope * min(.022,gap);
            float penumbra = exp2(-dot(offset,offset)/(.00028 + .015*gap));
            // The contact core dissipates quickly as the pad lifts.
            // Project the finger segment towards the light's shadow direction.
            // A foreshortened segment collapses to a single soft pad.
            vec3 joint = padJoints[f]-contactWorld;
            vec2 axis = joint.xz+v.xz+shadowSlope*clamp(joint.y-gap,0.,.035);
            // Widen thumbs and taper little fingers. The contact lobe follows
            // the finger direction and stays centred when the pad touches.
            float radius = (f==0 || f==5) ? .0084 : ((f==4 || f==9) ? .0056 : .0066);
            float proj = dot(offset,axis);
            float invAxis2 = 1./(dot(axis,axis)+.00005);
            float ellipse = max(0., dot(offset,offset)-.55*proj*proj*invAxis2);
            float width = radius + .51*gap;
            float falloff = exp2(-ellipse/(width*width));
            float along = clamp(proj*invAxis2,0.,1.);
            vec2 lateral = offset-axis*along;
            float height = mix(gap,max(0.,joint.y-.007),along);
            float shaft = exp2(-dot(lateral,lateral)/(.00018+.010*height));
            float soft = .22*penumbra*(1.-smoothstep(.001,.043,gap));
            soft += .28*shaft*(1.-smoothstep(.004,.061,height))*smoothstep(.0,.48,along);
            float core = .72*falloff*exp2(-gap/.0038);
            padOcclusion = max(padOcclusion,pad.w*(soft+core)*smoothstep(-.009,-.002,-v.y)*(1.-smoothstep(.005,.010,r2)));
          }
          // Keep the coloured reflection on the crown, not the vertical key front.
          outgoingLight -= totalEmissiveRadiance * (1.-upward)*.88;
          outgoingLight *= 1.-min(.86,padOcclusion)*upward;
          for (int h = 0; h < 2; h++) {
            vec4 pool = handPools[h];
            vec2 delta = (contactWorld.xz - pool.xy) * vec2(1., .8) * pool.z;
            float shade = (1. - smoothstep(0., 1., length(delta))) * pool.w * upward;
            outgoingLight *= 1. - shade;
          }
          #include <opaque_fragment>`);
      }
    };
    material.needsUpdate = true;
  }
  const lightKey = material => { addKeySpill(material, true); keyboardMirror.coat(material); };
  for (const mat of [whiteMat, blackMat, pressedMat, ...glowMats]) lightKey(mat);
  pianoCaseGroup.traverse(o => { if (o.isMesh) [].concat(o.material).forEach(mat => addKeySpill(mat)); });

  const SPILL_GAIN = 0.8;              // the "key light" slider scales hands and piano together
  // skin gets 0.3 of the key's glow: at full strength it burnt the thumb-index web white whenever the thumb's key was
  // down (the web faces the key, within 3 cm). Fingertips still pick up the key colour; the keys and case keep their glow.
  const SKIN_GLOW = 0.3;

  // contact shadow: a soft dark pool on the keys under each hand. The key light's own shadow is faint under the studio
  // environment light, so this is what reads as "the shadow under the hands" (user 2026-11-23). It darkens as the palm
  // nears the keys and slides away from the key light (direction/height sliders).
  const padJoints = Array.from({length:10},()=>new THREE.Vector3());
  const fingerPads = Array.from({ length:10 },()=>new THREE.Vector4(0,0,0,0));
  const contactShadows = ['L', 'R'].map(() => new THREE.Vector4(0, 0, 0, 0));
  let contactY = null;
  const palmPos = new THREE.Vector3(), tipPos = new THREE.Vector3(), wristTmp = new THREE.Vector3(), jointAvg = new THREE.Vector3();
  function placeContactShadows(show) {
    if (contactY === null) {   // top of the white keys, measured once from a white key mesh
      const white = Object.values(keyMesh).find(k => k.isWhite);
      contactY = white ? new THREE.Box3().setFromObject(white.mesh).max.y + .0004 : .02;
    }
    for (const pad of fingerPads) pad.w=0;
    const strength = lighting.contact * (lighting.shadowOn === false ? 0 : 1);
    ['L', 'R'].forEach((s, n) => {
      const m = contactShadows[n], side = activeRig?.keyLights?.[s];
      if (!show || !side || strength <= 0) { m.w = 0; return; }
      palmPos.set(0, 0, 0);
      jointAvg.set(0, 0, 0);
      let jCount = 0;
      side.tips.forEach((tip,i) => {
        tipPos.copy(tip.offset).applyMatrix4(tip.bone.matrixWorld);
        palmPos.add(tipPos);
        const joint = activeRig.fingerBones[s][i];
        if (joint) {
          joint.getWorldPosition(padJoints[5*n+i]);
          jointAvg.add(padJoints[5*n+i]);
          jCount++;
        } else {
          padJoints[5*n+i].copy(tipPos);
        }
        fingerPads[5*n+i].set(tipPos.x,tipPos.y,tipPos.z,strength*1.26);
      });
      palmPos.multiplyScalar(1 / side.tips.length);
      // Anchor the palm pool directly beneath the arched hand canopy (wrist <-> MCP/PIP bridge), not only at fingertips
      const wb = activeRig.fadeBones?.[s]?.wrist;
      if (wb && jCount > 0) {
        wb.getWorldPosition(wristTmp);
        jointAvg.multiplyScalar(1 / jCount);
        palmPos.copy(jointAvg).lerp(wristTmp, 0.42);
      }
      const lift = Math.max(0, palmPos.y - contactY);
      // the pool slides away from the light: further when the light is low
      const az = THREE.MathUtils.degToRad(lighting.angle), el = THREE.MathUtils.degToRad(Math.max(15, lighting.height));
      const slide = Math.min(.068, (lift + .018) / Math.tan(el));
      const spread = (.086 + lift * .74) * (0.78 + lighting.soft * .44);
      m.set(palmPos.x - Math.sin(az) * slide, palmPos.z - Math.cos(az) * slide, 2 / spread,
            THREE.MathUtils.clamp(strength * .72 * (1 - lift / .17), 0, .80));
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
  for (const k of layout.keys) {
    const pivot = new THREE.Group();
    pivot.position.set(...k.restPositionM).add(new THREE.Vector3(...k.motion.pivotLocalM));
    const geo = k.geometry.verticesLocalM ? keyCrown(k) : new THREE.BoxGeometry(...k.geometry.sizeM);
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
  const NOTE_LINE = keysGroup.getObjectByName('key-felt').position.z + .001;
  const barY = .0076; // felt crown plus 0.6 mm clearance
  const fallingNotes = createFallingNotes(vfxRoot, keyMesh, NOTE_LINE, barY);
  // Note lane length (m) from the strike line to where the picture's height `top` (1 = top edge, centre column) meets
  // the lane: flat on the keys, or standing up at the strike line when upright. A fixed 0.572 m lane ended at 31-72 %
  // of a 9:16 frame (user 2026-11-24); this keeps the notes starting at the same place in the picture in any view.
  let laneNow = 0.572;
  let lastTilt = 0, lastDepth = 0;
  const solidDepth = () => overheadView || liveLow ? 0 :
    (1 - THREE.MathUtils.smoothstep(camState.pitch, .85, 1.46));
  function laneTilt(fx) {
    if (!fx.followCamera) return fx.upright ? Math.PI / 2 : 0;
    if (overheadView) return 0;
    // Keep the lane on the player side of the raised Grand fallboard.
    if (layers.pianoModel === 'grand' && layers.pianoCase) return Math.PI / 2;
    const lift = 1 - THREE.MathUtils.smoothstep(camState.pitch, .18, 1.36);
    return lift * Math.PI * .5;
  }
  function laneReach(top = 1, angle = 0) {
    // the camera that draws the picture: the overhead view ('top') is orthographic, so a ray through the picture's
    // top edge is built by unprojecting it, which fits both kinds
    const cam = overheadView ? overhead : camera;
    cam.updateMatrixWorld();
    const pos = new THREE.Vector3(0, 2 * top - 1, -1).unproject(cam);
    const dir = new THREE.Vector3(0, 2 * top - 1, 1).unproject(cam).sub(pos);
    const MAX = 3.0, MIN = 0.12;
    const c = Math.cos(angle), s = Math.sin(angle);
    const hit = ((barY-pos.y)*c + (NOTE_LINE-pos.z)*s) / (dir.y*c + dir.z*s);
    if (!(hit > 0) || !Number.isFinite(hit)) return MAX;   // the edge looks away from the lane (above the horizon)
    const reach = (pos.y + dir.y * hit - barY)*s + (NOTE_LINE - pos.z - dir.z * hit)*c;
    return Math.min(MAX, Math.max(MIN, reach));
  }

  // Live Note State (rendered through fallingNotes.updateLive for full studio VFX parity)
  const liveActive = new Map();
  const liveReleased = [];
  const liveStrikes = new Map();
  let strikeIndex = 0;
  let livePedalDown = false, pedalStart = 0, pedalTime = -1;
  function liveTravel(now){
    const target=livePedalDown?1:0;
    return pedalStart+(target-pedalStart)*THREE.MathUtils.clamp((now-pedalTime)/.072,0,1);
  }
  let liveClock = 0;

  // Rig Management (Blender v7 / v8 Hands)
  // Soft forearm-end fade so wide angles and 9:16 safe-zone framing never display stark severed forearm stumps.
  const forearmFade = {
    wrists: [new THREE.Vector3(0, 0, 10), new THREE.Vector3(0, 0, 10)],
    dirs: [new THREE.Vector4(0, 0, 1, 0), new THREE.Vector4(0, 0, 1, 0)],
    bg: new THREE.Color(0x000000),
    mode: { value: 0 },   // 0 = off (chroma key), 1 = blend to solid backdrop, 2 = IGN dither (transparent/image/floor)
    startFrac: { value: 0.36 },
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
      shader.uniforms.uArmFadeStart = forearmFade.startFrac;
      const pickArm = sideIdx >= 0
        ? `afLen = uArmDirs[${sideIdx}].w; afAlong = dot(afWorld - uArmWrists[${sideIdx}], uArmDirs[${sideIdx}].xyz);`
        : `vec3 afD0 = afWorld - uArmWrists[0]; vec3 afD1 = afWorld - uArmWrists[1];
           if (dot(afD0, afD0) <= dot(afD1, afD1)) { afLen = uArmDirs[0].w; afAlong = dot(afD0, uArmDirs[0].xyz); }
           else { afLen = uArmDirs[1].w; afAlong = dot(afD1, uArmDirs[1].xyz); }`;
      shader.fragmentShader = 'uniform vec3 uArmWrists[2];\nuniform vec4 uArmDirs[2];\nuniform vec3 uArmFadeBg;\nuniform float uArmFadeMode;\nuniform float uArmFadeStart;\n' +
        shader.fragmentShader.replace('#include <opaque_fragment>', `
          if (uArmFadeMode > 0.5) {
            vec3 afWorld = (-vViewPosition - viewMatrix[3].xyz) * mat3(viewMatrix);
            float afLen = 0.0, afAlong = 0.0;
            ${pickArm}
            if (afLen > 0.01) {
              float afFade = smoothstep(afLen * uArmFadeStart, afLen * 0.96, afAlong);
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
    forearmFade.startFrac.value = layers.povArmSolid ? 0.78 : 0.36;
    if (layers.alphaBg || scene.background?.isTexture) {
      forearmFade.mode.value = 2;
    } else {
      const col = backdrop?.isColor ? backdrop : moodBgColor;
      const hex = col.getHex();
      if (hex === 0x00b140 || hex === 0x00ff00 || hex === 0x0047bb) forearmFade.mode.value = 0;
      else { forearmFade.bg.copy(col); forearmFade.mode.value = 1; }
    }
  }
  const skinCinema = {
    keyDir: { value: new THREE.Vector3(-0.3, 0.9, 0.3).normalize() },
    rimDir: { value: new THREE.Vector3(0.85, 0.72, -0.55).normalize() },
    keyCol: { value: new THREE.Color(0xffdeb4) },
    rimCol: { value: new THREE.Color(0x7cb0ff) },
    sssStrength: { value: 1.0 },
    aoStrength: { value: 1.0 },
    joints: { L: Array.from({ length: 10 }, () => new THREE.Vector4(0, 0, 0, 0)), R: Array.from({ length: 10 }, () => new THREE.Vector4(0, 0, 0, 0)) },
  };
  const skinTmp = new THREE.Vector3();
  function updateSkinCinema() {
    skinCinema.keyDir.value.copy(keyLight.position).sub(keyLight.target.position).normalize();
    skinCinema.rimDir.value.copy(rimLight.position).normalize();
    skinCinema.keyCol.value.copy(keyLight.color).multiplyScalar(Math.min(0.95, keyLight.intensity * 0.24));
    skinCinema.rimCol.value.copy(rimLight.color).multiplyScalar(Math.min(0.95, rimLight.intensity * 0.32));
    const cinemaOn = layers.cinemaLook !== false ? 1.0 : 0.0;
    skinCinema.sssStrength.value = Math.max(0, Math.min(1.5, lighting.sss ?? 1.0)) * cinemaOn;
    skinCinema.aoStrength.value = (lighting.shadowOn === false ? 0 : 1) * Math.min(1.5, (lighting.contact ?? 0.6) / 0.6) * cinemaOn;
    for (const s of ['L', 'R']) {
      const out = skinCinema.joints[s];
      const kl = activeRig?.keyLights?.[s];
      const fBones = activeRig?.fingerBones?.[s];
      if (!kl || !activeRig?.model.visible) { for (const v of out) v.w = 0; continue; }
      for (let i = 0; i < 5; i++) {
        const tip = kl.tips[i];
        if (tip) {
          skinTmp.copy(tip.offset).applyMatrix4(tip.bone.matrixWorld);
          out[i].set(skinTmp.x, skinTmp.y, skinTmp.z, 0.011);
        } else out[i].w = 0;
        const pip = fBones?.[i];
        if (pip) {
          pip.getWorldPosition(skinTmp);
          out[5 + i].set(skinTmp.x, skinTmp.y, skinTmp.z, 0.013);
        } else out[5 + i].w = 0;
      }
    }
  }
  const rigCache = new Map();
  let activeRig = null;
  async function loadRig(variant) {
    const version = 'v8';
    const ASSET = `../hand-workshop/blender-v8/hands-${variant}`;
    const [gltf, rig] = await Promise.all([
      new GLTFLoader().loadAsync(assetURL(ASSET + '.glb' + (variant==='natural7'?'?v=pressure2':''))),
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
        if (o.material) o.material.envMapIntensity = 0.24;
      }
    });
    const updateCorrectives = await setupCorrectives(THREE, model, rig, bones, restQ, new URL(ASSET + '.glb', location.href), false, assetURL);
    const keyLights = {};
    const fingerBones = {};
    const fadeBones = {};
    for (const [side, spec] of Object.entries(rig.surfaceCorrectives.hands)) {
      const skin = model.getObjectByName(spec.meshName);
      const material = skin.material;
      const hs = rig.hands[side];
      fingerBones[side] = Object.values(hs.fingers).map(f => bones[f.jointNames[1]] || bones[f.jointNames[0]] || null);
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
      material.customProgramCacheKey = () => previousKey + '-key-bounce-sss-ao-micro6';
      material.onBeforeCompile = shader => {
        wrinkleShader(shader);
        shader.uniforms.keyEmitters = {value:emitters};
        shader.uniforms.keyTints = {value:colors};
        shader.uniforms.uSkinKeyDir = skinCinema.keyDir;
        shader.uniforms.uSkinRimDir = skinCinema.rimDir;
        shader.uniforms.uSkinKeyCol = skinCinema.keyCol;
        shader.uniforms.uSkinRimCol = skinCinema.rimCol;
        shader.uniforms.uSkinSss = skinCinema.sssStrength;
        shader.uniforms.uSkinAo = skinCinema.aoStrength;
        shader.uniforms.uFingerJoints = { value: skinCinema.joints[side] };
        shader.vertexShader = 'varying vec3 vSkinMicroPos;\n' + shader.vertexShader.replace(
          '#include <begin_vertex>',
          '#include <begin_vertex>\nvSkinMicroPos = position * 1000.0;'
        );
        // Hook AFTER correctives.mjs (#include <clearcoat_normal_fragment_begin> is preserved on all hand styles).
        // All local identifiers use kSkin_ prefix to guarantee zero collisions with correctives.mjs variables.
        shader.fragmentShader = `varying vec3 vSkinMicroPos;
uniform vec4 keyEmitters[5];
uniform vec3 keyTints[5];
uniform vec3 uSkinKeyDir, uSkinRimDir, uSkinKeyCol, uSkinRimCol;
uniform float uSkinSss, uSkinAo;
uniform vec4 uFingerJoints[10];
float kSkinNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  vec4 a = fract((i.x + vec4(0.0, 1.0, 0.0, 1.0)) * 0.1031);
  vec4 b = fract((i.y + vec4(0.0, 0.0, 1.0, 1.0)) * 0.0973);
  vec4 h = fract((a * b + 3.17 * a + 1.77 * b) * 33.33);
  h = fract(h * (h + 17.7));
  return mix(mix(h.x, h.y, u.x), mix(h.z, h.w, u.x), u.y);
}
// Organic diamond skin-cell micro-sulci & pore heightfield in millimetres (non-periodic, seam-free)
vec2 kSkinMicroField(vec2 p) {
  vec2 w = vec2(kSkinNoise(p * 0.55 + 1.7), kSkinNoise(p * 0.55 + 9.3)) - 0.5;
  vec2 q = p + w * 0.72;
  // Two non-orthogonal epidermal ridge directions (~65 deg) form real dorsal rhomboid skin cells
  vec2 rA = vec2(q.x * 1.45 + q.y * 0.88, q.y * 1.45 - q.x * 0.88);
  vec2 rB = vec2(q.x * 0.92 - q.y * 1.52, q.x * 1.52 + q.y * 0.92);
  float cellA = abs(kSkinNoise(rA * 1.25) - 0.5) * 2.0;
  float cellB = abs(kSkinNoise(rB * 1.32 + 4.1) - 0.5) * 2.0;
  float sulcus = smoothstep(0.0, 0.52, min(cellA, cellB));
  float finePore = kSkinNoise(p * 3.4 + w * 0.9);
  float porePit = smoothstep(0.68, 0.94, finePore);
  float meso = kSkinNoise(p * 0.28 + 3.2) - 0.5;
  float height = sulcus * 0.52 - porePit * 0.44 + meso * 0.28;
  float cavity = (1.0 - sulcus) * 0.55 + porePit * 0.65;
  return vec2(height, cavity);
}
` +
          shader.fragmentShader.replace('#include <clearcoat_normal_fragment_begin>', `
            if (uSkinSss > 0.005) {
              #ifdef NATURAL_SIX
              float kSkin_mask = 1.0 - nail;
              #else
              float kSkin_mask = smoothstep(0.24, 0.42, roughnessFactor);
              #endif
              vec3 kSkin_mp = vSkinMicroPos;
              vec2 kSkin_uvTop = kSkin_mp.xz + kSkin_mp.y * vec2(0.38, 0.66);
              vec2 kSkin_uvSide = kSkin_mp.yz + kSkin_mp.x * vec2(-0.35, 0.29);
              float kSkin_fw = max(length(fwidth(kSkin_uvTop)), length(fwidth(kSkin_uvSide)));
              float kSkin_fade = (1.0 - smoothstep(0.14, 0.95, kSkin_fw)) * kSkin_mask;
              if (kSkin_fade > 0.01) {
                vec2 kSkin_fTop = kSkinMicroField(kSkin_uvTop * 1.62);
                vec2 kSkin_fSide = kSkinMicroField(kSkin_uvSide * 1.62 + 5.7);
                float kSkin_h = (kSkin_fTop.x * 0.68 + kSkin_fSide.x * 0.32) * 0.052 * kSkin_fade;
                float kSkin_cav = (kSkin_fTop.y * 0.68 + kSkin_fSide.y * 0.32) * kSkin_fade;
                vec3 kSkin_dx = dFdx(-vViewPosition) * 1000.0;
                vec3 kSkin_dy = dFdy(-vViewPosition) * 1000.0;
                vec3 kSkin_r1 = cross(kSkin_dy, normal);
                vec3 kSkin_r2 = cross(normal, kSkin_dx);
                float kSkin_det = dot(kSkin_dx, kSkin_r1);
                if (abs(kSkin_det) > 1e-8) {
                  vec3 kSkin_grad = sign(kSkin_det) * (kSkin_r1 * dFdx(kSkin_h) + kSkin_r2 * dFdy(kSkin_h)) / max(abs(kSkin_det), 1e-5);
                  normal = normalize(normal - kSkin_grad / max(1.0, length(kSkin_grad) * 2.5));
                }
                // Silky epidermal micro-cavity & subtle capillary mottling + roughness breakup (peaks catch overhead sheen, sulci/pores stay matte)
                float kSkin_mottle = kSkinNoise(kSkin_uvTop * 0.11 + 2.3) - 0.5;
                diffuseColor.rgb *= (1.0 - kSkin_cav * 0.042) * (vec3(1.0) + kSkin_mottle * vec3(0.032, 0.012, -0.015) * kSkin_mask);
                roughnessFactor = clamp(roughnessFactor - 0.018 * kSkin_fade + kSkin_cav * 0.095, 0.38, 0.94);
              }
            }
            #include <clearcoat_normal_fragment_begin>`)
          .replace('#include <lights_fragment_begin>', `
            #include <lights_fragment_begin>
            for (int i = 0; i < 5; i++) {
              if (keyEmitters[i].w <= 0.0) continue;
              vec3 ray = (viewMatrix * vec4(keyEmitters[i].xyz,1.0)).xyz - geometryPosition;
              float d = length(ray);
              float falloff = 1.0 - smoothstep(0.010, 0.056, d);
              IncidentLight bounce;
              bounce.visible = true;
              bounce.direction = ray / max(d,.0001);
              bounce.color = keyTints[i] * (keyEmitters[i].w * falloff * falloff);
              RE_Direct(bounce, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight);
            }`)
          .replace('#include <lights_fragment_end>', `
            #include <lights_fragment_end>
            if (uSkinSss > 0.005 || uSkinAo > 0.005) {
              vec3 sWorld = (-vViewPosition - viewMatrix[3].xyz) * mat3(viewMatrix);
              vec3 sWorldN = normalize(geometryNormal * mat3(viewMatrix));
              vec3 sViewW = normalize(geometryViewDir * mat3(viewMatrix));
              #ifdef NATURAL_SIX
              float kSkin_nMask = 1.0 - nail;
              #else
              float kSkin_nMask = smoothstep(0.24, 0.42, roughnessFactor);
              #endif
              // Directional inter-finger ambient occlusion & underside palm darkening (sculpts crisp overhead 3D volume)
              float fAo = 0.0;
              if (uSkinAo > 0.005) {
                for (int fi = 0; fi < 10; fi++) {
                  vec4 fp = uFingerJoints[fi];
                  if (fp.w <= 0.0) continue;
                  vec3 toF = fp.xyz - sWorld;
                  float dist = length(toF);
                  if (dist > 0.0085 && dist < 0.042) {
                    float facing = smoothstep(0.10, 0.72, dot(sWorldN, toF / dist));
                    float prox = 1.0 - smoothstep(0.011, 0.040, dist);
                    fAo = max(fAo, facing * prox * 0.58);
                  }
                }
                float palmDown = smoothstep(0.02, 0.78, -sWorldN.y) * (1.0 - smoothstep(0.004, 0.085, max(0.0, sWorld.y)));
                // Overhead spotlight grazing-side sculpt: subtly deepens finger flanks & knuckle valleys facing away from overhead beam
                float sideShadow = smoothstep(0.35, -0.25, dot(sWorldN, uSkinKeyDir)) * 0.16;
                float totalSkinAo = 1.0 - clamp((fAo + palmDown * 0.36 + sideShadow) * uSkinAo, 0.0, 0.66);
                reflectedLight.indirectDiffuse *= totalSkinAo;
                reflectedLight.indirectSpecular *= mix(1.0, totalSkinAo, 0.75);
                reflectedLight.directDiffuse *= mix(1.0, totalSkinAo, 0.54);
              }
              // Warm dermal wrap-diffuse subsurface scattering + micro-normal-driven overhead sebum/lipid specular sheen
              if (uSkinSss > 0.005) {
                vec3 sssTint = vec3(0.95, 0.25, 0.10);
                float ndlK = dot(sWorldN, uSkinKeyDir);
                float wrapK = max(0.0, (ndlK + 0.40) / 1.40);
                float scatterK = max(0.0, wrapK - max(0.0, ndlK));
                float backK = pow(clamp(dot(sViewW, -uSkinKeyDir + sWorldN * 0.36), 0.0, 1.0), 3.0);
                float ndlR = dot(sWorldN, uSkinRimDir);
                float wrapR = max(0.0, (ndlR + 0.36) / 1.36);
                float scatterR = max(0.0, wrapR - max(0.0, ndlR));
                float backR = pow(clamp(dot(sViewW, -uSkinRimDir + sWorldN * 0.34), 0.0, 1.0), 2.8);
                float fresnel = pow(1.0 - max(0.0, dot(sWorldN, sViewW)), 3.0);
                vec3 sssLight = sssTint * (
                  uSkinKeyCol * (scatterK * 0.22 + backK * (0.10 + 0.18 * fresnel)) +
                  uSkinRimCol * (scatterR * 0.14 + backR * (0.10 + 0.18 * fresnel))
                );
                reflectedLight.directDiffuse += sssLight * material.diffuseColor * uSkinSss;
                // Dual-lobe overhead skin specular driven by perturbed micro-normal (breaks up into tactile pore/knuckle micro-glints!)
                vec3 halfK = normalize(uSkinKeyDir + sViewW);
                float ndhK = max(0.0, dot(sWorldN, halfK));
                float microMod = 0.72 + 0.28 * kSkinNoise(vSkinMicroPos.xz * 2.15 + vSkinMicroPos.y * 0.9);
                float oilSpec = pow(ndhK, 58.0) * smoothstep(0.04, 0.36, ndlK) * 0.21 * kSkin_nMask;
                float broadSpec = pow(ndhK, 14.0) * smoothstep(0.0, 0.42, ndlK) * 0.062 * kSkin_nMask;
                float skinSheen = fresnel * (0.042 + 0.018 * microMod) * (0.35 + 0.65 * max(0.0, ndlK));
                reflectedLight.directSpecular += uSkinKeyCol * vec3(1.0, 0.94, 0.89) * (oilSpec + broadSpec) * microMod * uSkinSss;
                reflectedLight.indirectSpecular += vec3(1.0, 0.88, 0.80) * skinSheen * uSkinSss;
              }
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
    return { version, variant, model, bones, helper, updateCorrectives, keyLights, fingerBones, appearance, idleAxes, fadeBones };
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
    roll: 0,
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
    const practice = naturalLight && moodId === 'recital';
    keyLight.color.setHex(practice ? 0xfff2e6 : m.keyColor);
    const kTemp = THREE.MathUtils.clamp(Number(lighting.keyTemp) || 0, -1, 1);
    if (kTemp > 0.001) keyLight.color.lerp(new THREE.Color(0xffb470), kTemp * 0.72);
    else if (kTemp < -0.001) keyLight.color.lerp(new THREE.Color(0xbfd8ff), -kTemp * 0.72);
    keyLight.intensity = m.keyIntensity * lighting.key;
    rimLight.color.setHex(m.rimColor);
    rimLight.intensity = m.rimIntensity * lighting.rim;
    fillLight.color.setHex(m.fillColor);
    fillLight.intensity = m.fillIntensity * lighting.fill * (practice ? 1.65 : 1);
    hemi.color.setHex(m.hemiSky);
    hemi.groundColor.setHex(m.hemiGround);
    hemi.intensity = m.hemiIntensity * lighting.ambient * (practice ? 1.35 : 1);
    placeKeyLight();
    scene.environmentIntensity = m.envIntensity * (fxOptions.reflectionGain ?? 1) * Math.max(0, Number(lighting.env ?? 1));
    whiteMat.color.setHex(moodId === 'recital' ? 0x989894 : 0xf1ede4);
    if (whiteMat.vertexColors !== (moodId === 'recital')) {
      whiteMat.vertexColors = moodId === 'recital';
      whiteMat.needsUpdate = true;
    }
    // The felt retains its dyed colour across lighting moods.
    whiteMat.roughness = moodId === 'recital' ? .48 : .27;
    whiteMat.clearcoat = moodId === 'recital' ? .20 : .36;
  }

  function applyCamera() {
    const { target, distance, yaw, pitch, fov, roll } = camState;
    camera.position.set(
      target.x + distance * Math.sin(yaw) * Math.cos(pitch),
      target.y + distance * Math.sin(pitch),
      target.z + distance * Math.cos(yaw) * Math.cos(pitch)
    );
    camera.lookAt(target);
    if (Math.abs(roll) > 1e-6) camera.rotateZ(roll);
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
  let cameraLocked = false;
  function syncStageCursor(e = null) {
    if (e && liveKeyPointer && pickKeyPitch(e.clientX, e.clientY) != null) { cv.style.cursor = 'pointer'; return; }
    cv.style.cursor = cameraLocked ? 'default' : 'grab';
  }
  function setCameraLocked(locked) {
    cameraLocked = !!locked;
    if (cameraLocked) drag = null;
    syncStageCursor();
  }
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
    if (cameraLocked) return;
    if (e.button === 1) e.preventDefault();
    drag = { startX: e.clientX, startY: e.clientY, x: e.clientX, y: e.clientY, moved: false, pan: e.shiftKey || e.button === 1 || e.button === 2 };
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
    syncStageCursor(e);
  };
  cv.ondblclick = e => {
    if (liveKeyPointer && pickKeyPitch(e.clientX, e.clientY) != null) return;
    if (cameraLocked) return;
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
    if (!drag || cameraLocked) {
      syncStageCursor(e);
      return;
    }
    if (!drag.moved) {
      if (Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) < 5) return;
      drag.moved = true;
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
      camState.roll = 0;
    }
    drag.x = e.clientX;
    drag.y = e.clientY;
    needsDraw = true;
    opts.onCameraChange?.(getCameraState(), true);
  };
  cv.addEventListener('wheel', e => {
    if (cameraLocked) return;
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
    const body = layers.keys && layers.pianoCase;
    pianoCaseGroup.visible = body && !layers.pianoModel;
    if (concert) {
      const {model,parts,open,rotation} = concert;
      const grand = layers.pianoModel === 'grand';
      model.visible = body && (grand || layers.pianoModel === 'frame');
      parts.Grand.visible = parts.Stand.visible = parts.Lid.visible = grand;
      parts.Pedal.visible = grand;
      parts.Dampers.visible = parts.Strings.visible = grand && layers.grandLid;
      parts.Prop.visible = grand && layers.grandLid;
      if (layers.grandLid) {
        parts.Lid.position.copy(open);
        parts.Lid.quaternion.copy(rotation);
      } else {
        parts.Lid.position.set(0,.157,0);
        parts.Lid.quaternion.identity();
      }
    }
    keysGroup.visible = layers.keys;
    vfxRoot.visible = layers.fallingNotes;
    scene.background = layers.alphaBg ? null : (backdrop ||
      (concert && layers.pianoModel === 'grand' && ['recital','concert-noir'].includes(moodId) ? concert.sweep : moodBgColor));
    syncBlendModeForAlpha(layers.alphaBg);
  }

  const padPosition = new THREE.Vector3();
  const keyWhite = new THREE.Color(0xffffff);
  const idleBlend = { L: 0, R: 0 };
  const idleQuat = new THREE.Quaternion();
  const idleRollAxis = new THREE.Vector3(0, 0, 1);
  let idleClock = 0;
  let idleBusy = { L: [], R: [] };
  let clipWindow = null; // { enabled, start, end, leadIn, leadOut, cleanNotes }
  const blendQA = new THREE.Quaternion();
  const blendQB = new THREE.Quaternion();
  const blendQOut = new THREE.Quaternion();
  const smootherstep = x => {
    const u = THREE.MathUtils.clamp(x, 0, 1);
    return u * u * u * (u * (u * 6 - 15) + 10);
  };
  function alignedRestTranslation(restT, targetT) {
    // Keep resting posture pulled naturally back & slightly lower, while drifting laterally near the upcoming/exiting zone
    // so hands never sweep awkwardly across the entire 88-key keyboard when clipping high/low registers.
    return [
      targetT[0] + (restT[0] - targetT[0]) * 0.28,
      Math.min(restT[1], targetT[1] - 0.014),
      Math.max(restT[2], targetT[2] + 0.088),
    ];
  }
  function blendTwoHandPoses(fromPose, toPose, wPos, wRot, archY, fromIsRest = false, toIsRest = false) {
    const out = { keys: {} };
    for (const s of ['L', 'R']) {
      if (!fromPose[s] || !toPose[s]) continue;
      const tA = fromIsRest ? alignedRestTranslation(fromPose[s].t, toPose[s].t) : fromPose[s].t;
      const tB = toIsRest ? alignedRestTranslation(toPose[s].t, fromPose[s].t) : toPose[s].t;
      const t = [
        tA[0] + (tB[0] - tA[0]) * wPos,
        tA[1] + (tB[1] - tA[1]) * wPos + archY,
        tA[2] + (tB[2] - tA[2]) * wPos,
      ];
      const qA = fromPose[s].q, qB = toPose[s].q;
      const q = new Float64Array(qB.length);
      for (let k = 0; k < q.length; k += 4) {
        blendQA.set(qA[k], qA[k + 1], qA[k + 2], qA[k + 3]);
        blendQB.set(qB[k], qB[k + 1], qB[k + 2], qB[k + 3]);
        blendQOut.copy(blendQA).slerp(blendQB, wRot);
        q[k] = blendQOut.x; q[k + 1] = blendQOut.y; q[k + 2] = blendQOut.z; q[k + 3] = blendQOut.w;
      }
      out[s] = { t, q };
    }
    return out;
  }
  function sampleClipAwarePose(m, t) {
    const cw = clipWindow?.enabled ? clipWindow : null;
    if (!cw) return { pose: sampleMotion(m, t, opts.fingerLead), keyScale: 1, phase: 'normal' };
    if (cw.leadIn > 0.01 && t < cw.start) {
      const u = THREE.MathUtils.clamp((t - (cw.start - cw.leadIn)) / cw.leadIn, 0, 1);
      // Palm leads slightly ahead of finger shaping + natural 2.4 cm preparation arc clears black keys cleanly
      const wPos = smootherstep(Math.min(1, u / 0.96));
      const wRot = smootherstep(Math.max(0, (u - 0.08) / 0.92));
      const archY = 0.024 * Math.pow(Math.sin(Math.PI * u), 1.35);
      const restPose = sampleMotion(m, m.t0 || 0, 0);
      const entryPose = sampleMotion(m, cw.start, opts.fingerLead);
      return { pose: blendTwoHandPoses(restPose, entryPose, wPos, wRot, archY, true, false), keyScale: 0, phase: 'leadIn' };
    }
    if (cw.leadOut > 0.01 && t > cw.end) {
      const v = THREE.MathUtils.clamp((t - cw.end) / cw.leadOut, 0, 1);
      const wPos = smootherstep(v);
      const wRot = smootherstep(Math.min(1, v / 0.88));
      const archY = 0.026 * Math.pow(Math.sin(Math.PI * v), 1.15);
      const exitPose = sampleMotion(m, cw.end, opts.fingerLead);
      const restPose = sampleMotion(m, m.t0 || 0, 0);
      const blended = blendTwoHandPoses(exitPose, restPose, wPos, wRot, archY, false, true);
      blended.keys = exitPose.keys;
      const keyRelease = Math.max(0, 1 - (t - cw.end) / 0.18);
      return { pose: blended, keyScale: keyRelease, phase: 'leadOut' };
    }
    const pose = sampleMotion(m, t, opts.fingerLead);
    // Smooth 35ms ramp-in on key depression at clip start so cutting near an active chord never snaps abruptly
    const keyGate = cw.leadIn > 0.01 ? THREE.MathUtils.clamp((t - cw.start) / 0.035, 0, 1) : 1;
    return { pose, keyScale: keyGate, phase: 'active' };
  }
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
    if (clipWindow?.enabled && (songTime < clipWindow.start || songTime > clipWindow.end)) return false;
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
    const sampled = motion ? sampleClipAwarePose(motion, t) : null;
    const pose = sampled?.pose || null;
    const keyScale = sampled?.keyScale ?? 1;
    const activeClip = (clipWindow?.enabled && clipWindow.cleanNotes) ? { start: clipWindow.start, end: clipWindow.end } : null;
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
      activeRig.appearance.sample(motion, activeClip ? THREE.MathUtils.clamp(t, activeClip.start, activeClip.end) : t);
      activeRig.model.updateMatrixWorld(true);
    }
    placeContactShadows(useSong && activeRig?.model.visible && motion?.hands);
    const sampledFx = sampleEffectTimeline(fxOptions, t);
    glowMats[5].emissive.set(sampledFx.left);
    glowMats[6].emissive.set(sampledFx.right);
    glowMats[5].color.copy(glowMats[5].emissive);
    glowMats[6].color.copy(glowMats[6].emissive);

    let lit = {};
    lastTilt = laneTilt(sampledFx);
    laneNow = laneReach(sampledFx.laneTop ?? 1, lastTilt);
    lastDepth = solidDepth();
    const laneFx = { ...sampledFx, solidDepth:lastDepth, laneAngle:lastTilt, upright:lastTilt > .001, laneLength: laneNow, lightBackdrop: isLightBackdrop(), clipWindow: activeClip };
    if (useSong) {
      lit = fallingNotes.update(t, layers.fallingNotes, laneFx);
    } else {
      liveClock = performance.now() / 1000;
      const liveItems = [...liveActive.values(), ...liveReleased.slice().reverse()];
      lit = fallingNotes.updateLive(liveClock, layers.fallingNotes, laneFx, liveItems);
      for (const item of liveActive.values()) item.keyRef.liveColor = item.color;
    }
    let allowedClipKeys = null;
    if (useSong && activeClip) {
      allowedClipKeys = new Set();
      const tKey = sampled?.phase === 'leadOut' ? activeClip.end : t;
      for (const c of motion.contacts || []) {
        if (c.phases.press[0] < activeClip.start - 0.025 || c.phases.press[0] > activeClip.end + 0.025) continue;
        if (tKey >= c.phases.press[0] - 0.02 && tKey <= c.phases.release[1] + 0.06) allowedClipKeys.add(c.keyId);
      }
    }
    for (const [id, k] of Object.entries(keyMesh)) {
      const keyAllowed = !allowedClipKeys || allowedClipKeys.has(id);
      const songAng = (useSong && keyAllowed) ? ((pose.keys[id] || 0) * keyScale) : 0;
      const liveBoost = k.pressLevel > 0.01 ? k.pressLevel * k.maxAngle : 0;
      const ang = Math.max(songAng, liveBoost);
      k.pivot.rotation.x = ang;
      const litId = lit[id] || 0;
      const kc = litId ? fallingNotes.keyColor(id) : null;
      if (sampledFx.highlightKeys === false || (layers.pianoCase && !layers.fallingNotes)) {
        k.mesh.material = k.base;
      } else if (ang > 1e-4 && k.pressLevel > 0.01) {
        k.litMaterial.color.copy(k.liveColor || new THREE.Color(sampledFx.right));
        k.litMaterial.emissive.copy(k.litMaterial.color);
        k.litMaterial.emissiveIntensity = 0.54 * (sampledFx.intensity ?? 0.9);
        k.mesh.material = k.litMaterial;
      } else if (ang > 1e-4 && kc) {
        k.litMaterial.color.copy(kc);
        k.litMaterial.emissive.copy(k.litMaterial.color);
        k.litMaterial.emissiveIntensity = 0.50 * (sampledFx.intensity ?? 0.8);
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
    if (useSong && keyScale > 0.01) {
      for (const c of motion.contacts || []) {
        if (activeClip && (c.phases.press[0] < activeClip.start - 0.025 || c.phases.press[0] > activeClip.end + 0.025)) continue;
        if (t < c.phases.press[0] || t > c.phases.release[1]) continue;
        active.push(`${c.hand}${c.finger}->${c.keyId}`);
        if (!layers.handUnderGlow || !layers.hands || !motion.hands || !activeRig) continue;
        const key = keyMesh[c.keyId], side = activeRig.keyLights[c.hand], i = c.finger-1;
        const depth = THREE.MathUtils.clamp(((pose.keys[c.keyId] || 0) * keyScale)/key.maxAngle,0,1);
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
        // Physically grounded at the depressed key surface / LED root slot (~1.1 cm above keybed) so light illuminates
        // only the pressing fingertip & immediately neighboring key edges instead of floating high above the hand.
        side.emitters[i].set(key.x, .011, THREE.MathUtils.clamp(padPosition.z, -.142, -.035) - .006, power * SKIN_GLOW);
        const j = (c.hand === 'L' ? 0 : 5) + i;           // localized glow onto the pressed key's neighbors & felt root
        spillEmitters[j].copy(side.emitters[i]); spillEmitters[j].w = power * SPILL_GAIN * 0.72;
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
        spillEmitters[spillIdx].set(k.x, .011, -.115, power * SPILL_GAIN * 0.72);
        spillIdx++;
      }
    }
    const pedalDown = (useSong && fallingNotes.sustainAt(t, activeClip)) || livePedalDown;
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
    for(const [pitch,item] of liveStrikes) if(liveClock-item.on>2) liveStrikes.delete(pitch);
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
    if (hasLive || hasAmbientLiveVfx() || liveClock-pedalTime<=.11) {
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
    liveStrikes.set(pitch, item);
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
    const tilt = laneTilt(sfx);
    if (Math.abs(solidDepth()-lastDepth) > .0001 || Math.abs(tilt-lastTilt) > .0001 || Math.abs(laneReach(sfx.laneTop ?? 1, tilt) - laneNow) > 1e-3) applyBakedAt(songTime);
    updateVisibility();
    updateForearmFade();
    updateSkinCinema();
    updateLiveGeometry(0);
    if (concert?.model.visible && layers.pianoModel==='grand') {
      const cw = clipWindow?.enabled ? clipWindow : null;
      const inClip = !cw || (songTime >= cw.start - 0.01 && songTime <= cw.end + 0.02);
      const song = layers.songNotes!==false && motion && inClip ? motion : null;
      const now=performance.now()*.001;
      const sustain=Math.max(liveTravel(now),song?fallingNotes.pedalTravel(songTime,cw?.cleanNotes?cw:null):0);
      concert.action.sample(song,songTime,liveStrikes,now,sustain);
    }
    const sampledFx = sampleEffectTimeline(fxOptions, songTime);
    const activeCam = overheadView ? overhead : camera;
    const autoDofFocus = activeCam.isPerspectiveCamera ? activeCam.position.distanceTo(camState.target) : 0.6;
    const dofFocus = (Number(lighting.dofFocus) > 0.05) ? Number(lighting.dofFocus) : autoDofFocus;
    const wantFocus = camState.distance < 0.75 ? THREE.MathUtils.clamp(0.56 + (camState.distance - 0.25) * 0.64, 0.54, 0.88) : 0.88;
    if (Math.abs((keyLight.shadow.focus || 0.88) - wantFocus) > 0.015) {
      keyLight.shadow.focus = wantFocus;
      keyLight.shadow.camera.updateProjectionMatrix();
    }
    const grandFace = concert?.model.visible && layers.pianoModel==='grand';
    lacquerGain.value = Math.min(1.5, Math.max(0, sampledFx.reflectionGain ?? 1));
    const mirrorGain = naturalLight || liveLow || (grandFace && camState.target.z < -.34 && camState.distance < .82) || !keysGroup.visible || activeCam===overhead || camState.pitch>1.45 ||
      (grandFace && camera.position.z < -.16) ? 0 : (sampledFx.reflectionGain ?? 1);
    keyboardMirror.draw(activeCam,keysGroup,activeRig?.model,vfxRoot,grandFace,mirrorGain);
    bloom.render(
      { ...sampledFx, bloom: Boolean(layers.fallingNotes && sampledFx.bloom) && !liveLow,
        naturalLight, lowPower: liveLow,
        ao: liveLow ? 0 : Math.max(0, Math.min(1.2, Number(lighting.ao ?? 0.72))),
        dof: liveLow ? 0 : Math.max(0, Math.min(1, Number(lighting.dof ?? 0))), dofFocus,
        filmTime: (motion && layers.songNotes !== false) ? songTime : liveClock, filmEnergy: fallingNotes.cameraEnergy(), cinemaLook: layers.cinemaLook },
      backdrop?.isColor ? backdrop : moodBgColor,
      layers.alphaBg,
      activeCam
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
    const loading = layers.pianoCase && layers.pianoModel && !concert ? loadConcert() : null;
    if (motion?.hands && activeRig && activeRig.variant !== wantedRig()) {
      return Promise.all([showRig(), loading]).then(() => {
        updateVisibility();
        applyBakedAt(songTime);
        draw();
      });
    }
    updateVisibility();
    applyBakedAt(songTime);
    draw();
    return loading;
  }

  function setCameraPreset(presetId) {
    const p = CAMERA_PRESETS[presetId];
    if (!p) return;
    overheadView = presetId === 'top';
    camState.target.set(...p.target);
    camState.distance = presetId==='grand' ? Math.max(p.distance,3.42/camera.aspect) : p.distance;
    camState.yaw = p.yaw;
    camState.pitch = p.pitch;
    camState.fov = p.fov;
    camState.roll = 0;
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
    if (patch.roll !== undefined && Math.abs(camState.roll - patch.roll) > eps) { camState.roll = patch.roll; changed = true; }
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
      roll: camState.roll,
      overhead: overheadView,
    };
  }

  // while a video is exported the picture is drawn at the export size (1920x1080, 3840x2160...), whatever the window does
  let exportSize = null;
  // low power (slower PCs): the live picture at 1 pixel per CSS pixel, a smaller shadow map and no glow pass. A video
  // being exported is always drawn at full quality.
  function applyQuality() {
    const low = liveLow = lowPower && !exportSize;
    renderer.setPixelRatio(exportSize || low ? 1 : Math.min(window.devicePixelRatio || 1, naturalLight ? 1.5 : 2));
    const map = low ? 1024 : 4096;
    if (keyLight.shadow.mapSize.x !== map) { keyLight.shadow.mapSize.set(map, map); keyLight.shadow.map?.dispose(); keyLight.shadow.map = null; }
  }
  function setLowPower(on, natural = naturalLight) {
    lowPower = !!on;
    if (naturalLight !== !!natural) {
      naturalLight = !!natural;
      renderer.toneMapping = stageTone();
      applyMoodState();
    }
    applyQuality();
    needsDraw = true;
    draw();
  }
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
    setCameraLocked,
    isCameraLocked: () => cameraLocked,
    setClipWindow(spec) {
      clipWindow = spec && spec.enabled ? {
        enabled: true,
        start: Number(spec.start) || 0,
        end: Number(spec.end) || 0,
        leadIn: Math.max(0, Number(spec.leadIn) || 0),
        leadOut: Math.max(0, Number(spec.leadOut) || 0),
        cleanNotes: spec.cleanNotes !== false,
      } : null;
      if (motion) {
        applyBakedAt(songTime);
        draw();
      }
    },
    getClipWindow: () => (clipWindow ? { ...clipWindow } : null),
    triggerLiveNoteOn,
    triggerLiveNoteOff,
    setLiveKeyPointer,
    setKeyLabels,
    setLivePedal(down) {
      if(livePedalDown===!!down) return;
      const now=performance.now()*.001;
      pedalStart=liveTravel(now);
      pedalTime=now;
      livePedalDown=!!down;
      needsDraw=true;
    },
    exportPngDataUrl() {
      draw();
      return cv.toDataURL('image/png');
    },
    startRecording,
    stopRecording,
    dispose() {
      keyboardMirror.dispose();
      concert?.sweep.dispose();
      concert?.floorTextures?.forEach(t => t.dispose());
      concert?.model.traverse(obj=>{
        if (obj.isMesh) {obj.geometry.dispose(); obj.material.dispose(); obj.dispose?.();}
      });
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
