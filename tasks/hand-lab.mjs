// Freeze the actual comparison inputs, then test viewer timing without running the solver.
// node tasks/hand-lab.mjs freeze <feel-directory> <new-directory>
// node tasks/hand-lab.mjs measure|whole|trace <directory>
// node tasks/hand-lab.mjs stages <output.json> <raw.motion.json> <polished.motion.json> ...
// node tasks/hand-lab.mjs pair <base.motion.json> <candidate.motion.json> <output.json>
import fs from 'node:fs';
import {join, resolve, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {sampleMotion} from '../handoff-bundle/hand-solver/motion-player.mjs';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const solver = join(root, 'handoff-bundle/hand-solver');
const rigBase = join(root, 'handoff-bundle/hand-workshop/blender-v8/hands-natural4');
const read = p => JSON.parse(fs.readFileSync(p, 'utf8'));
const hash = p => createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const save = (p, value) => fs.writeFileSync(p, JSON.stringify(value, null, 2) + '\n');
const sides = ['L','R'];
const fingers = [1,2,3,4,5];
// Fixed 30 s windows of existing library takes. Keep these separate from the short development bakes.
const windows = {titanic:['314948',135], bigass:['87db5a',180], fujii:['893e11',120], spirit:['711164',30]};

function freeze(source, dir) {
  const files = [];
  assert(!fs.existsSync(dir), 'Choose a new directory. Frozen inputs must never be replaced.');
  fs.mkdirSync(dir, {recursive:true});
  for (const [id, [key, start]] of Object.entries(windows)) {
    const out = join(solver, 'runs-generator/out-hthesia');
    const names = fs.readdirSync(out).filter(f => f.endsWith(key + '-own-weighted.motion.json'));
    assert.equal(names.length, 1, 'Need one full library take for ' + id);
    for (const mode of ['off','natural','library']) {
      const name = mode === 'library' ? names[0] : id + '-feel-' + mode + '.motion.json';
      const path = join(mode === 'library' ? out : source, name);
      const target = join(dir, name);
      fs.copyFileSync(path, target, fs.constants.COPYFILE_EXCL);
      const sha256 = hash(target);
      assert.equal(sha256, hash(path));
      const m = read(target);
      const from = mode === 'library' ? start : m.t0;
      const to = mode === 'library' ? start + 30 : m.t0 + (m.frameCount-1)*m.step;
      assert(from >= m.t0 && to <= m.t0 + (m.frameCount-1)*m.step + 1e-6);
      files.push({id,mode,name,from,to,sha256,rig:m.metadata.rigRevision,
        notes:m.notes.filter(n => n.on >= from && n.on < to).length,
        settings:m.metadata.settings, expression:m.metadata.expression ?? null});
    }
  }
  save(join(dir, 'inputs.json'), {files, rig:hash(rigBase+'.glb'), offsets:hash(rigBase+'.rig.json')});
}

// Follow the actual GLB bone chain, including the wrist and the forearm, exactly as the stage does.
function padReader(m) {
  const rig = read(rigBase+'.rig.json');
  const buf = fs.readFileSync(rigBase+'.glb');
  const nodes = JSON.parse(buf.subarray(20,20+buf.readUInt32LE(12))).nodes;
  const byName = new Map(nodes.map((node,i) => [node.name, i]));
  const chains = {};
  for (const side of sides) {
    const names = m.hands[side].bones;
    const bone = names.map(name => nodes[byName.get(name)]);
    chains[side] = fingers.map(f => {
      const spec = rig.hands[side].fingers[f];
      const indices = [...spec.jointNames].reverse().map(name=>names.indexOf(name));
      assert.deepEqual(indices,[4+3*(f-1),3+3*(f-1),2+3*(f-1)]);
      indices.push(1,0);
      return {point:spec.padOffsetDistalLocal, chain:indices.map(i=>({i, node:bone[i]}))};
    });
  }
  return (pose,side,f) => {
    const {q,t} = pose[side], {point,chain} = chains[side][f-1];
    let [x,y,z] = point;
    for (const {i,node} of chain) {
      if (node.scale) {x*=node.scale[0]; y*=node.scale[1]; z*=node.scale[2];}
      const o = i*4, a=q[o], b=q[o+1], c=q[o+2], w=q[o+3];
      const u=2*(b*z-c*y), v=2*(c*x-a*z), r=2*(a*y-b*x);
      const tr = i === 0 ? t : node.translation;
      x += w*u+b*r-c*v+tr[0];
      y += w*v+c*u-a*r+tr[1];
      z += w*r+a*v-b*u+tr[2];
    }
    return [x,y,z].map((a,i)=>1000*(a+m.rootTranslationM[i]));
  };
}
const round = x=>Math.round(x*1e5)/1e5;
function stats(values) {
  if (!values.length) return {count:0};
  values.sort((a,b)=>a-b);
  const at=p=>round(values[Math.floor((values.length-1)*p)]);
  return {count:values.length,median:at(.5),p95:at(.95),p99:at(.99),max:at(1)};
}
function distance(a,b) {return Math.hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);}
function angle(q,r,i) {
  const j=4*i;
  const dot = Math.abs(q[j]*r[j]+q[j+1]*r[j+1]+q[j+2]*r[j+2]+q[j+3]*r[j+3]);
  return 360/Math.PI*Math.acos(Math.min(1,dot));
}

