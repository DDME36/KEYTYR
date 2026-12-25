"""Read-only Stage-by-Stage Slot Motion Diagnostic for KEYTYR.

Measures white-key slot presses (especially D/G/A flanked on both sides by black keys, plus C/E/F/B
half-slots) across all 5 pipeline stages:
  1. planner      (own_gen.plan_wrist + choreograph target wrist XYZ & tip targets)
  2. fit          (own_gen.fit Stage 1 DOFs)
  3. gpu_refine   (own_gen.generate output DOFs)
  4. travel_shape (shape_travel + guard_collisions output DOFs)
  5. press_depth  (after repair_large + press_depth; plus 'final' after damp/rest/forearm/expr)

Strictly read-only; zero edits to solver files; never touches external/corpus/heldout/ or style_targets.json.
"""
from __future__ import annotations

import json
import os
import runpy
import sys
import time
from pathlib import Path

import numpy as np
import torch

os.environ["KEYTYR_HAND_ENGINE"] = "v2"
os.environ.setdefault("KEYTYR_CALM_FREE_SAFE", "0")
os.environ.setdefault("KEYTYR_WRIST_FEAS", "0")
os.environ.setdefault("KEYTYR_FOREARM_BISECT", "0")
os.environ.setdefault("KEYTYR_WRIST_SOFT_LIMIT", "0")
os.environ.pop("KEYTYR_EXP", None)
os.environ["OWN_EVAL"] = "0"

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
sys.path.insert(0, str(SOLVER_DIR))

import forearm_pass  # noqa: E402
import gpu_refine as g  # noqa: E402
import hand_expression  # noqa: E402
import motion_profile  # noqa: E402
import own_gen  # noqa: E402
import rest_pose  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from rig import DOF_NAMES, load_hands  # noqa: E402
from travel_shape import guard_collisions, shape_travel  # noqa: E402

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
STRICT_SLOTS = {2, 7, 9}  # D, G, A (black key on both sides)
MANIFEST = ROOT / "tasks" / "scoreboard_clips.json"
OUT_JSON = ROOT / "external" / "runs" / "slot-diag" / "slot_diag_baseline.json"
BLACK_TOP_Y = 0.0125
BLACK_FRONT_Z = -0.058


def pitch_name(pitch: int) -> str:
    return f"{NOTE_NAMES[int(pitch) % 12]}{int(pitch) // 12 - 1}"


def is_black_pitch(pitch: int) -> bool:
    return (int(pitch) % 12) in (1, 3, 6, 8, 10)


def slot_kind(pitch: int) -> str:
    pc = int(pitch) % 12
    if pc in (1, 3, 6, 8, 10):
        return "black"
    return "DGA" if pc in STRICT_SLOTS else "CEFB"


def _adj_black_keys(kb: Keyboard, k: int) -> np.ndarray:
    out = []
    if k - 1 >= 0 and not kb.white[k - 1]:
        out.append(k - 1)
    if k + 1 < 88 and not kb.white[k + 1]:
        out.append(k + 1)
    return np.asarray(out, dtype=int)


def _finger_pts_and_radii(hs, x: np.ndarray, f_idx: int):
    """Return all collision points + radii for finger f_idx (0..4): tip cloud + distal/middle spheres."""
    fk = hs.h.fk(x)
    # Use distal tip cloud (radii=0) + middle/distal phalanx spheres from HandSolver
    p_dist, r_dist = fk["p"][f_idx, 2], fk["R"][f_idx, 2]
    tip_pts = p_dist + hs.tips[f_idx] @ r_dist.T
    tip_r = np.zeros(len(tip_pts), dtype=float)
    # Capsule endpoints along proximal/middle/distal phalanges (sample 3 points per distal & middle seg)
    seg_pts = []
    seg_r = []
    for seg_j in (1, 2):  # middle (1) and distal (2)
        p0 = fk["p"][f_idx, seg_j]
        p1 = fk["p"][f_idx, seg_j + 1] if seg_j < 2 else (p_dist + r_dist @ np.array([0.0, 0.018, 0.0]))
        rad = float(hs.seg_r[f_idx, seg_j]) if hasattr(hs, "seg_r") else 0.006
        for alpha in (0.0, 0.5, 1.0):
            seg_pts.append((1.0 - alpha) * p0 + alpha * p1)
            seg_r.append(rad)
    # Actually use hs.geometry(x) which matches gpu_refine & travel_shape proxies directly!
    _, _, _, sph = hs.geometry(x)
    # Map finger spheres by matching proximity to finger bone frames (fallback: use tip_pts + distal/middle sampled)
    pts = np.vstack([tip_pts, np.asarray(seg_pts, dtype=float)])
    rads = np.concatenate([tip_r, np.asarray(seg_r, dtype=float)])
    return pts, rads, tip_pts, fk


