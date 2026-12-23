"""Procedural hand generator, prototype of MASTER-PLAN steps B-E (no optimizer anywhere).

generate_side(hs, t0, t1, step) -> (times, X, info): per-frame 29-DOF poses for one hand.
  wrist path : banded linear system (step D) toward per-group Procrustes targets (step C)
  held fingers: damped least-squares IK on (abduction, flex0, flex1) so the contact vertex stays on its key spot
  free fingers: blend between release pose and a pre-touch pose hovering over the next key (step E)
Run through run.py with HAND_SOLVER_GENERATOR=procedural HAND_SOLVER_OUT=<dir> HAND_SOLVER_SEEDS=0.
"""

import math
import time

import numpy as np
from rig import EYE3, _rk, I_ROLL

# wrist solve grid h = 2 * bake step (60 Hz for the 120 Hz bake) so odd frames are exact cubic midpoints of the grid
FC_HZ = float(__import__("os").environ.get("HAND_SOLVER_FC_HZ", "4.0"))              # wrist bandwidth (plan: 4 Hz)
HOVER_M = 0.008
DESCENT_S = 0.12
PSI_MAX = np.radians(25)
RATIO = np.array([1.0, .67, .67, .67, .67])   # flex2 = ratio * flex1
REACH_W = np.array([3.0, 1.0, 1.0, 1.0, 2.0])   # Procrustes weights per finger (thumb and little finger have the least reach slack)
FRAME_IK_ITERS = 2       # warm-started per-frame IK: 5 iterations gave identical results at 2.5x the cost (checked on 6 fixtures)
SKIP_FAR = True          # step G: skip key-distance checks for frames whose tip cloud is already >= 3 mm above every key (decisions identical, verified)
REFINE_STEPS, REFINE_PASSES, SKIP_RMS_M = (0.008, 0.004, 0.002), 2, 1e-3   # pattern-search schedule (mm steps, passes) and skip threshold (rms contact error, m)
import os
FINGER_JOBS = int(os.environ.get('HAND_SOLVER_FINGER_JOBS', '0')) or max(1, min(6, (os.cpu_count() or 2) // 2))   # processes for step E
PAR_MIN_EVENTS = 30      # below this a pool costs more than it saves
_POOL = None


def _pool():
    global _POOL
    if _POOL is None:
        from concurrent.futures import ProcessPoolExecutor
        _POOL = ProcessPoolExecutor(FINGER_JOBS)
    return _POOL


REFINE = True            # per-group pattern search of the wrist target (set False for the plain Procrustes guess)
MIXED_SPOTS = True       # black/white chord depth rule (see generate_side)
MIXED_M = 0.006
MIXED_W = -0.005
PITCH_MAX = np.radians(20)   # forearm pitch searched per group (rig bound is wider)
ROLL_MAX = np.radians(35)   # forearm roll limit used by the search (rig bound is +-45)
ARM_ROLL = 0.0           # forearm roll (rad) about its long axis; constant for now, swept in tests (octave shortfall)
EDGE_M = 0.002          # margin from the key edge for outer-finger contact spots in wide holds
THUMB_FRONT_M = 0.006    # thumb contact spot distance from the front end of the key's contact region


def _rs(kk, a):
    """Scalar-angle Rodrigues rotation (rig._rk without array overhead)."""
    return EYE3 + math.sin(a) * kk[0][0] + (1 - math.cos(a)) * kk[1][0]


def S(u):
    """Minimum-jerk blend: zero velocity and acceleration at both ends."""
    u = np.clip(u, 0.0, 1.0)
    return u ** 3 * (10 - 15 * u + 6 * u * u)


class Chain:
    """Fast forward kinematics of one finger given the wrist pose; same math as Hand.fk."""

    def __init__(self, hs):
        h = hs.h; self.h, self.hs = h, hs
        sl = lambda kk, f: (kk[0][f:f + 1], kk[1][f:f + 1])
        self.kf = [[sl(h._Kflex[j], f) for j in range(3)] for f in range(5)]
        self.ka = [sl(h._Kabd, f) for f in range(5)]
        self.roll = h._Kroll

    def tip(self, f, Rw, pw, q, vi, roll=0.0):
        """World position of tip-cloud vertex vi (int), or of the whole cloud (vi=None)."""
        h = self.h
        fl1 = q[2]; fl2 = RATIO[f] * fl1
        local = h.R_joint[f, 0] @ _rs(self.kf[f][0], q[1]) @ _rs(self.ka[f], q[0])
        if f == 0:
            local = local @ _rs(self.roll, roll)
        R0 = Rw @ local; P0 = pw + Rw @ h.t_joint[f, 0]
        P1 = P0 + R0 @ h.t_joint[f, 1]; R1 = R0 @ h.R_joint[f, 1] @ _rs(self.kf[f][1], fl1)
        P2 = P1 + R1 @ h.t_joint[f, 2]; R2 = R1 @ h.R_joint[f, 2] @ _rs(self.kf[f][2], fl2)
        return P2 + (R2 @ self.hs.tips[f][vi] if vi is not None else self.hs.tips[f] @ R2.T)


def cross3(a, b):
    """3-vector cross product; np.cross costs ~58 us per call, this ~3 us (profiled: 25 s of 100 s in a 120-note song)."""
    return np.array((a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]))


def tip_jac(chain, f, Rw, pw, q, v, roll=0.0):
    """Point of vertex v and its analytic Jacobian (3x3) w.r.t. q = (abd, flex0, flex1); flex2 = ratio * flex1."""
    h = chain.h
    fl1 = q[2]; fl2 = RATIO[f] * fl1
    kf0 = _rs(chain.kf[f][0], q[1])
    Rj0 = Rw @ h.R_joint[f, 0]
    local = h.R_joint[f, 0] @ kf0 @ _rs(chain.ka[f], q[0])
    if f == 0:
        local = local @ _rs(chain.roll, roll)
    R0 = Rw @ local; P0 = pw + Rw @ h.t_joint[f, 0]
    P1 = P0 + R0 @ h.t_joint[f, 1]; R1 = R0 @ h.R_joint[f, 1] @ _rs(chain.kf[f][1], fl1)
    P2 = P1 + R1 @ h.t_joint[f, 2]; R2 = R1 @ h.R_joint[f, 2] @ _rs(chain.kf[f][2], fl2)
    p = P2 + R2 @ chain.hs.tips[f][v]
    a_abd = Rj0 @ kf0 @ h.abd_axes[f]            # world axis of the abduction (frame after flex0, before abd)
    a_f0 = Rj0 @ h.flex_axes[f, 0]
    a_f1 = R0 @ h.R_joint[f, 1] @ h.flex_axes[f, 1]
    a_f2 = R1 @ h.R_joint[f, 2] @ h.flex_axes[f, 2]
    J = np.empty((3, 3))
    J[:, 0] = cross3(a_abd, p - P0)
    J[:, 1] = cross3(a_f0, p - P0)
    J[:, 2] = cross3(a_f1, p - P1) + RATIO[f] * cross3(a_f2, p - P2)
    return p, J


def ik_point(chain, fi, Rw, pw, target, q0, lo, hi, v, roll, iters=5):
    """Damped least squares on (abd, flex0, flex1) with a step cap, backtracking and an active set (joints pushed into a limit are held)."""
    q = q0.copy()
    for _ in range(iters):
        p, J = tip_jac(chain, fi, Rw, pw, q, v, roll); err = target - p
        if err @ err < 1e-10:
            break
        free = np.ones(3, bool)
        for _ in range(3):
            Jf = J[:, free]
            step = np.zeros(3)
            step[free] = Jf.T @ np.linalg.solve(Jf @ Jf.T + 1e-5 * EYE3, err)
            blocked = ((q <= lo + 1e-9) & (step < 0)) | ((q >= hi - 1e-9) & (step > 0))
            if not (blocked & free).any():
                break
            free &= ~blocked
            if not free.any():
                break
        mx = np.abs(step).max()
        if mx > 0.12:
            step *= 0.12 / mx
        for _ in range(5):
            qn = np.clip(q + step, lo, hi)
            pn = chain.tip(fi, Rw, pw, qn, v, roll); en = target - pn
            if en @ en < err @ err:
                q = qn
                break
            step *= 0.5
        else:
            break
    p = chain.tip(fi, Rw, pw, q, v, roll)
    return q, target - p


def solve_wrist(target, rho, lam):
    """min sum rho (w-a)^2 + lam sum (third difference of w)^2 for one coordinate.

    The normal matrix diag(rho) + lam D3^T D3 is symmetric positive definite with half-bandwidth 3,
    solved by a banded Cholesky in NumPy (SciPy's sparse solvers are not importable here).
    """
    n = len(target)
    A = np.zeros((n, 4))                                   # A[i, k] = M[i, i-k]
    A[:, 0] = rho
    d = np.array([-1.0, 3.0, -3.0, 1.0])
    for r in range(n - 3):                                 # add lam * row^T row for each third-difference row
        for p in range(4):
            for q in range(p + 1):
                A[r + p, p - q] += lam * d[p] * d[q]
    L = np.zeros((n, 4))                                   # L[i, k] = chol[i, i-k]
    for i in range(n):
        for k in range(min(i, 3), 0, -1):
            j = i - k
            s = A[i, k] - sum(L[i, m] * L[j, m - k] for m in range(k + 1, min(i, 3) + 1) if j - (m - k) >= 0)
            L[i, k] = s / L[j, 0]
        L[i, 0] = np.sqrt(A[i, 0] - sum(L[i, k] ** 2 for k in range(1, min(i, 3) + 1)))
    y = np.zeros(n); b = rho * target
    for i in range(n):
        y[i] = (b[i] - sum(L[i, k] * y[i - k] for k in range(1, min(i, 3) + 1))) / L[i, 0]
    w = np.zeros(n)
    for i in range(n - 1, -1, -1):
        w[i] = (y[i] - sum(L[i + k, k] * w[i + k] for k in range(1, min(n - 1 - i, 3) + 1))) / L[i, 0]
    return w


def upsample2(w):
    """Grid (n,) -> every sample plus 4-point cubic midpoints: (2n-1,). Edges use the nearest valid stencil."""
    p = np.concatenate([[2 * w[0] - w[1]], w, [2 * w[-1] - w[-2]]])
    mid = (-p[:-3] + 9 * p[1:-2] + 9 * p[2:-1] - p[3:]) / 16
    out = np.empty(2 * len(w) - 1); out[0::2] = w; out[1::2] = mid
    return out


def group_cost(w, act, g, vm=None):
    """Sum of squared 3D contact errors after finger IK at the fully pressed pose, for wrist (x, y, z, psi, roll) = w."""
    kb = g['kb']
    Rw = _rw(g['h'], w[3], w[4], w[5]); pw = np.array([w[0], w[1], w[2]]); tot = 0.0
    for f, e in act:
        R, o = kb.frame(e['key'], kb.max_angle[e['key']])
        q, err = ik_point(g['chain'], f - 1, Rw, pw, o + R @ g['spot'][e['id']], g['q_nat'][f - 1], g['LO'][f - 1], g['HI'][f - 1], (vm or {}).get(e['id'], g['vi'][f - 1]), g['roll'], GC_ITERS)
        tot += err @ err
        if POSTURE_W:            # prefer relaxed fingers: a claw (MCP extended, PIP fully bent) reaches too, but no pianist plays that way
            dq = q - g['q_nat'][f - 1]; tot += POSTURE_W * (dq @ dq)
    return tot


def press_vertices(w, act, g):
    """Contact vertex per press as the finger stage will pick it: the lowest tip vertex at the fully pressed pose (up to 3 passes)."""
    Rw = _rw(g['h'], w[3], w[4], w[5]); pw = np.array(w[:3]); kb = g['kb']; vm = {}
    for f, e in act:
        R, o = kb.frame(e['key'], kb.max_angle[e['key']]); tg = o + R @ g['spot'][e['id']]
        v = g['vi'][f - 1]
        for _ in range(3):
            q, _e = ik_point(g['chain'], f - 1, Rw, pw, tg, g['q_nat'][f - 1], g['LO'][f - 1], g['HI'][f - 1], v, g['roll'], 12)
            vn = int(np.argmin(g['chain'].tip(f - 1, Rw, pw, q, None, g['roll'])[:, 1]))
            if vn == v:
                break
            v = vn
        vm[e['id']] = v
    return vm


USE_GROUP_VERTEX = True  # the finger stage uses the per-press vertex the wrist search assumed (otherwise it re-picks the lowest vertex and can disagree)
VERTEX_PASS = True       # re-search with the per-press contact vertices the finger stage will use (the search first assumes the natural-pose vertex)


def _refine_job(job, g):
    w = _refine_base(job, g)
    if not VERTEX_PASS:
        return w, {}
    w0, act, dur = job
    vm = press_vertices(w, act, g)
    if all(vm[e['id']] == g['vi'][f - 1] for f, e in act):
        return w, vm
    w2, c2 = _search(w, act, g, vm)
    return (w2 if c2 < group_cost(w, act, g, vm) else w), vm


def min_clearance(kb, sch, frames_pts, tms, y_cut=None, chunk=600):
    """Minimum key signed distance over frames (list of (P,3) tip clouds at times tms); inf if no key is near.
    Same math as per-frame kb.signed_distance, batched over all (frame, key) pairs."""
    if not len(frames_pts):
        return np.inf
    frames_pts = np.asarray(frames_pts)
    if y_cut is not None:     # points >= 3 mm above the key tops in every frame cannot decide a minimum below 3 mm
        frames_pts = frames_pts[:, (frames_pts[:, :, 1] < y_cut).any(0)]
    fr, idx, ang = [], [], []
    for n, (points, tm) in enumerate(zip(frames_pts, tms)):
        keys = kb.near(points[:, 0].min() - .003, points[:, 0].max() + .003)
        if len(keys):
            fr.extend([n] * len(keys)); idx.extend(keys.tolist()); ang.extend(sch.angles(keys, tm).tolist())
    if not idx:
        return np.inf
    fr, idx, ang = np.array(fr), np.array(idx), np.array(ang)
    P = frames_pts
    best = np.inf
    for s in range(0, len(idx), chunk):
        sl = slice(s, s + chunk); ii = idx[sl]
        R, o = kb.frames(ii, ang[sl])
        local = np.matmul(P[fr[sl]] - o[:, None, :], R)
        d = kb._prim_sd(local, ii, 0)
        two = kb.two[ii]
        if two.any():
            d[two] = np.minimum(d[two], kb._prim_sd(local[two], ii[two], 1))
        best = min(best, float(d.min()))
    return best


def _idle_chunk(fi, c, sl):
    """Key clearance of an idle finger for frames sl at each candidate flexion offset (degrees 0..20 step 2)."""
    chain, kb, sch, q_nat, roll, times = c['chain'], c['kb'], c['sch'], c['q_nat'], c['roll'], c['times']
    hs = chain.hs
    lo1, hi1 = hs.lo[13 + 3 * fi], hs.hi[13 + 3 * fi]
    cut = c['key_top_max'] + .003 if SKIP_FAR else None
    out = []
    for degrees in range(0, 21, 2):
        pose = q_nat[fi].copy()
        pose[1] = np.clip(pose[1] - np.radians(degrees), lo1, hi1)
        wp = chain.tip(fi, EYE3, np.zeros(3), pose, None, roll) @ c['wrist_rotations'][sl].transpose(0, 2, 1) + c['lifted_wrist'][sl][:, None, :]
        sel = np.flatnonzero(wp[:, :, 1].min(1) < cut) if SKIP_FAR else np.arange(len(wp))
        out.append(min_clearance(kb, sch, wp[sel], times[sl][sel], cut))
    return out


def idle_pose(fi, c, mapper):
    """Same selection rule as before: first offset with clearance >= 3 mm, else the best one."""
    n = len(c['times']); k = max(1, FINGER_JOBS)
    cuts = np.linspace(0, n, k + 1).astype(int)
    parts = list(mapper(_idle_chunk, [fi] * k, [c] * k, [slice(a, b) for a, b in zip(cuts, cuts[1:])]))
    clear = np.min(np.array(parts), axis=0)
    hs = c['chain'].hs
    lo1, hi1 = hs.lo[13 + 3 * fi], hs.hi[13 + 3 * fi]
    best, best_deg = -np.inf, 0
    for j, degrees in enumerate(range(0, 21, 2)):
        if clear[j] > best:
            best, best_deg = clear[j], degrees
        if clear[j] >= .003:
            break
    pose = c['q_nat'][fi].copy(); pose[1] = np.clip(pose[1] - np.radians(best_deg), lo1, hi1)
    return pose


def _search(w0, act, g, vm=None):
    w = np.array(w0, float)
    best = group_cost(w, act, g, vm)
    for step in REFINE_STEPS:
        for _ in range(REFINE_PASSES):
            for d in range(6):
                for sgn in (1, -1):
                    t = w.copy(); t[d] += sgn * (step if d < 3 else step * 4)
                    t[3] = float(np.clip(t[3], -PSI_MAX, PSI_MAX)); t[4] = float(np.clip(t[4], -ROLL_MAX, ROLL_MAX)); t[5] = float(np.clip(t[5], -PITCH_MAX, PITCH_MAX))
                    c = group_cost(t, act, g, vm)
                    if c < best:
                        best, w = c, t
    return w, best


MULTI_START = True       # extra starting wrists when the first search still leaves a large error (greedy search got stuck on stretched holds)
RUN_SMOOTH_S = float(__import__('os').environ.get('HAND_SOLVER_RUN_SMOOTH_S', '0.1'))   # half-window of the wrist target average in fast runs
RUN_FAST_S = 0.15
POSTURE_W = float(__import__('os').environ.get('HAND_SOLVER_POSTURE_W', '0'))   # m^2 per rad^2 in the wrist search cost
CROSS_LIFT_M = 0.02       # wrist height added while a hand crosses over the other
CROSS_WIN_S = 0.3
SEP_M = float(__import__('os').environ.get('HAND_SOLVER_SEP_M', '0.0'))   # minimum wrist-to-other-hand-key distance along x
SEP_WIN_S = 0.15
RETREAT_IN_M = 0.03       # how close (towards the other hand) the other hand's key may come before this hand steps aside
RETREAT_M = 0.09          # an idle hand moves this far beyond the other hand's key while that hand plays in its area        # intervals shorter than this count as a fast run
RANDOM_MIN_S = 0.25      # random restarts only for holds this long (they move the wrist far; brief overlaps must keep the path short)
MIN_REFINE_S = 0.0   # brief overlaps need the refinement too (0.12 made scale 9.6->18.4, left-hand 2.4->4.6)
CONTINUATION = False     # rise to the hover pose from the pressed pose instead of from the previous release pose
HOVER_TOL_M = 0.0015
TOUCH_ITERS = int(__import__("os").environ.get("HAND_SOLVER_TOUCH_ITERS", "12"))   # IK iterations for the touch and pre-touch poses
GC_ITERS = int(__import__("os").environ.get("HAND_SOLVER_GC_ITERS", "12"))   # IK iterations inside the wrist search cost
RANDOM_STARTS = 300      # random wrist samples per hard group
MS_TRIGGER_M = 3e-3      # rms contact error above which extra starts run


def _refine_base(job, g):
    """Pattern search around the Procrustes guess: Procrustes uses natural-pose offsets, which are wrong for stretched hands."""
    w0, act, dur = job
    if group_cost(np.array(w0, float), act, g) < SKIP_RMS_M ** 2 * len(act):      # the guess already reaches every key
        return np.array(w0, float)
    w, best = _search(w0, act, g)
    if MULTI_START and best > (MS_TRIGGER_M ** 2) * len(act):
        for dpsi, droll, dz in ((0.15, 0.2, 0.0), (-0.15, -0.2, 0.0), (0.0, 0.3, 0.02), (0.0, -0.3, -0.02), (0.15, -0.2, 0.01), (-0.15, 0.2, -0.01)):
            s = np.array(w0, float); s[3] += dpsi; s[4] += droll; s[2] += dz
            s[3] = float(np.clip(s[3], -PSI_MAX, PSI_MAX)); s[4] = float(np.clip(s[4], -ROLL_MAX, ROLL_MAX))
            w2, c2 = _search(s, act, g)
            if c2 < best:
                w, best = w2, c2
    if MULTI_START and dur >= RANDOM_MIN_S and best > (MS_TRIGGER_M ** 2) * len(act):   # still stuck: seeded random restarts around the best wrist
        rng = np.random.default_rng(int(abs(w0[0]) * 1e6) % 2 ** 31)
        scale = np.array([.015, .012, .03, .15, .25, .2])
        cands = []
        for _ in range(RANDOM_STARTS):
            s = w + rng.normal(size=6) * scale
            s[3] = float(np.clip(s[3], -PSI_MAX, PSI_MAX)); s[4] = float(np.clip(s[4], -ROLL_MAX, ROLL_MAX)); s[5] = float(np.clip(s[5], -PITCH_MAX, PITCH_MAX))
            cands.append((group_cost(s, act, g), s))
        cands.sort(key=lambda c: c[0])
        for _, s in cands[:2]:
            w2, c2 = _search(s, act, g)
            if c2 < best:
                w, best = w2, c2
    return w


def generate_side(hs, t0, t1, step):
    kb, sch, h = hs.kb, hs.s, hs.h
    side = hs.side
    chain = Chain(hs)
    home = hs.home.copy()
    times = t0 + step * np.arange(int(np.ceil((t1 - t0) / step)) + 1)
    events = {f: sorted(sch.finger[side][f], key=lambda e: e['touch']) for f in range(1, 6)}
    all_ev = [(f, e) for f in range(1, 6) for e in events[f]]
    X = np.tile(home, (len(times), 1))
    info = {'wall': 0.0, 'timing': {}}
    if not all_ev:
        X[:, 1] += HOVER_M
        info['anchors'] = {}
        return times, X, info

    # natural pose: contact vertex of each finger (lowest in world Y) and its offset from the wrist
    Rw0 = _rw(h, home[3], 0.0)
    pw0 = home[:3]
    q_nat = np.array([[home[8 + f], home[13 + 3 * f], home[14 + 3 * f]] for f in range(5)])
    vi, o_f = [], []
    for f in range(5):
        pts = hs.tips[f]
        world = np.array([chain.tip(f, Rw0, pw0, q_nat[f], i, home[I_ROLL]) for i in range(0, len(pts), 1)])
        i = int(np.argmin(world[:, 1])); vi.append(i); o_f.append(world[i] - pw0)
    o_f = np.array(o_f)

    # key spot per event: centre of the key's front region, in key-local coordinates
    def pick_spot(f, ki):
        """Key-local contact spot: centre of the front region; the thumb plays nearer the front edge (its natural reach is ~50 mm
        closer to the player than the other fingers)."""
        c = 0.5 * (kb.region_lo[ki] + kb.region_hi[ki])
        if f == 1:
            c[2] = kb.region_hi[ki][2] - THUMB_FRONT_M
        return c

    spot = {e['id']: pick_spot(f, e['key']) for f, e in all_ev}
    # Mixed black/white hold: black keys are played at their front edge, white keys at the back of their region (next to the black keys),
    # so the fingertips span ~20 mm in depth instead of ~65 mm (what pianists do in e.g. an Eb or F# chord).
    is_black = lambda ki: kb.rest_pos[ki, 1] > 0
    for f, e in all_ev:
        sim = [e2['key'] for _, e2 in all_ev if e2['touch'] <= e['on'] <= e2['end']]
        if MIXED_SPOTS and len(sim) >= 2 and any(is_black(k) for k in sim) and any(not is_black(k) for k in sim):
            ki = e['key']
            spot[e['id']][2] = (kb.region_hi[ki][2] - MIXED_M) if is_black(ki) else (kb.region_lo[ki][2] + MIXED_W)
    # In a wide hold the outermost fingers play the outer edges of their keys (a real pianist's octave span uses the key edges).
    for f, e in all_ev:
        sim = [e2['key'] for _, e2 in all_ev if e2['touch'] <= e['on'] <= e2['end']]
        if len(sim) >= 2 and max(sim) - min(sim) >= 5:
            ki = e['key']
            if ki == min(sim):
                spot[e['id']][0] = kb.region_lo[ki][0] + EDGE_M
            elif ki == max(sim):
                spot[e['id']][0] = kb.region_hi[ki][0] - EDGE_M

    top_y = lambda ki: kb.rest_pos[ki, 1] + kb.region_lo[ki][1]
    key_top_max = float((kb.rest_pos[:, 1] + kb.half[:, 1]).max())

    def depth(e):
        """How far the key spot drops when the key is fully down (the hold pose must be reachable at that height)."""
        R, o = kb.frame(e['key'], kb.max_angle[e['key']])
        return float((kb.rest_pos[e['key']] + spot[e['id']])[1] - (o + R @ spot[e['id']])[1])

    LO = np.array([[hs.lo[8 + f], hs.lo[13 + 3 * f], hs.lo[14 + 3 * f]] for f in range(5)])
    HI = np.array([[hs.hi[8 + f], hs.hi[13 + 3 * f], hs.hi[14 + 3 * f]] for f in range(5)])

    gctx = dict(chain=chain, kb=kb, h=h, spot=spot, q_nat=q_nat, LO=LO, HI=HI, vi=vi, roll=home[I_ROLL])

    other = 'R' if side == 'L' else 'L'
    oth_ev = [e for f in range(1, 6) for e in sch.finger[other][f]]

    def crossing(b0, b1, act):
        """L playing right of the right hand's keys (or R left of the left hand's) around this interval."""
        near = [e['key'] for e in oth_ev if e['touch'] - CROSS_WIN_S <= b1 and e['end'] + CROSS_WIN_S >= b0]
        if not near:
            return False
        mine = [e['key'] for _, e in act]
        return min(mine) > max(near) if side == 'L' else max(mine) < min(near)

    _tm = {'start': time.perf_counter()}
    # ---- step C: wrist target per interval between event boundaries ---------------------------
    bounds = sorted({e['touch'] for _, e in all_ev} | {e['end'] for _, e in all_ev})
    targets, psi_prev, pending, press_v = [], 0.0, [], {}
    for b0, b1 in zip(bounds, bounds[1:]):
        act = [(f, e) for f, e in all_ev if e['touch'] <= b0 + 1e-9 and e['end'] >= b1 - 1e-9]
        if not act:
            continue
        k = np.array([kb.rest_pos[e['key']] + spot[e['id']] for _, e in act])
        o = np.array([o_f[f - 1] for f, _ in act])
        wt = np.array([REACH_W[f - 1] for f, _ in act]); wt = wt / wt.sum()   # fingers with little reach slack pull the wrist harder
        if len(act) >= 2:
            kc = k[:, [0, 2]] - (wt[:, None] * k[:, [0, 2]]).sum(0)
            oc = o[:, [0, 2]] - (wt[:, None] * o[:, [0, 2]]).sum(0)
            psi = -np.arctan2((wt * (kc[:, 0] * oc[:, 1] - kc[:, 1] * oc[:, 0])).sum(), (wt[:, None] * kc * oc).sum())   # sign checked against Hand.fk yaw
            psi = float(np.clip(psi, -PSI_MAX, PSI_MAX))
        else:
            psi = 0.5 * psi_prev
        c, s = np.cos(psi), np.sin(psi)
        Ry = np.array([[c, s], [-s, c]])                                   # (x, z) rotation about +Y
        a_xz = (wt[:, None] * k[:, [0, 2]]).sum(0) - Ry @ (wt[:, None] * o[:, [0, 2]]).sum(0)
        y = np.max([top_y(e['key']) - depth(e) - o_f[f - 1][1] for f, e in act])
        cand = np.array([a_xz[0], y, a_xz[1], psi, ARM_ROLL, 0.0])
        if crossing(b0, b1, act):         # this hand plays on the far side of the other hand: pass over it
            cand[1] += CROSS_LIFT_M
            targets.append((b0, b1, cand)); psi_prev = psi
            continue
        if len(act) >= 2 and REFINE and b1 - b0 >= MIN_REFINE_S:   # brief overlaps (legato changes) stay on the cheap guess so the wrist path stays short
            pending.append((len(targets), cand, act, b1 - b0))
        targets.append((b0, b1, cand))
        psi_prev = psi

    _tm['C_targets'] = time.perf_counter()
    if pending:                       # groups are independent of each other
        if FINGER_JOBS > 1 and len(pending) >= 8:
            refined = list(_pool().map(_refine_job, [(c, a_, d_) for _, c, a_, d_ in pending], [gctx] * len(pending), chunksize=max(1, len(pending) // (2 * FINGER_JOBS))))
        else:
            refined = [_refine_job((c, a_, d_), gctx) for _, c, a_, d_ in pending]
        for (j, _, _, d_), (w, vm) in zip(pending, refined):
            targets[j] = (targets[j][0], targets[j][1], w)
            if USE_GROUP_VERTEX and d_ >= RANDOM_MIN_S:      # brief overlaps (legato changes) keep the stage's own vertex choice
                press_v.update(vm)

    if RETREAT_M > 0 and targets:          # the other hand crosses into this hand's area while this hand is idle: step aside
        sgn = 1.0 if side == 'R' else -1.0
        mine_ev = [e for _, e in all_ev]
        for e in oth_ev:
            a1 = e['end']
            if any(m['touch'] <= a1 and m['end'] >= e['touch'] for m in mine_ev):
                continue                        # this hand is busy then: the crossing hand passes over it (CROSS_LIFT_M)
            a0 = max([e['touch'] - 0.15] + [m['end'] + 0.01 for m in mine_ev if m['end'] <= e['touch']])
            prev = [tt for tt in targets if tt[1] <= a0] or targets[:1]
            v = prev[-1][2].copy()
            kx = kb.rest_pos[e['key'], 0]
            if sgn * (kx - v[0]) > -RETREAT_IN_M:   # the other hand's key is inside or past this hand's place
                v[0] = kx + sgn * RETREAT_M
                targets.append((a0, a1, v))
        targets.sort(key=lambda tt: tt[0])
    if SEP_M > 0 and oth_ev:                 # keep the two wrists apart: this hand's wrist stays beyond the other hand's keys by SEP_M
        sg = 1.0 if side == 'R' else -1.0
        fixed = []
        for b0, b1, v in targets:
            near = [kb.rest_pos[e['key'], 0] for e in oth_ev if e['touch'] - SEP_WIN_S <= b1 and e['end'] + SEP_WIN_S >= b0]
            if near:
                xo = max(near) if side == 'R' else min(near)
                v = v.copy(); v[0] = max(v[0], xo + SEP_M) if side == 'R' else min(v[0], xo - SEP_M)
            fixed.append((b0, b1, v))
        targets = fixed
    _tm['C_refine'] = time.perf_counter()
    if RUN_SMOOTH_S > 0 and len(targets) > 2:     # fast passages: the wrist glides along the run, the fingers absorb the rest
        mids = np.array([0.5 * (b0 + b1) for b0, b1, _ in targets]); durs = np.array([b1 - b0 for b0, b1, _ in targets])
        V = np.array([v for _, _, v in targets]); newv = V.copy()
        for j in range(len(targets)):
            if durs[j] >= RUN_FAST_S:
                continue
            dt = np.abs(mids - mids[j]); k = dt <= RUN_SMOOTH_S
            wts = np.maximum(durs[k], 0.01) * (1 - dt[k] / RUN_SMOOTH_S + 1e-3)
            newv[j, [0, 2, 3]] = (wts[:, None] * V[k][:, [0, 2, 3]]).sum(0) / wts.sum()
        targets = [(b0, b1, newv[j]) for j, (b0, b1, _) in enumerate(targets)]

    # ---- step D: wrist path on a 60 Hz grid ---------------------------------------------------
    H_GRID = 2 * step
    tg = t0 + H_GRID * np.arange(int(np.ceil((t1 - t0) / H_GRID)) + 1)
    a = np.empty((len(tg), 6)); rho = np.full(len(tg), 1e-3)
    first, last = targets[0][2], targets[-1][2]
    a[:] = first
    for j, (b0, b1, v) in enumerate(targets):
        m = (tg >= b0) & (tg <= b1)
        a[m] = v; rho[m] = 1.0
        nxt = targets[j + 1] if j + 1 < len(targets) else None
        gap_end = nxt[0] if nxt else t1
        g = (tg > b1) & (tg < gap_end)
        if nxt is not None and g.any():            # between intervals: blend toward the next target, weight ramps up 80 ms early
            s = (tg[g] - b1) / max(gap_end - b1, 1e-6)
            a[g] = v + (nxt[2] - v) * S(s)[:, None]
            rho[g] = 1e-3 + (1 - 1e-3) * S((tg[g] - (gap_end - 0.08)) / 0.08)
        elif nxt is None:
            a[tg > b1] = v
    a[tg < targets[0][0]] = first
    a[tg > targets[-1][1]] = last
    lam = 1.0 / (2 * np.sin(np.pi * FC_HZ * H_GRID)) ** 6
    wg = np.column_stack([solve_wrist(a[:, i], rho, lam) for i in range(6)])
    # lift during hand-level gaps: 12 mm per 100 mm of travel, capped at 30 mm
    for (b0, b1, v), nxt in zip(targets, targets[1:]):
        gap = (tg > b1) & (tg < nxt[0])
        if gap.any():
            d = np.linalg.norm(nxt[2][[0, 2]] - v[[0, 2]])
            s = (tg[gap] - b1) / max(nxt[0] - b1, 1e-6)
            wg[gap, 1] += min(0.12 * d, 0.03) * np.sin(np.pi * s) ** 2
    W = np.column_stack([upsample2(wg[:, i]) for i in range(6)])[:len(times)]   # x, y, z, psi, roll per frame

    _tm['D_path'] = time.perf_counter()
    # ---- step E: fingers -------------------------------------------------------------------
    Rws = [_rw(h, W[i, 3], W[i, 4], W[i, 5]) for i in range(len(times))]
    roll = home[I_ROLL]
    anchors, ev_v = {}, {}
    lifted_wrist = W[:, :3].copy()
    last_release = max(e['end'] for _, e in all_ev)
    lifted_wrist[:, 1] += HOVER_M * S((times - last_release) / DESCENT_S)
    wrist_rotations = np.asarray(Rws)
    Q = np.tile(q_nat[None], (len(times), 1, 1))
    ctx = dict(chain=chain, kb=kb, sch=sch, times=times, events=events, vi=vi, Rws=Rws, W=W, spot=spot, q_nat=q_nat, roll=roll,
               press_v=press_v, wrist_rotations=wrist_rotations, lifted_wrist=lifted_wrist, key_top_max=key_top_max, t0=t0, step=step)
    Q = np.tile(q_nat[None], (len(times), 1, 1))
    anchors, ev_v = {}, {}
    if FINGER_JOBS > 1 and len(all_ev) >= PAR_MIN_EVENTS:     # fingers are independent given the wrist path
        results = list(_pool().map(_finger_stage, range(5), [ctx] * 5))
    else:
        results = [_finger_stage(fi, ctx) for fi in range(5)]
    for fi, (Qf, an, ev) in enumerate(results):
        Q[:, fi] = Qf; anchors.update(an); ev_v.update(ev)
        if not events[fi + 1]:
            mapper = (lambda fn, *a: _pool().map(fn, *a)) if (FINGER_JOBS > 1 and len(all_ev) >= PAR_MIN_EVENTS) else map
            Q[:, fi] = idle_pose(fi, ctx, mapper)
    _tm['E_fingers'] = time.perf_counter()
    info['timing'] = {k: round(v - u, 3) for (k, v), u in zip(list(_tm.items())[1:], list(_tm.values())[:-1])}
    hs.anchors = {k: (v[0], v[1]) for k, v in anchors.items()}
    for fi in range(5):
        X[:, 8 + fi] = Q[:, fi, 0]
        X[:, 13 + 3 * fi] = Q[:, fi, 1]
        X[:, 14 + 3 * fi] = Q[:, fi, 2]
        X[:, 15 + 3 * fi] = np.clip(RATIO[fi] * Q[:, fi, 2], hs.lo[15 + 3 * fi], hs.hi[15 + 3 * fi])
    X[:, :3] = W[:, :3]; X[:, 3] = W[:, 3]; X[:, 4] = W[:, 5]; X[:, 5] = W[:, 4]
    # Once the final key has returned, lift the wrist as the fingers relax.
    last_release = max(e['end'] for _, e in all_ev)
    X[:, 1] += HOVER_M * S((times - last_release) / DESCENT_S)
    X[:, I_ROLL] = roll
    info['anchors'] = {k: [int(v[0]), np.round(v[1], 7).tolist()] for k, v in anchors.items()}
    info['generator'] = 'procedural-0.1'
    return times, X, info


def _finger_stage(fi, c):
    """Step E for one finger (independent of the other fingers given the wrist path); c = context dict. Returns (Q[:, fi], anchors, ev_v)."""
    chain, kb, sch, times, events, vi = c['chain'], c['kb'], c['sch'], c['times'], c['events'], c['vi']
    Rws, W, spot, q_nat, roll = c['Rws'], c['W'], c['spot'], c['q_nat'], c['roll']
    wrist_rotations, lifted_wrist, key_top_max, t0, step = c['wrist_rotations'], c['lifted_wrist'], c['key_top_max'], c['t0'], c['step']
    hs = chain.hs
    f = fi + 1
    anchors, ev_v = {}, {}
    Q = np.tile(q_nat[None], (len(times), 1, 1))
    fi = f - 1
    evs = events[f]
    protected = np.zeros(len(times), dtype=bool)
    qprev = q_nat[fi].copy()
    lo = np.array([hs.lo[8 + fi], hs.lo[13 + 3 * fi], hs.lo[14 + 3 * fi]])
    hi = np.array([hs.hi[8 + fi], hs.hi[13 + 3 * fi], hs.hi[14 + 3 * fi]])

    def ik(i, target, q0, iters=5, v=None):
        return ik_point(chain, fi, Rws[i], W[i, :3], target, q0, lo, hi, vi[fi] if v is None else v, roll, iters)[0]

    def target_at(e, t, lift=0.0):
        R, o = kb.frame(e['key'], sch.key_angle(e['key'], t))
        return o + R @ spot[e['id']] + np.array([0, lift, 0])

    idx = lambda t: int(np.clip(round((t - t0) / step), 0, len(times) - 1))
    seg_end_q, seg_end_t = q_nat[fi].copy(), t0 - 1.0     # release pose of the previous event
    for j, e in enumerate(evs):
        td0 = max(seg_end_t, e['touch'] - DESCENT_S)
        i0, i1 = idx(td0), idx(e['touch'])
        v = vi[fi]                       # contact vertex of this press: the lowest skin point at the touching pose
        if e['id'] in c['press_v']:
            v = c['press_v'][e['id']]
        else:
            for _ in range(3):
                qt = ik(i1, target_at(e, times[i1]), seg_end_q, TOUCH_ITERS, v)
                vn = int(np.argmin(chain.tip(fi, Rws[i1], W[i1, :3], qt, None, roll)[:, 1]))
                if vn == v:
                    break
                v = vn
        ev_v[e['id']] = v
        Rp, op = kb.frame(e['key'], kb.max_angle[e['key']])     # continuation: solve the fully pressed pose first (the wrist search guarantees it is reachable), then rise from it
        q_start, _ = ik_point(chain, fi, Rws[i1], W[i1, :3], op + Rp @ spot[e['id']], seg_end_q, lo, hi, v, roll, 30)
        hov = HOVER_M                    # the approach height the finger can actually reach from its pressed pose (curled fingers cannot rise 8 mm)
        for hov in (HOVER_M, 0.5 * HOVER_M, 0.25 * HOVER_M, 0.0):
            q_pre, err_pre = ik_point(chain, fi, Rws[i0], W[i0, :3], target_at(e, times[i0], hov), q_start if CONTINUATION else seg_end_q, lo, hi, v, roll, TOUCH_ITERS)
            if np.linalg.norm(err_pre) < HOVER_TOL_M:
                break
        # gap: previous release -> pre-touch pose (smooth blend plus a small lift of the proximal joints)
        ga, gb = idx(seg_end_t) if seg_end_t > t0 - 0.5 else 0, i0
        for i in range(ga, gb + 1):
            s = (times[i] - seg_end_t) / max(td0 - seg_end_t, 1e-6) if seg_end_t > t0 - 0.5 else 1.0
            lift = np.array([0.0, -np.radians(6) * np.sin(np.pi * np.clip(s, 0, 1)) ** 2, 0.0])
            Q[i, fi] = seg_end_q + (q_pre - seg_end_q) * S(s) + lift
        if ga > 0 and seg_end_t <= t0 - 0.5:
            Q[:i0 + 1, fi] = q_pre
        protected[i0:idx(e['end']) + 1] = True
        qprev = q_pre
        for i in range(i0 + 1, idx(e['end']) + 1):               # descent, press, hold, release
            t = times[i]
            lift = hov * (1 - S((t - td0) / max(e['touch'] - td0, 1e-6))) if t < e['touch'] else 0.0
            qprev = ik(i, target_at(e, t, lift), qprev, FRAME_IK_ITERS, v)
            Q[i, fi] = qprev
        seg_end_q, seg_end_t = qprev.copy(), e['end']
        anchors[e['id']] = (v, spot[e['id']].copy())
    if not evs:       # idle finger: pose chosen by idle_pose (it needs the pool for its own chunking)
        return Q[:, fi], anchors, ev_v
    if evs:
        ie = idx(seg_end_t)
        for i in range(ie + 1, len(times)):                      # after the last event: relax to the natural pose
            Q[i, fi] = seg_end_q + (q_nat[fi] - seg_end_q) * S((times[i] - seg_end_t) / 0.3)
    if evs:
        free = np.flatnonzero(~protected)
        for gap in np.split(free, np.flatnonzero(np.diff(free) != 1) + 1):
            if not len(gap):
                continue
            blend = np.ones(len(gap))
            if gap[0] > 0:
                blend *= S((times[gap] - times[gap[0] - 1]) / .06)
            if gap[-1] + 1 < len(times):
                blend *= S((times[gap[-1] + 1] - times[gap]) / .06)
            base = Q[gap, fi].copy()
            window = slice(max(0, gap[0] - 3), gap[-1] + 4)
            track = Q[window, fi, 1].copy()
            offset = gap - window.start
            max_step = max(np.radians(8), np.max(np.abs(np.diff(track)), initial=0))
            max_jerk = np.max(np.abs(np.diff(track, n=3)), initial=0)
            best_clearance = -np.inf
            for degrees in range(0, 21, 2):
                poses = base.copy()
                if degrees:
                    poses[:, 1] -= np.minimum(np.radians(degrees), np.maximum(base[:, 1] - lo[1], 0)) * blend
                if degrees:
                    trial = track.copy()
                    trial[offset] = poses[:, 1]
                    if (np.max(np.abs(np.diff(trial)), initial=0) > max_step + 1e-12
                        or np.max(np.abs(np.diff(trial, n=3)), initial=0) > max_jerk + 1e-12):
                        continue
                pts = [chain.tip(fi, Rws[frame], lifted_wrist[frame], pose, None, roll) for frame, pose in zip(gap, poses)]
                keep = [n for n, pt in enumerate(pts) if not (SKIP_FAR and pt[:, 1].min() >= key_top_max + .003)]
                clearance = min_clearance(kb, sch, [pts[n] for n in keep], times[gap[keep]], key_top_max + .003 if SKIP_FAR else None) if keep else np.inf
                if clearance > best_clearance:
                    Q[gap, fi] = poses
                    best_clearance = clearance
                if clearance >= .003:
                    break
    return Q[:, fi], anchors, ev_v


def _rw(h, yaw, roll=0.0, pitch=0.0):
    """Wrist world rotation for forearm yaw, pitch and roll (wrist flex/dev zero), same chain as Hand.fk."""
    Rd = _rk(h._Ky, yaw)[0] @ _rk(h._Kx, pitch)[0] @ _rk(h._Kz, roll)[0]
    return Rd @ h.R_forearm @ h.R_wrist
