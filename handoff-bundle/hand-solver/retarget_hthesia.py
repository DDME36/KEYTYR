"""Put a Hand-thesia 3D skeleton export (external/3D-piano-animator export3d.py JSON) onto our v7 rig.

  .venv-model/Scripts/python.exe handoff-bundle/hand-solver/retarget_hthesia.py external/runs/titanic-60s.json --name titanic-60s-ht

Per frame and hand: wrist orientation from their palm (wrist centre -> middle knuckle, index -> little knuckle),
wrist position so our middle knuckle sits on theirs, then our finger IK puts each fingertip pad on their fingertip,
and the wrist slides by the mean residual of the fingers on keys. Our metrics then judge it like our own motions.
Output: runs-generator/out-hthesia/<name>.motion.json / .report.json (viewer.html?out=runs-generator/out-hthesia&fixture=<name>).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solver  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from gen.generate import RATIO, Chain, S as S_, _rw, ik_point  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from motion import MOTION_VERSION, _bake_chunk, sound_ends  # noqa: E402
from rig import DOF_NAMES, I_ROLL, load_hands  # noqa: E402

TIP = {1: 3, 2: 8, 3: 13, 4: 18, 5: 23}          # their fingertip point per finger
MCP = {2: 5, 3: 10, 5: 20}                         # their knuckles (index, middle, little)
THUMB_W = 4.0                                      # wrist-slide weight of a thumb holding a key
SMOOTH_FRAMES = 3.0                                # wrist path Gaussian sigma in frames (50 ms at 60 fps)
LEAP_RELEASE_M = float(os.environ.get('LEAP_RELEASE_M', 0.05))   # see retarget_file (0 = off)
LEAP_EARLY_MAX_S = 0.15                            # a key is released at most this much early (longer looked like a dropped note)
PLAN_PATH = os.environ.get('PLAN_PATH', '1') == '1'   # whole-song wrist x/z plan before the refine (hand_path.py)
FIX_CROSSINGS = True                               # repair finger crossings in their fingering (fix_crossings)
RAMP_S = 0.25                                      # a finger eases onto its key over this long (0.08 looked like a snap)
CLEAR_M = 0.002                                    # free fingers keep this far above every key
LIFT_MAX_DEG = 30
MIN_SEP_M = 0.13                                   # minimum wrist distance across the keyboard for v7's bulk
COUPLE_DEG = 25.0                                  # max bend difference between a free finger and its tied neighbour
MIDDLE_ABD_DEG = 8.0
PAD_HALF_M = 0.006                                 # keep the pad this far inside the key's side edges
RAISE_MAX_M = 0.012                                # the hand is raised at most this much for free-finger clearance
FINGER_SMOOTH = 1.2                                # final finger-DOF Gaussian sigma in frames (20 ms)
FOREARM_DEV_MAX_DEG = 18.0                         # forearm may point this far from the hand (wrist deviation/flex take the rest)
RAISE_WRIST = True                                 # raise the hand where lifting fingers alone cannot clear the keys
LIFT_SKIP_Y = 0.03                                 # a fingertip this high above the white key tops cannot touch a key
LIFT_SPREAD = 6                                    # frames (100 ms at 60 fps)
PRESS_IK_ITERS = 12                                # IK iterations that land a holding finger's pad on its key
MODE = 'angles'                                    # 'angles': copy finger joint angles; 'tips': put fingertips on theirs


def key_map(d, kb):
    """Their x (m from the lowest key's left edge) -> our scene x, fitted on white-key centres."""
    xs = [(0.5 * (k['x0'] + k['x1']), kb.rest_pos[k['pitch'] - 21, 0]) for k in d['keyboard']['keys'] if not k['black']]
    a, b = np.polyfit([p[0] for p in xs], [p[1] for p in xs], 1)
    return lambda P: np.stack([a * P[..., 0] + b, P[..., 2], -P[..., 1]], -1)   # their y away from player = our -z, their z up = our y


def orient(h, f_loc, l_loc, f_w, l_w, x0):
    """(yaw, roll, pitch) with _rw mapping our palm directions onto theirs (Gauss-Newton, finite differences)."""
    x = np.array(x0, float)
    for _ in range(6):
        def res(v):
            R = _rw(h, v[0], v[1], v[2])
            return np.concatenate([R @ f_loc - f_w, R @ l_loc - l_w])
        r = res(x)
        J = np.stack([(res(x + e) - r) / 1e-5 for e in np.eye(3) * 1e-5], 1)
        dx = np.linalg.lstsq(J, -r, rcond=None)[0]
        x += dx
        if np.abs(dx).max() < 1e-6:
            break
    return x


def _sang(a, b, axis):
    """Signed angle from a to b about axis, both projected onto the plane normal to it."""
    a = a - (a @ axis) * axis; b = b - (b @ axis) * axis
    return float(np.arctan2(np.cross(a, b) @ axis, a @ b))


def finger_measures(W, M, Pp, D, n, l):
    """(abduction, MCP flex, PIP flex) of a finger from its wrist, knuckle, PIP and DIP points and the palm normal / lateral axis."""
    a, b, c = M - W, Pp - M, D - Pp
    return np.array([_sang(a, b, n), _sang(a, b, l), _sang(b, c, l)])


def our_points(chain, f, Rw, pw, q):
    """Our wrist pivot, knuckle, PIP and DIP points (same chain as Chain.tip)."""
    from gen.generate import _rs
    h = chain.h
    local = h.R_joint[f, 0] @ _rs(chain.kf[f][0], q[1]) @ _rs(chain.ka[f], q[0])
    R0 = Rw @ local; P0 = pw + Rw @ h.t_joint[f, 0]
    P1 = P0 + R0 @ h.t_joint[f, 1]; R1 = R0 @ h.R_joint[f, 1] @ _rs(chain.kf[f][1], q[2])
    P2 = P1 + R1 @ h.t_joint[f, 2]
    return pw, P0, P1, P2


def match_angles(chain, f, Rw, pw, target, q0, lo, hi, n, l, iters=4):
    """q (abd, MCP, PIP) whose finger_measures on our rig equal target (Gauss-Newton, finite differences)."""
    q = q0.copy()
    def m(qq):
        return finger_measures(*our_points(chain, f, Rw, pw, qq), n, l)
    for _ in range(iters):
        r = m(q) - target
        J = np.stack([(m(q + e) - m(q)) / 1e-4 for e in np.eye(3) * 1e-4], 1)
        q = np.clip(q - np.linalg.lstsq(J, r, rcond=None)[0], lo, hi)
    return q


def gauss_smooth(A, sigma):
    """Gaussian smoothing along axis 0 (edges padded with the end values)."""
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2); k /= k.sum()
    Ap = np.concatenate([np.repeat(A[:1], r, 0), A, np.repeat(A[-1:], r, 0)])
    return np.stack([np.convolve(Ap[:, j], k, mode='valid') for j in range(A.shape[1])], 1)


