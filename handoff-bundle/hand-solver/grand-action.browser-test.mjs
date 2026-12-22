import { GLTFLoader } from '../character-viewer/vendor/loaders/GLTFLoader.js';
import { createGrandAction } from './grand-action.mjs?v=grand2';

export async function checkGrandAction() {
  const {scene}=await new GLTFLoader().loadAsync(new URL('./concert-action.glb?v=grand2',import.meta.url).href);
  const parts=Object.fromEntries(['Grand','Strings','Dampers','Pedal'].map(n=>[n,scene.getObjectByName(n)]));
  const keys=new Map([[60,{pivot:{rotation:{x:0}},maxAngle:.06}]]);
  const action=createGrandAction(parts,keys);
  const song={notes:[{pitch:60,on:1,velocity:.9}]};
  const live=new Map();
  const sample=(t,p=0)=>action.sample(song,t,live,t,p);
  const assert=(x,msg)=>{if(!x) throw Error(msg);};
  const hammer=parts.Grand.children.filter(c=>c.isInstancedMesh)[0];
  const pad=parts.Dampers.children[0].geometry.attributes.position;
  const wire=parts.Strings.children.find(c=>c.material.name==='Steel').geometry.attributes.position;
  const zero=pad.array.slice(), rest=wire.array.slice();
  const changed=(attr,base)=>attr.array.some((v,i)=>v!==base[i]);
  const angle=()=>hammer.instanceMatrix.array[39*16+6];
  sample(.8);
  const start=angle();
  sample(1);
  assert(Math.abs(angle()-start)>.3,'hammer did not reach strike');
  keys.get(60).pivot.rotation.x=.06;
  sample(1.07);
  assert(Math.abs(angle()-start)<.2,'hammer failed to rebound');
  assert(changed(wire,rest)&&changed(pad,zero),'missing string or damper motion');
  for(let v=0;v<pad.count;v++) if(pad.getY(v)!==zero[v*3+1])
    assert(Math.round((pad.getX(v)+.558)*87/1.116)===39,'wrong pitch moved');
  keys.get(60).pivot.rotation.x=0;
  sample(1.12,1);
  assert(parts.Pedal.rotation.x>.07,'pedal stationary');
  for(let v=0;v<pad.count;v++) assert(pad.getY(v)-zero[v*3+1]>.0069,'pedal left a damper down');
  sample(.8);
  assert(angle()===start&&!changed(wire,rest)&&!changed(pad,zero),'seek mismatch');
  live.set(60,{on:9,velocity:1});
  sample(9);
  assert(Math.abs(angle()-start)>.3,'missing live hammer');
  const heads=parts.Grand.getObjectByName('Action Wool');
  const crown=heads.geometry.attributes.position;
  const all={notes:Array.from({length:88},(_,i)=>({pitch:21+i,on:1,velocity:1}))};
  action.sample(all,1,new Map(),1,1);
  const mat=heads.instanceMatrix.array;
  for(let i=0;i<88;i++){
    let top=-Infinity;
    const k=i*16;
    for(let v=0;v<crown.count;v++)
      top=Math.max(top,mat[k+1]*crown.getX(v)+mat[k+5]*crown.getY(v)+mat[k+9]*crown.getZ(v)+mat[k+13]);
    assert(Math.abs(top-(i<24?.083:.069))<.000001,'hammer misses string bed '+i);
  }
  const strings=parts.Strings.children.map(o=>o.geometry.attributes);
  action.sample(all,.8,new Map(),.8,0);
  const original=strings.map(a=>a.position.array.slice());
  const pitches=new Set();
  action.sample(all,1.017,new Map(),1.017,1);
  for(const [j,{position,_course,_gain}] of strings.entries()){
    for(let v=0;v<position.count;v++){
      const delta=Math.abs(position.getX(v)-original[j][3*v]);
      assert(delta<=.000321,'excessive wire amplitude');
      if(!_gain.getX(v)) assert(delta===0,'moving bearing');
      if(delta>0) pitches.add(_course.getX(v));
    }
  }
  assert(pitches.size===88,'unresponsive strings');
  action.sample({notes:[all.notes[23]]},1.017,new Map(),1.017,1);
  for(const [j,{position,_course}] of strings.entries())
    for(let v=0;v<position.count;v++) if(_course.getX(v)!==23)
      assert(position.getX(v)===original[j][3*v],'wrong course moved near cross');
  return {hammers:hammer.count,pitches:pitches.size,passed:true};
}
