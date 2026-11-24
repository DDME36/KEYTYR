// Zero-dependency Standard MIDI File (Format 0) live performance recorder for KEYTYR.
// Captures real-time note-on / note-off / sustain pedal events and encodes clean .mid bytes
// ready for direct analysis (/api/analyze-midi -> 3D hands / falling notes) or saving to disk.

const PPQ = 480;
const DEFAULT_BPM = 120;

function vlq(value) {
  let v = Math.max(0, Math.floor(value));
  const out = [v & 0x7f];
  while ((v >>= 7) > 0) out.unshift((v & 0x7f) | 0x80);
  return out;
}

function u32be(v) {
  return [(v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
}

function u16be(v) {
  return [(v >>> 8) & 0xff, v & 0xff];
}

export function encodeMidi({ notes = [], pedals = [], tempoBpm = DEFAULT_BPM, trackName = 'KEYTYR Live' } = {}) {
  const bpm = Math.max(20, Math.min(300, Number(tempoBpm) || DEFAULT_BPM));
  const usPerQuarter = Math.round(60_000_000 / bpm);
  const ticksPerSec = (PPQ * bpm) / 60;
  const toTick = s => Math.max(0, Math.round(Math.max(0, Number(s) || 0) * ticksPerSec));

  const events = [];
  for (const n of notes) {
    const pitch = Math.min(108, Math.max(21, Math.round(n.pitch)));
    const ch = Math.min(15, Math.max(0, Math.round(n.channel ?? 0)));
    const vel = Math.min(127, Math.max(1, Math.round((Number(n.velocity) || 0.78) * 127)));
    const onTick = toTick(n.on);
    const minEndTick = toTick((Number(n.on) || 0) + 0.03);
    const offTick = Math.max(minEndTick, onTick + 1, toTick(n.off));
    events.push({ tick: onTick, order: 2, bytes: [0x90 | ch, pitch, vel] });
    events.push({ tick: offTick, order: 1, bytes: [0x80 | ch, pitch, 0] });
  }
  for (const p of pedals) {
    const ch = Math.min(15, Math.max(0, Math.round(p.channel ?? 0)));
    const val = Math.min(127, Math.max(0, Math.round(p.value ?? (p.down ? 127 : 0))));
    events.push({ tick: toTick(p.t), order: 0, bytes: [0xb0 | ch, 64, val] });
  }
  events.sort((a, b) => a.tick - b.tick || a.order - b.order);

  const track = [];
  const nameBytes = Array.from(new TextEncoder().encode(String(trackName || 'KEYTYR Live').slice(0, 64)));
  track.push(0x00, 0xff, 0x03, ...vlq(nameBytes.length), ...nameBytes);
  track.push(0x00, 0xff, 0x51, 0x03, (usPerQuarter >> 16) & 0xff, (usPerQuarter >> 8) & 0xff, usPerQuarter & 0xff);

  let lastTick = 0;
  for (const ev of events) {
    const delta = Math.max(0, ev.tick - lastTick);
    track.push(...vlq(delta), ...ev.bytes);
    lastTick = ev.tick;
  }
  track.push(0x00, 0xff, 0x2f, 0x00);

  const header = [
    0x4d, 0x54, 0x68, 0x64, ...u32be(6),
    ...u16be(0), ...u16be(1), ...u16be(PPQ),
  ];
  const trkChunk = [0x4d, 0x54, 0x72, 0x6b, ...u32be(track.length), ...track];
  return new Uint8Array([...header, ...trkChunk]);
}

function makeTimestampName() {
  const d = new Date();
  const p = (n, k = 2) => String(n).padStart(k, '0');
  return `keytyr-live-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}.mid`;
}

export function createLiveMidiRecorder() {
  let recording = false;
  let startSec = 0;
  let openNotes = new Map();
  let completed = [];
  let pedals = [];
  let lastPedalDown = false;

  const nowRel = () => Math.max(0, performance.now() / 1000 - startSec);

  function start(initialPedalDown = false) {
    recording = true;
    startSec = performance.now() / 1000;
    openNotes = new Map();
    completed = [];
    pedals = [];
    lastPedalDown = Boolean(initialPedalDown);
    if (lastPedalDown) pedals.push({ t: 0, value: 127, channel: 0 });
  }

  function noteOn(sourceId, pitch, velocity = 0.78, channel = 0) {
    if (!recording) return;
    if (openNotes.has(sourceId)) noteOff(sourceId);
    openNotes.set(sourceId, { pitch, velocity, channel, on: nowRel() });
  }

  function noteOff(sourceId) {
    if (!recording) return;
    const open = openNotes.get(sourceId);
    if (!open) return;
    openNotes.delete(sourceId);
    const off = Math.max(open.on + 0.03, nowRel());
    completed.push({ ...open, off });
  }

  function pedal(down, channel = 0) {
    if (!recording) return;
    const next = Boolean(down);
    if (next === lastPedalDown) return;
    lastPedalDown = next;
    pedals.push({ t: nowRel(), value: next ? 127 : 0, channel });
  }

  function stop() {
    if (!recording) return null;
    const stopAt = nowRel();
    recording = false;
    for (const open of openNotes.values()) {
      completed.push({ ...open, off: Math.max(open.on + 0.03, stopAt) });
    }
    openNotes.clear();
    if (!completed.length) return null;

    completed.sort((a, b) => a.on - b.on || a.pitch - b.pitch);
    const trim = Math.max(0, completed[0].on - 0.12);
    const notes = completed.map(n => ({
      pitch: n.pitch,
      velocity: n.velocity,
      channel: n.channel,
      on: Math.max(0, n.on - trim),
      off: Math.max(0.03, n.off - trim),
    }));

    const outPedals = [];
    let activeAtTrim = false;
    for (const p of pedals) {
      if (p.t <= trim) activeAtTrim = p.value >= 64;
      else outPedals.push({ t: p.t - trim, value: p.value, channel: p.channel });
    }
    if (activeAtTrim) outPedals.unshift({ t: 0, value: 127, channel: 0 });

    const durationSec = notes.reduce((m, n) => Math.max(m, n.off), 0);
    const bytes = encodeMidi({ notes, pedals: outPedals });
    const filename = makeTimestampName();
    const blob = new Blob([bytes], { type: 'audio/midi' });
    const file = typeof File === 'function' ? new File([blob], filename, { type: 'audio/midi' }) : blob;
    return {
      bytes, blob, file, filename,
      noteCount: notes.length,
      durationSec,
    };
  }

  function cancel() {
    recording = false;
    openNotes.clear();
    completed = [];
    pedals = [];
    lastPedalDown = false;
  }

  function getStats() {
    return {
      recording,
      elapsedSec: recording ? nowRel() : 0,
      noteCount: completed.length + openNotes.size,
    };
  }

  return {
    start,
    noteOn,
    noteOff,
    pedal,
    stop,
    cancel,
    isRecording: () => recording,
    getStats,
  };
}

// Self-check: valid SMF Format 0 header + MTrk length
{
  const mid = encodeMidi({ notes: [{ pitch: 60, velocity: 0.8, on: 0, off: 0.5 }, { pitch: 64, velocity: 0.75, on: 0.25, off: 0.9 }], pedals: [{ t: 0, down: true }, { t: 0.9, down: false }] });
  const dec = new TextDecoder();
  const trkLen = ((mid[18] << 24) | (mid[19] << 16) | (mid[20] << 8) | mid[21]) >>> 0;
  console.assert(dec.decode(mid.slice(0, 4)) === 'MThd' && dec.decode(mid.slice(14, 18)) === 'MTrk' && trkLen + 22 === mid.length, 'midi-rec: valid SMF Format 0 container');
}
