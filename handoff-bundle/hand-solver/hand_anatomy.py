"""KEYTYR V6 Canonical Anatomical Constants & Real Rig FK Reach Calibration.

Single source of truth imported by v6_planner, v6_losses, and (for v8 abduction bounds) slot_plan.
Legacy V1-V5 constants remain frozen in their own modules for bit-identical regression parity.
"""
from __future__ import annotations

import numpy as np

from gen.generate import RATIO

__all__ = [
    "DEG",
    "PLAY_PITCH_DEG",
    "PLAY_ROLL_DEG",
    "PLAY_WFLEX_DEG",
    "PLAY_YAW_DEG",
    "PLAY_DEV_DEG",
    "PLAY_FLEX_DEG",
    "PLAY_ABD_DEG",
    "REST_ABD_DEG",
    "WHITE_IN_M",
    "BLACK_IN_M",
    "ANAT_ABD_LO_DEG",
    "ANAT_ABD_HI_DEG",
    "PAIR_MIN_DEG",
    "PAIR_CAP_DEG",
    "OCTAVE_CANOPY_DEG",
    "TENDON_COUPLE_25",
    "COUPLE_LIM_DEG",
    "PAIR_COUPLE_W",
    "make_play_home",
    "calibrate_fk_reach",
    "fk_pad_positions",
]

DEG = float(np.pi / 180.0)

# Canonical v8 playing posture (matching own_gen V2/V5 effective curl + flat1 defaults)
PLAY_PITCH_DEG = -18.5
PLAY_ROLL_DEG = 9.5
PLAY_WFLEX_DEG = -12.0
PLAY_YAW_DEG = {"L": -3.5, "R": 3.5}
PLAY_DEV_DEG = {"L": -5.5, "R": 5.5}
PLAY_FLEX_DEG = {
    1: (4.5, 9.0, 5.8),
    2: (15.5, 15.5, 8.7),
    3: (15.5, 16.0, 9.0),
    4: (16.5, 16.5, 9.3),
    5: (17.0, 16.0, 9.0),
}
PLAY_ABD_DEG = {
    "L": (3.0, -13.0, 0.0, 8.5, 8.5),
    "R": (3.0, 13.0, 0.0, -8.5, -8.5),
}
REST_ABD_DEG = {
    "L": (-13.0, 0.0, 8.5, 8.5),
    "R": (13.0, 0.0, -8.5, -8.5),
}

# Preferred key-surface depth in metres from key front edge
WHITE_IN_M = {1: 0.026, 2: 0.040, 3: 0.042, 4: 0.040, 5: 0.031}
BLACK_IN_M = 0.012

# Per-side anatomical lateral abduction limits for fingers 2..5 (deg)
# Index 0..3 corresponds to fingers 2, 3, 4, 5.
ANAT_ABD_LO_DEG = {
    "R": (-14.0, -14.0, -16.0, -16.0),
    "L": (-22.0, -14.0, -14.0, -28.0),
}
ANAT_ABD_HI_DEG = {
    "R": (22.0, 14.0, 14.0, 28.0),
    "L": (14.0, 14.0, 16.0, 16.0),
}

# Adjacent pair (2-3, 3-4, 4-5) abduction ordering floor & splay cap (deg in hand-signed frame)
PAIR_MIN_DEG = (-12.5, -6.8, -7.8)
PAIR_CAP_DEG = (12.5, 12.5, 22.0)

# Octave / wide-span inner-finger (2, 3, 4) canopy arch targets (deg)
OCTAVE_CANOPY_DEG = {
    "mcp": (10.5, 10.5, 11.5),
    "pip": (14.0, 14.5, 16.0),
    "dip": (8.0, 8.5, 9.5),
}

# Canonical V6 asymmetric juncturae tendinum spillover matrix (follower x leader for f2..5)
TENDON_COUPLE_25 = (
    (0.00, 0.14, 0.00, 0.00),
    (0.16, 0.00, 0.50, 0.00),
    (0.00, 0.68, 0.00, 0.60),
    (0.00, 0.00, 0.44, 0.00),
)
COUPLE_LIM_DEG = ((26.0, 21.0), (18.0, 15.0), (21.0, 17.0))
PAIR_COUPLE_W = (0.65, 1.30, 0.95)


def make_play_home(hs) -> np.ndarray:
    """Return the canonical 29-DOF playing posture vector for HandSolver `hs`."""
    s = hs.side
    q = hs.home.copy()
    q[3] = PLAY_YAW_DEG[s] * DEG
    q[4] = hs.home[4] + PLAY_PITCH_DEG * DEG
    q[5] = hs.home[5] + (PLAY_ROLL_DEG if s == "L" else -PLAY_ROLL_DEG) * DEG
    q[6] = PLAY_WFLEX_DEG * DEG
    q[7] = PLAY_DEV_DEG[s] * DEG
    q[8:13] = np.asarray(PLAY_ABD_DEG[s], dtype=float) * DEG
    q[28] = (8.0 if s == "L" else -8.0) * DEG
    for f_i in range(1, 6):
        q[13 + 3 * (f_i - 1) : 16 + 3 * (f_i - 1)] = np.asarray(PLAY_FLEX_DEG[f_i], dtype=float) * DEG
    return q