def retarget_angles(hs, P, S, fix_tip, clearance=None, P_other=None):
    """Two passes: (1) wrist orientation from their palm, fingers 2-5 from their joint angles, wrist slid so fingers on keys land
    (weights S ramp in and out, no switching); (2) the wrist path is smoothed, then fingers holding keys are blended onto them."""
    h, chain, home = hs.h, Chain(hs), hs.home.copy()
    roll = home[I_ROLL]
    q_nat = np.array([[home[8 + f], home[13 + 3 * f], home[14 + 3 * f]] for f in range(5)])
    lo = np.array([[hs.lo[8 + f], hs.lo[13 + 3 * f], hs.lo[14 + 3 * f]] for f in range(5)])
    hi = np.array([[hs.hi[8 + f], hs.hi[13 + 3 * f], hs.hi[14 + 3 * f]] for f in range(5)])
    Rw0 = _rw(h, home[3], 0.0)
    vi = [int(np.argmin(chain.tip(f, Rw0, home[:3], q_nat[f], None, roll)[:, 1])) for f in range(5)]
    f_loc = h.t_joint[2, 0] / np.linalg.norm(h.t_joint[2, 0])
    l_loc = h.t_joint[4, 0] - h.t_joint[1, 0]; l_loc /= np.linalg.norm(l_loc)
    n_loc = np.cross(f_loc, l_loc); n_loc /= np.linalg.norm(n_loc)
    nf = len(P)
    ANG, PW, QA = np.zeros((nf, 3)), np.zeros((nf, 3)), np.zeros((nf, 5, 3))
    q = q_nat.copy(); ang = np.array([home[3], 0.0, 0.0])
    for i, p in enumerate(P):                                    # pass 1
        c = 0.5 * (p[24] + p[25])
        fw = p[MCP[3]] - c; fw /= np.linalg.norm(fw)
        lw = p[MCP[5]] - p[MCP[2]]; lw /= np.linalg.norm(lw)
        nw = np.cross(fw, lw); nw /= np.linalg.norm(nw)
        ang = orient(h, f_loc, l_loc, fw, lw, ang)
        Rw = _rw(h, *ang)
        pw = p[MCP[3]] - Rw @ h.t_joint[2, 0]
        for f in range(1, 5):
            b = 4 + 5 * (f - 1)
            q[f] = match_angles(chain, f, Rw, pw, finger_measures(c, p[b + 1], p[b + 2], p[b + 3], nw, lw), q[f], lo[f], hi[f], Rw @ n_loc, Rw @ l_loc)
        for _ in range(2):
            res, wts = np.zeros(3), 0.0
            for f in range(5):
                tg = fix_tip(i, f + 1, p[TIP[f + 1]])
                if f == 0:
                    q[0], err = ik_point(chain, 0, Rw, pw, tg, q[0], lo[0], hi[0], vi[0], roll, 6)
                else:
                    err = tg - chain.tip(f, Rw, pw, q[f], vi[f], roll)
                w = 0.05 + S[i, f] * (THUMB_W if f == 0 else 1.0)
                res += w * err; wts += w
            pw = pw + res / wts
        ANG[i], PW[i], QA[i] = ang, pw, q
    if P_other is not None and MIN_SEP_M > 0:
        # our v7 hands are bulkier than the source skeleton: keep the wrists MIN_SEP_M apart across the keyboard,
        # each hand taking half of the shortfall (the other hand's run takes the other half)
        sgn = 1.0 if hs.side == 'R' else -1.0
        other = 0.5 * (P_other[:, 24] + P_other[:, 25])
        mine = 0.5 * (P[:, 24] + P[:, 25])
        short = np.maximum(0.0, MIN_SEP_M - sgn * (mine[:, 0] - other[:, 0]))
        short[np.abs(mine[:, 2] - other[:, 2]) > 0.12] = 0.0     # one hand far behind the other (crossing over): no push
        r = LIFT_SPREAD
        short = np.array([short[max(0, i - r):i + r + 1].max() for i in range(nf)])
        PW[:, 0] += sgn * 0.5 * gauss_smooth(short[:, None], r / 2)[:, 0]
    ANG = gauss_smooth(ANG, SMOOTH_FRAMES); PW = gauss_smooth(PW, SMOOTH_FRAMES)
    QA = gauss_smooth(QA.reshape(nf, 15), SMOOTH_FRAMES / 2).reshape(nf, 5, 3)
    def pass2(PWv):
        X = np.tile(home, (nf, 1))
        for i, p in enumerate(P):
            Rw = _rw(h, *ANG[i]); pw = PWv[i]
            for f in range(5):
                qf = QA[i, f]
                if S[i, f] > 0:      # blend from the copied angles to the landed pose as the finger reaches its key
                    ql, _ = ik_point(chain, f, Rw, pw, fix_tip(i, f + 1, p[TIP[f + 1]]), qf, lo[f], hi[f], vi[f], roll, PRESS_IK_ITERS)
                    qf = qf + S[i, f] * (ql - qf)
                X[i, 8 + f], X[i, 13 + 3 * f], X[i, 14 + 3 * f] = qf
                X[i, 15 + 3 * f] = np.clip(RATIO[f] * qf[2], hs.lo[15 + 3 * f], hs.hi[15 + 3 * f])
            couple(X[i], S[i], hs.lo, hs.hi)
            X[i, :3] = pw; X[i, 3], X[i, 5], X[i, 4] = ANG[i]
        F = X[:, 8:]                              # 3-frame median on finger DOFs: removes single-frame IK flips, keeps fast strikes
        X[1:-1, 8:] = np.median(np.stack([F[:-2], F[1:-1], F[2:]]), axis=0)
        return X
    X = pass2(PW)
    if clearance is not None and LIFT_MAX_DEG > 0:
        X, deficit = lift_free_fingers(hs, X, S, lo, clearance)
        if RAISE_WRIST and deficit.max() > 0:
            # free fingers that could not be lifted enough (MCP extension limit): raise the whole hand by the shortfall,
            # spread and smoothed in time; pressing fingers then reach down again in pass 2
            r = LIFT_SPREAD
            up = np.array([deficit[max(0, i - r):i + r + 1].max() for i in range(nf)])
            PW = PW.copy(); PW[:, 1] += gauss_smooth(np.minimum(up, RAISE_MAX_M)[:, None], r / 2)[:, 0]
            X = pass2(PW)
            X, _ = lift_free_fingers(hs, X, S, lo, clearance)
    if FOREARM_DEV_MAX_DEG > 0 and P is not None:
        X, rw_err = split_forearm(hs, X, P)
        print(f'  forearm split: worst wrist-rotation change {rw_err:.4f}', flush=True)
    if FINGER_SMOOTH > 0:      # removes the last per-frame wobble (ring finger popping straight) without slowing strikes much
        X[:, 8:] = gauss_smooth(X[:, 8:], FINGER_SMOOTH)
    return X, vi


