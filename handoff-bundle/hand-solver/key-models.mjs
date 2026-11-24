import * as THREE from 'three';
import { createWaterKeys } from './water-keys.mjs';
import { mergeGeometries } from '../character-viewer/vendor/utils/BufferGeometryUtils.js';

const clamp = THREE.MathUtils.clamp;

// All coordinates are in moving-key space. Read the original shoulder cuts so the
// tongues still fit between their own neighbouring sharps on every rig.
function footprint(key) {
  const [w,h,d] = key.geometry.sizeM;
  const points = (key.geometry.verticesLocalM || []).filter(v => v[1] > 0);
  const rear = points.filter(v => Math.abs(v[2] + d/2) < 1e-6);
  const xs = rear.map(v => v[0]);
  return {white:key.white, w,h,d, tone:key.white ? [0,2,4,5,7,9,11].indexOf(key.pitch%12) : -1,
    left:xs.length ? Math.min(...xs) : -w/2,
    right:xs.length ? Math.max(...xs) : w/2,
    shoulder:points.find(v => Math.abs(v[2]) < d/2-1e-6)?.[2] ?? d*.13};
}

// A separate upper crown and recessed lower shoe leave a real, open shadow gap.
// The curved nose projects forwards from the two corners, like a grand piano lip.
function slab(p, {width=1, frontInset=0, top, thickness, bevel, topColor, faceColor, metal, rough, light=0}) {
  const half = (p.white ? p.w/2 : Math.max(p.right,-p.left))*width - bevel;
  const left = p.white ? Math.max(-half,p.left*width+bevel) : -half;
  const right = p.white ? Math.min(half,p.right*width-bevel) : half;
  const back = -p.d/2 + bevel;
  const nose = p.d/2 + (p.white ? .0017 : 0) - frontInset - bevel;
  const round = Math.min(half*.47,p.white ? .0044 : .0028);
  const shoulder = p.shoulder + bevel;
  const s = new THREE.Shape();
  s.moveTo(left,-back); s.lineTo(right,-back);
  if (right < half-.00005) { s.lineTo(right,-shoulder); s.lineTo(half,-shoulder); }
  s.lineTo(half,-(nose-round));
  s.quadraticCurveTo(half,-(nose-.0008),half-round,-(nose-.00028));
  s.quadraticCurveTo(0,-(nose+.0003),-half+round,-(nose-.00028));
  s.quadraticCurveTo(-half,-(nose-.0008),-half,-(nose-round));
  if (left > -half+.00005) { s.lineTo(-half,-shoulder); s.lineTo(left,-shoulder); }
  s.closePath();
  const geo = new THREE.ExtrudeGeometry(s,{depth:thickness-2*bevel,bevelEnabled:true,
    bevelSegments:3,bevelSize:bevel,bevelThickness:bevel,curveSegments:7,steps:1});
  geo.rotateX(-Math.PI/2).translate(0,top-thickness+bevel,0);
  geo.deleteAttribute('uv'); geo.clearGroups();
  const pos = geo.attributes.position;
  const colors = [], surface = [], a = new THREE.Color(topColor), b = new THREE.Color(faceColor), color = new THREE.Color();
  for (let i=0; i<pos.count; i++) {
    const z=pos.getZ(i);
    const facing=clamp((geo.attributes.normal.getY(i)+.05)*1.02,0,1);
    color.copy(b).lerp(a,facing);
    color.multiplyScalar(.91+.09*clamp(z/p.d+.65,0,1));
    colors.push(color.r,color.g,color.b);
    surface.push(metal,rough,light,0);
  }
  geo.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  geo.setAttribute('surface',new THREE.Float32BufferAttribute(surface,4));
  return geo;
}

// A narrower filament follows the nose of an ebony sharp.
function ebonySeam(p) {
  const positions=[], colors=[], surface=[];
  const limit=p.right*.92, front=p.d/2-.0081, halfWidth=.00027;
  const color=new THREE.Color(0x807568);
  function point(t,side) {
    const y=p.h/2+.00010;
    positions.push(limit*t,y,front-.0024*t*t+side*halfWidth*(1-.81*Math.pow(t,4)));
    colors.push(color.r,color.g,color.b); surface.push(.38,.34,.92,0);
  }
  for (let i=0;i<20;i++) {
    const a=i/10-1,b=(i+1)/10-1;
    point(a,-1); point(a,1); point(b,1); point(a,-1); point(b,1); point(b,-1);
  }
  const g=new THREE.BufferGeometry();
  g.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  g.setAttribute('surface',new THREE.Float32BufferAttribute(surface,4));
  g.computeVertexNormals();
  return g;
}

