"""KEYTYR V6 Stage-1 Unified Biomechanical Planner.

Implements:
  1. Event-timeline partitioning across all (touch, on, off, end) boundaries & overlapping contacts.
  2. Real FK/IK-verified wrist candidate selection with Top-K (K=3) on tight regions,
     finger-led vs wrist-compensation split, and Stage 0 re-fingering feedback hook.
  3. Continuous C1 PCHIP wrist spline, 2-pass L/R separation, time-normalized (/s) guards,
     and phrase-scaled contextual chord weight sink (no blind dyad drops).
  4. 3-route black-key avoidance (stay_in_slot / withdraw_front / step_over) for all 5 digits
     including thumb, pads & phalanges, with hysteresis and <35 ms guard.
  5. Post-_fit_chunk homotopy re-verification (verify_fitted_homotopy) before GPU iter 0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import time

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

import hand_anatomy as ha
from gen.generate import Chain, RATIO, ik_point, _rs

__all__ = [
    "V6Plan",
    "plan_v6",
    "verify_fitted_homotopy",
]

W_REST_V6 = 0.06
W_ON_V6 = 4.0
W_ROUTE_V6 = 0.45  # stronger free-finger guide along chosen black-key avoidance route
HANDS_CLEAR_M = 0.020


@dataclass
class V6Plan:
    side: str
    active: bool
    nf: int
    dt: float
    spots: dict[str, np.ndarray]
    wrist_xyz: np.ndarray        # (nf, 3) world metres
    wrist_roll: np.ndarray       # (nf,) rad delta from play_home[5]
    wrist_flex: np.ndarray       # (nf,) rad delta from play_home[6]
    wrist_dev: np.ndarray        # (nf,) rad delta from play_home[7]
    wrist_stiff: np.ndarray      # (nf,) [0.25..1.0]
    tips: np.ndarray             # (nf, 5, 3) world metres (pad centres)
    weight: np.ndarray           # (nf, 5) _fit_chunk tip tracking weights
    mcp_tgt: np.ndarray          # (nf, 5) deg
    pip_tgt: np.ndarray          # (nf, 5) deg
    dip_bias: np.ndarray         # (nf, 5) deg delta from RATIO * PIP
    mem_mask: np.ndarray         # (nf, 5) [0..1] inter-note shape memory blend
    oct_lock: np.ndarray         # (nf,) [0..1] octave / wide-span inner canopy mask
    energy: np.ndarray           # (nf,) [0..1] phrase-relative musical energy
    route_log: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def slice(self, a: int, b: int) -> "V6Plan":
        return V6Plan(
            side=self.side,
            active=self.active,
            nf=max(0, b - a),
            dt=self.dt,
            spots=self.spots,
            wrist_xyz=self.wrist_xyz[a:b],
            wrist_roll=self.wrist_roll[a:b],
            wrist_flex=self.wrist_flex[a:b],
            wrist_dev=self.wrist_dev[a:b],
            wrist_stiff=self.wrist_stiff[a:b],
            tips=self.tips[a:b],
            weight=self.weight[a:b],
            mcp_tgt=self.mcp_tgt[a:b],
            pip_tgt=self.pip_tgt[a:b],
            dip_bias=self.dip_bias[a:b],
            mem_mask=self.mem_mask[a:b],
            oct_lock=self.oct_lock[a:b],
            energy=self.energy[a:b],
            route_log=self.route_log,
            stats=self.stats,
        )


def _is_black_key(k: int) -> bool:
    return (k + 9) % 12 in (1, 3, 6, 8, 10)


def _black_key_boxes(kb) -> list[dict]:
    """Extract world-space AABB landmarks for all 36 black keys at rest."""
    boxes = []
    for k in range(88):
        if not _is_black_key(k):
            continue
        R, o = kb.frame(k, 0.0)
        lo = o + R @ (kb.prim_c[k, 0] - kb.prim_h[k, 0])
        hi = o + R @ (kb.prim_c[k, 0] + kb.prim_h[k, 0])
        boxes.append({
            "key": k,
            "x_lo": float(min(lo[0], hi[0])),
            "x_hi": float(max(lo[0], hi[0])),
            "x_mid": float(0.5 * (lo[0] + hi[0])),
            "y_top": float(max(lo[1], hi[1])),
            "z_front": float(max(lo[2], hi[2])),
            "z_back": float(min(lo[2], hi[2])),
        })
    return boxes


def _key_spot_at(kb, sch, k: int, f_1to5: int, t: float, want_z: float | None = None) -> np.ndarray:
    """World contact spot (pad lowest point) on moving key k at time t."""
    lo, hi = kb.region_lo[k], kb.region_hi[k]
    R, o = kb.frame(k, float(sch.key_angle(k, t)))
    if want_z is None:
        front = o[2] + hi[2] + 0.012
        want_z = front - (ha.BLACK_IN_M if _is_black_key(k) else ha.WHITE_IN_M[f_1to5])
    z_loc = want_z - o[2]
    if f_1to5 >= 2 and kb.two[k] and z_loc < lo[2] - 0.004:
        lo2, hi2 = kb.region2_lo[k], kb.region2_hi[k]
        z = float(np.clip(z_loc, max(lo2[2] + 0.004, hi2[2] - 0.042), hi2[2] - 0.004))
        return o + R @ np.array([0.5 * (lo2[0] + hi2[0]), lo2[1], z], dtype=float)
    z = float(np.clip(z_loc, lo[2] + 0.004, hi[2] - 0.004))
    return o + R @ np.array([0.5 * (lo[0] + hi[0]), lo[1], z], dtype=float)


def _choose_adaptive_spots(sch, kb, side: str, off: np.ndarray) -> dict[str, np.ndarray]:
    """Context-aware key-surface contact spots (continuous depth across local & simultaneously held neighbors)."""
    evs = [(e, f) for f in range(1, 6) for e in sch.finger[side][f]]
    if not evs:
        return {}
    t_on = np.array([float(e["on"]) for e, _ in evs], dtype=float)
    t_off = np.array([float(e["off"]) for e, _ in evs], dtype=float)
    base = np.array([_key_spot_at(kb, sch, e["key"], f, float(e["on"])) for e, f in evs], dtype=float)
    need_z = base[:, 2] - np.array([off[f - 1, 2] for _, f in evs], dtype=float)
    is_bk = np.array([_is_black_key(e["key"]) for e, _ in evs], dtype=bool)
    # Use interval distance so any note HELD during note i has dt=0 (strong simultaneous depth constraint!)
    dt_mat = np.maximum(0.0, np.maximum(t_on[:, None] - t_off[None, :], t_on[None, :] - t_off[:, None]))
    sim_mask = (dt_mat <= 0.015)
    w = np.where(is_bk[None, :], np.where(sim_mask, 3.2, 1.85), np.where(sim_mask, 1.4, 1.0))
    a = np.exp(-((dt_mat) / 0.45) ** 2) * w
    hand_z = (a @ need_z) / np.maximum(a.sum(axis=1), 1e-9)
    out = {}
    for i, (e, f) in enumerate(evs):
        # Compute rest-frame spot so spot[id] matches own_gen convention
        lo, hi = kb.region_lo[e["key"]], kb.region_hi[e["key"]]
        R0, o0 = kb.frame(e["key"], 0.0)
        follow = 0.90 if (not is_bk[i] and bool((sim_mask[i] & is_bk).any())) else 0.72
        want_z = float(base[i, 2] + follow * ((hand_z[i] + off[f - 1, 2]) - base[i, 2]))
        z_loc = want_z - o0[2]
        if f >= 2 and kb.two[e["key"]] and z_loc < lo[2] - 0.004:
            lo2, hi2 = kb.region2_lo[e["key"]], kb.region2_hi[e["key"]]
            z = float(np.clip(z_loc, max(lo2[2] + 0.004, hi2[2] - 0.042), hi2[2] - 0.004))
            out[e["id"]] = o0 + R0 @ np.array([0.5 * (lo2[0] + hi2[0]), lo2[1], z], dtype=float)
        else:
            z = float(np.clip(z_loc, lo[2] + 0.004, hi[2] - 0.004))
            out[e["id"]] = o0 + R0 @ np.array([0.5 * (lo[0] + hi[0]), lo[1], z], dtype=float)
    return out


def _wrist_transform(hs, play_home: np.ndarray, wx: float, wy: float, wz: float, droll: float, dflex: float, ddev: float):
    """Exact palm rotation & wrist position from hand rig FK."""
    q = play_home.copy()
    q[0], q[1], q[2] = wx, wy, wz
    sh_x = -0.223 if hs.side == "L" else 0.153
    q[3] = float(np.clip(-0.58 * np.arctan2(wx - sh_x, 0.406), -0.34, 0.34))
    q[5] = float(np.clip(play_home[5] + droll, hs.lo[5], hs.hi[5]))
    q[6] = float(np.clip(play_home[6] + dflex, hs.lo[6], hs.hi[6]))
    q[7] = float(np.clip(play_home[7] + ddev, hs.lo[7], hs.hi[7]))
    fk = hs.h.fk(q)
    return fk["wrist_R"], fk["wrist_p"], q


def _eval_candidate_fk(
    chain: Chain,
    hs,
    play_home: np.ndarray,
    vi: list[int],
    cand: tuple[float, float, float, float, float, float],
    active_targets: list[tuple[int, np.ndarray, bool]],
    q_finger_prev: np.ndarray | None = None,
) -> tuple[float, float, float, np.ndarray]:
    """Verify candidate wrist pose against ALL active contacts using real Chain FK + 3-iter damped IK.

    active_targets: list of (f_1to5, pad_lowest_world_xyz, is_held_anchor).
    Returns (max_err_mm, comfort_cost, total_cost, q_fingers_5x3).
    """
    wx, wy, wz, droll, dflex, ddev = cand
    Rw, pw, q_full = _wrist_transform(hs, play_home, wx, wy, wz, droll, dflex, ddev)
    roll_th = float(q_full[28])
    s = hs.side
    abd_lo_deg = ha.ANAT_ABD_LO_DEG[s]
    abd_hi_deg = ha.ANAT_ABD_HI_DEG[s]

    q_out = np.zeros((5, 3), dtype=float)
    for fi in range(5):
        q_out[fi] = [play_home[8 + fi], play_home[13 + 3 * fi], play_home[14 + 3 * fi]]

    max_err_mm = 0.0
    comfort_cost = 0.0
    err_vecs = []
    for f_1to5, tgt_xyz, is_held in active_targets:
        fi = f_1to5 - 1
        q_init = q_finger_prev[fi].copy() if (q_finger_prev is not None) else q_out[fi].copy()
        lo_f = np.array([hs.lo[8 + fi], hs.lo[13 + 3 * fi], hs.lo[14 + 3 * fi]], dtype=float)
        hi_f = np.array([hs.hi[8 + fi], hs.hi[13 + 3 * fi], hs.hi[14 + 3 * fi]], dtype=float)
        q_init = np.clip(q_init, lo_f, hi_f)
        q_sol, err_vec = ik_point(chain, fi, Rw, pw, tgt_xyz, q_init, lo_f, hi_f, vi[fi], roll_th, iters=6)
        q_out[fi] = q_sol
        err_mm = float(np.linalg.norm(err_vec)) * 1000.0
        err_vecs.append((err_mm, err_vec))
        if err_mm > max_err_mm:
            max_err_mm = err_mm
        # Comfort penalty: soft preference for anatomical bounds & natural curl without blinding IK to real reach
        q_nat = np.array([play_home[8 + fi], play_home[13 + 3 * fi], play_home[14 + 3 * fi]], dtype=float)
        dq_deg = np.rad2deg(q_sol - q_nat)
        q_deg = np.rad2deg(q_sol)
        over_anat = 0.0
        if fi >= 1:
            over_anat = (
                max(0.0, abd_lo_deg[fi - 1] - q_deg[0]) ** 2
                + max(0.0, q_deg[0] - abd_hi_deg[fi - 1]) ** 2
                + max(0.0, q_deg[1] - 46.0) ** 2
                + max(0.0, q_deg[2] - 58.0) ** 2
            )
        else:
            over_anat = max(0.0, q_deg[0] - 32.0) ** 2 + max(0.0, -24.0 - q_deg[1]) ** 2
        w_hold = 1.35 if is_held else 1.0
        comfort_cost += w_hold * (
            0.015 * float(dq_deg[0] ** 2)
            + 0.008 * float(dq_deg[1] ** 2)
            + 0.006 * float(dq_deg[2] ** 2)
            + 0.12 * over_anat
            + 2.5 * max(0.0, err_mm - 0.8) ** 2
            + 12.0 * max(0.0, err_mm - 3.0) ** 2
        )

    # Error-weighted residual shift (target - tip) for optional Newton wrist polish on stretched chords
    w_tot = sum(em for em, _ in err_vecs)
    if w_tot > 1e-6:
        shift_xyz = sum((em / w_tot) * ev for em, ev in err_vecs)
    else:
        shift_xyz = np.zeros(3, dtype=float)

    # Gentle wrist orientation comfort prior
    orient_cost = 0.012 * float(np.rad2deg(droll) ** 2) + 0.015 * float(np.rad2deg(dflex) ** 2) + 0.020 * float(np.rad2deg(ddev) ** 2)
    return max_err_mm, comfort_cost + orient_cost, shift_xyz, q_out


def _build_event_segments(sch, kb, side: str, spots: dict[str, np.ndarray], pad_c: np.ndarray, vel: dict[str, float]) -> list[dict]:
    """Partition song time by EVERY finger's touch/on/off boundaries so overlapping legato is preserved jointly."""
    evs = []
    for f in range(1, 6):
        for e in sch.finger[side][f]:
            evs.append(dict(e, finger=f, vel=float(vel.get(e["id"], e.get("velocity", 0.5)))))
    if not evs:
        return []

    # Collect exact event change-points: every note's touch, on, and off
    raw_pts = sorted(set(
        [float(e["touch"]) for e in evs]
        + [float(e["on"]) for e in evs]
        + [float(e["off"]) for e in evs]
    ))
    # Merge sub-12ms boundary clusters while keeping real events attached to the resulting segment
    pts = [raw_pts[0]]
    for t in raw_pts[1:]:
        if t - pts[-1] >= 0.012:
            pts.append(t)
    if raw_pts[-1] - pts[-1] > 1e-5:
        pts.append(raw_pts[-1])

    # Sweep touches once. Preserve input order for tied duplicate contacts.
    pending = sorted(enumerate(evs), key=lambda pair: pair[1]["touch"])
    cursor = 0
    live = {}
    segments = []
    for t_a, t_b in zip(pts, pts[1:]):
        t_mid = 0.5 * (t_a + t_b)
        # All fingers actively touching/pressing/holding during [t_a, t_b]
        while cursor < len(pending) and float(pending[cursor][1]["touch"]) - 0.008 <= t_mid:
            idx, event = pending[cursor]
            live[idx] = event
            cursor += 1
        live = {idx: e for idx, e in live.items() if t_mid <= float(e["off"]) + 0.004}
        act = [live[idx] for idx in sorted(live)]
        if not act:
            continue
        # Deduplicate per finger (keep event whose on is closest to t_mid)
        by_f = {}
        for e in act:
            f = e["finger"]
            if f not in by_f or abs(float(e["on"]) - t_mid) < abs(float(by_f[f]["on"]) - t_mid):
                by_f[f] = e
        act_list = [by_f[f] for f in sorted(by_f)]
        sig = tuple((e["id"], e["finger"], e["key"]) for e in act_list)
        if segments and segments[-1]["sig"] == sig and t_a - segments[-1]["t_b"] < 0.015:
            segments[-1]["t_b"] = t_b
            continue
        # Compute world pad-lowest target in the MOVING key frame at t_mid (for press/hold)
        targets = []
        for e in act_list:
            f = e["finger"]
            sp0 = spots.get(e["id"])
            want_z = float(sp0[2]) if sp0 is not None else None
            t_eval = float(np.clip(t_mid, e["touch"], e["off"]))
            p_w = _key_spot_at(kb, sch, e["key"], f, t_eval, want_z=want_z)
            is_held = float(e["on"]) < t_a - 0.015
            targets.append((f, p_w, is_held))
        strikes = [e for e in act_list if t_a - 0.015 <= float(e["on"]) <= t_b + 0.015]
        segments.append({
            "t_a": float(t_a),
            "t_b": float(t_b),
            "t_mid": float(t_mid),
            "sig": sig,
            "events": act_list,
            "targets": targets,
            "strikes": strikes,
            "span_st": int(max(e["key"] for e in act_list) - min(e["key"] for e in act_list)) if len(act_list) >= 2 else 0,
            "has_black": any(_is_black_key(e["key"]) for e in act_list),
            "max_vel": max((e["vel"] for e in (strikes or act_list)), default=0.5),
            "n_strike": len(strikes),
        })
    return segments


