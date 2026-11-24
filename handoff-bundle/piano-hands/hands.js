// Shared hand logic (2D page and 3D page). Positions are in "white-key widths": the centre of white key i is i + 0.5.
(function (root) {
  const Fing = root.Fingering || require('./fingering.js'), Fg = root.Fingers || require('../finger-sim/solver.js');
  const WHITE = new Set([0, 2, 4, 5, 7, 9, 11]), isWhite = p => WHITE.has(p % 12);
  const whitesBefore = p => { let c = 0; for (let q = 21; q < p; q++) if (isWhite(q)) c++; return c; };
  const keyU = p => isWhite(p) ? whitesBefore(p) + .5 : whitesBefore(p);   // black keys sit on the boundary
  const KXU = [-3.0, -1.7, -.4, .9, 2.2];   // knuckle offsets from the wrist, thumb side first
  const REACH = 3.43;                       // forward distance from knuckle to key, used to aim the fingers

  // Demo piece written in code (no outside material): Alberti bass in the left hand, scale runs in the right.
  function demoSong() {
    const n = [], scale = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81], roots = [48, 43, 45, 41], mins = [4, 4, 3, 4], starts = [0, 4, 5, 3], B = .25;
    for (let bar = 0; bar < 8; bar++) {
      const t0 = bar * 2, r = roots[bar % 4], third = mins[bar % 4];
      [0, 7, third, 7, 0, 7, third, 7].forEach((o, i) => n.push({ t: t0 + i * B, dur: .22, pitch: r + o, vel: .6 }));
      const s = starts[bar % 4], run = Array.from({ length: 8 }, (_, i) => scale[s + i]);
      (bar % 2 ? run.slice().reverse() : run).forEach((p, i) => n.push({ t: t0 + i * B, dur: .22, pitch: p, vel: .8 }));
    }
    [48, 60, 64, 67].forEach(p => n.push({ t: 16, dur: 1.5, pitch: p, vel: .8 }));
    return n;
  }

  class Hand {
    constructor(isLeft, notes) {
      this.left = isLeft; this.s = isLeft ? -1 : 1; this.on = Fing.plan(notes, isLeft);
      this.sm = new Fg.Smoother(16); this.wx = null; this.wv = 0; this.pose = null; this.act = [null, null, null, null, null];
      this.contact = [null, null, null, null, null];
      this.anchor = this.on.map(o => { const ns = o.notes.filter(n => n.finger); return ns.length ? ns.reduce((a, n) => a + keyU(n.pitch) - this.s * KXU[n.finger - 1], 0) / ns.length : null; });
      for (let i = 0; i < this.anchor.length; i++) if (this.anchor[i] === null) this.anchor[i] = this.anchor[i - 1] ?? 0;
      this.fing = [[], [], [], [], []];
      this.on.forEach(o => o.notes.forEach(n => { if (n.finger) this.fing[n.finger - 1].push({ t: n.t, end: n.t + Math.max(n.dur, .1), pitch: n.pitch }); }));
    }
    target(now) { // where the wrist should be: over the next notes, starting to move a little before they arrive
      const o = this.on; if (!o.length) return this.wx ?? 26;
      const i = o.findIndex(x => x.t > now - .06); if (i < 0) return this.anchor[o.length - 1]; if (i === 0) return this.anchor[0];
      const hold = Math.min(.18, .4 * (o[i].t - o[i - 1].t));
      return now >= o[i - 1].t + hold ? this.anchor[i] : this.anchor[i - 1];
    }
    update(now, dt) {
      const T = this.target(now); if (this.wx === null) this.wx = T;
      const w = 14, a = w * w * (T - this.wx) - 2 * w * this.wv; this.wv += a * dt; this.wx += this.wv * dt;
      const press = [], side = [];
      for (let f = 0; f < 5; f++) {
        const ns = this.fing[f], cur = ns.find(n => n.t <= now && now < n.end), next = ns.findIndex(n => n.t > now);
        const nxt = ns[next], last = ns[(next < 0 ? ns.length : next) - 1], soon = nxt && nxt.t - now < .3;
        const n = cur || (soon ? nxt : null);
        this.contact[f] = cur || (soon && nxt.t - now < .18 ? nxt : last && now < last.end + .085 ? last : null);
        press.push(cur ? (Fing.isBlack(cur.pitch) ? .05 : .45) : nxt && nxt.t - now < .18 ? 0 : .2);
        this.act[f] = cur ? cur.pitch : null;
        if (n) side.push(Math.atan2(this.s * (keyU(n.pitch) - this.wx) - KXU[f], REACH) * 180 / Math.PI); else side.push(Fg.REST[f]);
      }
      this.pose = this.sm.step(Fg.solve(press, side), dt); this.press = press;
    }
  }
  const api = { demoSong, Hand, keyU, isWhite, KXU, REACH };
  if (typeof module !== 'undefined') module.exports = api; else root.Hands = api;
})(this);
