r"""Phase 1.0 (MEASURE ONLY) — Per-stage jerk attribution & worst-frame plots.

Traces every pipeline stage from Stage 1 (own_gen pre-GPU fit) -> Stage 2 (gpu_refine) ->
Stage 3 (travel_shape, guard_collisions, repair_large, press_depth, damp_held_sway,
rest_pose, forearm_pass, hand_expression, slot_plan) WITHOUT modifying any motion solver.

Writes JSON summary + standalone SVG charts (no matplotlib required) to external/runs/phase1-diag/.
"""
from __future__ import annotations

import json
import os
import runpy
import sys
from pathlib import Path

os.environ.setdefault("KEYTYR_HAND_ENGINE", "v2")
os.environ.setdefault("KEYTYR_EXP", "")
os.environ.setdefault("OWN_EVAL", "0")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER_DIR = ROOT / "handoff-bundle" / "hand-solver"
OUT_DIR = ROOT / "external" / "runs" / "phase1-diag"
sys.path.insert(0, str(SOLVER_DIR))

import own_gen  # noqa: E402
import motion_profile  # noqa: E402
import rest_pose  # noqa: E402
import forearm_pass  # noqa: E402
import hand_expression  # noqa: E402
from travel_shape import guard_collisions, shape_travel  # noqa: E402


STAGE_COLORS = {
    "stage1_pre_gpu": "#888888",
    "after_gpu_refine": "#1f77b4",
    "after_shape_travel": "#ff7f0e",
    "after_guard_collisions": "#2ca02c",
    "after_repair_large": "#9467bd",
    "after_press_depth": "#8c564b",
    "after_damp_held_sway": "#e377c2",
    "after_rest_pose": "#7f7f7f",
    "after_forearm_pass": "#bcbd22",
    "after_expression": "#17becf",
    "final": "#d62728",
}


def _svg_line_plot(path: Path, title: str, subtitle: str, times: np.ndarray,
                   series: list[tuple[str, np.ndarray, str, str]],
                   y_label: str, vlines: list[tuple[float, str, str]] | None = None) -> None:
    """Write a crisp standalone SVG line chart (zero external deps)."""
    W, H = 1080, 420
    ml, mr, mt, mb = 74, 240, 58, 48
    pw, ph = W - ml - mr, H - mt - mb

    t_min, t_max = float(times[0]), float(times[-1])
    ys = np.concatenate([np.asarray(y, dtype=float) for _, y, _, _ in series if len(y)])
    y_min, y_max = float(np.nanmin(ys)), float(np.nanmax(ys))
    pad = max(1e-3, 0.08 * (y_max - y_min))
    y_min -= pad
    y_max += pad

    def sx(t):
        return ml + (t - t_min) / max(t_max - t_min, 1e-6) * pw

    def sy(y):
        return mt + (y_max - y) / max(y_max - y_min, 1e-6) * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0f1116;font-family:Segoe UI,Arial,sans-serif">',
        f'<text x="{ml}" y="26" fill="#f3f4f6" font-size="16" font-weight="600">{title}</text>',
        f'<text x="{ml}" y="46" fill="#9ca3af" font-size="12">{subtitle}</text>',
        f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="#171b24" stroke="#2c3342" stroke-width="1"/>',
    ]
    # Grid lines
    for gi in range(5):
        gy = y_min + (y_max - y_min) * gi / 4.0
        yy = sy(gy)
        parts.append(f'<line x1="{ml}" y1="{yy:.1f}" x2="{ml+pw}" y2="{yy:.1f}" stroke="#252c3b" stroke-width="1"/>')
        parts.append(f'<text x="{ml-8}" y="{yy+4:.1f}" fill="#9ca3af" font-size="11" text-anchor="end">{gy:.1f}</text>')
    for gi in range(6):
        gt = t_min + (t_max - t_min) * gi / 5.0
        xx = sx(gt)
        parts.append(f'<line x1="{xx:.1f}" y1="{mt}" x2="{xx:.1f}" y2="{mt+ph}" stroke="#252c3b" stroke-width="1"/>')
        parts.append(f'<text x="{xx:.1f}" y="{mt+ph+18}" fill="#9ca3af" font-size="11" text-anchor="middle">{gt:.2f}s</text>')
    parts.append(f'<text x="16" y="{mt+ph/2:.1f}" fill="#d1d5db" font-size="12" transform="rotate(-90 16 {mt+ph/2:.1f})" text-anchor="middle">{y_label}</text>')

    for vt, vlbl, vcol in (vlines or []):
        if t_min <= vt <= t_max:
            vx = sx(vt)
            parts.append(f'<line x1="{vx:.1f}" y1="{mt}" x2="{vx:.1f}" y2="{mt+ph}" stroke="{vcol}" stroke-width="1" stroke-dasharray="4,3"/>')
            parts.append(f'<text x="{vx+3:.1f}" y="{mt+12}" fill="{vcol}" font-size="10">{vlbl}</text>')

    for idx, (label, vals, color, dash) in enumerate(series):
        pts = " ".join(f"{sx(float(t)):.1f},{sy(float(v)):.1f}" for t, v in zip(times, vals) if np.isfinite(v))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.8"{da} points="{pts}"/>')
        ly = mt + 14 + idx * 20
        parts.append(f'<line x1="{ml+pw+14}" y1="{ly-4}" x2="{ml+pw+34}" y2="{ly-4}" stroke="{color}" stroke-width="2.2"{da}/>')
        parts.append(f'<text x="{ml+pw+40}" y="{ly}" fill="#e5e7eb" font-size="11">{label}</text>')

    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


