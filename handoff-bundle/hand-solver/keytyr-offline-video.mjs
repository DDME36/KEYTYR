// KEYTYR offline video: renders the song frame by frame (not in real time) and writes an MP4 (H.264 + AAC) with no
// dependency: WebCodecs encodes, the small muxer below writes the boxes. The user no longer has to sit through the song
// while it records (user request, 2026-11-23). Falls back to the real-time recorder when the browser lacks WebCodecs H.264.

const u32 = n => [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255];
const u16 = n => [(n >> 8) & 255, n & 255];
const u64 = n => [...u32(Math.floor(n / 2 ** 32)), ...u32(n >>> 0)];
const str = s => [...s].map(c => c.charCodeAt(0));
const cat = parts => {
  const out = new Uint8Array(parts.reduce((s, p) => s + p.length, 0));
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
};
const bytes = a => (a instanceof Uint8Array ? a : new Uint8Array(a));
function box(type, ...children) {
  const body = cat(children.map(bytes));
  return cat([new Uint8Array([...u32(body.length + 8), ...str(type)]), body]);
}
const fullBox = (type, version, flags, ...children) => box(type, [version, (flags >> 16) & 255, (flags >> 8) & 255, flags & 255], ...children);
const MATRIX = [0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000].flatMap(u32);

// one track's sample table; every sample is its own chunk (simple and valid)
function sampleTable(track, offsetShift) {
  const n = track.sizes.length;
  const stts = [];   // run-length of sample durations
  for (const d of track.durations) {
    const last = stts[stts.length - 1];
    if (last && last[1] === d) last[0]++; else stts.push([1, d]);
  }
  const parts = [
    fullBox('stsd', 0, 0, u32(1), track.entry),
    fullBox('stts', 0, 0, u32(stts.length), stts.flatMap(([c, d]) => [...u32(c), ...u32(d)])),
    fullBox('stsc', 0, 0, u32(1), u32(1), u32(1), u32(1)),
    fullBox('stsz', 0, 0, u32(0), u32(n), track.sizes.flatMap(u32)),
    fullBox('co64', 0, 0, u32(n), track.offsets.map(o => o + offsetShift).flatMap(u64)),
  ];
  let cttsShift = 0;
  if (track.pts && track.pts.length === n) {
    let dts = 0, reordered = false, minOff = 0;
    const raw = new Array(n);
    for (let i = 0; i < n; i++) {
      const off = track.pts[i] - dts;
      raw[i] = off;
      if (off !== 0) reordered = true;
      if (off < minOff) minOff = off;
      dts += track.durations[i];
    }
    if (reordered) {
      cttsShift = -minOff;
      const ctts = [];
      for (const off of raw) {
        const v = off + cttsShift;
        const last = ctts[ctts.length - 1];
        if (last && last[1] === v) last[0]++; else ctts.push([1, v]);
      }
      parts.splice(2, 0, fullBox('ctts', 0, 0, u32(ctts.length), ctts.flatMap(([c, o]) => [...u32(c), ...u32(o)])));
    }
  }
  if (track.keys) parts.splice(2, 0, fullBox('stss', 0, 0, u32(track.keys.length), track.keys.flatMap(u32)));
  return { stbl: box('stbl', ...parts), cttsShift };
}
function trak(track, id, movieMs, offsetShift) {
  const video = track.kind === 'video';
  const mediaDuration = track.durations.reduce((s, d) => s + d, 0);
  const { stbl, cttsShift } = sampleTable(track, offsetShift);
  const tkhd = fullBox('tkhd', 0, 3, u32(0), u32(0), u32(id), u32(0), u32(movieMs), new Array(8).fill(0),
    u16(0), u16(0), u16(video ? 0 : 0x0100), u16(0), MATRIX, u32(video ? track.width << 16 : 0), u32(video ? track.height << 16 : 0));
  const edts = cttsShift > 0 ? [box('edts', fullBox('elst', 0, 0, u32(1), u32(movieMs), u32(cttsShift), u32(0x00010000)))] : [];
  const mdhd = fullBox('mdhd', 0, 0, u32(0), u32(0), u32(track.timescale), u32(mediaDuration), u16(0x55c4), u16(0));
  const hdlr = fullBox('hdlr', 0, 0, u32(0), str(video ? 'vide' : 'soun'), new Array(12).fill(0), str(video ? 'KEYTYR video' : 'KEYTYR sound'), [0]);
  const head = video ? fullBox('vmhd', 0, 1, new Array(8).fill(0)) : fullBox('smhd', 0, 0, new Array(4).fill(0));
  const dinf = box('dinf', fullBox('dref', 0, 0, u32(1), fullBox('url ', 0, 1)));
  return box('trak', tkhd, ...edts, box('mdia', mdhd, hdlr, box('minf', head, dinf, stbl)));
}
function avc1Entry(w, h, avcC) {
  return box('avc1', new Array(6).fill(0), u16(1), new Array(16).fill(0), u16(w), u16(h), u32(0x00480000), u32(0x00480000),
    u32(0), u16(1), new Array(32).fill(0), u16(0x18), u16(0xffff), box('avcC', avcC));
}
function mp4aEntry(channels, rate, asc) {
  // ES descriptor: decoder config (AAC, audio stream) with the AudioSpecificConfig, then the SL config
  const desc = (tag, body) => [tag, 0x80, 0x80, 0x80, body.length, ...body];
  const dsi = desc(0x05, [...asc]);
  const dcd = desc(0x04, [0x40, 0x15, 0, 0, 0, ...u32(0), ...u32(0), ...dsi]);
  const es = desc(0x03, [...u16(2), 0, ...dcd, ...desc(0x06, [0x02])]);
  return box('mp4a', new Array(6).fill(0), u16(1), new Array(8).fill(0), u16(channels), u16(16), u16(0), u16(0), u32(rate << 16),
    fullBox('esds', 0, 0, es));
}

