import * as THREE from 'three';

import { pencilPhase } from './pencil-hands.mjs';

export const KEY_FINISHES = ['classic', 'porcelain', 'walnut', 'pencil'];

const WIDTH = 1024, HALF = 512, CELL = WIDTH / 7;

function diamond(c, x, y, w, h, color) {
  c.fillStyle = color;
  c.beginPath(); c.moveTo(x,y-h); c.lineTo(x+w,y); c.lineTo(x,y+h); c.lineTo(x-w,y); c.closePath(); c.fill();
}

function porcelain(c, dark) {
  const wash = c.createLinearGradient(0,0,0,HALF);
  wash.addColorStop(0,dark ? '#152439' : '#b5cbd0');
  wash.addColorStop(.63,dark ? '#233b55' : '#f0efdf');
  wash.addColorStop(1,dark ? '#233958' : '#d0dedb');
  c.fillStyle=wash; c.fillRect(0,0,WIDTH,HALF);
  // Overlapping scallops, painted from back to front in a continuous border across the keyboard.
  const radius = CELL/2;
  const rows = dark ? 2 : 3;
  for (let row=0; row<rows; row++) {
    const y=HALF-90+row*24;
    for (let col=-1; col<=7; col++) {
      const x=(col+(row%2)*.5)*CELL;
      c.beginPath(); c.ellipse(x,y,radius,40,0,Math.PI,2*Math.PI); c.closePath();
      c.fillStyle=dark ? '#203952' : '#e4ebe2'; c.fill();
      for (let line=0; line<3; line++) {
        c.beginPath(); c.ellipse(x,y,radius-line*13,40-line*8,0,Math.PI,2*Math.PI);
        c.strokeStyle=dark ? (line===1?'#72a397':'#43657b') : (line===1?'#6798a6':'#3e6c89');
        c.lineWidth=line===0?4.5:3; c.stroke();
      }
    }
  }
  c.fillStyle=dark?'#a2bda9':'#375e7e'; c.fillRect(0,HALF-22,WIDTH,4);
  c.fillStyle=dark?'#526d7e':'#92aead'; c.fillRect(0,HALF-12,WIDTH,2);
}

function walnut(c, dark) {
  c.fillStyle=dark?'#352621':'#c89564'; c.fillRect(0,0,WIDTH,HALF);
  // Slightly different veneers per key; every grain line is deterministic.
  for (let k=0;k<7;k++) {
    c.save(); c.beginPath(); c.rect(k*CELL,0,CELL,HALF); c.clip();
    c.fillStyle=dark?['#332623','#3c2c26','#302524'][k%3]:['#c99767','#d2aa78','#c08d62'][k%3];
    c.fillRect(k*CELL,0,CELL,HALF);
    for (let i=-3;i<48;i++) {
      const phase=k*1.6+i*.46, x=k*CELL+i*3.6;
      c.beginPath();
      for (let y=0;y<=HALF;y+=4) {
        const knot=Math.exp(-((y-(148+k*36))**2)/9200);
        const xx=x + 2.3*Math.sin(y*.012+phase) + 7*knot*Math.sin(i*.13+k);
        if(y===0)c.moveTo(xx,y); else c.lineTo(xx,y);
      }
      c.strokeStyle= i%4===0 ? 'rgba(255,223,166,.22)' : 'rgba(67,35,30,.22)';
      c.lineWidth=i%5===0?1.8:1; c.stroke();
    }
    const x=(k+.5)*CELL;
    c.fillStyle=dark?'#987549':'#704937';
    c.fillRect(k*CELL,HALF-46,CELL,4); c.fillRect(k*CELL,HALF-37,CELL,2);
    diamond(c,x,HALF-42,19,19,'#755538'); diamond(c,x,HALF-42,15,15,'#f3cf87');
    diamond(c,x,HALF-42,7,8,dark?'#64493b':'#835836');
    c.restore();
  }
}

function pencil(c, dark) {
  c.fillStyle = dark ? '#454247' : '#f2e8d5';
  c.fillRect(0, 0, WIDTH, HALF);
  let seed = 417;
  function random() {
    seed = (Math.imul(seed,1664525)+1013904223) >>> 0;
    return seed / 4294967296;
  }
  for (let i=0; i<6500; i++) {
    const x=random()*WIDTH, y=random()*HALF;
    c.fillStyle=dark?'rgba(238,219,192,.12)':'rgba(93,71,50,.10)';
    c.fillRect(x,y,1+random()*4,1);
  }
  for (let k=0;k<7;k++) {
    const x=k*CELL;
    c.save(); c.beginPath(); c.rect(x,0,CELL,HALF); c.clip();
    c.strokeStyle=dark?'#797372':'#a29885';
    c.lineWidth=1.8;
    for(let y=0;y<HALF+30;y+=7+random()*5) {
      c.beginPath(); c.moveTo(x,y);
      c.lineTo(x+(dark?65:6)+random()*16,y-14); c.stroke();
    }
    c.strokeStyle=dark?'#b0a69a':'#67605b';
    c.lineWidth=3;
    c.beginPath(); c.moveTo(x+4,3); c.quadraticCurveTo(x+7,275,x+4,HALF-28);
    c.quadraticCurveTo(x+CELL*.47,HALF-21,x+CELL-5,HALF-27); c.stroke();
    c.restore();
  }
}

