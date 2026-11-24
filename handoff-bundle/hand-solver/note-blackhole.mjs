// Black hole (user reference 2026-11-21: a jet-black sphere, a thin bright ring at its edge, a glowing disc seen almost
// edge-on that crosses in front of it, and the far side of the disc bent over the top by gravity).
// - The hole itself is a camera-facing card drawn by one shader, so it looks the same from every camera and note layout.
// - A played note is pulled in: when its finger lets go, a piece of the note leaves the key, spirals in, stretches near
//   the edge and is swallowed. Each strike also throws a few sparks that follow it.
// Positions are pure functions of song time (scrubbing and recording stay in sync). Lives in the note group.
import * as THREE from 'three';

const R = 0.068;           // event horizon radius (m)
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
const HOLE_FS = `uniform float clock, energy; uniform vec3 leftImpact,rightImpact;  varying vec2 vP;
  float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y); }
  float fbm(vec2 p){ float v = 0.0, a = 0.5; for (int i = 0; i < 4; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; } return v; }
  void main(){
    vec2 p = mat2(.999,-.045,.045,.999)*vP;
    float x=p.x, y=p.y, r=length(p);
    float fade=(1.-smoothstep(4.5,7.4,abs(x)))*(1.-smoothstep(2.5,4.,abs(y)));
    float pulse=.94+.12*energy;
    vec3 silver=vec3(.79,.84,1.), ivory=vec3(1.,.91,.79);
    float theta=atan(y,x);
    // Rotating density knots shear faster along the inner edge.
    float phase=theta-clock*.58/pow(max(1.,r),1.5);
    float lanes=fbm(vec2(cos(phase)*3.+r*13.,sin(phase)*3.+r*8.));
    float sky=smoothstep(-.75,.8,y);
    float halo=exp(-pow((r-1.29)/.24,2.));
    float outer=exp(-pow((r-1.48)/.49,2.));
    float strands=.5+.5*cos(57.*r+5.*sin(phase*2.)+7.*lanes);
    vec3 arc=mix(silver,ivory,.48)*halo*(.43+.57*sky)*(.58+.31*lanes+.11*strands);
    arc+=silver*.12*outer*(.35+.65*lanes);
    arc+=ivory*.65*exp(-abs(r-1.025)*52.);
    vec3 impact=x<0.?leftImpact:rightImpact;
    float crescent=exp(-abs(r-1.055)*27.)*exp(-pow((y+.32)/.42,2.));
    arc+=min(impact,vec3(1.8))*crescent;
    vec3 shade=vec3(.002,.003,.006);
    float wings=abs(x);
    float lip=-.08+.07*exp(-pow((wings-1.2)/.55,2.));
    float depth=(y-lip)/(.050+.016*wings);
    float flow=fbm(vec2(x*.74-clock*.56,depth*2.1));
    float strata=.5+.5*sin(9.*depth+7.*flow+x*.3);
    float widthFade=1./(1.+.16*x*x);
    float gas=exp(-abs(depth+.75)*.85)*widthFade;
    float edge=exp(-abs(depth)*2.)*widthFade;
    vec3 stream=mix(silver,ivory,.68)*gas*(.34+.60*strata)*(.70+.48*flow)
                +ivory*edge*.95;
    float shadow=1.-smoothstep(.98,1.015,r);
    float dust=clamp(gas*(.53+.32*strata),0.,.87);
    vec3 colour=((arc*(1.-shadow)+shade*shadow)*(1.-dust)+stream)*fade*pulse;
    gl_FragColor=vec4(colour, max(shadow,dust*fade));
  }`;

export function createBlackHole(group, line, height, left, right) {
  const plane = new THREE.Vector3((left + right) / 2, height + 0.003, line - 0.27);    // middle of the note area
  const hole = plane.clone().add(new THREE.Vector3(0, LIFT, 0));
  const root = new THREE.Group();
  group.add(root);

  const holeMat = new THREE.ShaderMaterial({
    uniforms: {
      halfSize: { value: new THREE.Vector2(R * 8, R * 4.5) }, leftImpact:{value:new THREE.Color(0)}, rightImpact:{value:new THREE.Color(0)}, clock: { value: 0 }, energy: { value: 0 },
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
  const sparks = new THREE.Points(geo, new THREE.ShaderMaterial({
    vertexShader: `attribute float size; attribute vec3 color; varying vec3 vColor;
      void main(){ vColor = color; vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = clamp(size * 1400.0 / -mv.z, 1.0, 40.0); gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `varying vec3 vColor;
      void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
        float a = pow(1.0 - r, 2.2); gl_FragColor = vec4(vColor * a, a); }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  }));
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
        gl_FragColor = vec4(silk, a); }`,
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

  return {
    reset() {
      holeMat.uniforms.leftImpact.value.setRGB(0,0,0);
      holeMat.uniforms.rightImpact.value.setRGB(0,0,0);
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
    flush(time, options) {
      root.visible = !!options.blackhole;
      if (!root.visible) return;
      geo.setDrawRange(0, count);
      for (const a of ['position', 'color', 'size']) geo.getAttribute(a).needsUpdate = true;
      pulls.count = nPull;
      flight.needsUpdate = true;
      pulls.instanceColor.needsUpdate = true;
      const u = holeMat.uniforms;
      u.clock.value = time;
      u.energy.value = Math.min(1, energy / 40);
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
