// Minimal Standard MIDI File reader -> [{t, dur, pitch, vel, track}] in seconds, sorted by t.
(function (root) {
  function parseMidiPerformance(b) {
    let p = 0;
    const u8 = () => { if (p >= b.length) throw new Error('MIDI file is cut short'); return b[p++]; };
    const u16 = () => (u8() << 8) | u8(), u32 = () => u16() * 65536 + u16();
    const str = n => { let s = ''; for (let i = 0; i < n; i++) s += String.fromCharCode(u8()); return s; };
    if (str(4) !== 'MThd') throw new Error('Not a MIDI file');
    const hl = u32(), format = u16(), ntrk = u16(), div = u16();
    if (hl < 6 || !div) throw new Error('Bad MIDI header');
    if (format > 1) throw new Error('Only MIDI formats 0 and 1 are supported');
    p += hl - 6;
    if (div & 0x8000) throw new Error('SMPTE timing is not supported');
    const raw = [], controls = [], tempos = [{ tick: 0, us: 500000 }];
    let endTick = 0;
    for (let tr = 0; tr < ntrk; tr++) {
      if (str(4) !== 'MTrk') throw new Error('Bad track header');
      const end = u32() + p; let tick = 0, status = 0; const open = {};
      const vlq = () => { let v = 0, c; do { c = u8(); v = (v << 7) | (c & 127); } while (c & 128); return v; };
      while (p < end) {
        tick += vlq();
        if (p >= b.length) throw new Error('MIDI file is cut short');
        const s = b[p];
        if (s & 128) { status = s; p++; } else if (!status) throw new Error('Bad running status');
        if (status === 0xFF) { const type = u8(), len = vlq(); if (type === 0x51 && len === 3) tempos.push({ tick, us: (u8() << 16) | (u8() << 8) | u8() }); else p += len; }
        else if (status === 0xF0 || status === 0xF7) { const len = vlq(); p += len; }
        else {
          const hi = status & 0xF0, a = u8(), v = (hi === 0xC0 || hi === 0xD0) ? 0 : u8();
          const channel = status & 15, key = channel * 128 + a;
          if (hi === 0x90 && v > 0) (open[key] = open[key] || []).push({ tick, vel: v });
          else if (hi === 0x80 || (hi === 0x90 && v === 0)) { const o = open[key] && open[key].shift(); if (o) raw.push({ s: o.tick, e: tick, pitch: a, vel: o.vel, track: tr, channel }); }
          else if (hi === 0xB0 && a === 64) controls.push({ tick, channel, down: v >= 64 });
        }
      }
      p = end;
      endTick = Math.max(endTick, tick);
    }
    tempos.sort((x, y) => x.tick - y.tick);
    const sec = tick => { let t = 0, last = 0, us = 500000; for (const m of tempos) { if (m.tick >= tick) break; t += (m.tick - last) * us / 1e6 / div; last = m.tick; us = m.us; } return t + (tick - last) * us / 1e6 / div; };
    const pedals = [], held = new Map(), spans = Array.from({ length: 16 }, () => []);
    controls.sort((a, b) => a.tick - b.tick);
    for (const { tick, channel, down } of controls) {
      if (down === held.has(channel)) continue;
      pedals.push({ t: sec(tick), channel, down });
      if (down) held.set(channel, tick);
      else { spans[channel].push([held.get(channel), tick]); held.delete(channel); }
    }
    for (const [channel, start] of held) {
      spans[channel].push([start, endTick]);
      pedals.push({ t: sec(endTick), channel, down: false });
    }
    const notes = raw.map(n => {
      const t = sec(n.s), end = sec(n.e);
      const sustain = spans[n.channel].find(([down, up]) => down <= n.e && n.e < up);
      return { t, dur: end - t, pitch: n.pitch, vel: n.vel / 127, track: n.track, channel: n.channel, soundEnd: sustain ? sec(sustain[1]) : end };
    }).sort((x, y) => x.t - y.t || x.pitch - y.pitch);
    return { notes, pedals };
  }
  const parseMidi = b => parseMidiPerformance(b).notes.map(({ soundEnd, channel, ...note }) => note);
  const api = { parseMidi, parseMidiPerformance };
  if (typeof module !== 'undefined') module.exports = api; else root.Midi = api;
})(this);