// collects encoded samples into an mdat (spilled to Blobs every ~32 MB so long 4K songs do not sit in one array)
function createMuxer() {
  const pending = [], blobs = [];
  let pendingBytes = 0, written = 0;
  const tracks = {};
  function add(kind, data, duration, key, pts = null) {
    const t = tracks[kind];
    t.offsets.push(written); t.sizes.push(data.length); t.durations.push(duration);
    if (pts !== null) (t.pts ??= []).push(pts);
    if (t.keys && key) t.keys.push(t.sizes.length);
    pending.push(data); pendingBytes += data.length; written += data.length;
    if (pendingBytes > 32 * 1048576) { blobs.push(new Blob(pending)); pending.length = 0; pendingBytes = 0; }
  }
  function finish() {
    const ftyp = box('ftyp', str('isom'), u32(512), str('isom'), str('iso2'), str('avc1'), str('mp41'));
    const mdatHead = new Uint8Array([...u32(1), ...str('mdat'), ...u64(written + 16)]);
    const v = tracks.video, a = tracks.audio;
    const movieMs = Math.round(v.durations.reduce((s, d) => s + d, 0) / v.timescale * 1000);
    const mvhd = fullBox('mvhd', 0, 0, u32(0), u32(0), u32(1000), u32(movieMs), u32(0x00010000), u16(0x0100), new Array(10).fill(0),
      MATRIX, new Array(24).fill(0), u32(a ? 3 : 2));
    const buildMoov = shift => box('moov', mvhd, trak(v, 1, movieMs, shift), ...(a ? [trak(a, 2, movieMs, shift)] : []));
    // co64 uses fixed 8-byte offsets, so placing moov first (faststart) keeps its byte length unchanged.
    const probe = buildMoov(0);
    const moov = buildMoov(ftyp.length + probe.length + mdatHead.length);
    return new Blob([ftyp, moov, mdatHead, ...blobs, ...pending], { type: 'video/mp4' });
  }
  return { tracks, add, finish };
}

