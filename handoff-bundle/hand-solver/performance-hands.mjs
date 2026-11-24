import * as THREE from 'three';

// A local chart travels with the skin, so the enamel and caustics stay registered when fingers curl.
export function performanceGeometry(style, skin, hand, frames, side) {
  const base = id => frames.get(hand.fingers[id].jointNames[0]).origin;
  const wrist = frames.get(hand.wrist).origin;
  const across = base(5).clone().sub(base(2)).normalize();
  const normal = across.clone().cross(base(3).clone().sub(wrist)).normalize();
  const forward = normal.clone().cross(across);
  if (normal.y < 0) normal.negate();
  const center = base(2).clone().lerp(base(5), .5).lerp(wrist, .47);
  const wristY = wrist.clone().sub(center).dot(forward) * 1000;
  const segments = new Map();
  for (const finger of Object.values(hand.fingers)) finger.jointNames.forEach((name, i) => {
    const frame = frames.get(name);
    segments.set(frame.i, { i, origin: frame.origin, dir: new THREE.Vector3(0,1,0).transformDirection(frame.frame),
      length: finger.segmentLengthsM[i] });
  });
  const source = skin.geometry, positions = source.attributes.position, normals = source.attributes.normal;
  const geometry = new THREE.BufferGeometry();
  for (const key of ['normal', 'skinIndex', 'skinWeight']) geometry.setAttribute(key, source.attributes[key].clone());
  geometry.setIndex(source.index.clone());
  const vertices = new Float32Array(positions.count*3), chart = new Float32Array(positions.count*4);
  const digit = new Float32Array(positions.count), p = new THREE.Vector3(), n = p.clone(), d = p.clone();
  for (let i = 0; i < positions.count; i++) {
    p.fromBufferAttribute(positions,i); n.fromBufferAttribute(normals,i);
    d.copy(p).sub(center);
    const x = d.dot(across)*1000, y = d.dot(forward)*1000, back = n.dot(normal);
    chart.set([x,y,back,side === 'L' ? 0 : 1],4*i);
    const segment = segments.get(source.attributes.skinIndex.getX(i));
    digit[i] = segment ? (segment.i + THREE.MathUtils.clamp(d.copy(p).sub(segment.origin).dot(segment.dir)/segment.length,-.25,1.15))/3 : -.15;
    // A flared enamel gauntlet, or three soft ridges running down the dorsal glass. Pads keep their original shape.
    let relief;
    if (style === 'orrery') {
      const lip = Math.abs(y-wristY+11-.085*x);
      relief = .0035 * (1-THREE.MathUtils.smoothstep(lip,3,9));
    } else {
      const ridge = Math.cos(.22*x + .022*y);
      relief = .0028 * ridge*ridge * THREE.MathUtils.smoothstep(back,.18,.85)
        * (1-THREE.MathUtils.smoothstep(Math.abs(y+3),18,46));
    }
    p.addScaledVector(n, relief).toArray(vertices,3*i);
  }
  geometry.setAttribute('position', new THREE.BufferAttribute(vertices,3));
  geometry.setAttribute('handChart', new THREE.BufferAttribute(chart,4));
  geometry.setAttribute('digitProgress', new THREE.BufferAttribute(digit,1));
  return geometry;
}

