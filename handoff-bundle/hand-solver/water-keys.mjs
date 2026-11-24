import * as THREE from 'three';
import { buildLagoonGrand } from './lagoon-grand.mjs';

// Subdivide the two notched sections of an ivory and the tapered section of a sharp.
// The rim and vertical walls share the displaced waterline.
function poolGeometry(key) {
  const [w,h,d]=key.geometry.sizeM;
  const vertices=key.geometry.verticesLocalM;
  const tops=vertices?.filter(v=>v[1]>0);
  const sections=[];
  if (tops?.length) {
    for(let i=0;i<tops.length;i+=4) {
      const quad=tops.slice(i,i+4);
      sections.push([Math.min(...quad.map(p=>p[0])),Math.max(...quad.map(p=>p[0])),
        Math.min(...quad.map(p=>p[2])),Math.max(...quad.map(p=>p[2]))]);
    }
  } else sections.push([-w/2,w/2,-d/2,d/2]);
  const pos=[],fluid=[],indices=[];
  function point(x,z,y,weight,wall) {
    // Each key has a rounded prow and a narrower submerged foot. Keep the
    // playing region flat and retain the original notch and hinge locations.
    const edge=Math.min(1,Math.abs(x)/(key.white?w*.5:w*.36));
    const nose=Math.max(0,(z-d*.33)/(d*.17));
    z+=nose*((key.white?.0032:.0014)-(key.white?.007:.004)*edge**3);
    x*=1-.09*nose*edge-.17*(1-weight);
    y-=nose*edge*edge*.0015;
    pos.push(x,y,z);
    fluid.push(x+key.restPositionM[0],z+key.restPositionM[2],weight,wall+(key.white?0:2));
  }
  for(const [left,right,back,front] of sections) {
    const nx=Math.max(3,Math.ceil((right-left)/.003)),nz=Math.ceil((front-back)/.0038);
    const base=pos.length/3;
    for(let j=0;j<=nz;j++) for(let i=0;i<=nx;i++) {
      point(left+(right-left)*i/nx,back+(front-back)*j/nz,h/2,1,0);
      if(i<nx && j<nz) {
        const a=base+j*(nx+1)+i,b=a+nx+1;
        indices.push(a,b,a+1,a+1,b,b+1);
      }
    }
    function wall(x1,z1,x2,z2,n) {
      const start=pos.length/3;
      for(let i=0;i<=n;i++){
        const t=i/n,x=x1+(x2-x1)*t,z=z1+(z2-z1)*t;
        point(x,z,h/2,1,1);point(x,z,-h*.43,0,1);
        if(i<n){const a=start+2*i;indices.push(a,a+1,a+2,a+2,a+1,a+3);}
      }
    }
    wall(left,back,left,front,nz);wall(right,front,right,back,nz);
    if(front>=d/2-.00001)wall(left,front,right,front,nx);
    if(back<=-d/2+.00001)wall(right,back,left,back,nx);
  }
  const g=new THREE.BufferGeometry();
  g.setIndex(indices);g.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));
  g.setAttribute('fluid',new THREE.Float32BufferAttribute(fluid,4));
  return g;
}

const surface = `
uniform float clock;
uniform vec4 impacts[12];
varying vec4 f;
varying float surge;
float wave(vec2 p){
  float h=.00045*sin(94.*p.x+61.*p.y+clock*1.4)+.0003*sin(131.*p.y-41.*p.x-clock*1.8);
  for(int i=0;i<12;i++){
    vec4 e=impacts[i];
    if(e.w<=0.) continue;
    float r=length(p-e.xy), age=e.z, front=r-age*.145;
    h+=e.w*(.0038*cos(front*480.)*exp(-front*front*1900.-age*2.8)
          -.0048*exp(-r*r*8200.-age*9.));
  }
  return h;
}`;