// A tide of midnight enamel crosses the ivory noses once per octave. The little
// mother-of-pearl crescent marks C and is cut from geometry rather than a decal.
function midnightInlay(p) {
  const positions=[],colors=[],surface=[],up=p.h/2+.00015;
  const navy=new THREE.Color(0x19333e), opal=new THREE.Color(0x4a807d);
  const gold=new THREE.Color(0xcdbb94), pearl=new THREE.Color(0xf4e6c8), color=new THREE.Color();
  const xMax=p.w*.46;
  function edges(t) {
    const phase=(p.tone+.5+t*.5)*Math.PI*2/7;
    const front=p.d/2-.0013-.0026*Math.pow(t,4);
    return {front,back:front-.0045-.0025*Math.cos(phase),phase};
  }
  function vertex(t,v) {
    const {front,back,phase}=edges(t);
    const z=v<0 ? back-.00036 : back+(front-back)*v;
    positions.push(t*xMax,up,z);
    color.copy(navy).lerp(opal,.30+.22*Math.sin(phase)+.21*v);
    if(v<0) color.copy(gold);
    colors.push(color.r,color.g,color.b); surface.push(.31,.22,v<0 ? .80 : .35,0);
  }
  for(let i=0;i<24;i++) {
    const l=i/12-1,r=(i+1)/12-1;
    for(const [a,b] of [[-1,0],[0,1]]) {
      vertex(l,a); vertex(l,b); vertex(r,b); vertex(l,a); vertex(r,b); vertex(r,a);
    }
  }
  if (p.tone===0) {
    const {front,back}=edges(0),z=(front+back)*.5;
    const moon=new THREE.Shape();
    moon.moveTo(.64,.91);
    moon.bezierCurveTo(-.31,1.48,-1.16,.77,-1.11,-.08);
    moon.bezierCurveTo(-1.08,-1.04,-.11,-1.44,.70,-.91);
    moon.bezierCurveTo(-.43,-.97,-.65,.47,.64,.91);
    const points=moon.extractPoints(10).shape;
    for (const face of THREE.ShapeUtils.triangulateShape(points,[])) {
      for (const i of face) {
        const point=points[i];
        positions.push(point.x*.0022,up+.00009,z-point.y*.0022);
        colors.push(pearl.r,pearl.g,pearl.b); surface.push(.20,.28,.20,0);
      }
    }
  }
  const g=new THREE.BufferGeometry();
  g.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  g.setAttribute('surface',new THREE.Float32BufferAttribute(surface,4));
  g.computeVertexNormals();
  return g;
}

function leafSpring(p) {
  const length=p.white ? .027 : .018, z0=p.d/2-length-.002;
  const y0=p.h/2-(p.white ? .0119 : .0086);
  const rise=p.white ? .0059 : .0039;
  const positions=[], colors=[], surface=[], bronze=new THREE.Color(0xab8461);
  function vertex(t, side, wall) {
    const bow=4*t*(1-t);
    positions.push(side*p.w*(.18-.035*t), y0+rise*t+.0013*bow-wall*.0008,z0+length*t);
    colors.push(bronze.r,bronze.g,bronze.b);
    surface.push(.52,.33,.03,bow);
  }
  for(let i=0;i<8;i++) {
    const a=i/8,b=(i+1)/8;
    for(const wall of [0,1]) {
      const side=wall ? -1 : 1;
      vertex(a,-side,wall); vertex(b,-side,wall); vertex(b,side,wall);
      vertex(a,-side,wall); vertex(b,side,wall); vertex(a,side,wall);
    }
  }
  const geo=new THREE.BufferGeometry();
  geo.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));
  geo.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
  geo.setAttribute('surface',new THREE.Float32BufferAttribute(surface,4));
  geo.computeVertexNormals();
  return geo;
}

function sculptKey(p) {
  const top=p.h/2, crown=p.white ? .0057 : .0045;
  return mergeGeometries([
    slab(p,{top,thickness:crown,bevel:p.white ? .00112 : .00076,
      topColor:p.white ? 0xf5f2e9 : 0x20262d,faceColor:p.white ? 0xc8c5bc : 0x111922,metal:.07,rough:p.white ? .25 : .21,light:.07}),
    slab(p,{width:.985,frontInset:.00032,top:top-crown-.00012,thickness:.00118,bevel:.00023,
      topColor:0xdac5a0,faceColor:0xa79982,metal:.45,rough:.30,light:1}),
    slab(p,{width:p.white ? .89 : 1.24,frontInset:p.white ? .0037 : .0016,top:top-p.h*.72,
      thickness:p.h*.29,bevel:.00055,topColor:0x394750,faceColor:0x232e36,metal:.42,rough:.31,light:.06}),
    leafSpring(p),p.white ? midnightInlay(p) : ebonySeam(p),
  ]);
}