// Count per-joint samples separately from consecutive time intervals. A single
// change over one 60 Hz frame often produces two 120 Hz threshold crossings.
function traceJumps(entry,m) {
  const events=[], groups=[], counts={phase:{},finger:{},joint:{}};
  const edges=(m.refine??[]).filter(r=>r[0]==='window').flatMap(r=>r.slice(1,3));
  const inc=(by,key)=>{counts[by][key]=(counts[by][key]??0)+1;};
  let prev=sampleMotion(m,m.t0,0);
  const end=Math.round((m.frameCount-1)*m.step*120);
  for(let k=1;k<=end;k++){
    const t=m.t0+k/120, pose=sampleMotion(m,t,0);
    for (const side of sides) for (let b=2;b<=16;b++){
      const deg=angle(prev[side].q,pose[side].q,b);
      if(deg<=8) continue;
      const digit=1+Math.floor((b-2)/3), finger=side+digit;
      const lane=m.contacts.filter(c=>c.hand===side && c.finger===digit);
      const mid=t-1/240;
      const phase=['hold','press','release','approach'].find(p=>lane.some(c=>{
        const span=c.phases[p];
        return span && span[0]<=mid && mid<span[1];
      }))??'free';
      const hand=m.hands[side], joint=hand.bones[b].split('_').at(-1);
      const frame=Math.floor((mid-m.t0)/m.step);
      const cols=m.metadata.dofNames.map((name,i)=>({name,i})).filter(c=>c.name.startsWith('f'+digit+'_'));
      const dofs=Object.fromEntries(cols.map(({name,i})=>[name,round(
        (hand.dofs[frame+1][i]-hand.dofs[frame][i])*180/Math.PI)]));
      const keys=lane.filter(c=>c.phases.press[0]<=mid+.15 && c.phases.release[1]>=mid-.15)
        .map(c=>({note:c.noteId,key:c.keyId,press:c.phases.press,release:c.phases.release}));
      const event={sample:k,time:round(t),finger,joint,bone:b,phase,deg:round(deg),frame,dofs,keys,
        edgeFrames:edges.length?Math.min(...edges.map(i=>Math.abs(i-frame))):null};
      events.push(event);
      inc('phase',phase);inc('finger',finger);inc('joint',joint);
      if(!groups.length || k>groups.at(-1).last+1)
        groups.push({first:k,last:k,start:round(t-1/120),peak:event});
      const g=groups.at(-1);
      g.last=k;g.end=round(t);
      if(deg>g.peak.deg)g.peak=event;
    }
    prev=pose;
  }
  return {id:entry.id,mode:entry.mode,sha256:entry.sha256,samples:events.length,
    intervals:groups.length,counts,groups,events};
}

