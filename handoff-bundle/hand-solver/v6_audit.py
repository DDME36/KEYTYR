"""KEYTYR V6 Diagnostic & Pairwise Verification Harness.

Provides:
  1. Pairwise (frame, side, finger, key) contact-rights penetration scanning (proxy & mid-frame),
     ensuring an idle finger colliding with another finger's currently-pressed key is NEVER hidden.
  2. Event-level diffing (born / resolved / persisted) between any two pipeline stages.
  3. Motion diagnostics split by hand (L/R), hold duration (short vs long), P50/P95/max,
     whiplash/abduction-whip/MCP/crossing counters, and audit_v6_plan parity.
  4. Real Natural 7 skinned-mesh penetration audit on high-risk windows (with 14 corrective targets).
"""
from __future__ import annotations

import bisect
import json
import math
from pathlib import Path
from unittest.mock import patch

import numpy as np

__all__ = [
    "build_pairwise_rights",
    "pairwise_penetration_frame",
    "pairwise_penetration_events",
    "diff_penetration_events",
    "compute_motion_diagnostics",
    "check_risk_windows_mesh",
]

HERE = Path(__file__).resolve().parent


def build_pairwise_rights(contacts, times, *, pad_s: float = 0.010, tight: bool = True):
    """Build per-frame pairwise contact rights: rights[side][frame] -> set of (finger_0based, key_idx).

    Only the finger actually assigned to key_idx during its active interval has contact rights
    on key_idx. Every other finger on the same hand (and palm/arm = 5) is STILL checked against key_idx!
    """
    n_frames = len(times)
    rights = {s: [set() for _ in range(n_frames)] for s in ("L", "R")}
    for c in contacts:
        s = c.get("hand")
        if s not in rights:
            continue
        f_idx = int(c["finger"]) - 1
        k_idx = int(c["keyId"][3:]) - 21
        ph = c["phases"]
        t_lo = float(ph["press"][0]) - pad_s
        t_hi = (float(ph["hold"][1]) if tight else float(ph["release"][1])) + pad_s
        i0 = max(0, int(np.searchsorted(times, t_lo, side="left")))
        i1 = min(n_frames, int(np.searchsorted(times, t_hi, side="right")))
        for i in range(i0, i1):
            rights[s][i].add((f_idx, k_idx))
    return rights


def pairwise_penetration_frame(
    pose_s,
    solver_s,
    kb,
    sch,
    t: float,
    allowed_pairs: set[tuple[int, int]],
    *,
    pose_other=None,
    solver_other=None,
    threshold_mm: float = 0.0,
):
    """Evaluate exact pairwise proxy penetration at a single time t (CPU, exact geometry).

    Returns:
      max_ext_m: worst non-allowed finger/palm-vs-key penetration (metres)
      max_ff_m: worst intra-hand finger-finger overlap (metres)
      max_lr_m: worst L/R hand-hand overlap (metres)
      events: dict[(part_0to5, key_idx)] -> depth_mm for penetrations > threshold_mm
    """
    _, _, pads, sph = solver_s.geometry(pose_s)
    part_s = np.where(solver_s.sph_f < 0, 5, solver_s.sph_f)
    part_p = np.repeat(np.arange(5), solver_s.n_sub)
    pts = np.vstack((sph, pads))
    keys = kb.near(float(pts[:, 0].min()) - 0.012, float(pts[:, 0].max()) + 0.012)
    events = {}
    max_ext_m = 0.0
    if len(keys):
        ang = sch.angles(keys, t)
        sd_s = kb.signed_distance(sph, solver_s.sph_r, keys, ang)       # (Ns, K)
        sd_p = kb.signed_distance(pads, np.zeros(len(pads)), keys, ang) # (Np, K)
        for ki_pos, k_idx in enumerate(keys):
            k_int = int(k_idx)
            for part in range(6):
                if (part, k_int) in allowed_pairs:
                    continue
                ms = part_s == part
                pen = float(np.maximum(0.0, -sd_s[ms, ki_pos]).max()) if ms.any() else 0.0
                if part < 5:
                    mp = part_p == part
                    if mp.any():
                        pen = max(pen, float(np.maximum(0.0, -sd_p[mp, ki_pos]).max()))
                if pen > max_ext_m:
                    max_ext_m = pen
                pen_mm = pen * 1000.0
                if pen_mm > threshold_mm:
                    events[(part, k_int)] = round(pen_mm, 4)

    max_ff_m = 0.0
    for a_i, b_i in solver_s.ff_idx:
        ff = -(np.linalg.norm(sph[a_i, None] - sph[b_i], axis=-1) - solver_s.sph_r[a_i, None] - solver_s.sph_r[b_i])
        v = float(np.maximum(0.0, ff).max())
        if v > max_ff_m:
            max_ff_m = v

    max_lr_m = 0.0
    if pose_other is not None and solver_other is not None:
        sph_o = solver_other.geometry(pose_other)[3]
        lr = -(np.linalg.norm(sph[:, None] - sph_o[None], axis=-1) - solver_s.sph_r[:, None] - solver_other.sph_r[None])
        max_lr_m = float(np.maximum(0.0, lr).max())

    return max_ext_m, max_ff_m, max_lr_m, events


