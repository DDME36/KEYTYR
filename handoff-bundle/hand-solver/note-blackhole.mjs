// Black hole (user reference 2026-11-21: a jet-black sphere, a thin bright ring at its edge, a glowing disc seen almost
// edge-on that crosses in front of it, and the far side of the disc bent over the top by gravity).
// - The hole itself is a camera-facing card drawn by one shader, so it looks the same from every camera and note layout.
// - A played note is pulled in: when its finger lets go, a piece of the note leaves the key, spirals in, stretches near
//   the edge and is swallowed. Each strike also throws a few sparks that follow it.
// Positions are pure functions of song time (scrubbing and recording stay in sync). Lives in the note group.
import * as THREE from 'three';

const R = 0.062;           // shadow radius (m); the disc reaches 6.6 x this
const LIFT = 0.08;         // the hole floats this far off the note plane, so its lower half is not cut by the floor
const SPARK_LIFE = 2.6;    // seconds from the strike until a spark is swallowed
const PULL_S = 1.9;        // seconds from the finger's release until that note is swallowed
const PER_NOTE = 10;       // sparks per note at full velocity
const MAX_SPARKS = 2400, MAX_PULLS = 400;

const hash = n => { const s = Math.sin(n * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s); };

const HOLE_VS = `uniform vec2 halfSize; varying vec2 vP;
  void main(){ vP = position.xy * halfSize / ${R.toFixed(4)};
    vec4 mv = modelViewMatrix * vec4(0.0, 0.0, 0.0, 1.0); mv.xy += position.xy * halfSize;
    gl_Position = projectionMatrix * mv; }`;
