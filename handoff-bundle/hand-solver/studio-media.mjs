import * as THREE from 'three';
const cache = new Map();
export function videoMap(filename) {
  if (!cache.has(filename)) {
    const clip=document.createElement('video');
    clip.muted=true; clip.loop=true; clip.playsInline=true;
    clip.src=new URL('./vfx-media/'+filename+'.webm',import.meta.url).href;
    clip.preload='auto';
    const texture=new THREE.VideoTexture(clip);
    const refresh=()=>{texture.needsUpdate=true;window.dispatchEvent(new Event('piano-vfx-video-ready'));};
    clip.addEventListener('loadeddata',refresh);
    clip.addEventListener('seeked',refresh);
    texture.colorSpace=THREE.SRGBColorSpace;
    cache.set(filename,{clip,texture});
  }
  return cache.get(filename);
}
// Sample prerecorded loops on the song clock, including pauses and timeline seeks.
export function sampleClip(filename,time) {
  const {clip,texture}=videoMap(filename);
  if (Number.isFinite(clip.duration) && clip.duration>0 && !clip.seeking) {
    const target=Math.floor((Math.max(0,time)%clip.duration)*24)/24;
    if (Math.abs(clip.currentTime-target)>.025) clip.currentTime=target;
  }
  return texture;
}
const SHARPS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const FLATS = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
const SOLFEGE = ['Do', 'Do#', 'Re', 'Re#', 'Mi', 'Fa', 'Fa#', 'Sol', 'Sol#', 'La', 'La#', 'Si'];

export function formatNoteName(pitch, format = 'sharp') {
  const pc = ((pitch % 12) + 12) % 12;
  const oct = Math.floor(pitch / 12) - 1;
  if (format === 'flat') return `${FLATS[pc]}${oct}`;
  if (format === 'letter') return SHARPS[pc];
  if (format === 'solfege') return SOLFEGE[pc];
  return `${SHARPS[pc]}${oct}`;
}

const atlasCache = new Map();
export function labelAtlas(format = 'sharp') {
  const fmt = format === 'flat' || format === 'letter' || format === 'solfege' ? format : 'sharp';
  if (atlasCache.has(fmt)) return atlasCache.get(fmt);
  const c = document.createElement('canvas');
  c.width = 1024;
  c.height = 1024;
  const ctx = c.getContext('2d');
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  for (let p = 21; p <= 108; p++) {
    const i = p - 21;
    const text = formatNoteName(p, fmt);
    const x = (i % 8 + 0.5) * 128;
    const y = (Math.floor(i / 8) + 0.5) * 90;
    const size = text.length >= 4 ? 34 : text.length === 3 ? 38 : 44;
    ctx.font = `700 ${size}px "Segoe UI", "Inter", system-ui, sans-serif`;
    ctx.strokeStyle = 'rgba(6, 10, 18, 0.94)';
    ctx.lineWidth = 10;
    ctx.strokeText(text, x, y);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, x, y);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  atlasCache.set(fmt, tex);
  return tex;
}
