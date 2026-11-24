import {renderPerformance} from './engine.mjs';
import {Output,Mp4OutputFormat,WebMOutputFormat,BufferTarget,StreamTarget,CanvasSource,AudioBufferSource,Quality,canEncodeVideo,canEncodeAudio} from './vendor/mediabunny-1.65.2.mjs';

const cancelled=signal=>{if(signal?.aborted)throw new DOMException('ยกเลิกการส่งออก','AbortError');};

async function encoding(format,width,height,fps){
  const videoQuality=new Quality({bitrate:Math.round(width*height*fps*.15)}),audioQuality=new Quality({bitrate:160000});
  const choices=format==='mp4'?[['avc','aac','mp4']]:format==='webm'?[['vp9','opus','webm'],['vp8','opus','webm']]:[['avc','aac','mp4'],['vp9','opus','webm'],['vp8','opus','webm']];
  for(const [video,audio,container] of choices){
    if(await canEncodeVideo(video,{width,height,frameRate:fps,quality:videoQuality})&&await canEncodeAudio(audio,{numberOfChannels:2,sampleRate:44100,quality:audioQuality}))return{video,audio,container,videoQuality,audioQuality};
  }
  throw Error('เบราว์เซอร์นี้ไม่มีตัวเข้ารหัสที่รองรับ ลองใช้ Edge/Chrome หรือเปลี่ยนเป็น WebM');
}

export async function exportVideo({bank,performance,view,from=0,to,speed=1,volume=.8,width=1280,height=720,fps=30,format='auto',fileHandle,signal,onProgress=()=>{}}){
  if(!Number.isFinite(from)||from<0||!Number.isFinite(to)||to<=from||!Number.isFinite(speed)||speed<.25||speed>2||![30,60].includes(fps)||!Number.isInteger(width)||!Number.isInteger(height)||width<2||height<2||width%2||height%2||!['auto','mp4','webm'].includes(format))throw Error('ตรวจช่วงเวลา ขนาดภาพ และความเร็วที่ส่งออก');
  if(!view.ready())throw Error('รอโหลดโมเดลมือใหม่ก่อนส่งออก');
  cancelled(signal);
  const selected=await encoding(format,width,height,fps);cancelled(signal);
  onProgress({phase:'audio',fraction:0});
  const audio=await renderPerformance(bank,performance,{speed,volume});cancelled(signal);
  const wallDuration=(to-from)/speed,frameCount=Math.ceil(wallDuration*fps),duration=frameCount/fps;
  const samples=Math.ceil(duration*audio.sampleRate);
  const clip=new AudioBuffer({numberOfChannels:2,length:samples,sampleRate:audio.sampleRate});
  const start=Math.round(from/speed*audio.sampleRate),end=Math.min(audio.length,Math.round(to/speed*audio.sampleRate));
  if(start>=audio.length)throw Error('เวลาเริ่มอยู่นอกเพลง');
  for(let channel=0;channel<2;channel++)clip.copyToChannel(audio.getChannelData(channel).subarray(start,end),channel);
  let writer,output,restore,abortListener,audioFailure;
  try{
    let target;
    if(fileHandle){
      writer=await fileHandle.createWritable();
      target=new StreamTarget(new WritableStream({write:chunk=>writer.write({type:'write',position:chunk.position,data:chunk.data})}),{chunked:true,chunkSize:1024*1024});
    }else target=new BufferTarget();
    output=new Output({format:selected.container==='mp4'?new Mp4OutputFormat({fastStart:'fragmented'}):new WebMOutputFormat(),target});
    restore=view.begin(width,height);
    const videoSource=new CanvasSource(view.canvas,{codec:selected.video,quality:selected.videoQuality,keyFrameInterval:2});
    const audioSource=new AudioBufferSource({codec:selected.audio,quality:selected.audioQuality});
    output.addVideoTrack(videoSource,{frameRate:fps});output.addAudioTrack(audioSource);
    output.setMetadataTags({title:'Piano local preview',comment:'Salamander Grand Piano v3 by Alexander Holm, CC BY 3.0. https://creativecommons.org/licenses/by/3.0/'});
    await output.start();
    abortListener=()=>{void output.cancel().catch(()=>{});};signal?.addEventListener('abort',abortListener,{once:true});cancelled(signal);
    const audioTask=audioSource.add(clip).then(()=>audioSource.close());
    audioTask.catch(error=>{audioFailure=error;void output.cancel().catch(()=>{});});
    for(let frame=0;frame<frameCount;frame++){
      cancelled(signal);if(audioFailure)throw audioFailure;
      await view.render(from+frame/fps*speed);
      await videoSource.add(frame/fps,1/fps);
      if(frame%8===0){onProgress({phase:'video',fraction:(frame+1)/frameCount,frame:frame+1,frameCount});await new Promise(resolve=>setTimeout(resolve,0));}
    }
    videoSource.close();await audioTask;cancelled(signal);onProgress({phase:'finalize',fraction:1});await output.finalize();cancelled(signal);
    if(writer)await writer.close();
    return{blob:fileHandle?null:new Blob([target.buffer],{type:selected.container==='mp4'?'video/mp4':'video/webm'}),extension:selected.container,frameCount,fps,duration,width,height,videoCodec:selected.video,audioCodec:selected.audio};
  }catch(error){
    if(output&&output.state!=='finalized'&&output.state!=='canceled')await output.cancel().catch(()=>{});
    if(writer)await writer.abort().catch(()=>{});
    if(signal?.aborted)throw new DOMException('ยกเลิกการส่งออก','AbortError');
    throw error;
  }finally{if(abortListener)signal?.removeEventListener('abort',abortListener);restore?.();}
}