const HOLE_FS = `uniform float clock, energy, tintMix, bhGain; uniform vec3 leftImpact, rightImpact, tintA, tintB; varying vec2 vP;
  // Units: the shadow radius is 1. A thin gas disc seen almost edge-on, after the look of physically traced black holes:
  // white-hot near the hole, amber then ember further out; the side turning toward the camera brighter and whiter
  // (Doppler beaming); the far side bent over the top (and a thin image under the bottom) by the hole's gravity; a
  // hair-thin photon ring on the edge of the shadow (user 2026-11-27: make the black hole beautiful and realistic).
  float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y); }
  float fbm(vec2 p){ float v = 0.0, a = 0.5; for (int i = 0; i < 5; i++) { v += a * noise(p); p *= 2.07; a *= 0.5; } return v; }
  const float RIN = 1.32, ROUT = 6.6, ELEV = 0.17;     // disc inner / outer radius, sine of the viewing elevation
  // light from the disc at radius rho, azimuth phi; dop in -1..1: +1 moving straight at the camera (left), -1 away
  vec3 disc(float rho, float phi, float dop, float detail){
    if (rho < RIN * 0.92 || rho > ROUT) return vec3(0.0);
    float inner = smoothstep(RIN * 0.92, RIN * 1.06, rho), outer = 1.0 - smoothstep(ROUT * 0.55, ROUT, rho);
    float spin = phi - clock * 0.9 / pow(rho, 1.5);                 // inner gas turns faster
    float gas = fbm(vec2(log(rho) * 6.5, spin * 2.2 + rho * 0.6) * vec2(1.0, 1.6) + detail);
    float lanes = 0.55 + 0.9 * smoothstep(0.32, 0.78, gas);         // bright and dark lanes of gas
    float doppler = 1.0 + 0.55 * dop;
    float beam = doppler * doppler * doppler;
    float temp = clamp(pow(RIN / rho, 0.85) * (0.75 + 0.25 * doppler), 0.0, 1.35);
    vec3 ember = vec3(0.55, 0.14, 0.04), amber = vec3(1.0, 0.52, 0.17), gold = vec3(1.0, 0.80, 0.50), white = vec3(1.0, 0.96, 0.90);
    vec3 themeMid = mix(tintA, tintB, 0.5 - 0.5 * dop);
    ember = mix(ember, themeMid * 0.36, tintMix);
    amber = mix(amber, themeMid * 0.98, tintMix);
    gold = mix(gold, mix(themeMid, vec3(1.0), 0.52), tintMix);
    vec3 col = temp < 0.45 ? mix(ember, amber, temp / 0.45) : temp < 0.8 ? mix(amber, gold, (temp - 0.45) / 0.35)
             : mix(gold, white, clamp((temp - 0.8) / 0.4, 0.0, 1.0));
    float bright = pow(RIN / rho, 2.1) * inner * outer * lanes * beam;
    return col * bright * 1.35;
  }
  void main(){
    vec2 p = mat2(.999,-.045,.045,.999) * vP;
    float x = p.x, y = p.y, r = length(p), th = atan(y, x);
    float box = (1.0 - smoothstep(6.2, 7.8, abs(x))) * (1.0 - smoothstep(3.2, 4.4, abs(y)));
    float pulse = 0.92 + 0.16 * energy;
    float side = -x / (abs(x) + 0.6);                                // smooth: no seam down the middle
    float shadow = 1.0 - smoothstep(0.985, 1.012, r);

    // direct image of the disc: the plane seen from just above, squashed into a band
    float yd = y / ELEV;
    float rho = length(vec2(x, yd)), phi = atan(yd, x);
    vec3 direct = disc(rho, phi, -x / max(rho, 1e-3), 0.0);
    float near = smoothstep(0.05, -0.05, yd);                       // the near half passes in front of the shadow
    float soft = exp(-pow(abs(yd) / (0.75 + 0.18 * rho), 2.0));     // gas has some depth, densest in the mid plane
    direct *= 0.55 + 0.45 * soft;

    // the far half of the disc, bent up over the top of the shadow, and a thinner image under the bottom
    float up = smoothstep(-0.10, 0.45, sin(th)), down = smoothstep(-0.10, 0.45, -sin(th));
    float rhoTop = RIN + (r - 1.04) * 4.2, rhoLow = RIN + (r - 1.02) * 7.5;   // a clean band hugging the shadow
    vec3 lensed = disc(rhoTop, 3.14159 - th, -x / max(r, 1e-3), 3.7) * up * 1.35 + disc(rhoLow, -th, -x / max(r, 1e-3), 7.1) * down * 0.4;
    lensed *= smoothstep(1.0, 1.06, r);

    // photon ring: a hair-thin bright line right on the edge, a little brighter on the approaching side
    float ring = exp(-pow((r - 1.024) / 0.010, 2.0)) * (0.85 + 0.35 * side);
    vec3 ringCol = vec3(1.0, 0.92, 0.80) * ring * 1.6;
    vec3 impact = x < 0.0 ? leftImpact : rightImpact;              // notes landing light the ring on their side
    ringCol += min(impact, vec3(1.8)) * exp(-pow((r - 1.03) / 0.05, 2.0)) * exp(-pow((y + 0.32) / 0.5, 2.0));

    // faint warm glow of the whole disc in the surrounding space, never a uniform white halo
    vec3 glowTint = mix(vec3(1.0, 0.55, 0.22), mix(tintA, tintB, smoothstep(-3.0, 3.0, x)), tintMix);
    vec3 glow = glowTint * 0.07 * exp(-max(r - 1.0, 0.0) / 1.4) * (0.6 + 0.4 * up) * (1.0 + 0.4 * side);

    vec3 behind = (lensed + ringCol + glow + direct * (1.0 - near)) * (1.0 - shadow);
    vec3 front = direct * near;
    vec3 colour = (behind + front) * box * pulse * bhGain;
    float dust = clamp(length(front) * 0.35, 0.0, 0.6);              // the near disc dims what falls behind it
    gl_FragColor = vec4(colour, max(shadow * (1.0 - clamp(length(front), 0.0, 1.0)), dust) * box);
    #include <colorspace_fragment>
  }`;

