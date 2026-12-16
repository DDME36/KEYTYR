import * as THREE from 'three';

// Three spatial scales keep the luminous core sharp while spreading its halo.
export function createCinematicBloom(renderer, scene, camera) {
  const target = () => new THREE.WebGLRenderTarget(1, 1, {type:THREE.HalfFloatType, depthBuffer:false});
  const source = target(); source.depthBuffer = true;
  const emission=target();emission.depthBuffer=true;
  const black=new THREE.MeshBasicMaterial({color:0,side:THREE.DoubleSide});
  const dark=new THREE.Color(0);
  const levels = Array.from({length:3}, () => [target(), target()]);
  const quadScene = new THREE.Scene(), quadCamera = new THREE.Camera();
  const vertexShader = 'varying vec2 uvOut; void main(){uvOut=uv;gl_Position=vec4(position.xy,0.,1.);}';
  const filter = new THREE.ShaderMaterial({depthTest:false,depthWrite:false,toneMapped:false,
    uniforms:{inputMap:{value:null},stepSize:{value:new THREE.Vector2()},threshold:{value:0},extract:{value:false}},vertexShader,
    fragmentShader:`varying vec2 uvOut;uniform sampler2D inputMap;uniform vec2 stepSize;uniform float threshold;uniform bool extract;
    vec3 sampleLight(vec2 uv){vec3 c=texture2D(inputMap,uv).rgb;if(extract){float b=max(c.r,max(c.g,c.b));c*=smoothstep(threshold*.7,threshold+.3,b);}return c;}
    void main(){vec3 c=sampleLight(uvOut)*.227027;c+=(sampleLight(uvOut+stepSize*1.384615)+sampleLight(uvOut-stepSize*1.384615))*.316216;c+=(sampleLight(uvOut+stepSize*3.230769)+sampleLight(uvOut-stepSize*3.230769))*.070270;gl_FragColor=vec4(c,1.);}`});
  const composite = new THREE.ShaderMaterial({depthTest:false,depthWrite:false,
    uniforms:{base:{value:source.texture},nearGlow:{value:levels[0][1].texture},midGlow:{value:levels[1][1].texture},farGlow:{value:levels[2][1].texture},gain:{value:.5}},vertexShader,
    fragmentShader:`varying vec2 uvOut;uniform sampler2D base,nearGlow,midGlow,farGlow;uniform float gain;
    void main(){vec3 light=texture2D(nearGlow,uvOut).rgb*.50+texture2D(midGlow,uvOut).rgb*.32+texture2D(farGlow,uvOut).rgb*.18;gl_FragColor=vec4(texture2D(base,uvOut).rgb+light*gain,1.);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    }`});
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2,2),filter);quad.frustumCulled=false;quadScene.add(quad);
  const size = new THREE.Vector2();
  return {
    render(options) {
      if (!options.bloom || options.bloomGain === 0) {renderer.render(scene,camera);return;}
      renderer.getDrawingBufferSize(size);
      if(source.width!==size.x || source.height!==size.y){source.setSize(size.x,size.y);emission.setSize(Math.max(1,size.x>>1),Math.max(1,size.y>>1));levels.forEach((pair,i)=>pair.forEach(t=>t.setSize(Math.max(1,size.x>>(i+1)),Math.max(1,size.y>>(i+1)))));}
      const oldTarget=renderer.getRenderTarget(), oldTone=renderer.toneMapping;
      const hidden=[],background=scene.background,shadowUpdate=renderer.shadowMap.autoUpdate;
      try {
        renderer.toneMapping=THREE.NoToneMapping;renderer.setRenderTarget(source);renderer.render(scene,camera);
        scene.traverse(object=>{if(object.isMesh&&!object.userData.bloomSource){hidden.push([object,object.material]);object.material=black;}});
        scene.background=dark;renderer.shadowMap.autoUpdate=false;renderer.setRenderTarget(emission);renderer.render(scene,camera);
        for(const [object,material] of hidden)object.material=material;hidden.length=0;scene.background=background;renderer.shadowMap.autoUpdate=shadowUpdate;
        quad.material=filter;let input=emission;
        for(const [a,b] of levels){
          filter.uniforms.inputMap.value=input.texture;filter.uniforms.extract.value=input===emission;
          filter.uniforms.threshold.value=options.bloomThreshold??.85;
          filter.uniforms.stepSize.value.set((options.bloomRadius??1.5)/a.width,0);
          renderer.setRenderTarget(a);renderer.render(quadScene,quadCamera);
          filter.uniforms.inputMap.value=a.texture;filter.uniforms.extract.value=false;
          filter.uniforms.stepSize.value.set(0,(options.bloomRadius??1.5)/a.height);
          renderer.setRenderTarget(b);renderer.render(quadScene,quadCamera);input=b;
        }
        renderer.toneMapping=oldTone;renderer.setRenderTarget(oldTarget);quad.material=composite;
        composite.uniforms.gain.value=options.bloomGain??.5;renderer.render(quadScene,quadCamera);
      } finally {for(const [object,material] of hidden)object.material=material;scene.background=background;renderer.shadowMap.autoUpdate=shadowUpdate;renderer.toneMapping=oldTone;renderer.setRenderTarget(oldTarget);}
    },
  };
}
