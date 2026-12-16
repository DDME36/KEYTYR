import * as THREE from 'three';

const LIMIT=24;
const PAD_X=0.58;
export function createNoteAtmosphere(group,line,height,left,right){
  const entries=Array.from({length:LIMIT},()=>new THREE.Vector4());
  const colors=Array.from({length:LIMIT},()=>new THREE.Color());
  const span=right-left;
  const fullW=span+PAD_X*2;
  const uniforms={clock:{value:0},span:{value:span},fullW:{value:fullW},padX:{value:PAD_X},count:{value:0},notes:{value:entries},colors:{value:colors},
    gain:{value:1},smoke:{value:false},curtain:{value:false},nebula:{value:false},stars:{value:false},rings:{value:false},
    turbulence:{value:1},density:{value:1},rise:{value:1},depth:{value:.85},backGain:{value:.35},auroraGain:{value:1},starsGain:{value:1},ringsGain:{value:1},
    energy:{value:0},leftColor:{value:new THREE.Color()},rightColor:{value:new THREE.Color()}};
  const material=new THREE.ShaderMaterial({uniforms,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,toneMapped:false,side:THREE.DoubleSide,
    vertexShader:'varying vec2 uvOut;void main(){uvOut=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:`varying vec2 uvOut;uniform float clock,span,fullW,padX,gain,turbulence,density,rise,backGain,auroraGain,starsGain,ringsGain,energy,depth;uniform int count;
    uniform bool smoke,curtain,nebula,stars,rings;uniform vec4 notes[24];uniform vec3 colors[24],leftColor,rightColor;
    float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
    float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+1.),f.x),f.y);}
    float fbm(vec2 p){
      mat2 turn=mat2(.8,.6,-.6,.8);
      float value=.55*noise(p);
      p=turn*p*2.04+8.1;value+=.29*noise(p);
      return value+.16*noise(turn*p*2.07+3.8);
    }
    void main(){
      float x=uvOut.x*fullW-padX,z=uvOut.y*depth;
      float keyU=clamp(x/max(span,.001),0.,1.);
      vec3 light=vec3(0.);
      float edge=smoothstep(0.,.14,uvOut.x)*smoothstep(0.,.14,1.-uvOut.x)*smoothstep(0.,.24,1.-uvOut.y);   // soft outer fade well past the 88-key edges so nebula fills the whole frame
      float zr=z*.85/depth;   // smoke and curtains rise and fade over the whole lane; swirl size stays in metres (flow below)
      for(int i=0;i<24;i++){
        if(i>=count)break;
        vec4 n=notes[i];
        float dx=x-n.x,width=.012+.20*zr;
        if(abs(dx)>4.*width)continue;
        float flight=zr/max(.02,.20*rise);
        float shear=1.+.08*sin(n.x*17.+dx/width*1.7+zr*5.)+.06*min(3.,dx*dx/(width*width));
        float emitted=n.y-flight*shear;
        float diffusion=.10+min(.48,flight*.16);
        float alive=smoothstep(-diffusion,diffusion,emitted)*(1.-smoothstep(n.z,n.z+2.*diffusion,emitted));
        if(alive<.001)continue;
        float lift=alive*exp(-zr*2.5)*n.w;
        float phase=(clock-zr/max(.02,.20*rise))*.68+13.*n.x;
        if(smoke){
          float bend=(sin(phase)+.42*sin(phase*1.7+2.))*.10*zr*turbulence;
          float d=(dx-bend)/width;
          vec2 flow=vec2(d*.87+n.x*19.,z*12.-clock*rise*1.9);
          vec2 warp=vec2(fbm(flow+3.7),fbm(flow.yx+7.1))-.5;
          float swirl=fbm(flow+warp*(1.+2.2*turbulence));
          float body=exp(-d*d*1.3)*(.18+.82*smoothstep(.17,.78,swirl));
          float wisp=exp(-pow(abs(d+(swirl-.5)*2.8),2.)*3.)*smoothstep(.32,.7,swirl);
          vec3 shade=mix(colors[i],vec3(.58,.65,.72),.13+.21*smoothstep(.05,.55,zr));
          light+=shade*(.57*body+.24*wisp)*lift*density;
        }
        if(curtain){
          float fold=(.005+.075*zr)*(sin(phase*.7+zr*10.)+.32*sin(phase+zr*17.));
          float d=(dx-fold)/(.009+zr*.095);
          float sheet=exp(-d*d*.96);
          float filament=.5+.5*cos(d*6.+phase*.35+sin(zr*13.));
          vec3 shade=mix(colors[i],colors[i].gbr,.14+.14*sin(zr*8.+phase*.4));
          light+=shade*sheet*(.23+.54*filament*filament)*lift*auroraGain;
        }
      }
      vec3 tint=mix(leftColor,rightColor,smoothstep(.08,.92,keyU));
      if(nebula){
        vec2 p=vec2(x/max(span,.001),z/.85)*vec2(3.6,2.8)+clock*vec2(.009,.014);
        float cloud=fbm(p+vec2(fbm(p+4.),fbm(p-7.))*2.8);
        light+=mix(tint,tint.brg,.28*cloud)*smoothstep(.24,.78,cloud)*backGain*(.19+.10*energy)*smoothstep(0.,.18,uvOut.y);
      }
      if(stars){
        vec2 grid=vec2(x/max(span,.001),z/.85)*vec2(58.,42.),cell=floor(grid);
        vec2 local=fract(grid)-mix(vec2(.22),vec2(.78),vec2(hash(cell+4.),hash(cell-11.)));
        float seed=hash(cell),r2=dot(local,local);
        float star=exp(-r2*mix(58.,150.,seed))+.28*exp(-r2*18.);
        float bg=max(backGain,.18);
        light+=mix(tint,vec3(1.),.58)*star*step(.946,seed)*(.70+.30*sin(clock*(.55+seed)+seed*31.))*bg*2.1*starsGain;
      }
      if(rings){
        float radius=length(vec2(x-.5*span,z));
        float wave=.5+.5*cos(radius*41.-clock*1.65);
        light+=tint*(.11*pow(wave,5.)+.14*pow(wave,24.))*exp(-radius*2.2)*max(backGain,.2)*1.25*ringsGain*(.18+.82*energy);
      }
      gl_FragColor=vec4(light/(1.+.28*light)*gain*edge,1.);
      #include <colorspace_fragment>
    }`});
  const mesh=new THREE.Mesh(new THREE.PlaneGeometry(fullW,1).rotateX(-Math.PI/2),material);
  mesh.position.set((left+right)/2,height+.0005,line-.425);mesh.scale.z=.85;mesh.renderOrder=-1;group.add(mesh);
  return {update(time,trails,options,themeLeft=null,themeRight=null){
    mesh.visible=!!(options.curlSmoke||options.aurora||options.nebula||options.stars||options.ambientRings);
    if(!mesh.visible)return;
    // the backdrop runs past the far end of the note lane so nebula and stars fill tall/wide frames cleanly
    const depth=Math.max(.95,(options.laneLength??.572)*1.55);
    uniforms.depth.value=depth;mesh.scale.z=depth;mesh.position.z=line-depth/2;
    Object.assign(uniforms.clock,{value:time});uniforms.gain.value=options.intensity;
    uniforms.smoke.value=!!options.curlSmoke;uniforms.curtain.value=!!options.aurora;uniforms.nebula.value=!!options.nebula;
    uniforms.stars.value=!!options.stars;uniforms.rings.value=!!options.ambientRings;
    uniforms.turbulence.value=options.smokeTurbulence??1;uniforms.density.value=(options.smokeDensity??1)*(options.smokeOpacity??1);
    uniforms.rise.value=options.smokeRise??1;uniforms.backGain.value=options.backgroundGain??.35;
    uniforms.auroraGain.value=options.auroraGain??1;uniforms.starsGain.value=options.starsGain??1;uniforms.ringsGain.value=options.ringsGain??1;
    if(themeLeft)uniforms.leftColor.value.copy(themeLeft);else uniforms.leftColor.value.set(options.left||'#369dff');
    if(themeRight)uniforms.rightColor.value.copy(themeRight);else uniforms.rightColor.value.set(options.right||'#ffb340');
    // Keep the newest plumes when a dense passage fills the fixed uniform pool.
    const selected=trails.slice().sort((a,b)=>b.on-a.on).slice(0,LIMIT);uniforms.count.value=selected.length;
    let energy=0;
    selected.forEach((n,i)=>{entries[i].set(n.x-left,n.age,n.holdEnd-n.on,n.velocity);colors[i].copy(n.color);energy+=n.velocity*(-Math.expm1(-Math.max(0,n.age)*15))*Math.exp(-Math.max(0,time-n.holdEnd)*3);});
    uniforms.energy.value=Math.tanh(energy*.25);
  }};
}
