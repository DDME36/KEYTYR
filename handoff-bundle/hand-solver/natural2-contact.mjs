// Contact phases come from the same baked events as the key motion. Index once
// per song. Absolute-time sampling also works for paused scrubbing and export.
const indices = new WeakMap();

function contactLanes(motion) {
  if (indices.has(motion)) return indices.get(motion);
  const lanes = new Map();
  const velocity = new Map((motion.notes||[]).map(n=>[n.id,n.velocity]));
  const keys = motion.keys;
  const keyIndex = new Map((keys?.ids||[]).map((id,i)=>[id,i]));
  for (const {hand, finger, phases, noteId, keyId} of motion.contacts || []) {
    if (!phases?.press || !phases.release) continue;
    const [start, down] = phases.press, [up, end] = phases.release;
    if (![start,down,up,end].every(Number.isFinite) || end <= start) continue;
    const key = hand+finger;
    if (!lanes.has(key)) lanes.set(key, []);
    const speed = velocity.get(noteId);
    const v = Number.isFinite(speed) ? Math.min(1,Math.max(0,speed>1?speed/127:speed)) : .65;
    const index = keyIndex.get(keyId);
    const angle = time => Math.abs(keys?.anglesRad?.[Math.round((time-motion.t0)/motion.step)]?.[index]||0);
    const travel = Math.min(1,Math.max(angle(down),angle((down+up)*.5))/.055);
    // Estimate load from attack velocity, key travel and press duration.
    // No history is carried across seeks or scrubbed repeats.
    const attack = .4+.36*v+.14*travel+.10*(1-ramp(down-start,.021,.076));
    lanes.get(key).push({start,down,up,end,attack});
  }
  for (const events of lanes.values()) {
    events.sort((a,b) => a.start-b.start);
    let until = -Infinity;
    for (const event of events) event.until = until = Math.max(until,event.end);
  }
  indices.set(motion,lanes);
  return lanes;
}

function ramp(t, start, end) {
  if (end <= start) return Number(t >= end);
  const u = Math.max(0,Math.min(1,(t-start)/(end-start)));
  return u*u*(3-2*u);
}

function pressureAt(events,t,compliance=false) {
  if (!events) return 0;
  let low=0, high=events.length;
  while (low<high) {
    const mid=(low+high)>>>1;
    if (events[mid].start<=t) low=mid+1;
    else high=mid;
  }
  let value=0;
  for (let i=low-1;i>=0 && events[i].until>t;i--) {
    const e=events[i];
    const load=compliance ? e.attack*(1-.26*ramp(t,e.down+.025,e.down+.23)) : 1;
    value=Math.max(value,load*ramp(t,e.start,e.down)*(1-ramp(t,e.up,e.end)));
  }
  return value;
}

export function createPadContact(skins) {
  const targets=[];
  for (const {side,skin} of skins) {
    for (let finger=1;finger<=5;finger++) {
      const index=skin.morphTargetDictionary?.['PadContact_'+finger];
      if (index!==undefined) targets.push({skin,index,lane:side+finger,
        cushion:skin.morphTargetDictionary['Cushion_'+finger]});
    }
  }
  if (!targets.length) return null;
  return (motion,time) => {
    const lanes=contactLanes(motion);
    for (const {skin,index,lane,cushion} of targets) {
      skin.morphTargetInfluences[index]=pressureAt(lanes.get(lane),time);
      if(cushion!==undefined) skin.morphTargetInfluences[cushion]=pressureAt(lanes.get(lane),time,true);
    }
  };
}