def _measure_press_on_pose(
    poses_s: np.ndarray,
    hs,
    sch,
    kb: Keyboard,
    e: dict,
    f: int,
    t0_motion: float,
    dt: float,
    adj_blk: np.ndarray,
    *,
    is_planner: bool = False,
    plan_tip_s: np.ndarray | None = None,
    plan_w_s: np.ndarray | None = None,
):
    """Measure wrist X/Z speed, yaw, finger abd/flex change, and black-key clearance while finger is in slot below black-key top."""
    nf = poses_s.shape[0] if not is_planner else plan_w_s.shape[0]
    times = t0_motion + np.arange(nf) * dt
    k = int(e["key"])
    f_idx = f - 1
    # Window covers approach -> release tail so we catch entry & exit below black-key top too
    t_lo = max(float(times[0]), float(e["touch"]) - 0.14)
    t_hi = min(float(times[-1]), float(e["end"]) + 0.14)
    i0 = max(0, int(np.searchsorted(times, t_lo, side="left")))
    i1 = min(nf - 1, int(np.searchsorted(times, t_hi, side="right")))
    if i1 - i0 < 2:
        return None

    # Compute per-frame slot occupancy: below black-key top (pad/tip lowest Y < 12.5mm) AND deep enough (back edge Z < -58mm)
    # Use a slightly generous entry Z (-55mm on pad center ≈ -63mm dorsal edge) for detection, and report exact tip min Z + clearance.
    in_slot = []
    clear_mm = []
    min_z_mm = []
    pad_y_mm = []
    w_xyz = plan_w_s if is_planner else poses_s[:, :3]
    for i in range(i0, i1 + 1):
        t = float(times[i])
        if is_planner:
            tp = plan_tip_s[i, f_idx]
            # Planner tip is pad center; approximate back edge at -8mm in Z and bottom at -5mm in Y
            min_y = float(tp[1] - 0.005)
            back_z = float(tp[2] - 0.008)
            in_s = (min_y < BLACK_TOP_Y) and (back_z < BLACK_FRONT_Z + 0.002)
            in_slot.append(in_s)
            min_z_mm.append(back_z * 1000.0)
            pad_y_mm.append(min_y * 1000.0)
            if len(adj_blk):
                angs = sch.angles(adj_blk, t)
                sd = kb.signed_distance(np.array([tp]), np.array([0.006]), adj_blk, angs)
                clear_mm.append(float(sd.min() * 1000.0))
            else:
                clear_mm.append(99.0)
        else:
            x = poses_s[i]
            fk = hs.h.fk(x)
            p_dist, r_dist = fk["p"][f_idx, 2], fk["R"][f_idx, 2]
            tip_pts = p_dist + hs.tips[f_idx] @ r_dist.T
            # Sample distal + middle phalanx centerline for accurate slot/wall checks
            p_mid = fk["p"][f_idx, 1]
            mid_pts = np.array([
                p_mid,
                0.5 * (p_mid + p_dist),
                p_dist,
                p_dist + r_dist @ np.array([0.0, 0.015, 0.0]),
            ])
            # Pad lowest Y and deepest Z (dorsal/rear edge approximated with 6mm radius on distal/mid)
            min_y = float(tip_pts[:, 1].min())
            back_z = float(min(tip_pts[:, 2].min(), mid_pts[:, 2].min() - 0.006))
            in_s = (min_y < BLACK_TOP_Y) and (back_z < BLACK_FRONT_Z)
            in_slot.append(in_s)
            min_z_mm.append(back_z * 1000.0)
            pad_y_mm.append(min_y * 1000.0)
            if len(adj_blk):
                angs = sch.angles(adj_blk, t)
                pts = np.vstack([tip_pts, mid_pts])
                rads = np.concatenate([np.zeros(len(tip_pts)), np.full(len(mid_pts), 0.0055)])
                sd = kb.signed_distance(pts, rads, adj_blk, angs)
                clear_mm.append(float(sd.min() * 1000.0))
            else:
                clear_mm.append(99.0)

    in_slot_arr = np.asarray(in_slot, dtype=bool)
    # Also check frames strictly during hold [on, off]
    idx_arr = np.arange(i0, i1 + 1)
    t_arr = times[idx_arr]
    hold_m = (t_arr >= float(e["on"]) - 1e-4) & (t_arr <= float(e["off"]) + 1e-4)
    in_slot_frames = idx_arr[in_slot_arr]
    hold_slot_frames = idx_arr[in_slot_arr & hold_m]
    if len(in_slot_frames) < 2:
        # Still return summary showing not in slot (clearance/depth only)
        return {
            "inSlotFrames": int(len(in_slot_frames)),
            "inSlotHoldFrames": int(len(hold_slot_frames)),
            "minBackZMm": round(float(min(min_z_mm)), 2),
            "minPadYMm": round(float(min(pad_y_mm)), 2),
            "minClearMm": round(float(min(clear_mm)), 2),
            "wXSpeedMaxMmS": 0.0,
            "wZSpeedMaxMmS": 0.0,
            "wXSpeedRmsMmS": 0.0,
            "wZSpeedRmsMmS": 0.0,
            "wXSpanMm": 0.0,
            "wZSpanMm": 0.0,
            "yawDeltaDeg": 0.0,
            "yawRateMaxDegS": 0.0,
            "wristDevDeltaDeg": 0.0,
            "abdDeltaDeg": 0.0,
            "flexDeltaDeg": [0.0, 0.0, 0.0],
            "enterSpeedXMmS": 0.0,
            "exitSpeedXMmS": 0.0,
            "badness": 0.0,
        }

    # Contiguous slice covering slot dwell (from first to last in-slot frame within press)
    a_s, b_s = int(in_slot_frames[0]), int(in_slot_frames[-1])
    sl_w = w_xyz[a_s:b_s + 1]
    vw = np.diff(sl_w, axis=0) / dt * 1000.0  # mm/s
    # Mask to transitions where at least one endpoint is in_slot
    ep_in = in_slot_arr[(a_s - i0):(b_s - i0 + 1)]
    vw_m = ep_in[:-1] & ep_in[1:]
    if not vw_m.any():
        vw_m[:] = True
    vx_abs = np.abs(vw[vw_m, 0])
    vz_abs = np.abs(vw[vw_m, 2])
    wx_span = float((sl_w[ep_in, 0].max() - sl_w[ep_in, 0].min()) * 1000.0)
    wz_span = float((sl_w[ep_in, 2].max() - sl_w[ep_in, 2].min()) * 1000.0)

    # Entry & exit lateral speed right across the black-key top boundary (3 frames around boundary)
    ent_vx = 0.0
    if a_s > 0:
        lo_e = max(0, a_s - 2)
        hi_e = min(nf - 1, a_s + 2)
        if hi_e > lo_e:
            ent_vx = float(np.abs(np.diff(w_xyz[lo_e:hi_e + 1, 0]) / dt * 1000.0).max())
    ext_vx = 0.0
    if b_s < nf - 1:
        lo_x = max(0, b_s - 2)
        hi_x = min(nf - 1, b_s + 2)
        if hi_x > lo_x:
            ext_vx = float(np.abs(np.diff(w_xyz[lo_x:hi_x + 1, 0]) / dt * 1000.0).max())

    if is_planner:
        yaw_d = yaw_r = dev_d = abd_d = 0.0
        flex_d = [0.0, 0.0, 0.0]
    else:
        sl_x = poses_s[a_s:b_s + 1][ep_in]
        yaw = np.rad2deg(poses_s[a_s:b_s + 1, 3])
        yaw_d = float(yaw[ep_in].max() - yaw[ep_in].min())
        dyaw = np.abs(np.diff(yaw) / dt)
        yaw_r = float(dyaw[vw_m].max()) if vw_m.any() else 0.0
        dev = np.rad2deg(sl_x[:, 7])
        dev_d = float(dev.max() - dev.min())
        abd = np.rad2deg(sl_x[:, 8 + f_idx])
        abd_d = float(abd.max() - abd.min())
        flex_d = [
            round(float(np.rad2deg(sl_x[:, 13 + 3 * f_idx + j]).max() - np.rad2deg(sl_x[:, 13 + 3 * f_idx + j]).min()), 2)
            for j in range(3)
        ]

    clear_in = np.asarray(clear_mm)[in_slot_arr]
    min_cl = float(clear_in.min())
    vx_max = float(vx_abs.max())
    vz_max = float(vz_abs.max())
    vx_rms = float(np.sqrt(np.mean(vx_abs ** 2)))
    vz_rms = float(np.sqrt(np.mean(vz_abs ** 2)))
    # Composite badness: rewards highlighting lateral motion in slot + finger compensation + negative clearance
    pen_term = max(0.0, -min_cl) * 2.5
    bad = (vx_max / 80.0) + (vz_max / 100.0) + (abd_d / 6.0) + (max(flex_d) / 10.0) + (yaw_d / 6.0) + pen_term

    return {
        "inSlotFrames": int(len(in_slot_frames)),
        "inSlotHoldFrames": int(len(hold_slot_frames)),
        "tEnter": round(float(times[a_s]), 3),
        "tExit": round(float(times[b_s]), 3),
        "minBackZMm": round(float(min(min_z_mm)), 2),
        "minPadYMm": round(float(min(pad_y_mm)), 2),
        "minClearMm": round(min_cl, 2),
        "wXSpeedMaxMmS": round(vx_max, 1),
        "wZSpeedMaxMmS": round(vz_max, 1),
        "wXSpeedRmsMmS": round(vx_rms, 1),
        "wZSpeedRmsMmS": round(vz_rms, 1),
        "wXSpanMm": round(wx_span, 2),
        "wZSpanMm": round(wz_span, 2),
        "yawDeltaDeg": round(yaw_d, 2),
        "yawRateMaxDegS": round(yaw_r, 1),
        "wristDevDeltaDeg": round(dev_d, 2),
        "abdDeltaDeg": round(abd_d, 2),
        "flexDeltaDeg": flex_d,
        "enterSpeedXMmS": round(ent_vx, 1),
        "exitSpeedXMmS": round(ext_vx, 1),
        "badness": round(float(bad), 2),
    }