function measure(m,from,to) {
  const pad = padReader(m);
  const total = Math.round((to-from)*120)+1;
  const held = {L:[],R:[]};
  for (const s of sides) for (const f of fingers) held[s][f]=new Uint8Array(total);
  for(const {hand,finger,phases} of m.contacts) {
    const a=Math.max(0,Math.ceil((phases.press[0]-from)*120-1e-7));
    const b=Math.min(total,Math.floor((phases.release[1]-from)*120+1e-7)+1);
    if (a<b) held[hand][finger].fill(1,a,b);
  }
  const rows = [0,.5,1,'guarded'].map(lead => ({
    lead, protectedSamples:0, over8deg:0, newOver8:0, resolvedOver8:0,
    frames:{30:0,60:0,120:0}, max:{mm:0}, deltas:[], peakDeg:0, previous:null,
  }));
  const probes = [];
  for(let k=0;k<total;k++) {
    const t=from+k/120, raw=sampleMotion(m,t,0);
    const record = k===0 || k===Math.floor(total/2) || k===total-1;
    const poses=rows.map(row=>row.lead?sampleMotion(m,t,row.lead):raw);
    for(const side of sides) for(const f of fingers) {
      const ref=pad(raw,side,f), locked=held[side][f][k];
      for (const [i,row] of rows.entries()) {
        const pose=poses[i], xyz=i?pad(pose,side,f):ref;
        const mm=distance(ref,xyz);
        if(locked) {
          row.protectedSamples++;
          assert(mm<1e-8,'Contact moved at '+t+' '+side+f);
        }
        if(mm>1e-6) {
          row.deltas.push(mm);
          for(const hz of [30,60,120]) if(k%(120/hz)===0) row.frames[hz]++;
          if(mm>row.max.mm) row.max={mm,time:t,side,f,worldMm:xyz};
        }
        if(record && side==='R' && f===2) probes.push({t,side,f,lead:row.lead,worldMm:xyz});
        if(!k) continue;
        for(let b=2+3*(f-1);b<5+3*(f-1);b++) {
          const refAngle=angle(raw[side].q,rows[0].previous[side].q,b);
          const a=angle(pose[side].q,row.previous[side].q,b);
          row.over8deg+=Number(a>8);
          row.newOver8+=Number(a>8 && refAngle<=8);
          row.resolvedOver8+=Number(a<=8 && refAngle>8);
          row.peakDeg=Math.max(row.peakDeg,a);
        }
      }
    }
    rows.forEach((row,i)=>{row.previous=poses[i];});
  }
  // A randomized seek sequence must reproduce the same pose at the recorded times.
  for (const p of [...probes].reverse()) {
    assert.deepEqual(pad(sampleMotion(m,p.t,p.lead),p.side,p.f),p.worldMm);
  }
  return {total,probes,rows:rows.map(row=>({
    lead:row.lead,protectedSamples:row.protectedSamples,changedSamplesByHz:row.frames,
    changedPadMm:stats(row.deltas),max:row.max,over8deg:row.over8deg,
    newOver8:row.newOver8,resolvedOver8:row.resolvedOver8,peakDeg:round(row.peakDeg),
  }))};
}