def couple(x, s, lo_d=None, hi_d=None):
    """Middle and ring fingers share a tendon (and the ring finger is half tied to the little finger): a free finger of a
    pair follows its neighbour so their bend never differs by more than COUPLE_DEG; the middle finger barely turns sideways."""
    x[8 + 2] = np.clip(x[8 + 2], -np.radians(MIDDLE_ABD_DEG), np.radians(MIDDLE_ABD_DEG))
    for a, b in ((2, 3), (3, 4)):                 # (middle, ring), (ring, little); finger indices 0..4
        wb, wa = 1.0 - min(1.0, s[b]), 1.0 - min(1.0, s[a])     # 1 = free, 0 = on its key
        for j in (13, 14):                        # MCP and PIP flex
            ia, ib = j + 3 * a, j + 3 * b
            d = x[ib] - x[ia]; lim = np.radians(COUPLE_DEG)
            if abs(d) > lim:
                over = d - np.sign(d) * lim
                if wb >= wa:
                    x[ib] -= wb * over
                else:
                    x[ia] += wa * over
        for f in (a, b):
            v = RATIO[f] * x[14 + 3 * f]
            x[15 + 3 * f] = np.clip(v, lo_d[15 + 3 * f], hi_d[15 + 3 * f]) if (lo_d is not None and hi_d is not None) else v


def split_forearm(hs, X, P):
    """Our rig turned the forearm together with the hand (wrist flex/deviation 0), so with a turned hand both forearms
    swing toward the body centre and meet. Here the forearm follows the source forearm's direction (yaw, limited to
    FOREARM_DEV_MAX_DEG away from the hand) and the wrist flex/deviation DOFs (6, 7) keep the hand rotation unchanged."""
    from rig import _rk
    h = hs.h
    nf = len(X)
    def ang_xz(v):
        return np.arctan2(v[0], v[2])
    yf = np.zeros(nf)
    for i in range(nf):
        k = h.fk(X[i])
        ours = k['wrist_p'] - k['forearm_p']; theirs = 0.5 * (P[i, 24] + P[i, 25]) - P[i, 26]
        d = np.arctan2(np.sin(ang_xz(theirs) - ang_xz(ours)), np.cos(ang_xz(theirs) - ang_xz(ours)))
        yf[i] = X[i, 3] + np.clip(d, -np.radians(FOREARM_DEV_MAX_DEG), np.radians(FOREARM_DEV_MAX_DEG))
    yf = gauss_smooth(yf[:, None], 2 * SMOOTH_FRAMES)[:, 0]
    lo6, hi6, lo7, hi7 = hs.lo[6], hs.hi[6], hs.hi[7] * 0 + hs.lo[7], hs.hi[7]
    worst = 0.0
    for i in range(nf):
        target = h.fk(X[i])['wrist_R']
        v = np.array([X[i, 5], 0.0, 0.0])               # forearm roll, wrist flex, wrist deviation
        def R_of(v):
            x = X[i].copy(); x[3] = yf[i]; x[5], x[6], x[7] = v
            return h.fk(x)['wrist_R']
        for _ in range(6):
            r = (R_of(v) - target).ravel()
            J = np.stack([((R_of(v + e) - target).ravel() - r) / 1e-5 for e in np.eye(3) * 1e-5], 1)
            v = v - np.linalg.lstsq(J, r, rcond=None)[0]
            v[1] = np.clip(v[1], lo6, hi6); v[2] = np.clip(v[2], lo7, hi7)
        X[i, 3] = yf[i]; X[i, 5], X[i, 6], X[i, 7] = v
        worst = max(worst, float(np.abs(R_of(v) - target).max()))
    return X, worst


