"""Look ahead along baked finger paths and plan small, continuous slot corrections."""

from pathlib import Path

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from calibrate import skin_data
import hand_anatomy as ha
from rig import read_glb


def _distal_clouds(hands):
    # Approximate the N7 pad by vertices attached to the distal phalanx.
    # The independent validation uses full weighted skinning and corrective shapes.
    doc, acc = read_glb(
        Path(__file__).resolve().parents[1]
        / "hand-workshop/blender-v8/hands-natural7.glb"
    )
    clouds = {}
    for side, h in hands.items():
        p, weights, bind, _ = skin_data(h.h, doc, acc)
        dominant = weights.argmax(1)
        for f in range(1, 5):
            b = 4 + 3 * f
            clouds[side, f] = p[dominant == b] @ bind[b, :3, :3].T + bind[b, :3, 3]
    return clouds


def _tip(hand, x, f):
    fk = hand.fk(x)
    return fk["p"][f, 2], fk["R"][f, 2]


def _window(x, solver, kb, sch, f, e, cloud, lo, hi, *, min_pen_mm=0.50, max_delta_deg=None, check_whip=False):
    # Solve a whole gesture at once, including the approach and release.
    # No wrist variables or changes to the key schedule.
    times = sch.times[lo:hi]
    n = len(times)
    if n < 6:
        return False
    key = e["key"]
    walls = np.array([key - 1, key + 1])
    cols = [8 + f, 13 + 3 * f, 14 + 3 * f, 15 + 3 * f]
    subtime = np.linspace(times[0], times[-1], 2 * n - 1)
    frames = [kb.frames(walls, a) for a in sch.angles_matrix(walls, subtime)]

    def scan(q):
        depths = np.zeros((len(subtime), 2))
        hits = []
        for u, frame in enumerate(frames):
            i = u // 2
            y = q[i] if u % 2 == 0 else (q[i] + q[i + 1]) * 0.5
            p, r = _tip(solver.h, y, f)
            v = cloud @ r.T + p
            sd = kb.signed_distance(v, np.zeros(len(v)), walls, None, frame)
            for j in range(2):
                k = sd[:, j].argmin()
                depths[u, j] = max(0.0, -1000 * sd[k, j])
                if sd[k, j] < 0.0001:
                    hits.append((u, j, k))
        return depths, hits

    base = x[lo:hi]
    original, hits = scan(base)
    if original.max() < min_pen_mm:
        return False

    dt = times[1] - times[0]
    tips = solver.tips[f]
    strike = min(times.searchsorted(e["on"]), n - 1)
    _, rotation = _tip(solver.h, base[strike], f)
    anchor_pad = tips[
        np.argmin(
            tips
            @ rotation.T
            @ kb.frame(key, sch.key_angle(key, times[strike]))[0][:, 1]
        )
    ]
    # Sparse rows only couple adjacent frames or a held pad to its onset.
    rows, columns, values, rhs = [], [], [], []

    def add(parts, target, weight):
        for i, vec in parts:
            rows.extend([len(rhs)] * 4)
            columns.extend(range(4 * i, 4 * i + 4))
            values.extend(weight * vec)
        rhs.append(weight * target)

    def jac(y, point):
        p, r = _tip(solver.h, y, f)
        deriv = []
        for col in cols:
            z = y.copy()
            z[col] += np.deg2rad(0.05)
            a, b = _tip(solver.h, z, f)
            deriv.append((a - p + (b - r) @ point) * 20000)
        return np.array(deriv).T

    # Include swept contacts. A fast finger can cross the wall between
    # two clear baked frames. Couple the midpoint to both frame variables.
    for u, j, k in hits:
        i = u // 2
        y = base[i] if u % 2 == 0 else (base[i] + base[i + 1]) * 0.5
        p, r = _tip(solver.h, y, f)
        point = cloud[k]
        vp = r @ point + p
        diff = np.eye(3) * 0.00002
        probe = np.vstack((vp + diff, vp - diff))
        sd = kb.signed_distance(probe, np.zeros(6), walls, None, frames[u])[:, j]
        grad = (sd[:3] - sd[3:]) / 0.00004
        a = grad @ jac(y, point)
        parts = [(i, a)] if u % 2 == 0 else [(i, 0.5 * a), (i + 1, 0.5 * a)]
        depth = original[u, j]
        add(parts, depth + 0.10, 1 + min(depth, 2.2) ** 4)

    # Bias toward a steady hold. A tight slot can require a rolling pad
    # rather than a hard anchor when both walls constrain the approach.
    tight = np.min(original.max(axis=0)) > 0.45
    correction, pin = (0.25, 8.0) if tight else (0.80, 12.0)
    anchor = None
    for i, t in enumerate(times):
        if not e["touch"] <= t <= e["end"]:
            continue
        rot, origin = kb.frame(key, sch.key_angle(key, t))
        J = rot.T @ jac(base[i], anchor_pad)
        held = e["on"] <= t <= e["off"]
        add([(i, J[1])], 0, 8.0 if held else 1.2)
        for axis in (0, 2):
            add([(i, J[axis])], 0, 0.22)
        if held:
            p, r = _tip(solver.h, base[i], f)
            pos = rot.T @ (p + r @ anchor_pad - origin) * 1000
            if anchor is None:
                anchor = i, J, pos
            else:
                for axis in (0, 2):
                    add(
                        [(i, J[axis]), (anchor[0], -anchor[1][axis])],
                        correction * (anchor[2][axis] - pos[axis]),
                        pin,
                    )

    # Let the middle joint lead the active bend. Discourage isolated
    # distal flicks without coupling the full underlying pose.
    for i in range(n):
        add([(i, np.array([0.0, 0.0, -0.50, 1.0]))], 0, 0.18)
    A = sparse.csr_matrix((values, (rows, columns)), shape=(len(rhs), 4 * n))
    I = sparse.eye(n, format="csr")
    D = I[1:] - I[:-1]
    D2 = D[1:] - D[:-1]
    # Penalize added velocity and acceleration, not the original strike.
    scale = (1 / 60) / dt
    reg = (0.32 * scale) ** 2 * (D.T @ D) + (3.0 * scale**2) ** 2 * (D2.T @ D2)
    edge = np.minimum(np.arange(n), np.arange(n)[::-1])
    reg += sparse.diags(np.where(edge == 0, 1e6, np.where(edge == 1, 25.0, 0.0)))
    reg = sparse.kron(reg, sparse.eye(4)) + sparse.diags(
        np.tile([0.1, 0.07, 0.065, 0.1], n) ** 2
    )
    delta = spsolve((A.T @ A + reg).tocsc(), A.T @ rhs).reshape(n, 4)
    if not np.isfinite(delta).all():
        return False
    delta[[0, -1]] = 0
    lim_vec = [max_delta_deg, max_delta_deg, max_delta_deg, max_delta_deg] if max_delta_deg is not None else [2.0, 3.0, 5.0, 3.0]
    delta /= max(
        1.0,
        np.max(abs(delta) / lim_vec),
        np.max(abs(np.diff(delta, axis=0))) / 0.85,
    )
    q = base.copy()
    lo_c = np.minimum(base[:, cols], solver.lo[cols])
    hi_c = np.maximum(base[:, cols], solver.hi[cols])
    if f >= 1:
        # Respect canonical v8 anatomical abduction bounds from hand_anatomy
        _anat_lo = ha.ANAT_ABD_LO_DEG[solver.h.side]
        _anat_hi = ha.ANAT_ABD_HI_DEG[solver.h.side]
        lo_c[:, 0] = np.maximum(lo_c[:, 0], np.deg2rad(_anat_lo[f - 1]))
        hi_c[:, 0] = np.minimum(hi_c[:, 0], np.deg2rad(_anat_hi[f - 1]))
    q[:, cols] = np.clip(base[:, cols] + np.deg2rad(delta), lo_c, hi_c)
    if check_whip and n >= 2:
        abd_rate_before = float(np.max(np.abs(np.diff(np.rad2deg(base[:, cols[0]])))) / dt)
        abd_rate_after = float(np.max(np.abs(np.diff(np.rad2deg(q[:, cols[0]])))) / dt)
        if abd_rate_after > max(abd_rate_before + 10.0, 150.0):
            return False
    after, _ = scan(q)
    if after.max() >= original.max() or np.sum(after**2) >= np.sum(original**2):
        return False
    # Reject an easier route if it trades wall clearance for finger overlap,
    # lost key depth, or extra drift of the original contact patch.
    first = None
    slip = np.zeros(2)
    for i, t in enumerate(times):
        old = solver.geometry(base[i])
        new = solver.geometry(q[i])
        for a, b in solver.ff_idx:

            def gap(spheres, a=a, b=b):
                distance = np.linalg.norm(spheres[a, None] - spheres[b], axis=-1)
                return (distance - solver.sph_r[a, None] - solver.sph_r[b]).min()

            if gap(new[-1]) < min(0.0, gap(old[-1])) - 1e-6:
                return False
        if not e["on"] <= t <= e["off"]:
            continue
        R, o = kb.frame(key, sch.key_angle(key, t))
        pads = (np.stack([old[1][f], new[1][f]]) - o) @ R
        if abs(np.diff(pads[:, :, 1].min(axis=1))[0]) > 0.00025:
            return False
        if first is None:
            anchors = pads[:, :, 1].argmin(axis=1)
            first = pads[[0, 1], anchors]
        drift = pads[[0, 1], anchors] - first
        slip = np.maximum(slip, np.linalg.norm(drift[:, [0, 2]], axis=1))
    if slip[1] > slip[0] + 0.00005:
        return False
    base[:, cols] = q[:, cols]
    return True


def plan_slots(poses, solvers, sch, kb, *, min_pen_mm=0.50, max_delta_deg=None, check_whip=False):
    """Update finger DOFs in place. Only D/G/A slots with two walls qualify.
    Bound each window by the adjacent assignments of the same finger.
    Return accepted note IDs for per-take diagnostics.
    """
    clouds = _distal_clouds(solvers)
    changes = []
    for side, x in poses.items():
        for f in range(1, 5):
            lane = sch.finger[side][f + 1]
            for j, e in enumerate(lane):
                if not 0 < e["key"] < 87 or (e["key"] + 21) % 12 not in (2, 7, 9):
                    continue
                start = max(e["touch"] - 0.16, lane[j - 1]["end"] if j else -np.inf)
                end = min(
                    e["end"] + 0.14,
                    lane[j + 1]["touch"] if j + 1 < len(lane) else np.inf,
                )
                lo = sch.times.searchsorted(start)
                hi = sch.times.searchsorted(end, side="right")
                if _window(x, solvers[side], kb, sch, f, e, clouds[side, f], lo, hi,
                           min_pen_mm=min_pen_mm, max_delta_deg=max_delta_deg, check_whip=check_whip):
                    changes.append(e["id"])
    return changes