def _attribute_cause(st: dict) -> str:
    """Name the stage that caused or most amplified the slot motion problem."""
    p = st.get("planner")
    f = st.get("fit")
    gr = st.get("gpu_refine")
    ts = st.get("travel_shape")
    pd = st.get("press_depth")
    if not (p and f and gr and ts and pd):
        return "unknown"
    # If planner itself already moves wrist X fast (> 50 mm/s) or skips vertical exit/entry (>60 mm/s) or enters deeply
    scores = {}
    if p["inSlotFrames"] >= 2 and p["wXSpeedMaxMmS"] >= 0.65 * max(pd["wXSpeedMaxMmS"], 1.0) and p["wXSpeedMaxMmS"] >= 60.0:
        scores["planner"] = p["wXSpeedMaxMmS"] / 40.0 + (p["enterSpeedXMmS"] + p["exitSpeedXMmS"]) / 160.0
    # Marginal jumps across stages on badness (lateral speed + compensation + penetration)
    for name, prev, cur in [
        ("fit", p, f),
        ("gpu_refine", f, gr),
        ("travel_shape", gr, ts),
        ("press_depth", ts, pd),
    ]:
        dvx = max(0.0, cur["wXSpeedMaxMmS"] - prev["wXSpeedMaxMmS"])
        dpen = max(0.0, -cur["minClearMm"] - max(0.0, -prev["minClearMm"]))
        dabd = max(0.0, cur["abdDeltaDeg"] - prev["abdDeltaDeg"])
        dflex = max(0.0, max(cur["flexDeltaDeg"]) - max(prev["flexDeltaDeg"]))
        dyaw = max(0.0, cur["yawDeltaDeg"] - prev["yawDeltaDeg"])
        jmp = dvx / 50.0 + dpen * 1.5 + dabd / 4.0 + dflex / 8.0 + dyaw / 5.0
        if name == "fit":
            # planner lacks DOF-level abd/flex/yaw, so discount pure 0->base jump slightly
            jmp = dvx / 40.0 + max(0.0, -cur["minClearMm"]) * 1.2 + max(0.0, cur["abdDeltaDeg"] - 4.0) / 4.0 + max(0.0, cur["yawDeltaDeg"] - 4.0) / 5.0
        scores[name] = jmp
    if not scores:
        return "planner"
    best = max(scores.items(), key=lambda kv: kv[1])
    return best[0] if best[1] > 0.25 else "planner"


