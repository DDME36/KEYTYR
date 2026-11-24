import * as THREE from 'three';

const reducedMotion = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)');
const phases = [0, 1, 0, 2];
export function pencilPhase(time) {
  return reducedMotion?.matches ? 0 : phases[Math.floor(Math.max(0,time)*8)%4];
}

const cell = 768;
const mm = 1000;

// Draw in millimetres in the hand's own dorsal plane. The rig supplies the
// landmarks, so the thumb and little finger have their own scale and direction.
export function pencilGeometry(skin, hand, frames, nails, material, side) {
  const wrist = frames.get(hand.wrist).origin;
  const fingers = Object.values(hand.fingers);
  const chains = fingers.map(f => f.jointNames.map(name => frames.get(name)));
  const forward = chains[2][0].origin.clone().sub(wrist).normalize();
  const across = chains[4][0].origin.clone().sub(chains[1][0].origin);
  across.addScaledVector(forward,-across.dot(forward)).normalize();
  const dorsal = across.clone().cross(forward);
  const nailUp = new THREE.Vector3(...nails[3].normalDistalLocal).transformDirection(chains[2][2].frame);
  if (dorsal.dot(nailUp)<0) dorsal.negate();
  const geometry = skin.geometry.clone();
  const pos = geometry.attributes.position;
  const coordinates = new Float32Array(pos.count*4);
  const tmp = new THREE.Vector3();
  function project(p) {
    tmp.copy(p).sub(wrist);
    return new THREE.Vector2(tmp.dot(across)*mm,tmp.dot(forward)*mm);
  }
  const tips = fingers.map((f,i) => new THREE.Vector3(...f.padOffsetDistalLocal).applyMatrix4(chains[i][2].frame));
  const bounds = new THREE.Box2().setFromPoints([new THREE.Vector2(),...tips.map(project),
    ...chains.flatMap(chain=>chain.map(bone=>project(bone.origin)))]);
  bounds.expandByScalar(17);
  const extent = bounds.getSize(new THREE.Vector2());
  const tile = side==='L' ? 0 : 1;
  const texture = material.userData.drawing;
  const ctx = texture.image.getContext('2d');
  ctx.save();
  ctx.translate(tile*cell,cell);
  ctx.scale(cell/extent.x,-cell/extent.y);
  ctx.translate(-bounds.min.x,-bounds.min.y);
  ctx.lineCap='round';
  function stroke(x,y,cx,cy,ex,ey,width,alpha) {
    ctx.lineWidth=width;
    ctx.strokeStyle='rgba(54,45,42,'+alpha+')';
    ctx.beginPath();ctx.moveTo(x,y);ctx.quadraticCurveTo(cx,cy,ex,ey);ctx.stroke();
  }
  for (let i=0;i<chains.length;i++) {
    const joints = chains[i].map(b=>project(b.origin));
    const nail = nails[i+1];
    const center = project(new THREE.Vector3(...nail.centerDistalLocalM).applyMatrix4(chains[i][2].frame));
    for(let j=0;j<3;j++) {
      const p=joints[j], direction=(joints[j+1] || center).clone().sub(p);
      const r=fingers[i].collisionRadiiM[j]*mm;
      ctx.save(); ctx.translate(p.x,p.y);
      ctx.rotate(Math.atan2(direction.y,direction.x)-Math.PI/2);
      // Broken, tapered folds. A single long loop around a joint reads as a seam.
      stroke(-.60*r,0,-.20*r,.31*r,.38*r,.16*r,.31,j === 0 ? .36 : .74);
      if(j>0) stroke(-.36*r,-1.35,.06*r,.01*r,.60*r,-.90,.25,.46);
      if(j===1) stroke(.15*r,1.7,.32*r,1.8,.55*r,1.3,.24,.42);
      ctx.restore();
    }
    const axis=center.clone().sub(joints[2]);
    const r=fingers[i].collisionRadiiM[2]*mm;
    ctx.save(); ctx.translate(center.x,center.y);
    ctx.rotate(Math.atan2(axis.y,axis.x)-Math.PI/2);
    ctx.scale(r,r);
    ctx.beginPath();ctx.moveTo(-.72,.42);ctx.bezierCurveTo(-.86,.02,-.70,-.78,-.42,-.91);
    ctx.bezierCurveTo(-.14,-1.05,.53,-.99,.67,-.70);
    ctx.quadraticCurveTo(.86,-.2,.72,.46);ctx.quadraticCurveTo(.15,.96,-.72,.42);
    ctx.fillStyle='rgba(255,249,234,.67)';ctx.fill();
    ctx.lineWidth=.075;ctx.strokeStyle='rgba(55,44,40,.84)';ctx.stroke();
    stroke(-.47,-.72,-.09,-.87,.27,-.77,.045,.45);
    ctx.restore();

    if(i===0) continue;
    const p=joints[0], sign=i<3?-1:1;
    // Lift the pencil towards the wrist, leaving just a suggestion of the tendon.
    const startY=p.y*(.50+.08*(i%3));
    const startX=p.x*.58+sign*2;
    const endX=p.x+sign*2, endY=p.y-6;
    const fade=ctx.createLinearGradient(startX,startY,endX,endY);
    fade.addColorStop(0,'rgba(72,55,47,0)');
    fade.addColorStop(.72,'rgba(72,55,47,.37)');
    fade.addColorStop(1,'rgba(72,55,47,.13)');
    ctx.strokeStyle=fade;ctx.lineWidth=.52;
    ctx.beginPath();ctx.moveTo(startX,startY);
    ctx.bezierCurveTo(startX+sign*1.7,startY+4,endX-sign*2,endY-5,endX,endY);
    ctx.stroke();
    for(let k=0;k<5;k++)
      stroke(p.x+sign*(2+k*.50),p.y-7+k*.8,p.x+sign*(3+k*.47),p.y-5+k*.7,
        p.x+sign*(3.8+k*.42),p.y-4+k*.7,.21,.32);
  }
  ctx.restore();
  texture.needsUpdate=true;
  const normal=new THREE.Vector3(), point=new THREE.Vector3();
  for(let j=0;j<pos.count;j++) {
    const p=project(point.fromBufferAttribute(pos,j));
    const u=THREE.MathUtils.clamp((p.x-bounds.min.x)/extent.x,.001,.999);
    const v=THREE.MathUtils.clamp((p.y-bounds.min.y)/extent.y,.001,.999);
    coordinates.set([(tile+u)*.5,v,normal.fromBufferAttribute(geometry.attributes.normal,j).dot(dorsal),0],j*4);
  }
  geometry.setAttribute('pencilChart',new THREE.BufferAttribute(coordinates,4));
  return geometry;
}

