// Stereo room response for live sample playback. The dry signal carries the hammer attack.
export function createPianoRoom(context) {
  const input = context.createGain();
  const dry = context.createGain();
  const wet = context.createGain();
  wet.gain.value = 0;
  const convolver = context.createConvolver();
  const damp = context.createBiquadFilter();
  damp.type = 'lowpass';
  damp.frequency.value = 4800;
  damp.Q.value = .2;
  const sampleRate = context.sampleRate;
  const duration = 1.85;
  const impulse = context.createBuffer(2, Math.round(duration * sampleRate), sampleRate);

  for (let channel = 0; channel < 2; channel++) {
    const data = impulse.getChannelData(channel);
    let seed = channel + 1;
    let blurred = 0;
    for (let i = Math.round(.019 * sampleRate); i < data.length; i++) {
      const t = i / sampleRate;
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const noise = seed / 2147483648 - 1;
      blurred += (.56 - .46 * t / duration) * (noise - blurred);
      const buildup = Math.min((t - .018) / .045, 1);
      data[i] = blurred * buildup * Math.exp(-3.8 * t) * (1 - t / duration) ** 2;
    }
    const reflections = channel ? [[.024,.64],[.045,-.37],[.069,.26]] : [[.020,.62],[.037,-.40],[.061,.29]];
    for (const [seconds, amplitude] of reflections) data[Math.round(seconds * sampleRate)] += amplitude;
  }
  convolver.buffer = impulse;
  // tone (dark <-> bright) before the split, and one output that also feeds video recording (KEYTYR, 2026-11-21)
  const tone = context.createBiquadFilter();
  tone.type = 'highshelf';
  tone.frequency.value = 2400;
  const output = context.createGain();
  input.connect(tone);
  tone.connect(dry).connect(output);
  tone.connect(damp).connect(convolver).connect(wet).connect(output);
  output.connect(context.destination);

  return {
    input,
    output,
    // -1 dark (soft, muted highs) .. 0 natural .. 1 bright (open, clear highs)
    setTone(amount) {
      const v = Math.max(-1, Math.min(1, amount));
      tone.gain.setTargetAtTime(v < 0 ? v * 12 : v * 6, context.currentTime, .03);
    },
    setVolume(amount) {
      output.gain.setTargetAtTime(Math.max(0, Math.min(1.5, amount)), context.currentTime, .03);
    },
    setMix(amount) {
      const mix = Math.max(0, Math.min(1, amount));
      const now = context.currentTime;
      dry.gain.setTargetAtTime(1 - mix * .25, now, .02);
      wet.gain.setTargetAtTime(mix * .9, now, .02);
    },
  };
}