function waterMaterial(){
  return new THREE.ShaderMaterial({
    uniforms:{clock:{value:0},impacts:{value:Array.from({length:12},()=>new THREE.Vector4())}},
    side:THREE.DoubleSide,
    vertexShader:surface+`
      attribute vec4 fluid;
      varying vec3 world; varying vec3 surfaceNormal; varying float held;
      void main(){
        f=fluid; surge=wave(fluid.xy);
        held=clamp(-modelMatrix[2].y*16.,0.,1.);
        float center=fluid.w>1.5?.021:.042;
        vec2 delta=position.xz-vec2(0.,center);
        float dip=.0028*held*exp(-dot(delta,delta)*6500.);
        vec2 slope=vec2(wave(fluid.xy+vec2(.0004,0.))-surge,wave(fluid.xy+vec2(0.,.0004))-surge)/.0004;
        slope+=13000.*dip*delta;
        surfaceNormal=mat3(modelMatrix)*normalize(vec3(-slope.x,1.,-slope.y));
        vec3 p=position; p.y+=(surge-dip)*fluid.z;
        vec4 wp=modelMatrix*vec4(p,1.);world=wp.xyz;
        gl_Position=projectionMatrix*viewMatrix*wp;
      }`,
    fragmentShader:`
      uniform float clock;varying vec4 f; varying float surge; varying vec3 world; varying vec3 surfaceNormal; varying float held;
      void main(){
        bool dark=f.w>1.5; bool wall=mod(f.w,2.)>.5;
        vec2 p=f.xy*59.;
        vec2 q=p+vec2(.63*sin(p.y*1.37-clock*.61)+.32*cos(p.x*.87+clock*.35),
                       .57*cos(p.x*1.14+clock*.49)+.28*sin(p.y*1.29-clock*.54));
        float paths=sin(q.x*2.6+sin(q.y*2.1))+.84*cos(q.y*2.8+.68*sin(q.x*1.9));
        float aa=max(.036,fwidth(paths));
        float lace=1.-smoothstep(.035,.08+aa,abs(paths));
        vec3 n=normalize(surfaceNormal);
        vec3 v=normalize(cameraPosition-world);
        float reflectance=pow(1.-clamp(dot(n,v),0.,1.),2.);
        float glint=pow(max(0.,dot(n,normalize(v+normalize(vec3(-.28,1.,-.34))))),85.);
        float shade=.5+.5*sin(q.y+q.x*.63);
        vec3 col=dark?mix(vec3(.005,.035,.081),vec3(.014,.10,.16),shade):
                      mix(vec3(.080,.43,.51),vec3(.37,.76,.76),shade);
        col+=lace*(dark?.12:.34)*vec3(.56,.96,1.);
        col+=vec3(.68,.96,1.)*(reflectance*.48+glint*.94+max(0.,surge-.0007)*105.);
        col+=held*vec3(.025,.12,.15);
        if(wall) col=mix(dark?vec3(.003,.017,.035):vec3(.006,.10,.14),col,.12+.35*f.z);
        gl_FragColor=vec4(col,1.);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`
  });
}

export function createWaterKeys(layout,entries,parent){
  let material,body,enabled=false,previousMotion=null,events=[];
  const meshes=[],live=[];
  const origins=new Map(layout.keys.map(k=>[k.pitch,[k.restPositionM[0],k.restPositionM[2]+k.geometry.sizeM[2]*(k.white ? .28 : .23)]]));
  function set(on){
    enabled=on;
    if(on&&!material){
      material=waterMaterial();
      body=buildLagoonGrand(layout);parent.add(body);
      for(const k of layout.keys){
        const entry=entries[k.id],mesh=new THREE.Mesh(poolGeometry(k),material);
        mesh.position.copy(entry.mesh.position);entry.pivot.add(mesh);meshes.push(mesh);
      }
    }
    if(body)body.visible=on;
    for(const name of ['key-felt','keybed-backer','viewer-piano-case']){
      const original=parent.getObjectByName(name);
      if(original)original.visible=!on;
    }
    for(const mesh of meshes) mesh.visible=on;
  }
  function strike(pitch,on,velocity){
    live.push({pitch,on,velocity});if(live.length>12)live.shift();
  }
  function sample(time,motion){
    if(!enabled || !Number.isFinite(time))return;
    if(previousMotion!==motion){
      previousMotion=motion;
      events=motion?(motion.notes?.length?motion.notes:(motion.contacts || []).map(c=>({pitch:Number(c.keyId.slice(3)),on:c.phases.press[0]}))).slice().sort((a,b)=>a.on-b.on):[];
    }
    const list=motion?events:live;
    let lo=0,hi=list.length;
    while(lo<hi){const mid=(lo+hi)>>>1;if(list[mid].on<=time)lo=mid+1;else hi=mid;}
    const u=material.uniforms;u.clock.value=time%600;
    for(let i=0;i<12;i++){
      const e=list[lo-1-i],origin=e&&origins.get(e.pitch),age=e?time-e.on:2;
      if(origin&&age<1.15)u.impacts.value[i].set(...origin,age,Math.min(1,Math.max(.25,e.velocity??e.vel??.85)));
      else u.impacts.value[i].set(0,0,0,0);
    }
  }
  return {set,sample,strike,dispose(){
    for(const m of meshes){m.removeFromParent();m.geometry.dispose();}
    if(body){
      const materials=new Set();
      body.traverse(part=>{if(part.isMesh){part.geometry.dispose();materials.add(part.material);}});
      for(const m of materials)m.dispose();
      body.removeFromParent();
    }
    material?.dispose();
  }};
}