def pairwise_penetration_events(
    m,
    poses,
    solvers,
    sch,
    kb,
    *,
    threshold_mm: float = 2.0,
    tight: bool = True,
    frame_indices=None,
    check_midframes: bool = False,
    use_gpu: bool | None = None,
):
    """Scan frames with pairwise (finger, key) contact rights.

    Returns dict with:
      - events: dict["{frame}|{side}|f{part}|k{key}"] -> depth_mm (for penetrations > threshold_mm)
      - midEvents: dict["{frame}.5|{side}|f{part}|k{key}"] -> depth_mm (when check_midframes=True)
      - summary: maxMm, p95Mm, p99Mm, framesOver1Mm, framesOver2Mm, framesOver3Mm, eventCount,
                 bySide: {L/R: {...}}, handHandMaxMm, fingerFingerMaxMm
    """
    times = sch.times
    n_frames = len(times)
    sides = [s for s in ("L", "R") if s in poses and s in solvers]
    if frame_indices is None:
        idx = np.arange(n_frames, dtype=int)
    else:
        idx = np.asarray(sorted(set(int(i) for i in frame_indices if 0 <= int(i) < n_frames)), dtype=int)

    rights = build_pairwise_rights(m.get("contacts", ()), times, tight=tight)
    if len(idx) == 0:
        return {"events": {}, "midEvents": {}, "summary": {"frames": 0, "eventCount": 0, "framesOver2Mm": 0}}

    try:
        import torch
        can_gpu = bool(torch.cuda.is_available()) if use_gpu is None else bool(use_gpu)
    except ImportError:
        can_gpu = False

    events = {}
    per_frame_key_mm = {s: np.zeros(len(idx), dtype=float) for s in sides}
    per_frame_hh_mm = np.zeros(len(idx), dtype=float)
    per_frame_ff_mm = {s: np.zeros(len(idx), dtype=float) for s in sides}

    if can_gpu:
        import torch
        from gpu_refine import TorchHand, _box_sd

        dev = torch.device("cuda")
        if hasattr(sch, "values") and hasattr(sch, "columns"):
            ang_88 = np.zeros((len(idx), 88), dtype=np.float32)
            cols_k = list(sch.columns.keys())
            vals_k = [sch.columns[k] for k in cols_k]
            ang_88[:, cols_k] = sch.values[idx][:, vals_k]
        else:
            ang_88 = np.asarray([sch.angles(np.arange(88), float(times[fi])) for fi in idx], dtype=np.float32)

        T32 = lambda a: torch.as_tensor(np.asarray(a, np.float32), dtype=torch.float32, device=dev)
        TB = lambda a: torch.as_tensor(np.asarray(a, bool), dtype=torch.bool, device=dev)

        prep = {}
        for s in sides:
            sv = solvers[s]
            th = TorchHand(sv, dev)
            max_sub = max(sv.n_sub)
            sub_pad = np.zeros((5, max_sub, 3), dtype=np.float32)
            valid_flat = []
            for fi_f in range(5):
                nf_ = sv.n_sub[fi_f]
                sub_pad[fi_f, :nf_] = sv.tip_sub[fi_f]
                valid_flat.extend(fi_f * max_sub + np.arange(nf_))
            part_s = np.where(sv.sph_f < 0, 5, sv.sph_f)
            part_p = np.repeat(np.arange(5), sv.n_sub)
            part_all = np.concatenate([part_s, part_p])
            rad_all = np.r_[sv.sph_r, np.zeros(len(part_p), dtype=np.float32)].astype(np.float32)
            ff_pairs = [
                (torch.as_tensor(a_i, dtype=torch.long, device=dev),
                 torch.as_tensor(b_i, dtype=torch.long, device=dev))
                for a_i, b_i in sv.ff_idx
                if len(a_i) and len(b_i)
            ]
            prep[s] = dict(
                sv=sv, th=th,
                sub_pad=T32(sub_pad),
                valid_idx=torch.as_tensor(valid_flat, dtype=torch.long, device=dev),
                rad_t=T32(rad_all),
                part_masks=[TB(part_all == p) for p in range(6)],
                ff_pairs=ff_pairs,
                sph_r_t=T32(sv.sph_r),
            )

        chunk = 512
        with torch.no_grad():
            for a0 in range(0, len(idx), chunk):
                b0 = min(len(idx), a0 + chunk)
                sub_idx = idx[a0:b0]
                m_c = len(sub_idx)
                ang_c = ang_88[a0:b0]
                sph_by_s = {}
                for s in sides:
                    pr = prep[s]
                    X_t = T32(poses[s][sub_idx])
                    _, _, _, _, fk_R, fk_P = pr["th"].fk(X_t)
                    R2, P2 = fk_R[:, :, 2], fk_P[:, :, 2]
                    pads = (P2[:, :, None] + torch.matmul(pr["sub_pad"], R2.transpose(-1, -2))).reshape(m_c, -1, 3)[:, pr["valid_idx"]]
                    sph, _, _ = pr["th"].geometry(X_t, need_tips=False)
                    pts = torch.cat([sph, pads], dim=1)   # (m_c, Np, 3)
                    sph_by_s[s] = sph

                    xlo = pts[..., 0].min(1).values.cpu().numpy()
                    xhi = pts[..., 0].max(1).values.cpu().numpy()
                    near = [list(kb.near(float(xlo[bi]) - 0.012, float(xhi[bi]) + 0.012)) for bi in range(m_c)]
                    K = max((len(nk) for nk in near), default=0)
                    if K > 0:
                        kidx = np.zeros((m_c, K), int)
                        valid = np.zeros((m_c, K), bool)
                        for bi, nk in enumerate(near):
                            if nk:
                                kidx[bi, :len(nk)] = nk
                                valid[bi, :len(nk)] = True
                        R_k, o_k = kb.frames(kidx.ravel(), np.take_along_axis(ang_c, kidx, 1).ravel())
                        R_t = T32(R_k).reshape(m_c, K, 3, 3)
                        o_t = T32(o_k).reshape(m_c, K, 3)
                        pc_t, ph_t, pt_t = T32(kb.prim_c[kidx]), T32(kb.prim_h[kidx]), T32(kb.prim_top[kidx])
                        local = torch.einsum("nkqa,nkab->nkqb", pts[:, None] - o_t[:, :, None], R_t)
                        sd = torch.minimum(
                            _box_sd(local, pc_t[:, :, None, 0], ph_t[:, :, None, 0], pt_t[:, :, None, 0]),
                            _box_sd(local, pc_t[:, :, None, 1], ph_t[:, :, None, 1], pt_t[:, :, None, 1]),
                        ).transpose(1, 2) - pr["rad_t"][None, :, None]
                        pen_all = torch.relu(-sd).masked_fill(~TB(valid)[:, None, :], 0.0)  # (m_c, Np, K)

                        pen_pk = torch.stack([
                            pen_all[:, pm].amax(dim=1) if pm.any() else torch.zeros((m_c, K), device=dev)
                            for pm in pr["part_masks"]
                        ], dim=1)  # (m_c, 6, K)

                        # Mask ONLY allowed pairwise (part, key) entries!
                        allow_mask = np.zeros((m_c, 6, K), dtype=bool)
                        for bi, fi_g in enumerate(sub_idx):
                            rset = rights[s][int(fi_g)]
                            if not rset:
                                continue
                            for pos_k, k_i in enumerate(near[bi]):
                                for part_i in range(6):
                                    if (part_i, int(k_i)) in rset:
                                        allow_mask[bi, part_i, pos_k] = True
                        pen_pk = pen_pk.masked_fill(TB(allow_mask), 0.0)
                        pen_mm_np = (pen_pk * 1000.0).cpu().numpy()
                        per_frame_key_mm[s][a0:b0] = pen_mm_np.reshape(m_c, -1).max(axis=1)
                        hits = np.argwhere(pen_mm_np > threshold_mm)
                        for bi, part_i, pos_k in hits:
                            fi_g = int(sub_idx[bi])
                            k_i = int(kidx[bi, pos_k])
                            events[f"{fi_g}|{s}|f{int(part_i)}|k{k_i}"] = round(float(pen_mm_np[bi, part_i, pos_k]), 4)

                    ff_max = torch.zeros(m_c, dtype=torch.float32, device=dev)
                    for a_i, b_i in pr["ff_pairs"]:
                        d_ff = torch.linalg.norm(sph[:, a_i][:, :, None] - sph[:, b_i][:, None, :], dim=-1)
                        p_ff = torch.relu(pr["sph_r_t"][a_i][None, :, None] + pr["sph_r_t"][b_i][None, None, :] - d_ff)
                        ff_max = torch.maximum(ff_max, p_ff.reshape(m_c, -1).amax(dim=1))
                    per_frame_ff_mm[s][a0:b0] = (ff_max * 1000.0).cpu().numpy()

                if "L" in sph_by_s and "R" in sph_by_s:
                    d_lr = torch.linalg.norm(sph_by_s["L"][:, :, None] - sph_by_s["R"][:, None, :], dim=-1)
                    p_lr = torch.relu(prep["L"]["sph_r_t"][None, :, None] + prep["R"]["sph_r_t"][None, None, :] - d_lr)
                    per_frame_hh_mm[a0:b0] = (p_lr.reshape(m_c, -1).amax(dim=1) * 1000.0).cpu().numpy()
    else:
        for loc_i, fi_g in enumerate(idx):
            t_i = float(times[fi_g])
            for s in sides:
                o = "R" if s == "L" else "L"
                ext_m, ff_m, lr_m, ev_i = pairwise_penetration_frame(
                    poses[s][fi_g], solvers[s], kb, sch, t_i, rights[s][fi_g],
                    pose_other=poses[o][fi_g] if o in poses else None,
                    solver_other=solvers[o] if o in solvers else None,
                    threshold_mm=threshold_mm,
                )
                per_frame_key_mm[s][loc_i] = ext_m * 1000.0
                per_frame_ff_mm[s][loc_i] = ff_m * 1000.0
                if lr_m * 1000.0 > per_frame_hh_mm[loc_i]:
                    per_frame_hh_mm[loc_i] = lr_m * 1000.0
                for (part_i, k_i), d_mm in ev_i.items():
                    events[f"{int(fi_g)}|{s}|f{part_i}|k{k_i}"] = d_mm

    mid_events = {}
    if check_midframes and len(idx) >= 2:
        for fi_g in idx:
            if fi_g + 1 >= n_frames:
                continue
            t_m = 0.5 * (float(times[fi_g]) + float(times[fi_g + 1]))
            for s in sides:
                # Only check midframes near active or risk frames to keep runtime bounded
                allowed_m = rights[s][fi_g] | rights[s][fi_g + 1]
                _, _, _, ev_m = pairwise_penetration_frame(
                    0.5 * (poses[s][fi_g] + poses[s][fi_g + 1]),
                    solvers[s], kb, sch, t_m, allowed_m, threshold_mm=threshold_mm,
                )
                for (part_i, k_i), d_mm in ev_m.items():
                    mid_events[f"{int(fi_g)}.5|{s}|f{part_i}|k{k_i}"] = d_mm

    all_key_mm = np.maximum.reduce([per_frame_key_mm[s] for s in sides])
    all_ff_mm = np.maximum.reduce([per_frame_ff_mm[s] for s in sides])
    all_mm = np.maximum(all_key_mm, np.maximum(all_ff_mm, per_frame_hh_mm))

    def _stats(arr):
        return {
            "maxMm": round(float(arr.max()), 3),
            "p95Mm": round(float(np.percentile(arr, 95)), 3),
            "p99Mm": round(float(np.percentile(arr, 99)), 3),
            "framesOver1Mm": int((arr > 1.0).sum()),
            "framesOver2Mm": int((arr > 2.0).sum()),
            "framesOver3Mm": int((arr > 3.0).sum()),
        }

    return {
        "events": events,
        "midEvents": mid_events,
        "summary": {
            "frames": int(len(idx)),
            "thresholdMm": float(threshold_mm),
            "eventCount": len(events),
            "midEventCount": len(mid_events),
            "all": _stats(all_mm),
            "key": _stats(all_key_mm),
            "handHand": _stats(per_frame_hh_mm),
            "fingerFinger": _stats(all_ff_mm),
            "bySide": {s: _stats(per_frame_key_mm[s]) for s in sides},
        },
    }