// Two engraving plates in one texture. Red is gilding, green is inset enamel, blue is mother-of-pearl.
function engravings() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1024;
  const c = canvas.getContext('2d');
  c.fillStyle = '#000'; c.fillRect(0,0,1024,1024);
  const gold='#f00', inset='#0f0', pearl='#00f';
  let copperEdge = false;
  function path(d, color, width = 0) {
    const shape = new Path2D(d);
    if (copperEdge && color === gold) {
      c.strokeStyle=inset; c.lineWidth=width ? width+1.0 : 1.3; c.stroke(shape);
    }
    if (width) { c.strokeStyle=color; c.lineWidth=width; c.stroke(shape); }
    else { c.fillStyle=color; c.fill(shape); }
  }
  function ring(x,y,rx,ry,tilt,color,width) {
    c.beginPath(); c.ellipse(x,y,rx,ry,tilt,0,2*Math.PI);
    if (width) { c.lineWidth=width;c.strokeStyle=color;c.stroke(); }
    else {c.fillStyle=color;c.fill();}
  }
  function star(x,y,r,color) {
    c.save();c.translate(x,y);c.scale(r,r);
    path('M0 -1 Q.12 -.12 .72 0 Q.12 .12 0 1 Q-.12 .12 -.72 0 Q-.12 -.12 0 -1Z',color);
    c.restore();
  }
  for (let panel=0; panel<2; panel++) {
    copperEdge = panel === 1;
    c.save();c.setTransform(4,0,0,4,256+512*panel,400);c.lineCap=c.lineJoin='round';
    if (!panel) {
      ring(0,0,17,17,0,inset);
      ring(0,0,17,17,0,gold,.58);
      ring(0,0,23,10,-.52,gold,.68);
      path('M4 -12 C-2 -10 -6 -5 -5 1 C-4 7 2 10 8 8 C4 14 -7 13 -11 6 C-16 -3 -9 -13 0 -13 Q2 -13 4 -12Z',pearl);
      star(5,-2,3.9,gold); star(12,-21,2.4,pearl); star(-17,15,1.7,gold);
      path('M-23 -19 Q-8 -29 5 -22 M-14 22 Q-2 27 8 21',gold,.55);
      for (const [x,y,r] of [[-21,-11,.9],[-10,-23,.8],[17,12,1.1],[13,-14,.65],[-8,19,.65]]) ring(x,y,r,r,0,pearl);
      path('M-3 25 C-3 35 9 41 5 53 C3 62 -5 67 -5 83 M1 29 C2 38 12 44 8 52', gold,.8);
    } else {
      ring(0,0,12.2,12.2,0,inset);
      ring(0,0,11.5,11.5,0,gold,.72);
      for(let r=0;r<12;r++){
        c.save();c.rotate(r*Math.PI/6);
        const reach = r%3===0 ? 22 : r%2===0 ? 18 : 15;
        path(`M-1.4 -12.2 Q-.55 -15 0 ${-reach} Q.7 -15 1.4 -12.2Z`,gold);c.restore();
      }
      ring(0,0,7.9,7.9,0,gold);
      ring(-1,-1,4.8,4.8,0,inset);
      ring(-1,-1,3.4,3.4,0,pearl);
      path('M-18 -10 Q-23 0 -18 10 M18 -10 Q23 0 18 10 M-8 22 Q0 26 8 22',gold,.65);
      path('M0 27 Q-1 38 -11 47 Q-4 53 0 74 Q4 53 11 47 Q1 38 0 27Z',gold,.85);
      star(0,47,5,inset);
    }
    for (const [x,y] of [[-23,-32],[-7,-37],[10,-37],[24,-29]]) {
      path(`M${x} ${y+8} q-1 -4 0 -8`,gold,.72);star(x,y-1.6,1.5,gold);
    }
    c.restore();
  }
  const map = new THREE.CanvasTexture(canvas);
  map.flipY = false;
  return map;
}