function modelMaterial(addKeySpill) {
  const material = new THREE.MeshPhysicalMaterial({vertexColors:true,roughness:1,metalness:1,
    clearcoat:.36,clearcoatRoughness:.24});
  addKeySpill?.(material);
  const before=material.onBeforeCompile;
  material.customProgramCacheKey=()=> 'keytyr-nocturne-'+Boolean(addKeySpill);
  material.onBeforeCompile=(shader,renderer)=>{
    before.call(material,shader,renderer);
    shader.vertexShader='attribute vec4 surface; attribute vec4 keyResponse; varying vec4 vSurface; varying vec4 vResponse;\n'+shader.vertexShader
      .replace('#include <begin_vertex>', '#include <begin_vertex>\n vSurface=surface; vResponse=keyResponse; transformed.y-=.002*surface.w*keyResponse.w;');
    shader.fragmentShader='varying vec4 vSurface; varying vec4 vResponse;\n'+shader.fragmentShader
      .replace('#include <roughnessmap_fragment>','#include <roughnessmap_fragment>\n roughnessFactor*=vSurface.y;')
      .replace('#include <metalnessmap_fragment>','#include <metalnessmap_fragment>\n metalnessFactor*=vSurface.x;')
      .replace('#include <emissivemap_fragment>','#include <emissivemap_fragment>\n totalEmissiveRadiance += vResponse.rgb * vSurface.z * 2.8;');
  };
  return material;
}

// Batch the seven notched ivory profiles and ebony sharps. The ordinary meshes keep
// the full-size hit targets and the solver continues to drive the same physical hinges.
export function createKeyModels(layout,parent,entries,addKeySpill) {
  const water=createWaterKeys(layout,entries,parent);
  const batches=[];
  const material=modelMaterial(addKeySpill);
  const matrix=new THREE.Matrix4();
  const local=new THREE.Matrix4();
  let active=false;
  function build() {
    const shapes=new Map();
    for (const key of layout.keys) {
      const profile=footprint(key);
      const signature=Object.values(profile).map(v=>typeof v==='number' ? v.toFixed(6) : v).join('/');
      if (!shapes.has(signature)) shapes.set(signature,{profile,keys:[]});
      shapes.get(signature).keys.push(key);
    }
    for (const {profile,keys} of shapes.values()) {
      const geometry=sculptKey(profile);
      const response=new THREE.InstancedBufferAttribute(new Float32Array(keys.length*4),4);
      geometry.setAttribute('keyResponse',response.setUsage(THREE.DynamicDrawUsage));
      const mesh=new THREE.InstancedMesh(geometry,material,keys.length);
      mesh.name=profile.white ? 'Nocturne ivory' : 'Nocturne ebony';
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      mesh.frustumCulled=false;
      mesh.castShadow=mesh.receiveShadow=true;
      parent.add(mesh);
      batches.push({mesh,response,keys,angles:new Float64Array(keys.length).fill(NaN)});
    }
  }
  function sample(time,motion) {
    water.sample(time,motion);
    if (!active) return;
    for(const {mesh,response,keys,angles} of batches) {
      let moved=false,relit=false;
      for(let i=0;i<keys.length;i++) {
        const key=keys[i],entry=entries[key.id],angle=entry.pivot.rotation.x;
        if(angles[i]!==angle) {
          entry.pivot.updateMatrix();
          const offset=entry.mesh.position;
          local.makeTranslation(offset.x,offset.y,offset.z);
          mesh.setMatrixAt(i,matrix.multiplyMatrices(entry.pivot.matrix,local));
          angles[i]=angle; moved=true;
        }
        const depth=clamp(angle/key.motion.maxAngleRad,0,1);
        const tint=entry.mesh.material!==entry.base ? entry.mesh.material.color : null;
        const r=(tint?.r || 0)*depth, g=(tint?.g || 0)*depth, b=(tint?.b || 0)*depth;
        if(Math.abs(response.getX(i)-r)+Math.abs(response.getY(i)-g)+Math.abs(response.getZ(i)-b)+Math.abs(response.getW(i)-depth)>.0001) {
          response.setXYZW(i,r,g,b,depth); relit=true;
        }
      }
      if (moved) mesh.instanceMatrix.needsUpdate=true;
      if (relit) response.needsUpdate=true;
    }
  }
  function set(id) {
    water.set(id==='water');
    for (const entry of Object.values(entries)) entry.mesh.visible=id!=='water' && id!=='nocturne';
    const next=id==='nocturne';
    if (next===active) return;
    active=next;
    if (active && !batches.length) build();
    for (const {mesh} of batches) mesh.visible=active;
    sample();
  }
  return {set,sample,strike:water.strike,dispose() {
    set(null);
    water.dispose();
    for (const {mesh} of batches) { parent.remove(mesh); mesh.geometry.dispose(); mesh.dispose(); }
    material.dispose(); batches.length=0;
  }};
}
