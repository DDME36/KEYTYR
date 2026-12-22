import {PRESETS,presetOptions} from './effect-presets.mjs?v=fx4';
export function createCue(start,end,preset,cues=[]){
  if(String(start).trim()===''||String(end).trim()==='')throw Error('กรอกเวลาเริ่มและจบ');
  start=Number(start);end=Number(end);
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start)throw Error('เวลาจบต้องมากกว่าเวลาเริ่ม และเวลาเริ่มต้องไม่ติดลบ');
  if(!PRESETS[preset])throw Error('ไม่พบชุดแสง');
  if(cues.some(c=>start<c.end&&end>c.start))throw Error('ช่วงเวลานี้ทับกับช่วงเดิม');
  return {start,end,preset};
}
const cache=new WeakMap();
export function sampleEffectTimeline(options,time){
  if(!options.timelineEnabled||!options.timeline?.length)return options;
  const previous=cache.get(options);if(previous?.time===time)return previous.value;
  const cue=options.timeline.find(c=>time>=c.start&&time<c.end);
  let result=cue?{...options,...presetOptions(cue.preset)}:{...options};
  // Fade through darkness at a preset boundary instead of popping between layers.
  let fade=1;
  for(const c of options.timeline){const duration=Math.min(.4,(c.end-c.start)/3);fade=Math.min(fade,Math.min(Math.abs(time-c.start),Math.abs(time-c.end))/duration);}
  fade=Math.max(0,Math.min(1,fade));fade=fade*fade*(3-2*fade);
  result.timelineEnabled=false;
  result.intensity*=fade;result.bloomGain=(result.bloomGain??.45)*fade;
  cache.set(options,{time,value:result});return result;
}
