r"""Read-only diagnostic: decompose fast-passage wrist travel & jerk across every v2 stage.

Stages measured per hand and per axis (X, Y, Z, 3D norm) at 60 Hz:
  1. plan_base_xyz       (hand_path._solve on group pos X/Z/Y only, no waves/arcs)
  2. plan_plus_arcs      (+ leap arcs / phrase breath / thumb-crossing lift)
  3. plan_final          (exact wrist target passed to own_gen.fit, after strike waves + clip + separate)
  4. after_fit           (own_gen.fit output BEFORE gpu_refine)
  5. after_gpu_refine    (own_gen.generate output)
  6. after_shape_travel  (travel_shape.shape_travel)
  7. after_guard         (travel_shape.guard_collisions)
  8. after_stage3_final  (after press_depth, damp_held_sway, rest_pose, forearm_pass, expression)

Strictly read-only; zero solver edits; zero outside datasets; never touches external/corpus/heldout/.
"""
from __future__ import annotations

import json
import os
import runpy
import sys
from pathlib import Path

import numpy as np
import torch

os.environ["KEYTYR_HAND_ENGINE"] = "v2"
os.environ.setdefault("KEYTYR_CALM_FREE_SAFE", "0")
os.environ.setdefault("KEYTYR_WRIST_FEAS", "0")
os.environ.setdefault("KEYTYR_FOREARM_BISECT", "0")
os.environ.pop("KEYTYR_EXP", None)
os.environ["OWN_EVAL"] = "0"

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
sys.path.insert(0, str(SOLVER_DIR))

import forearm_pass  # noqa: E402
import gpu_refine as g  # noqa: E402
import hand_expression  # noqa: E402
import hand_path  # noqa: E402
import own_gen  # noqa: E402
import rest_pose  # noqa: E402
import retarget_hthesia as rt  # noqa: E402
from calibrate import load_overlay  # noqa: E402
from keyboard import Keyboard  # noqa: E402
from rig import load_hands  # noqa: E402
from travel_shape import guard_collisions, shape_travel  # noqa: E402

MANIFEST = ROOT / "tasks" / "scoreboard_clips.json"
OUT_JSON = ROOT / "external" / "runs" / "phase1-diag" / "diag_wrist_fast.json"
FAST_CLIPS = ["syn_fast_arpeggio", "syn_scale_thumb_under", "syn_octaves", "syn_large_leaps", "real_titanic_hard"]


def metrics_xyz(w: np.ndarray, dt: float) -> dict:
    v = np.diff(w, axis=0) / dt
    a = np.diff(v, axis=0) / dt
    j = np.diff(a, axis=0) / dt
    jn = np.linalg.norm(j, axis=1)
    vn = np.linalg.norm(v, axis=1)
    travel = float(np.linalg.norm(np.diff(w, axis=0), axis=1).sum())
    travel_axis = [round(float(np.abs(np.diff(w[:, c])).sum()), 3) for c in range(3)]
    j_axis = [round(float(np.sqrt(np.mean(j[:, c] ** 2))), 1) for c in range(3)]
    def _cnt(m): return int(np.sum(m[1:] & ~m[:-1]) + (1 if m.size and m[0] else 0))
    return {
        "travelM": round(travel, 3),
        "travelXYZ": travel_axis,
        "speedP95": round(float(np.percentile(vn, 95)), 3),
        "speedMax": round(float(vn.max()), 3),
        "jerkRms": round(float(np.sqrt(np.mean(jn * jn))), 1),
        "jerkP95": round(float(np.percentile(jn, 95)), 1),
        "jerkP99": round(float(np.percentile(jn, 99)), 1),
        "jerkMax": round(float(jn.max()), 1),
        "jerkRmsXYZ": j_axis,
        "spikes300": _cnt(jn > 300.0),
        "yRangeMm": [round(float(w[:, 1].min() * 1000), 1), round(float(w[:, 1].max() * 1000), 1)],
    }