def lift_free_fingers(hs, X, S, lo, clearance):
    """A finger that is not on its way to / holding a key must keep CLEAR_M from every key with its whole length (collision
    spheres of all three segments plus the tip skin; our v7 fingers are longer and thicker than the source skeleton's).
    Per frame: the smallest MCP extension (3 deg steps) that clears it; the lifts are then spread over time (start early,
    end late) and smoothed so a finger never pops up."""
    nf = len(X); lift = np.zeros((nf, 5)); deficit = np.zeros(nf)
    for i in range(nf):
        for f in range(5):
            if S[i, f] >= 0.5:
                continue
            m = hs.sph_f == f
            for deg in range(0, LIFT_MAX_DEG + 1, 3):
                xx = X[i].copy(); xx[13 + 3 * f] = max(xx[13 + 3 * f] - np.radians(deg), lo[f][1])
                k, tips, _, sph = hs.geometry(xx)
                pts = np.vstack([sph[m], tips[f]]); rad = np.concatenate([hs.sph_r[m], np.zeros(len(tips[f]))])
                if (pts[:, 1] - rad).min() > LIFT_SKIP_Y or clearance(i, pts, rad) >= CLEAR_M:
                    lift[i, f] = np.radians(deg)
                    break
            else:
                lift[i, f] = np.radians(LIFT_MAX_DEG)
                deficit[i] = max(deficit[i], CLEAR_M - clearance(i, pts, rad))
    r = LIFT_SPREAD                               # running max over +-r frames, then Gaussian: lift starts before the contact would
    lift = np.stack([lift[max(0, i - r):i + r + 1].max(0) for i in range(nf)])
    lift = gauss_smooth(lift, r / 2)
    for f in range(5):
        X[:, 13 + 3 * f] = np.maximum(X[:, 13 + 3 * f] - lift[:, f], lo[f][1])
    return X, deficit


def retarget_side(hs, P, on_key, fix_tip=None):
    """P: (frames, 27, 3) their points in our scene; on_key: (frames, 5) fingertip near a key top. Returns DOF frames."""
    h, chain, home = hs.h, Chain(hs), hs.home.copy()
    roll = home[I_ROLL]
    q_nat = np.array([[home[8 + f], home[13 + 3 * f], home[14 + 3 * f]] for f in range(5)])
    lo = np.array([[hs.lo[8 + f], hs.lo[13 + 3 * f], hs.lo[14 + 3 * f]] for f in range(5)])
    hi = np.array([[hs.hi[8 + f], hs.hi[13 + 3 * f], hs.hi[14 + 3 * f]] for f in range(5)])
    Rw0 = _rw(h, home[3], 0.0)
    vi = [int(np.argmin(chain.tip(f, Rw0, home[:3], q_nat[f], None, roll)[:, 1])) for f in range(5)]   # pad vertex
    f_loc = h.t_joint[2, 0] / np.linalg.norm(h.t_joint[2, 0])
    l_loc = h.t_joint[4, 0] - h.t_joint[1, 0]; l_loc /= np.linalg.norm(l_loc)
    n_loc = np.cross(f_loc, l_loc); n_loc /= np.linalg.norm(n_loc)
    X = np.tile(home, (len(P), 1)); q = q_nat.copy(); ang = np.array([home[3], 0.0, 0.0])
    for i, p in enumerate(P):
        c = 0.5 * (p[24] + p[25])
        fw = p[MCP[3]] - c; fw /= np.linalg.norm(fw)
        lw = p[MCP[5]] - p[MCP[2]]; lw /= np.linalg.norm(lw)
        ang = orient(h, f_loc, l_loc, fw, lw, ang)
        Rw = _rw(h, *ang)
        pw = p[MCP[3]] - Rw @ h.t_joint[2, 0]
        if MODE == 'angles':        # fingers 2-5 copy their joint angles; the thumb and the wrist slide still use the tips
            nw = np.cross(fw, lw); nw /= np.linalg.norm(nw)
            for f in range(1, 5):
                b = 4 + 5 * (f - 1)
                tgt = finger_measures(c, p[b + 1], p[b + 2], p[b + 3], nw, lw)
                q[f] = match_angles(chain, f, Rw, pw, tgt, q[f], lo[f], hi[f], Rw @ n_loc, Rw @ l_loc)
            for _ in range(2):
                res, wts = np.zeros(3), 0.0
                for f in range(5):
                    tg = fix_tip(i, f + 1, p[TIP[f + 1]]) if fix_tip else p[TIP[f + 1]]
                    if f == 0:
                        q[0], err = ik_point(chain, 0, Rw, pw, tg, q[0], lo[0], hi[0], vi[0], roll, PRESS_IK_ITERS if on_key[i, 0] else 6)
                    else:
                        err = tg - chain.tip(f, Rw, pw, q[f], vi[f], roll)
                    w = (THUMB_W if f == 0 else 1.0) if on_key[i, f] else 0.05   # the thumb has the least reach slack
                    res += w * err; wts += w
                pw = pw + res / wts
            for f in range(0, 5):           # final correction so pressing pads (thumb included) land on their keys
                if on_key[i, f]:
                    tg = fix_tip(i, f + 1, p[TIP[f + 1]]) if fix_tip else p[TIP[f + 1]]
                    q[f], _ = ik_point(chain, f, Rw, pw, tg, q[f], lo[f], hi[f], vi[f], roll, PRESS_IK_ITERS)
            X[i, :3] = pw; X[i, 3], X[i, 5], X[i, 4] = ang
            for f in range(5):
                X[i, 8 + f], X[i, 13 + 3 * f], X[i, 14 + 3 * f] = q[f]
                X[i, 15 + 3 * f] = np.clip(RATIO[f] * q[f, 2], hs.lo[15 + 3 * f], hs.hi[15 + 3 * f])
            continue
        for _ in range(3):
            res, wts = np.zeros(3), 0.0
            for f in range(5):
                tg = fix_tip(i, f + 1, p[TIP[f + 1]]) if fix_tip else p[TIP[f + 1]]
                q[f], err = ik_point(chain, f, Rw, pw, tg, q[f], lo[f], hi[f], vi[f], roll, 6)
                w = 1.0 if on_key[i, f] else 0.05
                res += w * err; wts += w
            pw = pw + res / wts                   # err = target - tip: move the hand toward the targets
        X[i, :3] = pw; X[i, 3], X[i, 5], X[i, 4] = ang
        for f in range(5):
            X[i, 8 + f], X[i, 13 + 3 * f], X[i, 14 + 3 * f] = q[f]
            X[i, 15 + 3 * f] = np.clip(RATIO[f] * q[f, 2], hs.lo[15 + 3 * f], hs.hi[15 + 3 * f])
    return X, vi