def _generate_wrist_candidates(
    seg: dict,
    off: np.ndarray,
    wy_base: float,
    reach: dict[int, tuple[float, float, float, float]],
    side: str,
    prev_cand: tuple[float, float, float, float, float, float] | None,
) -> list[tuple[float, float, float, float, float, float]]:
    """Generate FK-grounded wrist candidates for a segment, always testing prev_cand FIRST (finger-led)."""
    sgn = 1.0 if side == "R" else -1.0
    targets = seg["targets"]
    # Ideal home-offset wrist position for each active contact
    wx_needs, wz_needs, wts = [], [], []
    x_lo, x_hi = -1e9, 1e9
    z_lo, z_hi = -1e9, 1e9
    for f, p_w, is_held in targets:
        fi = f - 1
        wx_n = float(p_w[0] - off[fi, 0])
        wz_n = float(p_w[2] - off[fi, 2])
        wt = (1.45 if f == 1 else (1.25 if f == 5 else 1.0)) * (1.25 if is_held else 1.0)
        wx_needs.append(wx_n); wz_needs.append(wz_n); wts.append(wt)
        dx_th, dx_pk, dz_deep, dz_shal = reach[f]
        # Finger reaches p_w when wrist_x in [p_w.x - off.x - max_dx_world, p_w.x - off.x - min_dx_world]
        dx_w_lo = min(sgn * dx_th, sgn * dx_pk)
        dx_w_hi = max(sgn * dx_th, sgn * dx_pk)
        x_lo = max(x_lo, wx_n - dx_w_hi)
        x_hi = min(x_hi, wx_n - dx_w_lo)
        # Asymmetric Z: finger can extend deeper only dz_deep (-1.5..-3.2mm) -> wrist MUST move deep enough!
        # Since p_w.z = wz + off.z + dz, wz = p_w.z - off.z - dz in [wz_n - dz_shal, wz_n - dz_deep]
        z_lo = max(z_lo, wz_n - dz_shal)
        z_hi = min(z_hi, wz_n - dz_deep)

    wt_sum = max(sum(wts), 1e-6)
    wx_c = sum(a * w for a, w in zip(wx_needs, wts)) / wt_sum
    wz_c = sum(a * w for a, w in zip(wz_needs, wts)) / wt_sum
    wx_mid = 0.5 * (min(wx_needs) + max(wx_needs))
    wz_mid = 0.5 * (min(wz_needs) + max(wz_needs))
    if x_lo <= x_hi:
        wx_box = float(np.clip(wx_c, x_lo, x_hi))
    else:
        wx_box = float(0.5 * (x_lo + x_hi))
    if z_lo <= z_hi:
        wz_box = float(np.clip(wz_c, z_lo, z_hi))
    else:
        wz_box = float(0.5 * (z_lo + z_hi))

    wy_c = wy_base + (0.0045 if seg["has_black"] else 0.0) + (0.0030 if seg["span_st"] >= 10 else 0.0)
    # Subtle natural Taubman roll bias toward active finger side
    f_mean = float(np.mean([f for f, _, _ in targets]))
    droll_nat = -sgn * np.deg2rad(np.clip((f_mean - 3.0) * 2.2, -5.5, 5.5))
    if seg["span_st"] >= 9:
        droll_nat *= 0.25

    cands = []
    if prev_cand is not None:
        cands.append(prev_cand)  # Candidate 0: test finger-led zero-wrist-move FIRST!
    cands.append((wx_box, wy_c, wz_box, droll_nat, 0.0, 0.0))
    cands.append((wx_box, wy_c - 0.006, wz_box, droll_nat, np.deg2rad(2.0), 0.0))
    cands.append((wx_mid, wy_c, wz_mid, droll_nat, 0.0, 0.0))
    # Depth & height alternatives (deeper -6mm, shallower +6mm, slightly higher +6mm for black/tight chords)
    cands.append((wx_box, wy_c, wz_box - 0.006, droll_nat, 0.0, 0.0))
    cands.append((wx_box, wy_c + 0.006, wz_box + 0.005, droll_nat, np.deg2rad(-3.0), 0.0))
    if len(targets) >= 2:
        # Analytical wrist deviation aligning the outermost active fingers in the (X, Z) plane
        ordered = sorted(targets, key=lambda t: t[1][0])
        fa, pa, _ = ordered[0]
        fb, pb, _ = ordered[-1]
        dh = off[fb - 1] - off[fa - 1]
        dt_xz = pb - pa
        if abs(dh[0]) > 0.015 and abs(dt_xz[0]) > 0.015:
            ang_diff = float(np.arctan2(dt_xz[2], dt_xz[0]) - np.arctan2(dh[2], dh[0]))
            # In v8 FK, +dev rotates tips in XZ by (dx = -z*ddev, dz = +x*ddev) around wrist
            ddev_ch = float(np.clip(ang_diff, -np.deg2rad(14.0), np.deg2rad(14.0)))
            c_d, s_d = float(np.cos(ddev_ch)), float(np.sin(ddev_ch))
            wx_rot_n, wz_rot_n = [], []
            for f, p_w, _ in targets:
                ox, oz = float(off[f - 1, 0]), float(off[f - 1, 2])
                rx = c_d * ox - s_d * oz
                rz = s_d * ox + c_d * oz
                wx_rot_n.append(float(p_w[0]) - rx)
                wz_rot_n.append(float(p_w[2]) - rz)
            wx_dev = 0.5 * (min(wx_rot_n) + max(wx_rot_n))
            wz_dev = 0.5 * (min(wz_rot_n) + max(wz_rot_n))
            cands.append((wx_dev, wy_c + 0.005, wz_dev, droll_nat * 0.4, 0.0, ddev_ch))
            cands.append((wx_dev, wy_c + 0.006, min(wz_rot_n) + 0.002, droll_nat * 0.4, np.deg2rad(-2.0), ddev_ch))
            cands.append((wx_mid, wy_c + 0.005, min(wz_needs) + 0.002, droll_nat * 0.4, 0.0, 0.5 * ddev_ch))
        else:
            cands.append((wx_box, wy_c + 0.004, wz_box - 0.004, droll_nat * 0.4, np.deg2rad(2.5), sgn * np.deg2rad(5.0)))
            cands.append((wx_box, wy_c - 0.003, wz_box + 0.003, -droll_nat * 0.3, np.deg2rad(-2.0), -sgn * np.deg2rad(5.0)))
    elif prev_cand is not None:
        # Halfway blend between prev and target (gradual compensation before release)
        cands.append((
            0.5 * (prev_cand[0] + wx_box),
            0.5 * (prev_cand[1] + wy_c),
            0.5 * (prev_cand[2] + wz_box),
            0.5 * (prev_cand[3] + droll_nat),
            0.0, 0.0,
        ))
    return cands


