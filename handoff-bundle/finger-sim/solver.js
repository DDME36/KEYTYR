// Port of UnityFingers/FingerSolver.cs. Fingers: 0 thumb .. 4 pinky. Degrees.
(function (root) {
  const REST = [-40, -12, 0, 12, 26], SMIN = [-60, -22, -10, 2, 14], SMAX = [-25, -2, 10, 22, 40];
  const MIN_GAP = 4, DIP = 2 / 3;
  const C = [[0,0,0,0,0],[0,0,.15,0,0],[0,.12,0,.25,0],[0,0,.30,0,.20],[0,0,0,.25,0]];
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function space(p) {
    for (let pass = 0; pass < 8; pass++) for (let i = 1; i < 4; i++) {
      const gap = p[i + 1].side - p[i].side; if (gap >= MIN_GAP) continue;
      const push = (MIN_GAP - gap) / 2;
      p[i].side = clamp(p[i].side - push, SMIN[i], SMAX[i]); p[i + 1].side = clamp(p[i + 1].side + push, SMIN[i + 1], SMAX[i + 1]);
    }
    return p;
  }
  // opts: {coupling:true, spacing:true}
  function solve(press, side, opts = {}) {
    const o = { coupling: true, spacing: true, ...opts };
    const out = [];
    for (let i = 0; i < 5; i++) {
      let e = press[i];
      if (o.coupling) for (let j = 0; j < 5; j++) e = Math.max(e, C[i][j] * press[j]);
      const pip = clamp(10 + 80 * e, 0, 110);
      out.push({ mcp: clamp(-5 + 55 * e, -10, 90), pip, dip: clamp(pip * DIP, 0, 80), side: clamp(side[i], SMIN[i], SMAX[i]) });
    }
    return o.spacing ? space(out) : out;
  }
  class Smoother {
    constructor(omega = 18, vmax = 900) { this.w = omega; this.vmax = vmax; this.x = null; this.v = new Array(20).fill(0); }
    step(target, dt, spacing = true) {
      const t = []; target.forEach(p => t.push(p.mcp, p.pip, p.dip, p.side));
      if (!this.x) this.x = t.slice();
      for (let n = 0; n < 20; n++) {
        const a = this.w * this.w * (t[n] - this.x[n]) - 2 * this.w * this.v[n];
        this.v[n] = clamp(this.v[n] + a * dt, -this.vmax, this.vmax); this.x[n] += this.v[n] * dt;
      }
      const out = []; for (let i = 0; i < 5; i++) out.push({ mcp: this.x[4*i], pip: this.x[4*i+1], dip: this.x[4*i+2], side: this.x[4*i+3] });
      return spacing ? space(out) : out;
    }
  }
  const api = { REST, solve, space, Smoother, MIN_GAP };
  if (typeof module !== 'undefined') module.exports = api; else root.Fingers = api;
})(this);