export function pencilMaterial() {
  const canvas=document.createElement('canvas');
  canvas.width=cell*2; canvas.height=cell;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
  const drawing=new THREE.CanvasTexture(canvas);
  const mat=new THREE.MeshNormalMaterial();
  mat.toneMapped=false;
  const phase={value:0};
  Object.assign(mat.userData,{phase,drawing});
  mat.addEventListener('dispose',()=>drawing.dispose());
  mat.onBeforeCompile=s=>{
    s.uniforms.sketchPhase=phase;
    s.uniforms.sketchDrawing={value:drawing};
    s.vertexShader='attribute vec4 pencilChart; varying vec3 vChart; varying vec3 vPaper;\n'+s.vertexShader
      .replace('#include <begin_vertex>', '#include <begin_vertex>\n vChart=pencilChart.xyz; vPaper=position*1000.;');
    s.fragmentShader=`uniform float sketchPhase; uniform sampler2D sketchDrawing;
      varying vec3 vChart; varying vec3 vPaper;
      float hash21(vec2 a) { return fract(sin(dot(mod(a,8192.),vec2(12.9898,78.233)))*4375.5); }
      float strokeBand(float p,float width) {
        float aa=max(.035,fwidth(p)*.6);
        return (1.-smoothstep(width-aa,width+aa,abs(fract(p)-.5)))*(1.-smoothstep(.38,.82,aa));
      }
      `+s.fragmentShader.replace('gl_FragColor = vec4( packNormalToRGB( normal ), diffuseColor.a );', `
      vec2 p=vec2(vPaper.x+.29*vPaper.y,vPaper.z+.43*vPaper.y);
      float jitter=.15*sin(p.x*.18+sketchPhase)+.12*cos(p.y*.32-sketchPhase);
      float light=dot(normal,normalize(vec3(-.40,.51,.75)));
      float shadow=1.-smoothstep(-.45,.72,light);
      float fiber=strokeBand(dot(p,vec2(.83,.60))+.17*sin(p.y*.27)+jitter,.11);
      float crossStroke=strokeBand(dot(p,vec2(-.27,.52))+.14*cos(p.x*.26)-jitter,.07);
      float grain=hash21(floor(p*2.8));
      float grainPatch=.50+.50*sin(p.y*.89+p.x*.41)*sin(p.x*.63-p.y*.31);
      float outline=(1.-smoothstep(.035,.30,abs(normal.z)))*.40;
      vec2 uv=vChart.xy+vec2(jitter,.45*jitter)/vec2(1536.,768.);
      vec3 marks=texture2D(sketchDrawing,uv).rgb;
      float detail=(1.-marks.r)*smoothstep(.02,.54,vChart.z);
      float density=.07+outline+.65*shadow+(.18+.28*grainPatch)*shadow*fiber+.18*shadow*shadow*crossStroke+2.40*detail;
      vec3 paper=vec3(.963,.890,.766);
      vec3 color=paper*exp(-density*(.88+.18*grain))*mix(.985,1.015,grain);
      gl_FragColor=vec4(color,1.);
      #include <colorspace_fragment>
      `);
  };
  return mat;
}

export function pencilOutline(phase) {
  const mat = new THREE.MeshBasicMaterial({color:0x584d46,side:THREE.BackSide,toneMapped:false});
  mat.onBeforeCompile = s => {
    s.uniforms.sketchPhase=phase;
    s.vertexShader='uniform float sketchPhase;\n'+s.vertexShader.replace('#include <project_vertex>',`
      #include <project_vertex>
      vec3 outlineNormal=normal;
      #ifdef USE_SKINNING
        mat4 skinNormal=skinWeight.x*boneMatX+skinWeight.y*boneMatY+skinWeight.z*boneMatZ+skinWeight.w*boneMatW;
        outlineNormal=mat3(bindMatrixInverse*skinNormal*bindMatrix)*outlineNormal;
      #endif
      vec3 direction=normalize(normalMatrix*outlineNormal);
      float width=.00055+.00012*sin(position.z*410.+position.x*257.+sketchPhase);
      gl_Position.xy+=vec2(projectionMatrix[0][0],projectionMatrix[1][1])*direction.xy*width;
    `);
  };
  return mat;
}
