"""Self-check for hold_calm on a real take: every edited frame keeps each held skin point within PAD_TOL_M.
  python test_hold_calm.py [fixture]      (default r3-titanic-v7d-hold-steady)
"""
import json
from pathlib import Path
import runpy
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE.parents[1] / 'tasks/trial-finger-anatomy.py'))
import hold_calm as hc  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else 'r3-titanic-v7d-hold-steady'
m = json.loads((HERE / 'runs-generator/out-hthesia' / f'{name}.motion.json').read_bytes())
kb = T['Keyboard']()
hands = T['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-', 1)[1])[0]
sch = T['BakedSchedule'](m)
hs = {s: T['HandSolver'](h, kb, sch, T['load_overlay'](hands)) for s, h in hands.items()}
poses = {s: np.asarray(h['dofs'], float) for s, h in m['hands'].items()}
before = {s: p.copy() for s, p in poses.items()}
stats = hc.calm_holds(m, poses, hs, sch)
assert stats['frames'] > 0, stats
worst = 0.0
for s, x in poses.items():
    anchors = m['hands'][s]['solveInfo']['anchors']
    for i in np.flatnonzero(np.any(x != before[s], axis=1)):
        t = sch.times[i]
        for c in m['contacts']:
            if c['hand'] == s and c['phases']['hold'][0] <= t < c['phases']['hold'][1] and c['noteId'] in anchors:
                d, v = c['finger'] - 1, hs[s].tips[c['finger'] - 1][anchors[c['noteId']][0]]
                worst = max(worst, float(np.linalg.norm(hc._pad(hs[s].h.fk(x[i]), d, v) - hc._pad(hs[s].h.fk(before[s][i]), d, v))))
assert worst <= hc.PAD_TOL_M + 1e-6, worst
print(f'hold_calm ok: {stats}, worst held-pad move {worst * 1000:.3f} mm')
