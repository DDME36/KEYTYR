import * as THREE from 'three';

const count = 88, step = 1.116/87;
const clamp = THREE.MathUtils.clamp, ease = THREE.MathUtils.smoothstep;
const indexAt = x => clamp(Math.round((x+.558)/step),0,87);

// Cache pitch ownership in the Blender rest pose. Only vertices in moving courses change.
// The bridge fixes the last 9 mm. The front bearing fixes the pin side.
function courses(group, strings) {
  const meshes = [];
  group.traverse(o => {
    if (!o.isMesh) return;
    const pos = o.geometry.attributes.position;
    pos.setUsage(THREE.DynamicDrawUsage);
    const rest = pos.array.slice(), slots = Array.from({length:count},()=>[]);
    const {_course,_gain}=o.geometry.attributes;
    if(strings && (!_course||!_gain)) throw Error('Grand V2 string metadata missing');
    const weights = strings?_gain.array:new Float32Array(pos.count).fill(1);
    for(let v=0;v<pos.count;v++) slots[strings?_course.getX(v):indexAt(pos.getX(v))].push(v);
    meshes.push({pos,rest,slots,weights});
  });
  const last = new Float32Array(count);
  return values=>{
    for(const {pos,rest,slots,weights} of meshes){
      let dirty=false;
      for(let i=0;i<count;i++){
        if(!slots[i].length || values[i]===last[i]) continue;
        dirty=true;
        for(const v of slots[i]){
          const offset=values[i]*weights[v];
          const axis=3*v+(strings?0:1);
          pos.array[axis]=rest[axis]+offset;
        }
      }
      if(dirty) pos.needsUpdate=true;
    }
    last.set(values);
  };
}
function firstAfter(list,t){
  let lo=0,hi=list.length;
  while(lo<hi){const m=(lo+hi)>>1;if(list[m].on<=t)lo=m+1;else hi=m;}
  return lo;
}

// Object-space grain follows the mesh, including instanced hammer heads.
function finishConcertMaterials(model){
  const seen=new Set();
  model.traverse(o=>{
    const mat=o.material;
    if(!mat||seen.has(mat)) return;
    seen.add(mat);
    const wood=['Spruce','Maple','Bridge'].includes(mat.name);
    const cloth=['Wool','Damper felt'].includes(mat.name);
    if(!wood&&!cloth&&mat.name!=='Cast bronze') return;
    const finish=wood?'grain':cloth?'nap':'casting';
    mat.customProgramCacheKey=()=> 'grand-v2-'+finish;
    mat.onBeforeCompile=shader=>{
      shader.vertexShader='varying vec3 vTimber;\n'+shader.vertexShader.replace('#include <begin_vertex>',
        '#include <begin_vertex>\n vTimber=position;');
      const grain=`
        float u=vTimber.x*900.0+sin(vTimber.z*9.0+vTimber.x*30.0)*1.7;
        float band=1.0-smoothstep(.55,2.8,fwidth(u));
        float ring=sin(u+sin(.29*u)*2.1)*band;
        diffuseColor.rgb*=.94+.044*ring+.04*sin(u*.09)+.018*sin(u*.037);
      `;
      shader.fragmentShader='varying vec3 vTimber;\n'+shader.fragmentShader.replace('#include <roughnessmap_fragment>',`
        #include <roughnessmap_fragment>
        vec3 q=vTimber*4200.;
        float detail=1.-smoothstep(1.,6.,length(fwidth(q)));
        vec3 seed=fract(floor(q)*vec3(.1031,.1030,.0973));
        seed+=dot(seed,seed.yzx+33.33);
        float speck=(fract((seed.x+seed.y)*seed.z)-.5)*detail;
        diffuseColor.rgb*=1.+speck*${cloth?'.25':'.085'};
        roughnessFactor=clamp(roughnessFactor+speck*.11,.08,1.);
        ${wood?grain:''}
      `);
    };
  });
}

