"""Forearm angle from a seated arm, without moving the hand.

arm_model.py places the elbow (shoulder by the seat, upper arm hanging close to the body); this pass turns each
forearm toward it (forearm yaw) and lets the wrist take the turn up with forearm roll (pronation / supination), wrist
flex and wrist deviation, so the hand frame and the wrist position stay as the solver left them: fingers, pads and
key contact do not change. Where the joint limits cannot absorb the whole turn the forearm stops short; the hand
still does not move.

Default since 2026-11-26 (off: KEYTYR_EXP=noarmangle). Before: forearms within -3..+4.5 deg wherever the hand played (Fujii full),
so a right hand playing left of its shoulder still had a straight, parallel forearm. The same elbow target as a refine
cost ('elbowik') turned the forearms the right way but cost spirit within 0.947 -> 0.912 (tasks/variant-bench-ek.json).
"""
import os

import numpy as np
import torch

import arm_model

# Default since 2026-11-26 (user OK; off: KEYTYR_EXP=noarmangle). Boyd fast check identical with and without
# (within 0.979, contactMax 1.56, slip 6.85), finger points moved <= 0.0001 mm (MASTER-PLAN-LOG 2026-11-26 02:30).
_EXP_TOKENS = {x.strip() for x in os.environ.get('KEYTYR_EXP', '').split(',')}
ARMANGLE = 'noarmangle' not in _EXP_TOKENS
TORSO_SWAY = 'notorsosway' not in _EXP_TOKENS
TORSO_SIGMA_S = 0.55         # heavy lag: the seated upper body follows phrase-level hand drift, not fast runs
TORSO_FOLLOW_X = 0.28        # share of the two hands' midpoint shift carried by leaning sideways
TORSO_MAX_X_M = 0.14         # clamp lean at +-14 cm
TORSO_MAX_Z_M = 0.025        # slight forward lean (-Z) when reaching wide or far toward bass/treble
MAX_TILT_DEG = 42.0          # what the forearm yaw (+-40 deg) can reach
SMOOTH_S = 0.12              # the forearm turn is smoothed in time before the wrist is solved exactly
# The rig bounds wrist deviation at +-20 deg; a forearm coming in from the elbow needs ulnar deviation (toward the little
# finger, + for R / - for L here), which a real wrist has to about 30-35 deg. With 20 the right hand's forearm stayed at
# -6.6 deg against a -30.6 target on Boyd (70 % of frames at the bound). This pass alone allows 32.
ULNAR_DEV_DEG = 32.0
YAW, ROLL, FLEX, DEV = 3, 5, 6, 7
CHUNK = 4096
H = 1e-3                     # finite-difference step (rad)


def _rot_err_deg(R, R0):
    """Small rotation between R and R0 as a vector (deg); exact enough near zero, which is where it is driven."""
    E = R @ R0.transpose(-1, -2)
    v = 0.5 * torch.stack([E[:, 2, 1] - E[:, 1, 2], E[:, 0, 2] - E[:, 2, 0], E[:, 1, 0] - E[:, 0, 1]], 1)
    return torch.rad2deg(v)


def _tilt_deg(th, X):
    _, pf, _, pw, _, _ = th.fk(X)
    fa = pw - pf
    return torch.rad2deg(torch.atan2(fa[:, 0], (-fa[:, 2]).clamp_min(1e-4)))


def _solve(th, X, Rw0, free, tgt, lo, hi, iters=10, w_rot=100.0):
    """Gauss-Newton per frame on the dofs in `free`: hand frame equal to Rw0, forearm tilt toward tgt (if given)."""
    def residual(Y):
        r = w_rot * _rot_err_deg(th.fk(Y)[2], Rw0)
        return r if tgt is None else torch.cat([r, (_tilt_deg(th, Y) - tgt)[:, None]], 1)
    eye = torch.eye(len(free), dtype=X.dtype, device=X.device)
    for _ in range(iters):
        r = residual(X)
        cols = []
        for j in free:
            Y = X.clone()
            Y[:, j] += H
            cols.append((residual(Y) - r) / H)
        J = torch.stack(cols, -1)                                       # (n, residuals, free)
        A = J.transpose(1, 2) @ J + 1e-6 * eye
        dz = torch.linalg.solve(A, -(J.transpose(1, 2) @ r[..., None]))[..., 0]
        X[:, free] = torch.maximum(torch.minimum(X[:, free] + dz, hi[free]), lo[free])
    return X


