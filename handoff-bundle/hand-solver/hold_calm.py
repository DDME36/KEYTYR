"""Hands stay still while they hold keys.

User, 2026-11-20: "ไม่สั่นเวลากดค้าง ดูนิ่งแต่ดีงี้" (no shaking while holding; still but alive). Measured on Boyd while keys
are held, above 4 Hz: wrist position 1.34 mm and wrist flexion 0.29-0.39 deg (gpu3: 1.0 mm, 0.12 deg); finger joints 0.98 deg
(gpu3 0.61). The shake comes from the arm and wrist; the held fingers then wobble to keep their pads on the keys.

So: inside the moments a hand holds keys (and none of its fingers is striking or letting go), the arm and wrist (values
0-7) are smoothed to slower than about 2.3 Hz, and every holding finger is re-aimed (abduction, knuckle and middle joint,
last joint coupled as before) so its anchored skin point stays exactly where it was. Free fingers simply ride along.
A frame whose fingers cannot be put back within PAD_TOL_M keeps a smaller share of the edit.
"""
import numpy as np
from scipy.ndimage import gaussian_filter1d

SMOOTH_S = 0.07            # arm and wrist keep only motion slower than about 2.3 Hz while holding
GUARD_S = 0.04             # stay this far from any strike or release of the same hand
PAD_TOL_M = 0.0003         # held skin points must end within 0.3 mm of where they were


def _pad(fk, d, v):
    return fk['p'][d, 2] + fk['R'][d, 2] @ v


def _reaim(solver, pose, d, v, target, iters=4):
    """Adjust finger d's abduction, knuckle and middle joint (last joint keeps its ratio) so skin point v reaches target."""
    ia, i0, i1, i2 = 8 + d, 13 + 3 * d, 14 + 3 * d, 15 + 3 * d
    ratio = pose[i2] / pose[i1] if abs(pose[i1]) > 1e-4 else 0.0
    idx = [ia, i0, i1]
    for _ in range(iters):
        p = _pad(solver.h.fk(pose), d, v)
        err = target - p
        if np.linalg.norm(err) < 2e-5:
            break
        J = np.zeros((3, 3))
        for k, j in enumerate(idx):
            q = pose.copy(); q[j] += 1e-3
            if j == i1:
                q[i2] = q[i1] * ratio
            J[:, k] = (_pad(solver.h.fk(q), d, v) - p) / 1e-3
        step = np.linalg.lstsq(J.T @ J + 1e-6 * np.eye(3), J.T @ err, rcond=None)[0]
        for k, j in enumerate(idx):
            pose[j] = np.clip(pose[j] + step[k], solver.lo[j], solver.hi[j])
        pose[i2] = np.clip(pose[i1] * ratio, solver.lo[i2], solver.hi[i2])
    return float(np.linalg.norm(target - _pad(solver.h.fk(pose), d, v)))


def calm_holds(m, poses, solvers, sch):
    """Edit poses in place. -> dict of counts."""
    dt, times = m['step'], sch.times
    stats = {'frames': 0, 'reduced': 0, 'kept': 0}
    for side, x in poses.items():
        solver = solvers[side]
        anchors = m['hands'][side]['solveInfo'].get('anchors', {})
        C = [c for c in m['contacts'] if c['hand'] == side]
        n = len(times)
        holding = [[] for _ in range(n)]
        guard = np.zeros(n, bool)
        for c in C:
            p = c['phases']
            a, b = times.searchsorted(p['hold'])
            for i in range(a, b):
                holding[i].append(c)
            for t0, t1 in ((p['press'][0], p['hold'][0]), (p['hold'][1], p['release'][1])):   # the strike and the let-go
                g0, g1 = times.searchsorted([t0 - GUARD_S, t1 + GUARD_S])
                guard[g0:g1] = True
        ok = np.array([bool(h) and all(c['noteId'] in anchors for c in h) for h in holding]) & ~guard
        w = gaussian_filter1d(ok.astype(float), 0.03 / dt) * ok          # eases in and out of each calm stretch
        smooth = gaussian_filter1d(x[:, :8], SMOOTH_S / dt, axis=0, mode='nearest')
        for i in np.flatnonzero(w > 1e-3):
            base = x[i].copy()
            held = [(c['finger'] - 1, solver.tips[c['finger'] - 1][anchors[c['noteId']][0]]) for c in holding[i]]
            fk0 = solver.h.fk(base)
            targets = [_pad(fk0, d, v) for d, v in held]
            for share in (1.0, 0.5, 0.25):
                pose = base.copy()
                pose[:8] += share * w[i] * (smooth[i] - base[:8])
                if max((_reaim(solver, pose, d, v, tg) for (d, v), tg in zip(held, targets)), default=0.0) <= PAD_TOL_M:
                    x[i] = pose
                    stats['frames'] += 1
                    stats['reduced'] += share < 1.0
                    break
            else:
                stats['kept'] += 1
    return stats
