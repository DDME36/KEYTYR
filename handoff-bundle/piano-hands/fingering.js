// Hand split + fingering. Finger 1 = thumb .. 5 = pinky for both hands.
// Picks the lowest-effort fingers for the whole phrase (Viterbi), not note by note.
(function (root) {
  const SPAN = { 12: 5, 13: 8, 14: 10, 15: 12, 23: 4, 24: 6, 25: 9, 34: 3, 35: 5, 45: 3 }; // comfortable reach in semitones
  const OFF = [0, 2, 4, 5.5, 7];            // where each finger sits relative to the thumb, in semitones
  const BLACK = new Set([1, 3, 6, 8, 10]);
  const isBlack = p => BLACK.has(((p % 12) + 12) % 12);

  function groupOnsets(notes, isLeft) {
    const m = isLeft ? -1 : 1, out = [];
    for (const n of [...notes].sort((a, b) => a.t - b.t)) {
      const g = out[out.length - 1];
      const item = { ...n, hp: m * n.pitch }; // hp = pitch in "hand order": thumb side first, for both hands
      if (g && n.t - g.t < 0.035) g.notes.push(item); else out.push({ t: n.t, notes: [item] });
    }
    out.forEach(g => g.notes.sort((a, b) => a.hp - b.hp));
    return out;
  }
  function combos(k, from = 1) { if (k === 0) return [[]]; const r = []; for (let f = from; f <= 5 - k + 1; f++) for (const c of combos(k - 1, f + 1)) r.push([f, ...c]); return r; }
  const top = (g, f) => ({ p: g.notes[g.k - 1].hp, f: f[g.k - 1] });

  function own(g, f) { // effort of one note or chord with these fingers
    let c = 0;
    for (let i = 0; i < g.k - 1; i++) {
      const d = g.notes[i + 1].hp - g.notes[i].hp, max = SPAN[f[i] * 10 + f[i + 1]], min = f[i + 1] - f[i];
      c += 3 * Math.max(0, d - max) + 2 * Math.max(0, min - d) + 0.3 * Math.abs(d - (OFF[f[i + 1] - 1] - OFF[f[i] - 1])); // last term: prefer a natural spread
    }
    for (let i = 0; i < g.k; i++) { if (isBlack(g.notes[i].pitch)) c += f[i] === 1 ? 1.5 : f[i] === 5 ? 0.8 : 0; if (f[i] === 4) c += 0.5; if (f[i] === 5) c += 0.3; }
    return c;
  }
  const pos = (g, f) => g.notes.slice(0, g.k).reduce((s, n, i) => s + n.hp - OFF[f[i] - 1], 0) / g.k;
  function trans(a, fa, b, fb) { // effort of moving from one onset to the next
    const gap = b.t - a.t; let c = 0.5 * Math.abs(pos(b, fb) - pos(a, fa)) * Math.min(1.2, Math.max(0.2, 1.2 - gap));
    const x = top(a, fa), y = top(b, fb), d = y.p - x.p;
    if (d === 0) return c + (x.f === y.f ? 0.3 : 1);
    if ((d > 0 && y.f > x.f) || (d < 0 && y.f < x.f)) return c + 2.5 * Math.max(0, Math.abs(d) - SPAN[Math.min(x.f, y.f) * 10 + Math.max(x.f, y.f)]);
    if (x.f === y.f) return c + (Math.abs(d) > 2 ? 3 : 1.5);
    if (d > 0) return c + (y.f === 1 ? (x.f === 2 ? 3 : 2) : 8);   // going out: the thumb passes under
    return c + (x.f === 1 && y.f >= 3 ? 2.5 : 8);                    // coming back: a finger passes over the thumb
  }
  function plan(notes, isLeft) {
    const on = groupOnsets(notes, isLeft);
    on.forEach(g => { g.k = Math.min(5, g.notes.length); g.opts = combos(g.k); });
    let prev = null;
    for (const g of on) {
      g.dp = g.opts.map(f => {
        let best = prev ? Infinity : 0, from = -1;
        if (prev) prev.dp.forEach((q, i) => { const v = q.cost + trans(prev, prev.opts[i], g, f); if (v < best) { best = v; from = i; } });
        return { cost: best + own(g, f), from };
      });
      prev = g;
    }
    let j = 0;
    for (let i = on.length - 1; i >= 0; i--) {
      const g = on[i]; if (i === on.length - 1) j = g.dp.reduce((b, q, k) => q.cost < g.dp[b].cost ? k : b, 0);
      const f = g.opts[j]; g.notes.forEach((n, idx) => n.finger = idx < g.k ? f[idx] : 0); g.fingers = f; j = g.dp[j].from;
    }
    return on;
  }
  // total effort of a given fingering, one finger per single-note onset (used by the tests)
  function cost(notes, isLeft, fingers) {
    const on = groupOnsets(notes, isLeft); on.forEach(g => g.k = 1); let c = 0;
    on.forEach((g, i) => { const f = [fingers[i]]; c += own(g, f); if (i) c += trans(on[i - 1], [fingers[i - 1]], g, f); });
    return c;
  }
  // simple split: notes at or above `split` go to the right hand
  function splitHands(notes, split = 60) { return { right: notes.filter(n => n.pitch >= split), left: notes.filter(n => n.pitch < split) }; }
  function splitPlayableHands(notes) {
    const result = { left: [], right: [] };
    const onsets = groupOnsets(notes.map(source => ({ ...source, source })), false);
    for (const { notes: chord } of onsets) {
      const usual = chord.filter(n => n.pitch < 60).length;
      const excess = (lo, hi) => hi - lo < 2 ? 0 : Math.max(0, chord[hi - 1].pitch - chord[lo].pitch - 12) + 3 * Math.max(0, hi - lo - 5);
      const score = split => 4 * (excess(0, split) + excess(split, chord.length)) + Math.abs(split - usual);
      let split = usual, best = score(usual);
      if (best > 0) for (let i = 0; i <= chord.length; i++) {
        if (chord[i - 1]?.pitch === chord[i]?.pitch) continue;
        const cost = score(i);
        if (cost < best) { split = i; best = cost; }
      }
      chord.forEach((note, i) => result[i < split ? 'left' : 'right'].push(note.source));
    }
    return result;
  }
  const api = { plan, cost, splitHands, splitPlayableHands, isBlack, OFF };
  if (typeof module !== 'undefined') module.exports = api; else root.Fingering = api;
})(this);