export function createBlackHole(group, line, height, left, right) {
  const plane = new THREE.Vector3((left + right) / 2, height + 0.003, line - 0.27);    // middle of the note area
  const hole = plane.clone().add(new THREE.Vector3(0, LIFT, 0));
  const root = new THREE.Group();
  group.add(root);

  const holeMat = new THREE.ShaderMaterial({
    uniforms: {
      halfSize: { value: new THREE.Vector2(R * 8, R * 4.5) }, leftImpact:{value:new THREE.Color(0)}, rightImpact:{value:new THREE.Color(0)},
      tintA: { value: new THREE.Color('#90b5ef') }, tintB: { value: new THREE.Color('#eaceaa') },
      tintMix: { value: 0.45 }, bhGain: { value: 1.0 }, clock: { value: 0 }, energy: { value: 0 },
    },
    vertexShader: HOLE_VS, fragmentShader: HOLE_FS,
    transparent: true, depthWrite: false,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
  });
  const holeMesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), holeMat);
  holeMesh.position.copy(hole);
  holeMesh.frustumCulled = false;
  holeMesh.renderOrder = 10;                                // after the notes, so the dark hides what falls behind it

  // sparks
  const pos = new Float32Array(MAX_SPARKS * 3), col = new Float32Array(MAX_SPARKS * 3), size = new Float32Array(MAX_SPARKS);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute('size', new THREE.BufferAttribute(size, 1).setUsage(THREE.DynamicDrawUsage));
  const sparkUniforms = { pixelScale: { value: 720 } };
  const sparks = new THREE.Points(geo, new THREE.ShaderMaterial({
    uniforms: sparkUniforms,
    vertexShader: `attribute float size; attribute vec3 color; uniform float pixelScale; varying vec3 vColor;
      void main(){ vColor = color; vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = clamp(size * pixelScale * 1.95 / -mv.z, 1.0, 96.0); gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `varying vec3 vColor;
      void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
        float a = pow(1.0 - r, 2.2); gl_FragColor = vec4(vColor * a, a);
        #include <colorspace_fragment> }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  }));
  const bufSize = new THREE.Vector2();
  sparks.onBeforeRender = renderer => { sparkUniforms.pixelScale.value = renderer.getDrawingBufferSize(bufSize).y; };
  sparks.frustumCulled = false;

  // pieces of played notes being pulled in: glowing strips, stretched along their path
  const pulls = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1, 1, 16).rotateX(-Math.PI / 2), new THREE.ShaderMaterial({
    uniforms:{sink:{value:hole},keyLine:{value:line},keyHeight:{value:height+.003},launchTravel:{value:.39}},
    vertexShader: `attribute vec4 flight; uniform vec3 sink; uniform float keyLine,keyHeight,launchTravel;
      varying vec2 vUv; varying vec3 vColor;
      vec2 route(float u){
        vec2 launch=vec2(flight.x,keyLine-launchTravel*u);
        float offset=abs(flight.x-sink.x);
        float bend=mix(.26,.15,smoothstep(0.,.55,offset));
        if(u<=bend)return launch;
        float t=(u-bend)/(1.-bend);
        // Approach the near side first, then sweep a tightening, oblique arc.
        float flank=flight.x<sink.x?-1.:1.;
        float entry=atan(keyLine-launchTravel*bend-sink.z,abs(flight.x-sink.x));
        float angle=mix(entry,-1.48,t*t);
        float radius=mix(.165,0.,smoothstep(.25,1.,t));
        vec2 orbit=sink.xz+radius*vec2(flank*cos(angle),.79*sin(angle)+.21*cos(angle));
        return mix(launch,orbit,smoothstep(0.,.63,t));
      }
      void main(){
        vUv=uv; vColor=instanceColor;
        float u=mix(flight.y,flight.z,uv.y);
        vec2 centre=route(u);
        vec2 tangent=normalize(route(u+.001)-route(u-.001));
        vec2 normal=vec2(-tangent.y,tangent.x);
        float proximity=1.-smoothstep(.025,.19,distance(centre,sink.xz));
        float bank=(flight.x<sink.x?-.65:.65)*proximity;
        float side=(uv.x-.5)*flight.w*(1.-.75*proximity);
        centre+=normal*side*cos(bank);
        float y=mix(keyHeight,sink.y,smoothstep(.26,.91,u))+side*sin(bank);
        gl_Position=projectionMatrix*modelViewMatrix*vec4(centre.x,y,centre.y,1.);
      }`,
    fragmentShader: `varying vec2 vUv; varying vec3 vColor;
      void main(){ vec2 d = abs(vUv - 0.5) * 2.0;
        float a = (1.0 - smoothstep(0.92, 1.0, d.x)) * (1.0 - smoothstep(0.94, 1.0, d.y));
        float filament=exp(-15.*d.x*d.x);
        vec3 silk=mix(vColor,vec3(1.,.9,.77)*length(vColor),.19*filament);
        gl_FragColor = vec4(silk, a);
        #include <colorspace_fragment> }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
  }), MAX_PULLS);
  pulls.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(MAX_PULLS * 3), 3);
  const flight=new THREE.InstancedBufferAttribute(new Float32Array(MAX_PULLS*4),4).setUsage(THREE.DynamicDrawUsage);
  pulls.geometry.setAttribute('flight',flight);
  pulls.frustumCulled = false;
  root.add(sparks, pulls, holeMesh);

  // the path into the hole: spiral in the note plane, rising to the hole as it closes in (s: 0 at the key, 1 swallowed)
  const at = (x, z, y, s, keyX, out) => {
    const travel=pulls.material.uniforms.launchTravel.value;
    const bend=THREE.MathUtils.lerp(.26,.15,THREE.MathUtils.smoothstep(Math.abs(keyX-plane.x),0,.55));
    const zLaunch=z-travel*s, t=Math.max(0,(s-bend)/(1-bend));
    const blend=THREE.MathUtils.smoothstep(t,0,.63);
    const flank=keyX<plane.x?-1:1;
    const entry=Math.atan2(line-travel*bend-plane.z,Math.abs(x-plane.x));
    const angle=THREE.MathUtils.lerp(entry,-1.48,t*t);
    const radius=THREE.MathUtils.lerp(.165,0,THREE.MathUtils.smoothstep(t,.25,1));
    return out.set(THREE.MathUtils.lerp(x,plane.x+flank*radius*Math.cos(angle),blend),
      THREE.MathUtils.lerp(y,hole.y,THREE.MathUtils.smoothstep(s,.22,.91)),
      THREE.MathUtils.lerp(zLaunch,plane.z+radius*(.79*Math.sin(angle)+.21*Math.cos(angle)),blend));
  };

  let count = 0, nPull = 0, energy = 0;
  const white = new THREE.Color(1, 0.96, 0.9), tmp = new THREE.Color();
  const p = new THREE.Vector3();

  const centerX = (left + right) / 2;
  function placeFor(options) {
    if (!options) return;
    const lane = Number.isFinite(options.laneLength) ? Math.max(0.572, Math.min(2.2, options.laneLength)) : 0.572;
    const zDist = lane > 0.62 ? Math.min(0.95, Math.max(0.27, lane * 0.44)) : 0.27;
    const sizeK = (options.blackholeSize ?? 1) * (lane > 0.68 ? Math.min(1.38, Math.sqrt(lane / 0.64)) : 1);
    plane.set(centerX, height + 0.003, line - zDist);
    hole.set(centerX, plane.y + LIFT * Math.min(1.6, zDist / 0.27), plane.z);
    holeMesh.position.copy(hole);
    holeMat.uniforms.halfSize.value.set(R * 8 * sizeK, R * 4.5 * sizeK);
    pulls.material.uniforms.sink.value.copy(hole);
  }

  return {
    reset(options = null) {
      holeMat.uniforms.leftImpact.value.setRGB(0,0,0);
      holeMat.uniforms.rightImpact.value.setRGB(0,0,0);
      if (options) placeFor(options);
      count = 0; nPull = 0; energy = 0; },
    // sparks thrown by a strike
    note(event, time, options) {
      const age = time - event.on;
      if (age < 0 || age > SPARK_LIFE) return;
      const n = Math.round(PER_NOTE * (0.45 + 0.55 * event.velocity) * (options.particleGain ?? 1));
      for (let i = 0; i < n && count < MAX_SPARKS; i++) {
        const h1 = hash(event.index * 17 + i), h2 = hash(event.index * 31 + i * 7), h3 = hash(event.index * 53 + i * 13);
        const s = age / (SPARK_LIFE * (0.7 + 0.3 * h1));
        if (s >= 1) continue;
        at(event.x + (h2 - 0.5) * 0.012, line - 0.004 - h3 * 0.02, height + 0.004 + 0.03 * h2 * Math.sin(Math.PI * Math.min(1, s * 2)), s, event.x, p);
        const k = count * 3;
        pos[k] = p.x; pos[k + 1] = p.y; pos[k + 2] = p.z;
        const fade = Math.min(1, s * 12) * (1 - THREE.MathUtils.smoothstep(s, 0.82, 1));
        tmp.copy(event.color || white).multiplyScalar(fade * (0.55 + 0.45 * event.velocity) * (1 + 0.6 * s));
        col[k] = tmp.r; col[k + 1] = tmp.g; col[k + 2] = tmp.b;
        size[count] = (0.0022 + 0.0024 * h3) * (options.particleSize ?? 1) * (1 - 0.6 * s);
        count++;
        energy += fade * (s > 0.6 ? 0.6 : 0.15);
      }
    },
    // The leading edge departs on strike; only the trailing edge departs on release.
    pull(event, time, width, speed = .39 / PULL_S) {
      pulls.material.uniforms.launchTravel.value=speed*PULL_S;
      const head=Math.min(1,(time-event.on)/PULL_S);
      const tail=Math.max(0,(time-event.off)/PULL_S);
      if(head<=tail || nPull>=MAX_PULLS)return;
      const arrival=(time-event.on)/PULL_S;
      const pulse=Math.max(0,1-Math.abs(arrival-.79)/.16);
      const rim=event.x<hole.x?holeMat.uniforms.leftImpact:holeMat.uniforms.rightImpact;
      rim.value.add(tmp.copy(event.color || white).multiplyScalar(pulse*pulse*event.velocity*2.4));
      flight.setXYZW(nPull,event.x,tail,head,width);
      tmp.copy(event.color || white).multiplyScalar(.75+.45*event.velocity);
      pulls.setColorAt(nPull++,tmp);
      energy+=head-tail;
    },
    flush(time, options, themeLeft = null, themeRight = null) {
      root.visible = !!options.blackhole;
      if (!root.visible) return;
      placeFor(options);
      geo.setDrawRange(0, count);
      for (const a of ['position', 'color', 'size']) geo.getAttribute(a).needsUpdate = true;
      pulls.count = nPull;
      flight.needsUpdate = true;
      pulls.instanceColor.needsUpdate = true;
      const u = holeMat.uniforms;
      u.clock.value = time;
      u.energy.value = Math.min(1, energy / 40);
      u.tintMix.value = options.blackholeTint ?? 0.45;
      u.bhGain.value = options.blackholeGain ?? 1;
      if (themeLeft) u.tintA.value.copy(themeLeft);
      else if (options.left) u.tintA.value.set(options.left);
      if (themeRight) u.tintB.value.copy(themeRight);
      else if (options.right) u.tintB.value.set(options.right);
    },
    hole,
  };
}

// self-check: a spark starts at its key, a pulled note ends at the hole
{
  const g = new THREE.Group(), bh = createBlackHole(g, -0.15, 0.013, -0.6, 0.6);
  const ev = { on: 0, off: 0.5, x: 0.3, velocity: 1, index: 3, color: new THREE.Color(1, 0, 0) };
  bh.reset(); bh.note(ev, 0.01, {}); bh.flush(0.01, { blackhole: true });
  const p0 = g.children[0].children[0].geometry.getAttribute('position').array;
  console.assert(Math.abs(p0[0] - 0.3) < 0.02 && Math.abs(p0[2] + 0.155) < 0.03, 'black hole: spark starts at its key');
  const ribbons=g.children[0].children[1];
  function sample(time) {
    bh.reset();bh.pull(ev,time,.02);bh.flush(time,{blackhole:true});
    return [...ribbons.geometry.getAttribute('flight').array.slice(0,4)];
  }
  const held=sample(.25), release=sample(ev.off), after=sample(ev.off+.001);
  console.assert(held[1]===0 && held[2]>0 && release[1]===0 && after[1]<.001 && Math.abs(after[2]-release[2])<.001,'black hole: ribbon releases continuously');
  sample(ev.off+PULL_S+.001);
  console.assert(ribbons.count===0,'black hole: ribbon swallowed');
}
