import { createPadContact } from './natural2-contact.mjs?v=n7lab';
import { pencilGeometry, pencilMaterial, pencilOutline, pencilPhase } from './pencil-hands.mjs';
import * as THREE from 'three';
import { mergeGeometries } from '../character-viewer/vendor/utils/BufferGeometryUtils.js';
import { animeGeometry, animeMaterial } from './anime-hand.mjs';
import { performanceGeometry, performanceMaterial, lastStrikeAge } from './performance-hands.mjs';

const v = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
export function naturalRigForStyle(style) {
  return ['natural2', 'natural3', 'natural4', 'natural5', 'natural6', 'natural7'].includes(style) ? style : 'v8';
}

const up = v(0, 1, 0);
const smooth = THREE.MathUtils.smoothstep;

// Work in the original mesh's bind space. The same vertices fit both rig revisions,
// including when the user first opens the picker halfway through a performance.
function bindFrames(skin) {
  const frames = new Map();
  const inverseBind = skin.bindMatrix.clone().invert();
  skin.skeleton.bones.forEach((bone, i) => {
    const frame = inverseBind.clone().multiply(skin.skeleton.boneInverses[i].clone().invert());
    frames.set(bone.name, { i, frame, origin: v().setFromMatrixPosition(frame) });
  });
  return frames;
}

function rigidPart(geometry, joint, colors) {
  const count = geometry.attributes.position.count;
  const indices = new Uint16Array(count * 4), weights = new Float32Array(count * 4);
  for (let i = 0; i < count; i++) { indices[4*i] = joint.i; weights[4*i] = 1; }
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setAttribute('skinIndex', new THREE.BufferAttribute(indices, 4));
  geometry.setAttribute('skinWeight', new THREE.BufferAttribute(weights, 4));
  return geometry;
}

function boneGeometry(hand, frames) {
  const pieces = [];
  const boneColor = new THREE.Color(0xddc6a1);
  const endColor = new THREE.Color(0xfff4df);
  function knuckle(joint, center, rx, ry, rz, basis) {
    const g = new THREE.SphereGeometry(1, 16, 12);
    g.scale(rx, ry, rz);
    if (basis) g.applyMatrix4(basis);
    g.translate(center.x, center.y, center.z);
    const colors = new Float32Array(g.attributes.position.count * 3);
    for (let i = 0; i < colors.length; i += 3) endColor.toArray(colors, i);
    pieces.push(rigidPart(g, joint, colors));
  }
  function shaft(joint, a, b, radius, width = 1, fingertip = false) {
    const direction = b.clone().sub(a);
    const length = direction.length();
    const contour = fingertip ? [[0, 0], [.06, .88], [.17, 1.02], [.37, .65], [.62, .49],
      [.78, .64], [.86, .71], [.94, .52], [.985, .24], [1, 0]] : [[0, 0], [.045, .83], [.14, 1.05], [.27, .79], [.52, .61],
      [.75, .74], [.87, 1.04], [.94, 1.10], [1, .48], [1, 0]];
    const geometry = new THREE.LatheGeometry(contour.map(([t, r]) => new THREE.Vector2(r * radius, t * length)), 12);
    const positions = geometry.attributes.position;
    const colors = [];
    for (let i = 0; i < positions.count; i++) {
      const t = positions.getY(i) / length;
      const x = positions.getX(i);
      // Paired condyles and a narrow shaft give the knuckle a different silhouette from a bead.
      positions.setX(i, x * width * (1 + .18 * smooth(t, .68, .92)));
      if (!fingertip) positions.setY(i, positions.getY(i) - .09 * radius * smooth(t, .8, 1) * Math.cos(Math.PI * x / radius));
      colors.push(...(t < .16 || t > .78 ? endColor : boneColor).toArray());
    }
    geometry.computeVertexNormals();
    geometry.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(up, direction.normalize()));
    geometry.translate(a.x, a.y, a.z);
    pieces.push(rigidPart(geometry, joint, colors));
  }
  const wrist = frames.get(hand.wrist), arm = frames.get(hand.forearm);
  const base = Object.values(hand.fingers).map(f => frames.get(f.jointNames[0]).origin);
  const across = base[4].clone().sub(base[1]).normalize();
  const normal = across.clone().cross(base[2].clone().sub(wrist.origin)).normalize();
  const forward = normal.clone().cross(across);
  const basis = new THREE.Matrix4().makeBasis(across, forward, normal);
  // Both forearm ends and both rows of carpals overlap this shared articulation as the wrist turns.
  knuckle(wrist, wrist.origin, .017, .013, .011, basis);
  for (const sign of [-1, 1]) {
    const a = arm.origin.clone().lerp(wrist.origin, .26).addScaledVector(across, sign * .012);
    const b = wrist.origin.clone().addScaledVector(across, sign * .010);
    shaft(arm, a, b, sign < 0 ? .010 : .008);
  }
  Object.values(hand.fingers).forEach((finger, index) => {
    const joints = finger.jointNames.map(name => frames.get(name));
    const baseJoint = joints[0].origin;
    const carpal = wrist.origin.clone().addScaledVector(across, (index - 2) * .0048);
    const palmStart = carpal.clone().lerp(baseJoint, .29);
    shaft(wrist, carpal, palmStart, .0075, 1.12);
    knuckle(wrist, palmStart, .0073, .006, .0055, basis);
    shaft(wrist, palmStart, baseJoint, index === 0 ? .0065 : .0058);
    const tip = v(...finger.padOffsetDistalLocal).applyMatrix4(joints[2].frame);
    joints.forEach((joint, i) => {
      const r = finger.collisionRadiiM[i] * .76;
      knuckle(joint, joint.origin, r, r, r);
      shaft(joint, joint.origin, joints[i + 1]?.origin || tip, finger.collisionRadiiM[i] * .75, 1, i === 2);
    });
  });
  const geometry = mergeGeometries(pieces);
  pieces.forEach(piece => piece.dispose());
  return geometry;
}

