const assert = require('assert'), { parseMidi, parseMidiPerformance } = require('./midi.js'), F = require('./fingering.js');
// MIDI: one track, tempo 120 bpm, division 480; C4 for one beat then D4 for one beat
const bytes = [0x4d,0x54,0x68,0x64,0,0,0,6,0,1,0,1,0x01,0xE0, 0x4d,0x54,0x72,0x6b,0,0,0,0x1b,
  0,0xFF,0x51,3,0x07,0xA1,0x20, 0,0x90,60,100, 0x83,0x60,0x80,60,0, 0,0x90,62,90, 0x83,0x60,0x80,62,0, 0,0xFF,0x2F,0];
const n = parseMidi(Uint8Array.from(bytes));
assert.strictEqual(n.length, 2); assert(Math.abs(n[0].dur - 0.5) < 1e-9 && Math.abs(n[1].t - 0.5) < 1e-9, 'tempo/timing');
assert.throws(() => parseMidi(Uint8Array.from([1, 2, 3])), /Not a MIDI|cut short/);
assert.throws(() => parseMidi(Uint8Array.from(bytes.slice(0, 30))), /cut short/);
const sysex = [0,0xF0,3,0x7D,1,0xF7];
const withSysex = [...bytes.slice(0, 22), ...sysex, ...bytes.slice(22)];
withSysex[21] += sysex.length;
assert.deepStrictEqual(parseMidi(Uint8Array.from(withSysex)), n);
const sustainTrack = [0,0xB0,64,127, 0,0x90,60,100, 0,0x91,64,100,
  0x83,0x60,0x80,60,0, 0,0x81,64,0, 0x83,0x60,0xB0,64,0, 0,0xFF,0x2F,0];
const sustainMidi = Uint8Array.from([...bytes.slice(0, 22), ...sustainTrack]);
sustainMidi[21] = sustainTrack.length;
const sustained = parseMidiPerformance(sustainMidi);
assert.deepStrictEqual(sustained.pedals, [{ t: 0, channel: 0, down: true }, { t: 1, channel: 0, down: false }]);
assert.deepStrictEqual(sustained.notes.map(n => [n.dur, n.soundEnd]), [[.5, 1], [.5, .5]]);
assert.deepStrictEqual(parseMidi(sustainMidi).map(n => n.dur), [.5, .5]);
// Fingering: the planned cost must not be worse than the textbook fingerings
const run = ps => ps.map((p, i) => ({ t: i * .25, dur: .2, pitch: p, vel: .8 }));
const rh = run([60, 62, 64, 65, 67, 69, 71, 72]), got = F.plan(rh, false).map(g => g.fingers[0]);
assert(F.cost(rh, false, got) <= F.cost(rh, false, [1,2,3,1,2,3,4,5]) + 1e-9, 'RH scale ' + got);
const lh = run([48, 50, 52, 53, 55, 57, 59, 60]), gl = F.plan(lh, true).map(g => g.fingers[0]);
assert(F.cost(lh, true, gl) <= F.cost(lh, true, [5,4,3,2,1,3,2,1]) + 1e-9, 'LH scale ' + gl);
for (const f of [...got, ...gl]) assert(f >= 1 && f <= 5);
const chord = F.plan([60, 64, 67].map(p => ({ t: 0, dur: 1, pitch: p, vel: 1 })), false)[0].fingers;
assert(chord.join('') === '135', 'triad uses 1-3-5, got ' + chord);
assert(chord.length === 3 && chord[0] < chord[1] && chord[1] < chord[2], 'chord fingers rise with pitch');
const wide = [43, 59, 62, 67].map(pitch => ({ t: 0, dur: .5, pitch, vel: .8 }));
const playable = F.splitPlayableHands(wide);
assert.deepStrictEqual(playable.left.map(n => n.pitch), [43]);
assert.deepStrictEqual(playable.right.map(n => n.pitch), [59, 62, 67]);
console.log('ok RH', got.join(''), 'LH', gl.join(''), 'chord', chord.join(''));

// shared hand logic: wrist and finger values stay finite and fingers lift/press over a whole song
const H = require('./hands.js'), song = H.demoSong(), sp = F.splitHands(song), hs = [new H.Hand(true, sp.left), new H.Hand(false, sp.right)];
assert(song.every(n => Number.isInteger(n.pitch) && n.pitch >= 21 && n.pitch <= 108));
let pressed = 0;
for (let t = 0; t < 17; t += 1 / 60) for (const h of hs) { h.update(t, 1 / 60); assert(Number.isFinite(h.wx) && h.pose.every(p => [p.mcp, p.pip, p.dip, p.side].every(Number.isFinite))); if (h.act.some(a => a !== null)) pressed++; }
assert(pressed > 300, 'fingers press during the song'); assert(hs[1].wx > hs[0].wx, 'right hand sits right of the left hand');
const contact = new H.Hand(false, [{ t: 1, dur: .2, pitch: 64, vel: .8 }]);
const contactFinger = contact.on[0].notes[0].finger - 1;
for (const [t, expected] of [[.8, null], [.9, 64], [1.1, 64], [1.24, 64], [1.3, null]]) {
  contact.update(t, 1 / 60);
  assert.strictEqual(contact.contact[contactFinger]?.pitch ?? null, expected);
}
console.log('ok hands');