def diff_penetration_events(before_scan: dict, after_scan: dict, *, delta_tol_mm: float = 0.05) -> dict:
    """Compare two pairwise_penetration_events outputs by exact (frame, side, finger, key)."""
    be = before_scan.get("events", {})
    ae = after_scan.get("events", {})
    b_keys, a_keys = set(be), set(ae)
    born = sorted(a_keys - b_keys)
    resolved = sorted(b_keys - a_keys)
    persisted = sorted(a_keys & b_keys)
    worsened = [k for k in persisted if ae[k] > be[k] + delta_tol_mm]
    improved = [k for k in persisted if ae[k] < be[k] - delta_tol_mm]

    def _top(keys, src, limit=15):
        return [{"key": k, "depthMm": src[k]} for k in sorted(keys, key=lambda x: -src[x])[:limit]]

    return {
        "beforeEventCount": len(be),
        "afterEventCount": len(ae),
        "bornCount": len(born),
        "resolvedCount": len(resolved),
        "persistedCount": len(persisted),
        "worsenedCount": len(worsened),
        "improvedCount": len(improved),
        "netEventDelta": len(ae) - len(be),
        "beforeFramesOver2Mm": before_scan["summary"]["all"]["framesOver2Mm"],
        "afterFramesOver2Mm": after_scan["summary"]["all"]["framesOver2Mm"],
        "topBorn": _top(born, ae),
        "topResolved": _top(resolved, be),
        "topWorsened": [
            {"key": k, "beforeMm": be[k], "afterMm": ae[k], "deltaMm": round(ae[k] - be[k], 4)}
            for k in sorted(worsened, key=lambda x: -(ae[x] - be[x]))[:15]
        ],
    }