function marionetteGeometry(hand, frames, side) {
  const parts = [], wrist = frames.get(hand.wrist), arm = frames.get(hand.forearm);
  const fingers = Object.values(hand.fingers);
  const bases = fingers.map(f => frames.get(f.jointNames[0]).origin);
  const across = bases[4].clone().sub(bases[1]).normalize();
  const maple = new THREE.Color(side === 'L' ? 0xd0a573 : 0xe9c692);
  const walnut = new THREE.Color(0x68422c), brass = new THREE.Color(0xcb9c59);
  function mount(g, joint, color, kind, transform) {
    const pos = g.attributes.position, chart = new Float32Array(pos.count * 4);
    const colors = new Float32Array(pos.count * 3);
    for (let i = 0; i < pos.count; i++) {
      chart.set([pos.getX(i)*1000, pos.getY(i)*1000, pos.getZ(i)*1000, kind], i*4);
      color.toArray(colors, i*3);
    }
    g.setAttribute('carving', new THREE.BufferAttribute(chart,4));
    g.applyMatrix4(transform);
    parts.push(rigidPart(g, joint, colors));
  }
  function turned(joint, a, b, rx, rz, contour, color, kind = 1, rake = 0) {
    const axis = b.clone().sub(a), length = axis.length();
    axis.normalize();
    const x = across.clone().addScaledVector(axis, -across.dot(axis)).normalize();
    const basis = new THREE.Matrix4().makeBasis(x, axis, x.clone().cross(axis)).setPosition(a);
    const g = new THREE.LatheGeometry(contour.map(([t,r]) => new THREE.Vector2(rx*r, t*length)), 28);
    g.scale(1, 1, rz / rx);
    if (rake) {
      const pos = g.attributes.position;
      for (let i=0; i<pos.count; i++) {
        const y = pos.getY(i);
        pos.setY(i, y + rake * pos.getX(i) * smooth(y/length,.2,.9));
      }
      g.computeVertexNormals();
    }
    mount(g, joint, color, kind, basis);
  }
  function ball(joint, radius) {
    const g = new THREE.SphereGeometry(radius,20,14);
    mount(g,joint,walnut,1,new THREE.Matrix4().setPosition(joint.origin));
    const pinAxis = v(1,0,0).transformDirection(joint.frame);
    const rotation = new THREE.Quaternion().setFromUnitVectors(up,pinAxis);
    const pin = new THREE.CylinderGeometry(radius*.38,radius*.38,radius*1.98,16);
    mount(pin,joint,brass,0,new THREE.Matrix4().compose(joint.origin,rotation,v(1,1,1)));
  }
  const handle = [[0,0],[0,.74],[.04,.99],[.10,1],[.5,.83],[.78,.64],[.86,.66],[.90,.77],[.96,.76],[1,.54],[1,0]];
  turned(arm,arm.origin.clone().lerp(wrist.origin,.23),wrist.origin,.032,.027,handle,maple,3);
  ball(wrist,.018);
  const end = bases[1].clone().lerp(bases[4],.50);
  const palmAxis = end.clone().sub(wrist.origin).normalize();
  const slant = across.dot(palmAxis);
  const rake = slant / Math.max(.001, Math.sqrt(1 - slant*slant));
  const palm = [[0,0],[.02,.46],[.12,.66],[.38,.84],[.72,1],[.88,1],[.97,.94],[1,.84],[1,0]];
  turned(wrist,wrist.origin,end,bases[1].distanceTo(bases[4])*.60,.017,palm,maple,2,rake);
  const link = [[0,0],[.04,.49],[.18,.78],[.30,1],[.64,.98],[.81,.87],[.94,.60],[1,.48],[1,0]];
  const pad = [[0,0],[.03,.55],[.18,.91],[.37,1],[.67,.90],[.85,.70],[.96,.38],[1,0]];
  for (const finger of fingers) {
    const joints = finger.jointNames.map(name => frames.get(name));
    const tip = v(...finger.padOffsetDistalLocal).applyMatrix4(joints[2].frame);
    joints.forEach((joint, i) => {
      const r = finger.collisionRadiiM[i];
      ball(joint, r*.85);
      turned(joint,joint.origin,joints[i+1]?.origin || tip,r*1.02,r*.94,i===2 ? pad : link,maple);
    });
  }
  const geometry = mergeGeometries(parts);
  parts.forEach(g => g.dispose());
  return geometry;
}

