// Run in a page with the studio import map. Pass {name: motion} to include real takes.
// Without arguments the test uses the shipped chord study.
import * as THREE from 'three';
import { GLTFLoader } from '../character-viewer/vendor/loaders/GLTFLoader.js';
import { setupCorrectives } from '../hand-workshop/correctives.mjs';
import { createPadContact } from './natural2-contact.mjs';
import { sampleMotion } from './motion-player.mjs';

function check(value, message) {
  if (!value) throw Error('Natural hand: ' + message);
}

async function load(version) {
  const url = new URL('../hand-workshop/blender-v8/hands-natural' + version, import.meta.url);
  const [{scene}, rig] = await Promise.all([
    new GLTFLoader().loadAsync(url + '.glb'), fetch(url + '.rig.json').then(r=>r.json()),
  ]);
  const bones = {}, rest = {};
  scene.traverse(o=>{
    if (o.isBone) { bones[o.name] = o; rest[o.name] = o.quaternion.clone(); }
  });
  const flex = await setupCorrectives(THREE, scene, rig, bones, rest, url);
  const skins = ['L','R'].map(side=>({
    side, skin: scene.getObjectByName(rig.surfaceCorrectives.hands[side].meshName),
  }));
  const contact = createPadContact(skins);
  const tips = skins.flatMap(({side,skin})=>Object.values(rig.hands[side].fingers).map(f=>{
    const bone = bones[f.jointNames.at(-1)];
    const offset = new THREE.Vector3(...f.padOffsetDistalLocal);
    const inverse = skin.skeleton.boneInverses[skin.skeleton.bones.indexOf(bone)];
    return {side, bone, offset, bind:offset.clone().applyMatrix4(inverse.clone().invert())};
  }));
  function sample(m, time, pose) {
    scene.position.fromArray(m.rootTranslationM);
    for (const s of ['L','R']) {
      const names = m.hands[s].bones;
      bones[names[0]].position.fromArray(pose[s].t);
      names.forEach((name, i)=>bones[name].quaternion.fromArray(pose[s].q, i*4));
    }
    flex();
    contact(m,time);
    scene.updateMatrixWorld(true);
    return tips.map(({bone,offset})=>offset.clone().applyMatrix4(bone.matrixWorld));
  }
  return {skins, tips, sample};
}

export const checkNatural5 = takes => checkVersion(5,takes);
export const checkNatural6 = takes => checkVersion(6,takes);

async function checkVersion(version,takes) {
  takes ??= {chords:await fetch(new URL('out/chord-shapes.motion.json',import.meta.url)).then(r=>r.json())};
  const [base, next] = await Promise.all([load(version-1),load(version)]);
  const refined = version === 6;
  const report = {protectedVertices:0, takes:{}};
  const pt = new THREE.Vector3();
  for (const [i,{side,skin}] of next.skins.entries()) {
    const a = base.skins[i].skin.geometry, b = skin.geometry;
    const tips = base.tips.filter(t=>t.side===side);
    if (refined) {
      check(b.attributes.position.count>a.attributes.position.count && b.index.count>a.index.count,'refinement');
      check(b.index.array.every(j=>j<b.attributes.position.count),'triangle range');
      for (let j=a.attributes.position.count;j<b.attributes.position.count;++j) {
        const w = b.attributes.skinWeight;
        check(Math.abs(w.getX(j)+w.getY(j)+w.getZ(j)+w.getW(j)-1)<1e-5,'new vertex weights');
      }
      for (const name of ['PalmFan','ThumbFan']) check(name in skin.morphTargetDictionary,name);
    } else check(a.attributes.position.count===b.attributes.position.count,'topology');
    for (const key of ['skinWeight','skinIndex','uv']) {
      check(a.attributes[key].array.every((v,j)=>v===b.attributes[key].array[j]), key);
    }
    check(b.attributes._tissue && b.attributes._plate, 'skin masks');
    for (const mask of ['_tissue','_plate','_crease']) {
      check(b.attributes[mask].count===b.attributes.position.count, mask);
    }
    const indices = b.attributes._tissue.array;
    check(indices.every((v,j)=>j%2===0||v<skin.morphTargetInfluences.length), 'morph lookup');
    const src = [a.attributes.position,...a.morphAttributes.position];
    const dst = [b.attributes.position,...b.morphAttributes.position];
    check(dst.length===src.length+(refined?2:0), 'morph count');
    for(let j=0;j<src[0].count;j++) {
      pt.fromBufferAttribute(src[0], j);
      if (!tips.some(t=>t.bind.distanceTo(pt)<=.012)) continue;
      report.protectedVertices++;
      for (let k=src.length;k<dst.length;k++) {
        check(pt.fromBufferAttribute(dst[k],j).lengthSq()===0,side+' palm shape touched pad');
      }
      for(let k=0;k<src.length;k++) {
        pt.fromBufferAttribute(src[k],j);
        check(pt.x===dst[k].getX(j)&&pt.y===dst[k].getY(j)&&pt.z===dst[k].getZ(j),
              side+' changed contact vertex '+j+' in shape '+k);
      }
    }
  }
  check(report.protectedVertices>5000, 'contact coverage');
  for (const [name,m] of Object.entries(takes)) {
    let maxMm = 0;
    const ranges = {};
    for (let frame=0;frame<m.frameCount;frame++) {
      const t = m.t0+frame*m.step, pose = sampleMotion(m,t);
      const a = base.sample(m,t,pose), b = next.sample(m,t,pose);
      for (let j=0;j<a.length;j++) maxMm = Math.max(maxMm,1000*a[j].distanceTo(b[j]));
      for (const [i,{skin}] of next.skins.entries()) {
        check(base.skins[i].skin.morphTargetInfluences.every((v,j)=>v===skin.morphTargetInfluences[j]),
              name+' changed joint or pressure response at '+frame);
        if (refined) for (const key of ['PalmFan','ThumbFan']) {
          const w = skin.morphTargetInfluences[skin.morphTargetDictionary[key]];
          check(w>=0 && w<=1,key+' weight');
          const range = ranges[next.skins[i].side+key] ??= [1,0];
          range[0] = Math.min(range[0],w); range[1] = Math.max(range[1],w);
        }
      }
    }
    check(maxMm===0, name+' pad drift '+maxMm+' mm');
    report.takes[name]={frames:m.frameCount, samples:m.frameCount*10, maxMm};
    if (refined) report.takes[name].ranges = ranges;
  }
  return report;
}