// Level 5.2 (0x34) is required for 3840x2160 at 60 fps; Level 5.1 (0x33) caps 4K at 30 fps.
const H264 = ['avc1.640034', 'avc1.640033', 'avc1.640028', 'avc1.4d0034', 'avc1.4d0033', 'avc1.42e034', 'avc1.42e033', 'avc1.42e01f'];
async function pickVideoConfig(w, h, fps) {
  if (typeof VideoEncoder === 'undefined') return null;
  const bitrate = Math.round(Math.min(80e6, Math.max(8e6, w * h * fps * 0.13)));
  for (const codec of H264) {
    const config = { codec, width: w, height: h, bitrate, framerate: fps, avc: { format: 'avc' }, latencyMode: 'quality' };
    try { if ((await VideoEncoder.isConfigSupported(config)).supported) return config; } catch {}
  }
  return null;
}
async function pickAudioConfig(rate, channels) {
  if (typeof AudioEncoder === 'undefined') return null;
  const config = { codec: 'mp4a.40.2', sampleRate: rate, numberOfChannels: channels, bitrate: 192000 };
  try { return (await AudioEncoder.isConfigSupported(config)).supported ? config : null; } catch { return null; }
}
// true when this browser can render the song offline (with sound when withAudio)
export async function offlineVideoSupported(w, h, fps, withAudio) {
  return !!(await pickVideoConfig(w, h, fps)) && (!withAudio || !!(await pickAudioConfig(48000, 2)));
}

// yields to the page without the 1 s background-tab timer clamp
const yieldNow = () => new Promise(r => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); c.port2.close(); r(); }; c.port2.postMessage(0); });

// canvas: the stage canvas already sized to w x h. drawFrame(i) puts frame i on it. audio: an AudioBuffer at 48 kHz or
// null; its samples go after the video in the file, which players accept. Returns the MP4 Blob, or null when cancelled()
// turned true.
export async function renderOfflineVideo({ canvas, w, h, fps, frames, drawFrame, audio = null, onProgress, cancelled, shutterBlur = false }) {
  const vConfig = await pickVideoConfig(w, h, fps);
  if (!vConfig) throw Error('H.264 encoder unavailable');
  const mux = createMuxer();
  const VIDEO_SCALE = 90000, frameTicks = Math.round(VIDEO_SCALE / fps);
  let failure = null;
  const audioSamples = [];   // encoded AAC frames, written after the video below

  async function encodeAudio(audio) {
    const aConfig = await pickAudioConfig(audio.sampleRate, audio.numberOfChannels);
    if (!aConfig) throw Error('AAC encoder unavailable');
    let asc = null;
    const aenc = new AudioEncoder({
      output: (chunk, meta) => {
        if (meta?.decoderConfig?.description) asc = new Uint8Array(meta.decoderConfig.description);
        const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data);
        audioSamples.push({ data, ts: chunk.timestamp });
      },
      error: e => { failure = e; },
    });
    aenc.configure(aConfig);
    const block = 4096, chans = audio.numberOfChannels, rate = audio.sampleRate;
    try {
      for (let at = 0; at < audio.length; at += block) {
        if (failure) throw failure;
        if (cancelled?.()) return;
        const n = Math.min(block, audio.length - at);
        const planar = new Float32Array(n * chans);
        for (let c = 0; c < chans; c++) planar.set(audio.getChannelData(c).subarray(at, at + n), c * n);
        const data = new AudioData({ format: 'f32-planar', sampleRate: rate, numberOfFrames: n, numberOfChannels: chans, timestamp: Math.round(at / rate * 1e6), data: planar });
        aenc.encode(data); data.close();
        if (aenc.encodeQueueSize > 32) await yieldNow();
      }
      await aenc.flush();
    } finally {
      if (aenc.state !== 'closed') aenc.close();
    }
    if (failure) throw failure;
    // AudioSpecificConfig fallback: AAC-LC, the rate index, the channel count
    if (!asc) { const idx = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000].indexOf(rate); asc = new Uint8Array([0x10 | (idx >> 1), ((idx & 1) << 7) | (chans << 3)]); }
    mux.tracks.audio = { kind: 'audio', timescale: rate, entry: mp4aEntry(chans, rate, asc), offsets: [], sizes: [], durations: [] };
  }

  let avcC = null, wake = null;
  const nudge = () => { const fn = wake; wake = null; fn?.(); };
  const videoOut = [];
  const venc = new VideoEncoder({
    output: (chunk, meta) => {
      if (meta?.decoderConfig?.description) avcC = new Uint8Array(meta.decoderConfig.description);
      const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data);
      videoOut.push({ data, key: chunk.type === 'key', ts: chunk.timestamp });
    },
    error: e => { failure = e; nudge(); },
  });
  venc.configure(vConfig);
  const flushOut = () => {   // move finished video frames (and the sound up to them) into the file
    if (!avcC) return;
    mux.tracks.video ??= { kind: 'video', timescale: VIDEO_SCALE, width: w, height: h, entry: avc1Entry(w, h, avcC), offsets: [], sizes: [], durations: [], keys: [], pts: [] };
    for (const f of videoOut.splice(0)) mux.add('video', f.data, frameTicks, f.key, Math.round(f.ts * fps / 1e6) * frameTicks);
  };
  const keyEvery = Math.max(1, Math.round(fps * 2));
  const useBlur = Boolean(shutterBlur);
  const subOffsets = useBlur ? [-0.25, -0.0833, 0.0833, 0.25] : [0];
  let accum = null, actx = null;
  if (useBlur) {
    accum = document.createElement('canvas');
    accum.width = w; accum.height = h;
    actx = accum.getContext('2d', { alpha: false });
  }
  try {
    for (let i = 0; i < frames; i++) {
      if (cancelled?.()) return null;
      if (failure) throw failure;
      let frameSource = canvas;
      if (useBlur && actx) {
        for (let k = 0; k < subOffsets.length; k++) {
          drawFrame(i, subOffsets[k] / fps);
          actx.globalAlpha = 1 / (k + 1);
          actx.drawImage(canvas, 0, 0, w, h);
        }
        actx.globalAlpha = 1;
        frameSource = accum;
      } else {
        drawFrame(i, 0);
      }
      const frame = new VideoFrame(frameSource, { timestamp: Math.round(i * 1e6 / fps), duration: Math.round(1e6 / fps) });
      venc.encode(frame, { keyFrame: i % keyEvery === 0 });
      frame.close();
      while (venc.encodeQueueSize > 6 && !failure && !cancelled?.()) {
        await new Promise(r => {
          const done = () => { clearTimeout(t); venc.removeEventListener('dequeue', done); wake = null; r(); };
          const t = setTimeout(done, 250);
          wake = done;
          venc.addEventListener('dequeue', done, { once: true });
        });
      }
      if (cancelled?.()) return null;
      if (failure) throw failure;
      flushOut();
      if (i % 4 === 0) { onProgress?.(i / frames); await yieldNow(); }
    }
    await venc.flush();
  } finally {
    if (venc.state !== 'closed') venc.close();
  }
  if (failure) throw failure;
  flushOut();
  if (!mux.tracks.video) return null;
  if (audio) {
    await encodeAudio(audio);
    if (cancelled?.()) return null;
    for (const s of audioSamples) mux.add('audio', s.data, 1024, false);
  }
  onProgress?.(1);
  return mux.finish();
}