def _stage_stats(poses: dict[str, np.ndarray], dt: float, names: list[str], side: str, focus_joints: list[str]) -> dict:
    D = poses[side]
    jw = np.linalg.norm(np.diff(D[:, :3], n=3, axis=0) / (dt ** 3), axis=1)
    wf = int(np.argmax(jw))
    out = {
        "wristRmsMs3": round(float(np.sqrt(np.mean(jw * jw))), 1),
        "wristP95Ms3": round(float(np.percentile(jw, 95)), 1),
        "wristMaxMs3": round(float(jw[wf]), 1),
        "wristMaxFrame": wf,
        "joints": {},
    }
    for jn in focus_joints:
        ji = names.index(jn)
        col = np.rad2deg(D[:, ji])
        jj = np.abs(np.diff(col, n=3) / (dt ** 3))
        jf = int(np.argmax(jj))
        out["joints"][jn] = {
            "p95": round(float(np.percentile(jj, 95)), 0),
            "max": round(float(jj[jf]), 0),
            "maxFrame": jf,
            "maxStepDeg": round(float(np.abs(np.diff(col)).max()), 2),
        }
    return out


def trace_clip(cid: str, midi_path: str, start: float, end: float, side: str, focus_joints: list[str]) -> dict:
    print(f"=== PHASE 1.0 TRACE: {cid} [{start}..{end}s] side={side} engine={motion_profile.ENGINE} ===", flush=True)
    # 1) Pre-GPU Stage 1 snapshot (pure own_gen.generate with refine=False)
    m_pre, _, s1_stats = own_gen.generate(
        midi_path, f"diag-pre-{cid}", start=start, end=end,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig="v8", articulate=True, refine=False, write_output=False,
    )
    # 2) Post-GPU Stage 2 snapshot (full own_gen.generate with refine=True)
    m, _, s2_stats = own_gen.generate(
        midi_path, f"diag-gpu-{cid}", start=start, end=end,
        anatomical=True, hold_lock=True, calm_arm=True, natural_hand=True,
        rig="v8", articulate=True, refine=True, write_output=False,
    )

    T = runpy.run_path(str(ROOT / "tasks/trial-finger-anatomy.py"))
    TW = runpy.run_path(str(ROOT / "tasks/travel-weight.py"))
    RNC = runpy.run_path(str(ROOT / "tasks/refine-natural-contacts.py"))
    kb = T["Keyboard"]()
    hands = T["load_hands"](kb.layout, m["metadata"]["rigRevision"].rsplit("-", 1)[1])[0]
    overlay = T["load_overlay"](hands)
    sch = T["BakedSchedule"](m)
    hs = {s: T["HandSolver"](h, kb, sch, overlay) for s, h in hands.items()}
    dt = float(m["step"])
    t0 = float(m["t0"])
    names = list(m["metadata"]["dofNames"])
    times = t0 + np.arange(int(m["frameCount"]), dtype=float) * dt

    snaps: dict[str, np.ndarray] = {}
    stats: dict[str, dict] = {}

    def snap(label: str, p_dict: dict[str, np.ndarray]) -> None:
        snaps[label] = p_dict[side].copy()
        stats[label] = _stage_stats(p_dict, dt, names, side, focus_joints)
        st = stats[label]
        th_s = " ".join(f"{j}={int(st['joints'][j]['max'])}@{st['joints'][j]['maxFrame']}" for j in focus_joints[:2])
        print(f"  {label:24s} wristRMS={st['wristRmsMs3']:6.1f} max={st['wristMaxMs3']:8.1f}@f{st['wristMaxFrame']:<4d} | {th_s}", flush=True)

    pre_poses = {s: np.asarray(h["dofs"], dtype=float).copy() for s, h in m_pre["hands"].items()}
    poses = {s: np.asarray(h["dofs"], dtype=float).copy() for s, h in m["hands"].items()}
    before = {s: p.copy() for s, p in poses.items()}

    snap("stage1_pre_gpu", pre_poses)
    snap("after_gpu_refine", poses)

    shape_travel(m, poses, hs, sch, kb, schedule=None)
    snap("after_shape_travel", poses)
    guard_collisions(m, before, poses, hs, sch, kb, details={})
    snap("after_guard_collisions", poses)
    baseline = TW["_light_audit"](m, poses, hs, sch, kb)
    RNC["repair_large"](m, poses, hs, sch, kb, baseline)
    snap("after_repair_large", poses)
    RNC["press_depth"](m, poses, hs, sch, kb)
    snap("after_press_depth", poses)
    RNC["damp_held_sway"](m, poses, hs, sch, kb)
    snap("after_damp_held_sway", poses)
    if rest_pose.RESTPOSE:
        rest_pose.apply_rest_pose(m, poses, hs)
        snap("after_rest_pose", poses)
    if forearm_pass.ARMANGLE:
        forearm_pass.apply_forearm(m, poses, hs)
        snap("after_forearm_pass", poses)
    hand_expression.apply_expression(m, poses, hs, sch, kb, None)
    snap("after_expression", poses)

    # Identify worst wrist frame & worst thumb frame at final stage
    w_fin = stats["after_expression"]["wristMaxFrame"]
    w_t = float(times[w_fin])
    # Active/overlapping contacts around w_t for the traced hand
    near_contacts = [
        c for c in m.get("contacts", [])
        if c["hand"] == side and c["phases"]["approach"][0] <= w_t + 0.30 and c["phases"]["release"][1] >= w_t - 0.30
    ]

    # Plot wrist X (mm) & jerk around worst wrist frame across key stages
    lo = max(0, w_fin - 22)
    hi = min(len(times), w_fin + 26)
    win_t = times[lo:hi]
    stage_order = ["stage1_pre_gpu", "after_gpu_refine", "after_shape_travel", "after_guard_collisions", "after_expression"]
    vlines = [(c["phases"]["press"][1], f"f{c['finger']}:{c['keyId']}", "#f59e0b" if c["finger"] == 1 else "#60a5fa") for c in near_contacts]

    _svg_line_plot(
        OUT_DIR / f"{cid}_{side}_wrist_x.svg",
        f"{cid} ({side}) — Wrist X Trajectory Around Worst Spike (60 Hz)",
        f"Final max wrist jerk = {stats['after_expression']['wristMaxMs3']:.1f} m/s^3 at f{w_fin} (t={w_t:.3f}s) | stage1_pre_gpu vs GPU vs Stage 3",
        win_t,
        [(lbl, snaps[lbl][lo:hi, 0] * 1000.0, STAGE_COLORS[lbl], "5,3" if lbl == "stage1_pre_gpu" else "") for lbl in stage_order],
        "Wrist X (mm)",
        vlines=vlines,
    )
    j_lo = max(0, lo)
    j_hi = min(len(times) - 3, hi)
    _svg_line_plot(
        OUT_DIR / f"{cid}_{side}_wrist_jerk.svg",
        f"{cid} ({side}) — Wrist Jerk Magnitude Around Worst Spike (60 Hz, dt=1/60s)",
        f"Peak moved from stage1={stats['stage1_pre_gpu']['wristMaxMs3']:.0f} -> gpu={stats['after_gpu_refine']['wristMaxMs3']:.0f} -> final={stats['after_expression']['wristMaxMs3']:.0f} m/s^3",
        times[j_lo:j_hi],
        [(lbl, np.linalg.norm(np.diff(snaps[lbl][:, :3], n=3, axis=0) / (dt ** 3), axis=1)[j_lo:j_hi], STAGE_COLORS[lbl], "5,3" if lbl == "stage1_pre_gpu" else "") for lbl in stage_order],
        "Wrist Jerk (m/s^3)",
        vlines=vlines,
    )

    # Plot worst thumb joint (first focus joint, usually f1_roll or f1_j0)
    fj = focus_joints[0]
    fji = names.index(fj)
    ff = stats["after_expression"]["joints"][fj]["maxFrame"]
    flo, fhi = max(0, ff - 20), min(len(times), ff + 24)
    _svg_line_plot(
        OUT_DIR / f"{cid}_{side}_{fj}_angle.svg",
        f"{cid} ({side}) — {fj} Angle Around Worst Jerk (60 Hz)",
        f"Final max {fj} jerk = {stats['after_expression']['joints'][fj]['max']:.0f} deg/s^3 at f{ff} (t={times[ff]:.3f}s)",
        times[flo:fhi],
        [(lbl, np.rad2deg(snaps[lbl][flo:fhi, fji]), STAGE_COLORS[lbl], "5,3" if lbl == "stage1_pre_gpu" else "") for lbl in stage_order],
        f"{fj} (deg)",
    )

    # Also plot second focus joint if requested (e.g. f1_j0 or f1_j1)
    if len(focus_joints) > 1:
        fj2 = focus_joints[1]
        fji2 = names.index(fj2)
        ff2 = stats["after_expression"]["joints"][fj2]["maxFrame"]
        f2lo, f2hi = max(0, ff2 - 20), min(len(times), ff2 + 24)
        _svg_line_plot(
            OUT_DIR / f"{cid}_{side}_{fj2}_angle.svg",
            f"{cid} ({side}) — {fj2} Angle Around Worst Jerk (60 Hz)",
            f"Final max {fj2} jerk = {stats['after_expression']['joints'][fj2]['max']:.0f} deg/s^3 at f{ff2} (t={times[ff2]:.3f}s)",
            times[f2lo:f2hi],
            [(lbl, np.rad2deg(snaps[lbl][f2lo:f2hi, fji2]), STAGE_COLORS[lbl], "5,3" if lbl == "stage1_pre_gpu" else "") for lbl in stage_order],
            f"{fj2} (deg)",
        )

    return {
        "clipId": cid,
        "side": side,
        "samplingRateHz": round(1.0 / dt, 2),
        "stageStats": stats,
        "worstWristTimeS": round(w_t, 4),
        "nearContactsAtWorstWrist": near_contacts,
        "s1FitStats": s1_stats.get(side),
        "s2FitStats": s2_stats.get(side),
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    targets = [
        ("real_titanic_hard", str(ROOT / "external/runs/natural-round3-check/titanic-excerpt.mid"), 0.0, 12.5, "R", ["f1_j0", "f1_roll", "f1_j1", "f4_j0"]),
        ("syn_fast_arpeggio", str(ROOT / "tasks/phase0_clips/syn_fast_arpeggio.mid"), 0.0, 7.44, "R", ["f1_j0", "f1_roll", "f1_j1"]),
    ]
    for args in targets:
        res = trace_clip(*args)
        results[args[0]] = res
    out_json = OUT_DIR / "phase1_stage_jerk_trace.json"
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved {out_json}", flush=True)


if __name__ == "__main__":
    main()
