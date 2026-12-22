import * as THREE from 'three';
import {createCinematicBloom} from './cinematic-bloom.mjs';
import {createFallingNotes} from './falling-notes.mjs?v=fx4';
import {materials,textures,particles,sabers,palettes} from './studio-catalog.mjs';
import {EFFECT_KEYS,presetOptions} from './effect-presets.mjs';

export function runVfxChecks(){
  const assert=(condition,message)=>{if(!condition)throw Error(message);};
  const renderer=new THREE.WebGLRenderer({antialias:false});renderer.setSize(64,64);
  renderer.toneMapping=THREE.ACESFilmicToneMapping;
  const scene=new THREE.Scene();scene.background=new THREE.Color('#111111');
  const background=scene.background;
  const camera=new THREE.PerspectiveCamera(50,1,.01,10);camera.position.set(0,1,.2);camera.lookAt(0,0,-.2);
  const material=new THREE.MeshBasicMaterial({color:'#cccccc'});
  const piano=new THREE.Mesh(new THREE.BoxGeometry(.8,.02,.08),material);scene.add(piano);
  const effects=createFallingNotes(scene,{a:{x:-.06,w:.02},b:{x:.06,w:.02}},-.05,.03);
  const notes=Array.from({length:20},(_,i)=>({id:String(i),on:i*.04,off:1.8,velocity:.9}));
  effects.load({notes,contacts:notes.map((n,i)=>({noteId:n.id,keyId:i%2?'a':'b',hand:i%2?'L':'R',finger:1,phases:{press:[n.on,n.on+.02],hold:[n.on,1.8],release:[1.8,2]}}))});
  const options={...presetOptions('cinema'),...Object.fromEntries(EFFECT_KEYS.map(k=>[k,true])),count:2};
  const bloom=createCinematicBloom(renderer,scene,camera);
  const pixels=new Uint8Array(64*64*4),gl=renderer.getContext();
  let peakParticles=0;
  for(const time of [.1,1,1.8,2,5,11]){
    effects.update(time,true,options);bloom.render(options);
    assert(piano.material===material,'bloom must restore scene materials');
    assert(scene.background===background,'bloom must restore background');
    assert(renderer.toneMapping===THREE.ACESFilmicToneMapping,'bloom must restore tone mapping');
    assert(renderer.getRenderTarget()===null,'bloom must restore render target');
    scene.traverse(o=>{
      if(o.isPoints){const count=o.geometry.drawRange.count;peakParticles=Math.max(peakParticles,count);assert(count<=8192,'particle pool overflow');}
      if(o.geometry?.drawRange.count>0&&Number.isFinite(o.geometry.drawRange.count)){
        const attribute=o.geometry.attributes.position,count=o.geometry.drawRange.count;
        assert(attribute.array.subarray(0,count*3).every(Number.isFinite),'non-finite effect position');
      }
    });
    gl.readPixels(0,0,64,64,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    assert(pixels.some((v,i)=>i%4!==3&&v>0),'render unexpectedly black');
    assert(gl.getError()===gl.NO_ERROR,'WebGL error');
  }
  // Every studio material must compile with texture, particle and saber layers simultaneously.
  for (const [i,noteStyle] of materials.entries()){
    const mix={...options,noteStyle,surface:textures[1+i%19],labels:true,theme:Object.keys(palettes)[i%15],
      particleProfile:particles[1+i%13],saberStyle:sabers[i%6],waterLight:true,rays:.6,streaklets:.4};
    effects.update(.7,true,mix);bloom.render(mix);
    assert(gl.getError()===gl.NO_ERROR,`WebGL error in ${noteStyle}`);
  }
  const isolated={...options,...Object.fromEntries(EFFECT_KEYS.map(key=>[key,false]))};
  // A lead-in for the left-hand melody brush, then a two-hand chord for arcs.
  const chord=[{id:'lead',on:.2,off:.34,velocity:.85},{id:'lo',on:.48,off:.97,velocity:.94},{id:'hi',on:.49,off:.98,velocity:.88}];
  effects.load({notes:chord,contacts:chord.map((n,i)=>({noteId:n.id,keyId:n.id==='lo'?'a':'b',hand:n.id==='hi'?'R':'L',finger:2,phases:{press:[n.on-.02,n.on],hold:[n.on,n.off],release:[n.off,n.off+.12]}}))});
  const backgroundLayers=['curlSmoke','aurora','nebula','stars','ambientRings','cascade','dissolve','sparks','fireflies','fountain','wings','orbit','brush','lotus','arcs','ribbons','spectrum','ripples','comets','pillars','electric','flame','flare'];
  const detailCamera=new THREE.OrthographicCamera(-.14,.14,.30,-.04,.01,2);
  detailCamera.position.set(0,1,0);detailCamera.up.set(0,0,-1);detailCamera.lookAt(0,0,0);
  renderer.setSize(256,256);
  function capture(time,mix){
    effects.update(time,true,mix);renderer.render(scene,detailCamera);
    const frame=new Uint8Array(256*256*4);
    gl.readPixels(0,0,256,256,gl.RGBA,gl.UNSIGNED_BYTE,frame);
    return frame;
  }
  const baseline=capture(.71,isolated);
  for(const name of backgroundLayers){
    const frame=capture(.71,{...isolated,[name]:true});
    assert(frame.some((v,i)=>Math.abs(v-baseline[i])>=2),name+' did not change the rendered frame');
  }
  const released=capture(1.35,{...isolated,curlSmoke:true});
  const dry=capture(1.35,isolated);
  assert(released.some((v,i)=>Math.abs(v-dry[i])>=2),'released plume vanished');
  effects.update(1,true,{...options,intensity:0});bloom.render({...options,bloom:false});
  assert(piano.material===material,'disabled bloom must preserve materials');
  renderer.dispose();
  return {passed:true,samples:6,studioMaterials:materials.length,isolatedLayers:backgroundLayers.length,peakParticles};
}