// self-check (node or browser): faststart MP4 starts with ftyp, moov, then 64-bit mdat; ctts appears only when reordered
{
  const mux = createMuxer();
  mux.tracks.video = { kind: 'video', timescale: 90000, width: 2, height: 2, entry: avc1Entry(2, 2, new Uint8Array([1, 2])), offsets: [], sizes: [], durations: [], keys: [], pts: [] };
  mux.add('video', new Uint8Array([9, 9, 9]), 3000, true, 0);
  mux.add('video', new Uint8Array([8, 8]), 3000, false, 3000);
  const v = mux.tracks.video;
  console.assert(v.offsets[0] === 0 && v.offsets[1] === 3 && v.keys.length === 1 && v.sizes.join() === '3,2', 'mp4 sample table');
  console.assert(sampleTable(v, 48).cttsShift === 0, 'in-order stream has no ctts shift');
  const re = { ...v, offsets: [0, 3, 5], sizes: [3, 2, 2], durations: [3000, 3000, 3000], keys: [1], pts: [0, 6000, 3000] };
  console.assert(sampleTable(re, 48).cttsShift === 3000, 'reordered stream shifts negative ctts offsets');
  console.assert(H264[0] === 'avc1.640034', '4K 60 fps requires H.264 Level 5.2');
  console.assert(box('free').length === 8 && fullBox('stsc', 0, 0).length === 12, 'mp4 box sizes');
}