def plan_base_only(sch, side, off, wrist_y, times, SP):
    """Replicate plan_wrist() lines 830-913 (pure group-pos hand_path._solve without arcs/waves/clip)."""
    nf = len(times)
    fr = lambda t: int(np.clip(round((t - times[0]) * own_gen.FPS), 0, nf - 1))
    ev = sorted(((e, f) for f in range(1, 6) for e in sch.finger[side][f]), key=lambda a: a[0]["on"])
    base_span = max(abs(off[4, 0] - off[0, 0]), 0.08)

    def need(e, f, t_ref=None):
        tr = e["on"] if t_ref is None else t_ref
        xs_near = [SP[m["id"]][0] for m, _ in ev if m["on"] <= tr + 0.18 and m["off"] >= tr - 0.18]
        span_x = (max(xs_near) - min(xs_near)) if len(xs_near) >= 2 else 0.0
        sc_x = float(np.clip(span_x / base_span, 1.0, 1.72))
        return np.array([SP[e["id"]][0] - off[f - 1, 0] * sc_x, SP[e["id"]][2] - off[f - 1, 2]])

    G = []
    for e, f in ev:
        if G and e["on"] - G[-1]["t"] < own_gen.CHORD_S:
            G[-1]["need"].append(need(e, f, G[-1]["t"]))
            G[-1]["blk"].append(float(own_gen.is_black(e["key"])))
            G[-1]["n_strike"] += 1
        else:
            G.append({"t": e["on"], "need": [need(e, f, e["on"])], "blk": [float(own_gen.is_black(e["key"]))], "n_strike": 1})
    for q in G:
        q["held"] = [False] * len(q["need"])
    if not G:
        w = np.zeros((nf, 3)); w[:, 1] = wrist_y
        return w
    ons = np.array(sorted(e["on"] for e, _ in ev))
    for e, f in ev:
        t = e["off"] - 0.02
        later = ons[ons > e["off"]]
        trip = (later[0] - e["off"]) if len(later) else 0.0
        if (e["off"] - e["on"] > own_gen.HOLD_KEY_S or trip > 0.25) and all(abs(t - q["t"]) > 2 * own_gen.CHORD_S for q in G):
            G.append({"t": t, "need": [], "held": [], "blk": [], "n_strike": 0})
    G.sort(key=lambda q: q["t"])
    for q in G:
        for e, f in ev:
            if e["on"] < q["t"] - own_gen.CHORD_S and e["off"] > q["t"]:
                q["need"].append(need(e, f, q["t"])); q["held"].append(True); q["blk"].append(float(own_gen.is_black(e["key"])))
    G = [q for q in G if q["need"]]
    T = np.array([q["t"] for q in G])
    R = np.array([own_gen.REACH_X_M, own_gen.REACH_Z_M])
    RH = np.array([own_gen.HELD_X_M, own_gen.REACH_Z_M])
    rr = [np.where(np.array(q["held"])[:, None], RH, R) for q in G]
    lo = np.array([np.max(np.array(q["need"]) - r, 0) for q, r in zip(G, rr)])
    hi = np.array([np.min(np.array(q["need"]) + r, 0) for q, r in zip(G, rr)])
    mid = 0.5 * (lo + hi); bad = lo > hi
    lo = np.where(bad, mid, lo); hi = np.where(bad, mid, hi)
    own = np.clip(np.array([np.mean(q["need"], 0) for q in G]), lo, hi)
    pos = own.copy()
    wgt = 1.0 / np.maximum(np.diff(T), 0.05) ** 3
    for _ in range(400):
        for k in range(len(G)):
            wl = wgt[k - 1] if k else 0.0
            wr = wgt[k] if k < len(G) - 1 else 0.0
            tg_ = (wl * pos[k - 1] + (wr * pos[k + 1] if wr else 0.0) + own_gen.COMFORT * own[k]) / (wl + wr + own_gen.COMFORT)
            pos[k] = np.clip(tg_, lo[k], hi[k])
    kf = np.array([fr(t) for t in T])
    wrist = np.zeros((nf, 3))
    w_key_sm = 0.15 * hand_path.W_KEY
    for ax, col in ((0, 0), (1, 2)):
        tg = np.interp(np.arange(nf), kf, pos[:, ax] * 1000)
        w = np.full(nf, hand_path.W_FREE); w[kf] = w_key_sm; w[0] = w[-1] = hand_path.W_KEY
        wrist[:, col] = hand_path._solve(tg, w) / 1000
    pos_y = np.array([
        wrist_y + (-0.0032 + 0.0030 * (float(np.mean(q["blk"])) if q["blk"] else 0.0))
        + (-0.0014 if q["n_strike"] >= 2 else (-0.0005 if q["n_strike"] == 1 else -0.0008))
        for q in G
    ])
    tg_y = np.interp(np.arange(nf), kf, pos_y * 1000)
    w_y = np.full(nf, hand_path.W_FREE); w_y[kf] = w_key_sm; w_y[0] = w_y[-1] = hand_path.W_KEY
    wrist[:, 1] = hand_path._solve(tg_y, w_y) / 1000
    return wrist


