import * as THREE from 'three';

// One planar pass. The playing surface and the upright fallboard have different normals.
// Project only onto matching lacquer surfaces, never over the felt, hands or strings.
export function createPianoReflection(renderer,scene) {
  const mirror=new THREE.PerspectiveCamera();
  const target=new THREE.WebGLRenderTarget(512,288,{
    type:THREE.HalfFloatType, samples:2, generateMipmaps:true, minFilter:THREE.LinearMipmapLinearFilter,
  });
  const vp=new THREE.Matrix4(), direction=new THREE.Vector3();
  const clear=new THREE.Color();
  const uniforms={
    pianoMirror:{value:target.texture}, pianoVP:{value:vp},
    pianoStrength:{value:0}, uprightMirror:{value:0}
  };
  const patched=new WeakSet();
  function coat(mat,isCase=false){
    if(patched.has(mat)) return;
    patched.add(mat);
    const before=mat.onBeforeCompile, cache=mat.customProgramCacheKey.bind(mat);
    mat.customProgramCacheKey=()=>cache()+'-piano-reflection-'+isCase;
    mat.onBeforeCompile=(shader,r)=>{
      before.call(mat,shader,r);
      Object.assign(shader.uniforms,uniforms);
      shader.fragmentShader=`
        uniform sampler2D pianoMirror;
        uniform mat4 pianoVP;
        uniform float pianoStrength, uprightMirror;
      `+shader.fragmentShader.replace('#include <opaque_fragment>',`
      if(pianoStrength>.001) {
        vec3 worldP=(-vViewPosition-viewMatrix[3].xyz)*mat3(viewMatrix);
        vec3 worldN=geometryNormal*mat3(viewMatrix);
        float coverage = ${isCase ? 'uprightMirror*smoothstep(.82,.995,worldN.z)*(1.-smoothstep(.003,.008,abs(worldP.z+.164)))' :
          '(1.-uprightMirror)*smoothstep(.78,.995,worldN.y)'};
        vec4 coord=pianoVP*vec4(worldP,1.);
        if(coverage>.001 && coord.w>.001) {
          vec2 tc=coord.xy/coord.w*.5+.5;
          vec2 border=min(tc,1.-tc);
          float edge=smoothstep(0.,.035,min(border.x,border.y));
          float grazing=pow(1.-clamp(dot(normalize(vViewPosition),geometryNormal),0.,1.),3.);
          vec4 refl=texture2D(pianoMirror,tc,${isCase?'0.45':'0.85'});
          // Soft lacquer highlight compression prevents depressed white keys from flashing silver-white in the fallboard mirror.
          refl.rgb = refl.rgb / (1.0 + max(refl.rgb - vec3(0.48), vec3(0.0)) * 0.95);
          float w=coverage*edge*min(.86,pianoStrength*(${isCase?'.42':'.12'}+.46*grazing));
          outgoingLight = outgoingLight*(1.-w*refl.a) + w*refl.rgb;
        }
      }
      #include <opaque_fragment>`);
    };
    mat.needsUpdate=true;
  }
  function draw(camera,body,hand,notes,vertical,gain) {
    uniforms.pianoStrength.value=0;
    if(gain<=0 || !camera.isPerspectiveCamera || (!hand?.visible&&!notes.visible)) return;
    const axis=vertical?'z':'y', level=vertical?-.164:.004;
    if(camera.position[axis]<=level+.003) return;
    const width=Math.min(1024,Math.max(256,Math.round(renderer.domElement.width*.7)));
    target.setSize(width,Math.min(1152,Math.round(width/camera.aspect)));
    mirror.projectionMatrix.copy(camera.projectionMatrix);
    mirror.projectionMatrixInverse.copy(camera.projectionMatrixInverse);
    mirror.position.copy(camera.position);
    mirror.position[axis]=2*level-camera.position[axis];
    camera.getWorldDirection(direction);
    direction[axis]*=-1;
    mirror.up.set(0,1,0).applyQuaternion(camera.quaternion);
    mirror.up[axis]*=-1;
    mirror.lookAt(direction.add(mirror.position));
    mirror.updateMatrixWorld();
    vp.multiplyMatrices(mirror.projectionMatrix,mirror.matrixWorldInverse);
    const old=renderer.getRenderTarget(), bg=scene.background, alpha=renderer.getClearAlpha();
    const shadows=renderer.shadowMap.autoUpdate;
    renderer.getClearColor(clear);
    const hidden=[];
    try {
      for(const obj of scene.children){
        if(!obj.visible || obj.isLight || obj===hand || obj===notes || (vertical && obj===body)) continue;
        hidden.push(obj);
        obj.visible=false;
      }
      scene.background=null;
      renderer.shadowMap.autoUpdate=false;
      renderer.setRenderTarget(target);
      renderer.setClearColor(0,0);
      renderer.clear();
      uniforms.pianoMirror.value=null;
      renderer.render(scene,mirror);
      uniforms.pianoStrength.value=gain;
      uniforms.uprightMirror.value=vertical?1:0;
    } finally {
      uniforms.pianoMirror.value=target.texture;
      for(const o of hidden) o.visible=true;
      renderer.shadowMap.autoUpdate=shadows;
      renderer.setRenderTarget(old);
      renderer.setClearColor(clear,alpha);
      scene.background=bg;
    }
  }
  return {coat,draw,dispose:()=>target.dispose()};
}
