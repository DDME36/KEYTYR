// Live piano input: Web MIDI access, the list of connected keyboards, and the one the user picked (or all of them).
// Notes and the sustain pedal go out through callbacks; sound and pictures are the app's job.
const NAME_KEY = 'keytyr.midiInput';

export function createLiveInput({ onNoteOn, onNoteOff, onPedal, onDevices }) {
  let access = null;
  let chosen = 'all';
  try { chosen = localStorage.getItem(NAME_KEY) || 'all'; } catch {}
  const held = new Map();     // `${port}/${channel}/${pitch}` -> note
  const pedals = new Map();   // `${port}/${channel}` -> down

  const supported = () => typeof navigator.requestMIDIAccess === 'function';
  const inputs = () => access ? [...access.inputs.values()].filter(i => i.state !== 'disconnected') : [];
  const listening = input => chosen === 'all' || input.name === chosen;

  function release(id) {
    const note = held.get(id);
    if (!note) return;
    held.delete(id);
    onNoteOff?.(id, note, [...held.values()].some(n => n.pitch === note.pitch));
  }
  function setPedal(port, channel, down) {
    const id = port + '/' + channel;
    if (down) pedals.set(id, channel); else pedals.delete(id);
    onPedal?.(channel, [...pedals.values()].includes(channel), pedals.size > 0);
  }
  function message(input, ev) {
    if (!listening(input)) return;
    const [status, d1, d2] = ev.data;
    const cmd = status & 0xf0, channel = status & 15;
    const id = input.id + '/' + channel + '/' + d1;
    if (cmd === 0x90 && d2 > 0) {
      if (d1 < 21 || d1 > 108) return;
      if (held.has(id)) release(id);
      const note = { pitch: d1, channel, vel: Math.min(1, d2 / 127), port: input.id };
      held.set(id, note);
      onNoteOn?.(id, note);
    } else if (cmd === 0x80 || (cmd === 0x90 && d2 === 0)) release(id);
    else if (cmd === 0xb0 && d1 === 64) setPedal(input.id, channel, d2 >= 64);
  }
  function bind() {
    const live = inputs();
    for (const input of live) input.onmidimessage = ev => message(input, ev);
    // a keyboard that was unplugged or deselected lets go of its keys and pedal
    const keep = port => live.some(i => i.id === port && listening(i));
    for (const [id, note] of held) if (!keep(note.port)) release(id);
    for (const id of [...pedals.keys()]) { const [port, ch] = id.split('/'); if (!keep(port)) setPedal(port, +ch, false); }
    onDevices?.(live.map(i => ({ id: i.id, name: i.name || 'MIDI device', manufacturer: i.manufacturer || '' })), chosen);
  }

  return {
    supported,
    async connect() {
      if (!supported()) throw Error('no-web-midi');
      access ??= await navigator.requestMIDIAccess();
      access.onstatechange = bind;
      bind();
      return inputs().length;
    },
    select(name) {
      chosen = name || 'all';
      try { localStorage.setItem(NAME_KEY, chosen); } catch {}
      bind();
    },
    get chosen() { return chosen; },
    get connected() { return inputs().some(listening); },
    deviceNames: () => inputs().filter(listening).map(i => i.name || 'MIDI device'),
  };
}

const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
export const noteName = pitch => NAMES[pitch % 12] + (Math.floor(pitch / 12) - 1);
