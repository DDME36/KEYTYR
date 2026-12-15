"""Seated pianist's arm for the forearm direction: shoulder beside the seat, upper arm hanging close to the body,
elbow from two-link IK, forearm from the elbow to the wrist.

The old target tilted the forearm by 0.58 x the angle from a shoulder point 0.406 m away; measured on a full Fujii
take the forearm stayed within -3..+4.5 deg wherever the hand was (2026-11-26), i.e. forearms parallel, also when a
hand played far from its own side. With a real elbow a hand far from its shoulder gets a clearly diagonal forearm:
a right hand playing low on the left reaches across with the arm almost straight.

Units: metres, scene axes (x to the right, y up from the white key tops, z toward the player).
"""
import numpy as np

SHOULDER = {'L': (-0.223, 0.36, 0.40), 'R': (0.153, 0.36, 0.40)}   # x: seat ~middle C (as before), y, z
UPPER_M, FORE_M = 0.30, 0.27               # shoulder-elbow, elbow-wrist
ELBOW_PULL = (0.20, -1.0, 0.10)            # preferred elbow direction from the shoulder (x outward): hanging by the body


def _pull(side):
    out = -1.0 if side == 'L' else 1.0
    p = np.array([ELBOW_PULL[0] * out, ELBOW_PULL[1], ELBOW_PULL[2]])
    return p / np.linalg.norm(p)


def elbow(wrist, side, torso_shift=None):
    """(n, 3) wrist positions -> (n, 3) elbow positions. Optional torso_shift: (n, 3) shoulder offset."""
    s = np.array(SHOULDER[side], dtype=float)
    if torso_shift is not None:
        s = s[None, :] + np.asarray(torso_shift, dtype=float)
    v = np.asarray(wrist, dtype=float) - s
    d = np.linalg.norm(v, axis=1, keepdims=True)
    u = v / d
    dc = np.clip(d, abs(UPPER_M - FORE_M) + 1e-4, UPPER_M + FORE_M - 1e-6)   # out of reach: the arm is straight
    a = (UPPER_M ** 2 - FORE_M ** 2 + dc ** 2) / (2 * dc)
    r = np.sqrt(np.clip(UPPER_M ** 2 - a ** 2, 0, None))
    p = _pull(side)
    perp = p - (u @ p)[:, None] * u
    perp /= np.maximum(np.linalg.norm(perp, axis=1, keepdims=True), 1e-9)
    return s + a * u + r * perp


def forearm_tilt_deg(wrist, side, torso_shift=None):
    """Sideways angle of the forearm (elbow -> wrist) seen from above, deg; + when the wrist is right of the elbow.
    Same convention as gpu_refine's fa_tilt_deg: atan2(dx, -dz) of the wrist minus a point back along the forearm."""
    w = np.asarray(wrist, dtype=float)
    f = w - elbow(w, side, torso_shift=torso_shift)
    return np.degrees(np.arctan2(f[:, 0], -f[:, 2]))


def forearm_tilt_deg_torch(wrist, side):
    """Torch version of forearm_tilt_deg (no gradient needed: it is a target)."""
    import torch
    s = torch.tensor(SHOULDER[side], dtype=wrist.dtype, device=wrist.device)
    p = torch.tensor(_pull(side), dtype=wrist.dtype, device=wrist.device)
    v = wrist - s
    d = v.norm(dim=1, keepdim=True)
    u = v / d
    dc = d.clamp(abs(UPPER_M - FORE_M) + 1e-4, UPPER_M + FORE_M - 1e-6)
    a = (UPPER_M ** 2 - FORE_M ** 2 + dc ** 2) / (2 * dc)
    r = (UPPER_M ** 2 - a ** 2).clamp_min(0).sqrt()
    perp = p - (u @ p)[:, None] * u
    perp = perp / perp.norm(dim=1, keepdim=True).clamp_min(1e-9)
    f = wrist - (s + a * u + r * perp)
    return torch.rad2deg(torch.atan2(f[:, 0], -f[:, 2]))


def _self_check():
    for side in 'LR':
        w = np.array([[SHOULDER[side][0], 0.035, 0.08], [-0.30 if side == 'R' else 0.25, 0.035, 0.08],
                      [0.55 if side == 'R' else -0.55, 0.035, 0.08]])
        e = elbow(w, side)
        reach = np.linalg.norm(w - e, axis=1)
        assert np.allclose(np.linalg.norm(e - np.array(SHOULDER[side]), axis=1), UPPER_M), 'upper arm length'
        assert np.allclose(reach[0], FORE_M), 'forearm length when the wrist is in reach'
        assert e[0, 1] < SHOULDER[side][1] - 0.2, 'the elbow hangs below the shoulder'
        t = forearm_tilt_deg(w, side)
        assert abs(t[0]) < 12.0, (side, t[0])                      # in front of its own shoulder: nearly straight (elbow a little out)
        cross = t[1]
        assert (cross < -30.0) if side == 'R' else (cross > 30.0), (side, cross)   # across the body: diagonal
        shifted = forearm_tilt_deg(w, side, torso_shift=np.array([[0.10, 0.0, -0.02]] * len(w)))
        assert np.all(np.isfinite(shifted))
    try:
        import torch
        w = torch.tensor([[0.153, 0.035, 0.08], [-0.30, 0.035, 0.08]], dtype=torch.float64)
        assert np.allclose(forearm_tilt_deg_torch(w, 'R').numpy(), forearm_tilt_deg(w.numpy(), 'R'))
    except ImportError:
        pass


_self_check()
