"""Whole-song wrist path planner (P1 in tasks/NEXT-PLAN-2026-11-15.md).

The retargeted source motion moves the hand late and fast before a note (darting). Here the wrist's lateral (x, DOF 0)
and depth (z, DOF 2) position is re-planned for the whole song at once: the wrist must be where the source had it at
every note strike (the source reached its keys from there), and between strikes it follows the minimum-jerk path, which
starts moving as soon as it can and spreads each move over the whole free time. One sparse linear solve per axis.

Tried first and dropped (2026-11-15): bands of allowed wrist positions per contact with hard/soft walls (an active-set
QP). Fixed per-finger offsets conflicted in chords; walls kept active pulled the hand onto walls (38 mm/frame jumps);
the switching active set did not converge. Freedom inside a band at each strike is a later improvement.

DOF 0 and 2 are the wrist's world x and z (checked: slope 1.0 to the FK wrist position).
"""

import numpy as np

W_KEY = 100.0     # pull to the source wrist at each strike ('on' frame of every contact)
W_HOLD = float(__import__('os').environ.get('PATH_W_HOLD', 0.0))   # light pull to the SOURCE wrist path while a note is
                  # held (a flat thumb lifts 2-3 mm off its held key when the wrist drifts from the source). Resting at the
                  # strike position instead was tried and dropped: Titanic is legato, no time was left to move (41 mm/frame).
W_ACC = 1e-3      # small acceleration term next to the jerk term (weight 1); larger made the plan follow the source
W_VEL = float(__import__('os').environ.get('PATH_W_VEL', 1e-2))    # speed penalty: move only when needed (stops the
                  # minimum-jerk path wobbling between strikes; Titanic 60 s: direction reversals 1.4 -> 0.4-0.6 per s)
W_FREE = 1e-9     # everywhere: a vanishing pull to the source (1e-4 dominated the jerk term in mm units and the plan just
                  # followed the source; the self-check caught it)


def _solve(y, w, w_vel=None):
    """Minimize sum(jerk^2) + W_ACC sum(acc^2) + sum(w_vel vel^2) + sum(w (p - y)^2) for one axis (any unit)."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import spsolve
    nf = len(y)
    D1 = sp.diags([-1., 1], [0, 1], shape=(nf - 1, nf))
    D2 = sp.diags([1., -2, 1], [0, 1, 2], shape=(nf - 2, nf))
    D3 = sp.diags([-1., 3, -3, 1], [0, 1, 2, 3], shape=(nf - 3, nf))
    vel_term = W_VEL * (D1.T @ D1) if w_vel is None else (D1.T @ sp.diags(np.asarray(w_vel, float)) @ D1)
    Q = (D3.T @ D3 + W_ACC * D2.T @ D2 + vel_term + sp.diags(w)).tocsc()
    return spsolve(Q, w * y)


def targets(sch, times, side, y):
    """Per frame target and weight for one axis: the source value at each strike (W_KEY) and, lightly (W_HOLD), along
    the source while a note is held; the song's first and last frame pinned."""
    nf = len(times)
    fps = 1.0 / (times[1] - times[0])
    fr = lambda t: int(np.clip(round((t - times[0]) * fps), 0, nf - 1))
    w = np.full(nf, W_FREE)
    tg = y.copy()
    ev = sorted((fr(e['on']), fr(e['off'])) for f in range(1, 6) for e in sch.finger[side][f])
    for a, b in ev:
        w[a:b + 1] = np.maximum(w[a:b + 1], W_HOLD)
    for a, _ in ev:
        tg[a] = y[a]; w[a] = W_KEY
    w[0] = w[-1] = W_KEY; tg[0], tg[-1] = y[0], y[-1]   # or the free ends drift
    return tg, w, np.array(sorted({a for a, _ in ev}), int)


def _reversals(x, v_min=0.5):
    """Direction reversals of a path (mm) between moves faster than v_min mm/frame: the side-to-side sway the user saw."""
    v = np.diff(x)
    m = v[np.abs(v) > v_min]
    return int((np.sign(m[1:]) != np.sign(m[:-1])).sum())


def plan(sch, kb, times, X, quiet=False):
    """X: {'L','R'} initial DOF frames. Returns ({side: (nf, 2) planned wrist x/z in metres}, stats)."""
    out, stats = {}, {}
    fps = 1.0 / (times[1] - times[0])
    for s in X:
        p, on = [], None
        for d in (0, 2):
            tg, w, on = targets(sch, times, s, X[s][:, d] * 1000)            # mm
            p.append(_solve(tg, w))
        p = np.stack(p, 1)
        y = X[s][:, [0, 2]] * 1000
        st, sy = np.abs(np.diff(p, axis=0)), np.abs(np.diff(y, axis=0))
        stats[s] = {'stepP99MmX': round(float(np.percentile(st[:, 0], 99)), 2), 'stepMaxMmX': round(float(st[:, 0].max()), 1),
                    'srcStepP99MmX': round(float(np.percentile(sy[:, 0], 99)), 2), 'srcStepMaxMmX': round(float(sy[:, 0].max()), 1),
                    'stepP99MmZ': round(float(np.percentile(st[:, 1], 99)), 2), 'srcStepP99MmZ': round(float(np.percentile(sy[:, 1], 99)), 2),
                    'strikeOffMaxMm': round(float(np.abs(p - y)[on].max()) if len(on) else 0.0, 2),
                    'revPerS': round(_reversals(p[:, 0]) * fps / len(p), 2), 'srcRevPerS': round(_reversals(y[:, 0]) * fps / len(p), 2)}
        out[s] = p / 1000
    if not quiet:
        print('  hand path:', stats, flush=True)
    return out, stats


def apply(X, path):
    """Move each frame's wrist x/z onto the planned path (the fingers keep their angles; the refine re-reaches the keys)."""
    for s in X:
        X[s] = X[s].copy()
        X[s][:, 0] = path[s][:, 0]
        X[s][:, 2] = path[s][:, 1]
    return X


if __name__ == '__main__':
    # self-check: the source jumps 165 mm in one frame between two notes; the plan hits both strikes, moves smoothly,
    # moves only between the two strikes, and does not wobble
    class Sch:
        finger = {'R': {1: [], 2: [{'touch': 0.95, 'on': 1.0, 'off': 1.4, 'key': 40},
                                   {'touch': 1.95, 'on': 2.0, 'off': 2.4, 'key': 52}], 3: [], 4: [], 5: []}}
    times = np.arange(0, 3.0, 1 / 60)
    X0 = np.zeros((len(times), 29)); X0[:, 0] = np.where(times < 1.9, 40 * 0.0137, 52 * 0.0137)
    p, st = plan(Sch(), None, times, {'R': X0}, quiet=True)
    x = p['R'][:, 0] * 1000
    assert st['R']['strikeOffMaxMm'] < 0.5, st
    assert st['R']['stepMaxMmX'] < st['R']['srcStepMaxMmX'] / 5, st
    moving = np.where(np.abs(np.diff(x)) > 1.0)[0] / 60
    assert 1.0 - 1 / 60 <= moving.min() and moving.max() <= 2.0, (moving.min(), moving.max())   # between the strikes (diff i: frame i to i+1)
    assert moving.max() - moving.min() > 0.6, 'move squeezed into a short time'
    assert st['R']['revPerS'] == 0, st
    print('ok', st['R'], 'moves (>1 mm/frame) from %.2f to %.2f s' % (moving.min(), moving.max()))