def fk_pad_positions(hs, pose: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute (5, 3) pad centres and (5,) pad lowest-point offsets (centre_y - min_y) for one 29-DOF pose."""
    fk = hs.h.fk(pose)
    centres = np.zeros((5, 3), dtype=float)
    pad_c = np.zeros(5, dtype=float)
    for f in range(5):
        pts = fk["p"][f, 2] + hs.tips[f] @ fk["R"][f, 2].T
        c = pts.mean(axis=0)
        centres[f] = c
        pad_c[f] = float(c[1] - pts[:, 1].min())
    return centres, pad_c


def calibrate_fk_reach(hs, home_pose: np.ndarray | None = None, *, samples: int = 300, seed: int = 0) -> dict[int, tuple[float, float, float, float]]:
    """Deterministic FK comfort-prior sweep around `home_pose` (wrist fixed).

    Samples explicit playing-comfort joint ranges (NOT pathological full rig limits) and returns
    per-finger 5-95% percentiles in metres relative to the finger's home pad position:
      {f_1to5: (dx_toward_thumb, dx_toward_pinky, dz_deeper_neg, dz_shallower_pos)}
    where dx is signed in hand-lateral space (+ = toward pinky: +X for R, -X for L),
    so dx_toward_thumb <= 0 <= dx_toward_pinky, and dz_deeper_neg <= 0 <= dz_shallower_pos
    (world -Z is deeper into the keyboard, +Z is shallower toward the player).

    NOTE: Treat this 1D per-axis box as a comfort prior only — NOT every corner of (dx, dz) is
    jointly reachable; v6_planner verifies coupled multi-finger feasibility with real FK/IK!
    """
    q0 = make_play_home(hs) if home_pose is None else np.asarray(home_pose, dtype=float).copy()
    s = hs.side
    sgn = 1.0 if s == "R" else -1.0  # +1 toward pinky in world X
    base_c, _ = fk_pad_positions(hs, q0)
    rng = np.random.default_rng(seed)

    # Playing-comfort sampling boxes (deg)
    abd_lo = ANAT_ABD_LO_DEG[s]
    abd_hi = ANAT_ABD_HI_DEG[s]
    out: dict[int, tuple[float, float, float, float]] = {}

    for f in range(1, 6):
        fi = f - 1
        dxs = np.empty(samples, dtype=float)
        dzs = np.empty(samples, dtype=float)
        if f == 1:
            abd_s = rng.uniform(-4.0, 14.0, samples) * DEG
            cmc_s = rng.uniform(-10.0, 14.0, samples) * DEG
            mcp_s = rng.uniform(4.0, 22.0, samples) * DEG
            ip_s = RATIO[0] * mcp_s
            roll_c = float(q0[28])
            roll_s = rng.uniform(roll_c - 8.0 * DEG, roll_c + 8.0 * DEG, samples)
            q = q0.copy()
            for k in range(samples):
                q[8] = np.clip(abd_s[k], hs.lo[8], hs.hi[8])
                q[13] = np.clip(cmc_s[k], hs.lo[13], hs.hi[13])
                q[14] = np.clip(mcp_s[k], hs.lo[14], hs.hi[14])
                q[15] = np.clip(ip_s[k], hs.lo[15], hs.hi[15])
                q[28] = np.clip(roll_s[k], hs.lo[28], hs.hi[28])
                fk = hs.h.fk(q)
                c = (fk["p"][0, 2] + hs.tips[0] @ fk["R"][0, 2].T).mean(axis=0)
                dxs[k] = sgn * (c[0] - base_c[0, 0])
                dzs[k] = c[2] - base_c[0, 2]
        else:
            home_abd_deg = float(q0[8 + fi] / DEG)
            lo_a = max(abd_lo[fi - 1], home_abd_deg - 8.0)
            hi_a = min(abd_hi[fi - 1], home_abd_deg + 8.0)
            abd_s = rng.uniform(lo_a, hi_a, samples) * DEG
            mcp_s = rng.uniform(6.0, 36.0, samples) * DEG
            pip_s = rng.uniform(14.0, 38.0, samples) * DEG
            dip_s = RATIO[fi] * pip_s
            q = q0.copy()
            c_mcp = 13 + 3 * fi
            for k in range(samples):
                q[8 + fi] = np.clip(abd_s[k], hs.lo[8 + fi], hs.hi[8 + fi])
                q[c_mcp] = np.clip(mcp_s[k], hs.lo[c_mcp], hs.hi[c_mcp])
                q[c_mcp + 1] = np.clip(pip_s[k], hs.lo[c_mcp + 1], hs.hi[c_mcp + 1])
                q[c_mcp + 2] = np.clip(dip_s[k], hs.lo[c_mcp + 2], hs.hi[c_mcp + 2])
                fk = hs.h.fk(q)
                c = (fk["p"][fi, 2] + hs.tips[fi] @ fk["R"][fi, 2].T).mean(axis=0)
                dxs[k] = sgn * (c[0] - base_c[fi, 0])
                dzs[k] = c[2] - base_c[fi, 2]

        out[f] = (
            float(np.percentile(dxs, 5)),
            float(np.percentile(dxs, 95)),
            float(np.percentile(dzs, 5)),
            float(np.percentile(dzs, 95)),
        )
    return out