def compute_motion_diagnostics(motion: dict) -> dict:
    """Comprehensive motion diagnostics split by hand (L/R), hold length, whip/jerk/MCP/crossing."""
    meta = motion["metadata"]
    dt = float(motion["step"])
    t0 = float(motion["t0"])
    nf = int(motion["frameCount"])
    names = meta["dofNames"]
    ix, iy, iz = names.index("wrist_x"), names.index("wrist_y"), names.index("wrist_z")
    abd_cols = [names.index(f"f{f}_abd") for f in range(2, 6)]
    mcp_cols = [names.index(f"f{f}_j0") for f in range(2, 6)]
    times = t0 + dt * np.arange(nf, dtype=float)
    pitch_by_id = {n["id"]: int(n["pitch"]) for n in motion.get("notes", ())}

    out = {
        "engine": meta.get("handEngine"),
        "rig": meta.get("rigRevision"),
        "t0": t0,
        "step": dt,
        "frames": nf,
        "notes": len(motion.get("notes", ())),
        "contacts": len(motion.get("contacts", ())),
        "stagePenetrationOver2Mm": {
            k: v["all"]["framesOver2Mm"]
            for k, v in meta.get("stagePenetration", {}).items()
            if isinstance(v, dict) and "all" in v
        },
        "hands": {},
        "rightHandA5Gs5": [],
    }

    for side in ("L", "R"):
        dofs = np.asarray(motion["hands"][side]["dofs"], dtype=float)
        w = dofs[:, [ix, iy, iz]]  # m
        v = np.diff(w, axis=0) / dt  # m/s
        a = np.diff(v, axis=0) / dt  # m/s^2
        j = np.diff(a, axis=0) / dt  # m/s^3
        v_mag = np.linalg.norm(v, axis=1)
        a_mag = np.linalg.norm(a, axis=1)
        j_mag = np.linalg.norm(j, axis=1)

        # Wrist whiplash events: contiguous runs where |a| > 8.0 m/s^2 (or sign-reversal burst)
        whip_mask = a_mag > 8.0
        whip_events = int(np.sum(whip_mask[1:] & ~whip_mask[:-1]) + (1 if len(whip_mask) and whip_mask[0] else 0))

        # Finger abduction rate (deg/s -> per-frame equiv at 60 Hz: 180 deg/s = 3.0 deg/fr)
        abd_deg = np.rad2deg(dofs[:, abd_cols])
        abd_rate_dps = np.abs(np.diff(abd_deg, axis=0)) / dt
        abd_whip_mask = np.any(abd_rate_dps > 180.0, axis=1)
        abd_whip_events = int(np.sum(abd_whip_mask[1:] & ~abd_whip_mask[:-1]) + (1 if len(abd_whip_mask) and abd_whip_mask[0] else 0))

        # Extreme MCP > 45 deg frames
        mcp_deg = np.rad2deg(dofs[:, mcp_cols])
        extreme_mcp_frames = int(np.any(mcp_deg > 45.0, axis=1).sum())

        # Audit onset groups & hold drift (matching audit_v6_plan.py exactly)
        events = sorted(
            (c for c in motion.get("contacts", ()) if c["hand"] == side),
            key=lambda c: (c["phases"]["hold"][0], c["keyId"], c["finger"]),
        )
        groups = []
        for c in events:
            on, off = c["phases"]["hold"]
            if not groups or on - groups[-1][0][0] > 0.032:
                groups.append([])
            groups[-1].append((on, off, c["phases"]["press"][0]))
        group_times = [(sum(r[0] for r in g) / len(g), max(r[1] for r in g), min(r[2] for r in g)) for g in groups]

        short_drifts, long_drifts = [], []
        over10 = 0
        for (on, off, _), (next_on, _, next_touch) in zip(group_times, group_times[1:]):
            a_i = bisect.bisect_left(times, on)
            b_i = bisect.bisect_left(times, off)
            if a_i >= b_i:
                continue
            peak_mm = float(np.max(np.hypot(dofs[a_i:b_i, ix] - dofs[a_i, ix], dofs[a_i:b_i, iz] - dofs[a_i, iz]))) * 1000.0
            if peak_mm > 10.0:
                over10 += 1
            if off - on < 0.25:
                short_drifts.append(peak_mm)
            else:
                long_drifts.append(peak_mm)

        # Worst wrist accel spots (top 5)
        top_acc_idx = np.argsort(-a_mag)[:5] if len(a_mag) else []
        worst_acc = [
            {
                "frame": int(i + 1),
                "motionT": round(float(times[i + 1]), 4),
                "studioT": round(float(times[i + 1] - t0), 4),
                "accMs2": round(float(a_mag[i]), 2),
                "velMmS": round(float(v_mag[min(i, len(v_mag) - 1)] * 1000.0), 1),
            }
            for i in top_acc_idx
        ]

        out["hands"][side] = {
            "groups": len(groups),
            "wristTravelM": round(float(np.linalg.norm(np.diff(w, axis=0), axis=1).sum()), 3),
            "wristYRangeMm": round(float((w[:, 1].max() - w[:, 1].min()) * 1000.0), 2),
            "wristVelP95MmS": round(float(np.percentile(v_mag, 95) * 1000.0), 1) if len(v_mag) else 0.0,
            "wristVelMaxMmS": round(float(v_mag.max() * 1000.0), 1) if len(v_mag) else 0.0,
            "wristAccP95Ms2": round(float(np.percentile(a_mag, 95)), 2) if len(a_mag) else 0.0,
            "wristAccMaxMs2": round(float(a_mag.max()), 2) if len(a_mag) else 0.0,
            "wristJerkP95Ms3": round(float(np.percentile(j_mag, 95)), 1) if len(j_mag) else 0.0,
            "wristWhiplashEvents": whip_events,
            "fingerAbdWhipEvents": abd_whip_events,
            "fingerAbdRateMaxDegS": round(float(abd_rate_dps.max()), 1) if len(abd_rate_dps) else 0.0,
            "extremeMcpOver45Frames": extreme_mcp_frames,
            "wristXZOver10mmGroups": over10,
            "shortHoldDriftP95Mm": round(float(np.percentile(short_drifts, 95)), 2) if short_drifts else 0.0,
            "longHoldDriftP95Mm": round(float(np.percentile(long_drifts, 95)), 2) if long_drifts else 0.0,
            "worstAccelSpots": worst_acc,
        }

        if side == "R":
            for c1, c2 in zip(events, events[1:]):
                if [pitch_by_id.get(c1["noteId"]), pitch_by_id.get(c2["noteId"])] != [81, 80]:
                    continue
                t_c = c2["phases"]["press"][0]
                a_i = bisect.bisect_left(times, t_c - 0.15)
                b_i = bisect.bisect_right(times, t_c + 0.15)
                vx = max((abs(dofs[i + 1, ix] - dofs[i, ix]) * 1000.0 / dt for i in range(a_i, max(a_i, b_i - 1))), default=0.0)
                out["rightHandA5Gs5"].append({
                    "ids": [c1["noteId"], c2["noteId"]],
                    "fingers": [c1["finger"], c2["finger"]],
                    "motionTouch": round(float(t_c), 6),
                    "studioTouch": round(float(t_c - t0), 6),
                    "peakAbsVxMmS": round(float(vx), 1),
                })

    return out