def analyze_clip_stages(cid: str, clip_path: str, T, RNC, kb, hands, overlay, start: float = 0.0, end: float | None = None):
    t_wall = time.perf_counter()
    captured = {"plan_w": {}, "plan_tip": {}, "plan_sp": {}, "fit": {}, "gpu_refine": {}}

    orig_sep = own_gen.separate
    orig_choreo = own_gen.choreograph
    orig_fit = own_gen.fit

    def wrap_sep(wL, wR, extL, extR):
        WL, WR, push = orig_sep(wL, wR, extL, extR)
        captured["plan_w"]["L"] = WL.copy()
        captured["plan_w"]["R"] = WR.copy()
        return WL, WR, push

    def wrap_choreo(sch, kb_, side, off, pad_c, times, wrist, rest_y, wrist_y, SP, vel, v5_plan=None):
        tips, weight, worst = orig_choreo(sch, kb_, side, off, pad_c, times, wrist, rest_y, wrist_y, SP, vel, v5_plan=v5_plan)
        captured["plan_tip"][side] = tips.copy()
        captured["plan_sp"][side] = {k: v.copy() for k, v in SP.items()}
        return tips, weight, worst

    def wrap_fit(th, hs_, wrist, tips, weight, dev, **kw):
        res = orig_fit(th, hs_, wrist, tips, weight, dev, **kw)
        captured["fit"][hs_.side] = (res[0] if isinstance(res, tuple) else res).copy()
        return res

    own_gen.separate = wrap_sep
    own_gen.choreograph = wrap_choreo
    own_gen.fit = wrap_fit
    try:
        m, _, _ = own_gen.generate(
            clip_path, f"_slotdiag_{cid}", start=start, end=end,
            anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
            rig="v8", articulate=True, write_output=False,
        )
    finally:
        own_gen.separate = orig_sep
        own_gen.choreograph = orig_choreo
        own_gen.fit = orig_fit

    sch = T["BakedSchedule"](m)
    hs = {s: T["HandSolver"](h, kb, sch, overlay) for s, h in hands.items()}
    poses_gr = {s: np.asarray(h["dofs"], dtype=float).copy() for s, h in m["hands"].items()}
    before = {s: p.copy() for s, p in poses_gr.items()}

    # Stage 4: travel_shape + guard_collisions
    poses_ts = {s: p.copy() for s, p in poses_gr.items()}
    shape_travel(m, poses_ts, hs, sch, kb, schedule=None)
    sch = hs["L"].s
    guard_collisions(m, before, poses_ts, hs, sch, kb)

    # Stage 5: repair_large + press_depth
    TW = runpy.run_path(str(ROOT / "tasks" / "travel-weight.py"))
    baseline = TW["_light_audit"](m, poses_ts, hs, sch, kb)
    poses_pd = {s: p.copy() for s, p in poses_ts.items()}
    RNC["repair_large"](m, poses_pd, hs, sch, kb, baseline)
    RNC["press_depth"](m, poses_pd, hs, sch, kb)

    # Final (damp + rest_pose + forearm_pass + expression)
    poses_fin = {s: p.copy() for s, p in poses_pd.items()}
    RNC["damp_held_sway"](m, poses_fin, hs, sch, kb)
    if rest_pose.RESTPOSE:
        rest_pose.apply_rest_pose(m, poses_fin, hs)
    if forearm_pass.ARMANGLE:
        forearm_pass.apply_forearm(m, poses_fin, hs)
    hand_expression.apply_expression(m, poses_fin, hs, sch, kb, None)

    t0 = float(m["t0"])
    dt = float(m["step"])
    stages_poses = {
        "fit": captured["fit"],
        "gpu_refine": poses_gr,
        "travel_shape": poses_ts,
        "press_depth": poses_pd,
        "final": poses_fin,
    }

    # Enumerate every white-key press (f >= 1) and test if it enters a slot on any stage or spot Z < -45mm
    all_notes = []
    for s in ("L", "R"):
        all_evs = [o for evs in sch.finger[s].values() for o in evs]
        for f in range(1, 6):
            for e in sch.finger[s][f]:
                k = int(e["key"])
                if not kb.white[k]:
                    continue
                sp = captured["plan_sp"].get(s, {}).get(e["id"])
                sp_z_mm = round(float(sp[2] * 1000.0), 2) if sp is not None else 0.0
                adj_blk = _adj_black_keys(kb, k)
                # Is a black key genuinely active in the same hand near this press? (±0.25 s)
                blk_needed = any(
                    is_black_pitch(o["key"] + 21) and o["on"] <= e["off"] + 0.20 and o["off"] >= e["on"] - 0.20
                    for o in all_evs
                )
                # Check slot entry at 'final' or 'planner'
                mp = _measure_press_on_pose(
                    poses_fin[s], hs[s], sch, kb, e, f, t0, dt, adj_blk,
                    is_planner=True, plan_tip_s=captured["plan_tip"][s], plan_w_s=captured["plan_w"][s],
                )
                mf = _measure_press_on_pose(poses_fin[s], hs[s], sch, kb, e, f, t0, dt, adj_blk)
                if mf is None or (mf["inSlotFrames"] < 2 and (mp is None or mp["inSlotFrames"] < 2) and sp_z_mm > -44.0):
                    continue
                st = {"planner": mp}
                for st_name, pd_dict in stages_poses.items():
                    st[st_name] = _measure_press_on_pose(pd_dict[s], hs[s], sch, kb, e, f, t0, dt, adj_blk)
                # Only count presses that actually go below black-key top inside the slot in at least one stage
                if max((v["inSlotFrames"] for v in st.values() if v), default=0) < 2:
                    continue
                cause = _attribute_cause(st)
                all_notes.append({
                    "clipId": cid,
                    "noteId": e["id"],
                    "hand": s,
                    "finger": f,
                    "pitch": k + 21,
                    "noteName": pitch_name(k + 21),
                    "slotKind": slot_kind(k + 21),
                    "blackKeyNearby": bool(blk_needed),
                    "plannedSpotZMm": sp_z_mm,
                    "on": round(float(e["on"]), 3),
                    "off": round(float(e["off"]), 3),
                    "badnessFinal": st["final"]["badness"] if st["final"] else 0.0,
                    "causeStage": cause,
                    "stages": st,
                })

    # Rank worst 5 (include all slot presses, report DGA count separately too)
    all_notes.sort(key=lambda r: (r["slotKind"] == "DGA", r["badnessFinal"]), reverse=False)
    worst5 = sorted(all_notes, key=lambda r: r["badnessFinal"], reverse=True)[:5]
    worst5_dga = sorted([r for r in all_notes if r["slotKind"] == "DGA"], key=lambda r: r["badnessFinal"], reverse=True)[:5]
    wall = round(time.perf_counter() - t_wall, 1)
    dga_all = [r for r in all_notes if r["slotKind"] == "DGA"]
    dga_unneeded = sum(1 for r in dga_all if not r["blackKeyNearby"])
    print(f"  [{cid:22s}] slotPresses={len(all_notes):3d} (DGA={len(dga_all):2d}, noBlkNear={dga_unneeded:2d}) wall={wall:.1f}s")
    for r in worst5[:3]:
        sf = r["stages"]["final"]
        print(f"     {r['noteName']:3s}({r['slotKind']:4s}) {r['hand']}{r['finger']} t={r['on']:.2f}..{r['off']:.2f} spotZ={r['plannedSpotZMm']:.1f} blkNear={int(r['blackKeyNearby'])} | vx={sf['wXSpeedMaxMmS']:5.0f} vz={sf['wZSpeedMaxMmS']:5.0f} yaw={sf['yawDeltaDeg']:4.1f}° dev={sf['wristDevDeltaDeg']:4.1f}° abd={sf['abdDeltaDeg']:4.1f}° flx={sf['flexDeltaDeg']} clr={sf['minClearMm']:+5.2f}mm bad={sf['badness']:4.1f} cause={r['causeStage']}")
    return {
        "clipId": cid,
        "t0": t0,
        "step": dt,
        "frames": int(m["frameCount"]),
        "totalSlotPresses": len(all_notes),
        "dgaSlotPresses": len(dga_all),
        "dgaWithoutNearbyBlackKey": dga_unneeded,
        "worst5All": worst5,
        "worst5DGA": worst5_dga,
        "allPresses": all_notes,
        "causeCounts": {
            st_n: sum(1 for r in all_notes if r["causeStage"] == st_n)
            for st_n in ("planner", "fit", "gpu_refine", "travel_shape", "press_depth")
        },
        "dgaPenFrames": sum(1 for r in dga_all if r["stages"]["final"]["minClearMm"] < 0.0),
        "allPenPresses": sum(1 for r in all_notes if r["stages"]["final"]["minClearMm"] < 0.0),
    }


