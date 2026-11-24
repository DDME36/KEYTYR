import * as THREE from 'three';
import { GLTFLoader } from '../character-viewer/vendor/loaders/GLTFLoader.js';
import { createHandAppearance } from './hand-appearance.mjs';
import { lastStrikeAge } from './performance-hands.mjs';

// From inside an articulation, rays along either side of the hinge must meet its shell.
function enclosesJoint(mesh, joint, radius) {
  const {position, skinIndex} = mesh.geometry.attributes, indices = mesh.geometry.index.array;
  const id = mesh.skeleton.bones.indexOf(joint), vertices = [];
  for (let i = 0; i < position.count; i++) {
    if (skinIndex.getX(i) === id) vertices[i] = mesh.localToWorld(mesh.getVertexPosition(i, new THREE.Vector3()));
  }
  const pivot = joint.getWorldPosition(new THREE.Vector3());
  return [-1,1].every(sign => {
    const direction = new THREE.Vector3(0,sign,0).transformDirection(joint.matrixWorld);
    const start = pivot.clone().addScaledVector(direction, radius);
    const ray = new THREE.Ray(start, direction), hit = new THREE.Vector3();
    for (let i = 0; i < indices.length; i += 3) {
      const a = vertices[indices[i]], b = vertices[indices[i+1]], c = vertices[indices[i+2]];
      if (a && b && c && ray.intersectTriangle(c,b,a,true,hit) && hit.distanceTo(pivot) < .022) return true;
    }
    return false;
  });
}

// A style first selected mid-song must still meet the moving fingertip on both rig revisions.
export async function checkHandAppearances() {
  const times = [.3,.55,.55,1.2];
  if (lastStrikeAge(times,.55) !== 0 || lastStrikeAge(times,.1) !== 2 ||
      Math.abs(lastStrikeAge(times,.4)-.1) > 1e-8) throw Error('Strike timing must survive chords and backwards seeks');
  for (const version of ['v8']) {
    const asset = new URL(`../hand-workshop/blender-${version}/hands-${version}`, import.meta.url);
    const [{ scene }, rig] = await Promise.all([
      new GLTFLoader().loadAsync(asset + '.glb'), fetch(asset + '.rig.json').then(r => r.json()),
    ]);
    const appearance = createHandAppearance(scene, rig);
    const check = (ok, what) => { if (!ok) throw Error(`${version}: ${what}`); };
    scene.position.set(.08, .05, -.11);
    for (const hand of Object.values(rig.hands)) {
      scene.getObjectByName(hand.wrist).rotateX(.56);
      for (const finger of Object.values(hand.fingers)) scene.getObjectByName(finger.jointNames[1]).rotateX(-.83);
    }
    for (const style of ['bones', 'anime', 'orrery', 'tide', 'marionette', 'natural', 'bones']) {
      appearance.set(style);
      scene.updateMatrixWorld(true);
      for (const [side, hand] of Object.entries(rig.hands)) {
        const skin = scene.getObjectByName(rig.surfaceCorrectives.hands[side].meshName);
        check(skin.visible === (style === 'natural'), 'original skin visibility');
        const meshes = skin.parent.children.filter(m => m.isSkinnedMesh && m.visible && m.skeleton === skin.skeleton);
        check(meshes.length === 1, 'one visible mesh per hand');
        if (style === 'orrery' || style === 'tide') {
          const chart = meshes[0].geometry.attributes.handChart;
          check(chart.array.every(Number.isFinite) && chart.getW(0) === (side === 'L' ? 0 : 1), 'paint must follow the correct hand');
          const motion = {contacts: [{hand:'R',phases:{press:[1]}}, {hand:'L',phases:{press:[.25]}}]};
          const shader = {uniforms:{},vertexShader:'',fragmentShader:''};
          meshes[0].material.onBeforeCompile(shader);
          const clock = shader.uniforms.strikeTime.value;
          appearance.sample(motion,1.125);
          check(clock.x === .875 && clock.y === .125, 'chords must light the hand that played them');
          appearance.sample(motion,.375);
          check(clock.x === .125 && clock.y === 2, 'a backwards seek must clear future strikes');
        }
        if (style === 'anime') {
          const body = meshes[0], chart = body.geometry.attributes.paperChart;
          check(chart.count === body.geometry.attributes.position.count && chart.array.every(Number.isFinite), 'folds and nails must have valid coordinates');
          check(chart.getW(0) === 0 && chart.getW(chart.count-1) === 1, 'skin and folded sleeve must both be present');
        }
        if (style !== 'bones' && style !== 'marionette') continue;
        if (style === 'marionette') {
          const carving = meshes[0].geometry.attributes.carving;
          check(carving.array.every(Number.isFinite) && carving.count === meshes[0].geometry.attributes.position.count, 'wood grain covers every carved part');
        }
        const mesh = meshes[0], pos = mesh.geometry.attributes.position, index = mesh.geometry.attributes.skinIndex;
        check(enclosesJoint(mesh, scene.getObjectByName(hand.wrist), .010), 'wrist bridge must span the forearm ends');
        for (const finger of Object.values(hand.fingers)) {
          for (const name of finger.jointNames) check(enclosesJoint(mesh, scene.getObjectByName(name), .002), name + ' has an open hinge');
          const bone = scene.getObjectByName(finger.jointNames.at(-1)), id = skin.skeleton.bones.indexOf(bone);
          const tip = bone.localToWorld(new THREE.Vector3(...finger.padOffsetDistalLocal));
          const point = new THREE.Vector3();
          let nearest = Infinity;
          for (let i = 0; i < pos.count; i++) {
            if (index.getX(i) !== id) continue;
            mesh.localToWorld(mesh.getVertexPosition(i, point));
            nearest = Math.min(nearest, point.distanceTo(tip));
          }
          check(nearest < .0001, `${bone.name} misses its calibrated tip`);
        }
      }
    }
    appearance.set('natural');
    appearance.dispose();
  }
  return 'v7/v8 · 20 calibrated fingertips';
}