function makeAtlas(style, anisotropy) {
  const canvas=document.createElement('canvas'); canvas.width=WIDTH; canvas.height=HALF*2;
  const c=canvas.getContext('2d');
  for (const dark of [false,true]) {
    c.save(); c.translate(0,dark?HALF:0);
    c.beginPath(); c.rect(0,0,WIDTH,HALF); c.clip();
    ({porcelain,walnut,pencil}[style])(c,dark);
    c.restore();
  }
  const map=new THREE.CanvasTexture(canvas);
  map.colorSpace=THREE.SRGBColorSpace;
  map.wrapS=THREE.RepeatWrapping; map.anisotropy=anisotropy;
  return map;
}

// Finish coordinates stay on each key through its hinge motion. Two atlas rows share one sampler
// across all 88 keys and their pressed materials, including live tints and custom note colours.
export function createKeyFinishes(layout, renderer) {
  const whiteKeys=layout.keys.filter(k=>k.white);
  const step=whiteKeys[1].restPositionM[0]-whiteKeys[0].restPositionM[0];
  const octave=7*step;
  const origin=(whiteKeys.find(k=>k.pitch%12===0) || whiteKeys[0]).restPositionM[0]-step/2;
  const atlases=new Map(), enabled={value:0}, atlas={value:null}, phase={value:0};
  return {
    mapGeometry(geometry,key) {
      const p=geometry.attributes.position, uv=new Float32Array(p.count*2);
      const [width,height,depth]=key.geometry.sizeM;
      for (let i=0;i<p.count;i++) {
        const front=THREE.MathUtils.clamp(p.getZ(i)/depth+.5,0,1);
        const down=THREE.MathUtils.clamp(.5-p.getY(i)/height,0,1);
        uv[2*i]=key.white ? (key.restPositionM[0]+p.getX(i)-origin)/octave :
          ((key.pitch%7)+.5+p.getX(i)/width)/7;
        uv[2*i+1]=1-((key.white?0:HALF)+4+front*485+down*18)/(2*HALF);
      }
      geometry.setAttribute('keyFinishUV',new THREE.BufferAttribute(uv,2));
    },
    shade(material, pressed=false) {
      const before=material.onBeforeCompile, priorKey=material.customProgramCacheKey();
      material.customProgramCacheKey=()=>priorKey+'-key-finish-'+Number(pressed);
      material.onBeforeCompile=(shader,context)=>{
        before.call(material,shader,context);
        shader.uniforms.finishPhase=phase; shader.uniforms.finishEnabled=enabled; shader.uniforms.finishAtlas=atlas;
        shader.vertexShader='attribute vec2 keyFinishUV; varying vec2 vFinishUV;\n'+shader.vertexShader
          .replace('#include <begin_vertex>','#include <begin_vertex>\n vFinishUV=keyFinishUV;');
        shader.fragmentShader='uniform float finishPhase; uniform float finishEnabled; uniform sampler2D finishAtlas; varying vec2 vFinishUV;\n'+shader.fragmentShader
          .replace('#include <color_fragment>', `#include <color_fragment>
            float finishGrain=1.;
            if (finishEnabled>.5) {
              vec2 uv=vFinishUV;
              if(finishEnabled>1.5) uv+=.00085*vec2(sin(uv.y*60.+finishPhase*2.),cos(uv.x*63.+finishPhase*2.));
              vec3 surface=texture2D(finishAtlas,uv).rgb;
              finishGrain=dot(surface,vec3(.2126,.7152,.0722));
              diffuseColor.rgb=${pressed?'mix(surface,diffuseColor.rgb*(.34+.66*finishGrain),.72)':'surface'};
            }`)
          .replace('#include <emissivemap_fragment>',`#include <emissivemap_fragment>
            ${pressed?'if (finishEnabled>.5) totalEmissiveRadiance *= .42+.58*finishGrain;':''}`);
      };
    },
    sample(time) { if (enabled.value===2) phase.value=pencilPhase(time); },
    set(style) {
      const active=KEY_FINISHES.includes(style) && style!=='classic';
      enabled.value=style==='pencil'?2:Number(active);
      if (active && !atlases.has(style)) atlases.set(style,makeAtlas(style,Math.min(8,renderer.capabilities.getMaxAnisotropy())));
      atlas.value=active?atlases.get(style):null;
    },
    dispose() { for (const map of atlases.values()) map.dispose(); }
  };
}