def analyze_baked_song(name: str, motion_path: Path, T, kb, hands, overlay):
    """Analyze an already-baked .motion.json (final stage only) for user-viewed songs like ที่เดิม."""
    m = json.loads(motion_path.read_text(encoding="utf-8"))
    sch = T["BakedSchedule"](m)
    hs = {s: T["HandSolver"](h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h["dofs"], dtype=float) for s, h in m["hands"].items()}
    t0 = float(m["t0"])
    dt = float(m["step"])
    rows = []
    for s in ("L", "R"):
        all_evs = [o for evs in sch.finger[s].values() for o in evs]
        for f in range(1, 6):
            for e in sch.finger[s][f]:
                k = int(e["key"])
                if not kb.white[k]:
                    continue
                adj_blk = _adj_black_keys(kb, k)
                blk_needed = any(
                    is_black_pitch(o["key"] + 21) and o["on"] <= e["off"] + 0.20 and o["off"] >= e["on"] - 0.20
                    for o in all_evs
                )
                mf = _measure_press_on_pose(poses[s], hs[s], sch, kb, e, f, t0, dt, adj_blk)
                if not mf or mf["inSlotFrames"] < 2:
                    continue
                rows.append({
                    "clipId": name,
                    "noteId": e["id"],
                    "hand": s,
                    "finger": f,
                    "pitch": k + 21,
                    "noteName": pitch_name(k + 21),
                    "slotKind": slot_kind(k + 21),
                    "blackKeyNearby": bool(blk_needed),
                    "on": round(float(e["on"]), 3),
                    "off": round(float(e["off"]), 3),
                    "badnessFinal": mf["badness"],
                    "final": mf,
                })
    rows.sort(key=lambda r: r["badnessFinal"], reverse=True)
    dga = [r for r in rows if r["slotKind"] == "DGA"]
    print(f"  [{name}] slotPresses={len(rows)} (DGA={len(dga)}, noBlkNear={sum(1 for r in dga if not r['blackKeyNearby'])}, pen={sum(1 for r in rows if r['final']['minClearMm']<0)})")
    for r in rows[:5]:
        sf = r["final"]
        print(f"     {r['noteName']:3s}({r['slotKind']:4s}) {r['hand']}{r['finger']} t={r['on']:.2f}..{r['off']:.2f} blkNear={int(r['blackKeyNearby'])} | vx={sf['wXSpeedMaxMmS']:5.0f} vz={sf['wZSpeedMaxMmS']:5.0f} yaw={sf['yawDeltaDeg']:4.1f}° abd={sf['abdDeltaDeg']:4.1f}° flx={sf['flexDeltaDeg']} clr={sf['minClearMm']:+5.2f}mm bad={sf['badness']:4.1f}")
    return {"name": name, "t0": t0, "step": dt, "totalSlotPresses": len(rows), "dgaSlotPresses": len(dga), "worst5All": rows[:5], "worst5DGA": dga[:5]}


