import * as THREE from 'three';
import { mergeGeometries } from '../character-viewer/vendor/utils/BufferGeometryUtils.js';

const vector = (...coords) => new THREE.Vector3(...coords);

// A pleated sleeve cut around the actual forearm in bind space. The turned hem has
// an inner lip so that the folded lining is visible when the wrist bends.
function foldedSleeve(skin, hand, frames, side) {
  const arm = frames.get(hand.forearm), wrist = frames.get(hand.wrist).origin;
  const axis = arm.origin.clone().sub(wrist).normalize();
  const across = frames.get(hand.fingers[5].jointNames[0]).origin.clone()
    .sub(frames.get(hand.fingers[2].jointNames[0]).origin);
  across.addScaledVector(axis, -across.dot(axis)).normalize();
  const top = axis.clone().cross(across).normalize();
  if (top.y < 0) top.negate();
  const forwardWinding = across.clone().cross(axis).dot(top) > 0;

  const samples = [], delta = vector();
  let length = 0;
  const pos = skin.geometry.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    delta.fromBufferAttribute(pos, i).sub(wrist);
    const depth = delta.dot(axis);
    if (depth < .002) continue;
    samples.push([depth, delta.dot(across), delta.dot(top)]);
    length = Math.max(length, depth);
  }
  function section(distance) {
    const box = new THREE.Box2();
    const point = new THREE.Vector2();
    for (const [depth, x, y] of samples) {
      if (Math.abs(distance - depth) < .014) box.expandByPoint(point.set(x, y));
    }
    if (box.isEmpty()) {
      const closest = samples.reduce((a,b) => Math.abs(a[0]-distance) < Math.abs(b[0]-distance) ? a : b);
      for (const [depth,x,y] of samples) if (Math.abs(depth-closest[0]) < .014) box.expandByPoint(point.set(x,y));
    }
    return {center:box.getCenter(point.clone()), radius:box.getSize(point).multiplyScalar(.5)};
  }
  const faces = [], positions = [], colors = [], chart = [], joints = [], weights = [];
  const folds = 18;
  const palette = side === 'L' ? [0x28365e,0x415983,0x587999] : [0x4c345c,0x725478,0x966e8b];
  const color = new THREE.Color();
  // Each row gives the depth from wrist, extra cloth width and colour of its outgoing strip.
  const rows = [
    [.012,.001,0xb77754],[.008,.008,0xffc575],[.010,.012,0xffdfa1],
    [.014,.011,0x9b554b],[.017,.011,null],[.040,.009,null],
    [Math.max(.062,length*.56),.006,null],[length+.001,.004,0x51445e],[length+.001,-.003,0x51445e],
  ].map(([d,flare,paint]) => ({d,flare,paint,...section(Math.min(length,d))}));
  function vertex(row, i) {
    const u = i / folds, angle = (u-.5) * Math.PI*2;
    const pleat = i % 2 ? 1.01 : 1.13;
    const end = Math.max(0,1-row.d/.052);
    const distance = row.d + end * (.0035*Math.cos(3*angle)+.0025*Math.sin(angle));
    const x = row.center.x + (row.radius.x+.003+row.flare) * Math.sin(angle)*pleat;
    const y = row.center.y + (row.radius.y+.003+row.flare) * Math.cos(angle)*pleat;
    const point = wrist.clone().addScaledVector(axis,distance).addScaledVector(across,x).addScaledVector(top,y);
    positions.push(point.x,point.y,point.z);
    colors.push(color.r,color.g,color.b);
    chart.push(u,distance*1000,0,1);
    joints.push(arm.i,0,0,0); weights.push(1,0,0,0);
  }
  for (let r=0; r<rows.length-1; r++) {
    for (let i=0; i<folds; i++) {
      color.setHex(rows[r].paint ?? palette[i%2 ? 0 : (i%6===2 ? 2 : 1)]);
      const a = positions.length/3;
      vertex(rows[r],i); vertex(rows[r],i+1); vertex(rows[r+1],i+1); vertex(rows[r+1],i);
      if (forwardWinding) faces.push(a,a+1,a+2,a,a+2,a+3);
      else faces.push(a,a+2,a+1,a,a+3,a+2);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setIndex(faces);
  g.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  g.setAttribute('paperChart',new THREE.Float32BufferAttribute(chart,4));
  const IndexArray = skin.geometry.attributes.skinIndex.array.constructor;
  g.setAttribute('skinIndex',new THREE.BufferAttribute(new IndexArray(joints),4));
  g.setAttribute('skinWeight',new THREE.Float32BufferAttribute(weights,4));
  g.computeVertexNormals();
  return g;
}

export function animeGeometry(skin, hand, frames, nails, side) {
  const body = new THREE.BufferGeometry(), src = skin.geometry;
  for (const name of ['position','normal','skinIndex','skinWeight']) body.setAttribute(name,src.attributes[name]);
  body.setIndex(src.index);
  const nailFrames = new Map();
  for (const [id,nail] of Object.entries(nails)) {
    const joint = frames.get(nail.jointName);
    const up = vector(...nail.normalDistalLocal).transformDirection(joint.frame);
    const along = vector(0,1,0).transformDirection(joint.frame);
    nailFrames.set(joint.i,{up,along,across:along.clone().cross(up).normalize(),
      center:vector(...nail.centerDistalLocalM).applyMatrix4(joint.frame),
      width: id === '1' ? .0061 : id === '5' ? .0042 : .0051, length:hand.fingers[id].segmentLengthsM[2]*.32});
  }
  const count = src.attributes.position.count, colors = new Float32Array(count*3), chart = new Float32Array(count*4);
  const complexion = new THREE.Color(0xf5ba9e), blush = new THREE.Color(0xe89b88);
  const p = vector(), n = vector(), tint = new THREE.Color();
  for (let i=0; i<count; i++) {
    const nail = nailFrames.get(src.attributes.skinIndex.getX(i));
    p.fromBufferAttribute(src.attributes.position,i); n.fromBufferAttribute(src.attributes.normal,i);
    tint.copy(complexion);
    if (nail) {
      p.sub(nail.center);
      chart.set([p.dot(nail.across)/nail.width,p.dot(nail.along)/nail.length,n.dot(nail.up),0],4*i);
      tint.lerp(blush,.44);
    } else chart.set([0,-4,-1,0],4*i);
    tint.toArray(colors,3*i);
  }
  body.setAttribute('color',new THREE.BufferAttribute(colors,3));
  body.setAttribute('paperChart',new THREE.BufferAttribute(chart,4));
  const sleeve = foldedSleeve(skin,hand,frames,side);
  const geometry = mergeGeometries([body,sleeve]);
  sleeve.dispose();
  return geometry;
}

export function animeMaterial() {
  const material = new THREE.MeshStandardMaterial({vertexColors:true,roughness:.74});
  material.customProgramCacheKey = () => 'keytyr-paper-star';
  material.onBeforeCompile = shader => {
    shader.vertexShader = 'attribute vec4 paperChart; varying vec4 vPaper;\n'+shader.vertexShader
      .replace('#include <begin_vertex>', '#include <begin_vertex>\n vPaper=paperChart;');
    shader.fragmentShader = 'varying vec4 vPaper;\n'+shader.fragmentShader
      .replace('#include <color_fragment>', `#include <color_fragment>
        if (vPaper.w > .5) {
          vec2 q=vec2((vPaper.x-.5)*191.,vPaper.y-30.);
          q.x+=.13*q.y;
          float theta=atan(q.x,q.y+.00001);
          const float sector=6.2831853/5.;
          float angle=abs(mod(theta+.5*sector,sector)-.5*sector);
          vec2 edge=.47*vec2(sin(.5*sector),cos(.5*sector))-vec2(0.,1.);
          float radius=-edge.x/(sin(angle)*edge.y-cos(angle)*edge.x);
          float distanceToEdge=length(q)/13.-radius;
          float aa=clamp(fwidth(distanceToEdge),.015,.18);
          float emblem=1.-smoothstep(-aa,aa,distanceToEdge);
          vec3 facet=mix(vec3(.96,.36,.16),vec3(1.,.81,.45),smoothstep(-.07,.07,sin(5.*theta)));
          diffuseColor.rgb=mix(diffuseColor.rgb,facet,emblem);
          vec2 spark=q-vec2(15.,7.);
          float gleam=abs(spark.x)/3. + abs(spark.y)/6.;
          diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.95,.78,.48),1.-smoothstep(.8,1.2,gleam));
        } else {
          vec2 q=vPaper.xy;
          float edge=dot(q,q);
          float nail=(1.-smoothstep(.82,1.14,edge))*smoothstep(.22,.59,vPaper.z);
          vec3 enamel=mix(vec3(.74,.22,.15),vec3(1.,.62,.22),smoothstep(-.6,.72,q.y+.35*q.x));
          enamel+=vec3(.32,.31,.25)*(1.-smoothstep(.82,1.12,abs(q.x+.2)*4.+abs(q.y-.12)*2.8));
          diffuseColor.rgb=mix(diffuseColor.rgb,enamel,nail);
        }`)
      .replace('#include <opaque_fragment>', `
        float incidence=dot(normal,normalize(mat3(viewMatrix)*vec3(-.44,.82,.38)));
        float aa=clamp(fwidth(incidence),.012,.09);
        vec3 shade=mix(vec3(.57,.43,.51),vec3(.84,.75,.78),smoothstep(.12-aa,.12+aa,incidence));
        shade=mix(shade,vec3(1.,.99,.96),smoothstep(.64-aa,.64+aa,incidence));
        outgoingLight=diffuseColor.rgb*shade*.90 + .18*min(outgoingLight,vec3(2.8));
        #include <opaque_fragment>`);
  };
  return material;
}