CROSS_WIN_S = 0.25   # a non-thumb finger released less than this long ago still blocks crossings


def fix_crossings(notes, allow_restrike=False):
    """Their fingering sometimes sends a finger past a neighbour (ring under the middle to its left: Titanic 34.6 s). A
    non-thumb finger landing on the wrong side of another non-thumb finger's key (held, or released < CROSS_WIN_S ago),
    is moved to a free finger. In the restrike trial, a released key can use another finger. Returns (notes, changes)."""
    out, changes = [dict(n) for n in notes], []
    for s in ('L', 'R'):
        m = -1 if s == 'L' else 1                      # position along the hand, thumb side first
        last = {}                                      # finger -> (pos, end)
        hn = sorted((n for n in out if n['hand'] == s and n['finger']), key=lambda n: (n['start'], m * n['pitch']))
        for n in hn:
            p, t = m * n['pitch'], n['start']
            sim = [o for o in hn if o is not n and abs(o['start'] - t) < 0.035]

            def ok(f):
                if f in last and last[f][1] > t + 0.005 and last[f][0] != p:
                    return False                       # still holding another key
                for o in sim:
                    if o['finger'] == f and o['pitch'] != n['pitch']:
                        return False
                    if (p - m * o['pitch']) * (f - o['finger']) < 0:
                        return False
                for g, (q, end) in last.items():
                    if g != f and 1 not in (f, g) and end >= t - CROSS_WIN_S and ((p - q) * (f - g) < 0 or (p == q and (not allow_restrike or end > t + .005))):
                        return False
                return True
            f0 = n['finger']
            if not ok(f0):
                f = next((f for f in sorted(range(1, 6), key=lambda f: (abs(f - f0), f)) if ok(f)), f0)
                if f != f0:
                    changes.append((round(t, 2), s, n['pitch'], f0, f)); n['finger'] = f
            last[n['finger']] = (p, min(n['release'], n['end']) if allow_restrike else n['end'])
    return out, changes


TUNABLE = ('SMOOTH_FRAMES', 'RAMP_S', 'PRESS_IK_ITERS', 'THUMB_W', 'CLEAR_M', 'LIFT_SPREAD', 'RAISE_MAX_M', 'FINGER_SMOOTH',
           'MIN_SEP_M', 'COUPLE_DEG', 'MIDDLE_ABD_DEG', 'PAD_HALF_M', 'FOREARM_DEV_MAX_DEG')


def set_params(params):
    """Override module constants (the auto-tuner's knobs)."""
    g = globals()
    for k, v in (params or {}).items():
        if k not in TUNABLE:
            raise KeyError(k)
        g[k] = type(g[k])(v) if isinstance(g[k], int) and not isinstance(v, int) and float(v).is_integer() else v


def reserve_finger_travel(notes, assignments, keyboard):
    """Reserve key-to-key travel after physical release, keeping the MIDI sound schedule separate."""
    groups = {}
    for n in notes:
        a = assignments[n['id']]
        groups.setdefault((a['hand'], a['finger']), []).append(n)
    trimmed = {}
    for group in groups.values():
        group.sort(key=lambda n:n['on'])
        for old,new in zip(group,group[1:]):
            if old['pitch']==new['pitch'] or new['on']<=old['on']:
                continue
            distance = abs(keyboard.rest_pos[keyboard.index(new['pitch']),0] -
                           keyboard.rest_pos[keyboard.index(old['pitch']),0])
            travel = np.clip(distance/.65,.035,.12)
            free_at = new['on']-solver.press_time(new['velocity'])-travel
            off = max(old['on']+.03, old['off']-.09, free_at)
            if off < old['off']:
                trimmed[old['id']] = old['off']-off
                old['off'] = float(off)
    return trimmed