def main():
    print("DOF_NAMES:", DOF_NAMES[:10], "yaw_idx=3:", DOF_NAMES[3])
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    T = runpy.run_path(str(ROOT / "tasks" / "trial-finger-anatomy.py"))
    RNC = runpy.run_path(str(ROOT / "tasks" / "refine-natural-contacts.py"))
    kb = Keyboard()
    hands, _, _, _ = load_hands(kb.layout, version="v8")
    overlay = load_overlay(hands)

    out = {"clips": {}, "extraSongs": {}, "thresholds": {"blackTopYMm": 12.5, "blackFrontZMm": -58.0}}
    for clip in manifest["clips"]:
        out["clips"][clip["id"]] = analyze_clip_stages(
            clip["id"], clip["path"], T, RNC, kb, hands, overlay,
            start=float(clip.get("start", 0.0)), end=clip.get("end"),
        )

    thi_path = SOLVER_DIR / "runs-generator" / "out-hthesia" / "thi-doem-pun-v2.motion.json"
    if thi_path.exists():
        out["extraSongs"]["thi-doem-pun-v2"] = analyze_baked_song("thi-doem-pun-v2", thi_path, T, kb, hands, overlay)

    # Save lightweight summary without giant allPresses if huge? Actually keep allPresses for before/after comparison!
    OUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"SAVED {OUT_JSON} ({OUT_JSON.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