def check_risk_windows_mesh(motion: dict, poses: dict, hs: dict, sch, kb, windows: list[tuple[str, float, float]]) -> dict:
    """Run real Natural 7 skinned-mesh penetration audit (with 14 correctives, 120 Hz) on named risk windows.

    windows: list of (label, motion_t_start, motion_t_end).
    """
    import metrics

    asset = HERE.parent / "hand-workshop" / "blender-v8" / "hands-natural7.glb"
    hands_h = {s: hs[s].h for s in hs}
    for s in hands_h:
        hands_h[s].manifest = json.loads(asset.with_suffix(".rig.json").read_bytes())

    dt = float(motion["step"])
    times = sch.times
    results = {}
    with patch.object(metrics, "rig_paths", lambda v: (asset, None)):
        skins = {s: metrics.Skin(hands_h[s]) for s in hands_h}
        for label, t_lo, t_hi in windows:
            i0 = max(0, int(np.searchsorted(times, t_lo, side="left")))
            i1 = min(len(times), int(np.searchsorted(times, t_hi, side="right")))
            if i1 - i0 < 2:
                results[label] = {"frames": 0, "skipped": True}
                continue
            crop = {s: poses[s][i0:i1] for s in poses}
            depth = {}
            rep = metrics.mesh_check(
                dict(t0=float(times[i0]), step=dt, frameCount=i1 - i0, _dofs=crop),
                dict(schedule=sch, kb=kb, hands=hands_h),
                skins,
                1.0 / 120.0,
                depth,
            )
            results[label] = {
                "motionWindow": [round(float(times[i0]), 3), round(float(times[i1 - 1]), 3)],
                "frames": int(i1 - i0),
                "meshSummary": rep,
                "maxBySideMm": {
                    s: {
                        "ownKey": round(float(max((d[0] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
                        "extKey": round(float(max((d[1] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
                        "handHand": round(float(max((d[2] for (sd, _), d in depth.items() if sd == s), default=0.0)), 3),
                    }
                    for s in ("L", "R")
                },
            }
    return results
