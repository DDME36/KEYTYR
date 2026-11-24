const F = require('./solver.js'); const assert = require('assert');
let seed = 1; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const N = 600, raw = [], sm = [], S = new F.Smoother();
for (let f = 0; f < N; f++) {
  const press = [0, 0, 0, 0.5 + 0.5 * Math.sin(2 * Math.PI * f / 60) + (rnd() - .5) * .3, 0];
  const r = F.solve(press, [-40, -12, -11, -10, -9]); raw.push(r); sm.push(S.step(r, 1 / 60));
}
const jerk = s => { let j = 0; for (let f = 2; f < N; f++) for (let i = 0; i < 5; i++) j += Math.abs(s[f][i].pip - 2 * s[f-1][i].pip + s[f-2][i].pip); return j; };
assert(jerk(sm) < 0.25 * jerk(raw), 'smoothing must cut jitter');
for (const fr of [...raw, ...sm]) { for (let i = 1; i < 4; i++) assert(fr[i+1].side - fr[i].side >= 4 - 1e-6, 'overlap'); fr.forEach(p => assert(p.pip >= 0 && p.pip <= 110.01 && p.dip <= 80.01 && p.mcp <= 90.01)); }
const s1 = F.solve([0,0,0,1,0], F.REST); assert(s1[2].pip > 10 && s1[4].pip > 10 && s1[1].pip <= s1[2].pip);
const off = F.solve([0,0,0,1,0], F.REST, { coupling: false }); assert(off[2].pip < s1[2].pip, 'coupling toggle');
console.log('ok', Math.round(jerk(raw)), '->', Math.round(jerk(sm)));