const common = `
  varying vec4 vChart; varying float vDigit; uniform vec3 strikeTime;
  float stroke(float d, float width) {
    float a = clamp(fwidth(d)*.65,.10,.85);
    return 1.-smoothstep(width-a,width+a,abs(d));
  }
`;
const bubbles = `
  float airPocket(vec2 p, vec2 center, float radius) {
    vec2 q = p-center;
    float edge = stroke(length(q)-radius, max(.16,.1*radius));
    float tilt = dot(q/max(.001,length(q)), vec2(-.55,.83));
    float glint = 1.-smoothstep(.04,.48,length(q-vec2(-.35,.43)*radius));
    return edge*(.34+.58*tilt)+glint;
  }
`;
const enamel = `
  vec2 p = vChart.xy; float solar = vChart.w;
  float age = mix(strikeTime.x,strikeTime.y,solar);
  vec2 uv = vec2((clamp(p.x+64.,.5,127.5)+128.*solar)/256.,clamp(100.-p.y,.5,255.5)/256.);
  vec3 art = texture2D(engraving,uv).rgb * smoothstep(-.08,.55,vChart.z);
  vec3 lapis = mix(vec3(.013,.037,.093),vec3(.035,.12,.24),smoothstep(-28.,30.,p.x+.12*p.y));
  vec3 ivory = mix(vec3(.49,.33,.22),vec3(.85,.75,.62),smoothstep(-36.,16.,p.x*.55+p.y));
  vec3 base = mix(lapis,ivory,solar);
  float cuff = p.y+58.-.085*p.x;
  float lacquer = (1.-smoothstep(4.,5.,abs(cuff))) + .8*smoothstep(.62,.81,vDigit);
  base = mix(base,mix(vec3(.022,.16,.22),vec3(.28,.055,.037),solar),min(1.,lacquer));
  base = mix(base, mix(vec3(.009,.023,.062),vec3(.135,.041,.022),solar),art.g);
  float foil = max(art.r,max(stroke(abs(cuff)-5.4,.65),stroke((vDigit-.70)*75.,.55)*smoothstep(.45,.62,vDigit)));
  vec3 metal = mix(vec3(.58,.27,.065),vec3(.98,.66,.25),.5+.5*sin(.12*p.x+.10*p.y));
  diffuseColor.rgb = mix(mix(base,metal,foil),vec3(.86,.9,.91),art.b);
  float beat = (1.-smoothstep(.08,.73,age))*smoothstep(0.,.048,age);
`;
const water = `
  vec2 p=vChart.xy; float age=mix(strikeTime.x,strikeTime.y,vChart.w);
  float drift=strikeTime.z*.52;
  float bend=p.x + 5.5*sin(.057*p.y+drift) + 3.2*sin(.11*p.y-.55*drift);
  float ribbons = stroke(bend+8.*sin(.032*p.y)-5.,.82) + .65*stroke(bend+11.+.10*p.y,.52);
  float pool=.5+.5*sin(.065*bend+.035*p.y+drift*.32);
  vec3 base=mix(vec3(.008,.065,.165),vec3(.026,.37,.37),pool);
  base=mix(base,vec3(.22,.71,.62),.45*smoothstep(.54,.88,pool)+.24*smoothstep(.45,.9,vDigit));
  float ripple=p.y-(118.-215.*min(age,1.)) + 4.5*sin(.115*p.x);
  float wave=(stroke(ripple,2.) + .4*stroke(ripple-8.,.85))*(1.-smoothstep(.68,1.,age));
  float fresnel=pow(1.-abs(dot(normal,normalize(vViewPosition))),2.);
  float ribbon=clamp(ribbons,0.,1.)*smoothstep(-.25,.6,vChart.z);
  vec2 surf = p+vec2(2.8*sin(.06*p.y+drift), .75*sin(.11*p.x+drift));
  float lace=stroke(abs(sin(.084*surf.x+.041*surf.y)) - .74*abs(sin(.077*surf.y-.036*surf.x)),.028);
  float dorsal=smoothstep(.08,.68,vChart.z);
  vec2 bed=vec2(mix(p.x,-p.x,vChart.w),p.y);
  float air=airPocket(bed,vec2(-10.,-17.),3.6)+airPocket(bed,vec2(-6.,-8.),1.7)
    +airPocket(bed,vec2(-12.,-4.),.95)+airPocket(bed,vec2(10.,13.),2.4)+airPocket(bed,vec2(13.,19.),1.2);
  base+=dorsal*air*vec3(.29,.47,.45);
  diffuseColor.rgb=mix(base,vec3(.42,.94,.87),clamp(.44*ribbon+.52*wave+.55*fresnel+.13*lace*dorsal,0.,.93));
  diffuseColor.a=clamp(.79+.17*fresnel+.12*wave+.04*pool,0.,.99);
`;

export function performanceMaterial(style, timing) {
  const ceramic = style === 'orrery';
  const material = new THREE.MeshPhysicalMaterial({ roughness: ceramic ? .34 : .27, metalness: ceramic ? .13 : .08,
    clearcoat: ceramic ? .66 : .85, clearcoatRoughness: .22, transparent: !ceramic });
  const plate = ceramic ? engravings() : null;
  if (plate) material.addEventListener('dispose', () => plate.dispose());
  material.customProgramCacheKey = () => 'keytyr-' + style;
  material.onBeforeCompile = shader => {
    shader.uniforms.strikeTime = timing;
    if (plate) shader.uniforms.engraving={value:plate};
    shader.vertexShader = 'attribute vec4 handChart; attribute float digitProgress; varying vec4 vChart; varying float vDigit;\n'+
      shader.vertexShader.replace('#include <begin_vertex>','#include <begin_vertex>\n vChart=handChart; vDigit=digitProgress;');
    shader.fragmentShader = common + (ceramic ? 'uniform sampler2D engraving;\n' : bubbles) + shader.fragmentShader;
    // Surface normal is available here and the lighting equations still see our painted diffuse colour.
    shader.fragmentShader = shader.fragmentShader.replace('#include <normal_fragment_maps>',
      '#include <normal_fragment_maps>\n' + (ceramic ? enamel : water));
    shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>',
      (ceramic ? 'outgoingLight += (.045+.77*beat)*foil*vec3(1.,.52,.14) + .13*beat*art.b;' :
        'outgoingLight += (.055*ribbon+.47*wave+.14*fresnel)*vec3(.22,.96,.88);')+'\n#include <opaque_fragment>');
  };
  return material;
}

export function lastStrikeAge(times, t) {
  let lo=0, hi=times.length;
  while (lo<hi) {
    const mid=(lo+hi)>>>1;
    if (times[mid]<=t) lo=mid+1; else hi=mid;
  }
  return lo ? Math.min(2,t-times[lo-1]) : 2;
}
