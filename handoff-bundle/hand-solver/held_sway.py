"""Damp lateral wrist chatter only inside an established, stationary grip."""
import numpy as np
from scipy.ndimage import gaussian_filter1d


def quiet_grips(contacts, times):
    held = [[] for _ in times]
    blocked = np.zeros(len(times), dtype=bool)
    for c in contacts:
        phase = c['phases']
        on, off = phase['hold']
        a, b, d, e = times.searchsorted([phase['approach'][0], on + .075, off - .075, phase['release'][1]])
        blocked[a:b] = True
        blocked[max(a, d):e+1] = True
        for i in range(b, d):
            held[i].append(c)
    quiet = np.array([bool(notes) for notes in held]) & ~blocked
    for a, b in np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2):
        if b-a >= 7:
            yield a, b, held[a]


def damp_held_sway(m, poses, solvers, sch, kb):
    dt = m['step']
    results = []
    for side, x in poses.items():
        solver = solvers[side]
        peer = 'R' if side == 'L' else 'L'
        other = solvers[peer]
        anchors = m['hands'][side]['solveInfo']['anchors']
        contacts = [c for c in m['contacts'] if c['hand'] == side]
        for a, b, grip in quiet_grips(contacts, sch.times):
            if any(c['noteId'] not in anchors for c in grip):
                continue
            raw = x[a:b, 0]
            n = len(raw)
            fade = np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) * dt / .09, 0., 1.)
            fade = fade**2 * (3 - 2*fade)
            shift = np.clip(gaussian_filter1d(raw, .035/dt, mode='nearest') - raw, -.0015, .0015) * fade
            if np.max(np.abs(shift)) < .00012:
                continue
            # A root translation moves every pad by exactly dx. Key hinges rotate around X.
            held = []
            for c in grip:
                digit = c['finger'] - 1
                vertex, local = anchors[c['noteId']]
                key = int(c['keyId'][3:]) - 21
                _, origin = kb.frame(key, 0.)
                held.append((digit, solver.tips[digit][vertex], origin[0] + local[0]))
            errors = []
            for pose in x[a:b]:
                fk = solver.h.fk(pose)
                errors.append([fk['p'][d, 2, 0] + fk['R'][d, 2, 0] @ pad - target for d, pad, target in held])
            errors = np.asarray(errors)
            # Bound the whole interval with one gain so individual frames cannot introduce new kinks.
            with_delta = np.abs(errors) + .00005
            limits = np.where(shift[:, None] >= 0, with_delta - errors, with_delta + errors)
            gain = min(1., (limits / np.maximum(abs(shift[:, None]), 1e-12)).min())
            shift *= gain
            if np.max(abs(shift)) < .0001:
                continue
            def acceleration(track):
                return np.diff(track, n=2) / dt**2
            old = acceleration(raw)
            new = acceleration(raw + shift)
            if np.linalg.norm(new) >= .96*np.linalg.norm(old) or max(abs(new)) > max(abs(old)):
                continue
            active = {int(c['keyId'][3:])-21 for c in grip}
            # Check both frame centres and the swept midpoints against the other hand, case and unplayed keys.
            safe = True
            for j in range(2*n-1):
                i, half = divmod(j, 2)
                k = min(i+half, n-1)
                dx = (shift[i] + shift[k]) * .5
                if abs(dx) <= .00005:
                    continue
                _, _, pads, spheres = solver.geometry((x[a+i]+x[a+k])*.5)
                pts = np.vstack((spheres, pads))
                rad = np.r_[solver.sph_r, np.zeros(len(pads))]
                offset = np.array([dx, 0., 0.])
                near = kb.near(min(pts[:,0]-rad)-abs(dx), max(pts[:,0]+rad)+abs(dx))
                keys = np.array([q for q in near if q not in active], dtype=int)
                time = (sch.times[a+i] + sch.times[a+k]) * .5
                frames = kb.frames(keys, sch.angles(keys, time)) if len(keys) else None
                peer_sph = other.geometry((poses[peer][a+i]+poses[peer][a+k])*.5)[3]
                dist = spheres[:,None] - peer_sph
                radii = solver.sph_r[:,None] + other.sph_r
                def clearances(displacement):
                    points = pts + displacement
                    return np.array([kb.body_distance(points, rad).min(),
                                     (np.linalg.norm(dist + displacement, axis=-1) - radii).min(),
                                     kb.signed_distance(points, rad, keys, None, frames).min() if len(keys) else 1.])
                if np.any(clearances(offset) < np.minimum(clearances(0.), 0.) - .00005):
                    safe = False
                    break
            if safe:
                raw += shift
                results.append(dict(hand=side, start=float(sch.times[a]), end=float(sch.times[b-1]),
                                    samples=n-2, accelSquaredBefore=float(old@old), accelSquaredAfter=float(new@new),
                                    maxShiftMm=float(np.max(abs(shift))*1000)))
    return results