def retarget_file(export, name=None, out='runs-generator/out-hthesia', do_eval=True, start=None, end=None, mode='angles', quiet=False,
                  refine=False, init_cache=None, mesh=False, anticipate=True, allow_restrike=False, fit_pad=False, clear_free=False, stabilize_holds=None, reserve_travel=False, anatomical=False, hold_lock=False, calm_arm=False, natural_hand=False, rig='v7', articulate=False, iters=None):
    """Retarget a Hand-thesia export (optionally only song time [start, end)) onto rig (v7/v8); returns (motion, report, ctx).
    refine: GPU whole-trajectory refinement of both hands (gpu_refine.py). init_cache: .npz of the unrefined DOF frames
    (written when missing, loaded when present: refinement experiments skip the slow per-frame retarget)."""
    global MODE
    MODE = mode
    d = json.load(open(export)) if isinstance(export, (str, Path)) else export
    if start is not None or end is not None:
        fps_ = d['fps']; i0 = max(0, int(round(((start or d['t0']) - d['t0']) * fps_)))
        i1 = min(d['frames'], int(round(((end if end is not None else 1e9) - d['t0']) * fps_)) + 1)
        d = dict(d, t0=d['t0'] + i0 / fps_, frames=i1 - i0,
                 hands={h: dict(v, frames=v['frames'][i0:i1]) for h, v in d['hands'].items()},
                 notes=[n for n in d['notes'] if d['t0'] + i0 / fps_ + 0.3 <= n['start']])
    kb = Keyboard(); hands, *_ = load_hands(kb.layout, rig); overlay = load_overlay(hands)
    is_own = str(d.get('source', '')).startswith('own_gen')
    src_tag = 'own_gen.py (pure code)' if is_own else 'hand-thesia 3D'
    to_ours = key_map(d, kb)
    fps, t0, nf = d['fps'], d['t0'], d['frames']
    t_end = t0 + (nf - 1) / fps
    src_notes, crossings = fix_crossings(d['notes'], allow_restrike) if FIX_CROSSINGS else (d['notes'], [])
    if crossings and not quiet:
        print(f'  fingering: {len(crossings)} crossing notes moved (t, hand, pitch, from, to): {crossings}', flush=True)
    notes, assign, sound = [], {}, []
    for k, n in enumerate(src_notes):
        if n['start'] >= t_end - 0.05 or n['hand'] not in ('L', 'R') or not n['finger']:
            continue
        nid = f'h{k:05d}'
        s_on = float(n.get('soundStart', n['start']))
        s_off = float(n.get('soundEnd', n['end']))
        # the key is held while their finger holds it (they let go early when the hand must move on; the pedal keeps the sound),
        # while audio keeps the original musical onset/offset (separated from physical rolled-chord strikes).
        notes.append({'id': nid, 'pitch': n['pitch'], 'on': n['start'], 'off': max(n['start'] + 0.03, min(n['release'], n['end'], t_end - 0.05)), 'velocity': n['velocity'] / 127, 'channel': n.get('channel', 0)})
        s_on_c = min(s_on, t_end - 0.05)
        sound.append({'id': nid, 'pitch': n['pitch'], 'on': s_on_c, 'off': max(s_on_c + 0.02, min(s_off, t_end - 0.05)), 'velocity': n['velocity'] / 127, 'channel': n.get('channel', 0)})
        assign[nid] = {'hand': n['hand'], 'finger': n['finger'], 'status': 'repaired' if n['finger'] != d['notes'][k]['finger'] else 'ok', 'source': src_tag}
    pedals = [{'t': pe[0], 'channel': pe[3] if len(pe) > 3 else 0, 'controller': pe[1], 'value': pe[2]} for pe in d.get('pedals', []) if pe[0] <= t_end and pe[1] == 64]
    travel_releases = reserve_finger_travel(notes, assign, kb) if reserve_travel else {}
    sch = solver.Schedule(notes, assign, kb)
    times = t0 + np.arange(nf) / fps
    c = time.perf_counter()
    out_hands, dofs = {}, {}
    Xs, vis, hss = {}, {}, {}
    fsig = np.array([n['finger'] or 0 for n in src_notes])   # same signature as own_gen's cache (no None: plain int array)
    cached = np.load(init_cache) if init_cache and Path(init_cache).exists() else None
    if cached is not None and ('fsig' not in cached or not np.array_equal(cached['fsig'], fsig)):
        cached = None                                # made with another fingering: recompute
    for s in ('L', 'R'):
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        if cached is not None:
            X, vi = cached[s], [int(v) for v in cached['vi_' + s]]
        elif s in d['hands']:
            P = to_ours(np.array(d['hands'][s]['frames']).reshape(nf, 27, 3))
            on_key = np.stack([P[:, TIP[f], 1] < 0.016 for f in range(1, 6)], 1)   # tip below a black-key top + 3.5 mm
            S = np.zeros((nf, 5)); key_of = {}   # pull of each finger onto its key (our schedule: the keys move on it), ramped
            for f in range(1, 6):
                for e in sch.finger[s][f]:
                    for i in range(max(0, int(np.ceil((e['touch'] - RAMP_S - t0) * fps))), min(nf, int((e['end'] + RAMP_S - t0) * fps) + 1)):
                        tt = times[i]
                        if tt < e['touch']:
                            w = float(S_(1 - (e['touch'] - tt) / RAMP_S))
                        elif tt > e['end']:
                            w = float(S_(1 - (tt - e['end']) / RAMP_S))
                        else:
                            w = 1.0
                        if w >= S[i, f - 1]:
                            S[i, f - 1] = w; key_of[(i, f)] = e['key']
            on_key = S >= 1.0

            def fix_tip(i, f, tip, s=s):
                """Pull a finger's target into our key's contact region, on the key surface at its current angle, by its ramp weight
                (their keys are 13 % shorter, so their front-edge contact spots fall outside ours)."""
                ki = key_of.get((i, f))
                if ki is None:
                    return tip
                R, o = kb.frame(ki, sch.key_angle(ki, times[i]))
                loc = R.T @ (tip - o)
                lo_, hi_ = kb.region_lo[ki], kb.region_hi[ki]
                mx = min(PAD_HALF_M, 0.45 * (hi_[0] - lo_[0]))
                loc[0] = np.clip(loc[0], lo_[0] + mx, hi_[0] - mx)
                loc[2] = np.clip(loc[2], lo_[2] + 0.002, hi_[2] - 0.002)
                loc[1] = lo_[1]
                return tip + S[i, f - 1] * (o + R @ loc - tip)
            def clearance(i, pts, rad):
                keys = kb.near(pts[:, 0].min() - .012, pts[:, 0].max() + .012)
                return kb.signed_distance(pts, rad, keys, sch.angles(keys, times[i])).min() if len(keys) else np.inf
            o_ = 'L' if s == 'R' else 'R'
            P_other = to_ours(np.array(d['hands'][o_]['frames']).reshape(nf, 27, 3)) if o_ in d['hands'] else None
            X, vi = retarget_angles(hs, P, S, fix_tip, clearance if os.environ.get('HAND_RT_LIFT', '1') == '1' else None, P_other) if MODE == 'angles' else retarget_side(hs, P, on_key, fix_tip)
        else:
            X, vi = np.tile(hs.home, (nf, 1)), [0] * 5
        Xs[s], vis[s], hss[s] = X, vi, hs
    if init_cache and cached is None:
        np.savez(init_cache, **Xs, **{'vi_' + s: np.array(v) for s, v in vis.items()}, fsig=fsig)
    refine_hist = None
    path_stats = None
    if PLAN_PATH:
        import hand_path
        path, path_stats = hand_path.plan(sch, kb, times, Xs, quiet=quiet)
        if LEAP_RELEASE_M > 0:
            # At a big leap the finger cannot hold its key while the hand leaves (the refine then pinned the hand and it
            # raced 18-20 mm/frame afterwards). Like a pianist, let go early: the key is released when the planned wrist
            # has moved LEAP_RELEASE_M away from where it was at the strike. The sound keeps its length (sound list).
            side_of = {nid: a['hand'] for nid, a in assign.items()}
            early = []
            for n in notes:
                px = path[side_of[n['id']]][:, 0]
                i0 = int(np.clip(round((n['on'] - t0) * fps), 0, nf - 1)); i1 = int(np.clip(round((n['off'] - t0) * fps), i0, nf - 1))
                far = np.where(np.abs(px[i0:i1 + 1] - px[i0]) > LEAP_RELEASE_M)[0]
                if len(far):
                    off = max(n['on'] + 0.05, n['off'] - LEAP_EARLY_MAX_S, t0 + (i0 + far[0]) / fps)
                    if off < n['off'] - 1e-6:
                        early.append((n['id'], round(n['off'] - off, 2))); n['off'] = off
            if early:
                sch = solver.Schedule(notes, assign, kb)
                for hs_ in hss.values():
                    hs_.s = sch
                path, path_stats = hand_path.plan(sch, kb, times, Xs, quiet=True)
                path_stats['earlyRelease'] = early
                if not quiet:
                    print(f'  leaps: {len(early)} notes released early (id, seconds): {early}', flush=True)
        Xs = hand_path.apply(Xs, path)
    v5_plan = d.get('_v5_plan') if isinstance(d, dict) else None
    if refine:
        from gpu_refine import refine as gpu_refine_
        Xs, refine_hist = gpu_refine_(hss, Xs, sch, kb, times, quiet, iters=iters, planned=PLAN_PATH, anatomical=anatomical, hold_lock=hold_lock, calm_arm=calm_arm, articulate=articulate, natural_hand=natural_hand, v5_plan=v5_plan)
    anchor_sets = {}
    for s in ('L', 'R'):
        X, vi, hs = Xs[s], vis[s], hss[s]
        anchors = {}
        for f in range(1, 6):
            for e in sch.finger[s][f]:
                i = int(np.clip(round((e['on'] - t0) * fps), 0, nf - 1))
                R, o = kb.frame(e['key'], sch.key_angle(e['key'], e['on']))
                fk = hands[s].fk(X[i])
                tips_i = fk['p'][f - 1, 2] + hs.tips[f - 1] @ fk['R'][f - 1, 2].T
                loc_i = (tips_i - o) @ R
                v = int(np.argmin(loc_i[:, 1]))
                anchors[e['id']] = [v, np.round(loc_i[v], 7).tolist()]
        anchor_sets[s] = anchors
    anticipation_result = {}
    if anticipate:
        from anticipation import prepare_performance
        Xs = prepare_performance(hss,Xs,anchor_sets,sch,kb,times,fit_pad=fit_pad,stabilize_holds=stabilize_holds,decision=anticipation_result,anatomical=anatomical)
    if clear_free:
        from free_pad_clearance import clear_free_pads
        for s in hands:
            Xs[s] = clear_free_pads(hss[s], Xs[s], times, sch.key_angle, sch.finger[s])
    for s in ('L','R'):
        X, anchors = Xs[s], anchor_sets[s]
        trans, rots = _bake_chunk(hands[s], X)
        rots = np.array(rots)
        for i in range(1, len(rots)):
            flip = (rots[i] * rots[i - 1]).sum(-1) < 0
            rots[i, flip] *= -1
        dofs[s] = X
        out_hands[s] = {'bones': hands[s].bone_order, 'forearmTranslationM': np.round(np.array(trans), 6).tolist(),
                        'localRotations': np.round(rots.reshape(nf, -1), 6).tolist(), 'dofs': np.round(X, 7).tolist(),
                        'keyframes': {'t': [], 'count': 0}, 'solveInfo': {'anchors': anchors, 'source': src_tag}}
    wall = time.perf_counter() - c
    key_idx = sch.keys
    key_angles_rad = sch.angles_matrix(key_idx, times) if hasattr(sch, 'angles_matrix') else np.array([[sch.key_angle(int(k), t) for k in key_idx] for t in times])
    motion = {'version': MOTION_VERSION,
              'metadata': dict({'rigRevision': overlay['rigRevision'], 'keyboardRevision': kb.revision, 'source': str(export) if isinstance(export, (str, Path)) else 'in-memory export',
                           'dofNames': list(DOF_NAMES), 'settings': {'generator': 'own_gen.py (pure code)' if is_own else 'hand-thesia-3d retarget', 'rig': rig, 'anatomicalRefinement': bool(anatomical and refine), 'holdLock': bool(hold_lock and refine), 'calmArm': bool(calm_arm and refine), 'articulateRepeats': bool(articulate and refine), 'naturalHand': bool(natural_hand and refine), 'anticipatePose': anticipate, 'allowRestrike': allow_restrike, 'fitPad': fit_pad, 'clearFreePads': clear_free, 'stabilizeHolds': stabilize_holds, 'physicalTravelReleases': travel_releases, 'restrikeAudioPolicy': 'preserve_source_off', 'anticipationResult': anticipation_result}},
                           **({'planAdvisories': d['planAdvisories']} if d.get('planAdvisories') else {}),
                           **({'v5Plan': {s: v5_plan[s]['stats'] for s in v5_plan if v5_plan[s].get('active')}} if v5_plan else {})),
              't0': t0, 'step': 1 / fps, 'frameCount': nf, 'rootTranslationM': kb.layout['handSceneTranslationM'], 'hands': out_hands,
              'keys': {'ids': [f'Key{k + 21}' for k in key_idx],
                       'anglesRad': np.round(key_angles_rad, 6).tolist(),
                       'hinge': 'rotation about key-local +X through motion.pivotLocalM; +angle = front edge down'},
              'assignments': assign, 'planWarnings': sch.warnings,
              'contacts': [{'noteId': e['id'], 'hand': s, 'finger': f, 'keyId': f'Key{e["key"] + 21}',
                            'phases': {'approach': [e['touch'] - solver.TAU_APPROACH, e['touch']], 'press': [e['touch'], e['on']],
                                       'hold': [e['on'], e['off']], 'release': [e['off'], e['end']]}}
                           for s in ('L', 'R') for f in range(1, 6) for e in sch.finger[s][f]],
              'notes': sound,                     # audio: MIDI note-off (the key may rise earlier, see physical notes)
              'pedals': pedals,
              'soundEnd': sound_ends(sound, pedals), 'timing': {'retargetWall': wall}, 'refine': refine_hist, 'handPath': path_stats}
    if not quiet:
        print(f'{len(notes)} notes, {nf} frames, retarget {wall:.1f} s', flush=True)
    import run
    run.OUT = HERE / out
    report = {'preview': True, 'previewLabel': 'พรีวิวท่ามือ (ยังไม่ได้รันตรวจละเอียด)', 'notes': len(notes), 'solveWallS': wall}
    ctx = {'schedule': sch, 'hands': hands, 'kb': kb, 'overlay': overlay, 'dofFrames': dofs, 'times': times}
    if do_eval:
        from metrics import evaluate
        report = evaluate(motion, ctx, mesh=mesh)
        run.classify_contacts(motion, report)
        errs = sorted(v['maxErrMm'] for v in report['contactPerNote'].values())
        report.update(solveWallS=wall, notes=len(notes), expect='Hand-thesia 3D motion retargeted onto v7')
        if not quiet:
            print(json.dumps({'within1_5mm': f"{sum(e <= 1.5 for e in errs)}/{len(errs)}", 'contactP50Mm': round(errs[len(errs) // 2], 2),
                              'contactP90Mm': round(errs[int(len(errs) * .9)], 2), 'contactMaxMm': round(errs[-1], 1),
                              'timingMaxMs': report['noteOnTimingMs']['maxAbs'], 'neverReached': len(report['noteOnTimingMs']['neverReached']),
                              'handHandMm': round(report['penetrationProxyMm']['hands']['depthMm'], 1),
                              'fingerFingerMm': round(report['penetrationProxyMm']['finger']['depthMm'], 1), 'slipMm': round(report['holdSlipMm'], 1)}), flush=True)
    if name:
        run.write(name, report, motion)
        if not quiet:
            print('wrote', run.OUT / f'{name}.motion.json')
    return motion, report, ctx


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('export'); ap.add_argument('--name', required=True)
    ap.add_argument('--out', default='runs-generator/out-hthesia'); ap.add_argument('--no-eval', action='store_true'); ap.add_argument('--mode', default='angles', choices=('angles', 'tips'))
    ap.add_argument('--start', type=float); ap.add_argument('--end', type=float); ap.add_argument('--params', help='JSON file of tuned constants (autotune_retarget.py best.json)')
    ap.add_argument('--refine', action='store_true', help='GPU whole-trajectory refinement (gpu_refine.py, needs .venv-gpu)')
    ap.add_argument('--anatomical', action='store_true', help='Use directional finger flexion, rest coupling and prepared strikes in GPU refinement')
    ap.add_argument('--init-cache', help='.npz cache of the unrefined DOF frames')
    ap.add_argument('--reserve-travel', action='store_true', help='Allow a physical release before the same finger travels between keys')
    ap.add_argument('--stabilize-holds', action=argparse.BooleanOptionalAction, default=None, help='Score drift through release and regularize wrist acceleration')
    ap.add_argument('--fit-pad', action='store_true', help='Trial contact footprint placement')
    ap.add_argument('--clear-free-pads', action='store_true', help='Trial free fingertip clearance')
    ap.add_argument('--allow-restrike', action='store_true', help='Trial released-key finger substitution')
    ap.add_argument('--no-anticipation', action='store_true', help='Generate the historical baseline for comparison')
    a = ap.parse_args()
    if a.params:
        set_params(json.load(open(a.params))['params'])
    retarget_file(a.export, a.name, a.out, not a.no_eval, a.start, a.end, a.mode, refine=a.refine or a.anatomical, anatomical=a.anatomical, init_cache=a.init_cache, anticipate=not a.no_anticipation, allow_restrike=a.allow_restrike, fit_pad=a.fit_pad, clear_free=a.clear_free_pads, stabilize_holds=a.stabilize_holds, reserve_travel=a.reserve_travel)