def _solve_hand_viterbi_fk(
    hs,
    kb,
    sch,
    side: str,
    play_home: np.ndarray,
    off: np.ndarray,
    wy_base: float,
    reach: dict[int, tuple[float, float, float, float]],
    segments: list[dict],
    *,
    top_k: int = 3,
):
    """Run FK-verified Viterbi DP across event segments (Top-K=3 on tight/high-cost regions)."""
    chain = Chain(hs)
    fk0 = hs.h.fk(play_home)
    vi = [int(np.argmin((fk0["p"][f, 2] + hs.tips[f] @ fk0["R"][f, 2].T)[:, 1])) for f in range(5)]

    n_seg = len(segments)
    cand_lists: list[list[tuple[tuple[float, ...], float, float]]] = []  # per seg: [(cand, err_mm, unary_cost)]
    infeasible_segs = []
    fk_checks = 0
    finger_led_hits = 0

    prev_best_cand = None
    prev_q = None
    for si, seg in enumerate(segments):
        raw_cands = _generate_wrist_candidates(seg, off, wy_base, reach, side, prev_best_cand)
        scored = []
        for ci, cand in enumerate(raw_cands):
            err_mm, u_cost, shift_xyz, q_sol = _eval_candidate_fk(chain, hs, play_home, vi, cand, seg["targets"], prev_q)
            fk_checks += 1
            # Bonus if Candidate 0 (exact previous wrist) reaches comfortably (finger-led movement!)
            if ci == 0 and prev_best_cand is not None and err_mm <= 1.2 and u_cost <= 3.5:
                u_cost *= 0.85
            scored.append((u_cost, err_mm, cand, q_sol, ci == 0 and prev_best_cand is not None, shift_xyz))
        scored.sort(key=lambda x: (x[1] > 4.0, x[0]))
        # Residual-guided Newton wrist polish (max 2 FK steps) ONLY when best candidate still misses (>3.5 mm)
        if scored[0][1] > 3.5:
            cur = scored[0]
            for _step in range(2):
                sh = cur[5]
                if float(np.linalg.norm(sh)) < 1e-4:
                    break
                c_prev_p = cur[2]
                c_new = (
                    c_prev_p[0] + 0.75 * float(sh[0]),
                    float(np.clip(c_prev_p[1] + 0.55 * float(sh[1]), wy_base - 0.018, wy_base + 0.028)),
                    c_prev_p[2] + 0.75 * float(sh[2]),
                    c_prev_p[3], c_prev_p[4], c_prev_p[5],
                )
                err_n, uc_n, sh_n, q_n = _eval_candidate_fk(chain, hs, play_home, vi, c_new, seg["targets"], cur[3])
                fk_checks += 1
                cand_item = (uc_n, err_n, c_new, q_n, False, sh_n)
                scored.append(cand_item)
                if err_n < cur[1]:
                    cur = cand_item
                if err_n <= 2.5:
                    break
            scored.sort(key=lambda x: (x[1] > 4.0, x[0]))
        best = scored[0]
        if best[4] and best[1] <= 1.5:
            finger_led_hits += 1
        if best[1] > 10.0:
            infeasible_segs.append((si, round(best[1], 2), [e["id"] for e in seg["events"]]))
        # Keep Top-K=3 on tight/multi-finger/high-cost segments, Top-2 on easy single-note segments
        keep_k = top_k if (len(seg["targets"]) >= 2 or best[0] > 1.8 or best[1] > 1.5) else min(2, len(scored))
        cand_lists.append([(x[2], x[1], x[0]) for x in scored[:keep_k]])
        prev_best_cand = best[2]
        prev_q = best[3]

    # Viterbi DP forward pass with time-normalized (/s) transition costs
    dp_cost = [np.array([c[2] for c in cand_lists[0]], dtype=float)]
    dp_prev = [np.full(len(cand_lists[0]), -1, dtype=int)]
    for si in range(1, n_seg):
        c_prev = cand_lists[si - 1]
        c_cur = cand_lists[si]
        dt_seg = max(0.035, segments[si]["t_a"] - segments[si - 1]["t_b"])
        # Shared held fingers between consecutive segments strongly penalize sudden wrist jumps
        ids_prev = {e["id"] for e in segments[si - 1]["events"]}
        ids_cur = {e["id"] for e in segments[si]["events"]}
        shared_hold = bool(ids_prev & ids_cur)
        hold_mult = 2.4 if shared_hold else 1.0
        cost_cur = np.full(len(c_cur), 1e12, dtype=float)
        prev_idx = np.zeros(len(c_cur), dtype=int)
        for j, (cj, _, uj) in enumerate(c_cur):
            for i, (ci, _, _) in enumerate(c_prev):
                dx = cj[0] - ci[0]
                dy = cj[1] - ci[1]
                dz = cj[2] - ci[2]
                dist = float(np.sqrt(dx * dx + dy * dy + 1.35 * dz * dz))
                vel_mps = dist / max(dt_seg, 0.04)
                droll_dps = abs(np.rad2deg(cj[3] - ci[3])) / max(dt_seg, 0.04)
                trans = hold_mult * (
                    18.0 * dist
                    + 9.0 * (vel_mps ** 2) * min(dt_seg, 0.35)
                    + 0.0004 * (droll_dps ** 2) * min(dt_seg, 0.35)
                )
                tot = dp_cost[-1][i] + trans + uj
                if tot < cost_cur[j]:
                    cost_cur[j] = tot
                    prev_idx[j] = i
        dp_cost.append(cost_cur)
        dp_prev.append(prev_idx)

    # Backtrack
    chosen = [None] * n_seg
    idx_best = int(np.argmin(dp_cost[-1]))
    for si in range(n_seg - 1, -1, -1):
        chosen[si] = cand_lists[si][idx_best][0]
        idx_best = int(dp_prev[si][idx_best])

    return chosen, infeasible_segs, fk_checks, finger_led_hits