export function createGrandAction(parts,keys) {
  const moveWires=courses(parts.Strings,true), movePads=courses(parts.Dampers,false);
  const wires=new Float32Array(count), pads=new Float32Array(count);
  const transform=new THREE.Object3D();
  // Use the same wood, felt and lever profiles as the editable Blender assembly.
  const template=parts.Grand.parent.getObjectByName('Mechanism');
  finishConcertMaterials(parts.Grand.parent);
  template.visible=false;
  const banks=template.children.map(source=>{
    const mesh=new THREE.InstancedMesh(source.geometry,source.material,count);
    mesh.name='Action '+source.material.name;
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled=false;
    mesh.receiveShadow=true;
    parts.Grand.add(mesh);
    return mesh;
  });
  const crown=banks.find(m=>m.name==='Action Wool').geometry.attributes.position;
  function contact(height){
    let lo=0,hi=.95;
    for(let k=0;k<24;k++){
      const a=(lo+hi)/2;
      let peak=0;
      for(let v=0;v<crown.count;v++)
        peak=Math.max(peak,.004+crown.getY(v)*Math.cos(a)+crown.getZ(v)*Math.sin(a));
      if(peak>height) hi=a; else lo=a;
    }
    return lo;
  }
  const bassAngle=contact(.083),plainAngle=contact(.069);
  const lever=new THREE.Object3D();
  const pivot=new THREE.Vector3(0,-.012,.013);
  function stroke(note,now){
    if(!note) return 0;
    const age=now-note.on, velocity=clamp(note.velocity??.68,0,1);
    return ease(age,-.052+.024*velocity,0)*(1-ease(age,.002,.054));
  }
  const rows=Array.from({length:count},()=>[]);
  let loaded;
  function sample(motion,t,live,clock,damper){
    if(loaded!==motion){
      loaded=motion;
      for(const row of rows) row.length=0;
      for(const note of motion?.notes||[]) rows[note.pitch-21]?.push(note);
      for(const row of rows) row.sort((a,b)=>a.on-b.on);
    }
    parts.Pedal.rotation.x=damper*.077;
    parts.Pedal.position.set(0,-.608,-.16).sub(transform.position.set(0,-.608,-.16).applyQuaternion(parts.Pedal.quaternion));
    for(let i=0;i<count;i++){
      const key=keys.get(i+21);
      const depth=key?clamp(key.pivot.rotation.x/key.maxAngle,0,1):0;
      const strike=live.get(i+21);
      const row=rows[i], cursor=firstAfter(row,t);
      const prev=row[cursor-1], next=row[cursor];
      // Keep the previous rebound when a fast repeat enters the preparation window.
      const lift=Math.max(.27*depth,stroke(prev,t),stroke(next,t),stroke(strike,clock));
      const x=-.558+step*i+(i<24?-.004:.0025*Math.min(1,(87-i)/45));
      transform.position.set(x,.004,-.445);
      transform.rotation.x=-(i<24?bassAngle:plainAngle)*lift;
      transform.updateMatrix();
      lever.rotation.x=-.14*Math.max(depth,lift);
      lever.position.copy(pivot).applyQuaternion(lever.quaternion).negate().add(pivot).add(transform.position);
      lever.updateMatrix();
      for(const bank of banks) bank.setMatrixAt(i,bank.name==='Action Ivory'?lever.matrix:transform.matrix);
      const free=i>=68?1:Math.max(ease(damper,.025,.99),ease(depth,.18,.88));
      pads[i]=i<68?.007*free:0;
      const liveAge=strike?clock-strike.on:Infinity, songAge=prev?t-prev.on:Infinity;
      const dt=Math.min(liveAge,songAge);
      // Slow visual envelope instead of sampling audio frequencies at display frame rates.
      const vel=liveAge<songAge?strike.velocity:prev?.velocity;
      wires[i]=dt>=0 && dt<2 ? .00032*free*clamp(vel??.68,0,1)*Math.exp(-dt*3.8)*Math.sin(dt*(52+i*.45)) : 0;
    }
    for(const bank of banks) bank.instanceMatrix.needsUpdate=true;
    moveWires(wires);
    movePads(pads);
  }
  return {sample};
}