function marionetteMaterial() {
  const material = new THREE.MeshStandardMaterial({vertexColors:true, roughness:.45});
  material.customProgramCacheKey = () => 'keytyr-maple';
  material.onBeforeCompile = shader => {
    shader.vertexShader = 'attribute vec4 carving; varying vec4 vCarving;\n' + shader.vertexShader
      .replace('#include <begin_vertex>', '#include <begin_vertex>\n vCarving = carving;');
    shader.fragmentShader = 'varying vec4 vCarving;\n' + shader.fragmentShader
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec3 p = vCarving.xyz;
        float grain = length(vec2(p.x + 22. + 2.*sin(.042*p.y), p.z*.85 + 13.)) +
                      .85*sin(.065*p.y+.09*p.x) + .32*sin(.11*p.y-.27*p.z);
        float rings = .5+.5*sin(1.9*grain+.65*sin(.6*grain));
        if (vCarving.w > .5) diffuseColor.rgb *= 1.01-.21*pow(rings,4.)-.06*cos(.56*grain);
        if (vCarving.w > 1.5 && vCarving.w < 2.5) {
          float band = abs(p.x+.065*p.y-2.);
          float stripe = (1.-smoothstep(1.1,1.7,band)) + .75*(1.-smoothstep(.18,.55,abs(band-3.)));
          diffuseColor.rgb *= mix(vec3(1.),vec3(.41,.25,.17),stripe);
        } else if (vCarving.w > 2.5) {
          float collar = min(abs(p.y-131.),abs(p.y-135.));
          diffuseColor.rgb *= 1.-.58*(1.-smoothstep(.50,1.1,collar));
        }`);
  };
  return material;
}

export function createHandAppearance(model, rig, lightMaterial) {
  const skins = Object.entries(rig.surfaceCorrectives.hands).map(([side, spec]) => ({
    side, skin: model.getObjectByName(spec.meshName), hand: rig.hands[side],
  }));
  const samplePadContact = createPadContact(skins);
  const cache = new Map();
  let current = 'natural';
  const timing = { value: new THREE.Vector3(2, 2, 0) };
  const strikeIndex = new WeakMap();
  return {
    set(style) {
      if (current === style) return;
      const reactive = style === 'orrery' || style === 'tide';
      if (!reactive && !['bones','anime','marionette','pencil'].includes(style)) style = 'natural';
      if (current === style) return;
      if (style !== 'natural' && !cache.has(style)) {
        const material = style === 'pencil' ? pencilMaterial() : reactive ? performanceMaterial(style, timing) : style === 'marionette' ? marionetteMaterial() : style === 'anime' ? animeMaterial() :
          new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .62 });
        if (style !== 'pencil') lightMaterial?.(material);
        const outline = style === 'pencil' ? pencilOutline(material.userData.phase) : null;
        const meshes = skins.map(({ skin, hand, side }) => {
          const frames = bindFrames(skin);
          const geometry = style === 'pencil' ? pencilGeometry(skin, hand, frames, rig.nails.hands[side], material, side) : reactive ? performanceGeometry(style, skin, hand, frames, side) :
            style === 'marionette' ? marionetteGeometry(hand, frames, side) :
            style === 'anime' ? animeGeometry(skin, hand, frames, rig.nails.hands[side], side) :
            boneGeometry(hand, frames);
          const mesh = new THREE.SkinnedMesh(geometry, material);
          mesh.name = `KEYTYR-${style}-${side}`;
          mesh.position.copy(skin.position); mesh.quaternion.copy(skin.quaternion); mesh.scale.copy(skin.scale);
          mesh.bind(skin.skeleton, skin.bindMatrix);
          mesh.castShadow = mesh.receiveShadow = true;
          mesh.frustumCulled = false;
          if (outline) {
            mesh.morphTargetInfluences = skin.morphTargetInfluences;
            const line = new THREE.SkinnedMesh(geometry, outline);
            line.bind(skin.skeleton, skin.bindMatrix);
            line.morphTargetInfluences = skin.morphTargetInfluences;
            line.frustumCulled = false;
            mesh.add(line);
          }
          skin.parent.add(mesh);
          return mesh;
        });
        cache.set(style, { meshes, material, outline });
      }
      for (const { skin } of skins) skin.visible = style === 'natural';
      for (const [id, { meshes }] of cache) for (const mesh of meshes) mesh.visible = id === style;
      current = style;
    },
    sample(motion, time) {
      if (samplePadContact) samplePadContact(motion,time);
      if (current === 'pencil') {
        cache.get(current).material.userData.phase.value = pencilPhase(time);
        return;
      }
      if (current !== 'orrery' && current !== 'tide') return;
      let strikes = strikeIndex.get(motion);
      if (!strikes) {
        strikes = {L:[], R:[]};
        for (const c of motion.contacts || []) {
          const start = c.phases?.press?.[0];
          if (strikes[c.hand] && Number.isFinite(start)) strikes[c.hand].push(start);
        }
        for (const times of Object.values(strikes)) times.sort((a,b) => a-b);
        strikeIndex.set(motion, strikes);
      }
      timing.value.set(lastStrikeAge(strikes.L,time), lastStrikeAge(strikes.R,time), time);
    },
    dispose() {
      for (const { meshes, material, outline } of cache.values()) {
        for (const mesh of meshes) {
          mesh.removeFromParent();
          mesh.geometry.dispose();
        }
        material.dispose();
        outline?.dispose();
      }
      cache.clear();
    },
  };
}