def _build_wrist_spline(segments: list[dict], chosen: list[tuple[float, ...]], times: np.ndarray, wy_base: float, side: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build C1 PCHIP wrist trajectory with held-segment anchors, phrase dwell knots, and contextual weight sink."""
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else 1.0 / 60.0
    if not segments:
        w = np.zeros((nf, 3), dtype=float)
        w[:, 0] = -0.22 if side == "L" else 0.14
        w[:, 1] = wy_base
        w[:, 2] = 0.06
        z0 = np.zeros(nf, dtype=float)
        return w, z0, z0.copy(), z0.copy(), np.ones(nf, dtype=float), z0.copy()

    # Build monotonic knots: anchor BOTH t_a and t_b of held/long segments, plus phrase-break dwell knots
    knots_t: list[float] = []
    knots_v: list[np.ndarray] = []

    def _add_knot(tk: float, vk: np.ndarray):
        if knots_t and tk - knots_t[-1] < 0.015:
            # Merge into previous knot by averaging if very close (preserves monotonicity for PCHIP)
            knots_v[-1] = 0.5 * (knots_v[-1] + vk)
            return
        knots_t.append(float(tk))
        knots_v.append(vk.copy())

    for si, (seg, cand) in enumerate(zip(segments, chosen)):
        v = np.asarray(cand, dtype=float)  # (6,)
        _add_knot(seg["t_a"], v)
        if seg["t_b"] - seg["t_a"] >= 0.055:
            # Anchor near end of active segment so held contacts NEVER drift mid-hold!
            t_end_anchor = seg["t_b"] - 0.012
            if si + 1 < len(segments) and segments[si + 1]["t_a"] - seg["t_b"] > 0.35:
                # Phrase break: hold steady through end, dwell calmly, then start moving purposefully
                _add_knot(t_end_anchor, v)
                gap_air = segments[si + 1]["t_a"] - seg["t_b"]
                t_move = max(seg["t_b"] + 0.04, segments[si + 1]["t_a"] - min(0.45, 0.55 * gap_air))
                if t_move - knots_t[-1] >= 0.04:
                    _add_knot(t_move, v)
            else:
                _add_knot(t_end_anchor, v)
        elif si + 1 < len(segments) and segments[si + 1]["t_a"] - seg["t_b"] > 0.35:
            gap_air = segments[si + 1]["t_a"] - seg["t_b"]
            t_move = max(seg["t_b"] + 0.04, segments[si + 1]["t_a"] - min(0.45, 0.55 * gap_air))
            if t_move - knots_t[-1] >= 0.04:
                _add_knot(t_move, v)

    kt = np.asarray(knots_t, dtype=float)
    kv = np.asarray(knots_v, dtype=float)
    if len(kt) < 2:
        vals = np.repeat(kv[:1], nf, axis=0)
    else:
        # Clamp endpoints flat outside [kt[0], kt[-1]]
        t_eval = np.clip(times, kt[0], kt[-1])
        pchip = PchipInterpolator(kt, kv, axis=0)
        vals = pchip(t_eval)

    wrist_xyz = vals[:, :3].copy()
    wrist_roll = vals[:, 3].copy()
    wrist_flex = vals[:, 4].copy()
    wrist_dev = vals[:, 5].copy()

    # Single smooth ballistic arc ONLY on true airborne leaps (dx > 55 mm & gap_air >= 0.045 s)
    for s1, s2, c1, c2 in zip(segments, segments[1:], chosen, chosen[1:]):
        gap_air = s2["t_a"] - s1["t_b"]
        dx = float(np.hypot(c2[0] - c1[0], c2[2] - c1[2]))
        if gap_air >= 0.045 and dx >= 0.055:
            i0 = int(np.searchsorted(times, s1["t_b"], side="left"))
            i1 = int(np.searchsorted(times, s2["t_a"], side="right"))
            if i1 - i0 >= 3:
                u = np.clip((times[i0:i1] - s1["t_b"]) / max(gap_air, 1e-4), 0.0, 1.0)
                arc_h = min(0.030, 0.004 + 0.095 * dx) * min(1.0, gap_air / 0.14)
                # Asymmetric pianist ballistic arc (peaks slightly before midpoint at u ~ 0.44)
                bump = np.sin(np.pi * np.power(u, 0.85)) ** 1.6
                wrist_xyz[i0:i1, 1] += arc_h * bump

    # Contextual phrase-relative loudness & chord weight sink (NO blind -6..-12 mm on every dyad!)
    strike_segs = [seg for seg in segments if seg["n_strike"] > 0]
    energy = np.zeros(nf, dtype=float)
    sink_y = np.zeros(nf, dtype=float)
    sink_flex = np.zeros(nf, dtype=float)
    stiff = np.ones(nf, dtype=float)

    if strike_segs:
        st_times = np.array([seg["t_a"] for seg in strike_segs], dtype=float)
        st_vels = np.array([seg["max_vel"] for seg in strike_segs], dtype=float)
        for idx_s, seg in enumerate(strike_segs):
            t_on = seg["t_a"]
            # Phrase-relative loudness inside +/-3.0 s local window
            in_win = np.abs(st_times - t_on) <= 3.0
            v_win = st_vels[in_win]
            v_lo = float(np.percentile(v_win, 20)) if len(v_win) >= 4 else 0.35
            v_hi = float(np.percentile(v_win, 90)) if len(v_win) >= 4 else 0.85
            rel_loud = float(np.clip((seg["max_vel"] - v_lo) / max(0.14, v_hi - v_lo), 0.0, 1.0))
            # Local chord density (chords/sec in +/-1.2s): frequent rapid chords stay compact!
            chord_rate = sum(1 for j, o in enumerate(strike_segs) if o["n_strike"] >= 2 and abs(o["t_a"] - t_on) <= 1.2) / 2.4
            chord_w = float(np.clip((seg["n_strike"] - 1) / 2.0, 0.0, 1.0))
            # Calm core: quiet/normal single notes get tiny 1-2 mm yield; loud accented chords up to ~8.5 mm
            amp_m = (0.0012 + 0.0075 * rel_loud * (0.28 + 0.72 * chord_w)) / (1.0 + 0.50 * chord_rate)
            # Only pulse meaningfully when there is at least mild musical emphasis
            if amp_m >= 0.0018:
                peak_t = t_on + 0.024
                sigma = 0.055 if seg["n_strike"] >= 2 else 0.040
                i0 = max(0, int(np.searchsorted(times, peak_t - 3.0 * sigma)))
                i1 = min(nf, int(np.searchsorted(times, peak_t + 3.5 * sigma)))
                if i1 > i0:
                    pulse = np.exp(-0.5 * ((times[i0:i1] - peak_t) / sigma) ** 2)
                    sink_y[i0:i1] += amp_m * pulse
                    sink_flex[i0:i1] += np.deg2rad(min(5.5, amp_m * 620.0)) * pulse
            # Energy envelope
            i0e = max(0, int(np.searchsorted(times, t_on - 0.12)))
            i1e = min(nf, int(np.searchsorted(times, seg["t_b"] + 0.15)))
            if i1e > i0e:
                energy[i0e:i1e] = np.maximum(energy[i0e:i1e], 0.25 + 0.75 * rel_loud)

    # Cap cumulative overlapping impulses softly by remaining vertical travel
    sink_y = 0.010 * np.tanh(sink_y / 0.010)
    sink_flex = np.deg2rad(6.5) * np.tanh(sink_flex / np.deg2rad(6.5))
    wy_floor = wy_base - 0.012
    wrist_xyz[:, 1] = np.maximum(wy_floor, wrist_xyz[:, 1] - sink_y)
    wrist_flex = wrist_flex + sink_flex
    energy = gaussian_filter1d(energy, sigma=max(1.0, 0.06 / max(dt, 1e-4)))

    # Relax wrist stiffness slightly ONLY on genuinely wide spans (still verified FK-feasible!)
    for seg in segments:
        if seg["span_st"] >= 9:
            i0 = max(0, int(np.searchsorted(times, seg["t_a"] - 0.04)))
            i1 = min(nf, int(np.searchsorted(times, seg["t_b"] + 0.04)))
            stiff[i0:i1] = np.minimum(stiff[i0:i1], 0.45 if seg["span_st"] >= 11 else 0.65)
    stiff = gaussian_filter1d(stiff, sigma=max(1.0, 0.03 / max(dt, 1e-4)))

    return wrist_xyz, wrist_roll, wrist_flex, wrist_dev, stiff, energy


def _separate_two_hands_v6(wL: np.ndarray, wR: np.ndarray, ext_L: float, ext_R: float, times: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Pass-B coupled L/R separation: smooth lateral clearance + gentle vertical over-under if hands cross."""
    dt = float(times[1] - times[0]) if len(times) > 1 else 1.0 / 60.0
    need = (wL[:, 0] + ext_L + HANDS_CLEAR_M) - (wR[:, 0] + ext_R)
    push = np.maximum(0.0, need)
    max_push_mm = float(push.max() * 1000.0) if len(push) else 0.0
    if max_push_mm <= 0.1:
        return wL, wR, 0.0
    sigma = max(1.0, 0.08 / max(dt, 1e-4))
    wL = wL.copy(); wR = wR.copy()
    # Lateral push up to 24 mm each; if hands truly cross deeper than 48 mm, gently lift R over L vertically
    lat = gaussian_filter1d(np.minimum(push, 0.048), sigma=sigma)
    wL[:, 0] -= 0.5 * lat
    wR[:, 0] += 0.5 * lat
    cross_excess = np.maximum(0.0, push - 0.048)
    if float(cross_excess.max()) > 1e-4:
        lift_r = gaussian_filter1d(np.minimum(0.024, 0.35 * cross_excess), sigma=sigma)
        wR[:, 1] += lift_r
    return wL, wR, max_push_mm


def _plan_3route_tips(
    sch,
    kb,
    side: str,
    off: np.ndarray,
    pad_c: np.ndarray,
    rest_y: np.ndarray,
    wy_base: float,
    times: np.ndarray,
    wrist_xyz: np.ndarray,
    spots: dict[str, np.ndarray],
    bk_boxes: list[dict],
    *,
    use_route: bool = True,
) -> tuple[np.ndarray, np.ndarray, float, list[dict]]:
    """Build homotopy-safe 3D fingertip routes for all 5 digits (including thumb) with 3-route black-key selection.

    Routes scored per free interval [prev_end .. next_touch]:
      - 'stay_in_slot'   : stay inside white-key slot when clear & no black key between endpoints
      - 'withdraw_front' : withdraw +Z past black-key nose then slide laterally
      - 'step_over'      : arc smoothly above depressed black-key crown then descend onto target
    """
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else 1.0 / 60.0
    sgn = 1.0 if side == "R" else -1.0
    white_top = float(kb.rest_pos[0, 1] + kb.region_lo[0, 1])
    bk_front_z = float(max(b["z_front"] for b in bk_boxes))
    bk_top_rest = float(max(b["y_top"] for b in bk_boxes))

    tips = np.zeros((nf, 5, 3), dtype=float)
    weight = np.full((nf, 5), W_REST_V6, dtype=float)
    own = np.full((nf, 5), -1, dtype=int)
    route_log: list[dict] = []

    # Precompute active pressing intervals & per-frame pressed flags for held-neighbor awareness
    events_by_f = {f: sorted(sch.finger[side][f], key=lambda e: (e["on"], e["touch"])) for f in range(1, 6)}
    for f in range(1, 6):
        for e in events_by_f[f]:
            i0 = max(0, int(np.searchsorted(times, e["touch"], side="left")))
            i1 = min(nf, int(np.searchsorted(times, e["end"], side="right")))
            own[i0:i1, f - 1] = e["key"]

    def _s5(u):
        u = np.clip(u, 0.0, 1.0)
        return u * u * u * (10.0 - 15.0 * u + 6.0 * u * u)

    def _bk_between(x0: float, x1: float, margin: float = 0.006) -> list[dict]:
        lo_x, hi_x = min(x0, x1) - margin, max(x0, x1) + margin
        return [b for b in bk_boxes if b["x_hi"] >= lo_x and b["x_lo"] <= hi_x]

    def _bk_top_at(b: dict, t_s: float) -> float:
        # Depressed black key top is lower when pressed; evaluate real key frame
        ang = float(sch.key_angle(b["key"], t_s))
        if abs(ang) < 1e-6:
            return b["y_top"]
        R, o = kb.frame(b["key"], ang)
        c = kb.prim_c[b["key"], 0]; h = kb.prim_h[b["key"], 0]
        corners = o + np.array([
            R @ (c + np.array([sx * h[0], sy * h[1], sz * h[2]]))
            for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
        ])
        return float(corners[:, 1].max())

    # Initialize baseline idle resting position from wrist + home offset
    for fi in range(5):
        tips[:, fi, 0] = wrist_xyz[:, 0] + off[fi, 0]
        tips[:, fi, 1] = np.maximum(white_top + pad_c[fi] + 0.004, wrist_xyz[:, 1] + off[fi, 1])
        tips[:, fi, 2] = wrist_xyz[:, 2] + off[fi, 2]

    worst_strike_err = 0.0

    for f in range(1, 6):
        fi = f - 1
        lane = events_by_f[f]
        if not lane:
            continue

        # 1) Place exact contact trajectories during [touch .. end]
        ev_spots_on = []
        ev_spots_end = []
        for e in lane:
            sp = spots[e["id"]]
            i0 = max(0, int(np.searchsorted(times, e["touch"], side="left")))
            i1 = min(nf, int(np.searchsorted(times, e["end"], side="right")))
            p_on = _key_spot_at(kb, sch, e["key"], f, float(e["on"]), want_z=float(sp[2]))
            p_on_c = p_on + np.array([0.0, pad_c[fi], 0.0])
            p_end = _key_spot_at(kb, sch, e["key"], f, float(e["end"]), want_z=float(sp[2]))
            p_end_c = p_end + np.array([0.0, pad_c[fi] + 0.003, 0.0])
            ev_spots_on.append(p_on_c)
            ev_spots_end.append(p_end_c)
            for i in range(i0, i1):
                p_i = _key_spot_at(kb, sch, e["key"], f, float(times[i]), want_z=float(sp[2]))
                tips[i, fi] = p_i + np.array([0.0, pad_c[fi], 0.0])
                weight[i, fi] = W_ON_V6

        # 2) Route every free interval between consecutive strikes (and lead-in / tail)
        for idx_e, e_next in enumerate(lane):
            t_touch = float(e_next["touch"])
            p_dst = ev_spots_on[idx_e]
            if idx_e == 0:
                t_prev_end = max(float(times[0]), t_touch - 0.30)
                i_start = int(np.searchsorted(times, t_prev_end, side="left"))
                p_src = tips[i_start, fi].copy()
                k_prev = -1
            else:
                e_prev = lane[idx_e - 1]
                t_prev_end = float(e_prev["end"])
                p_src = ev_spots_end[idx_e - 1].copy()
                k_prev = e_prev["key"]

            avail_s = t_touch - t_prev_end
            i_a = max(0, int(np.searchsorted(times, t_prev_end, side="left")))
            i_b = min(nf, int(np.searchsorted(times, t_touch, side="left")))
            if i_b <= i_a:
                continue

            u = np.clip((times[i_a:i_b] - t_prev_end) / max(avail_s, 1e-4), 0.0, 1.0)
            s_u = _s5(u)
            k_next = e_next["key"]
            same_key = k_prev == k_next
            dx_move = abs(float(p_dst[0] - p_src[0]))

            # Same-key restrike: clean vertical bounce
            if same_key:
                lift_h = min(0.011, 0.0045 + 0.04 * max(0.0, avail_s))
                tips[i_a:i_b, fi, 0] = p_src[0] + s_u * (p_dst[0] - p_src[0])
                tips[i_a:i_b, fi, 2] = p_src[2] + s_u * (p_dst[2] - p_src[2])
                tips[i_a:i_b, fi, 1] = p_src[1] + s_u * (p_dst[1] - p_src[1]) + lift_h * np.sin(np.pi * u)
                weight[i_a:i_b, fi] = np.maximum(weight[i_a:i_b, fi], 0.30)
                continue

            # Identify black keys along/adjacent to this free transit
            cross_bks = [b for b in _bk_between(float(p_src[0]), float(p_dst[0]), margin=0.007)
                         if b["key"] not in (k_prev, k_next)]
            in_bk_zone = (min(float(p_src[2]), float(p_dst[2])) < bk_front_z + 0.016) or any(
                float(tips[i_a:i_b, fi, 2].min()) < bk_front_z + 0.016 for _ in (0,)
            )
            # Check whether neighbor fingers hold keys during this interval (constrains wrist withdrawal!)
            other_held_frac = float((own[i_a:i_b, [j for j in range(5) if j != fi]] >= 0).any(axis=1).mean())
            deep_anchor = other_held_frac > 0.25 and float(wrist_xyz[i_a:i_b, 2].mean()) < 0.085

            if not use_route or not cross_bks or not in_bk_zone:
                # Direct smooth arc
                lift_h = min(0.014, 0.004 + 0.08 * dx_move) * min(1.0, max(0.25, avail_s / 0.12))
                if avail_s < 0.035:
                    lift_h = min(lift_h, 0.004)  # guard <35 ms against 1-frame spike
                tips[i_a:i_b, fi, 0] = p_src[0] + s_u * (p_dst[0] - p_src[0])
                tips[i_a:i_b, fi, 2] = p_src[2] + s_u * (p_dst[2] - p_src[2])
                tips[i_a:i_b, fi, 1] = p_src[1] + s_u * (p_dst[1] - p_src[1]) + lift_h * np.sin(np.pi * u)
                weight[i_a:i_b, fi] = np.maximum(weight[i_a:i_b, fi], 0.22)
                continue

            # Score all 3 routes: stay_in_slot, withdraw_front, step_over
            # Check if a black key strictly separates x_src and x_dst
            sep_bks = [b for b in cross_bks if min(p_src[0], p_dst[0]) < b["x_mid"] < max(p_src[0], p_dst[0])]
            t_mid_int = 0.5 * (t_prev_end + t_touch)
            bk_top_dyn = max(_bk_top_at(b, t_mid_int) for b in cross_bks)
            # Also check if a neighboring black key is rising/releasing mid-interval
            bk_top_max = max(bk_top_dyn, max(_bk_top_at(b, t_touch - 0.015) for b in cross_bks))
            z_front_clear = bk_front_z + 0.015

            # Route 1: stay_in_slot (feasible ONLY if NO black key separates src & dst and path stays outside flank)
            if not sep_bks and dx_move < 0.016:
                c_stay = 0.5 + 8.0 * dx_move
            else:
                c_stay = 1e6  # impossible without slicing through a black key!

            # Route 2: withdraw_front (+Z out past nose, slide X, re-enter -Z)
            dz_out = max(0.0, z_front_clear - p_src[2]) + max(0.0, z_front_clear - p_dst[2])
            dist_withdraw = dx_move + dz_out
            speed_w = dist_withdraw / max(avail_s, 0.03)
            # Heavily penalize withdraw_front when neighbors anchor the hand deep (the 00:42.2 U-turn trap!)
            # or when time is tight (< 0.16s)
            c_withdraw = (
                22.0 * dist_withdraw
                + 4.5 * (speed_w ** 2)
                + (12.0 if deep_anchor else 0.0)
                + (8.0 if avail_s < 0.16 else 0.0)
                + (2.5 if f == 1 else 0.0)
            )

            # Route 3: step_over (lift cleanly above bk_top_max + pad_c + 6mm, transit laterally, descend)
            clear_y = bk_top_max + pad_c[fi] + (0.0065 if f >= 2 else 0.0055)
            dy_up = max(0.0, clear_y - p_src[1]) + max(0.0, clear_y - p_dst[1])
            dist_over = dx_move + dy_up
            speed_o = dist_over / max(avail_s, 0.03)
            # Guard <35ms short windows: step_over still safer than slicing, but cap vertical excursion smoothly
            c_over = (
                18.0 * dist_over
                + 3.2 * (speed_o ** 2)
                + (1.5 if other_held_frac > 0.5 and f in (3, 4) else 0.0)
            )

            scores = {"stay_in_slot": c_stay, "withdraw_front": c_withdraw, "step_over": c_over}
            route = min(scores, key=scores.get)
            route_log.append({
                "finger": f,
                "t_a": round(t_prev_end, 4),
                "t_b": round(t_touch, 4),
                "availMs": round(avail_s * 1000.0, 1),
                "k_prev": k_prev,
                "k_next": k_next,
                "route": route,
                "scores": {k: round(v, 2) if v < 1e5 else 9999.0 for k, v in scores.items()},
            })

            if route == "stay_in_slot":
                tips[i_a:i_b, fi, 0] = p_src[0] + s_u * (p_dst[0] - p_src[0])
                tips[i_a:i_b, fi, 2] = p_src[2] + s_u * (p_dst[2] - p_src[2])
                tips[i_a:i_b, fi, 1] = p_src[1] + s_u * (p_dst[1] - p_src[1]) + 0.004 * np.sin(np.pi * u)
                weight[i_a:i_b, fi] = np.maximum(weight[i_a:i_b, fi], 0.25)
            elif route == "withdraw_front":
                # Smooth 3-phase: withdraw (+Z) over [0..0.32], slide X over [0.22..0.78], enter (-Z) over [0.68..1.0]
                u_x = _s5((u - 0.20) / 0.60)
                z_bump = np.sin(np.pi * u) ** 1.2
                z_base = p_src[2] + s_u * (p_dst[2] - p_src[2])
                z_want = np.maximum(z_base, z_base + z_bump * np.maximum(0.0, z_front_clear - z_base))
                tips[i_a:i_b, fi, 0] = p_src[0] + u_x * (p_dst[0] - p_src[0])
                tips[i_a:i_b, fi, 2] = z_want
                tips[i_a:i_b, fi, 1] = p_src[1] + s_u * (p_dst[1] - p_src[1]) + 0.005 * np.sin(np.pi * u)
                weight[i_a:i_b, fi] = np.maximum(weight[i_a:i_b, fi], W_ROUTE_V6)
            else:
                # step_over: rise early [0..0.28], transit X while HIGH [0.18..0.82], descend vertically [0.72..1.0]
                if avail_s < 0.035:
                    # Short-window guard: smooth gentle clearance without 1-frame snap
                    u_x = s_u
                    y_arc = np.maximum(p_src[1] + s_u * (p_dst[1] - p_src[1]), clear_y - 0.003)
                else:
                    u_x = _s5((u - 0.14) / 0.70)
                    # Plateau envelope high over the black key during [0.16..0.84]
                    up_env = _s5(u / 0.24)
                    dn_env = _s5((1.0 - u) / 0.26)
                    hi_env = np.minimum(up_env, dn_env)
                    y_lin = p_src[1] + s_u * (p_dst[1] - p_src[1])
                    y_arc = y_lin + hi_env * np.maximum(0.0, clear_y - y_lin)
                tips[i_a:i_b, fi, 0] = p_src[0] + u_x * (p_dst[0] - p_src[0])
                tips[i_a:i_b, fi, 2] = p_src[2] + s_u * (p_dst[2] - p_src[2])
                tips[i_a:i_b, fi, 1] = y_arc
                weight[i_a:i_b, fi] = np.maximum(weight[i_a:i_b, fi], W_ROUTE_V6)

    # 3) Idle black-adjacent hover protection (Case B): prevent idle fingers from starting inside black-key walls!
    if use_route:
        for fi in range(5):
            f = fi + 1
            lane = events_by_f[f]
            next_idx = 0
            for i in range(nf):
                if own[i, fi] >= 0:
                    continue
                while next_idx < len(lane) and float(lane[next_idx]["touch"]) < float(times[i]):
                    next_idx += 1
                if tips[i, fi, 2] < bk_front_z + 0.012:
                    tx = float(tips[i, fi, 0])
                    near_bk = [b for b in bk_boxes if b["x_lo"] - 0.006 <= tx <= b["x_hi"] + 0.006]
                    if near_bk:
                        b = near_bk[0]
                        # Bias X smoothly toward upcoming key's side (if within 0.8s) or nearest safe side
                        bias_x = tx
                        if next_idx < len(lane) and float(lane[next_idx]["touch"]) - float(times[i]) <= 0.85:
                            k_nxt = lane[next_idx]["key"]
                            x_nxt = float(kb.rest_pos[k_nxt, 0])
                            if x_nxt >= b["x_mid"]:
                                bias_x = max(tx, b["x_hi"] + 0.0055)
                            else:
                                bias_x = min(tx, b["x_lo"] - 0.0055)
                        # Always stay safely above black-key crown while deep & idle (prevents buried-inside-BK local min!)
                        min_y_bk = bk_top_rest + pad_c[fi] + 0.0085
                        tips[i, fi, 0] = 0.65 * tips[i, fi, 0] + 0.35 * bias_x
                        if tips[i, fi, 1] < min_y_bk:
                            tips[i, fi, 1] = min_y_bk
                            weight[i, fi] = max(weight[i, fi], 0.90)

    # 4) Non-crossing lateral neighbor spacing on free frames (keeps thumb-under free to cross)
    min_dx = 0.011
    for f0 in range(1, 4):  # f2-3, f3-4, f4-5 (never block thumb f1 crossings)
        free0 = (own[:, f0] < 0)
        free1 = (own[:, f0 + 1] < 0)
        gap = sgn * (tips[:, f0 + 1, 0] - tips[:, f0, 0])
        need = np.maximum(0.0, min_dx - gap)
        both = free0 & free1
        tips[both, f0, 0] -= 0.5 * sgn * need[both]
        tips[both, f0 + 1, 0] += 0.5 * sgn * need[both]
        only0 = free0 & ~free1
        tips[only0, f0, 0] -= sgn * need[only0]
        only1 = ~free0 & free1
        tips[only1, f0 + 1, 0] += sgn * need[only1]

    # 5) Self-check exact contact placement at every strike onset
    for f in range(1, 6):
        fi = f - 1
        E = events_by_f[f]
        for idx, e in enumerate(E):
            i = int(np.clip(round((float(e["on"]) - float(times[0])) / dt), 0, nf - 1))
            if idx + 1 < len(E) and int(np.clip(round((float(E[idx + 1]["on"]) - float(times[0])) / dt), 0, nf - 1)) == i:
                continue
            sp = spots[e["id"]]
            p_on_exp = _key_spot_at(kb, sch, e["key"], f, float(e["on"]), want_z=float(sp[2]))
            err = float(np.linalg.norm(tips[i, fi, [0, 2]] - p_on_exp[[0, 2]]))
            if err > worst_strike_err:
                worst_strike_err = err

    return tips, weight, worst_strike_err, route_log


def _build_articulation_and_canopy(sch, side: str, times: np.ndarray, vel: dict[str, float], energy: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build contextual MCP/PIP/DIP targets, inter-note shape memory, and octave/broken-octave canopy lock."""
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else 1.0 / 60.0
    mcp = np.zeros((nf, 5), dtype=float)
    pip = np.zeros((nf, 5), dtype=float)
    dip_bias = np.zeros((nf, 5), dtype=float)
    mem = np.zeros((nf, 5), dtype=float)

    for fi in range(5):
        m0, p0, _ = ha.PLAY_FLEX_DEG[fi + 1]
        mcp[:, fi] = m0
        pip[:, fi] = p0

    own = np.full((nf, 5), -1, dtype=int)
    for f in range(1, 6):
        fi = f - 1
        lane = sorted(sch.finger[side][f], key=lambda e: e["on"])
        for idx, e in enumerate(lane):
            i0 = max(0, int(np.searchsorted(times, e["touch"], side="left")))
            i1 = min(nf, int(np.searchsorted(times, e["off"], side="right")))
            own[i0:i1, fi] = e["key"]
            v = float(vel.get(e["id"], e.get("velocity", 0.5)))
            is_bk = _is_black_key(e["key"])
            dur = float(e["off"] - e["on"])
            # Contextual strike shape: flatter pad on quiet legato / black keys; slightly crisper arch on brisk/loud strikes
            if f >= 2:
                if is_bk:
                    m_t, p_t, d_b = 14.0, 13.0, -3.5
                elif dur >= 0.35 and v < 0.60:
                    m_t, p_t, d_b = 13.5, 13.5, -2.5   # flatter singing legato
                elif dur <= 0.11:
                    m_t, p_t, d_b = 19.5, 20.5, +3.0   # curved crisp staccato
                else:
                    m_t, p_t, d_b = 16.5 + 3.0 * v, 17.0 + 3.0 * v, 1.5 * (v - 0.5)
                mcp[i0:i1, fi] = m_t
                pip[i0:i1, fi] = p_t
                dip_bias[i0:i1, fi] = d_b
                # Inter-note shape memory: if same finger returns within 0.65s, preserve shape instead of resetting to home!
                if idx + 1 < len(lane):
                    gap = float(lane[idx + 1]["touch"] - e["off"])
                    if 0.0 < gap <= 0.65:
                        j1 = min(nf, int(np.searchsorted(times, lane[idx + 1]["touch"], side="left")))
                        if j1 > i1:
                            decay = float(np.clip(1.0 - gap / 0.65, 0.25, 1.0))
                            mcp[i1:j1, fi] = m_t
                            pip[i1:j1, fi] = p_t
                            dip_bias[i1:j1, fi] = d_b * 0.6
                            mem[i1:j1, fi] = decay

    # Octave & rapid broken-octave canopy lock (simultaneous span >= 10 st OR alternating outer fingers <= 0.30s)
    own_pos = own >= 0
    k_hi = np.where(own_pos, own, -1).max(axis=1)
    k_lo = np.where(own_pos, own, 999).min(axis=1)
    wide_raw = (own_pos.sum(axis=1) >= 2) & ((k_hi - k_lo) >= 10)
    oct_raw = maximum_filter1d(wide_raw.astype(float), size=9, mode="nearest")
    # Also detect broken octaves (f1 & f5/f4 spanning >= 10 st within 0.30 s)
    outer_evs = sorted(
        [(float(e["on"]), float(e["off"]), f, e["key"]) for f in (1, 4, 5) for e in sch.finger[side][f]],
        key=lambda x: x[0],
    )
    for (t1, off1, f1, k1), (t2, off2, f2, k2) in zip(outer_evs, outer_evs[1:]):
        if f1 != f2 and 1 in (f1, f2) and abs(k2 - k1) >= 10 and -0.05 <= t2 - off1 <= 0.30:
            ia = max(0, int(np.searchsorted(times, t1 - 0.04)))
            ib = min(nf, int(np.searchsorted(times, max(off1, off2) + 0.04)))
            oct_raw[ia:ib] = np.maximum(oct_raw[ia:ib], 0.85)
    oct_lock = np.clip(gaussian_filter1d(oct_raw, sigma=max(1.0, 0.04 / max(dt, 1e-4))), 0.0, 1.0)

    sig = max(1.0, 0.025 / max(dt, 1e-4))
    mcp = gaussian_filter1d(mcp, sigma=sig, axis=0)
    pip = gaussian_filter1d(pip, sigma=sig, axis=0)
    dip_bias = np.clip(gaussian_filter1d(dip_bias, sigma=sig, axis=0), -10.0, 10.0)
    mem = np.clip(gaussian_filter1d(mem, sigma=sig, axis=0), 0.0, 1.0)
    return mcp, pip, dip_bias, mem, oct_lock


def verify_fitted_homotopy(hs, X_fit: np.ndarray, plan: V6Plan, kb, sch, times: np.ndarray) -> tuple[list[dict], np.ndarray, np.ndarray]:
    """Re-verify fitted poses AFTER _fit_chunk and BEFORE GPU iter 0 (Orchestrator Section 3.2).

    Checks actual fitted distal + middle phalanx positions of non-pressing fingers against nearby
    black keys in their depressed frames. If a fitted finger ended up on the wrong lateral side of
    a black key relative to its upcoming strike OR deeply embedded (> 2.0 mm) into a black-key wall,
    returns (violations, patched_tips, patched_weight) so _fit_chunk can repair ONLY those local spans!
    """
    nf = len(times)
    bk_boxes = _black_key_boxes(kb)
    bk_front_z = max(b["z_front"] for b in bk_boxes)
    side = hs.side
    events_by_f = {f: sorted(sch.finger[side][f], key=lambda e: e["touch"]) for f in range(1, 6)}

    own = np.full((nf, 5), -1, dtype=int)
    for f in range(1, 6):
        for e in events_by_f[f]:
            i0 = max(0, int(np.searchsorted(times, e["touch"], side="left")))
            i1 = min(nf, int(np.searchsorted(times, e["end"], side="right")))
            own[i0:i1, f - 1] = e["key"]

    tips_new = plan.tips.copy()
    wt_new = plan.weight.copy()
    violations = []

    # Stride every 2nd frame for fast CPU FK broadphase (~35 ms on 12k frames), checking ALL non-pressing digits
    # (including long-idle digits!) so NO finger ever starts GPU iter 0 buried below a black key's midplane!
    for fi in range(5):
        f = fi + 1
        lane = events_by_f[f]
        next_ptr = 0
        bad_frames = []
        for i in range(0, nf, 2):
            if own[i, fi] >= 0:
                continue
            t_i = float(times[i])
            while next_ptr < len(lane) and float(lane[next_ptr]["touch"]) < t_i:
                next_ptr += 1
            has_near_next = next_ptr < len(lane) and (float(lane[next_ptr]["touch"]) - t_i <= 0.45)
            fk = hs.h.fk(X_fit[i])
            # Check pad centre + distal + middle phalanx joints
            pad_c_w = (fk["p"][fi, 2] + hs.tips[fi] @ fk["R"][fi, 2].T).mean(axis=0)
            p_dip = fk["p"][fi, 2]
            p_pip = fk["p"][fi, 1]
            # Broadphase Z check
            if min(pad_c_w[2], p_dip[2], p_pip[2]) > bk_front_z + 0.012:
                continue
            k_next = lane[next_ptr]["key"] if has_near_next else -1
            x_next = float(kb.rest_pos[k_next, 0]) if k_next >= 0 else float(pad_c_w[0])
            pts_check = np.stack([pad_c_w, p_dip, p_pip], axis=0)
            rads = np.array([0.0055, 0.0065, 0.0075], dtype=float)
            near_bks = [b for b in bk_boxes if b["key"] != k_next and (b["x_lo"] - 0.010 <= pts_check[:, 0].max()) and (pts_check[:, 0].min() <= b["x_hi"] + 0.010)]
            if not near_bks:
                continue
            bk_ids = np.array([b["key"] for b in near_bks], dtype=int)
            ang = sch.angles(bk_ids, t_i)
            sd = kb.signed_distance(pts_check, rads, bk_ids, ang)
            deepest_mm = float(np.maximum(0.0, -sd).max()) * 1000.0
            # Wrong-side homotopy check (only when heading to a nearby upcoming key)
            wrong_side = False
            if has_near_next:
                for b in near_bks:
                    if (pad_c_w[0] - b["x_mid"]) * (x_next - b["x_mid"]) < 0.0 and pad_c_w[1] < b["y_top"] + 0.005 and pad_c_w[2] < b["z_front"] + 0.005:
                        wrong_side = True
                        break
            if deepest_mm > 1.5 or wrong_side:
                bad_frames.append((i, deepest_mm, wrong_side, max(b["y_top"] for b in near_bks), x_next))

        if not bad_frames:
            continue
        # Merge contiguous bad frames into windows and repair target trajectory cleanly (lift step_over + bias X)
        win_start = bad_frames[0][0]
        win_end = bad_frames[0][0]
        win_max_pen = bad_frames[0][1]
        win_ws = bad_frames[0][2]
        win_ytop = bad_frames[0][3]
        win_xnext = bad_frames[0][4]

        def _flush(a_f, b_f, pen, ws, yt, xn):
            lo_f = max(0, a_f - 3)
            hi_f = min(nf, b_f + 4)
            # Only lift frames where this finger is NOT pressing
            free_m = own[lo_f:hi_f, fi] < 0
            if not free_m.any():
                return
            idxs = np.arange(lo_f, hi_f)[free_m]
            target_y = yt + 0.0175
            tips_new[idxs, fi, 1] = np.maximum(tips_new[idxs, fi, 1], target_y)
            if ws:
                tips_new[idxs, fi, 0] = 0.55 * tips_new[idxs, fi, 0] + 0.45 * xn
            wt_new[idxs, fi] = np.maximum(wt_new[idxs, fi], 1.65)
            violations.append({
                "finger": f, "i0": int(lo_f), "i1": int(hi_f),
                "maxPenMm": round(pen, 2), "wrongSide": bool(ws),
            })

        for rec in bad_frames[1:]:
            if rec[0] <= win_end + 6:
                win_end = rec[0]
                win_max_pen = max(win_max_pen, rec[1])
                win_ws = win_ws or rec[2]
                win_ytop = max(win_ytop, rec[3])
            else:
                _flush(win_start, win_end, win_max_pen, win_ws, win_ytop, win_xnext)
                win_start, win_end, win_max_pen, win_ws, win_ytop, win_xnext = rec[0], rec[0], rec[1], rec[2], rec[3], rec[4]
        _flush(win_start, win_end, win_max_pen, win_ws, win_ytop, win_xnext)

    return violations, tips_new, wt_new


def plan_v6(
    sch,
    kb,
    H: dict,
    times: np.ndarray,
    vel: dict[str, float],
    *,
    use_route: bool = True,
    refinger_cb=None,
) -> dict[str, V6Plan]:
    """Run full Stage-1 V6 unified planning for BOTH hands (coupled Pass A + Pass B)."""
    t0_wall = time.perf_counter()
    nf = len(times)
    dt = float(times[1] - times[0]) if nf > 1 else 1.0 / 60.0
    bk_boxes = _black_key_boxes(kb)

    per_side_raw = {}
    for side in ("L", "R"):
        hs = H[side]["hs"]
        off = H[side]["off"]
        pad_c = H[side]["pad_c"]
        wy_base = float(H[side]["wy"])
        play_home = ha.make_play_home(hs)
        reach = ha.calibrate_fk_reach(hs, play_home)
        spots = _choose_adaptive_spots(sch, kb, side, off)
        segments = _build_event_segments(sch, kb, side, spots, pad_c, vel)
        if not segments:
            per_side_raw[side] = {
                "active": False, "spots": spots, "segments": [], "chosen": [],
                "infeasible": [], "fk_checks": 0, "finger_led": 0, "refinger_retries": 0,
            }
            continue

        chosen, infeas, fk_checks, fled = _solve_hand_viterbi_fk(hs, kb, sch, side, play_home, off, wy_base, reach, segments)
        refinger_retries = 0
        # Stage 1 -> Stage 0 infeasible-set feedback (bounded max 2 retries per hand; local-window FK check first!)
        severe_infeas = sorted((item for item in infeas if item[1] > 16.0), key=lambda item: -item[1])
        if severe_infeas and refinger_cb is not None:
            any_accepted = False
            for si_bad, err_bad, bad_ids in severe_infeas[:2]:
                seg_bad = segments[si_bad]
                t_win_a, t_win_b = seg_bad["t_a"] - 0.5, seg_bad["t_b"] + 0.5
                res_cb = refinger_cb(side, seg_bad["t_a"], seg_bad["t_b"], seg_bad["events"], f"fk_err_{err_bad}mm")
                ok_re, rb_fn = res_cb if isinstance(res_cb, tuple) else (bool(res_cb), None)
                if ok_re:
                    # The refinger callback replaces the Schedule object on both solvers.
                    sch = hs.s
                    spots2 = _choose_adaptive_spots(sch, kb, side, off)
                    segs2 = _build_event_segments(sch, kb, side, spots2, pad_c, vel)
                    # Evaluate ONLY the local ±0.5s window (10-15 segments instead of all 1200!)
                    loc_segs = [sg for sg in segs2 if sg["t_b"] >= t_win_a and sg["t_a"] <= t_win_b]
                    if loc_segs:
                        _, inf_loc, fk_loc, _ = _solve_hand_viterbi_fk(hs, kb, sch, side, play_home, off, wy_base, reach, loc_segs)
                        fk_checks += fk_loc
                        new_loc_worst = max((eb for _, eb, _ in inf_loc), default=0.0)
                    else:
                        new_loc_worst = 999.0
                    if new_loc_worst < err_bad - 2.0:
                        refinger_retries += 1
                        any_accepted = True
                        spots, segments = spots2, segs2
                        break  # remaining indices belong to the previous schedule
                    elif rb_fn is not None:
                        rb_fn()
                        sch = hs.s
            if any_accepted:
                chosen, infeas, fk2, fled = _solve_hand_viterbi_fk(hs, kb, sch, side, play_home, off, wy_base, reach, segments)
                fk_checks += fk2

        w_xyz, w_roll, w_flex, w_dev, w_stiff, energy = _build_wrist_spline(segments, chosen, times, wy_base, side)
        per_side_raw[side] = {
            "active": True, "spots": spots, "segments": segments, "chosen": chosen,
            "infeasible": infeas, "fk_checks": fk_checks, "finger_led": fled,
            "refinger_retries": refinger_retries,
            "wrist_xyz": w_xyz, "wrist_roll": w_roll, "wrist_flex": w_flex,
            "wrist_dev": w_dev, "wrist_stiff": w_stiff, "energy": energy,
        }

    # Pass B: coupled two-hand separation
    hands_push_mm = 0.0
    if per_side_raw["L"]["active"] and per_side_raw["R"]["active"]:
        wL, wR, hands_push_mm = _separate_two_hands_v6(
            per_side_raw["L"]["wrist_xyz"], per_side_raw["R"]["wrist_xyz"],
            float(H["L"]["ext"]), float(H["R"]["ext"]), times,
        )
        per_side_raw["L"]["wrist_xyz"] = wL
        per_side_raw["R"]["wrist_xyz"] = wR

    plans: dict[str, V6Plan] = {}
    wall_ms = round((time.perf_counter() - t0_wall) * 1000.0, 1)
    for side in ("L", "R"):
        raw = per_side_raw[side]
        wy_base = float(H[side]["wy"])
        if not raw["active"]:
            w0 = np.zeros((nf, 3), dtype=float)
            w0[:, 0] = -0.22 if side == "L" else 0.14
            w0[:, 1] = wy_base
            w0[:, 2] = 0.06
            tips0 = w0[:, None, :] + H[side]["off"][None, :, :]
            plans[side] = V6Plan(
                side=side, active=False, nf=nf, dt=dt, spots={},
                wrist_xyz=w0, wrist_roll=np.zeros(nf), wrist_flex=np.zeros(nf),
                wrist_dev=np.zeros(nf), wrist_stiff=np.ones(nf),
                tips=tips0, weight=np.full((nf, 5), W_REST_V6),
                mcp_tgt=np.zeros((nf, 5)), pip_tgt=np.zeros((nf, 5)),
                dip_bias=np.zeros((nf, 5)), mem_mask=np.zeros((nf, 5)),
                oct_lock=np.zeros(nf), energy=np.zeros(nf),
                route_log=[], stats={"active": False, "segments": 0},
            )
            continue

        tips, weight, worst_err, rlog = _plan_3route_tips(
            sch, kb, side, H[side]["off"], H[side]["pad_c"], H[side]["rest_y"], wy_base,
            times, raw["wrist_xyz"], raw["spots"], bk_boxes, use_route=use_route,
        )
        mcp_t, pip_t, dip_b, mem_m, oct_l = _build_articulation_and_canopy(sch, side, times, vel, raw["energy"])

        # Measure real planned wrist velocity & accel in /s units
        wv = np.linalg.norm(np.diff(raw["wrist_xyz"], axis=0) / max(dt, 1e-4), axis=1) if nf > 1 else np.zeros(1)
        wa = np.linalg.norm(np.diff(raw["wrist_xyz"], n=2, axis=0) / (max(dt, 1e-4) ** 2), axis=1) if nf > 2 else np.zeros(1)
        route_counts = {}
        for r in rlog:
            route_counts[r["route"]] = route_counts.get(r["route"], 0) + 1
        n_seg = len(raw["segments"])
        plans[side] = V6Plan(
            side=side, active=True, nf=nf, dt=dt, spots=raw["spots"],
            wrist_xyz=raw["wrist_xyz"], wrist_roll=raw["wrist_roll"],
            wrist_flex=raw["wrist_flex"], wrist_dev=raw["wrist_dev"],
            wrist_stiff=raw["wrist_stiff"], tips=tips, weight=weight,
            mcp_tgt=mcp_t, pip_tgt=pip_t, dip_bias=dip_b,
            mem_mask=mem_m, oct_lock=oct_l, energy=raw["energy"],
            route_log=rlog,
            stats={
                "active": True,
                "segments": n_seg,
                "fkChecks": raw["fk_checks"],
                "fingerLedSegments": raw["finger_led"],
                "fingerLedRatio": round(raw["finger_led"] / max(1, n_seg - 1), 3),
                "infeasibleSegments": len(raw["infeasible"]),
                "refingerRetries": raw["refinger_retries"],
                "routes": route_counts,
                "tipOffSpotAtStrikeMaxMm": round(worst_err * 1000.0, 2),
                "plannedWristVelMaxMmS": round(float(wv.max() * 1000.0), 1),
                "plannedWristAccMaxMs2": round(float(wa.max()), 2),
                "handsPushMm": round(hands_push_mm, 2),
                "wallMs": wall_ms,
            },
        )
    return plans