function pair(a,b) {
  for(const field of ['notes','assignments','pedals','soundEnd','contacts','keys','rootTranslationM','t0','step','frameCount'])
    assert.deepEqual(a[field],b[field],'Changed '+field);
  const pad=padReader(a), wrists=[], vertical=[], tips=[],active=[];
  for(const s of sides) assert.deepEqual(a.hands[s].bones,b.hands[s].bones);
  for(let k=0;k<a.frameCount;k++){
    const t=a.t0+k*a.step, pa=sampleMotion(a,t), pb=sampleMotion(b,t);
    for(const s of sides){
      const x=a.hands[s].dofs[k],y=b.hands[s].dofs[k];
      wrists.push(1000*distance(x,y));
      vertical.push(1000*Math.abs(x[1]-y[1]));
      for(const f of fingers){
        const d=distance(pad(pa,s,f),pad(pb,s,f));
        tips.push(d);
        if(a.contacts.some(c=>c.hand===s && c.finger===f && t>=c.phases.press[0] && t<=c.phases.hold[1])) active.push(d);
      }
    }
  }
  return {identicalScoreAndSchedule:true,notes:a.notes.length,wristMm:stats(wrists),heightMm:stats(vertical),
    padMm:stats(tips),supportPadDeltaMm:stats(active)};
}

const [command,...args]=process.argv.slice(2);
if(command==='freeze') freeze(...args);
else if(command==='stages'){
  const [dest,...files]=args;
  assert(files.length>=2,'Need two or more takes of one passage');
  const ref=read(files[0]);
  const results=files.map(file=>{
    const m=read(file);
    for(const field of ['notes','contacts','keys','pedals','soundEnd','assignments','t0','step','frameCount'])
      assert.deepEqual(m[field],ref[field],'Different '+field+' in '+file);
    const r=traceJumps({id:file.split(/[\\/]/).at(-1),mode:'stage',sha256:hash(file)},m);
    for(const s of sides) assert.deepEqual(m.hands[s].bones,ref.hands[s].bones);
    const sameAsFirst=r.events.length===0 ? null : r.events.every(e=>{
      const side=e.finger[0], start=4*e.bone;
      return [e.frame,e.frame+1].every(k=>m.hands[side].localRotations[k].slice(start,start+4)
        .every((value,c)=>value===ref.hands[side].localRotations[k][start+c]));
    });
    console.log(r.id,r.samples,r.intervals,'same endpoint rotations as first:',sameAsFirst);
    return {...r,sameAsFirst};
  });
  save(dest,{sampleHz:120,lead:0,thresholdDeg:8,results});
}
else if(command==='trace'){
  const dir=resolve(args[0]), manifest=read(join(dir,'inputs.json')), results=[];
  for(const entry of manifest.files){
    const file=join(dir,entry.name);
    assert.equal(hash(file),entry.sha256);
    const r=traceJumps(entry,read(file));
    results.push(r);
    console.log(entry.id,entry.mode,r.samples,r.intervals,JSON.stringify(r.counts));
  }
  save(join(dir,'jumps.json'),{sampleHz:120,lead:0,thresholdDeg:8,results});
}
else if(command==='measure' || command==='whole') {
  const whole=command==='whole';
  const dir=resolve(args[0]), manifest=read(join(dir,'inputs.json')), results=[];
  assert.equal(manifest.rig,hash(rigBase+'.glb'));
  assert.equal(manifest.offsets,hash(rigBase+'.rig.json'));
  for (const original of manifest.files){
    if (whole && original.mode!=='library') continue;
    const entry={...original};
    const file=join(dir,entry.name);
    assert.equal(hash(file),entry.sha256);
    const m=read(file);
    if (whole) {
      entry.from=m.t0;
      entry.to=m.t0+(m.frameCount-1)*m.step;
      entry.notes=m.notes.length;
    }
    const r=measure(m,entry.from,entry.to);
    results.push({...entry,...r});
    console.log(entry.id,entry.mode,entry.notes,r.rows.map(a=>a.over8deg),
      'peak displacement mm',r.rows.map(a=>round(a.max.mm)));
  }
  save(join(dir,whole?'whole.json':'viewer.json'), {player:hash(join(solver,'motion-player.mjs')),results});
} else if(command==='pair'){
  const result={base:hash(args[0]),candidate:hash(args[1]),...pair(read(args[0]),read(args[1]))};
  save(args[2],result);
  console.log(result);
} else throw Error('Expected freeze, measure, whole, trace, stages or pair');