def _gauss(x, sigma):
    r = max(1, int(round(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(x, r, mode='edge'), k, 'valid')


def smooth_within(turn, sigma):
    """Smooth a per-frame turn without exceeding, at any frame, what that frame allows (same sign): erode each sign
    over the Gaussian's support first, then blur."""
    r = max(1, int(round(3 * sigma)))
    win = lambda a: np.lib.stride_tricks.sliding_window_view(np.pad(a, r, mode='edge'), 2 * r + 1)
    pos = win(np.maximum(turn, 0)).min(1)
    neg = win(np.minimum(turn, 0)).max(1)
    return _gauss(pos, sigma) + _gauss(neg, sigma)


def _torso_shift(poses, step):
    """Estimate smooth (n, 3) seated-shoulder shift from the two hands' wrist trajectories."""
    if not TORSO_SWAY or not poses:
        return None
    xs = [np.asarray(p[:, 0], dtype=float) for p in poses.values()]
    n = len(xs[0])
    if n < 3:
        return None
    neutral_x = 0.5 * (arm_model.SHOULDER['L'][0] + arm_model.SHOULDER['R'][0])
    mid_x = sum(xs) / len(xs)
    sigma = TORSO_SIGMA_S / step
    shift_x = np.clip((_gauss(mid_x, sigma) - neutral_x) * TORSO_FOLLOW_X, -TORSO_MAX_X_M, TORSO_MAX_X_M)
    spread = np.abs(xs[0] - xs[1]) if len(xs) == 2 else np.zeros(n)
    reach = np.clip(np.abs(shift_x) / TORSO_MAX_X_M + np.clip((_gauss(spread, sigma) - 0.55) / 0.45, 0.0, 1.0), 0.0, 1.0)
    shift_z = -TORSO_MAX_Z_M * reach
    return np.column_stack((shift_x, np.zeros(n), shift_z))


def apply_forearm(motion, poses, solvers):
    """Turn the forearms toward the seated-arm elbow, hand kept. poses: side -> (n, 29) dofs (edited in place)."""
    from gpu_refine import TorchHand
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    torso = _torso_shift(poses, motion['step'])
    report = {}
    if torso is not None:
        report['_torsoSwayMaxCm'] = round(float(np.abs(torso[:, 0]).max()) * 100, 1)
    for side, x in poses.items():
        hs = solvers[side]
        th = TorchHand(hs, dev)
        lo = torch.as_tensor(hs.lo, dtype=torch.float32, device=dev)
        hi = torch.as_tensor(hs.hi, dtype=torch.float32, device=dev)
        if side == 'R':
            hi[DEV] = max(float(hi[DEV]), np.radians(ULNAR_DEV_DEG))
        else:
            lo[DEV] = min(float(lo[DEV]), -np.radians(ULNAR_DEV_DEG))
        tgt_all = np.clip(arm_model.forearm_tilt_deg(x[:, :3], side, torso_shift=torso), -MAX_TILT_DEG, MAX_TILT_DEG)
        out = x.copy()
        yaw = np.empty(len(x))
        before_tilt = np.empty(len(x))
        for a in range(0, len(x), CHUNK):                            # pass 1: where can the forearm turn to
            X0 = torch.as_tensor(x[a:a + CHUNK], dtype=torch.float32, device=dev)
            Rw0 = th.fk(X0)[2]
            before_tilt[a:a + CHUNK] = _tilt_deg(th, X0).cpu().numpy()
            tgt = torch.as_tensor(tgt_all[a:a + CHUNK], dtype=torch.float32, device=dev)
            X = _solve(th, X0.clone(), Rw0, [YAW, ROLL, FLEX, DEV], tgt, lo, hi, w_rot=1000.0)
            # keep only the part of the turn the wrist can hold exactly: step back where it cannot
            turn = X[:, YAW] - X0[:, YAW]
            ok = torch.zeros(len(X0), dtype=torch.bool, device=dev)
            best = torch.zeros_like(turn)
            for alpha in (1.0, 0.8, 0.6, 0.4, 0.2):
                Y = X0.clone()
                Y[:, YAW] = X0[:, YAW] + alpha * turn
                Y = _solve(th, Y, Rw0, [ROLL, FLEX, DEV], None, lo, hi, iters=12)
                good = (_rot_err_deg(th.fk(Y)[2], Rw0).norm(dim=1) <= 0.015) & ~ok
                best[good] = alpha * turn[good]
                ok |= good
            yaw[a:a + CHUNK] = (X0[:, YAW] + best).cpu().numpy()
        yaw = np.clip(x[:, YAW] + smooth_within(yaw - x[:, YAW], SMOOTH_S / motion['step']), hs.lo[YAW], hs.hi[YAW])
        rot_max, move_max, tilt_after = 0.0, 0.0, np.empty(len(x))
        for a in range(0, len(x), CHUNK):                            # pass 2: smooth turn, wrist solved exactly
            X0 = torch.as_tensor(x[a:a + CHUNK], dtype=torch.float32, device=dev)
            k0 = th.fk(X0)
            X = X0.clone()
            X[:, YAW] = torch.as_tensor(yaw[a:a + CHUNK], dtype=torch.float32, device=dev)
            X = _solve(th, X, k0[2], [ROLL, FLEX, DEV], None, lo, hi, iters=12)
            k1 = th.fk(X)
            err = _rot_err_deg(k1[2], k0[2]).norm(dim=1)
            # a frame whose wrist cannot hold the hand exactly keeps its old forearm (rare: the turn was eroded to fit)
            bad = err > 0.02
            X[bad] = X0[bad]
            bad_frames = int(bad.sum())
            report.setdefault('_bad', {}).setdefault(side, 0)
            report['_bad'][side] += bad_frames
            k1 = th.fk(X)
            rot_max = max(rot_max, float(_rot_err_deg(k1[2], k0[2]).norm(dim=1).max()))
            move_max = max(move_max, float((k1[5] - k0[5]).abs().max()) * 1000)
            tilt_after[a:a + CHUNK] = _tilt_deg(th, X).cpu().numpy()
            out[a:a + CHUNK, [YAW, ROLL, FLEX, DEV]] = X[:, [YAW, ROLL, FLEX, DEV]].double().cpu().numpy()
        assert move_max < 0.05, (side, move_max)                      # fingers and pads stay where they were
        x[:] = out
        report[side] = dict(tiltBeforeDeg=[round(float(np.percentile(before_tilt, q)), 1) for q in (5, 50, 95)],
                            tiltAfterDeg=[round(float(np.percentile(tilt_after, q)), 1) for q in (5, 50, 95)],
                            targetDeg=[round(float(np.percentile(tgt_all, q)), 1) for q in (5, 50, 95)],
                            handRotMaxDeg=round(rot_max, 4), fingerMoveMaxMm=round(move_max, 4))
    return report