def main():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    clip_map = {c["id"]: c for c in manifest["clips"]}
    T = runpy.run_path(str(ROOT / "tasks" / "trial-finger-anatomy.py"))
    RNC = runpy.run_path(str(ROOT / "tasks" / "refine-natural-contacts.py"))
    TW = runpy.run_path(str(ROOT / "tasks" / "travel-weight.py"))

    kb = Keyboard()
    hands, _, _, _ = load_hands(kb.layout, version="v8")
    overlay = load_overlay(hands)

    # Capture intermediate planner & fit tensors by lightweight monkey-patching (zero edits to repo files!)
    captured = {"plan_final": {}, "plan_base": {}, "after_fit": {}}
    orig_plan_wrist = own_gen.plan_wrist
    orig_fit = own_gen.fit

    def wrap_plan_wrist(sch, kb_, side, off, wrist_y, times, SP, vel=None):
        captured["plan_base"][side] = plan_base_only(sch, side, off, wrist_y, times, SP)
        w, wf, st = orig_plan_wrist(sch, kb_, side, off, wrist_y, times, SP, vel=vel)
        captured["plan_final"][side] = w.copy()
        return w, wf, st

    def wrap_fit(th, hs_, wrist, tips, weight, dev, **kw):
        res = orig_fit(th, hs_, wrist, tips, weight, dev, **kw)
        X = res[0] if isinstance(res, tuple) else res
        captured["after_fit"][hs_.side] = X[:, :3].copy()
        return res

    own_gen.plan_wrist = wrap_plan_wrist
    own_gen.fit = wrap_fit

    results = {"handPathParams": {"W_KEY": hand_path.W_KEY, "W_FREE": hand_path.W_FREE},
               "ownGenParams": {
                   "REACH_X_M": own_gen.REACH_X_M, "REACH_Z_M": own_gen.REACH_Z_M,
                   "COMFORT": own_gen.COMFORT, "TOUCH_V2": own_gen.TOUCH_V2,
                   "WRIST_LEAD_V2": own_gen.WRIST_LEAD_V2, "VARY_V2": own_gen.VARY_V2,
                   "W_PRIOR_WRIST": own_gen.W_PRIOR_WRIST, "W_ACC": own_gen.W_ACC, "W_JERK": own_gen.W_JERK,
               },
               "clips": {}}

    for cid in FAST_CLIPS:
        c = clip_map[cid]
        src_path = str(ROOT / c["path"])
        captured = {"plan_final": {}, "plan_base": {}, "after_fit": {}}
        print(f"\n=== DIAG {cid} ===", flush=True)
        m, _, _ = own_gen.generate(
            src_path, f"diag-{cid}", start=0.0, end=None,
            anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
            rig="v8", articulate=True, write_output=False,
        )
        dt = float(m["step"])
        hs = {s: T["HandSolver"](h, kb, T["BakedSchedule"](m), overlay) for s, h in hands.items()}
        sch = hs["L"].s
        poses = {s: np.asarray(m["hands"][s]["dofs"], dtype=float).copy() for s in ("L", "R")}
        before = {s: p.copy() for s, p in poses.items()}

        stages = {
            "1_plan_base_solve": captured["plan_base"],
            "2_plan_final_target": captured["plan_final"],
            "3_after_fit": captured["after_fit"],
            "4_after_gpu_refine": {s: poses[s][:, :3].copy() for s in ("L", "R")},
        }

        shape_travel(m, poses, hs, sch, kb, schedule=None)
        stages["5_after_shape_travel"] = {s: poses[s][:, :3].copy() for s in ("L", "R")}
        guard_collisions(m, before, poses, hs, sch, kb)
        stages["6_after_guard"] = {s: poses[s][:, :3].copy() for s in ("L", "R")}

        baseline = TW["_light_audit"](m, poses, hs, sch, kb)
        RNC["repair_large"](m, poses, hs, sch, kb, baseline)
        RNC["press_depth"](m, poses, hs, sch, kb)
        RNC["damp_held_sway"](m, poses, hs, sch, kb)
        if rest_pose.RESTPOSE:
            rest_pose.apply_rest_pose(m, poses, hs)
        if forearm_pass.ARMANGLE:
            forearm_pass.apply_forearm(m, poses, hs)
        hand_expression.apply_expression(m, poses, hs, sch, kb, None)
        stages["7_after_stage3_final"] = {s: poses[s][:, :3].copy() for s in ("L", "R")}

        clip_out = {}
        for s in ("L", "R"):
            clip_out[s] = {}
            print(f"  -- {cid} {s} --")
            for st_name, st_d in stages.items():
                if s not in st_d:
                    continue
                met = metrics_xyz(st_d[s], dt)
                clip_out[s][st_name] = met
                print(f"    {st_name:22s} | trav={met['travelM']:.3f}m {met['travelXYZ']} | vP95={met['speedP95']:.3f} | jRMS={met['jerkRms']:6.1f} jP95={met['jerkP95']:6.1f} jP99={met['jerkP99']:6.1f} jMax={met['jerkMax']:7.1f} XYZ={met['jerkRmsXYZ']} spk={met['spikes300']:3d} | y={met['yRangeMm']}")
        results["clips"][cid] = clip_out

    OUT_JSON.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWROTE {OUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
